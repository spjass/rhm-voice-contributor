import sys
import unittest
from unittest.mock import Mock

from client import endpoint
from device import SERVER, Device, Vault, logout

URL = endpoint(SERVER)
CODE, ACCESS, REFRESH, NEXT, ROTATED = (c * 64 for c in "abcde")
FIRST = dict(access=ACCESS, refresh=REFRESH, expiresIn=28800)
SECOND = dict(access=NEXT, refresh=ROTATED, expiresIn=28800)


class Memory:
    item = None

    def save(self, url, key):
        self.item = url, key

    def clear(self):
        self.item = None

    def read(self):
        return self.item


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.vault = Memory()
        self.connect = Mock()
        self.post = self.connect.return_value.post
        self.device = Device(URL, CODE, self.vault, self.connect, lambda: self.now)

    def test_four_simultaneous_unauthorized_requests_rotate_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        barrier = Barrier(4, timeout=4)

        def expired(**body):
            barrier.wait()
            raise PermissionError(401)

        old, fresh = Mock(), Mock()
        old.post.side_effect = expired
        fresh.post.return_value = {"accepted": True}
        pair, refresh = Mock(), Mock()
        pair.post.return_value = FIRST
        refresh.post.return_value = SECOND
        self.connect.side_effect = [pair, old, refresh, fresh]
        self.device.renew()
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda i: self.device.post(action="submit", id=i), range(4)))
        self.assertEqual(results, [{"accepted": True}] * 4)
        refresh.post.assert_called_once_with(action="refresh")
        self.assertEqual(self.vault.item, (URL, ROTATED))

    def test_request_window_waits_only_for_oldest_slot_and_stops(self):
        from unittest.mock import patch

        from worker import Stopped, _RequestWindow

        budget = _RequestWindow()
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.return_value = True
        with patch("worker.time.monotonic", return_value=3) as clock:
            for _ in range(budget.LIMIT):
                budget.acquire(stop)
            stop.wait.assert_not_called()
            clock.return_value = 60
            with self.assertRaises(Stopped):
                budget.acquire(stop)
            stop.wait.assert_called_once_with(4)
            clock.return_value = 64
            budget.acquire(stop)
            self.assertEqual(len(budget.requests), 1)

    def test_full_batch_includes_public_requests_login_and_restarted_run(self):
        import io
        from unittest.mock import patch

        from worker import Connection, _RequestWindow, campaign

        budget = _RequestWindow()
        dispatched = []
        now = 100.0

        def advance(delay):
            nonlocal now
            now += delay

        def respond(request, timeout):
            import json

            action = json.loads(request.data)["action"] if request.data else None
            self.assertEqual(
                request.get_header("X-voice-inference-steps"),
                "12" if action == "submit" else None,
            )
            self.assertEqual(
                request.get_header("X-voice-recipe"),
                "kalervo-v2" if action in ("claim", "claimWindow", "submit") else None,
            )
            self.assertEqual(
                request.get_header("X-voice-private"),
                "retakes-v1" if action in ("claim", "claimWindow", "submit") else None,
            )
            dispatched.append(now)
            self.assertLessEqual(sum(t > now - 60 for t in dispatched), 240)
            response = io.BytesIO(
                b'{"mode":"running","accepted":true}' if not request.data else b'{"accepted":true}'
            )
            response.status = 200
            return response

        with (
            patch("worker._coordinator_requests", budget),
            patch("worker.time.monotonic", side_effect=lambda: now),
            patch("worker.time.sleep", side_effect=advance),
            patch("worker.build_opener") as create,
        ):
            create.return_value.open.side_effect = respond
            campaign(URL)
            conn = Connection(URL, ACCESS)
            conn.post(action="refresh")
            conn.post(action="status")
            conn.post(action="claimWindow")
            for index in range(256):
                if index == 128:
                    conn = Connection(URL, NEXT)
                    conn.post(action="refresh")
                conn.submit(dict(id=f"{index:064x}", lease=CODE), b"pcm")
        self.assertEqual(len(dispatched), 261)
        self.assertEqual(dispatched.count(100), budget.LIMIT)
        self.assertEqual(dispatched[-1], 100 + budget.SECONDS)

    def test_retry_after_stops_other_connections_until_longest_deadline(self):
        from threading import Event
        from unittest.mock import patch
        from urllib.error import HTTPError

        from worker import Connection, Stopped, _RequestWindow

        budget = _RequestWindow()
        stop = Event()
        with (
            patch("worker._coordinator_requests", budget),
            patch("worker.time.monotonic", return_value=10) as clock,
            patch("worker.build_opener") as create,
        ):
            opener = create.return_value
            opener.open.side_effect = HTTPError(URL, 429, "", {"Retry-After": "9"}, None)
            with self.assertRaises(HTTPError):
                Connection(URL, ACCESS).post(action="claimWindow")
            clock.return_value = 11
            budget.defer(2)
            stop.wait = Mock(return_value=True)
            with self.assertRaises(Stopped):
                Connection(URL, NEXT, stop=stop).post(action="status")
            stop.wait.assert_called_once_with(8)
            opener.open.assert_called_once()

    def test_return_after_day(self):
        self.post.side_effect = [FIRST, SECOND, {"task": None}]
        self.device.renew()
        self.assertEqual(self.vault.item, (URL, REFRESH))
        self.now = 86400
        reopened = Device(URL, "", self.vault, self.connect, lambda: self.now)
        self.assertIsNone(reopened.claim())
        self.assertEqual(self.vault.item, (URL, ROTATED))
        self.assertEqual(
            [x.args[1] for x in self.connect.call_args_list], [CODE, ACCESS, REFRESH, NEXT]
        )
        self.assertEqual(
            [x.kwargs["action"] for x in self.post.call_args_list], ["pair", "refresh", "claim"]
        )

    def test_renew_before_submission(self):
        self.post.side_effect = [FIRST, {"task": None}, SECOND, {"accepted": True}]
        self.device.renew()
        self.now = 27899
        self.device.claim()
        self.assertEqual(self.vault.item, (URL, REFRESH))
        self.now += 1
        self.device.submit(dict(id="1", lease="2"), b"pcm")
        self.assertEqual(self.vault.item, (URL, ROTATED))

    def test_expired_after_inactivity(self):
        self.post.side_effect = [FIRST, PermissionError(401)]
        self.device.renew()
        self.now = 91 * 86400
        with self.assertRaises(PermissionError):
            self.device.claim()
        self.assertIsNone(self.vault.item)

    def test_network_failure_keeps_secret(self):
        self.post.side_effect = [FIRST, TimeoutError()]
        self.device.renew()
        with self.assertRaises(TimeoutError):
            self.device.renew()
        self.assertEqual(self.vault.item, (URL, REFRESH))

    def test_no_retry_loop(self):
        self.post.side_effect = [FIRST, PermissionError(401), SECOND, PermissionError(401)]
        with self.assertRaises(PermissionError):
            self.device.claim()
        self.assertEqual(self.post.call_count, 4)

    def test_no_cross_server_reuse(self):
        self.vault.save(URL, REFRESH)
        with self.assertRaises(ValueError):
            Device(endpoint("https://pilot.example"), "", self.vault, self.connect).claim()
        with self.assertRaises(ValueError):
            Device(endpoint("https://example.org"), CODE, self.vault, self.connect)
        self.connect.assert_not_called()

    def test_reject_reused_refresh(self):
        self.post.side_effect = [FIRST, dict(SECOND, refresh=REFRESH)]
        self.device.renew()
        with self.assertRaises(ValueError):
            self.device.renew()
        self.assertEqual(self.vault.item, (URL, REFRESH))

    def test_logout(self):
        self.vault.save(URL, REFRESH)
        self.post.return_value = {"revoked": True}
        logout(URL, self.vault, self.connect)
        self.post.assert_called_once_with(action="logout")
        self.assertIsNone(self.vault.item)

    def test_pilot_credentials_are_ignored_on_both_backends(self):
        import json

        from device import KeyringVault

        self.assertEqual(URL, "https://retrohockeymanager.net/api/voice-contributor")
        old = json.dumps(["https://pilot.example/api/voice-contributor", REFRESH])
        windows = Vault.__new__(Vault)
        windows.api = Mock()
        windows.api.CredRead.return_value = {"CredentialBlob": old.encode()}
        keyring = KeyringVault.__new__(KeyringVault)
        keyring.api = Mock()
        keyring.api.get_password.return_value = old
        self.assertIsNone(windows.read())
        self.assertIsNone(keyring.read())

    def test_windows_credential_text_round_trip(self):
        vault = Vault.__new__(Vault)
        vault.api = Mock()
        vault.save(URL, REFRESH)
        # pywin32 converts text to WCHAR on write and returns raw bytes on read.
        text = vault.api.CredWrite.call_args.args[0]["CredentialBlob"]
        self.assertIsInstance(text, str)
        vault.api.CredRead.return_value = {"CredentialBlob": text.encode("utf-16-le")}
        self.assertEqual(vault.read(), (URL, REFRESH))

    @unittest.skipUnless(sys.platform == "win32", "requires Windows Credential Manager")
    def test_windows_real_credential_store(self):
        from secrets import token_hex
        from unittest.mock import patch

        # Use a unique target so a test can never overwrite the participant's login.
        with patch("device.TARGET", "RHM-Aanitalkoot/test-" + token_hex(16)):
            vault = Vault()
            try:
                vault.save(URL, REFRESH)
                self.assertEqual(vault.read(), (URL, REFRESH))
                vault.save(URL, ROTATED)
                self.assertEqual(vault.read(), (URL, ROTATED))
            finally:
                vault.clear()
            self.assertIsNone(vault.read())


class AutomaticTests(unittest.TestCase):
    def test_browser_exchanges_ticket_and_next_start_skips_browser(self):
        from unittest.mock import patch

        from worker import authorize

        browser, connect, vault = Mock(), Mock(), Memory()
        connect.return_value.post.side_effect = [FIRST, SECOND]

        def callback(server, browser, stop, exchange):
            browser(server)
            exchange("f" * 64)
            return True

        with patch("worker.login", callback):
            authorize(URL, vault, Mock(), Mock(), browser, connect)
        self.assertEqual(connect.call_args_list[0].args[1], "f" * 64)
        authorize(URL, vault, Mock(wait=Mock(return_value=False)), Mock(), browser, connect)
        browser.assert_called_once()
        self.assertEqual(vault.item, (URL, ROTATED))

    def sample(self):
        import base64
        import hashlib
        import io
        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as file:
            file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            file.writeframes(b"\0" * 48000)
        data = buf.getvalue()
        packet = dict(wav=base64.b64encode(data).decode(), sha256=hashlib.sha256(data).hexdigest())
        return packet, data

    def test_only_bounded_verified_wav_is_used(self):
        from worker import reference_audio

        packet, data = self.sample()
        self.assertEqual(reference_audio(packet), data)
        with self.assertRaises(ValueError):
            reference_audio(dict(packet, sha256="0" * 64))
        with self.assertRaises(ValueError):
            reference_audio(dict(packet, wav="%%%"))

    def test_one_start_recovers_then_processes_queue_and_removes_reference(self):
        from threading import Event
        from unittest.mock import patch

        from worker import run

        stop = Event()
        packet, data = self.sample()
        job = dict(
            id="a" * 64,
            lease="b" * 64,
            form="pass",
            text="Korhoselle.",
            lang="fi",
            steps=8,
            style="name",
            take=1,
        )
        device = Mock()
        device.post.return_value = packet
        device.claim.side_effect = [ConnectionError(), None, job, dict(job, id="c" * 64)]
        reports, paths = [], []

        def load(reference, report):
            self.assertEqual(reference.read_bytes(), data)
            paths.append(reference)
            return lambda job: [0.5, -0.5] * 6000

        def report(event):
            reports.append(event)
            if reports.count("sent") == 2:
                stop.set()

        with (
            patch("worker.authorize", return_value=device),
            patch("synthesis.load", load),
            patch.object(stop, "wait", return_value=False),
        ):
            run(URL, Memory(), lambda: True, stop, report, auto_retry=True)
        device.post.assert_called_once_with(action="reference")
        self.assertEqual(device.submit.call_count, 2)
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].exists())

    def test_generation_failure_retries_after_one_minute_only_if_enabled(self):
        for mode in ("recover", "stop", "disabled", "denied", "invalid"):
            with self.subTest(mode=mode):
                self._check_retry(mode)

    def _check_retry(self, mode):
        from threading import Event
        from unittest.mock import patch

        from worker import SetupError, run

        stop = Event()
        device = Mock()
        device.post.return_value = self.sample()[0]
        job = dict(
            id="a" * 64,
            lease="b" * 64,
            form="pass",
            text="Korhoselle.",
            lang="fi",
            steps=8,
            style="name",
            take=1,
        )
        if mode == "invalid":
            job["steps"] = 0
        device.claim.return_value = job
        if mode == "denied":
            device.claim.side_effect = PermissionError(403)
        failed = Mock(side_effect=RuntimeError("test"))
        success = Mock(return_value=[0.5, -0.5] * 6000)
        device.submit.side_effect = lambda *_: stop.set()

        def wait(seconds):
            self.assertEqual(seconds, 60)
            if mode == "stop":
                stop.set()
            return stop.is_set()

        with (
            patch("worker.authorize", return_value=device),
            patch("synthesis.load", side_effect=[failed, success]),
            patch.object(stop, "wait", side_effect=wait) as waiting,
        ):

            def start():
                run(URL, Memory(), lambda: True, stop, Mock(), auto_retry=mode != "disabled")

            if mode in ("disabled", "denied", "invalid"):
                with self.assertRaises(
                    dict(disabled=SetupError, denied=PermissionError, invalid=ValueError)[mode]
                ):
                    start()
                waiting.assert_not_called()
            else:
                start()
                waiting.assert_called_once_with(60)
            self.assertEqual(device.submit.call_count, int(mode == "recover"))
            self.assertEqual(device.claim.call_count, 2 if mode == "recover" else 1)


class CoordinatorRetryTests(unittest.TestCase):
    def test_lease_conflict_pause_and_backoff_are_distinct(self):
        from urllib.error import HTTPError

        from worker import _QueueSession, _rate_delay

        session = _QueueSession(
            Mock(),
            None,
            ready=Mock(),
            stop=Mock(),
            report=Mock(),
            controls=None,
            release_requested=None,
            auto_retry=True,
        )

        def failure(code):
            return HTTPError(URL, code, "", {}, None)

        self.assertEqual(session._retry_delay(ConnectionError()), 5)
        self.assertEqual(session._retry_delay(ConnectionError()), 10)
        self.assertEqual(session._retry_delay(failure(409)), 2)
        self.assertEqual(_rate_delay(failure(429)), 60)
        session.claim()
        self.assertEqual(session._retry_delay(failure(503)), 5)
        session.auto_retry = False
        session.next_check = 123
        self.assertEqual(session._retry_delay(failure(423)), 2)
        self.assertEqual(session.next_check, 0)
        with self.assertRaises(HTTPError):
            session._retry_delay(failure(503))

    def test_throttled_batch_retries_only_the_refused_upload(self):
        from threading import Event
        from urllib.error import HTTPError

        from worker import Stopped, _QueueSession

        stop = Event()
        device = Mock()
        report = Mock()
        session = _QueueSession(
            device,
            None,
            ready=Mock(),
            stop=stop,
            report=report,
            controls=None,
            release_requested=None,
            auto_retry=True,
        )

        def limited():
            return HTTPError(URL, 429, "", {"Retry-After": "7"}, None)

        device.submit.side_effect = [None, None, limited(), None] + [None] * 5
        stop.wait = Mock(return_value=False)
        for i in range(8):
            session.submit(i, bytes([i]))
        self.assertEqual(
            [call.args for call in device.submit.call_args_list],
            [(i, bytes([i])) for i in (0, 1, 2, 2, 3, 4, 5, 6, 7)],
        )
        stop.wait.assert_called_once_with(7)
        self.assertIn("429", report.call_args.args[0])
        device.post.side_effect = limited()
        stop.wait.return_value = True
        with self.assertRaises(Stopped):
            session._window()
        device.post.assert_called_once_with(action="claimWindow")
        session.auto_retry = False
        with self.assertRaises(Stopped):
            session._window()
        self.assertEqual(stop.wait.call_count, 3)

    def test_repeated_rate_limits_preserve_audio_without_general_retries(self):
        from threading import Event
        from unittest.mock import call
        from urllib.error import HTTPError

        from worker import _QueueSession

        device = Mock()
        stop = Event()
        stop.wait = Mock(return_value=False)
        session = _QueueSession(
            device,
            None,
            ready=Mock(),
            stop=stop,
            report=Mock(),
            controls=None,
            release_requested=None,
            auto_retry=False,
        )
        device.submit.side_effect = [
            HTTPError(URL, 429, "", {"Retry-After": "9"}, None),
            HTTPError(URL, 429, "", {"Retry-After": "3"}, None),
            None,
            TimeoutError(),
        ]
        job = {"id": "test", "lease": "lease"}
        session.submit(job, b"pcm")
        self.assertEqual(stop.wait.call_args_list, [call(9), call(3)])
        self.assertEqual(device.submit.call_args_list, [call(job, b"pcm")] * 3)
        with self.assertRaises(TimeoutError):
            session.submit(job, b"next")
        self.assertEqual(device.submit.call_count, 4)

    def test_saved_login_waits_for_retry_after_before_starting(self):
        from threading import Event
        from urllib.error import HTTPError

        from worker import authorize

        vault = Memory()
        vault.save(URL, REFRESH)
        stop = Event()
        stop.wait = Mock(return_value=False)
        connect = Mock()
        connect.return_value.post.side_effect = [
            HTTPError(URL, 429, "", {"Retry-After": "8"}, None),
            SECOND,
        ]
        authorize(URL, vault, stop, Mock(), connect=connect)
        stop.wait.assert_called_once_with(8)
        self.assertEqual(vault.read(), (URL, ROTATED))

    def test_large_utf8_window_uses_version_only_and_rejects_oversized_responses(self):
        import io
        import json

        from session import _checked_window
        from worker import Connection

        connection = Connection(URL, ACCESS)
        import updates

        self.assertEqual(updates.BASE, "1.1.11")
        self.assertIn(("User-Agent", "RHM-Aanitalkoot/1.1.11"), connection.opener.addheaders)
        connection.opener = Mock()
        jobs = [
            dict(
                id=f"{i:064x}",
                lease="b" * 64,
                text="ä" * 400,
                steps=4,
                form="sentence",
                lang="fi",
                style="flow",
                take=1,
            )
            for i in range(256)
        ]
        body = json.dumps({"tasks": jobs}, ensure_ascii=False).encode()
        self.assertGreater(len(body), 65536)
        response = io.BytesIO(body)
        response.status = 200
        connection.opener.open.return_value = response
        self.assertEqual(
            _checked_window(lambda: connection.post(action="claimWindow")["tasks"]), jobs
        )
        request = connection.opener.open.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"action": "claimWindow"})
        response = io.BytesIO(b" " * 1048577)
        response.status = 200
        connection.opener.open.return_value = response
        with self.assertRaisesRegex(ValueError, "Invalid response"):
            connection.post(action="claimWindow")

    def test_required_update_is_not_a_network_retry_or_a_logout(self):
        from urllib.error import HTTPError

        from worker import Connection, UpdateRequired

        connection = Connection(URL, ACCESS)
        connection.opener = Mock()
        connection.opener.open.side_effect = HTTPError(URL, 412, "", {}, None)
        with self.assertRaisesRegex(UpdateRequired, "Päivitä nyt"):
            connection.post(action="claimWindow")
        connection.opener.open.assert_called_once()

    def test_match_pause_resumes_without_error_retry_and_respects_local_pause(self):
        from threading import Event

        from worker import _QueueSession

        device = Mock()
        controls = Mock()
        controls.allow.return_value = True
        ready = Mock(return_value=True)
        session = _QueueSession(
            device,
            None,
            ready=ready,
            stop=Event(),
            report=Mock(),
            controls=controls,
            release_requested=None,
            auto_retry=False,
        )
        device.post.side_effect = [
            {"mode": "running", "claimWindow": True},
            {"mode": "paused", "pauseReason": "match", "claimWindow": True},
            {"mode": "running", "claimWindow": True},
        ]
        self.assertTrue(session.permitted())
        session.next_check = 0
        self.assertFalse(session.permitted())
        self.assertTrue(session.should_release())
        self.assertIn("ottelun", session.pause_message())
        ready.return_value = False
        session.next_check = 0
        self.assertFalse(session.permitted())
        self.assertNotIn("ottelun", session.pause_message())
        ready.return_value = True
        self.assertTrue(session.permitted())
        self.assertEqual(device.post.call_count, 3)


class StandbyTests(unittest.TestCase):
    def setUp(self):
        self.vault = Memory()
        self.vault.save(URL, REFRESH)
        self.id = "35e990cc-0402-4c8f-ab3b-29dd9207277d"

    def test_role_probe_is_read_only_and_strict(self):
        from unittest.mock import patch
        import worker

        with patch("worker.Connection") as connection:
            post = connection.return_value.post
            post.return_value = {"admin": True, "device": self.id}
            self.assertEqual(worker.capabilities(URL, self.vault), post.return_value)
            post.assert_called_once_with(action="capabilities")
            self.assertEqual(self.vault.read(), (URL, REFRESH))
            for invalid in [{"admin": 1, "device": self.id}, {"admin": True, "device": ""}, {}]:
                post.return_value = invalid
                with self.assertRaises(ValueError):
                    worker.capabilities(URL, self.vault)
            with self.assertRaises(ValueError):
                worker.capabilities("https://example.test", self.vault)
            self.assertEqual(post.call_count, 4)

    def test_standby_rejects_replaced_device_and_missing_permission_without_login(self):
        from threading import Event
        from unittest.mock import patch
        import worker

        with patch("worker.login") as login, patch("worker.Connection") as connection:
            post = connection.return_value.post
            for reply in [{"admin": False, "device": self.id},
                          {"admin": True, "device": self.id.replace("35", "45")}]:
                post.return_value = reply
                with self.assertRaises(PermissionError):
                    worker.run(URL, self.vault, lambda: True, Event(), Mock(),
                               private_only=True, standby_device=self.id)
            self.vault.clear()
            with self.assertRaises(PermissionError):
                worker.run(URL, self.vault, lambda: True, Event(), Mock(),
                           private_only=True, standby_device=self.id)
            login.assert_not_called()
            self.assertEqual(post.call_count, 2)

    def test_renewal_must_keep_the_authorized_device(self):
        connect = Mock()
        connect.return_value.post.return_value = dict(SECOND, device=self.id.replace("35", "45"))
        device = Device(URL, "", self.vault, connect, expected_device=self.id)
        with self.assertRaises(PermissionError):
            device.post(action="claim", scope="private")
        connect.return_value.post.assert_called_once_with(action="refresh")

    def test_standby_polls_private_only_and_releases_after_last_take(self):
        from unittest.mock import patch
        from threading import Event
        import worker

        job = dict(id="a"*64, lease="b"*64, text="Maali!", form="sentence", lang="fi",
                   steps=4, take=1, style="goal", private={"seed": 123, "flowSteps": 7})
        stop = Event()
        device = Mock()
        controls = Mock()
        device.post.side_effect = [
            {"mode": "running", "claimWindow": True}, {"task": None}, {"task": job},
            {"task": job}, {"task": None},
        ]
        session = worker._QueueSession(device, Mock(), ready=lambda: True, stop=stop,
                                       report=Mock(), controls=controls, release_requested=None,
                                       auto_retry=False, private_only=True, standby=True)
        session.load_renderer = Mock(return_value=lambda _: [0.5, -0.5]*6000)
        session.unload = Mock()
        waits = []

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 5:
                session.load_renderer.assert_not_called()
            if len(waits) == 10:
                stop.set()
            return stop.is_set()

        with patch.object(stop, "wait", wait):
            session.run()
        self.assertEqual(waits, [1]*10)
        session.load_renderer.assert_called_once()
        session.unload.assert_called_once()
        self.assertEqual(device.submit.call_count, 2)
        self.assertEqual([x.kwargs for x in device.post.call_args_list[1:]],
                         [{"action": "claim", "scope": "private"}]*4)

    def test_remembered_permission_handles_throttling_and_revocation_without_shared_work(self):
        from threading import Event
        from urllib.error import HTTPError
        from unittest.mock import patch
        import worker

        stop = Event()
        with patch("worker.Connection") as connection, patch("worker.login") as login, \
                patch.object(stop, "wait", return_value=False) as wait, \
                patch.object(worker._QueueSession, "load_renderer") as load:
            post = connection.return_value.post
            post.side_effect = [
                {"device": self.id, "admin": True}, dict(SECOND, device=self.id),
                {"mode": "running", "claimWindow": True},
                HTTPError(URL, 429, "", {"Retry-After": "9"}, None),
                PermissionError(403),
            ]
            controls = Mock(directory=None)
            with self.assertRaises(worker.SetupError):
                worker.run(URL, self.vault, lambda: True, stop, Mock(), controls,
                           private_only=True, standby_device=self.id)
            wait.assert_called_once_with(9)
            login.assert_not_called()
            load.assert_not_called()
            self.assertEqual([x.kwargs for x in post.call_args_list], [
                {"action": "capabilities"}, {"action": "refresh"}, {"action": "status"},
                {"action": "claim", "scope": "private"}, {"action": "claim", "scope": "private"},
            ])
