"""Desktop integration. No activity data leaves the machine."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
HAS_IDLE = (
    WINDOWS
    or MAC
    or (os.environ.get("XDG_SESSION_TYPE") == "x11" and bool(shutil.which("xprintidle")))
)


def data_dir():
    """Return the platform-specific per-user data path without creating it."""
    if WINDOWS:
        parent = Path(os.environ["LOCALAPPDATA"])
    elif MAC:
        parent = Path.home() / "Library/Application Support"
    else:
        parent = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return parent / "RHM-Aanitalkoot"


if WINDOWS:
    from windows import idle, on_ac, signal_running
else:

    def signal_running():
        """Lock this user's client across processes. Keep the handle alive until exit."""
        import fcntl

        directory = data_dir()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = (directory / "running.lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            raise SystemExit("Äänitalkoot on jo käynnissä.") from None
        return handle

    def output(*args):
        """Run a local system query with the supplied arguments and a three-second timeout."""
        return subprocess.check_output(args, timeout=3, text=True, stderr=subprocess.DEVNULL)

    def idle():
        """Return True after five minutes of inactivity. Treat unavailable readings as active use."""
        try:
            if MAC:
                info = output("/usr/sbin/ioreg", "-r", "-c", "IOHIDSystem", "-d", "1")
                match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', info)
                return bool(match and int(match[1]) >= 300_000_000_000)
            return HAS_IDLE and int(output("xprintidle")) >= 300_000
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    def on_ac():
        """Check external power using macOS power status or Linux power supply files."""
        try:
            if MAC:
                return "'AC Power'" in output("/usr/bin/pmset", "-g", "batt")
            supplies = Path("/sys/class/power_supply")
            for path in supplies.glob("*/online"):
                if (path.parent / "type").read_text().strip() in {
                    "Mains",
                    "USB",
                    "USB_C",
                    "USB_PD",
                }:
                    if path.read_text().strip() == "1":
                        return True
            return False
        except (OSError, subprocess.SubprocessError):
            return False
