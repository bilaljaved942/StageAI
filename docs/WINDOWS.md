# Windows setup

Target: Windows 10/11 x64. The editor, guided layout, furniture library, saving and GLB import/export all run natively. Full WorldBuilder AI does **not** run on Windows (see GPU.md).

## Install

1. Install **Git for Windows**.
2. Open PowerShell in the StageAI folder and run:
   ```powershell
   .\setup.ps1
   ```
   If scripts are blocked, run it this once with `powershell -ExecutionPolicy Bypass -File .\setup.ps1`. That bypass lasts for that one process only, and setup never changes the execution policy.

Setup is idempotent: running it again only fixes what is missing. It does the following:

- Uses your `uv`, or installs it into `tools\uv` without touching PATH.
- Installs Python 3.13 into `tools\python` and creates `.venv`.
- Installs `requirements.txt` with the tested `constraints.txt`.
- Clones WorldBuilder into `upstream\WorldBuilder` at the pinned commit (source code only, no model weights).
- Downloads Three.js r160 into `stageai\static\vendor` so the editor works offline.
- Creates `.env` from `.env.example`.

`.\setup.ps1 -Dev` also installs pytest, httpx, Playwright and the upstream CPU-test extras, and downloads the public WorldBuilder demo fixture. Browser tests use your installed Chrome or Edge. No browser is downloaded.

## Run

```powershell
.\launch.ps1                       # opens the browser when the server is ready
.\launch.ps1 -NoBrowser -Port 5175
```

You can also double-click `launch.cmd`. The server stays in that window, and Ctrl+C stops it. It listens only on `127.0.0.1`.

## Hardware check

Click the status pill at the bottom-left of the app. It shows the OS, NVIDIA GPU (via `nvidia-smi`), total and free VRAM, driver, CUDA toolkit (`nvcc`), free disk space, WSL availability, the WorldBuilder commit, the inference interpreter and the checkpoints. A driver's "CUDA Version" doesn't mean the toolkit or a CUDA build of PyTorch is installed, so StageAI never assumes it.

## Verification status

`setup.ps1`, `launch.ps1` and `launch.cmd` were **written for Windows but not run in this build**. The development machine was macOS and had no PowerShell. The equivalent `setup.sh` / `launch.sh` were tested from a clean copy on macOS. Please report any Windows problem with the full console output.
