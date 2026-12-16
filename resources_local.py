"""Local limits, sampling and history. No network client or machine identifiers."""

import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from client import BATCH_SIZES
from synthesis import folder, model_path

GB = 1_000_000_000
DAY = 86400
PROFILES = {"Kevyt": (30, 25), "Tasapainoinen": (60, 50), "Täysi teho": (100, 100)}
# The pinned model occupies 4.96 GB. Leave room for history and recordings.
MIN_DISK_GB = 6
# One reference (up to 4 MiB) or two local takes, plus SQLite working space.
WRITE_MARGIN = 6_000_000

PARALLEL = (0, *BATCH_SIZES)
OPTIONS = {
    "parallel": ("Samanaikaiset äänitykset", 0, BATCH_SIZES[-1], 0),
    "gpu": ("GPU:n työaika", 5, 100, 60),
    "cpu": ("CPU-säikeet", 1, 100, 50),
    "vram": ("GPU-muisti", 10, 100, 100),
    "disk": ("Levytilan enimmäiskäyttö", MIN_DISK_GB, 100, 10),
}
# Column order also defines the SQLite insertion order. Missing readings remain NULL.
METRICS = {
    "cpu": "CPU · sovellus (%)",
    "ram": "RAM · sovellus (Gt)",
    "gpu": "GPU · käyttöaste (%)",
    "vram": "GPU-muisti · PyTorch (Gt)",
    "temp": "GPU (°C)",
    "power": "GPU · koko laite (W)",
    "disk": "Malli ja data (Gt)",
    "free": "Vapaana (Gt)",
    "read": "Luku (Mt/s)",
    "write": "Kirjoitus (Mt/s)",
    "network": "RHM-liikenne (kt/s)",
    "created": "Luotu (kpl)",
    "rate": "Nopeus (kpl/h)",
}
traffic = 0
_traffic_lock = threading.Lock()


def transferred(size: int) -> None:
    """Add size in bytes to the process-local request and response payload counter."""
    global traffic
    with _traffic_lock:
        traffic += size


def tree_size(root: Path) -> int:
    """Sum file sizes in bytes under root, ignoring symbolic link targets."""
    if not root.exists():
        return 0

    def fail(error):
        """Propagate traversal errors so an incomplete scan cannot understate usage."""
        raise error

    return sum(
        (Path(parent) / name).stat().st_size
        for parent, _, files in os.walk(root, onerror=fail)
        for name in files
        if not (Path(parent) / name).is_symlink()
    )


def storage_usage(directory: Path, model_bytes: int | None = None) -> int:
    """Return bytes used by user data, local tests and the application model.

    Pass model_bytes to reuse a previous model scan while polling directory.
    """
    if model_bytes is None:
        model_bytes = tree_size(model_path)
    recordings = sum(
        tree_size(path) for path in folder.glob("koe-*") if not path.is_symlink() and path.is_dir()
    )
    return model_bytes + recordings + tree_size(directory)


def storage_warning(used: float, free: float, limit: float) -> str:
    """Return a Finnish warning or an empty string. All inputs use decimal GB.

    Args:
        used: Measured application data size.
        free: Available space on the volume.
        limit: Maximum application data size selected by the user.
    """
    if used * GB + WRITE_MARGIN > limit * GB:
        return "Levytilaraja saavutettu"
    if free * GB < WRITE_MARGIN:
        return "Levyllä ei ole riittävästi tilaa"
    return ""


def gpu_stats():
    """Read available device utilization, temperature and power. Omit unknown readings."""
    try:
        if sys.platform == "darwin":
            info = subprocess.check_output(
                ["/usr/sbin/ioreg", "-r", "-c", "IOAccelerator", "-d", "1"], timeout=2
            )
            match = re.search(rb'"Device Utilization %"\s*=\s*(\d+)', info)
            return {"gpu": int(match[1])} if match else {}
        # Use the system driver tool, never a binary supplied by a job.
        path = (
            Path(os.environ["SystemRoot"]) / "System32/nvidia-smi.exe"
            if os.name == "nt"
            else Path("/usr/bin/nvidia-smi")
        )
        output = subprocess.check_output(
            [
                str(path),
                "-i",
                "0",
                "--query-gpu=utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            key: float(value)
            for key, value in zip(("gpu", "temp", "power"), output.strip().split(","), strict=False)
            if re.fullmatch(r"\d+(?:\.\d+)?", value.strip())
        }
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


class Controls:
    """Share local resource budgets between Tk, the sampler and the synthesis worker."""

    def __init__(self, directory):
        """Load settings from directory and replace invalid limits with defaults."""
        self.directory = directory
        self.settings = directory / "limits.json"
        saved = {}
        if self.settings.is_file():
            saved = json.loads(self.settings.read_text())
        self.values = {k: saved.get(k, d) for k, (_, lo, hi, d) in OPTIONS.items()}
        for k, (_, lo, hi, d) in OPTIONS.items():
            if type(self.values[k]) is not int or not lo <= self.values[k] <= hi:
                self.values[k] = d
        if self.values["parallel"] not in PARALLEL:
            self.values["parallel"] = 0
        if type(saved.get("disk")) is int and saved["disk"] < MIN_DISK_GB:
            self.values["disk"] = MIN_DISK_GB
        self.sample = {}
        self.measured = 0
        self.until = 0
        self.work_seconds = 0.0
        self.started = None
        self.work_lock = threading.Lock()
        self.memory = None
        self.model_process = None
        self.name = ""
        self.reason = ""
        self.closed = threading.Event()

    def save(self, values):
        """Validate and atomically replace local settings.

        Args:
            values: Complete mapping of resource keys to integer limits.
        """
        if (
            set(values) != set(OPTIONS)
            or values.get("parallel") not in PARALLEL
            or any(
                type(v) is not int or not OPTIONS[k][1] <= v <= OPTIONS[k][2]
                for k, v in values.items()
            )
        ):
            raise ValueError("Invalid resource limits")
        tmp = self.settings.with_suffix(".tmp")
        tmp.write_text(json.dumps(values))
        tmp.replace(self.settings)
        self.values = values

    def allow(self) -> bool:
        """Check fresh disk measurements and the GPU cooldown. Set reason on refusal."""
        now = time.monotonic()
        v, s = self.values, self.sample
        self.reason = ""
        if now - self.measured > 20 or "disk" not in s:
            self.reason = "Odotetaan levytilan mittausta."
        elif warning := storage_warning(s["disk"], s["free"], v["disk"]):
            self.reason = warning
        elif now < self.until:
            self.reason = "GPU:n työjaksojen välinen tauko"
        return not self.reason

    def total_work(self) -> float:
        """Return cumulative rendering seconds, including an in-flight call."""
        with self.work_lock:
            return self.work_seconds + (
                time.monotonic() - self.started if self.started is not None else 0
            )

    def wrap(self, render):
        """Meter a renderer and enforce the GPU target between takes.

        The render callable accepts a job and returns audio. The resulting wrapper
        records time even when synthesis fails. It never interrupts a GPU operation.
        """

        def limited(job):
            """Render one job and account for its share of the GPU duty cycle."""
            start = time.monotonic()
            with self.work_lock:
                self.started = start
            try:
                return render(job)
            finally:
                with self.work_lock:
                    end = time.monotonic()
                    self.work_seconds += end - start
                    self.started = None
                # A 25% target means three seconds of rest per second of rendering.
                self.until = end + (end - start) * (100 / self.values["gpu"] - 1)

        return limited

    def monitor(self, notify):
        """Send local samples to notify about every two seconds until closed is set."""
        engines = None
        if sys.platform == "win32":
            from windows import GpuEngines

            engines = GpuEngines()
        try:
            self._monitor(notify, engines)
        finally:
            if engines is not None:
                engines.close()

    def _monitor(self, notify, engines):
        """Sample within the lifetime of the optional Windows counter query."""
        import psutil

        process = psutil.Process()
        process.cpu_percent()
        last_io = None
        last_net = traffic
        last = time.monotonic()
        model_size = None
        while not self.closed.is_set():
            now = time.monotonic()
            elapsed = max(0.001, now - last)
            child = self.model_process
            radeon = any(tag in self.name.lower() for tag in ("radeon", "amd", "gfx"))
            if engines is not None and radeon:
                values = engines.sample(child.pid if child is not None else None)
            else:
                values = gpu_stats()
            try:
                values.update(
                    cpu=process.cpu_percent() / (os.cpu_count() or 1),
                    ram=process.memory_info().rss / GB,
                )
                if child is not None and child.is_running():
                    values["cpu"] += child.cpu_percent() / (os.cpu_count() or 1)
                    values["ram"] += child.memory_info().rss / GB
                memory = self.memory
                if memory:
                    values["vram"] = memory() / GB
                if hasattr(process, "io_counters"):
                    io = process.io_counters()
                    if last_io:
                        values.update(
                            read=max(0, io.read_bytes - last_io.read_bytes) / elapsed / 1e6,
                            write=max(0, io.write_bytes - last_io.write_bytes) / elapsed / 1e6,
                        )
                    last_io = io
                with _traffic_lock:
                    values["network"] = (traffic - last_net) / elapsed / 1000
                    last_net = traffic
                if model_size is None:
                    model_size = tree_size(model_path)
                values["free"] = shutil.disk_usage(self.directory).free / GB
                values["disk"] = storage_usage(self.directory, model_size) / GB
            except (OSError, RuntimeError, psutil.Error):
                pass
            self.sample = values
            self.measured = now
            notify(("sample", values))
            last = now
            self.closed.wait(2)


class History:
    """Store up to 30 days of process-local measurements in SQLite."""

    def __init__(self, path):
        """Open the database at path and prune expired rows on the calling thread."""
        self.db = sqlite3.connect(path)
        fields = ",".join(f"{key} REAL" for key in METRICS)
        self.db.execute(
            f"CREATE TABLE IF NOT EXISTS samples(t INTEGER PRIMARY KEY, elapsed REAL, running REAL,{fields})"
        )
        self.db.execute("DELETE FROM samples WHERE t<?", (int(time.time()) - 30 * DAY,))
        self.db.commit()

    def record(self, stamp: int, values: dict, elapsed: float, running: float) -> None:
        """Save a sample and prune old readings in one transaction.

        Args:
            stamp: Unix timestamp in whole seconds.
            values: Metric mapping. Missing measurements become SQL NULL.
            elapsed: Sample interval in seconds.
            running: Seconds spent rendering during the interval.
        """
        data = [stamp, elapsed, running] + [values.get(key) for key in METRICS]
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO samples VALUES(" + ",".join("?" * len(data)) + ")", data
            )
            self.db.execute("DELETE FROM samples WHERE t<?", (stamp - 30 * DAY,))

    def view(self, key, since, until):
        """Group one metric into chart intervals over an inclusive time range.

        Args:
            key: Whitelisted metric name. Counts are summed, other values averaged.
            since: First Unix second to include.
            until: Last Unix second to include.

        Returns:
            Bucket width in seconds, indexed readings and totals for created takes,
            rendering seconds, estimated kWh and seconds with power observations.
        """
        if key not in METRICS:
            raise ValueError("Invalid metric")
        bucket = max(1, math.ceil((until - since) / 180))
        aggregate = "sum" if key == "created" else "avg"
        rows = self.db.execute(
            f"SELECT (t-?)/?,{aggregate}({key}) FROM samples WHERE t BETWEEN ? AND ? GROUP BY 1 ORDER BY 1",
            (since, bucket, since, until),
        ).fetchall()
        # A watt-second is a joule. Only intervals with power readings contribute to kWh.
        totals = self.db.execute(
            """SELECT sum(created),sum(running),sum(power*running)/3600000,
              sum(CASE WHEN power IS NOT NULL THEN running ELSE 0 END)
              FROM samples WHERE t BETWEEN ? AND ?""",
            (since, until),
        ).fetchone()
        return bucket, rows, totals

    def clear(self):
        """Delete all measurements and reclaim SQLite space."""
        with self.db:
            self.db.execute("DELETE FROM samples")
        self.db.execute("VACUUM")
