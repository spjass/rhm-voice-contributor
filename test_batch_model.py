"""Optional local VoxCPM2 regression using synthetic features and no real audio."""

import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import synthesis
from client import prompt


@unittest.skipUnless(os.environ.get("RHM_TEST_CONFIG"), "Provide the installed VoxCPM2 config")
class BatchModelTests(unittest.TestCase):
    def test_padded_batch_matches_individual_reference_calls(self):
        import torch
        from voxcpm.model import voxcpm2

        target = os.environ.get("RHM_TEST_DEVICE", "cpu")
        torch.manual_seed(42)
        config = voxcpm2.VoxCPMConfig.model_validate_json(
            Path(os.environ["RHM_TEST_CONFIG"]).read_text(encoding="utf-8")
        )
        # Exercise the actual attention, position encoding, both language models
        # and the diffusion network with a small, randomly initialized model.
        config.dtype = "float32"
        config.max_length = 512
        config.lm_config.num_hidden_layers = config.residual_lm_num_layers = 1
        config.lm_config.hidden_size = 512
        config.lm_config.intermediate_size = 256
        config.lm_config.num_attention_heads = 4
        config.lm_config.num_key_value_heads = 1
        config.lm_config.vocab_size = 512
        for part in (config.encoder_config, config.dit_config):
            part.hidden_dim = part.ffn_dim = 256
            part.num_heads = 2
            part.num_layers = 1

        # Compare latent tensors before decoding, isolating the batched inference.
        codec = SimpleNamespace(
            sample_rate=48000, chunk_size=1, latent_dim=config.feat_dim, decode=lambda x: x[:, None]
        )

        def tokenize(text):
            return [ord(c) % 512 for c in text[-(len(text) % 7 + 2) :]]

        with patch.object(voxcpm2, "mask_multichar_chinese_tokens", return_value=tokenize):
            model = voxcpm2.VoxCPM2Model(config, None, codec, device=target).to(target).eval()
        cache = dict(
            mode="reference", ref_audio_feat=torch.randn(5, config.patch_size, config.feat_dim)
        )
        jobs = [
            dict(
                id="0" * 64,
                lease="1" * 64,
                text=text,
                lang="fi",
                steps=4,
                take=1,
                style="flow",
                form="sentence",
            )
            for text in ("Kokko.", "Kaukalossa mennään!", "Torjuu!", "Ja veto lähtee!")
        ]

        jobs[1]["direction"] = dict(emotion="tense", intensity=4, tempo="slow")

        def noise(*args, **kwargs):
            return torch.ones(*args, **kwargs) * 0.1

        with torch.inference_mode(), patch.object(torch, "randn", side_effect=noise):
            # Start at full width and keep refilling while long rows still have work.
            queued = [dict(job, id=f"{i:064x}") for i, job in enumerate(jobs * 66)]
            results = [None] * len(queued)
            active = synthesis._LiveBatch(model, cache)
            refilled = False
            while queued:
                offered = queued[:256]
                if active.jobs and len(offered) > len(active.jobs):
                    refilled = True
                    offered.reverse()
                outputs = active.render(offered)
                self.assertTrue(any(clip is not None for clip in outputs))
                for job, clip in zip(offered, outputs, strict=True):
                    if clip is not None:
                        results[int(job["id"], 16)] = clip
                        queued.remove(job)
            self.assertTrue(refilled)
            self.assertFalse(active.jobs)
            for i, job in enumerate(jobs):
                expected = model.generate_with_prompt_cache(
                    target_text=re.sub(r"\s+", " ", prompt(job)),
                    prompt_cache=cache,
                    min_len=2,
                    max_len=512,
                    inference_timesteps=12,
                    cfg_value=2.0,
                    retry_badcase=False,
                )[0]
                for actual in results[i :: len(jobs)]:
                    torch.testing.assert_close(
                        expected.flatten(), actual.flatten(), atol=2e-4, rtol=5e-4
                    )
