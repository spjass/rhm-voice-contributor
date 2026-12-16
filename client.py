"""Validate coordinator input, build prompts and encode outgoing audio."""

import math
import re
import sys
from array import array
from collections.abc import Sequence
from urllib.parse import urlsplit

# The server uses a fixed window for this protocol version. Never send local limits.
BATCH_SIZES = (1, 2, 4, 8, 16, 24, 32, 64, 128, 192, 256)
MAX_WINDOW = 256
AUTO_MAX = 32


def endpoint(value: str) -> str:
    """Build the API URL from a bare server origin. Allow HTTP only for local tests."""
    server = urlsplit(value.strip())
    if (
        server.scheme != "https"
        and not (server.scheme == "http" and server.hostname in ("localhost", "127.0.0.1", "::1"))
        or not server.hostname
        or server.username is not None
        or server.password is not None
        or server.query
        or server.fragment
        or server.path not in ("", "/")
        or any(c.isspace() or c == "\\" for c in server.netloc)
    ):
        raise ValueError("Tarkista palvelimen HTTPS-osoite.")
    return server.scheme + "://" + server.netloc + "/api/voice-contributor"


def validate_job(job: object) -> None:
    """Reject unknown fields, invalid leases and unsupported synthesis instructions.

    The job is untrusted JSON. Validate it before loading a model or constructing
    a prompt. Return None on success and raise ValueError on a protocol mismatch.
    """
    if not isinstance(job, dict) or set(job) != {
        "id",
        "lease",
        "text",
        "form",
        "lang",
        "steps",
        "take",
        "style",
    }:
        raise ValueError("Virheellinen tehtävä.")
    sentence = job["form"] == "sentence"
    text = job["text"]
    if (
        not all(
            isinstance(job[k], str) and re.fullmatch("[a-f0-9]{64}", job[k])
            for k in ("id", "lease")
        )
        or job["lang"] not in ("fi", "en")
        or job["form"] not in ("possession", "pass", "return", "sentence", "team")
        or job["form"] == "possession"
        and job["lang"] != "fi"
        or type(job["take"]) is not int
        or not 1 <= job["take"] <= 5
        or job["steps"] != (4 if sentence else 8)
        or job["style"] not in (("goal", "flow", "action") if sentence else ("name",))
        or not isinstance(text, str)
        or not text.strip()
        or len(text) > 400
        or not text.isprintable()
        or any(c in text for c in "{}()<>")
    ):
        raise ValueError("Tehtävä ei vastaa äänikirjaston sääntöjä.")


def prompt(job: dict) -> str:
    """Build the spoken text and delivery instructions for a validated job.

    The one-based take number selects a language-specific direction. The caller
    must keep this mapping aligned with the numbered recordings on the server.
    """
    validate_job(job)
    fi = job["lang"] == "fi"
    direction = (
        ("Selkeästi.", "Rauhallisesti.", "Nopeasti.", "Painokkaasti.", "Energisesti.")
        if fi
        else ("Clearly.", "Calmly.", "Quickly.", "With emphasis.", "Energetically.")
    )
    delivery = {
        "name": "Short player or team call.",
        "goal": "Ecstatic goal celebration!",
        "action": "Excited live play by play.",
        "flow": "Conversational commentary.",
    }[job["style"]]
    lang = "Finnish" if fi else "English"
    return f"({lang} hockey commentary. {delivery} {direction[job['take'] - 1]}){job['text']}"


def can_run(consent: bool, paused: bool, idle_only: bool, idle: bool) -> bool:
    """Return whether consent, pause and the optional idle requirement allow work.

    Args:
        consent: Whether the user started this session.
        paused: Whether the user explicitly paused it.
        idle_only: Require an idle desktop when true.
        idle: Current idle state, ignored unless idle_only is enabled.
    """
    return consent and not paused and (not idle_only or idle)


def encode_pcm(samples: Sequence[float]) -> bytes:
    """Scale finite mono samples at 24 kHz to signed little-endian 16-bit PCM bytes.

    Raises:
        ValueError: The clip is outside 0.2–20 seconds or lacks usable signal.
    """
    if not 4800 <= len(samples) <= 480000 or not all(math.isfinite(x) for x in samples):
        raise ValueError("Virheellinen äänipuskuri.")
    peak = max(map(abs, samples))
    if peak < 0.01 or max(samples) - min(samples) < 0.02:
        raise ValueError("Äänitteessä ei ole puhetta.")
    pcm = array("h", (int(v * 29000 / peak) for v in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()
