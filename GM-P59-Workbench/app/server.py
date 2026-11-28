"""GM P59 PCM Standalone Workbench — local backend (FastAPI).

Run:  python app/server.py   ->  http://localhost:8082
Binds to 127.0.0.1 only. File operations are confined to the workbench folder.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import adapters  # noqa: E402
import p59bin  # noqa: E402
import setup_mgr  # noqa: E402

ROOT = Path(os.environ.get("GM_P59_ROOT", APP_DIR.parent)).resolve()
STATIC = APP_DIR / "static"
CONFIG_FILE = APP_DIR / "config.json"
LOCAL_PINS = STATIC / "data" / "pinouts.local.json"
IS_WIN = platform.system() == "Windows"
VERSION = "1.0.0"
MAX_BIN = 4 * 1024 * 1024

DEFAULT_CONFIG = {
    "tunerpro": r"C:\Program Files (x86)\TunerPro RT\TunerPro.exe" if IS_WIN else "",
    "tunerpro_args": "{bin} {xdf}",   # argument template; {bin} and {xdf} are replaced with full paths
    "pcmhammer": "",                  # blank = auto-detect under tools/PcmHammer
    "universalpatcher": "",           # blank = auto-detect under tools/UniversalPatcher
    "com_port": "",
}
BIN_AREAS = {"backups": "backups", "stock-bins": "stock-bins"}
FOLDERS = {"root": ".", "tools": "tools", "xdf": "xdf-os-patches", "stock-bins": "stock-bins", "backups": "backups",
           "pcmhammer": "tools/PcmHammer", "universalpatcher": "tools/UniversalPatcher"}

app = FastAPI(title="GM P59 Workbench", version=VERSION)


# ---------------------------------------------------------------- helpers
def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            cfg.update({k: v for k, v in json.loads(CONFIG_FILE.read_text()).items() if k in DEFAULT_CONFIG})
        except Exception:
            pass
    return cfg


def safe_path(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    if p != ROOT and ROOT not in p.parents:
        raise HTTPException(400, "path escapes the workbench folder")
    return p


def rel(p: Path) -> str:
    return p.resolve().relative_to(ROOT).as_posix()


def find_exe(sub: str, names: tuple[str, ...]) -> Path | None:
    base = ROOT / sub
    if not base.exists():
        return None
    for p in sorted(base.rglob("*"), key=lambda x: len(x.parts)):
        if p.is_file() and p.name.lower() in names:
            return p
    return None


def tool_path(key: str) -> Path | None:
    cfg = load_config()
    if cfg.get(key) and Path(cfg[key]).exists():
        return Path(cfg[key])
    if key == "pcmhammer":
        return find_exe("tools/PcmHammer", ("pcmhammer.exe",))
    if key == "universalpatcher":
        return find_exe("tools/UniversalPatcher", ("universalpatcher.exe",))
    return None


def _detached(args: list[str], cwd: Path):
    kw = {"creationflags": 0x00000008} if IS_WIN else {"start_new_session": True,
                                                       "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    subprocess.Popen(args, cwd=str(cwd), **kw)


def _wrap_exe(exe: Path) -> list[str]:
    """Windows .exe tools run natively on Windows, via wine (or mono for .NET) elsewhere."""
    if IS_WIN or exe.suffix.lower() != ".exe":
        return [str(exe)]
    if shutil.which("wine"):
        return ["wine", str(exe)]
    if shutil.which("mono"):
        return ["mono", str(exe)]
    raise HTTPException(501, f"{exe.name} is a Windows program. Install wine (or mono) to run it on "
                             f"{platform.system()}, or run the workbench on Windows.")


_OS_RE = re.compile(r"(?<!\d)(12\d{6})(?!\d)")


def xdf_index() -> list[dict]:
    xd = ROOT / "xdf-os-patches"
    out = []
    if xd.exists():
        for p in xd.rglob("*.xdf"):
            r = rel(p)
            m = _OS_RE.findall(p.name) or _OS_RE.findall(r)
            out.append({"path": r, "name": p.name, "os": m[0] if m else None,
                        "p59": "p59" in r.lower() or "1mb" in r.lower()})
            if len(out) >= 3000:
                break
    out.sort(key=lambda x: (not x["p59"], x["os"] is None, "experimental" in x["path"].lower(), x["path"].lower()))
    return out


def add_xdf_hint(rep: dict) -> dict:
    os_id = rep.get("os_id")
    if not os_id:
        return rep
    hits = [x["path"] for x in xdf_index() if x["os"] == str(os_id)]
    rep["xdfs"] = hits[:10]
    if hits:
        rep["xdf_hint"] = f"{len(hits)} XDF(s) for OS {os_id} in the library — e.g. {Path(hits[0]).name}"
    elif rep.get("ok"):
        rep["xdf_hint"] = (f"No community XDF for OS {os_id} in xdf-os-patches/. The free P59 XDF targets OS 12587603 — "
                           "many builds flash a 12587603 calibration (same hardware) to get full TunerPro support.")
    return rep


_bin_cache: dict[str, tuple[float, dict]] = {}


def quick_bin(p: Path) -> dict:
    key = str(p)
    st = p.stat()
    hit = _bin_cache.get(key)
    if hit and hit[0] == st.st_mtime:
        return hit[1]
    if st.st_size <= MAX_BIN:
        r = p59bin.inspect(p.read_bytes(), p.name)
        out = {"ok": r["ok"], "os_id": r["os_id"], "vin": r["vin"], "verdict": r["verdict"]}
    else:
        out = {"ok": False, "os_id": None, "vin": None, "verdict": "REJECTED — too large"}
    _bin_cache[key] = (st.st_mtime, out)
    return out


# ---------------------------------------------------------------- pages / status
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    cfg = load_config()
    ph, up = tool_path("pcmhammer"), tool_path("universalpatcher")
    tp = cfg.get("tunerpro")
    xdf_dir = ROOT / "xdf-os-patches"
    xdf_n = sum(1 for _ in xdf_dir.rglob("*.xdf")) if xdf_dir.exists() else 0
    rels = {}
    for name, sub in (("pcmhammer", "tools/PcmHammer"), ("universalpatcher", "tools/UniversalPatcher")):
        m = ROOT / sub / ".release.json"
        try:
            rels[name] = json.loads(m.read_text()) if m.exists() else None
        except Exception:
            rels[name] = None
    return {
        "app": "GM P59 Workbench", "version": VERSION, "root": str(ROOT), "platform": platform.system(),
        "dirs": {d: (ROOT / d).exists() for d in setup_mgr.DIRS},
        "tools": {
            "pcmhammer": str(ph) if ph else None,
            "universalpatcher": str(up) if up else None,
            "tunerpro": tp if tp and Path(tp).exists() else None,
            "git": bool(shutil.which("git")),
            "wine": bool(shutil.which("wine")), "mono": bool(shutil.which("mono")),
        },
        "releases": rels,
        "xdf_count": xdf_n,
        "first_run": not ph and not up and xdf_n == 0,
        "config": cfg,
    }


@app.get("/api/ports")
def ports():
    return adapters.scan()


# ---------------------------------------------------------------- setup
@app.post("/api/setup")
def api_setup():
    return StreamingResponse(setup_mgr.run(ROOT), media_type="application/x-ndjson")


# ---------------------------------------------------------------- bin validator
@app.post("/api/validate-bin")
async def validate_bin(file: UploadFile = File(...), save_to: str = Form("")):
    data = await file.read(MAX_BIN + 1)
    name = Path(file.filename or "upload.bin").name
    if len(data) > MAX_BIN:
        return {"ok": False, "filename": name, "size": len(data), "verdict": "REJECTED — DO NOT FLASH",
                "errors": [f"File is larger than {MAX_BIN // 1024 // 1024} MB — not a PCM flash image."],
                "warnings": [], "info": []}
    rep = add_xdf_hint(p59bin.inspect(data, name))
    if save_to:
        if save_to not in BIN_AREAS:
            raise HTTPException(400, "save_to must be 'backups' or 'stock-bins'")
        if not rep["ok"]:
            rep["saved"] = None
            rep["save_error"] = "Not saved: the file failed P59 validation."
        else:
            dest_dir = safe_path(BIN_AREAS[save_to])
            dest_dir.mkdir(parents=True, exist_ok=True)
            if save_to == "backups":
                stamp = time.strftime("%Y%m%d-%H%M%S")
                out = dest_dir / f"P59_{rep['os_id'] or 'unknownOS'}_{rep['vin'] or 'noVIN'}_{stamp}.bin"
            else:
                out = dest_dir / name
            out.write_bytes(data)
            (out.parent / (out.name + ".sha256")).write_text(f"{rep['sha256']}  {out.name}\n")
            if p59bin.inspect(out.read_bytes())["sha256"] != rep["sha256"]:
                raise HTTPException(500, "write verification failed")
            rep["saved"] = rel(out)
    return rep


class PathReq(BaseModel):
    path: str


@app.post("/api/validate-path")
def validate_path(req: PathReq):
    p = safe_path(req.path)
    if not p.is_file():
        raise HTTPException(404, "file not found")
    if p.stat().st_size > MAX_BIN:
        raise HTTPException(400, "file too large to be a PCM image")
    rep = add_xdf_hint(p59bin.inspect(p.read_bytes(), p.name))
    rep["path"] = rel(p)
    return rep


@app.get("/api/files")
def files():
    bins = []
    for area, sub in BIN_AREAS.items():
        d = ROOT / sub
        if not d.exists():
            continue
        for p in sorted(d.glob("*.bin"), key=lambda x: x.stat().st_mtime, reverse=True):
            bins.append({"area": area, "path": rel(p), "name": p.name, "size": p.stat().st_size,
                         "mtime": p.stat().st_mtime, **quick_bin(p)})
    # P59 stock images that ship with the community library — handy as segment-swap donors
    lib = ROOT / "xdf-os-patches"
    if lib.exists():
        for p in sorted(lib.rglob("*.bin")):
            if "p59" in rel(p).lower() and p.stat().st_size == p59bin.P59_SIZE:
                bins.append({"area": "library", "path": rel(p), "name": p.name, "size": p.stat().st_size,
                             "mtime": p.stat().st_mtime, **quick_bin(p)})
    xdfs = xdf_index()
    return {"bins": bins, "xdfs": xdfs}


# ---------------------------------------------------------------- launchers
class LaunchReq(BaseModel):
    tool: str                 # pcmhammer | universalpatcher | tunerpro
    bin: str | None = None
    xdf: str | None = None


@app.post("/api/launch")
def launch(req: LaunchReq):
    cfg = load_config()
    binp = safe_path(req.bin) if req.bin else None
    xdfp = safe_path(req.xdf) if req.xdf else None
    for p in (binp, xdfp):
        if p and not p.is_file():
            raise HTTPException(404, f"{rel(p)} not found")
    if binp and req.tool in ("tunerpro", "universalpatcher"):
        if not p59bin.inspect(binp.read_bytes())["ok"] and binp.stat().st_size == p59bin.P01_SIZE:
            raise HTTPException(400, "Refusing to open a 512 KB P01 image in the P59 workflow.")
    if req.tool == "tunerpro":
        exe = cfg.get("tunerpro")
        if not exe or not Path(exe).exists():
            raise HTTPException(404, "TunerPro RT not found. Install it (Tools tab → download link) and set its "
                                     "path with the 'Link TunerPro' button.")
        exe = Path(exe)
        args = _wrap_exe(exe)
        for tok in cfg.get("tunerpro_args", "{bin} {xdf}").split():
            if tok == "{bin}" and binp:
                args.append(str(binp))
            elif tok == "{xdf}" and xdfp:
                args.append(str(xdfp))
            elif tok not in ("{bin}", "{xdf}"):
                args.append(tok.replace("{bin}", str(binp or "")).replace("{xdf}", str(xdfp or "")))
    elif req.tool in ("pcmhammer", "universalpatcher"):
        exe = tool_path(req.tool)
        if not exe:
            raise HTTPException(404, f"{req.tool} not installed yet — run 'Fetch / Update Tools' first, or set its "
                                     "path on the Tools tab.")
        args = _wrap_exe(exe)
        if binp and req.tool == "universalpatcher":
            args.append(str(binp))
    else:
        raise HTTPException(400, "unknown tool")
    _detached(args, exe.parent)
    return {"launched": args}


class ConfigReq(BaseModel):
    values: dict


@app.post("/api/config")
def save_config(req: ConfigReq):
    cfg = load_config()
    for k, v in req.values.items():
        if k in DEFAULT_CONFIG and isinstance(v, str):
            cfg[k] = v.strip().strip('"')
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    return cfg


class FolderReq(BaseModel):
    folder: str


@app.post("/api/open-folder")
def open_folder(req: FolderReq):
    if req.folder not in FOLDERS:
        raise HTTPException(400, "unknown folder")
    p = safe_path(FOLDERS[req.folder])
    p.mkdir(parents=True, exist_ok=True)
    if IS_WIN:
        os.startfile(str(p))  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        _detached(["open", str(p)], p)
    elif shutil.which("xdg-open"):
        _detached(["xdg-open", str(p)], p)
    else:
        raise HTTPException(501, f"no file manager — folder is {p}")
    return {"opened": str(p)}


# ---------------------------------------------------------------- pinout data (with local edits)
@app.get("/api/pinouts")
def get_pinouts():
    data = json.loads((STATIC / "data" / "p59.json").read_text())
    local = {}
    if LOCAL_PINS.exists():
        try:
            local = json.loads(LOCAL_PINS.read_text())
        except Exception:
            local = {}
    for row in data["harness"]:
        if row["id"] in local:
            row.update({k: v for k, v in local[row["id"]].items() if k in ("pin", "color", "notes")})
            row["edited"] = True
    return data


class PinEdit(BaseModel):
    id: str
    pin: str | None = None
    color: str | None = None
    notes: str | None = None


@app.post("/api/pinouts")
def save_pin(req: PinEdit):
    local = json.loads(LOCAL_PINS.read_text()) if LOCAL_PINS.exists() else {}
    local[req.id] = {k: v for k, v in req.model_dump().items() if k != "id" and v is not None}
    LOCAL_PINS.write_text(json.dumps(local, indent=2))
    return {"saved": req.id}


# ---------------------------------------------------------------- sibling workbenches
@app.get("/api/peers")
def peers():
    import urllib.request
    out = []
    for name, url in (("ECU Workbench", os.environ.get("ECU_WORKBENCH_URL", "http://localhost:8080")),
                      ("TCU Workbench", os.environ.get("TCU_WORKBENCH_URL", "http://localhost:8081"))):
        up = False
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/api/status", timeout=0.6) as r:
                up = r.status == 200
        except Exception:
            pass
        out.append({"name": name, "url": url, "up": up})
    return out


app.mount("/static", StaticFiles(directory=STATIC), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("WORKBENCH_PORT", "8082"))
    print(f"GM P59 Workbench -> http://localhost:{port}   (root: {ROOT})")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
