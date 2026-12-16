"""Windows desktop integration and isolated, local-only GPU inference."""

import base64
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import time
from array import array
from ctypes import wintypes
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from client import BATCH_SIZES
from session import GenerationError, ModelProcessError


class GpuEngines:
    """Sample the busiest Windows GPU engine belonging to the isolated model process."""

    def __init__(self):
        """Keep two counter samples on the same thread for rate calculations."""
        self.pid = None
        self.query = None
        self.counter = None

    def close(self):
        """Release native counters when the model stops or gets a new PID."""
        if self.query is not None:
            try:
                self.pdh.CloseQuery(self.query)
            except self.pdh.error:
                pass
            self.query = self.counter = self.pid = None

    def sample(self, pid):
        """Return no reading while sampling warms up or Windows lacks GPU counters."""
        if pid != self.pid:
            self.close()
        if pid is None:
            return {}
        try:
            import win32pdh as pdh
        except ImportError:
            return {}
        try:
            first = self.query is None
            if first:
                self.pdh = pdh
                self.pid = pid
                self.query = pdh.OpenQuery()
                self.counter = pdh.AddEnglishCounter(
                    self.query, r"\GPU Engine(*)\Utilization Percentage"
                )
            pdh.CollectQueryData(self.query)
            if first:
                return {}
            readings = pdh.GetFormattedCounterArray(self.counter, pdh.PDH_FMT_DOUBLE)
        except (pdh.error, OSError, AttributeError):
            self.close()
            return {}
        # Independent GPU engines can overlap. Adding percentages overstates usage.
        prefix = f"pid_{pid}_"
        peak = max(
            (
                value
                for key, value in readings.items()
                if key.lower().startswith(prefix) and 0 <= value <= 100
            ),
            default=None,
        )
        return {} if peak is None else {"gpu": peak}


class LastInput(ctypes.Structure):
    """Match the Win32 LASTINPUTINFO layout used by GetLastInputInfo."""

    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


class Power(ctypes.Structure):
    """Match SYSTEM_POWER_STATUS, including the fields after ACLineStatus."""

    _fields_ = [
        ("line", wintypes.BYTE),
        ("flags", wintypes.BYTE),
        ("percent", wintypes.BYTE),
        ("saver", wintypes.BYTE),
        ("life", wintypes.DWORD),
        ("full", wintypes.DWORD),
    ]


def idle():
    """Check for five minutes of inactivity using wrapping 32-bit Windows tick counts."""
    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return False
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) >= 300000


def on_ac():
    """Return True only when Windows reports a connected AC supply."""
    info = Power()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(info)) and info.line == 1)


def signal_running():
    """Keep the Windows object alive until this process exits."""
    create = ctypes.windll.kernel32.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    kernel = ctypes.windll.kernel32
    kernel.SetLastError(0)
    handle = create(None, False, r"Local\RHM-Aanitalkoot-Active")
    if kernel.GetLastError() == 183:
        raise SystemExit("Äänitalkoot on jo käynnissä.")
    if not handle:
        raise ctypes.WinError()
    return handle


def _failure(error):
    """Classify a local failure without disclosing paths, text, logs or credentials."""
    if type(error).__name__ == "ModelIntegrityError":
        return "Mallin tarkistussumma ei täsmää. Tarkista mallitiedostot"
    detail = str(error).lower()
    code = getattr(error, "winerror", None)
    if code == 1455 or "paging file" in detail:
        return "Windowsin muisti tai sivutustiedosto ei riitä (1455)"
    if "cuda out of memory" in detail or "hip out of memory" in detail:
        return "GPU-muisti ei riitä. Tarkista VRAM-raja ja sulje muita GPU-sovelluksia"
    if (
        isinstance(error, MemoryError)
        or "not enough memory" in detail
        or "allocate memory" in detail
    ):
        return "Keskusmuisti ei riitä"
    if isinstance(error, FileNotFoundError) or "missing model" in detail:
        return "Mallista tai asennuksesta puuttuu tiedosto"
    if isinstance(code, int):
        return f"Windows-virhe {code}"
    if "cuda driver" in detail or "nvidia driver" in detail:
        return "Tarkista NVIDIA-ajuri"
    if "cuda" in detail:
        return "CUDA-virhe"
    return type(error).__name__


def _serve(send):
    """Load once on the child main thread, then handle one local job at a time."""
    from types import SimpleNamespace

    from synthesis import load

    setup = json.loads(sys.stdin.buffer.readline())
    controls = SimpleNamespace(values=setup["limits"], memory=None, name="")
    # Size native thread pools before torch or the numerical libraries initialize.
    threads = max(1, (os.cpu_count() or 1) * controls.values["cpu"] // 100)
    os.environ.update(OMP_NUM_THREADS=str(threads), MKL_NUM_THREADS=str(threads))

    def progress(label):
        send({"phase": label, "name": controls.name, "pid": os.getpid()})

    render = load(Path(setup["reference"]), progress, controls)
    send({"ready": True, "memory": controls.memory()})
    for line in sys.stdin.buffer:
        packet = json.loads(line)
        controls.values = packet["limits"]
        jobs = packet["job"]
        try:
            samples = render(jobs)
        except (MemoryError, RuntimeError, ValueError) as error:
            if not isinstance(jobs, list):
                raise
            send({"reduce": _failure(error), "memory": controls.memory()})
            continue
        clips = samples if isinstance(jobs, list) else [samples]
        # Stream one bounded frame per clip. The parent only accepts a complete batch.
        for clip in clips:
            if clip is None:
                send({"clip": None})
                continue
            if not 4800 <= len(clip) <= 480000:
                # Preserve the row position without transmitting an oversized buffer.
                send({"clip": ""})
                continue
            raw = clip if isinstance(clip, array) else array("f", clip)
            send({"clip": base64.b64encode(raw).decode("ascii")})
        send({"count": len(clips), "memory": controls.memory()})
        del samples, clips


def _child():
    """Reserve a pipe for messages before importing any native audio libraries."""
    # Some native dependencies write directly to fd 1, bypassing sys.stdout.
    with os.fdopen(os.dup(1), "wb") as channel:
        os.dup2(2, 1)

        def send(message):
            channel.write(json.dumps(message).encode("ascii") + b"\n")
            channel.flush()

        try:
            _serve(send)
        except Exception as error:
            send({"error": _failure(error)})


class ModelProcess:
    """Keep PyTorch and CUDA out of the Tk process, including during GPU cleanup."""

    def __init__(self, controls, stop, report):
        """Use live resource controls, a cancellation event and a local UI callback."""
        self.controls = controls
        self.stop = stop
        self.report = report
        self.phase = "Malliprosessin käynnistys"
        self.process = None
        self.messages = Queue(maxsize=10)
        self.closed = Event()
        self.allocated = 0

    def start(self, reference):
        """Load the verified reference in an isolated Python from the installed venv."""
        executable = Path(sys.executable)
        if executable.name.lower() == "pythonw.exe":
            executable = executable.with_name("python.exe")
        self.process = subprocess.Popen(
            [str(executable), "-I", "-B", "-u", "-X", "utf8", str(Path(__file__).resolve())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        Thread(target=self._read, args=(self.process.stdout,), daemon=True).start()
        self.controls.memory = lambda: self.allocated
        result = self._request({"reference": str(reference)})
        if not result.get("ready"):
            raise GenerationError("Mallin alustus epäonnistui")

    def _track(self, pid):
        """Measure the interpreter, which can run below a Windows venv launcher."""
        import psutil

        try:
            child = psutil.Process(pid)
            if pid == self.process.pid or child.ppid() == self.process.pid:
                child.cpu_percent()
                self.controls.model_process = child
        except psutil.Error:
            pass

    def _deliver(self, line):
        """Release a blocked pipe reader when the user stops a large transfer."""
        while not self.closed.is_set():
            try:
                self.messages.put(line, timeout=0.2)
                return True
            except Full:
                continue
        return False

    def _read(self, stream):
        """Keep blocking Windows pipe reads off the thread that handles Stop."""
        try:
            with stream:
                # One clip of up to 20 s at 24 kHz as base64 float32 plus the JSON envelope.
                for line in iter(lambda: stream.readline(2_600_000), b""):
                    if not line.endswith(b"\n") or not self._deliver(line):
                        break
        except OSError:
            pass
        finally:
            self._deliver(None)

    def _exited(self):
        """Expose a numeric Windows exit status, never the child's stderr."""
        try:
            code = self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            return ModelProcessError(f"{self.phase} · malliprosessin yhteys katkesi")
        if code == 0:
            return ModelProcessError(f"{self.phase} · malliprosessi sulkeutui ilman vastausta")
        return ModelProcessError(f"{self.phase} · 0x{code & 0xFFFFFFFF:08X}")

    def _request(self, packet):
        """Apply the current limits and wait interruptibly for this single reply."""
        packet["limits"] = {key: self.controls.values[key] for key in ("cpu", "vram")}
        try:
            self.process.stdin.write(json.dumps(packet).encode("ascii") + b"\n")
            self.process.stdin.flush()
        except OSError as error:
            raise self._exited() from error
        clips = []
        deadline = time.monotonic() + 300
        while not self.stop.is_set() and time.monotonic() < deadline:
            try:
                line = self.messages.get(timeout=0.2)
            except Empty:
                continue
            if line is None:
                raise self._exited()
            reply = json.loads(line)
            if "error" in reply:
                raise ModelProcessError(self.phase + " · " + reply["error"])
            if "clip" in reply:
                if len(clips) >= BATCH_SIZES[-1]:
                    raise ModelProcessError("Liian suuri erä")
                raw = reply["clip"]
                clips.append(
                    None if raw is None else array("f", base64.b64decode(raw, validate=True))
                )
                continue
            if "phase" not in reply:
                self.allocated = reply["memory"]
                reply["audio"] = clips
                return reply
            if self.controls.model_process is None:
                self._track(reply["pid"])
            self.controls.name = reply["name"]
            self.phase = reply["phase"]
            self.report(self.phase)
        raise ModelProcessError(
            self.phase + " · keskeytetty" if self.stop.is_set() else self.phase + " · aikakatkaisu"
        )

    def render(self, job):
        """Send validated speech parameters without real lease identifiers."""
        self.phase = "Puheen tuottaminen"
        batch = isinstance(job, list)
        jobs = job if batch else [job]
        # Stable local aliases distinguish repeated texts and renewed leases in a rolling batch.
        clean = [
            dict(
                item,
                id=hashlib.sha256(
                    (item.get("id", "") + item.get("lease", "")).encode()
                ).hexdigest(),
                lease="0" * 64,
            )
            for item in jobs
        ]
        result = self._request({"job": clean if batch else clean[0]})
        if result.get("reduce"):
            raise GenerationError(self.phase + " · " + result["reduce"])
        if result.get("count") != len(jobs) or len(result["audio"]) != len(jobs):
            raise GenerationError("Virheellinen eräkoko")
        clips = result["audio"]
        return clips if batch else clips[0]

    def close(self):
        """Release all native allocations on pause, cancellation, failure or logout."""
        self.closed.set()
        child = self.controls.model_process
        self.controls.model_process = None
        self.controls.memory = None
        if self.process is None:
            return
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            if child is not None and child.pid != self.process.pid:
                import psutil

                try:
                    if child.ppid() == self.process.pid:
                        child.kill()
                except psutil.Error:
                    pass
            self.process.kill()
            self.process.wait()
        self.process = None


if __name__ == "__main__":
    _child()
