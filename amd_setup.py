"""Windows Radeon setup. Never write into a user's existing Python environment."""

import csv
import hashlib
import shutil
import sys
import tempfile
from base64 import urlsafe_b64encode
from pathlib import Path

from synthesis import navi21

LEGACY = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"
INDEX = "https://stable.repo.amd.com/rocm/whl-next/"
GFX1030 = (
    "torch[device-gfx1030]==2.14.0+rocm10.2.0",
    "torchvision[device-gfx1030]==0.29.0+rocm10.2.0",
    "torchaudio==2.11.0.3+rocm10.2.0",
    "rocm==10.2.0",
)
SDK = ("rocm_sdk_core", "rocm_sdk_libraries", "rocm_sdk_device_gfx1030")


def detect_navi21():
    """Inspect active Windows display adapters locally, ignoring stale driver entries."""
    import winreg

    video = r"HARDWARE\DEVICEMAP\VIDEO"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, video) as devices:
            for index in range(winreg.QueryInfoKey(devices)[1]):
                _, path, _ = winreg.EnumValue(devices, index)
                prefix = "\\registry\\machine\\"
                if not isinstance(path, str) or not path.lower().startswith(prefix):
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path[len(prefix) :]) as key:
                        if navi21(winreg.QueryValueEx(key, "DriverDesc")[0]):
                            return True
                except OSError:
                    continue
    except OSError:
        pass
    return False


def _copy_sdk_file(source, stage, relative, checksum, metadata):
    """Copy one recorded library or metadata file inside the approved SDK trees."""
    item = Path(relative)
    if not item.parts or item.anchor or ".." in item.parts or ":" in relative:
        raise ValueError("Invalid SDK path")
    if item.suffix == ".pyc":
        return
    if item.parts[0] not in {metadata, *SDK, "_rocm_sdk_core", "_rocm_sdk_libraries"}:
        raise ValueError("Unexpected SDK file")
    original = (source / item).resolve(strict=True)
    if not original.is_relative_to(source):
        raise ValueError("External SDK path")
    target = stage / item
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, target)
    if item != Path(metadata) / "RECORD":
        with target.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").digest()
        if checksum != "sha256=" + urlsafe_b64encode(digest).decode().rstrip("="):
            raise ValueError("SDK file mismatch")


def copy_sdk(source, destination):
    """Reuse intact pip-installed SDK components, without linking the two environments."""
    source = source.resolve()
    with tempfile.TemporaryDirectory(dir=destination) as folder:
        stage = Path(folder)
        for package in SDK:
            metadata = f"{package}-10.2.0.dist-info"
            with (source / metadata / "RECORD").open(encoding="utf-8", newline="") as stream:
                for relative, checksum, _ in csv.reader(stream):
                    _copy_sdk_file(source, stage, relative, checksum, metadata)
            if not (stage / metadata / "METADATA").is_file():
                raise ValueError("Missing SDK metadata")
        entries = list(stage.iterdir())
        if any((destination / entry.name).exists() for entry in entries):
            return False
        moved = []
        try:
            for entry in entries:
                entry.rename(destination / entry.name)
                moved.append(entry)
        except OSError:
            for entry in reversed(moved):
                (destination / entry.name).rename(entry)
            raise
    return True


def offer_reuse(report):
    """Only copy from a trusted environment explicitly selected by the user."""
    from tkinter import filedialog

    folder = filedialog.askdirectory(title="Valitse oma luotettu ROCm 10.2.0 -Python-ympäristö")
    if folder:
        source = Path(folder)
        if source.name.lower() != "site-packages":
            source = source / "Lib" / "site-packages"
        try:
            if copy_sdk(source, Path(sys.prefix) / "Lib" / "site-packages"):
                report("ROCm 10.2.0 -kirjastot kopioitu omasta ympäristöstä")
                return
        except (OSError, ValueError, csv.Error):
            pass
    report("Paikallista SDK:ta ei kopioitu. Tarkistetaan paketit AMD:n lähteestä.")


def install_amd(mode, pip, report):
    """Install a matching Radeon stack and return whether Navi 21 was selected."""
    if mode in ("gfx1030", "reuse") or detect_navi21():
        if mode == "reuse":
            offer_reuse(report)
        report("AMD ROCm 10.2.0 ja PyTorch 2.14 (gfx1030)")
        pip("install", "--index-url", INDEX, *GFX1030)
        return True

    report("AMD ROCm 7.2.1 -kirjastojen lataus")
    sdk = ("rocm_sdk_core", "rocm_sdk_devel", "rocm_sdk_libraries_custom")
    pip(
        "install",
        *(LEGACY + name + "-7.2.1-py3-none-win_amd64.whl" for name in sdk),
        LEGACY + "rocm-7.2.1.tar.gz",
    )
    report("PyTorchin AMD-version asennus")
    packages = ("torch-2.9.1", "torchaudio-2.9.1", "torchvision-0.24.1")
    pip("install", *(LEGACY + name + "%2Brocm7.2.1-cp312-cp312-win_amd64.whl" for name in packages))
    return False
