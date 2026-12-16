"""Run inside the application virtual environment after explicit installer consent."""

import errno
import os
import platform
import subprocess
import sys
from pathlib import Path

from amd_setup import install_amd
from synthesis import accelerator, model_path, revision, uses_navi21


def pip(*args):
    """Run pip with the supplied arguments in this interpreter without a shared wheel cache."""
    command = [sys.executable, "-m", "pip", "--no-cache-dir", *args]
    if sys.platform != "win32":
        subprocess.run(command, check=True)
        return
    # Keep only a bounded tail in memory. Never persist URLs, credentials or paths.
    tail = b""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
        for line in child.stdout:
            tail = (tail + line)[-16384:]
            if getattr(sys.stdout, "buffer", None) is not None:
                try:
                    sys.stdout.buffer.write(line)
                    sys.stdout.buffer.flush()
                except OSError:
                    pass
        code = child.wait()
    if code:
        raise subprocess.CalledProcessError(code, command, output=tail)


def _file_failure(error, detail, win):
    """Identify filesystem errors from Python or pip."""
    if (
        getattr(error, "errno", None) == errno.ENOSPC
        or win == 112
        or any(item in detail for item in ("no space left", "winerror 112", "errno 28"))
    ):
        return "Levytila loppui. Vapauta tilaa myös Windowsin väliaikaistiedostoille."
    if win == 206 or "winerror 206" in detail:
        return "Windowsin tiedostopolku on liian pitkä (206)."
    if win == 32 or "winerror 32" in detail:
        return "Tiedosto on käytössä. Sulje Äänitalkoot ja kokeile uudelleen."
    if (
        isinstance(error, PermissionError)
        or win == 5
        or any(item in detail for item in ("permission denied", "winerror 5", "access is denied"))
    ):
        return "Käyttö estettiin. Tarkista kansion kirjoitusoikeudet ja suojaushistoria."
    return None


def _download_failure(error, detail):
    """Recognize common network and resolver errors without disclosing URLs."""
    if "404 client error" in detail or "http error 404" in detail:
        return "Ohjelmistopakettia ei löydy latauspalvelusta (HTTP 404)."
    if "certificate_verify_failed" in detail or "certificate verify failed" in detail:
        return "Latauspalvelun TLS-varmennetta ei voitu vahvistaa. Tarkista kellonaika ja verkko."
    if isinstance(error, (TimeoutError, ConnectionError)) or any(
        item in detail for item in ("timed out", "timeout", "connection", "getaddrinfo", "network")
    ):
        return "Yhteys latauspalveluun epäonnistui. Tarkista verkkoyhteys ja yritä uudelleen."
    if "no matching distribution" in detail or "resolutionimpossible" in detail:
        return "Yhteensopivaa ohjelmistopakettia ei löytynyt. Tarkista Python 3.12 x64."
    return None


def failure_reason(error):
    """Classify a local failure without returning raw exception or pip text."""
    if isinstance(error, SetupError):
        return str(error)
    detail = str(error).lower()
    if isinstance(error, subprocess.CalledProcessError):
        detail = (error.output or b"").decode("utf-8", "ignore").lower()
    win = getattr(error, "winerror", None)
    reason = _file_failure(error, detail, win)
    if reason:
        return reason
    reason = _download_failure(error, detail)
    if reason:
        return reason
    if "tuettua näytönohjainta" in detail or "gpu unavailable" in detail:
        return "PyTorch ei tunnista valittua GPU:ta. Tarkista näytönohjainvalinta ja ajuri."
    if isinstance(error, ImportError) or win in (126, 127, 1114):
        return "Ohjelmistokirjastoa ei voitu ladata. Tarkista Python- ja GPU-asennus."
    if isinstance(error, SystemExit):
        return "Tarkista 64-bittinen Windows, Python 3.12 x64 ja näytönohjainvalinta."
    return "Vaihe epäonnistui. Ilmoita tuelle vaihe ja virhekoodi."


def run_logged(gpu, path):
    """Append safe phase names and error codes to the Windows installer's UTF-16 log."""
    phase = "Asennuksen käynnistys"

    def report(message):
        nonlocal phase
        phase = message
        try:
            with path.open("a", encoding="utf-16-le", newline="") as stream:
                stream.write(message + "\r\n")
        except OSError:
            # Even a full disk or unavailable log must not hide the installation result.
            pass
        if sys.stdout is not None:
            try:
                print(message, flush=True)
            except (OSError, UnicodeError):
                pass

    try:
        install(gpu, report)
    except (Exception, SystemExit) as error:
        code = getattr(error, "winerror", None) or getattr(error, "errno", None)
        category = type(error).__name__
        if isinstance(error, subprocess.CalledProcessError):
            category = f"pip {error.returncode}"
        elif isinstance(code, int):
            category += f" {code}"
        report(f"{phase} — {failure_reason(error)} ({category})")
        return 1
    report("Puhemalli ja ohjelmistot asennettu.")
    return 0


class SetupError(RuntimeError):
    """Fixed local diagnostic without exception details or device identifiers."""


def check_compute(torch, amd, navi, report):
    """Verify the actual runtime and execute GPU arithmetic before downloading weights."""
    device, name = accelerator(torch)
    if bool(torch.version.hip) != amd:
        raise SetupError(
            "PyTorch ei tunnista valittua GPU-alustaa. Tarkista ajuri ja asennusvalinta."
        )
    if amd and uses_navi21(torch) != navi:
        raise SetupError(
            "GPU-arkkitehtuuri ei vastaa pakettia. Tarkista gfx1030-valinta ja oletusnäytönohjain."
        )
    if sys.platform != "win32":
        print(name)
    report("GPU-laskentatesti ennen mallin latausta")
    try:
        # Moving the result to the host also waits for asynchronous kernel errors.
        matrix = torch.ones((32, 32), device=device, dtype=torch.float32)
        result = (matrix @ matrix).cpu()
        if not (result == 32).all().item():
            raise ValueError
    except Exception as error:
        raise SetupError(
            "GPU-laskentatesti epäonnistui. Tarkista ajuri ja näytönohjaimen tuki."
        ) from error


def install(gpu, report=print):
    """Install the selected GPU stack and download the pinned model into the app.

    The gpu argument is nvidia, amd, gfx1030, reuse or mps. Reject unsupported platform pairs
    and system interpreters before invoking pip. Report each phase before starting it.
    """
    report("Python-ympäristön tarkistus")
    supported = {
        ("win32", "amd64"): ("nvidia", "amd", "gfx1030", "reuse"),
        ("darwin", "arm64"): ("mps",),
        ("linux", "x86_64"): ("nvidia",),
    }
    if (
        sys.prefix == sys.base_prefix
        or sys.version_info[:2] not in ((3, 11), (3, 12))
        or gpu not in supported.get((sys.platform, platform.machine().lower()), ())
    ):
        raise SystemExit("Tarkista Python 3.11/3.12, virtuaaliympäristö, käyttöjärjestelmä ja GPU.")
    os.environ["HF_HOME"] = str(model_path / ".hf")
    os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", GRADIO_ANALYTICS_ENABLED="False")
    amd = gpu in ("amd", "gfx1030", "reuse")
    navi = False
    if amd:
        navi = install_amd(gpu, pip, report)
    elif gpu == "nvidia":
        report("PyTorchin NVIDIA CUDA -version asennus")
        pip(
            "install",
            "torch==2.9.1",
            "torchaudio==2.9.1",
            "torchvision==0.24.1",
            "--index-url",
            "https://download.pytorch.org/whl/cu126",
        )
    report("VoxCPM:n ja muiden Python-pakettien asennus")
    desktop = (
        ["pywin32==311", "pystray==0.19.5", "pillow>=11,<13"]
        if sys.platform == "win32"
        else ["keyring==25.6.0"]
    )
    # Keep AMD local version tags pinned while resolving VoxCPM dependencies.
    stack = (
        (
            "torch==2.14.0+rocm10.2.0",
            "torchaudio==2.11.0.3+rocm10.2.0",
            "torchvision==0.29.0+rocm10.2.0",
            "torchcodec==0.16.0",
        )
        if navi
        else ("torch==2.9.1", "torchaudio==2.9.1", "torchvision==0.24.1", "torchcodec==0.9.0")
    )
    pip(
        "install",
        "certifi",
        "cryptography>=41",
        "psutil==7.0.0",
        *desktop,
        "voxcpm==2.0.3",
        "transformers==4.57.6",
        *stack,
    )
    report("Ohjelmistopakettien yhteensopivuuden tarkistus")
    pip("check")
    report("PyTorchin käynnistys")
    import torch

    report("Näytönohjaimen tarkistus")
    check_compute(torch, amd, navi, report)
    report("Torchaudion käynnistys")
    import torchaudio  # noqa: F401

    # Fail before downloading the weights if the installed runtime cannot import the model.
    report("VoxCPM:n käynnistys")
    from huggingface_hub import snapshot_download
    from voxcpm import VoxCPM  # noqa: F401

    report("VoxCPM2-puhemallin lataus Hugging Facesta")
    snapshot_download("openbmb/VoxCPM2", revision=revision, local_dir=str(model_path))


if __name__ == "__main__":
    if sys.platform == "win32" and sys.argv[2:] == ["--log"]:
        location = Path(os.environ["LOCALAPPDATA"]) / "RHM-Aanitalkoot" / "asennus.log"
        raise SystemExit(run_logged(sys.argv[1], location))
    install(sys.argv[1])
