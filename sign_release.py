"""Publish a reviewed Git commit's application hashes, never local working files."""

import argparse
import json
import subprocess
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import updates


def sign(key, commit, notes):
    """Sign the exact version, release notes and reviewed file hashes with the release key."""

    def source(name):
        return subprocess.check_output(["git", "show", commit + ":" + name], cwd=updates.ROOT)

    if source("updates.py") != (updates.ROOT / "updates.py").read_bytes():
        raise ValueError("Check out the release's updates.py first")
    files = {}
    for name in updates.COMMON + updates.WIN:
        data = source(name)
        if len(data) > updates.MAX_FILE or data != (updates.ROOT / name).read_bytes():
            raise ValueError("Check size or local edits in " + name)
        files[name] = updates.digest(data)
    payload = json.dumps(
        dict(version=updates.BASE, notes=notes, commit=commit, files=files),
        ensure_ascii=False,
        sort_keys=True,
    ).encode()
    raw = key.sign(updates.DOMAIN + payload).hex().encode() + b"\n" + payload
    updates.verify(raw)
    return raw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes")
    parser.add_argument(
        "--key", type=Path, default=Path.home() / ".config/rhm-voice-release/ed25519.key"
    )
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=updates.ROOT, text=True
    ).strip()
    output = updates.ROOT / "downloads/update.signed"
    if output.exists():
        previous = updates.verify(output.read_bytes())
        if updates.version(previous["version"]) >= updates.version(updates.BASE):
            raise SystemExit("Increase BASE before publishing a new release")
    private = Ed25519PrivateKey.from_private_bytes(args.key.read_bytes())
    output.write_bytes(sign(private, revision, args.notes))
    print("Signed", updates.BASE, revision)
