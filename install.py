"""Run inside the application virtual environment after explicit installer consent."""

import os
import platform
import subprocess
import sys

from synthesis import accelerator, model_path, revision

base = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"


def pip(*args):
    """Run pip with the supplied arguments in this interpreter without a shared wheel cache."""
    subprocess.run([sys.executable, "-m", "pip", "--no-cache-dir", *args], check=True)


def install(gpu):
    """Install the selected GPU stack and download the pinned model into the app.

    The gpu argument is nvidia, amd or mps. Reject unsupported platform pairs
    and system interpreters before invoking pip.
    """
    supported = {
        ("win32", "amd64"): ("nvidia", "amd"),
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
    if gpu == "amd":
        sdk = ["rocm_sdk_core", "rocm_sdk_devel", "rocm_sdk_libraries_custom", "rocm"]
        pip("install", *[base + name + "-7.2.1-py3-none-win_amd64.whl" for name in sdk])
        pip(
            "install",
            *[
                base + name + "%2Brocm7.2.1-cp312-cp312-win_amd64.whl"
                for name in ["torch-2.9.1", "torchaudio-2.9.1", "torchvision-0.24.1"]
            ],
        )
    elif gpu == "nvidia":
        pip(
            "install",
            "torch==2.9.1",
            "torchaudio==2.9.1",
            "torchvision==0.24.1",
            "--index-url",
            "https://download.pytorch.org/whl/cu126",
        )
    desktop = (
        ["pywin32==311", "pystray==0.19.5", "pillow>=11,<13"]
        if sys.platform == "win32"
        else ["keyring==25.6.0"]
    )
    pip(
        "install",
        "certifi",
        "cryptography>=41",
        "psutil==7.0.0",
        *desktop,
        "voxcpm==2.0.3",
        "torchcodec==0.9.0",
        "transformers==4.57.6",
        "torch==2.9.1",
        "torchaudio==2.9.1",
        "torchvision==0.24.1",
    )
    pip("check")
    import torch

    _, name = accelerator(torch)
    if bool(torch.version.hip) != (gpu == "amd"):
        raise SystemExit("GPU unavailable. Check your GPU and driver.")
    print(name)
    # Fail before downloading the weights if the installed runtime cannot import the model.
    from huggingface_hub import snapshot_download
    from voxcpm import VoxCPM  # noqa: F401

    snapshot_download("openbmb/VoxCPM2", revision=revision, local_dir=str(model_path))


if __name__ == "__main__":
    install(sys.argv[1])
