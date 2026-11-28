"""PlatformIO wrapper (build/upload) + Ultimate-NAG52 board GPIO parser."""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from . import jobs
from .config import DIRS

NAG52_DIR = DIRS["nag52"] / "ultimate-nag52-fw"


def pio_path() -> str | None:
    venv_bin = Path(sys.executable).parent
    for name in ("pio", "pio.exe", "platformio", "platformio.exe"):
        p = venv_bin / name
        if p.exists():
            return str(p)
    p = shutil.which("pio") or shutil.which("platformio")
    if p:
        return p
    home = Path.home() / ".platformio" / "penv" / ("Scripts" if os.name == "nt" else "bin") / "pio"
    return str(home) if home.exists() else None


def pio_status() -> dict:
    return {"pio": pio_path(), "nag52_present": (NAG52_DIR / "platformio.ini").exists(), "nag52_dir": str(NAG52_DIR)}


def install_pio() -> jobs.Job:
    return jobs.start("Install PlatformIO",
                      lambda j: jobs.run_cmd(j, [sys.executable, "-m", "pip", "install", "-U", "platformio"]))


def resolve_project(project: str) -> Path:
    if project == "nag52":
        return NAG52_DIR
    if project.startswith("bridge:"):
        name = project.split(":", 1)[1]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("bad bridge name")
        return DIRS["bridge"] / name
    raise ValueError("unknown project")


def run_pio(project: str, action: str, port: str | None, env: str | None) -> jobs.Job:
    pio = pio_path()
    if not pio:
        raise RuntimeError("PlatformIO not found — click 'Install PlatformIO' first")
    d = resolve_project(project)
    if not (d / "platformio.ini").exists():
        raise FileNotFoundError(f"{d}/platformio.ini not found — run setup / export first")
    cmd = [pio, "run", "-d", str(d)]
    if env:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", env):
            raise ValueError("bad env name")
        cmd += ["-e", env]
    if action == "upload":
        cmd += ["-t", "upload"]
        if port:
            cmd += ["--upload-port", port]
    elif action == "clean":
        cmd += ["-t", "clean"]
    elif action != "build":
        raise ValueError("action must be build|upload|clean")
    return jobs.start(f"pio {action} {project}", lambda j: _run(j, cmd))


def _run(job, cmd):
    rc = jobs.run_cmd(job, cmd)
    if rc != 0:
        job.status = "error"


_GPIO = re.compile(r"this->(\w+)\s*=\s*gpio_num_t::GPIO_NUM_(\w+);\s*(?://\s*(.*))?")
_CTOR = re.compile(r"^(\w+)::\1\(\)")


def nag52_board_gpio() -> dict:
    """Parse src/board_config.cpp from the cloned firmware into {board: [{name,gpio,comment}]}."""
    f = NAG52_DIR / "src" / "board_config.cpp"
    if not f.exists():
        return {"present": False, "boards": {}}
    boards: dict[str, list] = {}
    cur = None
    for line in f.read_text("utf-8", "replace").splitlines():
        m = _CTOR.match(line.strip())
        if m:
            cur = m.group(1)
            boards[cur] = []
            continue
        g = _GPIO.search(line)
        if g and cur:
            boards[cur].append({"name": g.group(1), "gpio": g.group(2), "comment": (g.group(3) or "").strip()})
    envs = []
    ini = NAG52_DIR / "platformio.ini"
    if ini.exists():
        envs = re.findall(r"^\[env:([^\]]+)\]", ini.read_text("utf-8", "replace"), re.M)
        board = re.search(r"^board\s*=\s*(\S+)", ini.read_text("utf-8", "replace"), re.M)
    return {"present": True, "boards": boards, "envs": envs, "board": board.group(1) if ini.exists() and board else None}
