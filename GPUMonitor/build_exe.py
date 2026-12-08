"""Build GPU_Monitor.exe with PyInstaller and deploy it to P:\\Apps\\AICoded\\GPU Monitor.

Run with the repo .venv (build.bat does this automatically). The shared venv
also carries heavy ML packages, so each is excluded or the EXE balloons ~10x.
numpy is NOT excluded — pyqtgraph needs it.

One-folder build (small EXE + _internal folder) since v1.0.3: starts much faster
than a single-file EXE, which unpacks itself to %TEMP% on every launch.

Pass --no-deploy to build only (the app stays in dist/GPU_Monitor/).
The deployed EXE and _internal are kept as timestamped .bak copies, never overwritten.
"""

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
DIST = ROOT / "dist"
APP_NAME = "GPU_Monitor"
INTERNAL = "_internal"                           # one-folder build: the runtime lives here
OUTPUT = Path(r"P:\Apps\AICoded\GPU Monitor")

EXCLUDES = [
    "torch", "torchvision", "torchaudio", "tensorflow", "transformers", "cv2",
    "scipy", "pandas", "matplotlib", "onnx", "onnxruntime", "triton", "IPython",
    "jupyter", "sklearn", "numba", "jax", "safetensors", "tokenizers", "einops",
    "av", "soundfile", "playwright", "boto3", "botocore", "requests", "PIL",
]

VENV_PY = ROOT.parent / ".venv" / "Scripts" / "python.exe"
try:
    import PyQt6  # noqa: F401
    import PyInstaller  # noqa: F401
    import pynvml  # noqa: F401
    import pyqtgraph  # noqa: F401
except ImportError:
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        print(f"Dependencies missing in {sys.executable}; re-running with {VENV_PY}")
        sys.exit(subprocess.call([str(VENV_PY), __file__, *sys.argv[1:]]))
    print("ERROR: PyQt6, PyInstaller, nvidia-ml-py and pyqtgraph are required. Build with the repo .venv.")
    sys.exit(1)


def version_from_main() -> str:
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', (ROOT / "main.py").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "?"


def deploy(built: Path, output: Path):
    """Swap the EXE and its _internal folder into `output`. What was there is
    kept under timestamped .bak names (never overwritten, never deleted);
    the config beside the EXE is not touched. The app must be closed:
    a running one-folder app has its libraries loaded from _internal."""
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{APP_NAME}.exe"
    internal = output / INTERNAL
    if target.exists():
        try:
            with open(target, "ab"):
                pass
        except OSError:
            print(f"ERROR: {target} is running. Close the app, then build again.")
            sys.exit(1)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    moved: list[tuple[Path, Path]] = []          # (backup, original)
    try:
        for current, backup in ((internal, output / f"{INTERNAL}_{stamp}.bak"),
                                (target, output / f"{APP_NAME}_{stamp}.exe.bak")):
            if current.exists():
                current.rename(backup)
                moved.append((backup, current))
                print(f"Backed up {current.name} -> {backup.name}")
        shutil.copytree(built / INTERNAL, internal)
        shutil.copy2(built / target.name, target)
    except OSError as e:
        print(f"ERROR: deploy failed ({e}) — putting the previous version back")
        for backup, original in moved:
            if original.exists():
                if original.is_dir():
                    shutil.rmtree(original)      # the half-copied new one
                else:
                    original.unlink()
            backup.replace(original)
        sys.exit(1)
    print(f"Deployed to {target}")


def main():
    print(f"Building {APP_NAME} v{version_from_main()} with {sys.executable} ...")
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir", "--contents-directory", INTERNAL, "--windowed",
        "--name", APP_NAME,
        "--icon", str(ROOT / "app_icon.ico"),
        "--add-data", f"{ROOT / 'app_icon.ico'};.",
        "--collect-data", "pyqtgraph",
        "--hidden-import", "pynvml",
        "--hidden-import", "apply_cli",
        "--hidden-import", "nvml_backend",
    ]
    for mod in EXCLUDES:
        cmd += ["--exclude-module", mod]
    cmd.append(str(ROOT / "main.py"))
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode != 0:
        sys.exit(result.returncode)

    built = DIST / APP_NAME
    exe_src = built / f"{APP_NAME}.exe"
    if not exe_src.exists() or not (built / INTERNAL).is_dir():
        print(f"{exe_src} or its {INTERNAL} folder not found — check the PyInstaller output above")
        sys.exit(1)
    size_mb = sum(f.stat().st_size for f in built.rglob("*") if f.is_file()) // (1024 * 1024)
    print(f"Built {built} ({size_mb} MB total)")
    if "--no-deploy" in sys.argv:
        print(f"--no-deploy: leaving it in {built}, {OUTPUT} untouched")
        return
    deploy(built, OUTPUT)


if __name__ == "__main__":
    main()
