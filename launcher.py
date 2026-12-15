"""Stable package entry point. Keep the installation lock across child restarts."""

import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Isolated children don't implicitly import from the working directory.
if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import updates


def selected():
    """Recover the last working version, including after a manual installer upgrade."""
    for name in ("active", "previous"):
        try:
            number = updates.marker(name)
            updates.validate(number)
            return number
        except Exception:
            continue
    return updates.BASE


def child(number, trial):
    """Start verified code. The child confirms its first Tk idle cycle via a marker."""
    updates.validate(number)
    folder = updates.directory(number)
    sys.path.insert(0, str(folder))
    runpy.run_path(
        str(folder / "contributor.pyw"),
        run_name="__main__",
        init_globals={"installed_version": number, "trial": trial},
    )


def spawn(number, trial):
    """Launch a fresh interpreter, ignoring the user's import path and bytecode caches."""
    return subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).resolve()),
            "--trial" if trial else "--run",
            number,
        ],
        cwd=updates.ROOT,
    )


def trial_start(number):
    """Wait at most 45 seconds for the new UI. An unconfirmed version is never selected."""
    process = spawn(number, True)
    deadline = time.monotonic() + 45
    try:
        while time.monotonic() < deadline:
            if updates.marker("active") == number:
                return process
            if process.poll() is not None:
                break
            time.sleep(0.15)
    except OSError:
        pass
    if process.poll() is None:
        process.kill()
    process.wait()
    return None


def prune(current):
    """Discard only obsolete verified packages. Keep the last working fallback."""
    keep = {updates.BASE, current, updates.marker("previous")}
    if not updates.SLOTS.is_dir():
        return
    for folder in updates.SLOTS.glob("*.*.*"):
        try:
            if folder.name in keep or not folder.is_dir() or folder.is_symlink():
                continue
            if updates.version(folder.name) >= updates.version(current):
                continue
            updates.validate(folder.name)
            shutil.rmtree(folder)
        except Exception:
            # Unknown or modified files are never part of routine cleanup.
            continue


def supervise():
    """Run updates only after normal GUI shutdown. Failed trials stay blocked until retried."""
    current = selected()
    prune(current)
    process = spawn(current, False)
    while process.wait() == updates.RESTART:
        try:
            number = updates.marker("pending")
            if updates.version(number) <= updates.version(current):
                raise ValueError("Not a newer release")
            updates.write_marker(updates.SLOTS / "previous", current)
            updates.write_marker(updates.SLOTS / "active", current)
            updates.write_marker(updates.SLOTS / "failed", number)
            updates.validate(number)
            process = trial_start(number)
        except Exception:
            process = None
        if process is None:
            process = spawn(current, False)
        else:
            current = number
    return process.returncode


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--trial", "--run"):
        child(sys.argv[2], sys.argv[1] == "--trial")
    else:
        from desktop import signal_running

        lock = signal_running()
        sys.exit(supervise())
