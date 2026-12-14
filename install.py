"""Run inside the application virtual environment after explicit installer consent."""
import os
import subprocess
import sys
from synthesis import model_path, revision

base = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"


def pip(*args):
    subprocess.run([sys.executable,"-m","pip",*args],check=True)


def install(gpu):
    if sys.prefix == sys.base_prefix or sys.platform != "win32" or sys.version_info[:2] != (3,12):
        raise SystemExit("Use Install.cmd with Windows Python 3.12 x64.")
    os.environ.update(HF_HUB_DISABLE_TELEMETRY="1",GRADIO_ANALYTICS_ENABLED="False")
    if gpu == "amd":
        sdk = ["rocm_sdk_core","rocm_sdk_devel","rocm_sdk_libraries_custom","rocm"]
        pip("install",*[base+name+"-7.2.1-py3-none-win_amd64.whl" for name in sdk])
        pip("install",*[base+name+"%2Brocm7.2.1-cp312-cp312-win_amd64.whl"
                        for name in ["torch-2.9.1","torchaudio-2.9.1","torchvision-0.24.1"]])
    elif gpu == "nvidia":
        pip("install","torch==2.9.1","torchaudio==2.9.1","torchvision==0.24.1",
            "--index-url","https://download.pytorch.org/whl/cu126")
    else:
        raise SystemExit("Select NVIDIA or AMD.")
    pip("install","pystray==0.19.5","pillow>=11,<13","voxcpm==2.0.3","torchcodec==0.9.0","transformers==4.57.6",
        "torch==2.9.1","torchaudio==2.9.1","torchvision==0.24.1")
    pip("check")
    import torch
    if not torch.cuda.is_available() or bool(torch.version.hip) != (gpu=="amd"):
        raise SystemExit("GPU unavailable. Check your GPU and driver.")
    print(torch.cuda.get_device_name(0))
    from voxcpm import VoxCPM
    from huggingface_hub import snapshot_download
    snapshot_download("openbmb/VoxCPM2",revision=revision,local_dir=str(model_path))


if __name__ == "__main__":
    install(sys.argv[1])
