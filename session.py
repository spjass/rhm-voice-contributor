"""One lease at a time. Stop requests discard unsent work."""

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
