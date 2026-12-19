import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import uninstall


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "app"
        self.data = Path(tmp.name) / "RHM-Aanitalkoot"
        self.model = self.root / "models" / ("a" * 40)
        self.model.mkdir(parents=True)
        self.data.mkdir()
        self.lock = Mock()
        active = patch("uninstall.signal_running", return_value=self.lock)
        self.running = active.start()
        self.addCleanup(active.stop)
        login = patch("uninstall.clear_login")
        self.login = login.start()
        self.addCleanup(login.stop)

    def test_files(self):
        for file in (
            "asennus.log",
            "remote-generation.json",
            "limits.tmp",
            "limits.json",
            "counts.sqlite",
            "resources.sqlite",
            "resources.sqlite-wal",
            "counts.sqlite-shm",
            "running.lock",
            "aanitalkoot-abc12345/voice.wav",
        ):
            path = self.data / file
            path.parent.mkdir(exist_ok=True)
            path.touch()
        for file in (
            ".venv/bin/python",
            "__pycache__/cached",
            ".aanitalkoot-updates/1.1.0/device.py",
            "koe-abc12345/pass.wav",
            "koe-abc12345/sentence.wav",
        ):
            path = self.root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.model / "model.safetensors").touch()
        (self.root / "own.wav").touch()
        uninstall.cleanup(self.root, self.data)
        self.login.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [self.root / "own.wav"])
        self.assertFalse(self.data.exists())

    def test_active(self):
        self.running.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            uninstall.cleanup(self.root, self.data)
        self.login.assert_not_called()
        self.assertTrue(self.model.exists())

    def test_locked_vault(self):
        self.login.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            uninstall.cleanup(self.root, self.data)
        self.assertTrue(self.model.exists())

    @unittest.skipIf(uninstall.WINDOWS, "Requires unprivileged symlinks")
    def test_external(self):
        outside = self.data.parent / "other"
        outside.mkdir()
        (outside / "pass.wav").touch()
        (self.root / "koe-abc12345").symlink_to(outside)
        (self.model / "external").symlink_to(outside)
        (self.root / "models" / ("b" * 40)).symlink_to(outside)
        uninstall.cleanup(self.root, self.data)
        self.assertTrue((outside / "pass.wav").exists())

    @unittest.skipIf(uninstall.WINDOWS, "Requires unprivileged symlinks")
    def test_data_link(self):
        self.data.rmdir()
        self.data.symlink_to(self.model)
        with self.assertRaises(OSError):
            uninstall.cleanup(self.root, self.data)
        self.login.assert_not_called()
