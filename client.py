"""Validate coordinator input, build prompts and encode outgoing audio."""

import math
import re
import sys
import unicodedata
from array import array
from collections.abc import Sequence
from urllib.parse import urlsplit

# The server uses a fixed window for this protocol version. Never send local limits.
BATCH_SIZES = (1, 2, 4, 8, 16, 24, 32, 64, 128, 192, 256)
MAX_WINDOW = 256
AUTO_MAX = 32

EMOTIONS = {
    "neutral": ("neutraali", "neutral"),
    "excited": ("innostunut", "excited"),
    "elated": ("riemuitseva", "elated"),
    "surprised": ("yllättynyt", "surprised"),
    "disappointed": ("pettynyt", "disappointed"),
    "irritated": ("ärtynyt", "irritated"),
    "concerned": ("huolestunut", "concerned"),
    "tense": ("jännittynyt", "tense"),
    "amused": ("huvittunut", "amused"),
    "dramatic": ("dramaattinen", "dramatic"),
    "analytical": ("analyyttinen", "analytical"),
    "whispered": ("kuiskaava", "whispered"),
}
TEMPOS = {"slow": ("hidas", "slow"), "normal": ("normaali", "normal"), "fast": ("nopea", "fast")}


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
    if not isinstance(job, dict) or set(job) - {"direction", "private"} != {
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
    if "private" in job:
        private = job["private"]
        if (
            not isinstance(private, dict)
            or set(private) != {"seed", "flowSteps"}
            or type(private["seed"]) is not int
            or not 1 <= private["seed"] <= 2147483647
            or type(private["flowSteps"]) is not int
            or not 1 <= private["flowSteps"] <= 99
        ):
            raise ValueError("Virheellinen uusintaotto.")
    if "direction" in job:
        delivery = job["direction"]
        if (
            not isinstance(delivery, dict)
            or set(delivery) != {"emotion", "intensity", "tempo"}
            or not isinstance(delivery["emotion"], str)
            or delivery["emotion"] not in EMOTIONS
            or type(delivery["intensity"]) is not int
            or not 1 <= delivery["intensity"] <= 5
            or not isinstance(delivery["tempo"], str)
            or delivery["tempo"] not in TEMPOS
        ):
            raise ValueError("Virheellinen äänenpaino.")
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

    Kalervo v2 specifies delivery explicitly. Legacy jobs use the numbered hints.
    """
    validate_job(job)
    fi = job["lang"] == "fi"
    if "direction" in job:
        delivery = job["direction"]
        emotion = EMOTIONS[delivery["emotion"]]
        tempo = TEMPOS[delivery["tempo"]]
        intensity = delivery["intensity"]
        text = unicodedata.normalize("NFC", job["text"]).strip()
        if job["form"] != "sentence" and not text.endswith((".", "!", "?")):
            text += "."
        if fi:
            return (
                f"(Selosta jääkiekkoa suomeksi. Sävy on {emotion[0]}, "
                f"voimakkuus {intensity}/5 ja puhetahti {tempo[0]}.){text}"
            )
        return (
            f"(Call ice hockey in English with {emotion[1]} delivery, "
            f"intensity {intensity}/5 and a {tempo[1]} pace.){text}"
        )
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
