"""Render local tests and queue jobs with the installed VoxCPM2 snapshot."""

import os
import re
import sys
from pathlib import Path

from client import prompt

folder = Path(__file__).resolve().parent
# Signed releases share the original installation's model and test directory.
if folder.parent.name == ".aanitalkoot-updates":
    folder = folder.parent.parent
revision = "7936080b41163874f38610f46f438e2c0757f9fd"
model_path = folder / "models" / revision


def accelerator(torch):
    """Return the PyTorch device and local display name, or fail without CPU fallback."""
    if sys.platform == "darwin":
        if torch.backends.mps.is_available():
            return "mps", "Apple Metal (MPS)"
    elif torch.cuda.is_available():
        return "cuda", torch.cuda.get_device_name(0)
    raise RuntimeError("Tuettua näytönohjainta ei löytynyt.")


def cached_generator(tts, reference):
    """Bind one verified reference path to a VoxCPM2 speech model.

    Return a job-to-tensor callable. Its cached reference features live only as
    long as the renderer and never incorporate earlier generated speech.
    """
    # One verified reference per loaded renderer. Never extend it with prior speech.
    cache = tts.build_prompt_cache(reference_wav_path=str(reference))

    def generate(job):
        """Render a validated job using its assigned diffusion step count."""
        audio, _, _ = tts.generate_with_prompt_cache(
            target_text=re.sub(r"\s+", " ", prompt(job)),
            prompt_cache=cache,
            min_len=2,
            max_len=512,
            inference_timesteps=job["steps"],
            cfg_value=2.0,
            retry_badcase=False,
        )
        return audio

    return generate


def load(reference, report, controls=None):
    """Load the pinned local model and return a job-to-samples callable.

    Args:
        reference: Path to the verified WAV or the user's local test WAV.
        report: Callback for local model loading messages.
        controls: Optional resource settings read again before each take.

    Returns:
        A renderer producing mono floating-point samples at 24 kHz.
    """
    os.environ["HF_HOME"] = str(model_path / ".hf")
    os.environ.update(
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        GRADIO_ANALYTICS_ENABLED="False",
        MODELSCOPE_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
    )
    report("Käynnistetään PyTorch…")
    import torch
    import torchaudio
    report("Käynnistetään VoxCPM2…")
    from voxcpm import VoxCPM

    if not model_path.is_dir():
        raise RuntimeError("Missing model")
    report("Alustetaan näytönohjainta…")
    device, name = accelerator(torch)

    def configure():
        """Apply current thread and memory budgets on the synthesis thread."""
        if controls is None:
            return
        values = controls.values
        threads = max(1, (os.cpu_count() or 1) * values["cpu"] // 100)
        if torch.get_num_threads() != threads:
            torch.set_num_threads(threads)
        backend = torch.mps if device == "mps" else torch.cuda
        backend.set_per_process_memory_fraction(values["vram"] / 100)
        controls.memory = (
            backend.current_allocated_memory if device == "mps" else backend.memory_allocated
        )
        controls.name = name

    configure()
    report("Ladataan mallia · " + name)
    model = VoxCPM.from_pretrained(
        str(model_path), local_files_only=True, load_denoiser=False, optimize=False, device=device
    )

    report("Käsitellään Kalervon ääninäytettä…")
    generate = cached_generator(model.tts_model, reference)
    resample = torchaudio.transforms.Resample(model.tts_model.sample_rate, 24000)

    @torch.inference_mode()
    def render(job):
        """Synthesize one job and resample the waveform for the coordinator."""
        configure()
        signal = generate(job).to(device="cpu", dtype=torch.float32).flatten()
        return resample(signal).tolist()

    return render


def release_cache():
    """Synchronize the GPU and release unused memory after dropping the renderer."""
    import gc

    import torch

    backend = torch.mps if sys.platform == "darwin" else torch.cuda
    backend.synchronize()
    gc.collect()
    backend.empty_cache()
