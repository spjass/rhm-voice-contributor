# Third-party components

The application license covers the original client files. It does not grant rights to the game, its API, its voice references, model weights, user content or trademarks.

The macOS and Linux packages use [keyring](https://github.com/jaraco/keyring) (MIT) for native credential storage. The Linux X11 idle check optionally calls the system xprintidle utility. Neither package bundles a desktop keyring service.

The Windows bootstrapper embeds an unmodified Python Software Foundation installer for CPython 3.12.10. Retain the [PSF license and third-party notices](https://docs.python.org/3.12/license.html) in that distribution. Installer code uses [NSIS](https://nsis.sourceforge.io/License) with zlib compression.

The following components are fetched separately when the user chooses installation. Their own license terms apply.

- [VoxCPM](https://github.com/OpenBMB/VoxCPM) and [VoxCPM2 weights](https://huggingface.co/openbmb/VoxCPM2), Apache-2.0.
- [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE), [TorchAudio](https://github.com/pytorch/audio/blob/main/LICENSE), [TorchVision](https://github.com/pytorch/vision/blob/main/LICENSE), [TorchCodec](https://github.com/pytorch/torchcodec/blob/main/LICENSE) and their codec and GPU dependencies have separate notices.
- [NVIDIA CUDA](https://docs.nvidia.com/cuda/eula/) or [AMD ROCm](https://rocm.docs.amd.com/) packages depend on the hardware choice. Do not redistribute vendor packages without checking their terms.
- [Transformers](https://github.com/huggingface/transformers/blob/main/LICENSE), Apache-2.0.
- [pywin32](https://github.com/mhammond/pywin32) for Windows Credential Manager, PSF license.
- [pystray](https://github.com/moses-palmer/pystray/blob/master/COPYING.LGPL), LGPL-3.0. The installed Python module can be replaced in the virtual environment. Its source and notices are available upstream.
- [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE), HPND.

This list describes the direct dependencies. Before a release, inventory the resolved packages on each Windows configuration, including transitive dependencies, and review their licenses. No speech reference is included.

Local process statistics use [psutil 7.0.0](https://github.com/giampaolo/psutil) under the BSD 3-Clause license. Its license ships with the installed package.

HTTPS connections load the [certifi](https://github.com/certifi/python-certifi) CA bundle (MPL 2.0) alongside the Python runtime trust store.
