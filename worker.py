"""Authenticated native transport. Never follow a redirect with device credentials."""

import base64
import hashlib
import io
import json
import ssl
import sys
import tempfile
import time
import wave
import webbrowser
from collections import deque
from functools import lru_cache, partial
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi

from browser_login import login
from client import MAX_WINDOW
from resources_local import transferred
from session import GenerationError, pipeline, work
from synthesis import INFERENCE_STEPS

# The signed worker is updated in place while updates.BASE belongs to the original installer.
CLIENT_VERSION = "1.1.11"


class NoRedirect(HTTPRedirectHandler):
    """Keep bearer credentials on the original endpoint."""

    def redirect_request(self, *args):
        """Decline all redirects, regardless of the destination."""
        return None


class Jobs:
    """Share the claim and submit protocol between authenticated transports."""

    def claim(self):
        """Return one leased task or None when no work is available."""
        return self.post(action="claim")["task"]

    def submit(self, job: dict, pcm: bytes) -> None:
        """Upload signed 16-bit PCM bytes for the job's current lease.

        The transport adds the actual model step count to submission headers.
        A successful response acknowledges receipt, not publication.
        """
        result = self.post(
            action="submit",
            id=job["id"],
            lease=job["lease"],
            pcm=base64.b64encode(pcm).decode("ascii"),
            **({"_steps": job["private"]["flowSteps"]} if "private" in job else {}),
        )
        if result != {"accepted": True}:
            raise ValueError("Unexpected submission response")


class Ended(Exception):
    """Signal that the coordinator has permanently ended this campaign."""

    pass


@lru_cache(maxsize=1)
def secure_context():
    """Reuse a verifying TLS context with both platform and bundled CA roots."""
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


class Connection(Jobs):
    """Send bounded JSON requests to one endpoint using a single bearer key."""

    def __init__(self, url, token, *, stop=None):
        """Bind credentials and an optional cancellation event to the transport."""
        self.stop = stop
        self.url = url
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=secure_context()))
        self.opener.addheaders = [("User-Agent", f"RHM-Aanitalkoot/{CLIENT_VERSION}")]
        self.headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}

    def open(self, request, timeout):
        """Count each actual coordinator request, including renewals and 401 replays."""
        _coordinator_requests.acquire(self.stop)
        try:
            return self.opener.open(request, timeout=timeout)
        except HTTPError as error:
            if error.code == 429:
                _coordinator_requests.defer(_rate_delay(error))
            raise

    def post(self, *, _steps=INFERENCE_STEPS, **body):
        """Send keyword fields as JSON and return the decoded response.

        Raises:
            Ended: The coordinator returned HTTP 410.
            PermissionError: The API rejected the credential with 401 or 403.
            SetupError: An intermediary rejected the request outside the API.
            HTTPError: Another HTTP failure requires handling by the caller.
        """
        req = Request(self.url, data=json.dumps(body).encode(), headers=self.headers)
        if body.get("action") in ("claim", "claimWindow", "submit"):
            req.add_header("X-Voice-Recipe", "kalervo-v2")
            req.add_header("X-Voice-Private", "retakes-v1")
        if body.get("action") == "submit":
            # The legacy library key does not encode the current inference setting.
            req.add_header("X-Voice-Inference-Steps", str(_steps))
        transferred(len(req.data))
        try:
            with self.open(req, timeout=30) as response:
                limit = (
                    5600000
                    if body.get("action") == "reference"
                    else (4096 * MAX_WINDOW if body.get("action") == "claimWindow" else 8192)
                )
                raw = response.read(limit + 1)
                transferred(len(raw))
                if response.status != 200 or len(raw) > limit:
                    raise ValueError("Invalid response")
                return json.loads(raw)
        except HTTPError as exc:
            if exc.code == 412:
                raise UpdateRequired(
                    "Jatkaminen vaatii päivityksen. Avaa Päivitykset ja valitse Päivitä nyt."
                ) from exc
            if exc.code == 410:
                raise Ended from exc
            if exc.code in (401, 403) and exc.headers.get_content_type() != "application/json":
                raise SetupError(availability_error(exc)) from exc
            if exc.code in (401, 403):
                raise PermissionError(exc.code) from exc
            raise


class Stopped(Exception):
    """Signal local cancellation while connecting to the coordinator."""

    pass


class SetupError(Exception):
    """Carry a message suitable for display when user action is required."""

    pass


class UpdateRequired(SetupError):
    """The coordinator no longer issues work to this release."""


def capabilities(url, vault):
    """Check the paired account without rotating credentials or starting a queue."""
    from uuid import UUID
    from device import origin, valid

    origin(url)
    saved = vault.read()
    if not saved or saved[0] != url or not valid(saved[1]):
        raise PermissionError(401)
    data = Connection(url, saved[1]).post(action="capabilities")
    if not isinstance(data, dict) or type(data.get("admin")) is not bool:
        raise ValueError("Invalid account role")
    device = data.get("device")
    if not isinstance(device, str) or str(UUID(device)) != device:
        raise ValueError("Invalid device")
    return {"admin": data["admin"], "device": device}


def authorize(url, vault, stop, report, browser=webbrowser.open, connect=Connection):
    """Resume a saved login or ask the user to pair in a browser.

    Args:
        url: Allowed API endpoint for this installation.
        vault: OS credential store shared with the resulting Device.
        stop: Event that cancels a pending login.
        report: Send user-facing status messages to the UI queue.
        browser: Open the login page in the user's default browser.
        connect: Construct a transport from an endpoint and credential.

    Returns:
        An authenticated Device. A saved key for another origin is rejected.
    """
    from device import Device, origin

    server = origin(url)
    saved = vault.read()
    if saved:
        if saved[0] != url:
            raise SetupError("Tallennettu kirjautuminen kuuluu toiselle palvelimelle.")
        device = Device(url, "", vault, connect)
        try:
            _retry_limited(stop, report, device.renew)
            return device
        except PermissionError as exc:
            if exc.args != (401,):
                raise
    report("Kirjaudu RHM-tilillesi selaimessa.")
    device = Device(url, "", vault, connect)

    def exchange(ticket):
        """Redeem the callback ticket before reporting browser success."""
        device.code = ticket
        _retry_limited(stop, report, device.renew)

    if login(server, browser, stop, exchange):
        return device
    if stop.is_set():
        raise Stopped
    raise SetupError("Kirjautuminen ei valmistunut. Tarkista oletusselain ja käynnistä uudelleen.")


def reference_audio(packet: dict) -> bytes:
    """Verify the packet's digest, size and PCM format and return WAV bytes."""
    raw = base64.b64decode(packet["wav"], validate=True)
    if not 44 <= len(raw) <= 4 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != packet["sha256"]:
        raise ValueError("Invalid reference digest")
    with wave.open(io.BytesIO(raw), "rb") as wav:
        frames = wav.getnframes()
        width = wav.getsampwidth() * wav.getnchannels()
        if (
            wav.getnchannels() not in (1, 2)
            or wav.getsampwidth() != 2
            or not 16000 <= wav.getframerate() <= 48000
            or not 0 < frames <= 30 * wav.getframerate()
            or len(wav.readframes(frames)) != frames * width
        ):
            raise ValueError("Invalid reference audio")
    return raw


def availability_error(error):
    """Translate a status request failure into a message without request details."""
    if isinstance(error, HTTPError):
        if error.code == 401 and error.headers.get_content_type() == "application/json":
            return "Palvelin ei hyväksy tilakyselyä (401). Tarkista palvelinversio."
        if error.code in (401, 403):
            return f"Yhteys estettiin ennen kirjautumista (HTTP {error.code})."
        return f"Palvelimen tilakysely epäonnistui (HTTP {error.code})."
    if isinstance(getattr(error, "reason", error), ssl.SSLCertVerificationError):
        return "Palvelimen TLS-varmennetta ei voitu vahvistaa."
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return "Palvelimeen ei saada yhteyttä. Yritetään uudelleen."
    return "Palvelimen tilavastaus ei kelpaa. Tarkista sovellusversio."


def campaign(url: str) -> dict:
    """Read the public campaign mode for url without sending a device key."""
    from device import origin

    origin(url)
    conn = Connection(url, "0" * 64)
    req = Request(url, headers={**conn.headers, "X-Voice-Availability": "1"}, method="POST")
    try:
        with conn.open(req, timeout=10) as response:
            data = json.loads(response.read(256))
            if not isinstance(data, dict) or data.get("mode") not in ("running", "paused", "ended"):
                raise ValueError("Invalid campaign response")
            return data
    except HTTPError as exc:
        if exc.code == 410:
            return {"mode": "ended"}
        raise


TRANSIENT_HTTP = {500, 502, 503, 504}
STATUS_INTERVAL = 15
GENERATION_RETRY = 60
MAX_BACKOFF = 60


def _connect(url, vault, stop, report, auto_retry):
    """Authenticate using the supplied vault, respecting stop and auto_retry.

    Use a separate delay for login so a failed connection cannot open a tight
    retry loop before a queue session exists.
    """
    while not stop.is_set():
        try:
            return authorize(url, vault, stop, report, connect=partial(Connection, stop=stop))
        except (URLError, TimeoutError, ConnectionError) as error:
            if not auto_retry or (
                isinstance(error, HTTPError) and error.code not in TRANSIENT_HTTP
            ):
                raise
            report("Yhteys katkesi. Yritetään kirjautumista uudelleen…")
            stop.wait(15)
    raise Stopped


def _rate_delay(error: HTTPError) -> int:
    """Read whole seconds from the coordinator, allowing for older servers."""
    value = error.headers.get("Retry-After", "") if error.headers else ""
    if value.isascii() and value.isdigit() and len(value) <= 2:
        return max(1, min(int(value), MAX_BACKOFF))
    return MAX_BACKOFF


def _retry_limited(stop, report, operation, *args, **kwargs):
    """Retry explicit refusals with the original lease and audio until stopped."""
    while True:
        try:
            return operation(*args, **kwargs)
        except HTTPError as error:
            if error.code != 429:
                raise
            delay = _rate_delay(error)
            error.close()
        report(f"Pyyntöraja täyttyi (HTTP 429). Jatketaan {delay} sekunnin kuluttua.")
        if stop.wait(delay):
            raise Stopped


class _RequestWindow:
    """One local budget for all requests to the coordinator across runs and threads."""

    # Leave room for network jitter and requests already in flight at startup.
    LIMIT = 232
    SECONDS = 61

    def __init__(self):
        """Retain monotonic timestamps only, never credentials or device identifiers."""
        self.lock = Lock()
        self.requests = deque()
        self.resume_at = 0.0

    def defer(self, seconds):
        """Apply the longest outstanding Retry-After to all network workers."""
        with self.lock:
            self.resume_at = max(self.resume_at, time.monotonic() + seconds)

    def acquire(self, stop=None):
        """Reserve a slot at dispatch, checking again after concurrent wakeups."""
        while True:
            if stop is not None and stop.is_set():
                raise Stopped
            with self.lock:
                now = time.monotonic()
                while self.requests and self.requests[0] <= now - self.SECONDS:
                    self.requests.popleft()
                deadline = self.resume_at
                if len(self.requests) >= self.LIMIT:
                    deadline = max(deadline, self.requests[0] + self.SECONDS)
                if deadline <= now:
                    self.requests.append(now)
                    return
            if stop is None:
                time.sleep(deadline - now)
            elif stop.wait(deadline - now):
                raise Stopped


# Public availability, login and the authenticated queue share the server's IP limit.
# Restarting generation must not reset it while the server is still counting.
_coordinator_requests = _RequestWindow()


class _QueueSession:
    """Coordinate one authenticated run across pauses and recoverable failures."""

    def __init__(
        self, device, reference, *, ready, stop, report, controls, release_requested, auto_retry,
        private_only=False, standby=False,
    ):
        """Bind an authenticated device and temporary reference path to run's callbacks.

        The backoff and status deadline are in seconds. Neither survives a new run.
        """
        self.device = device
        self.reference = reference
        self.ready = ready
        self.stop = stop
        self.report = report
        self.controls = controls
        self.release_requested = release_requested
        self.auto_retry = auto_retry
        if standby and not private_only:
            raise PermissionError(403)
        self.standby = standby
        self.private_only = private_only
        self.backoff = 5
        self.next_check = 0
        self.active = False
        self.match_pause = False
        self.supports_window = False
        self.renderer = None

    def _request(self, operation, *args, **kwargs):
        return _retry_limited(self.stop, self.report, operation, *args, **kwargs)

    def submit(self, job, pcm):
        """Keep the original audio and lease while waiting for upload capacity."""
        self._request(self.device.submit, job, pcm)

    def permitted(self) -> bool:
        """Refresh campaign state when due, then check local readiness and limits."""
        if self.controls is None:
            return self.ready()
        if time.monotonic() >= self.next_check:
            status = self._request(self.device.post, action="status")
            self.report(("progress", status))
            self.active = status["mode"] == "running"
            self.match_pause = status.get("pauseReason") == "match"
            self.supports_window = status.get("claimWindow") is True
            self.next_check = time.monotonic() + STATUS_INTERVAL
        return self.active and self.ready() and self.controls.allow()

    def _private_jobs(self, action):
        """Refuse ordinary leases even if an older server ignores the scope."""
        try:
            response = self._request(self.device.post, action=action, scope="private")
        except HTTPError as error:
            if error.code != 400:
                raise
            raise SetupError("Palvelin ei tue pelkkien omien generointien hakua.") from error
        except PermissionError as error:
            if error.args != (403,):
                raise
            raise SetupError("Omien generointien haku vaatii ylläpitäjän tilin.") from error
        if action == "claim":
            task = response["task"]
            jobs = [] if task is None else [task]
        else:
            jobs = response["tasks"]
        if not isinstance(jobs, list) or any(
            not isinstance(job, dict) or "private" not in job for job in jobs
        ):
            raise SetupError("Palvelin palautti väärän jonon töitä. Generointi keskeytettiin.")
        return jobs

    def claim(self):
        """Reset network backoff after a successful claim, even for an empty queue."""
        if self.private_only:
            jobs = self._private_jobs("claim")
            task = jobs[0] if jobs else None
        else:
            task = self._request(self.device.claim)
        self.backoff = 5
        return task

    def load_renderer(self):
        """Build a renderer for this reference and apply optional local limits."""
        from synthesis import load

        if self.controls is None:
            return load(self.reference, self.report)
        if sys.platform == "win32":
            from windows import ModelProcess

            self.renderer = ModelProcess(self.controls, self.stop, self.report)
            self.renderer.start(self.reference)
            return self.controls.wrap(self.renderer.render)
        return self.controls.wrap(load(self.reference, self.report, self.controls))

    def unload(self):
        """Dispose of the isolated Windows worker or release the local GPU cache."""
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None
        else:
            from synthesis import release_cache

            release_cache()

    def should_release(self):
        """Check whether the campaign or the user's pause rules require unloading."""
        return not self.active or bool(self.release_requested and self.release_requested())

    def pause_message(self):
        """Keep the live match explanation visible while the queue is paused."""
        if self.match_pause:
            return "Äänitalkoot ovat tauolla ottelun ajan. Ajo jatkuu automaattisesti."
        if not self.active:
            return "Äänitalkoot ovat tauolla."
        return "Tauolla. Odotetaan ajoehtojen täyttymistä."

    def _ensure_reference(self):
        if not self.reference.exists():
            audio = reference_audio(self._request(self.device.post, action="reference"))
            self.reference.write_bytes(audio)

    def _standby_load(self):
        self._ensure_reference()
        if self.stop.is_set():
            raise Stopped
        return self.load_renderer()

    def _attempt(self):
        """Standby uses singleton private leases and loads only after a validated claim."""
        if self.standby:
            self.report(("parallel", 1))
            return work(
                self.permitted, self.stop, self.report, self.claim, self.submit, self._standby_load,
                monitor=True, release_requested=self.should_release, unload=self.unload,
                standby=True,
            )
        self._ensure_reference()
        if self.supports_window and self.controls is not None:
            return pipeline(
                self.permitted,
                self.stop,
                self.report,
                self._window,
                self.submit,
                self.load_renderer,
                self.controls,
                self.should_release,
                self.unload,
                self.ready,
                restart_model=self.auto_retry,
                pause_message=self.pause_message,
            )
        self.report(("parallel", 1))
        work(
            self.permitted,
            self.stop,
            self.report,
            self.claim,
            self.submit,
            self.load_renderer,
            monitor=self.controls is not None,
            release_requested=self.should_release if self.release_requested else None,
            unload=self.unload,
        )

    def _window(self):
        """Fetch the server's fixed lease window without local resource data."""
        if self.private_only:
            jobs = self._private_jobs("claimWindow")
        else:
            jobs = self._request(self.device.post, action="claimWindow")["tasks"]
        self.backoff = 5
        return jobs

    def _retry_delay(self, error: Exception) -> int:
        """Return seconds to wait for this error, or propagate a terminal failure.

        HTTP 409 requires a new claim. HTTP 423 invalidates the cached campaign
        state. Never resend old audio after a lease conflict.
        """
        if isinstance(error, GenerationError):
            if not self.auto_retry:
                raise SetupError(
                    f"Generointi keskeytyi ({error}). Käynnistä ajo uudelleen."
                ) from error
            self.report(
                f"Generointi keskeytyi ({error}). Uusi yritys {GENERATION_RETRY} sekunnin kuluttua."
            )
            self.next_check = 0
            return GENERATION_RETRY
        # A campaign pause is a server instruction, independent of the retry preference.
        if isinstance(error, HTTPError) and error.code == 423:
            self.next_check = 0
            return 2
        if not self.auto_retry:
            raise error
        if isinstance(error, HTTPError):
            if error.code == 409:
                self.report("Varaus päättyi. Haetaan seuraava tehtävä.")
                return 2
            if error.code not in TRANSIENT_HTTP:
                raise error
        delay = self.backoff
        self.backoff = min(delay * 2, MAX_BACKOFF)
        self.report(f"Palvelu ei vastaa. Yritetään uudelleen {delay} sekunnin kuluttua.")
        return delay

    def run(self):
        """Wait interruptibly between attempts. Leave fatal errors to the UI."""
        while not self.stop.is_set():
            try:
                if not self.permitted():
                    self.report(self.pause_message())
                    self.stop.wait(1)
                    continue
                try:
                    self._attempt()
                finally:
                    if self.renderer is not None:
                        self.unload()
                return
            except (GenerationError, URLError, TimeoutError, ConnectionError) as error:
                if self.stop.is_set():
                    return
                delay = self._retry_delay(error)
            # Let the traceback release the renderer before waiting for another attempt.
            self.stop.wait(delay)


def run(
    url, vault, ready, stop, report, controls=None, release_requested=None, auto_retry=False,
    private_only=False, standby_device=None,
):
    """Run one user-approved session on the worker thread.

    Args:
        url: Fixed coordinator API endpoint.
        vault: Native credential store for authentication and renewal.
        ready: Predicate for user pause, idle and power conditions.
        stop: Event set by Stop or window shutdown.
        report: Thread-safe callback for messages, counts and progress updates.
        controls: Optional local resource policy and storage directory.
        release_requested: Optional predicate for dropping GPU state on pause.
        auto_retry: Retry transient failures while this session remains open.
        private_only: Never request work from the shared queue.
        standby_device: Device UUID with remembered permission for private remote jobs.

    The temporary reference belongs to this run. An ended campaign clears the
    saved login. Normal cancellation retains it for the next explicit start.
    """
    try:
        if standby_device is None:
            device = _connect(url, vault, stop, report, auto_retry)
        else:
            from device import Device

            if stop.is_set():
                return
            if not private_only:
                raise PermissionError(403)
            account = _retry_limited(stop, report, capabilities, url, vault)
            if not account["admin"] or account["device"] != standby_device:
                raise PermissionError(403)
            device = Device(url, "", vault, partial(Connection, stop=stop),
                            expected_device=standby_device)
        if stop.is_set():
            return
        if standby_device is None:
            report("Haetaan Kalervon ääninäytettä…")
        parent = controls.directory if controls is not None else None
        with tempfile.TemporaryDirectory(prefix="aanitalkoot-", dir=parent) as directory:
            session = _QueueSession(
                device,
                Path(directory) / "voice.wav",
                ready=ready,
                stop=stop,
                report=report,
                controls=controls,
                release_requested=release_requested,
                auto_retry=auto_retry,
                private_only=private_only, standby=standby_device is not None,
            )
            session.run()
    except Ended:
        report("ended")
        if vault.read():
            vault.clear()
    except Stopped:
        return
