"""Private synthesis uses one verified job and one isolated random seed."""

import io
import json
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from client import validate_job
from session import _checked_window
from synthesis import cached_generator
from worker import Connection


class PrivateRetakes(unittest.TestCase):
    def setUp(self):
        self.shared = dict(
            id="a" * 64, lease="b" * 64, text="Maali!", form="sentence",
            lang="fi", steps=4, take=1, style="goal",
        )
        self.job = dict(self.shared, private={"seed": 123, "flowSteps": 7})

    def test_strict_singleton(self):
        for value in (None, {}, {"seed": 1}, {"seed": 1, "flowSteps": 4, "other": 1}):
            with self.assertRaises(ValueError):
                validate_job(dict(self.job, private=value))
        for key, limit in (("seed", 2147483647), ("flowSteps", 99)):
            for invalid in (False, 1.0, "1", 0, limit + 1):
                with self.assertRaises(ValueError):
                    validate_job(dict(self.job, private={**self.job["private"], key: invalid}))
        self.assertEqual(_checked_window(lambda: [self.job]), [self.job])
        with self.assertRaises(ValueError):
            _checked_window(lambda: [self.job, dict(self.shared, id="f" * 64)])

    def test_seed_and_flow_steps(self):
        for device in ("cuda", "mps"):
            model = Mock(device=device)
            model.generate_with_prompt_cache.return_value = ("wave", None, None)
            torch = MagicMock()
            torch.device.return_value.type = device
            with patch.dict(sys.modules, torch=torch):
                generate = cached_generator(model, "ref.wav")
                self.assertEqual(generate(self.job), "wave")
                torch.manual_seed.assert_called_once_with(123)
                torch.random.fork_rng.assert_called_once_with(device_type=device, devices=[0])
                with self.assertRaises(ValueError):
                    generate.batch([self.job, self.shared])
                model.generate_with_prompt_cache.return_value = (Mock(), None, None)
                self.assertEqual(len(generate.batch([self.job])), 1)
                model.generate_with_prompt_cache.return_value = ("wave", None, None)
                self.assertEqual(model.generate_with_prompt_cache.call_args.kwargs["inference_timesteps"], 7)
                self.assertEqual(generate(self.shared), "wave")
                self.assertEqual(model.generate_with_prompt_cache.call_args.kwargs["inference_timesteps"], 12)

    def test_transport(self):
        with patch("worker.build_opener"):
            conn = Connection("https://example.test", "a" * 64)
        with patch.object(conn, "open") as send:
            for body, steps in ((self.job, "7"), (self.shared, "12")):
                send.return_value = io.BytesIO(b'{"accepted":true}')
                send.return_value.status = 200
                conn.submit(body, b"xyz")
                req = send.call_args.args[0]
                self.assertEqual(req.get_header("X-voice-private"), "retakes-v1")
                self.assertEqual(req.get_header("X-voice-inference-steps"), steps)
                self.assertEqual(set(json.loads(req.data)), {"id", "lease", "pcm", "action"})

    def session(self, private_only):
        from worker import _QueueSession

        return _QueueSession(
            Mock(), None, ready=Mock(), stop=Mock(), report=Mock(), controls=None,
            release_requested=None, auto_retry=True, private_only=private_only,
        )

    def test_private_mode_claims_only_own_work_when_empty_or_ready(self):
        session = self.session(True)
        for job in (None, self.job):
            jobs = [] if job is None else [job]
            session.device.post.return_value = {"tasks": jobs}
            self.assertEqual(session._window(), jobs)
            session.device.post.assert_called_with(action="claimWindow", scope="private")
            session.device.post.return_value = {"task": job}
            self.assertEqual(session.claim(), job)
            session.device.post.assert_called_with(action="claim", scope="private")
        session.device.claim.assert_not_called()

    def test_private_mode_rejects_shared_jobs_and_unsupported_servers(self):
        from worker import HTTPError, SetupError

        session = self.session(True)
        for claim in (session.claim, session._window):
            session.device.post.return_value = {"tasks": [self.shared], "task": self.shared}
            with self.assertRaises(SetupError):
                claim()
            for error in (HTTPError("", 400, "", {}, None), PermissionError(403)):
                session.device.post.side_effect = error
                with self.assertRaises(SetupError):
                    claim()
            session.device.post.side_effect = None
        self.assertEqual(session.device.post.call_count, 6)
        session.device.claim.assert_not_called()

    def test_normal_window_accepts_either_type_without_a_scope(self):
        session = self.session(False)
        for job in (self.shared, self.job):
            session.device.post.return_value = {"tasks": [job]}
            self.assertEqual(session._window(), [job])
            session.device.post.assert_called_with(action="claimWindow")

    def test_tk_choice_controls_the_actual_claim_body(self):
        import runpy
        import tempfile
        import tkinter as tk
        from pathlib import Path
        from threading import Event

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        cls = runpy.run_path(str(Path(__file__).with_name("contributor.pyw")))["Contributor"]
        conn = Connection("https://example.test", "a" * 64)
        requests = []
        claimed = Event()

        def answer(req, timeout):
            body = json.loads(req.data)
            if body["action"] == "claimWindow":
                requests.append(body)
                claimed.set()
                app.stop.wait(5)
            result = io.BytesIO(b'{"mode":"running","claimWindow":true,"tasks":[]}')
            result.status = 200
            return result

        tmp = self.enterContext(tempfile.TemporaryDirectory())
        with (
            patch.dict(
                cls.__init__.__globals__,
                data_dir=lambda: Path(tmp),
                KeyringVault=Mock(return_value=Mock(read=lambda: ("https://example.test", "abc"))),
                WINDOWS=False,
            ),
            patch("dashboard.Thread"),
            patch("dashboard.Controls.allow", return_value=True),
            patch.object(cls, "check_campaign"),
            patch("worker.capabilities") as capabilities,
            patch.object(conn, "open", side_effect=answer),
            patch("worker._connect", return_value=conn),
            patch("worker.reference_audio", return_value=b"test"),
        ):
            device = "7feaf3a1-a0ed-42f3-a633-4c18c7dc49d9"
            capabilities.return_value = {"admin": False, "device": device}
            app = cls(root)

            def finish_check():
                app.thread.join(3)
                while not app.events.empty():
                    app._handle_event(app.events.get_nowait())

            self.assertFalse(app.choices.grid_info())
            finish_check()
            self.assertFalse(app.choices.grid_info())
            self.assertFalse(app.remote_box.grid_info())
            self.assertTrue(app.start_button.instate(["!disabled"]))
            capabilities.return_value = {"admin": True, "device": device}
            app.restore()
            finish_check()
            self.assertTrue(app.choices.grid_info())
            self.assertTrue(app.remote_box.grid_info())
            self.addCleanup(app.totals.db.close)
            self.addCleanup(app.dashboard.history.db.close)
            self.addCleanup(app.stop.set)
            self.assertTrue(app.start_button.instate(["disabled"]))
            app.start()
            self.assertFalse(app.running)
            for mode, title, payload in (
                ("private", "Vain omat generoinnit", {"scope": "private"}),
                ("shared", "Yhteinen jono", {}),
            ):
                app.modes[mode].invoke()
                app.start_button.invoke()
                self.assertTrue(claimed.wait(5), list(app.events.queue))
                self.assertEqual(bool(app.dashboard.bar.grid_info()), mode == "shared")
                self.assertEqual(requests.pop(), {"action": "claimWindow", **payload})
                self.assertTrue(app.mode_label.grid_info())
                self.assertIn(title, app.mode_label.cget("text"))
                claimed.clear()
                app.pause_button.invoke()
                self.assertTrue(app.paused.is_set())
                self.assertIn(title, app.mode_label.cget("text"))
                app.stop_button.invoke()
                app.thread.join(5)
                self.assertFalse(app.thread.is_alive())
                finish_check()
                finish_check()
                self.assertFalse(app.mode_label.grid_info())
                self.assertTrue(app.start_button.instate(["disabled"]))

            with patch("worker.run") as run:
                app.remote_box.invoke()
                finish_check()
                finish_check()
                run.assert_called_once()
                self.assertEqual(run.call_args.kwargs["standby_device"], device)
                self.assertTrue(run.call_args.kwargs["private_only"])
                self.assertFalse(app.running)
                run.reset_mock()
                app.restore(resume=True)
                finish_check()
                finish_check()
                finish_check()
                run.assert_called_once()
                run.reset_mock()
                capabilities.return_value = {"admin": True, "device": "another-device"}
                app.restore(resume=True)
                finish_check()
                run.assert_not_called()
                self.assertFalse(app.remote.get())
                capabilities.side_effect = PermissionError(403)
                app.restore(resume=True)
                finish_check()
                run.assert_not_called()
                self.assertFalse(app.choices.grid_info())
                self.assertFalse(app.remote_box.grid_info())
                capabilities.side_effect = None
                capabilities.return_value = {"admin": True, "device": device}
                app.restore()
                finish_check()
                self.assertTrue(app.remote.get())
                app.remote_box.invoke()
                self.assertFalse(app.permission.exists())
                app.restore(resume=True)
                finish_check()
                run.assert_not_called()

                app.vault.read = Mock(return_value=None)
                app.restore()
                self.assertFalse(app.choices.grid_info())
                self.assertEqual(app.start_button.cget("text"), "Kirjaudu selaimessa")
                with patch("worker.authorize") as pair:
                    app.start_button.invoke()
                    finish_check()
                    pair.assert_called_once()
                    run.assert_not_called()
                self.assertFalse(app.running)
                app.vault.read.return_value = ("https://example.test", "abc")
                app.restore()
                finish_check()
                started = Event()

                def wait_for_stop(*args, **kwargs):
                    started.set()
                    app.stop.wait(2)

                run.side_effect = wait_for_stop
                app.remote_box.invoke()
                self.assertTrue(started.wait(2))
                self.assertTrue(app.permission.exists())
                app.stop_button.invoke()
                finish_check()
                finish_check()
                self.assertFalse(app.permission.exists())
                self.assertFalse(app.running)
                run.assert_called_once()
