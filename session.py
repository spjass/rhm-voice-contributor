"""Coordinate legacy single leases or a bounded window with one GPU owner."""

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from client import encode_pcm, validate_job


class GenerationError(Exception):
    """Only raised for a failed model operation or unusable generated audio."""


def _claim_job(claim, stop, ready, monitor, report):
    """Return a validated job if still ready, or wait up to a minute on an empty queue."""
    job = claim()
    if job is not None:
        validate_job(job)
        # A pause can arrive while the claim request is in flight.
        return job if ready() else None
    report("Ei vapaita tehtäviä. Tarkistetaan minuutin päästä.")
    if not monitor:
        stop.wait(60)
        return
    for _ in range(60):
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
    ready, stop, report, claim, submit, load, monitor=False, release_requested=None, unload=None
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

    Raises:
        GenerationError: The model failed to load or produce usable audio.
        ValueError: The coordinator sent an invalid job.
    """
    render = None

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
        job = _claim_job(claim, stop, ready, monitor, report)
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
        self.settings = None
        self.profiles = {}
        self.ceiling = 8

    def choose(self, values, steps):
        """Reset tuning when a user changes resource limits."""
        settings = tuple(sorted(values.items()))
        if settings != self.settings:
            self.profiles.clear()
            self.ceiling = 8
            self.settings = settings
        self.profile = self.profiles.setdefault(steps, _Trial())
        self.manual = values["parallel"]
        return min(self.ceiling, self.manual or self.profile.width)

    def reduce(self, size):
        """Retain a safe cap until settings change, including in manual mode."""
        self.ceiling = max(1, 1 << ((size - 1).bit_length() - 1))
        self.profiles.clear()

    def observe(self, pcm, seconds):
        """Use generated audio per wall second to reduce bias from phrase length."""
        trial = self.profile
        if trial.settled or self.manual or len(pcm) != trial.width:
            return
        trial.runs += 1
        trial.output += sum(map(len, pcm)) / 48000
        trial.elapsed += seconds
        if trial.runs < 4:
            return
        speed = trial.output / max(0.001, trial.elapsed)
        if trial.previous and speed < trial.previous * 1.03:
            trial.width //= 2
            trial.settled = True
        elif trial.width < self.ceiling:
            trial.width *= 2
            trial.runs = 0
            trial.elapsed = trial.output = 0
            trial.previous = speed
        else:
            trial.settled = True


def _checked_window(claim):
    """Reject duplicate or malformed leases before invoking the renderer."""
    jobs = claim()
    if not isinstance(jobs, list) or len(jobs) > 16:
        raise ValueError("Invalid task window")
    for job in jobs:
        validate_job(job)
    if len({job["id"] for job in jobs}) != len(jobs):
        raise ValueError("Duplicate task")
    return jobs


def _render_batch(render, jobs, tuning, report):
    """Encode an entire batch before exposing any audio to the upload thread."""
    if len(jobs) == 1:
        return [_render_pcm(render, jobs[0])]
    try:
        samples = render(jobs)
        if len(samples) != len(jobs):
            raise GenerationError("Virheellinen eräkoko")
        return [encode_pcm(row) for row in samples]
    except (MemoryError, RuntimeError, ValueError, ArithmeticError, GenerationError) as error:
        # Retry the same leases at a smaller width after leaving this exception
        # scope so native allocations are no longer held by the traceback.
        tuning.reduce(len(jobs))
        report(f"Pienennetään eräkokoa · {tuning.ceiling} ({type(error).__name__})")
    return None


class _Transfers:
    """Keep at most one upload and one outstanding lease window in memory."""

    def __init__(self, network, claim, submit, stop, report, local_ready):
        self.network = network
        self.claim = claim
        self.submit = submit
        self.stop = stop
        self.report = report
        self.local_ready = local_ready
        self.pending = None
        self.jobs = []

    def _send(self, pairs):
        for job, audio in pairs:
            if self.stop.is_set():
                return None
            self.submit(job, audio)
            self.report("sent")
        if self.stop.is_set() or not self.local_ready():
            return None
        return _checked_window(self.claim)

    def sync(self):
        """Surface upload failures and refresh the window before another send."""
        if self.pending is not None:
            self.jobs = self.pending.result()
            self.pending = None

    def next_jobs(self, ready):
        """Use prefetched leases while the previous batch is still uploading."""
        if self.pending and (not self.jobs or self.pending.done()):
            self.sync()
        elif not self.jobs:
            self.jobs = _checked_window(self.claim)
        if self.jobs == [] and ready():
            _claim_job(lambda: None, self.stop, ready, True, self.report)
        return self.jobs

    def enqueue(self, batch, audio):
        """A concurrent refill can include our current batch. Remove it by ID."""
        self.sync()
        used = {job["id"] for job in batch}
        self.jobs = [job for job in (self.jobs or []) if job["id"] not in used]
        self.pending = self.network.submit(self._send, list(zip(batch, audio, strict=True)))


def _produce(jobs, controls, tuning, render, report):
    """Render compatible tasks together and count only validated PCM clips."""
    steps = jobs[0]["steps"]
    size = tuning.choose(controls.values, steps)
    batch = [job for job in jobs if job["steps"] == steps][:size]
    report(("parallel", len(batch)))
    report(f"{len(batch)} ×  ·  {batch[0]['text']}")
    start = time.monotonic()
    audio = _render_batch(render, batch, tuning, report)
    if audio:
        tuning.observe(audio, time.monotonic() - start)
        for _ in audio:
            report("created")
    return batch, audio


def pipeline(
    ready, stop, report, claim, submit, load, controls, release_requested, unload, local_ready
):
    """Overlap a bounded upload/refill with GPU work. One thread owns the model.

    The GPU thread checks campaign state and resource limits via ready. The
    uploader checks only local_ready to avoid racing campaign state changes.
    Pause drains completed takes and discards prefetched leases locally.
    """
    tuning = BatchSize()
    render = None

    def release():
        nonlocal render
        if render is not None and release_requested and release_requested():
            render = None
            unload()
            report("Tauolla. Puhemalli poistettu GPU-muistista.")

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-transfer") as network:
        transfers = _Transfers(network, claim, submit, stop, report, local_ready)
        while not stop.is_set():
            if not ready():
                release()
                transfers.sync()
                transfers.jobs = []
                report("Tauolla. Odotetaan ajoehtojen täyttymistä.")
                _wait_while_paused(stop, ready, release)
                continue
            jobs = transfers.next_jobs(ready)
            if not jobs or not ready():
                continue
            if render is None:
                render = _load_renderer(load)
                if not ready():
                    continue
            batch, audio = _produce(jobs, controls, tuning, render, report)
            release()
            if audio and not stop.is_set():
                transfers.enqueue(batch, audio)
