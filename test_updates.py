"""End-to-end update tests with disposable keys, an isolated installation and no network."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import launcher
import updates
from update_panel import UpdatePanel


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "test installation"
        self.root.mkdir()
        self.slots = self.root / ".aanitalkoot-updates"
        self.key = Ed25519PrivateKey.generate()
        self.source = updates.ROOT
        self.enterContext(
            patch.multiple(
                updates,
                BASE="1.0.0",
                ROOT=self.root,
                SLOTS=self.slots,
                PUBLIC_KEY=self.key.public_key().public_bytes_raw(),
            )
        )
        self.data = {
            name: (self.source / name).read_bytes() for name in updates.COMMON + updates.WIN
        }
        for name, data in self.data.items():
            (self.root / name).write_bytes(data)
        self.data["device.py"] += b"\n# change\n"
        self.fetch = self.enterContext(
            patch("updates.download", side_effect=lambda url, limit: self.data[url.split("/")[-1]])
        )

    def signed(self, number="1.0.1", extra=None):
        info = dict(
            version=number,
            notes="Korjaus",
            commit="a" * 40,
            files={k: updates.digest(v) for k, v in self.data.items()},
        )
        if extra:
            info["files"][extra] = "f" * 64
        payload = json.dumps(info).encode()
        return self.key.sign(updates.DOMAIN + payload).hex().encode() + b"\n" + payload

    def test_only_changes_download_and_activation_is_separate(self):
        for files in (updates.COMMON, updates.COMMON + updates.WIN):
            with self.subTest(files=files), patch.object(updates, "FILES", files):
                self.fetch.reset_mock()
                number = updates.stage(self.signed(), updates.BASE)
                self.fetch.assert_called_once_with("a" * 40 + "/device.py", updates.MAX_FILE)
                self.assertEqual(launcher.selected(), updates.BASE)
                updates.write_marker(self.slots / "active", number)
                self.assertEqual(launcher.selected(), number)
                (updates.directory(number) / "device.py").write_text("damaged")
                self.assertEqual(launcher.selected(), updates.BASE)
                shutil.rmtree(self.slots)

    def test_invalid_signature_and_downgrade_never_download(self):
        with self.assertRaises(InvalidSignature):
            updates.stage(self.signed().replace(b"Korjaus", b"Invalid"), updates.BASE)
        for raw in [
            self.signed("1.0.0"),
            self.signed("0.9.9"),
            self.signed("../1"),
            self.signed(extra="../model"),
        ]:
            with self.assertRaises(ValueError):
                updates.stage(raw, updates.BASE)
        self.fetch.assert_not_called()

    def test_corrupt_or_interrupted_download_cannot_activate(self):
        for bad in (b"bad", OSError("offline")):
            self.fetch.side_effect = None
            if isinstance(bad, Exception):
                self.fetch.side_effect = bad
            self.fetch.return_value = bad
            with self.assertRaises((ValueError, OSError)):
                updates.stage(self.signed(), updates.BASE)
            self.assertFalse((self.slots / "1.0.1").exists())
            self.assertEqual(launcher.selected(), updates.BASE)

    def test_real_process_switch_and_rollback(self):
        # Exercise the packaged entry point, including paths with spaces, without Tk or a GPU.
        shutil.copy(self.source / "launcher.py", self.root)
        code = (self.source / "updates.py").read_text() + '\nBASE = "1.0.0"\n'
        (self.root / "updates.py").write_text(
            code + "\nPUBLIC_KEY = " + repr(updates.PUBLIC_KEY) + "\n"
        )
        (self.root / "desktop.py").write_text("def signal_running(): return True\n")
        (self.root / "contributor.pyw").write_text(
            'import updates\nif not updates.marker("failed"):\n'
            '    updates.write_marker(updates.SLOTS/"pending","1.0.1")\n'
            "    raise SystemExit(updates.RESTART)\n"
            'updates.write_marker(updates.SLOTS/"restored","1")\n'
        )
        for ok in (False, True):
            self.data["contributor.pyw"] = (
                b'import updates\nupdates.write_marker(updates.SLOTS/"active",installed_version)\n'
                if ok
                else b"raise SystemExit(1)\n"
            )
            updates.stage(self.signed(), updates.BASE)
            subprocess.run(
                [sys.executable, str(self.root / "launcher.py")],
                cwd=self.root,
                check=True,
                timeout=15,
            )
            self.assertEqual(launcher.selected(), "1.0.1" if ok else updates.BASE)
            self.assertEqual(updates.marker("restored"), "" if ok else "1")
            shutil.rmtree(self.slots)

    def test_automatic_update_waits_for_idle_and_never_retries_failed_boot(self):
        panel = UpdatePanel.__new__(UpdatePanel)
        panel.app = Mock(ended=False, closing=False, running=False, signing_out=False)
        panel.auto = Mock()
        panel.auto.get.return_value = True
        panel.status = Mock()
        panel.requested = panel.busy = False
        panel.release = ({"version": "1.0.1"}, b"")
        panel.ready = panel.after_id = None
        panel.schedule()
        panel.app.root.after.assert_called_once_with(30000, panel.advance)
        panel.app.running = True
        panel.background = Mock()
        panel.advance()
        panel.background.assert_not_called()
        panel.app.running = False
        updates.write_marker(self.slots / "failed", "1.0.1")
        panel.app.root.after.reset_mock()
        panel.schedule()
        panel.app.root.after.assert_not_called()

    def test_preserve_last_known_good_and_ignore_unknown_files(self):
        for number in ("1.0.1", "1.0.2", "1.0.3"):
            updates.stage(self.signed(number), updates.BASE)
        updates.write_marker(self.slots / "previous", "1.0.2")
        other = self.slots / "1.0.0"
        other.mkdir()
        (other / "unknown.txt").touch()
        launcher.prune("1.0.3")
        self.assertFalse((self.slots / "1.0.1").exists())
        self.assertTrue((other / "unknown.txt").exists())
        for number in ("1.0.2", "1.0.3"):
            updates.validate(number)

    def test_manual_choice_and_pauses_gate_restarts(self):
        panel = UpdatePanel.__new__(UpdatePanel)
        panel.app = Mock(ended=False, closing=False, running=True, signing_out=False)
        panel.auto = Mock()
        panel.auto.get.return_value = False
        panel.status = Mock()
        panel.requested = panel.busy = False
        panel.release = ({"version": "1.0.1"}, b"")
        panel.ready = "1.0.1"
        panel.after_id = None
        panel.toggle()
        self.assertEqual(updates.marker("manual"), "1")
        panel.app.root.after.assert_not_called()
        panel.manual()
        panel.app.close.assert_not_called()
        panel.app.running = False
        panel.app.signing_out = True
        panel.advance()
        panel.app.close.assert_not_called()
        panel.app.signing_out = False
        panel.advance()
        panel.app.close.assert_called_once()
        self.assertEqual(updates.marker("pending"), "1.0.1")
