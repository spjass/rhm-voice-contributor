"""Render local tests and queue jobs with the installed VoxCPM2 snapshot."""

import hashlib
import json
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


# These hashes and the BF16 layout belong to the exact snapshot above.
_HEADER_SHA = "2f39e81c0dc82ecf1af63adea5cfcfc0e624bc6d9e7cf6661414a6edcfde6af6"
_WEIGHTS_SHA = "f7f964cfa9da23653baec6e6f7750719977ad944ed9f95fe52fe3a620506891d"
_VAE_SHA = "94b5d51e107e0507d4acc976cfdadb64edd6fd06d1f751dadbf2fd1594274bf1"


class ModelIntegrityError(ValueError):
    """The local model does not match the pinned snapshot."""


def _stream_weights(torch, device, report):
    """Copy the pinned BF16 tensors to device one at a time without mmap.

    Check the exact header before using any shape or offset. The blocking
    device copy lets us release each host buffer before reading the next.
    """
    with (model_path / "model.safetensors").open("rb") as source:
        prefix = source.read(8)
        if int.from_bytes(prefix, "little") != 71496:
            raise ModelIntegrityError
        header = source.read(71496)
        if hashlib.sha256(header).hexdigest() != _HEADER_SHA:
            raise ModelIntegrityError
        digest = hashlib.sha256(prefix + header)
        entries = json.loads(header)
        entries.pop("__metadata__", None)
        ordered = sorted(entries.items(), key=lambda item: item[1]["data_offsets"][0])
        weights = {}
        for index, (name, spec) in enumerate(ordered, 1):
            if index == 1 or index % 32 == 0 or index == len(ordered):
                report(f"Ladataan mallipainoja · {index}/{len(ordered)}")
            start, end = spec["data_offsets"]
            data = bytearray(end - start)
            if source.readinto(data) != len(data):
                raise ModelIntegrityError
            digest.update(data)
            weights[name] = (
                torch.frombuffer(data, dtype=torch.bfloat16).reshape(spec["shape"]).to(device)
            )
            del data
        if source.read(1) or digest.hexdigest() != _WEIGHTS_SHA:
            raise ModelIntegrityError
        return weights


def _load_streamed_model(torch, device, report):
    """Build VoxCPM2 with empty parameters and keep its runtime buffers real."""
    from transformers.integrations.accelerate import init_empty_weights
    from voxcpm.model.voxcpm2 import (
        AudioVAEV2,
        LlamaTokenizerFast,
        VoxCPM2Model,
        VoxCPMConfig,
        get_dtype,
    )

    report("Luetaan mallin asetuksia…")
    config = VoxCPMConfig.model_validate_json(
        (model_path / "config.json").read_text(encoding="utf-8")
    )
    report("Alustetaan tekstinkäsittelyä…")
    tokenizer = LlamaTokenizerFast.from_pretrained(str(model_path), local_files_only=True)
    report("Ladataan äänikoodekkia…")
    vae = AudioVAEV2(config=config.audio_vae_config) if config.audio_vae_config else AudioVAEV2()
    with (model_path / "audiovae.pth").open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != _VAE_SHA:
            raise ModelIntegrityError
        source.seek(0)
        checkpoint = torch.load(source, map_location="cpu", weights_only=True)

    report("Alustetaan mallin rakennetta…")
    # Match VoxCPM2.from_local inference precision, without a full FP32 copy.
    with init_empty_weights(include_buffers=False):
        model = VoxCPM2Model(config, tokenizer, vae, device=device)
    model.to(get_dtype(model.config.dtype))
    model.audio_vae.float()
    weights = _stream_weights(torch, device, report)
    report("Liitetään mallipainoja…")
    for name, value in checkpoint.get("state_dict", checkpoint).items():
        weights["audio_vae." + name] = value
    model.load_state_dict(weights, strict=True, assign=True)
    report("Viimeistellään mallia näytönohjaimella…")
    return model.to(device).eval()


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
    if sys.platform == "win32" and device == "cuda" and not torch.version.hip:
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        threads = torch.get_num_threads()
        try:
            torch.set_num_threads(1)
            tts = _load_streamed_model(torch, device, report)
            torch.cuda.synchronize()
        finally:
            torch.set_num_threads(threads)
    else:
        tts = VoxCPM.from_pretrained(
            str(model_path),
            local_files_only=True,
            load_denoiser=False,
            optimize=False,
            device=device,
        ).tts_model

    report("Käsitellään Kalervon ääninäytettä…")
    generate = cached_generator(tts, reference)
    resample = torchaudio.transforms.Resample(tts.sample_rate, 24000)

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
