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


def navi21(name):
    """Recognize desktop Navi 21 models before any PyTorch runtime is present."""
    return bool(re.search(r"\bRX\s*(?:6800|6900|6950)\s*(?:XT)?\b", name, re.I))


def uses_navi21(torch):
    """Read the actual HIP target, including builds that suffix it with feature flags."""
    if not torch.version.hip:
        return False
    props = torch.cuda.get_device_properties(0)
    target = getattr(props, "gcnArchName", "")
    if target:
        return target.split(":")[0] == "gfx1030"
    return navi21(torch.cuda.get_device_name(0))


def _batch_prompt(tts, cache, jobs):
    """Build a causal right-padded prefix and independent limits per utterance."""
    import torch

    if cache["mode"] != "reference":
        raise ValueError("Expected a reference-only prompt")
    tokens = [list(tts.text_tokenizer(re.sub(r"\s+", " ", prompt(job)))) for job in jobs]
    limits = [min(512, 6 * len(row) + 10) for row in tokens]
    ref, audio, _, audio_mask = tts._make_ref_prefix(cache["ref_audio_feat"], "cpu")
    lengths = [len(ref) + len(row) + 1 for row in tokens]
    width = max(lengths)
    if width + max(limits) > tts.config.max_length:
        raise ValueError("Speech context too long")
    ids = torch.zeros(len(jobs), width, dtype=torch.long)
    ids[:, : len(ref)] = ref
    for i, row in enumerate(tokens):
        ids[i, len(ref) : lengths[i]] = torch.tensor(row + [tts.audio_start_token])
    # Reference-only conditioning is identical for every row. Text positions
    # have a zero audio mask, so we only have to encode the reference once.
    dtype = tts.base_lm.embed_tokens.weight.dtype
    ref_embed = tts.enc_to_lm_proj(tts.feat_encoder(audio[None].to(tts.device, dtype)))
    text = tts.base_lm.embed_tokens(ids.to(tts.device))
    if tts.config.lm_config.use_mup:
        text = text * tts.config.lm_config.scale_emb
    mask = audio_mask.to(tts.device).bool()[None, :, None]
    prefix = torch.where(mask, ref_embed, text[:, : len(ref)])
    text[:, : len(ref)] = prefix
    hidden, base_keys = tts.base_lm(inputs_embeds=text, is_causal=True)
    head = hidden[:, : len(ref)]
    hidden[:, : len(ref)] = torch.where(mask, tts.fsq_layer(head), head)
    features = torch.zeros_like(hidden)
    features[:, : len(ref)] = ref_embed * mask
    fused = tts.fusion_concat_proj(torch.cat((hidden, features), -1))
    residual, residual_keys = tts.residual_lm(inputs_embeds=fused, is_causal=True)
    rows = torch.arange(len(jobs), device=tts.device)
    ends = torch.tensor(lengths, device=tts.device)
    return (
        hidden[rows, ends - 1],
        residual[rows, ends - 1],
        ends,
        limits,
        base_keys,
        residual_keys,
        width,
    )


class _SpeechDecoder:
    """One batch's private MiniCPM4 cache. Never mutate the single-job cache."""

    def __init__(self, lm, keys, capacity):
        """Reserve just the current prompt and its bounded output."""
        self.lm = lm
        self.layers = []
        for key, value in keys:
            batch, heads, length, dim = key.shape
            pair = key.new_zeros((2, batch, heads, capacity, dim))
            pair[0, :, :, :length] = key
            pair[1, :, :, :length] = value
            self.layers.append(pair)

    def step(self, hidden, positions, slot, mask):
        """Apply each row's true rotary position while skipping its padding gap."""
        import torch
        from voxcpm.modules.minicpm4.model import apply_rotary_pos_emb

        if self.lm.rope_emb is not None:
            cos, sin = self.lm.rope_emb(positions[:, None, None])
        for layer, pair in zip(self.lm.layers, self.layers, strict=True):
            attn = layer.self_attn
            x = layer.input_layernorm(hidden)
            shape = (len(x), -1, 1, attn.head_dim)
            q, k = attn.q_proj(x).view(shape), attn.k_proj(x).view(shape)
            if self.lm.rope_emb is not None:
                q, k = apply_rotary_pos_emb(q, k, cos, sin)
            pair[0, :, :, slot : slot + 1] = k
            pair[1, :, :, slot : slot + 1] = attn.v_proj(x).view(shape)
            out = torch.nn.functional.scaled_dot_product_attention(
                q.contiguous(), pair[0], pair[1], attn_mask=mask, enable_gqa=True
            )
            scale = layer.scale_depth / layer.num_hidden_layers**0.5 if layer.use_mup else 1
            hidden = hidden + attn.o_proj(out.flatten(1)) * scale
            hidden = hidden + layer.mlp(layer.post_attention_layernorm(hidden)) * scale
        return self.lm.norm(hidden)


def _batch_audio(tts, cache, jobs):
    """Generate reference-conditioned speech in lockstep, stopping each row separately."""
    import torch

    steps = jobs[0]["steps"]
    if any(job["steps"] != steps for job in jobs):
        raise ValueError("Mixed diffusion schedules")
    hidden, residual, ends, limits, keys, extra, width = _batch_prompt(tts, cache, jobs)
    capacity = width + max(limits)
    base = _SpeechDecoder(tts.base_lm, keys, capacity)
    secondary = _SpeechDecoder(tts.residual_lm, extra, capacity)
    del keys, extra
    columns = torch.arange(capacity, device=tts.device)
    valid = columns[None, :] < ends[:, None]
    condition = hidden.new_zeros(len(jobs), tts.audio_vae.latent_dim, tts.patch_size)
    patches = []
    lengths = [0] * len(jobs)
    for i in range(max(limits)):
        state = torch.cat((tts.lm_to_dit_proj(hidden), tts.res_to_dit_proj(residual)), -1)
        condition = tts.feat_decoder(
            mu=state, patch_size=tts.patch_size, cond=condition, n_timesteps=steps, cfg_value=2.0
        ).contiguous()
        patches.append(condition)
        flags = tts.stop_head(tts.stop_actn(tts.stop_proj(hidden))).argmax(-1).tolist()
        for row, flag in enumerate(flags):
            if not lengths[row] and ((i > 2 and flag == 1) or i + 1 >= limits[row]):
                lengths[row] = i + 1
        if all(lengths):
            break
        slot = width + i
        valid[:, slot] = True
        mask = valid[:, None, None, :].contiguous()
        features = tts.feat_encoder(condition.transpose(1, 2).unsqueeze(1).contiguous())
        embedding = tts.enc_to_lm_proj(features)[:, 0]
        hidden = tts.fsq_layer(base.step(embedding, ends + i, slot, mask))
        fused = tts.fusion_concat_proj(torch.cat((hidden, embedding), -1))
        residual = secondary.step(fused, ends + i, slot, mask)
    # Trim before decoding. Padding a short take with another row's duration
    # would alter the waveform at its end and waste codec memory.
    del base, secondary
    latent = torch.cat(patches, dim=-1)
    return [
        tts.audio_vae.decode(latent[j : j + 1, :, : n * tts.patch_size].contiguous().float()).cpu()
        for j, n in enumerate(lengths)
    ]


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

    generate.batch = lambda jobs: _batch_audio(tts, cache, jobs)
    return generate


# These hashes and the BF16 layout belong to the exact snapshot above.
_HEADER_SHA = "2f39e81c0dc82ecf1af63adea5cfcfc0e624bc6d9e7cf6661414a6edcfde6af6"
_WEIGHTS_SHA = "f7f964cfa9da23653baec6e6f7750719977ad944ed9f95fe52fe3a620506891d"
_VAE_SHA = "94b5d51e107e0507d4acc976cfdadb64edd6fd06d1f751dadbf2fd1594274bf1"


class ModelIntegrityError(ValueError):
    """The local model does not match the pinned snapshot."""


def _stream_weights(torch, device, report, fp32=False):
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
            tensor = torch.frombuffer(data, dtype=torch.bfloat16).reshape(spec["shape"])
            weights[name] = tensor.float().to(device) if fp32 else tensor.to(device)
            del tensor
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
    # RDNA 2 lacks native BF16 matrix operations. Match the caches and parameters.
    fp32 = uses_navi21(torch)
    if fp32:
        config.dtype = "float32"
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
    weights = _stream_weights(torch, device, report, fp32)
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
    if (
        sys.platform == "win32"
        and device == "cuda"
        and (not torch.version.hip or uses_navi21(torch))
    ):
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
        if isinstance(job, list):
            return [resample(signal.float().flatten()).tolist() for signal in generate.batch(job)]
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
