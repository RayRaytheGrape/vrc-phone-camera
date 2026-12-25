"""The app's version comes from the VERSION file at the top of the repo, which the iPhone
and Android builds and the GitHub release use too."""

from __future__ import annotations

import sys
from pathlib import Path


def version() -> str:
    # Inside the .exe, files are unpacked to sys._MEIPASS.
    for folder in (getattr(sys, "_MEIPASS", None), Path(__file__).resolve().parents[2]):
        if folder and (Path(folder) / "VERSION").is_file():
            return (Path(folder) / "VERSION").read_text(encoding="utf-8").strip()
    return "dev"
