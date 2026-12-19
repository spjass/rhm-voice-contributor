"""Coordinate legacy single leases or a bounded window with one GPU owner."""

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Event

from client import AUTO_MAX, BATCH_SIZES, MAX_WINDOW, encode_pcm, validate_job


class GenerationError(Exception):
    """Only raised for a failed model operation or unusable generated audio."""


class ModelProcessError(GenerationError):
    """The isolated renderer must be replaced before accepting another request."""


def _claim_job(claim, stop, ready, monitor, report, on_idle=None):
    """Return a validated job if still ready, or wait up to a minute on an empty queue."""
    job = claim()
    if job is not None:
        validate_job(job)
        # A pause can arrive while the claim request is in flight.
        return job if ready() else None
    if on_idle:
        on_idle()
        report("Etävalmius. Odotetaan omia generointeja.")
    else:
        report("Ei vapaita tehtäviä. Tarkistetaan minuutin päästä.")
    if not monitor:
        stop.wait(60)
        return
    for _ in range(5 if on_idle else 60):
        if stop.wait(1) or not ready():
            return


def _load_renderer(load):
    """Keep model startup errors separate from failures in the job transport."""
    try:
        return load()
    except (RuntimeError, MemoryError) as error:
        raise GenerationError(type(error).__name__) from error


def _wait_while_paused(stop, ready, release):
    """Recheck the release policy while idle, including when a short pause becomes long."""
    release()
    while not stop.wait(1) and not ready():
        release()


def _render_pcm(render, job):
    """Translate synthesis failures into retryable errors after job validation."""
    try:
        return encode_pcm(render(job))
    except (RuntimeError, ValueError, ArithmeticError, MemoryError) as error:
        raise GenerationError(type(error).__name__) from error


def work(
    ready, stop, report, claim, submit, load, monitor=False, release_requested=None, unload=None,
    standby=False,
):
    """Process at most one leased job at a time until stop is set.

    Args:
        ready: Check permission before claiming, loading and synthesizing.
        stop: Cancellation event. Discard audio if set before submission.
        report: Emit status messages and distinct created and sent events.
        claim: Return a leased job dictionary or None for an empty queue.
        submit: Accept the original job and the encoded PCM bytes.
        load: Lazily return a callable that maps a job to mono samples.
        monitor: Recheck readiness each second while waiting for work.
        unload: Optional cleanup callback after dropping a paused renderer.
        release_requested: Optional predicate for freeing GPU state on pause.
        standby: Release the renderer between private bursts and poll every five seconds.

    Raises:
        GenerationError: The model failed to load or produce usable audio.
        ValueError: The coordinator sent an invalid job.
    """
    render = None

    def release_on_idle():
        nonlocal render
        if render is not None:
            render = None
            unload()

    def release_if_paused():
        """Drop the last renderer reference before asking the GPU to free memory."""
        nonlocal render
        if render is not None and release_requested and release_requested():
            from synthesis import release_cache

            render = None
            (unload or release_cache)()
            report("Tauolla. Puhemalli poistettu GPU-muistista.")

    while not stop.is_set():
        if not ready():
            report("Tauolla. Odotetaan ajoehtojen täyttymistä.")
            _wait_while_paused(stop, ready, release_if_paused)
            continue
        job = _claim_job(claim, stop, ready, monitor, report, release_on_idle if standby else None)
        if job is None:
            continue
        if render is None:
            report("Ladataan puhemallia näytönohjaimelle…")
            render = _load_renderer(load)
        if not ready():
            continue
        report(f"{job['lang'].upper()}  ·  Otto {job['take']}  ·  {job['text']}")
        pcm = _render_pcm(render, job)
        report("created")
        if stop.is_set():
            return
        # A network upload can take seconds. Drop the model first on user activity.
        release_if_paused()
        if stop.is_set():
            return
        submit(job, pcm)
        report("sent")


@dataclass
class _Trial:
    """One local throughput trial for a diffusion step count."""

    width: int = 1
    runs: int = 0
    output: float = 0
    elapsed: float = 0
    previous: float = 0
    settled: bool = False


class BatchSize:
    """Choose a local maximum. Compare like jobs after several full batches."""

    def __init__(self):
        """Begin conservatively and keep separate timings for names and sentences."""
        self.running = set()
        self.settings = None
        self.profiles = {}
        self.ceiling = BATCH_SIZES[-1]

    def choose(self, values, steps):
        """Reset tuning when a user changes resource limits."""
        settings = tuple(sorted(values.items()))
        if settings != self.settings:
            self.profiles.clear()
            self.ceiling = BATCH_SIZES[-1] if values["parallel"] else AUTO_MAX
            self.settings = settings
        self.profile = self.profiles.setdefault(steps, _Trial())
        self.manual = values["parallel"]
        return min(self.ceiling, self.manual or self.profile.width)

    def reduce(self, size):
        """Retain a safe cap until settings change, including in manual mode."""
        self.ceiling = max((width for width in BATCH_SIZES if width < size), default=1)
        self.profiles.clear()
        self.running.clear()

    def observe(self, pcm, seconds, width=None):
        """Use generated audio per wall second to reduce bias from phrase length."""
        trial = self.profile
        if trial.settled or self.manual or (width or len(pcm)) != trial.width:
            return
        trial.runs += len(pcm)
        trial.output += sum(map(len, pcm)) / 48000
        trial.elapsed += seconds
        if trial.runs < 4 * trial.width:
            return
        speed = trial.output / max(0.001, trial.elapsed)
        if trial.previous and speed < trial.previous * 1.03:
            trial.width = BATCH_SIZES[BATCH_SIZES.index(trial.width) - 1]
            trial.settled = True
        elif trial.width < self.ceiling:
            trial.width = BATCH_SIZES[BATCH_SIZES.index(trial.width) + 1]
            trial.runs = 0
            trial.elapsed = trial.output = 0
            trial.previous = speed
        else:
            trial.settled = True


def _checked_window(claim):
    """Reject duplicate or malformed leases before invoking the renderer."""
    jobs = claim()
    if not isinstance(jobs, list) or len(jobs) > MAX_WINDOW:
        raise ValueError("Invalid task window")
    for job in jobs:
        validate_job(job)
    if len(jobs) > 1 and any("private" in job for job in jobs):
        raise ValueError("A private take requires its own window")
    if len({job["id"] for job in jobs}) != len(jobs):
        raise ValueError("Duplicate task")
    return jobs


def _encode_row(samples):
    """Keep the original row index even when an individual take fails validation."""
    try:
        return encode_pcm(samples)
    except ValueError:
        return None


def _render_batch(render, jobs, tuning, report):
    """Encode an entire batch before exposing any audio to the upload thread."""
    if len(jobs) == 1 and not tuning.running:
        return [_render_pcm(render, jobs[0])]
    try:
        samples = render(jobs)
        if len(samples) != len(jobs):
            raise GenerationError("Virheellinen eräkoko")
        # A None row is still synthesizing. Empty bytes mark a finished but invalid take.
        tuning.running = {
            (job["id"], job["lease"]) for job, row in zip(jobs, samples, strict=True) if row is None
        }
        clips = [None if row is None else (_encode_row(row) or b"") for row in samples]
        if len(tuning.running) == len(jobs) or (not tuning.running and not any(clips)):
            raise GenerationError("Erässä ei ollut kelvollisia ottoja")
        return clips
    except ModelProcessError:
        # Never retry through a dead pipe and mask the original diagnostic.
        raise
    except (MemoryError, RuntimeError, ValueError, ArithmeticError, GenerationError) as error:
        if len(jobs) == 1:
            tuning.running.clear()
            if isinstance(error, GenerationError):
                raise
            raise GenerationError(type(error).__name__) from error
        # Retry the same leases at a smaller width after leaving this exception
        # scope so native allocations are no longer held by the traceback.
        tuning.reduce(len(jobs))
        reason = str(error) if isinstance(error, GenerationError) else type(error).__name__
        report(f"Pienennetään eräkokoa · {tuning.ceiling} ({reason})")
    return None


class _Transfers:
    """Own the local lease list on the model thread. Network workers return results only.

    At most one refill and four uploads run concurrently. A refill can return
    leases whose audio is already queued locally, even after an upload finishes.
    Exclude those IDs until that particular snapshot has been consumed.
    """

    def __init__(self, uploads, refills, claim, submit, stop, report, local_ready):
        self.uploads = uploads
        self.refills = refills
        self.claim = claim
        self.submit = submit
        self.stop = stop
        self.report = report
        self.local_ready = local_ready
        self.failed = Event()
        self.pending = {}
        self.jobs = []
        self.refill = None
        self.excluded = set()
        self.next_refill = 0
        self.dirty = True

    def _send(self, job, audio):
        """Keep each PCM buffer in memory only until its request finishes."""
        if self.stop.is_set() or self.failed.is_set():
            return
        try:
            with _measure(self.report, "upload"):
                self.submit(job, audio)
        except Exception:
            # Do not drain hundreds of queued requests through a failed session.
            self.failed.set()
            raise
        self.report("sent")

    def _collect(self):
        """Propagate network errors and discard stale rows from overlapping claims."""
        for key, future in list(self.pending.items()):
            if future.done():
                future.result()
                del self.pending[key]
                self.dirty = True
        if self.refill is not None and self.refill.done():
            window = self.refill.result()
            self.jobs = [job for job in window if job["id"] not in self.excluded]
            self.refill = None
            self.excluded.clear()

    def _request(self):
        """Coalesce refills while local work is plentiful. Never send local limits."""
        self.excluded = set(self.pending)
        self.refill = self.refills.submit(_checked_window, self.claim)
        self.next_refill = time.monotonic() + 2
        self.dirty = False

    def sync(self):
        """Drain in-flight work before pausing and fetch fresh leases on resume."""
        for future in self.pending.values():
            future.result()
        if self.refill is not None:
            self.refill.result()
        self._collect()
        self.jobs.clear()
        self.dirty = True

    def next_jobs(self, ready):
        """Use local work immediately, waiting only when the buffer is empty."""
        while not self.stop.is_set():
            self._collect()
            if (
                self.refill is None
                and self.dirty
                and ((not self.jobs and not self.pending) or time.monotonic() >= self.next_refill)
            ):
                if not ready():
                    return []
                self._request()
            if self.jobs:
                return self.jobs
            if self.refill is not None:
                with _measure(self.report, "wait"):
                    self.refill.result()
            elif self.pending:
                with _measure(self.report, "wait"):
                    # A drained buffer can otherwise trigger a claim per completed upload.
                    timeout = max(0, self.next_refill - time.monotonic()) if self.dirty else None
                    wait(self.pending.values(), timeout=timeout, return_when=FIRST_COMPLETED)
            else:
                if ready():
                    _claim_job(lambda: None, self.stop, ready, True, self.report)
                self.dirty = True
                return []
        return []

    def enqueue(self, batch, audio):
        """Hand off completed rows without waiting for the previous batch."""
        self._collect()
        used = {job["id"] for job in batch}
        self.jobs = [job for job in self.jobs if job["id"] not in used]
        if self.refill is not None:
            self.excluded.update(used)
        for job, pcm in zip(batch, audio, strict=True):
            # Bound buffered PCM even if a future server issues more leases.
            while len(self.pending) >= MAX_WINDOW:
                with _measure(self.report, "wait"):
                    wait(self.pending.values(), return_when=FIRST_COMPLETED)
                self._collect()
            if self.stop.is_set() or self.failed.is_set():
                return
            self.pending[job["id"]] = self.uploads.submit(self._send, job, pcm)
        if self.refill is None and self.local_ready() and time.monotonic() >= self.next_refill:
            self._request()


@contextmanager
def _measure(report, phase):
    """Emit local interval boundaries, including interrupted requests."""
    report(("timing", (phase, 1, time.monotonic())))
    try:
        yield
    finally:
        report(("timing", (phase, -1, time.monotonic())))


def _produce(jobs, controls, tuning, render, report):
    """Render compatible tasks together and count only validated PCM clips."""
    # Prioritize the exact unfinished leases even if the server reordered its window.
    ordered = sorted(jobs, key=lambda job: (job["id"], job["lease"]) not in tuning.running)
    tuning.running.intersection_update((job["id"], job["lease"]) for job in jobs)
    steps = ordered[0]["steps"]
    size = tuning.choose(controls.values, steps)
    # Let an automatic downshift drain the existing rows before shrinking.
    # A user-requested cap or memory backoff still takes effect immediately.
    if not tuning.manual:
        size = min(tuning.ceiling, max(size, len(tuning.running)))
    batch = [job for job in ordered if job["steps"] == steps][:size]
    report(("parallel", len(batch)))
    report(f"{len(batch)} ×  ·  {batch[0]['text']}")
    start = time.monotonic()
    audio = _render_batch(render, batch, tuning, report)
    if audio:
        width = len(batch)
        invalid = audio.count(b"")
        if invalid:
            report(f"Uusittavia ottoja tässä erässä · {invalid}")
        valid = [(job, clip) for job, clip in zip(batch, audio, strict=True) if clip]
        batch = [job for job, _ in valid]
        audio = [clip for _, clip in valid]
        tuning.observe(audio, time.monotonic() - start, width)
        for _ in audio:
            report("created")
    return batch, audio


class _BatchRenderer:
    """Keep local batch tuning across restarts without reusing a closed pipe."""

    def __init__(self, controls, stop, report, unload, restart_model):
        self.controls = controls
        self.stop = stop
        self.report = report
        self.unload = unload
        self.restart_model = restart_model
        self.restarted = False
        self.tuning = BatchSize()
        self.render = None

    def produce(self, jobs):
        """Allow one quick recovery per successful batch, then use session backoff."""
        try:
            batch, audio = _produce(jobs, self.controls, self.tuning, self.render, self.report)
        except ModelProcessError as error:
            if not self.restart_model or self.restarted or self.stop.is_set():
                raise
            self.restarted = True
            self.render = None
            self.unload()
            width = self.tuning.choose(self.controls.values, jobs[0]["steps"])
            if width > 1:
                self.tuning.reduce(width)
            self.report(f"{error}. Käynnistetään puhemalli uudelleen 5 sekunnin kuluttua.")
            self.stop.wait(5)
            return [], None
        if audio:
            self.restarted = False
        return batch, audio


def pipeline(
    ready,
    stop,
    report,
    claim,
    submit,
    load,
    controls,
    release_requested,
    unload,
    local_ready,
    *,
    restart_model=False,
    pause_message=None,
):
    """Overlap a bounded upload/refill with GPU work. One thread owns the model.

    The GPU thread checks campaign state and resource limits via ready. The
    uploader checks only local_ready to avoid racing campaign state changes.
    Pause drains completed takes and discards prefetched leases locally.
    """
    renderer = _BatchRenderer(controls, stop, report, unload, restart_model)

    def release():
        if renderer.render is not None and release_requested and release_requested():
            renderer.render = None
            unload()
            report("Tauolla. Puhemalli poistettu GPU-muistista.")

    with (
        ThreadPoolExecutor(max_workers=4, thread_name_prefix="voice-upload") as uploads,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-refill") as refills,
    ):
        transfers = _Transfers(uploads, refills, claim, submit, stop, report, local_ready)
        while not stop.is_set():
            if not ready():
                release()
                transfers.sync()
                report(
                    pause_message()
                    if pause_message
                    else "Tauolla. Odotetaan ajoehtojen täyttymistä."
                )
                _wait_while_paused(stop, ready, release)
                continue
            jobs = transfers.next_jobs(ready)
            if not jobs or not ready():
                continue
            if renderer.render is None:
                renderer.render = _load_renderer(load)
                if not ready():
                    continue
            with _measure(report, "render"):
                batch, audio = renderer.produce(jobs)
            release()
            if audio and not stop.is_set():
                transfers.enqueue(batch, audio)
