"""Auto-downloader: clones repos, extracts DBCs, fetches GitHub release binaries.

Progress is exposed as a list of task dicts that the UI polls.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from .config import DIRS, ensure_dirs

UA = "TCU-Workbench/1.0"

TASKS = [
    {"id": "nag52_fw", "kind": "git", "name": "Ultimate-NAG52 firmware",
     "url": "https://github.com/rnd-ash/ultimate-nag52-fw.git",
     "dest": ("nag52", "ultimate-nag52-fw")},
    {"id": "nag52_pcb", "kind": "git", "name": "Ultimate-NAG52 hardware (PCB, schematics)",
     "url": "https://github.com/rnd-ash/ultimate_nag52.git",
     "dest": ("nag52", "ultimate_nag52")},
    {"id": "opendbc", "kind": "opendbc", "name": "commaai/opendbc (BMW + GM DBCs)",
     "url": "https://github.com/commaai/opendbc.git",
     "dest": ("zf", "opendbc")},
    {"id": "pcmhammer", "kind": "release", "name": "PCM Hammer (latest release)",
     "repo": "LegacyNCE/PcmHammer", "dest": ("gm", "tools/PcmHammer")},
    {"id": "upatcher", "kind": "release", "name": "UniversalPatcher (latest release)",
     "repo": "joukoy/UniversalPatcher", "dest": ("gm", "tools/UniversalPatcher")},
]

# DBC files copied out of opendbc so the GUI works offline.
DBC_EXTRACT = [
    ("opendbc/dbc/bmw_e9x_e8x.dbc", ("zf", "dbc/bmw_e9x_e8x.dbc")),
    ("opendbc/dbc/generator/gm/gm_global_a_powertrain.dbc", ("gm", "dbc/gm_global_a_powertrain.dbc")),
    ("opendbc/dbc/gm_global_a_powertrain_expansion.dbc", ("gm", "dbc/gm_global_a_powertrain_expansion.dbc")),
]
RAW_BASE = "https://raw.githubusercontent.com/commaai/opendbc/master/"

_state: dict[str, dict] = {t["id"]: {"id": t["id"], "name": t["name"], "status": "idle",
                                     "progress": 0, "message": ""} for t in TASKS}
_running = threading.Event()
_lock = threading.Lock()


def _dest(t) -> Path:
    base, sub = t["dest"]
    return DIRS[base] / sub


def _set(tid: str, **kw) -> None:
    with _lock:
        _state[tid].update(kw)


def status() -> dict:
    for t in TASKS:  # reflect on-disk state when idle
        st = _state[t["id"]]
        if st["status"] == "idle" and _dest(t).exists() and any(_dest(t).iterdir()):
            st.update(status="present", progress=100, message=str(_dest(t)))
    with _lock:
        return {"running": _running.is_set(), "tasks": [dict(_state[t["id"]]) for t in TASKS],
                "dirs": {k: str(v) for k, v in DIRS.items()}, "dbc": dbc_files()}


def dbc_files() -> list[str]:
    out = []
    for key in ("zf", "gm"):
        d = DIRS[key] / "dbc"
        if d.exists():
            out += [str(p.relative_to(DIRS[key].parent)) for p in sorted(d.glob("*.dbc"))]
    return out


def start(only: list[str] | None = None) -> bool:
    if _running.is_set():
        return False
    _running.set()
    threading.Thread(target=_run_all, args=(only,), daemon=True).start()
    return True


def _run_all(only):
    try:
        ensure_dirs()
        for t in TASKS:
            if only and t["id"] not in only:
                continue
            _set(t["id"], status="running", progress=0, message="starting")
            try:
                {"git": _git, "opendbc": _opendbc, "release": _release}[t["kind"]](t)
                _set(t["id"], status="done", progress=100)
            except Exception as e:  # noqa: BLE001
                _set(t["id"], status="error", message=str(e)[:400])
    finally:
        _running.clear()


# ---------------------------------------------------------------- git helpers
_PCT = re.compile(r"(Receiving objects|Resolving deltas|Updating files|Counting objects):\s+(\d+)%")


def _have_git() -> bool:
    return shutil.which("git") is not None


def _git_run(tid: str, args: list[str], cwd: Path | None = None, weight=(0, 100)) -> None:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    proc = subprocess.Popen(["git", *args], cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace")
    assert proc.stdout
    buf, last = "", ""
    lo, hi = weight
    while True:
        ch = proc.stdout.read(1)
        if not ch:
            break
        if ch in "\r\n":
            if buf.strip():
                last = buf.strip()
                m = _PCT.search(buf)
                if m:
                    phase_w = 0.8 if m.group(1) == "Receiving objects" else 0.2
                    base = 0 if m.group(1) == "Receiving objects" else 80
                    pct = base + int(m.group(2)) * phase_w
                    _set(tid, progress=int(lo + (hi - lo) * pct / 100), message=last)
                else:
                    _set(tid, message=last)
            buf = ""
        else:
            buf += ch
    rc = proc.wait()
    if rc != 0:
        if "could not read Username" in last or "Authentication" in last or "not found" in last.lower():
            raise RuntimeError(f"repository not reachable (private, renamed or missing): {last}")
        raise RuntimeError(f"git {' '.join(args[:2])} failed ({rc}): {last}")


def _git(t) -> None:
    dest = _dest(t)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if (dest / ".git").exists():
        _set(t["id"], message="updating (git pull --ff-only)")
        _git_run(t["id"], ["pull", "--ff-only", "--progress"], cwd=dest)
        return
    if _have_git():
        _git_run(t["id"], ["clone", "--depth", "1", "--progress", "--recurse-submodules",
                           "--shallow-submodules", t["url"], str(dest)])
    else:
        owner_repo = t["url"].split("github.com/")[1].removesuffix(".git")
        _zip_download(t["id"], f"https://github.com/{owner_repo}/archive/HEAD.zip", dest)


def _opendbc(t) -> None:
    dest = _dest(t)
    ok = False
    if _have_git():
        try:
            if (dest / ".git").exists():
                _git_run(t["id"], ["pull", "--ff-only", "--progress"], cwd=dest, weight=(0, 80))
            else:
                _git_run(t["id"], ["clone", "--depth", "1", "--filter=blob:none", "--sparse",
                                   "--progress", t["url"], str(dest)], weight=(0, 40))
                _git_run(t["id"], ["sparse-checkout", "set", "opendbc/dbc"], cwd=dest, weight=(40, 80))
            ok = True
        except RuntimeError as e:
            _set(t["id"], message=f"git failed, falling back to raw download: {e}")
    for rel, (base, sub) in DBC_EXTRACT:
        target = DIRS[base] / sub
        target.parent.mkdir(parents=True, exist_ok=True)
        src = dest / rel
        if ok and src.exists():
            shutil.copy2(src, target)
        else:
            _http_download(RAW_BASE + rel, target)
    _set(t["id"], progress=100, message="DBCs extracted: " + ", ".join(Path(s).name for _, (_, s) in DBC_EXTRACT))


# --------------------------------------------------------------- http helpers
def _req(url: str) -> urllib.request.Request:
    h = {"User-Agent": UA, "Accept": "application/vnd.github+json"}
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and "api.github.com" in url:
        h["Authorization"] = f"Bearer {tok}"
    return urllib.request.Request(url, headers=h)


def _http_download(url: str, target: Path, tid: str | None = None, weight=(0, 100)) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(_req(url), timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        lo, hi = weight
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if tid:
                pct = (done / total) if total else 0.5
                _set(tid, progress=int(lo + (hi - lo) * pct),
                     message=f"{target.name}: {done/1e6:.1f} MB" + (f" / {total/1e6:.1f} MB" if total else ""))
    tmp.replace(target)


def _zip_download(tid: str, url: str, dest: Path) -> None:
    z = dest.with_suffix(".zip")
    _http_download(url, z, tid, (0, 85))
    with zipfile.ZipFile(z) as zf:
        root = zf.namelist()[0].split("/")[0]
        tmpdir = dest.parent / (dest.name + ".extract")
        zf.extractall(tmpdir)
    shutil.move(str(tmpdir / root), dest)
    shutil.rmtree(tmpdir, ignore_errors=True)
    z.unlink(missing_ok=True)


def fetch_latest_release(repo: str) -> dict:
    with urllib.request.urlopen(_req(f"https://api.github.com/repos/{repo}/releases/latest"), timeout=30) as r:
        return json.load(r)


_ASSET = r'href="(/{repo}/releases/download/[^"]+)"'


def fetch_latest_release_html(repo: str) -> dict:
    """Fallback when api.github.com refuses (unauthenticated rate limit = 60/h):
    resolve /releases/latest via redirect, then scrape the expanded_assets fragment."""
    with urllib.request.urlopen(urllib.request.Request(f"https://github.com/{repo}/releases/latest",
                                                       headers={"User-Agent": UA}), timeout=30) as r:
        tag = r.geturl().rstrip("/").rsplit("/tag/", 1)[-1]
    if "/releases" in tag:
        raise RuntimeError(f"{repo} has no published releases")
    with urllib.request.urlopen(urllib.request.Request(f"https://github.com/{repo}/releases/expanded_assets/{tag}",
                                                       headers={"User-Agent": UA}), timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    return parse_assets_html(repo, tag, html)


def parse_assets_html(repo: str, tag: str, html: str) -> dict:
    links = sorted(set(re.findall(_ASSET.format(repo=re.escape(repo)), html)))
    return {"tag_name": tag, "name": tag, "html_url": f"https://github.com/{repo}/releases/tag/{tag}",
            "zipball_url": f"https://github.com/{repo}/archive/refs/tags/{tag}.zip",
            "assets": [{"name": urllib.parse.unquote(l.rsplit("/", 1)[-1]), "size": None,
                        "browser_download_url": "https://github.com" + l} for l in links]}


def _release(t) -> None:
    dest = _dest(t)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        rel = fetch_latest_release(t["repo"])
    except urllib.error.HTTPError as e:
        if e.code not in (403, 429):
            raise
        _set(t["id"], message="GitHub API refused (rate limit?) - falling back to release page")
        rel = fetch_latest_release_html(t["repo"])
    tag = rel.get("tag_name") or "latest"
    assets = rel.get("assets") or []
    (dest / "release.json").write_text(json.dumps(
        {"tag": tag, "name": rel.get("name"), "published_at": rel.get("published_at"),
         "html_url": rel.get("html_url"), "assets": [a.get("name") for a in assets]}, indent=2))
    if not assets:  # source-only release
        _http_download(rel["zipball_url"], dest / f"{tag}-source.zip", t["id"])
        return
    n = len(assets)
    for i, a in enumerate(assets):
        target = dest / tag / a["name"]
        if target.exists() and target.stat().st_size == a.get("size"):
            continue
        _http_download(a["browser_download_url"], target, t["id"], (100 * i // n, 100 * (i + 1) // n))
    _set(t["id"], message=f"{tag}: {n} asset(s) in {dest / tag}")


def wait_idle(timeout: float = 600) -> None:
    t0 = time.time()
    while _running.is_set() and time.time() - t0 < timeout:
        time.sleep(0.2)
