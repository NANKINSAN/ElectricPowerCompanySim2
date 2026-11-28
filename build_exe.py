"""PyInstaller build script for Power Grid Simulator v2.0.

Packages `main.py`, `data/`, `assets/`, and Pyxel runtime into `dist/PowerGridSim/`.
Usage:
    conda activate GameEmv
    python build_exe.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build() -> int:
    sep = os.pathsep
    data_arg = f"{ROOT / 'data'}{sep}data"
    assets_arg = f"{ROOT / 'assets'}{sep}assets"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "PowerGridSim",
        "--collect-all",
        "pyxel",
        "--add-data",
        data_arg,
        "--add-data",
        assets_arg,
        str(ROOT / "main.py"),
    ]

    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode == 0:
        exe_path = ROOT / "dist" / "PowerGridSim" / "PowerGridSim.exe"
        print(f"\nBuild succeeded! Output: {exe_path}")
    else:
        print(f"\nBuild failed with exit code {result.returncode}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(build())
