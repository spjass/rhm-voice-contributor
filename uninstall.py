"""Remove only the installed client's own files, never a shared model cache."""

import os
import re
import shutil
import stat
import sys
from pathlib import Path

from desktop import WINDOWS, data_dir, signal_running

ROOT = Path(__file__).resolve().parent
FILES = """TIETOSUOJA.md browser_login.py dashboard.py resources_local.py README.md LICENSE
THIRD_PARTY.md contributor.pyw check_gpu.py client.py desktop.py device.py amd_setup.py install.py
session.py synthesis.py totals.py worker.py aanitalkoot.sh Asenna.command Kaynnista.command
Testaa.command Poista.command launcher.py updates.py update_panel.py""".split()


def linked(path):
    """Detect a symbolic link or Windows reparse point at path without following it."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def remove_tree(path):
    """Remove an application-owned directory or unlink its symlink. Refuse junctions."""
    if linked(path):
        # Never recurse through a symlink or a Windows junction.
        if path.is_symlink():
            path.unlink()
        else:
            raise OSError("Liitetty kansio on irrotettava käsin: " + str(path))
    elif path.exists():
        shutil.rmtree(path)
    if os.path.lexists(path):
        raise OSError(str(path))


def clear_login():
    """Remove the local device key without sending a server logout request."""
    if WINDOWS:
        # Works even after an interrupted pip installation.
        import ctypes

        cred = ctypes.WinDLL("Advapi32", use_last_error=True)
        if not cred.CredDeleteW("RHM-Aanitalkoot/device-v1", 1, 0):
            error = ctypes.get_last_error()
            if error != 1168:  # ERROR_NOT_FOUND
                raise ctypes.WinError(error)
        return
    from device import TARGET, KeyringVault

    vault = KeyringVault()
    if vault.api.get_password(TARGET, "RHM") is not None:
        vault.clear()
    if vault.api.get_password(TARGET, "RHM") is not None:
        raise RuntimeError("Avain jäi avainnippuun.")


def recordings(parent, prefix, names):
    """Remove known files in application-generated recording directories.

    Args:
        parent: Installation or user data directory to search.
        prefix: Fixed directory prefix followed by an eight-character random suffix.
        names: Exact filenames owned by the application. Preserve unrelated files.
    """
    for path in parent.iterdir():
        if (
            not re.fullmatch(prefix + r"[a-z0-9_]{8}", path.name)
            or linked(path)
            or not path.is_dir()
        ):
            continue
        for name in names:
            (path / name).unlink(missing_ok=True)
        if not any(path.iterdir()):
            path.rmdir()


def _remove_user_files(data):
    """Remove known settings, recording remnants and SQLite sidecars from data."""
    if data.exists():
        for database in ("counts.sqlite", "resources.sqlite"):
            for suffix in ("", "-journal", "-wal", "-shm"):
                (data / (database + suffix)).unlink(missing_ok=True)
        for name in ("limits.json", "limits.tmp", "remote-generation.json", "asennus.log"):
            (data / name).unlink(missing_ok=True)
        recordings(data, "aanitalkoot-", ["voice.wav"])


def _remove_models(models):
    """Remove only app-managed revision directories below models."""
    if linked(models):
        remove_tree(models)
    elif models.exists():
        for item in models.iterdir():
            if re.fullmatch("[0-9a-f]{40}", item.name):
                remove_tree(item)
        if not any(models.iterdir()):
            models.rmdir()


def cleanup(root, data):
    """Remove application data while holding the single-instance lock.

    Args:
        root: Installation directory containing the private environment and model.
        data: Per-user state directory shared by installations of this client.

    Credential removal precedes file deletion so a locked keyring aborts early.
    """
    if not data.is_absolute() or data.name != "RHM-Aanitalkoot" or linked(data):
        raise OSError("Tarkista käyttäjäkansion sijainti.")
    if linked(data / "running.lock"):
        raise OSError("Virheellinen lukitustiedosto.")
    lock = signal_running()
    try:
        clear_login()
        _remove_user_files(data)
        recordings(root, "koe-", ["pass.wav", "sentence.wav"])
        _remove_models(root / "models")
        remove_tree(root / ".aanitalkoot-updates")
        remove_tree(root / "__pycache__")
        remove_tree(root / ".venv")
    finally:
        if not WINDOWS:
            lock.close()
    if data.exists():
        (data / "running.lock").unlink(missing_ok=True)
        if not any(data.iterdir()):
            data.rmdir()


def main():
    """Verify the package location and obtain platform-specific uninstall consent."""
    packaged = ROOT / ".aanitalkoot-package"
    if WINDOWS:
        expected = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "RHM-Aanitalkoot"
        if sys.argv[1:] != ["--nsis"] or ROOT != expected.resolve():
            raise SystemExit("Käytä Windowsin Poista Äänitalkoot -toimintoa.")
    else:
        if not packaged.is_file() or (ROOT / ".git").exists():
            raise SystemExit("Poisto toimii vain puretussa jakelupaketissa.")
        print(
            "Poistetaan Äänitalkoot, sen malli, koeäänet, historia, asetukset ja paikallinen kirjautuminen."
        )
        print(
            "Sulje sovellus ensin. Kirjaudu ensin ulos, jos haluat sulkea yhteyden myös palvelimella."
        )
        if input("Vahvista kirjoittamalla POISTA: ").strip() != "POISTA":
            return
    cleanup(ROOT, data_dir())
    if not WINDOWS:
        for name in FILES:
            (ROOT / name).unlink(missing_ok=True)
        packaged.unlink()
        (ROOT / "uninstall.py").unlink()
        os.chdir(ROOT.parent)
        if not any(ROOT.iterdir()):
            ROOT.rmdir()
        else:
            print("Kansioon jäi muita tiedostoja:", ROOT)
        print("Äänitalkoot ja sen paikalliset tiedot poistettu.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(
            "Poisto jäi kesken. Tarkista käyttöoikeudet ja avainnippu. " + type(error).__name__
        )
