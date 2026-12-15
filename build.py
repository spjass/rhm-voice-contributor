"""Build the client from this directory after verifying the Python installer."""

import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON_SHA = "67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb"

if __name__ == "__main__":
    with (ROOT / "build/python.exe").open("rb") as installer:
        if hashlib.file_digest(installer, "sha256").hexdigest() != PYTHON_SHA:
            raise SystemExit("Incorrect Python installer")
    subprocess.run(["makensis", "-INPUTCHARSET", "UTF8", "setup.nsi"], check=True, cwd=ROOT)
