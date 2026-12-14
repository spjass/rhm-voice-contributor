"""Client-side validation and opt-in Kalervo work loop."""
from array import array
import math
import re
import sys
from urllib.parse import urlsplit


def endpoint(value):
    server = urlsplit(value.strip())
    if (server.scheme != "https" and not (server.scheme == "http" and server.hostname in ("localhost","127.0.0.1","::1"))
            or not server.hostname or server.username is not None or server.password is not None
            or server.query or server.fragment or server.path not in ("", "/")
            or any(c.isspace() or c == chr(92) for c in server.netloc)):
        raise ValueError("Tarkista palvelimen HTTPS-osoite.")
    return server.scheme + "://" + server.netloc + "/api/voice-contributor"


def validate_job(job):
    if not isinstance(job, dict) or set(job) != {"id","lease","text","form","lang","steps","take","style"}:
        raise ValueError("Virheellinen tehtävä.")
    sentence = job["form"] == "sentence"
    text = job["text"]
    if (not all(isinstance(job[k],str) and re.fullmatch("[a-f0-9]{64}",job[k]) for k in ("id","lease"))
            or job["lang"] not in ("fi","en")
            or job["form"] not in ("possession","pass","return","sentence","team")
            or job["form"] == "possession" and job["lang"] != "fi"
            or type(job["take"]) is not int or not 1 <= job["take"] <= 5
            or job["steps"] != (4 if sentence else 8)
            or job["style"] not in (("goal","flow","action") if sentence else ("name",))
            or not isinstance(text,str) or not text.strip() or len(text)>400
            or not text.isprintable() or any(c in text for c in "{}()<>")):
        raise ValueError("Tehtävä ei vastaa äänikirjaston sääntöjä.")


def prompt(job):
    validate_job(job)
    fi = job["lang"] == "fi"
    direction = ("Selkeästi.", "Rauhallisesti.", "Nopeasti.", "Painokkaasti.", "Energisesti.") if fi else (
        "Clearly.", "Calmly.", "Quickly.", "With emphasis.", "Energetically.")
    delivery = {"name":"Short player or team call.", "goal":"Ecstatic goal celebration!",
                "action":"Excited live play by play.", "flow":"Conversational commentary."}[job["style"]]
    lang = "Finnish" if fi else "English"
    return f"({lang} hockey commentary. {delivery} {direction[job['take']-1]}){job['text']}"


def can_run(consent, paused, idle_only, idle):
    return consent and not paused and (not idle_only or idle)


def encode_pcm(samples):
    if not 4800 <= len(samples) <= 480000 or not all(math.isfinite(x) for x in samples):
        raise ValueError("Virheellinen äänipuskuri.")
    peak = max(map(abs,samples))
    if peak < .01 or max(samples)-min(samples) < .02:
        raise ValueError("Äänitteessä ei ole puhetta.")
    pcm = array("h",(int(v*29000/peak) for v in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()
