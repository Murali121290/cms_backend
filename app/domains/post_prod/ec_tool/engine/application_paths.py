# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Resolve application, bundle, config, and log locations.

Frozen PyInstaller builds keep user-editable files beside the executable.
``sys._MEIPASS`` is used only for resources bundled inside the executable.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    # (docstring line 14 not preserved)
    return bool(getattr(sys, "frozen", False))


def application_directory() -> Path:
    # (docstring lines 19-23 not preserved)
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_directory() -> Path:
    # (docstring lines 30-34 not preserved)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return application_directory()


def config_file() -> Path:
    # (docstring line 42 not preserved)
    external = application_directory() / "config.json"
    if external.is_file():
        return external
    bundled = bundle_directory() / "config.json"
    if bundled.is_file():
        return bundled
    return external


def log_directory() -> Path:
    # (docstring line 53 not preserved)
    path = application_directory() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
