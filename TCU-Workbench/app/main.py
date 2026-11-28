"""TCU Workbench FastAPI server (bind 127.0.0.1:8081)."""
from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

try:
    import can
except ImportError:  # pragma: no cover
    can = None

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import canpack, codegen, ews, flasher, hardware, jobs, setup_mgr
from .canbench import BENCH, derived, list_profiles, load_profile
from .config import DATA, DIRS, PORT, ROOT, WEB, ensure_dirs, load_settings, save_settings

app = FastAPI(title="TCU Workbench", version="1.0.0")


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    """State-changing calls must carry a custom header, which cross-site pages cannot send
    without a CORS preflight (and we never answer preflights)."""
    if request.method in ("POST", "PUT", "DELETE") and request.url.path.startswith("/api/"):
        if request.headers.get("x-tcu-workbench") != "1":
            return JSONResponse({"detail": "missing X-TCU-Workbench header"}, status_code=403)
    return await call_next(request)


def _err(e: Exception, code=400):
    raise HTTPException(code, str(e))


# ------------------------------------------------------------------ general
@app.get("/api/status")
def status():
    s = load_settings()
    ecu = Path(s["ecu_workbench"]["path"]).expanduser()
    sibling = ROOT.parent / "ECU-Workbench"
    if not ecu.exists() and sibling.exists():  # monorepo layout
        ecu = sibling
    return {
        "version": app.version, "python": sys.version.split()[0], "os": platform.platform(),
        "root": str(ROOT), "port": PORT, "dirs": {k: str(v) for k, v in DIRS.items()},
        "ecu_workbench": {"path": str(ecu), "present": ecu.exists(), "url": s["ecu_workbench"]["url"]},
        "pio": flasher.pio_status(),
    }


@app.get("/api/settings")
def get_settings():
    s = load_settings()
    s["manual_tools_exist"] = {k: bool(v) and Path(v).expanduser().exists() for k, v in s["manual_tools"].items()}
    return s


@app.post("/api/settings")
def post_settings(patch: dict = Body(...)):
    allowed = {"manual_tools", "checklist", "ecu_workbench", "pinout_overrides", "bridge_config"}
    return save_settings({k: v for k, v in patch.items() if k in allowed})


# -------------------------------------------------------------------- setup
@app.get("/api/setup")
def setup_status():
    return setup_mgr.status()


@app.post("/api/setup")
def setup_start(body: dict = Body(default={})):
    started = setup_mgr.start(body.get("only"))
    return {"started": started, **setup_mgr.status()}


# ----------------------------------------------------------------- hardware
@app.get("/api/hardware")
def hw():
    return hardware.SCANNER.last


@app.post("/api/hardware/rescan")
def hw_rescan():
    hardware.SCANNER.last = hardware.scan()
    return hardware.SCANNER.last


# ------------------------------------------------------------------ pinouts
@app.get("/api/pinouts")
def pinouts():
    data = json.loads((DATA / "pinouts.json").read_text("utf-8"))
    ov = load_settings().get("pinout_overrides", {})
    for cid, pins in ov.items():
        if cid in data:
            for n, sig in pins.items():
                if sig:
                    data[cid]["pins"][n] = sig
                else:
                    data[cid]["pins"].pop(n, None)
            data[cid]["user_edited"] = True
    return data


@app.get("/api/nag52/gpio")
def nag52_gpio():
    return flasher.nag52_board_gpio()


# ---------------------------------------------------------------- profiles
@app.get("/api/profiles")
def profiles():
    return list_profiles()


@app.get("/api/profiles/{pid}")
def profile(pid: str):
    try:
        return load_profile(pid)
    except FileNotFoundError as e:
        _err(e, 404)


@app.get("/api/dbc")
def dbc_list():
    return setup_mgr.dbc_files()


def _dbc_path(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    if p.suffix != ".dbc" or not str(p).startswith(str(ROOT)) or not p.exists():
        raise HTTPException(404, "dbc not found")
    return p


@app.get("/api/dbc/messages")
def dbc_messages(file: str):
    import cantools
    db = cantools.database.load_file(str(_dbc_path(file)), strict=False)
    return [{"id": m.frame_id, "id_hex": f"0x{m.frame_id:03X}", "name": m.name, "dlc": m.length,
             "senders": m.senders, "cycle_ms": m.cycle_time,
             "signals": [{"name": s.name, "start": s.start, "length": s.length,
                          "intel": s.byte_order == "little_endian", "signed": s.is_signed,
                          "factor": float(s.scale), "offset": float(s.offset), "unit": s.unit or ""}
                         for s in m.signals]} for m in sorted(db.messages, key=lambda m: m.frame_id)]


@app.get("/api/dbc/compare/{pid}")
def dbc_compare(pid: str, file: str):
    """Check a built-in profile's signal layouts against a downloaded DBC."""
    msgs = {m["id"]: m for m in dbc_messages(file)}
    prof = load_profile(pid)
    out = []
    for m in prof["tx"] + prof["rx"]:
        dm = msgs.get(m["id"])
        for s in m["signals"]:
            ds = next((x for x in (dm or {}).get("signals", []) if x["name"] == s["name"]), None)
            ok = bool(ds) and all(ds[k] == s.get(k, d) for k, d in
                                  (("start", None), ("length", None), ("intel", True), ("signed", False),
                                   ("factor", 1), ("offset", 0)))
            out.append({"id": f"0x{m['id']:03X}", "message": m["name"], "signal": s["name"],
                        "status": "match" if ok else ("missing" if not ds else "differs"), "dbc": ds})
    return out


# ---------------------------------------------------------------- CAN bench
@app.get("/api/can/state")
def can_state():
    return BENCH.state()


@app.post("/api/can/connect")
def can_connect(body: dict = Body(...)):
    try:
        return BENCH.connect(body.get("interface", "virtual"), body.get("channel", ""),
                             int(body.get("bitrate") or 0), body.get("profile", "bmw_ptcan"),
                             bool(body.get("demo", True)))
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.post("/api/can/disconnect")
def can_disconnect():
    BENCH.disconnect()
    return BENCH.state()


@app.post("/api/can/tx")
def can_tx(body: dict = Body(...)):
    if not BENCH.bus:
        _err(RuntimeError("not connected"))
    BENCH.tx_running = bool(body.get("running"))
    for k, v in (body.get("enabled") or {}).items():
        BENCH.enabled[int(k)] = bool(v)
    return BENCH.state()


@app.post("/api/can/values")
def can_values(body: dict = Body(...)):
    BENCH.set_values(body)
    return {"values": BENCH.values}


@app.post("/api/can/preview")
def can_preview(body: dict = Body(...)):
    """Encode one frame of each TX message in a profile for the given values (no bus needed)."""
    prof = load_profile(body.get("profile", "bmw_ptcan"))
    vals = derived({**BENCH.values, **(body.get("values") or {})})
    return [{"id": f"0x{m['id']:03X}", "name": m["name"],
             "data": canpack.build_frame(m, vals, int(body.get("counter", 0))).hex(" ")} for m in prof["tx"]]


# ------------------------------------------------------------ bridge codegen
@app.get("/api/bridge/defaults")
def bridge_defaults():
    saved = load_settings().get("bridge_config")
    return {"defaults": codegen.DEFAULT_CONFIG, "saved": saved, "vars": codegen.VARS,
            "input_vars": codegen.INPUT_VARS, "checksums": list(codegen.CS_TYPES)}


@app.post("/api/bridge/preview")
def bridge_preview(cfg: dict = Body(...)):
    try:
        return codegen.generate(cfg)
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.post("/api/bridge/export")
def bridge_export(cfg: dict = Body(...)):
    try:
        out, blob = codegen.export(cfg)
    except Exception as e:  # noqa: BLE001
        _err(e)
    save_settings({"bridge_config": cfg})
    return Response(blob, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{out.name}.zip"', "X-Export-Path": str(out)})


# --------------------------------------------------------------- EWS / ISN
@app.get("/api/ews/info")
def ews_info():
    return {"modules": ews.MODULES, "default_dids": {k: f"0x{v:04X}" for k, v in ews.DEFAULT_DIDS.items()},
            "options": ews.STANDALONE_OPTIONS, "refusals": ews.REFUSALS, "backups": ews.list_backups()}


def _open_bus(body: dict):
    if can is None:
        raise RuntimeError("python-can is not installed")
    interface = body.get("interface", "virtual")
    channel = body.get("channel") or ("tcu-ews" if interface == "virtual" else None)
    kwargs = {"interface": interface, "channel": channel}
    if interface == "virtual":
        kwargs["receive_own_messages"] = False
    else:
        kwargs["bitrate"] = int(body.get("bitrate") or 500000)
    return can.Bus(**{k: v for k, v in kwargs.items() if v is not None})


@app.post("/api/ews/read")
def ews_read(body: dict = Body(...)):
    """Read identity/ISN from a bench module. demo+virtual spins up a simulated EGS."""
    try:
        tx = int(str(body.get("tx", "0x6F1")), 0)
        rx = int(str(body.get("rx", "0x612")), 0)
        dids = {k: int(str(v), 0) for k, v in (body.get("dids") or {}).items()} \
            or dict(ews.DEFAULT_DIDS)
        bus = _open_bus(body)
    except Exception as e:  # noqa: BLE001
        _err(e)
    sim = None
    try:
        if body.get("demo") and body.get("interface", "virtual") == "virtual":
            sim_bus = _open_bus(body)
            from .uds import EcuSim
            sim = EcuSim(sim_bus, rx_id=tx, tx_id=rx, dids={
                dids.get("VIN", 0xF190): b"WBADEMO0000000000",
                dids.get("ISN", 0xF1A0): bytes.fromhex("A1B2C3D4E5F607"),
                dids.get("HW_number", 0xF191): b"EGS8HP_HW_0477",
                dids.get("SW_number", 0xF194): b"SW_1403",
                dids.get("Supplier", 0xF18A): b"ZF",
            }).start()
        res = ews.read_identity(bus, tx, rx, dids, isn_label=body.get("isn_label", "ISN"))
        if sim:
            res["demo"] = True
        return res
    except Exception as e:  # noqa: BLE001
        _err(e)
    finally:
        if sim:
            sim.stop()
            try:
                sim.srv.tp.bus.shutdown()
            except Exception:
                pass
        try:
            bus.shutdown()
        except Exception:
            pass


@app.post("/api/ews/compare")
def ews_compare(body: dict = Body(...)):
    return ews.compare_isn(body.get("a"), body.get("b"))


@app.post("/api/ews/align")
def ews_align(body: dict = Body(...)):
    """Replace an ISN inside an EEPROM dump the user supplies (dump_hex or dump_path).

    Saves a backup of the original and writes the aligned copy; returns offsets + files.
    Edits a file only — writing back to the module is the user's own tool.
    """
    try:
        if body.get("dump_hex"):
            dump = bytes.fromhex(body["dump_hex"].replace(" ", ""))
            src = body.get("label") or "dump"
        elif body.get("dump_path"):
            p = Path(body["dump_path"]).expanduser()
            if not p.is_file():
                raise FileNotFoundError(body["dump_path"])
            dump = p.read_bytes()
            src = p.name
        else:
            raise ValueError("provide dump_hex or dump_path")
        old = bytes.fromhex(str(body["old_isn"]).replace(" ", "").replace(":", ""))
        new = bytes.fromhex(str(body["new_isn"]).replace(" ", "").replace(":", ""))
        aligned, offs = ews.align_isn_in_dump(dump, old, new)
    except KeyError as e:
        _err(ValueError(f"missing {e}"))
    except Exception as e:  # noqa: BLE001
        _err(e)
    backup = ews.save_backup(f"{src}_original", dump, {"kind": "eeprom_dump_original"})
    out = ews.save_backup(f"{src}_isn_aligned", aligned, {"kind": "eeprom_dump_aligned",
          "offsets": offs, "old_isn": old.hex(" "), "new_isn": new.hex(" "), "from_backup": backup["file"]})
    return {"offsets": offs, "count": len(offs), "size": len(aligned), "backup": backup, "aligned": out,
            "aligned_hex": aligned.hex()}


@app.get("/api/ews/backups")
def ews_backups():
    return ews.list_backups()


# --------------------------------------------------------------- PlatformIO
@app.get("/api/pio")
def pio():
    return flasher.pio_status()


@app.post("/api/pio/install")
def pio_install():
    return flasher.install_pio().to_dict()


@app.post("/api/pio/run")
def pio_run(body: dict = Body(...)):
    try:
        return flasher.run_pio(body["project"], body.get("action", "build"), body.get("port"), body.get("env")).to_dict()
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.get("/api/jobs/{jid}")
def job(jid: str, since: int = 0):
    j = jobs.JOBS.get(jid)
    if not j:
        raise HTTPException(404, "no such job")
    return j.to_dict(since)


# ------------------------------------------------------------------ frontend
@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")


@app.on_event("startup")
def _startup():
    ensure_dirs()
    hardware.SCANNER.start()


def run():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")


if __name__ == "__main__":
    run()
