"""Use the locally installed VoxCPM2 snapshot and the participant-selected reference."""
import os
from pathlib import Path
from client import prompt

folder = Path(__file__).resolve().parent
revision = "7936080b41163874f38610f46f438e2c0757f9fd"
model_path = folder / "models" / revision


def load(reference, report):
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", GRADIO_ANALYTICS_ENABLED="False",
                      MODELSCOPE_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    import torchaudio
    from voxcpm import VoxCPM
    if not model_path.is_dir() or not torch.cuda.is_available():
        raise RuntimeError("Missing model or GPU")
    # PyTorch also exposes ROCm devices through torch.cuda.
    report("Ladataan mallia · " + torch.cuda.get_device_name(0))
    model = VoxCPM.from_pretrained(str(model_path),local_files_only=True,
                                   load_denoiser=False,optimize=False,device="cuda")

    @torch.inference_mode()
    def render(job):
        audio = model.generate(text=prompt(job),reference_wav_path=str(reference),
                               inference_timesteps=job["steps"],cfg_value=2.0,max_len=512,
                               retry_badcase=False, normalize=False,denoise=False)
        signal = torch.as_tensor(audio,dtype=torch.float32,device="cpu").flatten()
        return torchaudio.functional.resample(signal,model.tts_model.sample_rate,24000).tolist()
    return render
