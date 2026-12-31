"""Use one isolated run folder across HUD, capture, operator and sender."""

import os
from pathlib import Path
import re

BASE = Path(__file__).resolve().parents[1] / "work"
ASSETS = BASE / "run2"
SECONDARY = BASE.parent / "local/trials"


def session_path(label=None):
    if label is None:
        label = os.environ.get("TFT_TRIAL_RUN", "run2")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,60}", label):
        raise ValueError("试炼记录名只能使用字母、数字、短横线和下划线")
    if label == "run2":
        return ASSETS
    primary = BASE / "trials" / label
    if re.fullmatch(r"normal[0-9]+", label) and not primary.exists():
        other = SECONDARY / label
        if os.environ.get("TFT_RUN_STORAGE") == "F" or other.exists():
            return other
    return primary


D = session_path()


def recording_space():
    """Propose a per-session volume. A running session must never migrate mid-capture."""
    import shutil

    volumes = {}
    for base in (BASE, SECONDARY):
        if not base.drive or base.drive in volumes:
            continue
        try:
            volumes[base.drive] = round(
                shutil.disk_usage(base.anchor).free / 1024**3, 2
            )
        except OSError:
            continue
    preferred = next((drive for drive, free in volumes.items() if free >= 10), None)
    return dict(
        free_gib=volumes,
        recorder_stop_gib=3,
        recommended_headroom_gib=10,
        suggested_drive=preferred,
        below_stop=volumes.get(BASE.drive, 0) < 3,
        child_environment={"TFT_RUN_STORAGE": "F"}
        if preferred == SECONDARY.drive
        else {},
    )
