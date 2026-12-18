import hashlib
import io
import json
import unittest
from unittest.mock import Mock, patch

import desktop
import synthesis
from client import endpoint
from device import SERVER, KeyringVault
from synthesis import accelerator


class DesktopTests(unittest.TestCase):
    def test_manage_devices_opens_plain_account_url_without_pairing(self):
        import runpy
        from pathlib import Path

        contributor = runpy.run_path(str(Path(__file__).with_name("contributor.pyw")))[
            "Contributor"
        ]
        app = Mock()
        url = "https://retrohockeymanager.net/voice-contributor"
        with patch("webbrowser.open", return_value=True) as launch:
            contributor.manage_devices(app)
            launch.assert_called_once_with(url)
            app.status.set.assert_not_called()
            launch.return_value = False
            contributor.manage_devices(app)
            app.status.set.assert_called_once_with(f"Avaa selaimessa {url}")

    def test_streamed_weights(self):
        header = (
            json.dumps(
                {
                    name: {"shape": [1], "data_offsets": [start, start + 2], "dtype": "BF16"}
                    for name, start in [("second", 2), ("first", 0)]
                }
            )
            .encode()
            .ljust(71496)
        )
        raw = len(header).to_bytes(8, "little") + header + b"abcd"
        torch = Mock()

        def read(data):
            with patch("pathlib.Path.open", return_value=io.BytesIO(data)):
                return synthesis._stream_weights(torch, "cuda", Mock())

        with patch.multiple(
            synthesis,
            _HEADER_SHA=hashlib.sha256(header).hexdigest(),
            _WEIGHTS_SHA=hashlib.sha256(raw).hexdigest(),
        ):
            with self.assertRaises(synthesis.ModelIntegrityError):
                read(raw[:8] + b"!" + raw[9:])
            torch.frombuffer.assert_not_called()
            self.assertEqual(list(read(raw)), ["first", "second"])
            self.assertEqual([c.args[0] for c in torch.frombuffer.call_args_list], [b"ab", b"cd"])
            for bad in (raw[:-1], raw[:-1] + b"!", raw + b"!"):
                with self.assertRaises(synthesis.ModelIntegrityError):
                    read(bad)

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
        url = endpoint(SERVER)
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
        delivery = dict(emotion="tense", intensity=4, tempo="fast")
        render(dict(job, text="Aallolle.", direction=delivery))
        tts.build_prompt_cache.assert_called_once_with(reference_wav_path="first.wav")
        cached_generator(tts, "second.wav")(dict(job, form="sentence", style="flow", steps=4))
        calls = [c.kwargs for c in tts.generate_with_prompt_cache.call_args_list]
        self.assertEqual(calls[0]["target_text"], prompt(job))
        self.assertIn("jännittynyt, voimakkuus 4/5 ja puhetahti nopea.", calls[1]["target_text"])
        self.assertIs(calls[0]["prompt_cache"], calls[1]["prompt_cache"])
        self.assertIsNot(calls[1]["prompt_cache"], calls[2]["prompt_cache"])
        self.assertEqual([c["inference_timesteps"] for c in calls], [12, 12, 12])


class ModelProcessTests(unittest.TestCase):
    """Run the actual worker protocol against a tiny local model double."""

    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path
        from threading import Event

        import windows
        from resources_local import Controls

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "ä test"
        self.root.mkdir()
        for name in ("windows.py", "client.py", "session.py"):
            shutil.copyfile(Path(windows.__file__).with_name(name), self.root / name)
        self.enterContext(patch.object(windows, "__file__", str(self.root / "windows.py")))
        self.events = []
        self.controls = Controls(self.root)
        self.stop = Event()
        self.worker = windows.ModelProcess(self.controls, self.stop, self.events.append)
        self.addCleanup(self.worker.close)
        (self.root / "synthesis.py").write_text("""
import os
def load(reference,report,controls):
    controls.name="Fake GPU"
    report("Ladataan mallia")
    if reference.name=="crash":
        os._exit(37)
    if reference.name=="memory":
        raise RuntimeError("CUDA out of memory: secret")
    if reference.name=="wait":
        import time
        time.sleep(20)
    os.write(1,b"native progress")
    controls.memory=lambda:123
    def render(job):
        if isinstance(job,list):
            return [render(item) for item in job]
        assert job["lease"]=="0"*64 and len(job["id"])==64 and job["id"]!="a"*64
        if job["text"]=="private":
            assert job["private"]=={"seed":123,"flowSteps":7}
        if job["text"]=="pending":
            return None
        if job["text"]=="crash":
            os._exit(38)
        pairs=18000 if job["text"]=="larger" else 2400
        return [controls.values["cpu"] / 100, -0.5]*pairs
    return render
""")

    def test_private_recipe_survives_isolated_transport_without_lease_keys(self):
        self.worker.start(self.root / "sample")
        job = dict(id="a"*64, lease="b"*64, text="private", private={"seed":123, "flowSteps":7})
        self.assertEqual(len(self.worker.render(job)), 4800)

    def test_multiple_clips_in_isolated_process(self):
        self.worker.start(self.root / "sample")
        # Combined frames exceed the previous 20.8 MB pipe limit.
        jobs = [dict(text="larger", id=f"{i:064x}", lease="b" * 64) for i in range(256)]
        self.assertEqual([len(x) for x in self.worker.render(jobs)], [36000] * 256)
        self.assertEqual(len(self.worker.render(dict(text="ok"))), 4800)

    def test_unfinished_clip_survives_windows_pipe(self):
        self.worker.start(self.root / "sample")
        pending, ready = self.worker.render([dict(text="pending"), dict(text="ok")])
        self.assertIsNone(pending)
        self.assertEqual(len(ready), 4800)

    def test_native_exit_during_load_is_recoverable(self):
        from session import GenerationError

        with self.assertRaisesRegex(GenerationError, "Ladataan mallia.*0x00000025"):
            self.worker.start(self.root / "crash")
        self.worker.close()
        self.assertIsNone(self.controls.model_process)
        self.assertIsNone(self.controls.memory)

    def test_job_crash_and_live_limit_changes(self):
        from session import GenerationError

        self.worker.start(self.root / "ok")
        self.assertEqual(self.controls.name, "Fake GPU")
        self.assertEqual(self.controls.memory(), 123)
        for cpu in (50, 100):
            self.controls.values["cpu"] = cpu
            audio = self.worker.render(dict(id="a", lease="b", text="ok"))
            self.assertEqual(len(audio), 4800)
            self.assertEqual(audio[0], cpu / 100)
        with self.assertRaisesRegex(GenerationError, "0x00000026"):
            self.worker.render(dict(text="crash"))

    def test_memory_error_does_not_expose_debug_text(self):
        from session import GenerationError

        with self.assertRaisesRegex(GenerationError, "GPU-muisti") as caught:
            self.worker.start(self.root / "memory")
        self.assertNotIn("secret", str(caught.exception))

    def test_stop_can_interrupt_a_hung_loader(self):
        from threading import Timer

        from session import GenerationError

        timer = Timer(0.4, self.stop.set)
        timer.start()
        self.addCleanup(timer.cancel)
        with self.assertRaisesRegex(GenerationError, "keskeytetty"):
            self.worker.start(self.root / "wait")
        process = self.worker.process
        self.worker.close()
        self.assertIsNotNone(process.poll())


class WindowsInstallerTests(unittest.TestCase):
    def test_log_keeps_stage_and_code_but_excludes_raw_pip_output(self):
        import subprocess
        import tempfile
        from pathlib import Path

        import install

        def fail(gpu, report):
            report("PyTorchin asennus")
            install.pip("install", "test")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "asennus.log"
            path.write_text("Alku\r\n", encoding="utf-16")
            process = Mock(stdout=io.BytesIO(b"ERROR: [WinError 5] secret_token"))
            process.wait.return_value = 7
            with (
                patch.object(install, "install", fail),
                patch.object(install.sys, "platform", "win32"),
                patch.object(install.sys, "stdout", None),
                patch.object(subprocess, "Popen") as popen,
            ):
                popen.return_value.__enter__.return_value = process
                self.assertEqual(install.run_logged("nvidia", path), 1)
            log = path.read_text(encoding="utf-16")
            self.assertTrue(log.startswith("Alku\nPyTorchin asennus\n"))
            self.assertIn("PyTorchin asennus — Käyttö estettiin", log)
            self.assertIn("pip 7", log)
            self.assertNotIn("secret_token", log)

    def test_unavailable_log_preserves_result(self):
        import tempfile
        from pathlib import Path

        import install

        with tempfile.TemporaryDirectory() as directory, patch.object(install, "install") as run:
            self.assertEqual(install.run_logged("amd", Path(directory)), 0)
            run.side_effect = SystemExit("GPU unavailable")
            self.assertEqual(install.run_logged("amd", Path(directory)), 1)

    def test_diagnostics(self):
        from install import failure_reason

        for error, text in (
            (OSError(28, "disk"), "Levytila"),
            (PermissionError("[WinError 32]"), "käytössä"),
            (TimeoutError(), "Yhteys"),
            (RuntimeError("certificate_verify_failed"), "TLS"),
            (RuntimeError("Tuettua näytönohjainta ei löytynyt."), "GPU"),
            (RuntimeError("no matching distribution"), "ohjelmistopakettia"),
        ):
            with self.subTest(error=error):
                self.assertIn(text, failure_reason(error))


class RadeonSetupTests(unittest.TestCase):
    def test_navi_device_name_is_fallback_only(self):
        torch = Mock()
        torch.cuda.get_device_properties.return_value.gcnArchName = ""
        torch.cuda.get_device_name.return_value = "AMD Radeon RX 6800 XT"
        self.assertTrue(synthesis.uses_navi21(torch))
        torch.cuda.get_device_properties.return_value.gcnArchName = "gfx1100"
        self.assertFalse(synthesis.uses_navi21(torch))

    def test_selects_navi21_packages(self):
        import amd_setup

        for name in ("AMD Radeon RX 6800 XT", "RX 6900XT", "RX 6950 XT", "RX 6800"):
            self.assertTrue(synthesis.navi21(name))
        for name in ("RX 6800M", "RX 7800 XT", "RX 6700 XT"):
            self.assertFalse(synthesis.navi21(name))
        for mode in ("amd", "gfx1030"):
            pip = Mock()
            with patch.object(amd_setup, "detect_navi21", return_value=True):
                self.assertTrue(amd_setup.install_amd(mode, pip, Mock()))
            self.assertIn("torch[device-gfx1030]==2.14.0+rocm10.2.0", pip.call_args.args)
            self.assertIn("rocm==10.2.0", pip.call_args.args)

    def test_legacy_meta_package_is_source_archive(self):
        import amd_setup
        import install

        pip = Mock()
        with patch.object(amd_setup, "detect_navi21", return_value=False):
            self.assertFalse(amd_setup.install_amd("amd", pip, Mock()))
        self.assertEqual(pip.call_args_list[0].args[-1], amd_setup.LEGACY + "rocm-7.2.1.tar.gz")
        self.assertIn("404", install.failure_reason(RuntimeError("HTTP error 404")))

    def test_copy_only_verified_sdk_files(self):
        import tempfile
        from base64 import urlsafe_b64encode
        from pathlib import Path

        import amd_setup

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source"
            destination = Path(folder) / "private"
            destination.mkdir()
            digest = urlsafe_b64encode(hashlib.sha256(b"metadata").digest()).decode().rstrip("=")
            for name in amd_setup.SDK:
                meta = source / f"{name}-10.2.0.dist-info"
                meta.mkdir(parents=True)
                (meta / "METADATA").write_bytes(b"metadata")
                record = meta / "RECORD"
                rows = f"{meta.name}/METADATA,sha256={digest},8\n{meta.name}/RECORD,,\n"
                record.write_text(rows)
            (source / "private.txt").write_text("do not copy")
            for bad in (rows + "../private.txt,,\n", rows.replace(digest, "bad")):
                record.write_text(bad)
                with self.assertRaises(ValueError):
                    amd_setup.copy_sdk(source, destination)
                self.assertFalse(list(destination.iterdir()))
            record.write_text(rows)
            self.assertTrue(amd_setup.copy_sdk(source, destination))
            self.assertFalse(amd_setup.copy_sdk(source, destination))
            self.assertFalse((destination / "private.txt").exists())
            self.assertEqual((destination / meta.name / "METADATA").read_bytes(), b"metadata")
            self.assertEqual(record.read_text(), rows)

    def test_gpu_must_compute_before_download(self):
        import sys
        from unittest.mock import MagicMock

        import install

        torch = MagicMock()
        torch.version.hip = "10.2"
        torch.cuda.get_device_properties.return_value.gcnArchName = "gfx1030:xnack-"
        hub = Mock()
        with (
            patch.dict(
                sys.modules,
                {"torch": torch, "huggingface_hub": hub, "voxcpm": Mock(), "torchaudio": Mock()},
            ),
            patch.object(sys, "platform", "win32"),
            patch.object(sys, "version_info", (3, 12)),
            patch.object(sys, "prefix", "test"),
            patch("platform.machine", return_value="AMD64"),
            patch.dict(install.os.environ),
            patch.object(install, "pip") as pip,
        ):
            torch.ones.side_effect = RuntimeError("kernel")
            with self.assertRaisesRegex(install.SetupError, "laskentatesti"):
                install.install("gfx1030", Mock())
            hub.snapshot_download.assert_not_called()
            self.assertIn("torch==2.14.0+rocm10.2.0", pip.call_args_list[1].args)
            torch.ones.side_effect = None
            result = torch.ones.return_value.__matmul__.return_value.cpu.return_value
            result.__eq__.return_value.all.return_value.item.return_value = True
            install.install("gfx1030", Mock())
            hub.snapshot_download.assert_called_once()
            torch.cuda.get_device_properties.return_value.gcnArchName = "gfx1100"
            with self.assertRaisesRegex(install.SetupError, "arkkitehtuuri"):
                install.install("gfx1030", Mock())
            hub.snapshot_download.assert_called_once()
