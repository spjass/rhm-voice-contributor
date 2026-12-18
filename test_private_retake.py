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
