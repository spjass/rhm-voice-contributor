"""Verify signed releases and stage only application files in a private version directory."""

import hashlib
import json
import re
import ssl
import sys
import tempfile
from pathlib import Path
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parent
SLOTS = ROOT / ".aanitalkoot-updates"
BASE = "1.1.11"
PUBLIC_KEY = bytes.fromhex("ae9d1ba2d3e38ecfcf5a8c8a600f40cd1cf6abd4d7f5e54f955568078d80da62")
REPOSITORY = "https://raw.githubusercontent.com/spjass/rhm-voice-contributor/"
DOMAIN = b"RHM-Aanitalkoot-v1\x00"
COMMON = """browser_login.py client.py contributor.pyw dashboard.py desktop.py device.py
resources_local.py session.py synthesis.py totals.py worker.py update_panel.py TIETOSUOJA.md""".split()
WIN = ["tray.py", "windows.py", "voice.ico"]
FILES = COMMON + (WIN if sys.platform == "win32" else [])
MAX_FILE = 1_000_000
RESTART = 42


def version(value):
    """Parse three numeric components. Only validated versions can name directories."""
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}", value, re.ASCII
    ):
        raise ValueError("Invalid version")
    return tuple(map(int, value.split(".")))


def digest(data):
    """Return a file's SHA-256 digest in the release manifest format."""
    return hashlib.sha256(data).hexdigest()


def verify(raw):
    """Authenticate the exact payload bytes before interpreting any release fields."""
    if len(raw) > 8192:
        raise ValueError("Oversized notice")
    signature, payload = raw.split(b"\n", 1)
    Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(
        bytes.fromhex(signature.decode("ascii")), DOMAIN + payload
    )
    info = json.loads(payload)
    version(info["version"])
    if not re.fullmatch("[0-9a-f]{40}", info["commit"]):
        raise ValueError("Invalid source revision")
    if not isinstance(info["notes"], str) or not 1 <= len(info["notes"]) <= 600:
        raise ValueError("Invalid release notes")
    files = info["files"]
    if set(files) != set(COMMON + WIN) or any(
        not re.fullmatch("[0-9a-f]{64}", h) for h in files.values()
    ):
        raise ValueError("Unexpected release files")
    return info


class Direct(HTTPRedirectHandler):
    """Keep downloads on the pinned HTTPS origin."""

    def redirect_request(self, *args):
        """Refuse redirects, including those to other GitHub origins."""
        return None


def download(path, limit):
    """Fetch a fixed repository path without RHM headers, credentials or cookies."""
    context = ssl.create_default_context(cafile=certifi.where())
    client = build_opener(Direct(), HTTPSHandler(context=context))
    request = Request(REPOSITORY + path, headers={"User-Agent": "RHM-Aanitalkoot"})
    with client.open(request, timeout=20) as response:
        data = response.read(limit + 1)
        if response.status != 200 or len(data) > limit:
            raise ValueError("Invalid download")
        return data


def check():
    """Fetch and verify only the small release notice, never the application itself."""
    raw = download("main/downloads/update.signed", 8192)
    return verify(raw), raw


def write_marker(path, value):
    """Replace a local state file atomically, on the same filesystem."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(value.encode("ascii"))
    temp = Path(f.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def marker(name, default=""):
    """Read an optional local update state value without treating it as a path."""
    try:
        return (SLOTS / name).read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return default


def directory(number):
    """Resolve the installed baseline or an exact signed version under the install root."""
    version(number)
    return ROOT if number == BASE else SLOTS / number


def validate(number):
    """Check all staged files again before loading Python code, even when offline."""
    folder = directory(number)
    if folder == ROOT:
        return
    info = verify((folder / "update.signed").read_bytes())
    if info["version"] != number or version(number) <= version(BASE):
        raise ValueError("Wrong release")
    if {p.name for p in folder.iterdir()} != set(FILES) | {"update.signed"}:
        raise ValueError("Unexpected files")
    for name in FILES:
        path = folder / name
        if path.is_symlink() or digest(path.read_bytes()) != info["files"][name]:
            raise ValueError("Damaged release")


def stage(raw, current):
    """Build a complete candidate beside current. No running files are overwritten.

    Args:
        raw: Signed release notice from the public update channel.
        current: Version running in this process, used to reuse unchanged files.
    """
    info = verify(raw)
    number = info["version"]
    if version(number) <= version(current) or version(current) < version(BASE):
        raise ValueError("Not an upgrade")
    folder = directory(number)
    SLOTS.mkdir(mode=0o700, exist_ok=True)
    if folder.exists():
        # A previous interrupted restart can leave a complete, reusable candidate.
        validate(number)
        if (folder / "update.signed").read_bytes() != raw:
            raise ValueError("Conflicting version")
        return number
    with tempfile.TemporaryDirectory(dir=SLOTS) as tmp:
        candidate = Path(tmp) / "candidate"
        candidate.mkdir()
        for name in FILES:
            expected = info["files"][name]
            data = (directory(current) / name).read_bytes()
            if digest(data) != expected:
                data = download(info["commit"] + "/" + name, MAX_FILE)
            if digest(data) != expected:
                raise ValueError("Download mismatch")
            (candidate / name).write_bytes(data)
        (candidate / "update.signed").write_bytes(raw)
        candidate.rename(folder)
    validate(number)
    return number
