"""Paths and persisted settings for TCU Workbench."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = Path(__file__).resolve().parent / "data"
PROFILES = DATA / "profiles"
SETTINGS_FILE = ROOT / "workbench.json"

DIRS = {
    "zf": ROOT / "ZF-8HP",
    "gm": ROOT / "GM-6L80",
    "nag52": ROOT / "NAG52-722.6",
    "bridge": ROOT / "esp32-can-bridge",
    "backups": ROOT / "backups",
}

PORT = int(os.environ.get("TCU_WORKBENCH_PORT", "8081"))

_DEFAULTS = {
    "manual_tools": {
        "winkfp": "",
        "esys": "",
        "psdzdata": "",
        "sp_daten": "",
        "inpa_ediabas": "",
    },
    "checklist": {},
    "ecu_workbench": {
        "path": str(Path.home() / "ECU-Workbench"),
        "url": os.environ.get("ECU_WORKBENCH_URL", "http://localhost:8080"),
    },
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in DIRS.values():
        d.mkdir(parents=True, exist_ok=True)
    for sub in ("dbc",):
        (DIRS["zf"] / sub).mkdir(exist_ok=True)
        (DIRS["gm"] / sub).mkdir(exist_ok=True)
    (DIRS["gm"] / "tools").mkdir(exist_ok=True)


def load_settings() -> dict:
    with _lock:
        data = json.loads(json.dumps(_DEFAULTS))
        if SETTINGS_FILE.exists():
            try:
                stored = json.loads(SETTINGS_FILE.read_text("utf-8"))
                for k, v in stored.items():
                    if isinstance(v, dict) and isinstance(data.get(k), dict):
                        data[k].update(v)
                    else:
                        data[k] = v
            except (OSError, ValueError):
                pass
        return data


def save_settings(patch: dict) -> dict:
    data = load_settings()
    with _lock:
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(data.get(k), dict):
                data[k].update(v)
            else:
                data[k] = v
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), "utf-8")
    return data
