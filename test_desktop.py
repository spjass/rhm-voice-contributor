import unittest
from unittest.mock import Mock, patch

import desktop
from client import endpoint
from device import SERVERS, KeyringVault
from synthesis import accelerator


class DesktopTests(unittest.TestCase):
    def test_metal(self):
        torch = Mock()
        with patch("sys.platform", "darwin"):
            torch.backends.mps.is_available.return_value = True
            self.assertEqual(accelerator(torch)[0], "mps")
            torch.backends.mps.is_available.return_value = False
            with self.assertRaises(RuntimeError):
                accelerator(torch)

    def test_cuda(self):
        torch = Mock()
        with patch("sys.platform", "linux"):
            torch.cuda.is_available.return_value = True
            self.assertEqual(accelerator(torch)[0], "cuda")
            torch.cuda.is_available.return_value = False
            with self.assertRaises(RuntimeError):
                accelerator(torch)

    def test_keyring(self):
        vault = KeyringVault.__new__(KeyringVault)
        vault.api = Mock()
        vault.api.get_password.return_value = None
        self.assertIsNone(vault.read())
        url = endpoint(SERVERS[0])
        vault.save(url, "a" * 64)
        vault.api.get_password.return_value = vault.api.set_password.call_args.args[2]
        self.assertEqual(vault.read(), (url, "a" * 64))
        vault.clear()
        vault.api.delete_password.assert_called_once()

    @unittest.skipIf(desktop.WINDOWS, "Unix only")
    def test_mac_idle_and_power(self):
        with patch.object(desktop, "MAC", True), patch.object(desktop, "output") as output:
            output.return_value = '"HIDIdleTime" = 300000000000'
            self.assertTrue(desktop.idle())
            output.return_value = "Now drawing from 'AC Power'"
            self.assertTrue(desktop.on_ac())
            output.side_effect = OSError()
            self.assertFalse(desktop.idle())
            self.assertFalse(desktop.on_ac())

    @unittest.skipIf(desktop.WINDOWS, "Unix only")
    def test_x11_idle(self):
        with (
            patch.object(desktop, "MAC", False),
            patch.object(desktop, "HAS_IDLE", True),
            patch.object(desktop, "output") as output,
        ):
            output.return_value = "299999"
            self.assertFalse(desktop.idle())
            output.return_value = "300000"
            self.assertTrue(desktop.idle())


class RendererTests(unittest.TestCase):
    def test_reference_features_are_reused_only_for_one_renderer(self):
        from client import prompt
        from synthesis import cached_generator

        tts = Mock()
        tts.build_prompt_cache.side_effect = [{"ref": 1}, {"ref": 2}]
        tts.generate_with_prompt_cache.return_value = ("wave", None, None)
        render = cached_generator(tts, "first.wav")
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
        self.assertEqual(render(job), "wave")
        render(dict(job, text="Aallolle."))
        tts.build_prompt_cache.assert_called_once_with(reference_wav_path="first.wav")
        cached_generator(tts, "second.wav")(dict(job, form="sentence", style="flow", steps=4))
        calls = [c.kwargs for c in tts.generate_with_prompt_cache.call_args_list]
        self.assertEqual(calls[0]["target_text"], prompt(job))
        self.assertIs(calls[0]["prompt_cache"], calls[1]["prompt_cache"])
        self.assertIsNot(calls[1]["prompt_cache"], calls[2]["prompt_cache"])
        self.assertEqual([c["inference_timesteps"] for c in calls], [8, 8, 4])
