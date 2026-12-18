"""Render local tests and queue jobs with the installed VoxCPM2 snapshot."""

import hashlib
import json
import os
import re
import sys
from array import array
from pathlib import Path

from client import prompt

# The wire "steps" field is part of the existing library key (4 for sentences,
# 8 for names). Do not rewrite it or change the IDs of already recorded lines.
INFERENCE_STEPS = 12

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
    """Keep only active MiniCPM4 rows. Positions are local to each utterance."""

    def __init__(self, lm):
        """Own the key/value buffers for one language model."""
        self.lm = lm
        self.layers = []

    def resize(self, keep, keys, count, capacity):
        """Repack survivors and add prompt keys without ever sharing rows."""
        if keys is None:
            for i, old in enumerate(self.layers):
                self.layers[i] = old.index_select(1, keep)
            return
        for i in range(len(self.lm.layers)):
            old = self.layers[i] if i < len(self.layers) else None
            key, value = keys[i]
            _, heads, length, dim = key.shape
            pair = key.new_zeros((2, count, heads, capacity, dim))
            pair[0, len(keep) :, :, :length] = key
            pair[1, len(keep) :, :, :length] = value
            if len(keep):
                copied = min(capacity, old.size(3))
                pair[:, : len(keep), :, :copied] = old[:, :, :, :copied].index_select(1, keep)
            if old is None:
                self.layers.append(pair)
            else:
                self.layers[i] = pair

    def grow(self, capacity):
        """Expand only when a live utterance crosses a cache block boundary."""
        for i, old in enumerate(self.layers):
            pair = old.new_zeros((*old.shape[:3], capacity, old.size(4)))
            pair[:, :, :, : old.size(3)] = old
            self.layers[i] = pair

    def step(self, hidden, positions, rows, mask):
        """Append one token per row at its own position after the unpadded prefix."""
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
            pair[0, rows, :, positions] = k.squeeze(2)
            pair[1, rows, :, positions] = attn.v_proj(x).view(shape).squeeze(2)
            out = torch.nn.functional.scaled_dot_product_attention(
                q.contiguous(), pair[0], pair[1], attn_mask=mask, enable_gqa=True
            )
            scale = layer.scale_depth / layer.num_hidden_layers**0.5 if layer.use_mup else 1
            hidden = hidden + attn.o_proj(out.flatten(1)) * scale
            hidden = hidden + layer.mlp(layer.post_attention_layernorm(hidden)) * scale
        return self.lm.norm(hidden)


class _LiveBatch:
    """Continue unfinished utterances across calls and admit new matching leases."""

    def __init__(self, tts, cache):
        """Bind state to one model and one reference, never to a global queue."""
        self.tts = tts
        self.cache = cache
        self.jobs = []
        self.base = _SpeechDecoder(tts.base_lm)
        self.secondary = _SpeechDecoder(tts.residual_lm)
        self.limits = []
        self.patches = []
        self.prefix = []
        self.capacity = 0

    def _admit(self, jobs):
        """Reorder retained states exactly as requested, prefill only new text."""
        import torch

        if jobs == self.jobs:
            self.order = list(range(len(jobs)))
            return
        old = {(job["id"], job["lease"]): i for i, job in enumerate(self.jobs)}
        kept, fresh = [], []
        for i, job in enumerate(jobs):
            index = old.get((job["id"], job["lease"]))
            if index is not None and job == self.jobs[index]:
                kept.append((i, index))
            else:
                fresh.append(i)
        self.order = [i for i, _ in kept] + fresh
        self.jobs = [jobs[i] for i in self.order]
        self.patches = [self.patches[j] for _, j in kept] + [[] for _ in fresh]
        self.limits = [self.limits[j] for _, j in kept]
        self.prefix = [self.prefix[j] for _, j in kept]
        keep = torch.tensor([j for _, j in kept], device=self.tts.device, dtype=torch.long)
        state = []
        if kept:
            state.append(tuple(t.index_select(0, keep) for t in self.state))
        keys = extra = None
        if fresh:
            h, r, ends, limits, keys, extra, width = _batch_prompt(
                self.tts, self.cache, [jobs[i] for i in fresh]
            )
            self.prefix.extend([width] * len(fresh))
            self.limits.extend(limits)
            cond = h.new_zeros(len(fresh), self.tts.audio_vae.latent_dim, self.tts.patch_size)
            state.append((h, r, ends, cond))
        self.state = (
            state[0]
            if len(state) == 1
            else tuple(torch.cat(parts) for parts in zip(*state, strict=True))
        )
        capacity = self._required() if fresh else self.capacity
        self.capacity = capacity
        self.base.resize(keep, keys, len(jobs), capacity)
        self.secondary.resize(keep, extra, len(jobs), capacity)

    def _required(self):
        """Round up in blocks to avoid allocating 512 frames for each short name."""
        used = max(
            width + len(patches) for width, patches in zip(self.prefix, self.patches, strict=True)
        )
        return ((used + 31) // 32) * 32

    def _advance(self, hidden, positions, condition):
        """Update both decoders only for rows that need another audio patch."""
        import torch

        tts = self.tts
        needed = self._required()
        if needed > self.capacity:
            self.base.grow(needed)
            self.secondary.grow(needed)
            self.capacity = needed
        rows = torch.arange(len(hidden), device=tts.device)
        columns = torch.arange(self.capacity, device=tts.device)
        mask = (columns[None, :] <= positions[:, None])[:, None, None, :].contiguous()
        features = tts.feat_encoder(condition.transpose(1, 2).unsqueeze(1).contiguous())
        embedding = tts.enc_to_lm_proj(features)[:, 0]
        hidden = tts.fsq_layer(self.base.step(embedding, positions, rows, mask))
        fused = tts.fusion_concat_proj(torch.cat((hidden, embedding), -1))
        residual = self.secondary.step(fused, positions, rows, mask)
        self.state = hidden, residual, positions + 1, condition

    def render(self, jobs):
        """Yield completed audio by input index. None means keep this job leased."""
        import torch

        library_steps = jobs[0]["steps"]
        if any(job["steps"] != library_steps for job in jobs):
            raise ValueError("Mixed library profiles")
        self._admit(jobs)
        tts = self.tts
        while True:
            hidden, residual, positions, condition = self.state
            mu = torch.cat((tts.lm_to_dit_proj(hidden), tts.res_to_dit_proj(residual)), -1)
            condition = tts.feat_decoder(
                mu=mu,
                patch_size=tts.patch_size,
                cond=condition,
                n_timesteps=INFERENCE_STEPS,
                cfg_value=2.0,
            ).contiguous()
            flags = tts.stop_head(tts.stop_actn(tts.stop_proj(hidden))).argmax(-1).tolist()
            done = []
            for row, flag in enumerate(flags):
                self.patches[row].append(condition[row : row + 1])
                n = len(self.patches[row])
                if (n >= 4 and flag == 1) or n >= self.limits[row]:
                    done.append(row)
            if done:
                return self._finish(done, hidden, positions, condition)
            self._advance(hidden, positions, condition)

    def _finish(self, done, hidden, positions, condition):
        """Retire finished rows before the next decoder step, leaving room for refills."""
        import torch

        results = [None] * len(self.jobs)
        for i in done:
            latent = torch.cat(self.patches[i], dim=-1).contiguous().float()
            results[self.order[i]] = self.tts.audio_vae.decode(latent).cpu()
        live = [i for i in range(len(self.jobs)) if i not in done]
        self.jobs = [self.jobs[i] for i in live]
        self.patches = [self.patches[i] for i in live]
        self.prefix = [self.prefix[i] for i in live]
        self.limits = [self.limits[i] for i in live]
        if live:
            keep = torch.tensor(live, device=self.tts.device)
            self.base.resize(keep, None, len(live), self.capacity)
            self.secondary.resize(keep, None, len(live), self.capacity)
            self._advance(*(t.index_select(0, keep) for t in (hidden, positions, condition)))
        return results


def cached_generator(tts, reference):
    """Bind one verified reference path to a VoxCPM2 speech model.

    Return a job-to-tensor callable. Its cached reference features live only as
    long as the renderer and never incorporate earlier generated speech.
    """
    # One verified reference per loaded renderer. Never extend it with prior speech.
    cache = tts.build_prompt_cache(reference_wav_path=str(reference))

    live = None

    def generate(job):
        """Isolate a private seed from subsequent shared takes."""
        nonlocal live
        live = None
        text = re.sub(r"\s+", " ", prompt(job))
        if "private" not in job:
            return synthesize(text, INFERENCE_STEPS)
        import torch

        private = job["private"]
        with torch.random.fork_rng(device_type=torch.device(tts.device).type, devices=[0]):
            torch.manual_seed(private["seed"])
            return synthesize(text, private["flowSteps"])

    def synthesize(text, steps):
        audio, _, _ = tts.generate_with_prompt_cache(
            target_text=text,
            prompt_cache=cache,
            min_len=2,
            max_len=512,
            inference_timesteps=steps,
            cfg_value=2.0,
            retry_badcase=False,
        )
        return audio

    def batch(jobs):
        """Discard unfinished state after an exception or a fully drained window."""
        nonlocal live
        if any("private" in job for job in jobs):
            if len(jobs) != 1:
                raise ValueError("A private take requires its own batch")
            return [generate(jobs[0]).cpu()]
        active = live if live is not None else _LiveBatch(tts, cache)
        live = None
        results = active.render(jobs)
        if active.jobs:
            live = active
        return results

    generate.batch = batch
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
            # Keep large batches in packed buffers instead of millions of Python floats.
            return [
                array("f", resample(signal.float().flatten()).contiguous().numpy().tobytes())
                if signal is not None
                else None
                for signal in generate.batch(job)
            ]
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
