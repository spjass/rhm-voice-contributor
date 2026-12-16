import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from browser_login import login
from dashboard import progress
from resources_local import DAY, Controls, History


class LocalTests(unittest.TestCase):
    def test_progress(self):
        self.assertEqual(progress(dict(total=5, remaining=3))[0], 40)
        self.assertEqual(progress(dict(total=0, remaining=0))[0], 0)
        with self.assertRaises(ValueError):
            progress(dict(total=1, remaining=2))

    def test_previous_retry_choice_is_not_saved_with_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "limits.json"
            path.write_text('{"auto_retry": true, "disk": 15}')
            controls = Controls(Path(folder))
            self.assertEqual(controls.values["disk"], 15)
            controls.save(controls.values)
            self.assertNotIn("auto_retry", path.read_text())

    def test_limits_and_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            c = Controls(Path(folder))
            c.sample = dict(disk=9.5, free=20)
            c.measured = time.monotonic()
            self.assertTrue(c.allow())
            c.save(dict(c.values, disk=9))
            self.assertFalse(c.allow())
            self.assertEqual(Controls(Path(folder)).values["disk"], 9)
            c.save(dict(c.values, disk=20))
            c.sample["free"] = 0.001
            self.assertFalse(c.allow())
            c.settings.write_text('{"temp":40,"price":15,"free":5,"gpu":35}')
            c = Controls(Path(folder))
            self.assertNotIn("temp", c.values)
            self.assertNotIn("price", c.values)
            self.assertNotIn("free", c.values)
            self.assertEqual(c.values["gpu"], 35)
            c.sample = dict(disk=9.5, free=20, temp=80)
            c.measured = time.monotonic()
            self.assertTrue(c.allow())
            with self.assertRaises(ValueError):
                c.save(dict(c.values, gpu=0))

    def test_storage_limit_counts_test_audio_and_temporary_data(self):
        from resources_local import storage_usage, storage_warning

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "data"
            data.mkdir()
            (data / "sample.wav").write_bytes(b"1234")
            out = root / "koe-example"
            out.mkdir()
            (out / "pass.wav").write_bytes(b"123")
            (root / "unrelated.wav").write_bytes(b"012345")
            with patch("resources_local.folder", root):
                self.assertEqual(storage_usage(data, 100), 107)
            self.assertFalse(storage_warning(5.99, 1, 6))
            self.assertTrue(storage_warning(5.999, 1, 6))
            c = Controls(data)
            self.assertEqual(c.values["disk"], 10)
            with self.assertRaises(ValueError):
                c.save(dict(c.values, disk=5))
            c.settings.write_text('{"disk":1,"free":50}')
            self.assertEqual(Controls(data).values["disk"], 6)
            c.save(dict(c.values, disk=50))
            self.assertEqual(Controls(data).values["disk"], 50)

    def test_parallel_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            controls = Controls(Path(folder))
            self.assertEqual(controls.values["parallel"], 0)
            for size in (1, 2, 4, 8, 16, 24, 32, 64, 128, 192, 256, 0):
                controls.save(dict(controls.values, parallel=size))
                self.assertEqual(Controls(Path(folder)).values["parallel"], size)
            for invalid in (3, 7, 9, 127, 129, True):
                with self.assertRaises(ValueError):
                    controls.save(dict(controls.values, parallel=invalid))

    def test_radeon_engine_samples_follow_only_the_current_model(self):
        import sys
        from unittest.mock import Mock

        from windows import GpuEngines

        pdh = Mock(error=RuntimeError)
        pdh.GetFormattedCounterArray.return_value = {
            "pid_123_eng_0_engtype_3D": 2.0,
            "pid_123_eng_1_engtype_Compute": 47.5,
            "pid_1234_eng_1_engtype_Compute": 99.0,
            "pid_123_eng_2": float("nan"),
        }
        monitor = GpuEngines()
        with patch.dict(sys.modules, win32pdh=pdh):
            self.assertEqual(monitor.sample(123), {})
            self.assertEqual(monitor.sample(123), {"gpu": 47.5})
            self.assertEqual(monitor.sample(77), {})
            pdh.CloseQuery.assert_called_once()
            self.assertEqual(monitor.sample(77), {})
            pdh.GetFormattedCounterArray.side_effect = RuntimeError()
            self.assertEqual(monitor.sample(77), {})
            self.assertIsNone(monitor.query)
            self.assertEqual(monitor.sample(None), {})

    def test_gpu_target(self):
        with tempfile.TemporaryDirectory() as folder:
            c = Controls(Path(folder))
            c.values["gpu"] = 25
            with patch("resources_local.time.monotonic", side_effect=[100, 102]):
                self.assertEqual(c.wrap(lambda x: x)(5), 5)
            self.assertEqual(c.until, 108)

    def test_energy_and_retention(self):
        h = History(":memory:")
        t = int(time.time())
        h.record(t - 31 * DAY, dict(created=12), 10, 1)
        h.record(t, dict(created=2, power=180), 10, 5)
        h.record(t + 10, dict(created=1), 10, 2)
        _, rows, totals = h.view("power", 0, t + 10)
        self.assertEqual(totals, (3, 7, 0.00025, 5))
        self.assertEqual(rows[0][1], 180)
        h.clear()
        self.assertEqual(h.view("cpu", 0, t + 10)[1], [])
        h.db.close()

    def test_same_machine_callback(self):
        result = []
        attempts = []

        def browser(url):
            port, state = url.split("#")[1].split(".")
            host = "http://127.0.0.1:" + port
            addr = host + "/" + state + "/"

            def visit():
                with urlopen(addr, timeout=3) as page:
                    attempts.append(page.status)
                for origin in ("https://other.invalid", host):
                    try:
                        with urlopen(
                            Request(
                                addr,
                                data=b"a" * 64,
                                headers={"Content-Type": "application/json", "Origin": origin},
                            ),
                            timeout=3,
                        ) as r:
                            attempts.append(r.status)
                    except HTTPError as exc:
                        attempts.append(exc.code)

            nonlocal visitor
            visitor = threading.Thread(target=visit)
            visitor.start()
            return True

        visitor = None
        self.assertTrue(login("https://game.test", browser, threading.Event(), result.append, 4))
        visitor.join()
        self.assertEqual(attempts, [200, 403, 200])
        self.assertEqual(result, ["a" * 64])


class CampaignTests(unittest.TestCase):
    def test_paused_then_ended_never_fetches_audio(self):
        from unittest.mock import Mock, call

        from client import endpoint
        from device import SERVER
        from worker import Ended, run

        device = Mock()
        device.post.side_effect = [dict(mode="paused", remaining=4, total=5), Ended()]
        stop = threading.Event()
        vault = Mock()
        reports = []
        with (
            patch("worker.authorize", return_value=device),
            patch("worker.time.monotonic", return_value=0) as clock,
            patch.object(stop, "wait", side_effect=lambda _: setattr(clock, "return_value", 20)),
        ):
            run(
                endpoint(SERVER),
                vault,
                lambda: True,
                stop,
                reports.append,
                Mock(directory=None),
            )
        self.assertEqual(device.post.call_args_list, [call(action="status"), call(action="status")])
        self.assertEqual(reports[-1], "ended")
        vault.clear.assert_called_once()
        device.claim.assert_not_called()

    def test_limits_are_checked_before_downloading_sample(self):
        from unittest.mock import Mock, call

        from client import endpoint
        from device import SERVER
        from worker import run

        device = Mock()
        device.post.return_value = dict(mode="running", total=5, remaining=4)
        stop = threading.Event()

        def deny():
            stop.set()
            return False

        with patch("worker.authorize", return_value=device):
            run(
                endpoint(SERVER),
                Mock(),
                lambda: True,
                stop,
                Mock(),
                Mock(allow=deny, directory=None),
            )
        self.assertEqual(device.post.call_args_list, [call(action="status")])

    def test_availability_has_no_device_or_settings_payload(self):
        from client import endpoint
        from device import SERVER
        from worker import campaign

        with patch("worker.build_opener") as create:
            opener = create.return_value
            opener.open.return_value.__enter__.return_value.read.return_value = b'{"mode":"ended"}'
            self.assertEqual(campaign(endpoint(SERVER)), {"mode": "ended"})
            request = opener.open.call_args.args[0]
            self.assertIsNone(request.data)
            self.assertEqual(
                {name.lower() for name in request.headers},
                {"authorization", "content-type", "x-voice-availability"},
            )

    def test_https_verifies_server_even_without_system_roots(self):
        import ssl

        from updates import BASE
        from worker import Connection, secure_context

        with patch.dict("os.environ", SSL_CERT_FILE="/missing", SSL_CERT_DIR="/missing"):
            secure_context.cache_clear()
            ctx = secure_context()
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertGreater(ctx.cert_store_stats()["x509_ca"], 0)
        self.assertEqual(
            Connection("https://game.test", "0" * 64).opener.addheaders,
            [("User-Agent", f"RHM-Aanitalkoot/{BASE}")],
        )

    def test_availability_errors_are_distinct(self):
        import ssl
        from email.message import Message
        from urllib.error import HTTPError, URLError

        from worker import availability_error

        headers = Message()
        headers["Content-Type"] = "application/json"
        self.assertIn("401", availability_error(HTTPError("url", 401, "", headers, None)))
        self.assertIn("403", availability_error(HTTPError("url", 403, "", headers, None)))
        self.assertIn("TLS", availability_error(URLError(ssl.SSLCertVerificationError())))


class LoginListenerTests(unittest.TestCase):
    def test_listener_consumes_ticket_once_even_if_exchange_fails(self):
        from unittest.mock import Mock

        from browser_login import _LoginListener

        failure = ConnectionError()
        exchange = Mock(side_effect=failure)
        with _LoginListener(threading.Event(), exchange, 5) as listener:
            self.assertEqual(listener.redeem("a" * 64), 409)
            self.assertIs(listener.error, failure)
            self.assertEqual(listener.redeem("b" * 64), 410)
            exchange.assert_called_once_with("a" * 64)

    def test_cancelled_listener_never_exchanges_a_ticket(self):
        from browser_login import _LoginListener

        stop = threading.Event()
        with _LoginListener(stop, self.fail, 5) as listener:
            stop.set()
            self.assertEqual(listener.redeem("a" * 64), 410)
