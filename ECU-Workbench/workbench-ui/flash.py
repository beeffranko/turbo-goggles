"""Flash workflow with hard safety gates.

ME7.5: boot-mode read / write / verify of the external 29F800 flash through HaniCore's
       hanicore_me7boot.py wrapper around EcuProg7/C167BootTool (both open source).
MS43:  prepare a flash-ready file (512 KiB, MS43 OSID, all five checksums valid), then
       write it with MS4X Flasher (it reads/writes over K-line and re-checks checksums).

Gates are enforced here on the server, not only in the UI:
  * a full read of the ECU must exist in backups/ before any write
  * the image must have the right size and valid checksums (ME7Sum / built-in MS43)
  * the user must type the confirmation word
  * every write is verified by a full readback (ME7)
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import checksums as CK
import ms43_checksum as M43

ME7_SIZES = (0x100000, 0x80000)  # 29F800 / 29F400


class Me7Req(BaseModel):
    op: str                 # read | write | verify
    port: str
    baud: int = 57600
    bin: str | None = None  # write/verify image
    confirm: str = ""


class PrepReq(BaseModel):
    bin: str
    backup: str
    confirm: str = ""


def make_router(ROOT: Path, safe_path, find_me7sum) -> APIRouter:
    r = APIRouter(prefix="/api/flash")
    WRAP = ROOT / "ME7.5/firmware-hanicore/HaniCore/tools/flash/me7boot/hanicore_me7boot.py"
    TOOL = ROOT / "ME7.5/tools/C167BootTool/ME7BootTool.py"
    LOG = ROOT / "flash-log.jsonl"
    rel = lambda p: str(p.relative_to(ROOT)).replace("\\", "/")  # noqa: E731

    def log(ev: dict):
        ev["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")

    def sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def me7_reads():
        d = ROOT / "ME7.5/backups"
        return sorted([p for p in d.glob("ecu_read_*.bin") if p.stat().st_size in ME7_SIZES],
                      key=lambda p: p.stat().st_mtime, reverse=True) if d.exists() else []

    def ms43_backups():
        d = ROOT / "MS43/backups"
        wc = {}
        try:
            wc = json.loads((ROOT / "workcopies.json").read_text())
        except Exception:
            pass
        out = []
        if d.exists():
            for p in sorted(d.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True):
                if rel(p) in wc:
                    continue  # our own working copies are not ECU reads
                b = p.read_bytes()
                if M43.looks_like_ms43(b):
                    try:
                        ok = all(x["ok"] for x in M43.verify(b))
                    except M43.ChecksumError:
                        ok = False
                    out.append({"path": rel(p), "osid": b[0x70008:0x70010].decode("ascii", "replace"),
                                "checksums_ok": ok, "size": len(b)})
        return out

    @r.get("/status")
    def status():
        return {
            "me7": {"wrapper": WRAP.exists(), "tool": TOOL.exists(), "me7sum": bool(find_me7sum()),
                    "reads": [{"path": rel(p), "size": p.stat().st_size, "sha256": sha(p)[:16]} for p in me7_reads()]},
            "ms43": {"backups": ms43_backups(),
                     "ready": [rel(p) for p in sorted((ROOT / "MS43/flash-ready").glob("*.bin"))]
                     if (ROOT / "MS43/flash-ready").exists() else []},
        }

    # ------------------------------------------------------------------ ME7
    def me7_gate(req: Me7Req):
        if req.op not in ("read", "write", "verify"):
            raise HTTPException(400, "op must be read, write or verify")
        if not req.port.strip():
            raise HTTPException(400, "pick the cable's serial port")
        if not WRAP.exists():
            raise HTTPException(409, "HaniCore me7boot wrapper missing. Run setup")
        if not TOOL.exists():
            raise HTTPException(409, "C167BootTool missing. Run setup (it clones EcuProg7/C167BootTool)")
        if req.op == "read":
            return None
        if not req.bin:
            raise HTTPException(400, "choose the image")
        img = safe_path(req.bin)
        if not img.is_file():
            raise HTTPException(404, "image not found")
        size = img.stat().st_size
        if size not in ME7_SIZES:
            raise HTTPException(400, f"image is {size} bytes; ME7 boot-mode images are 1 MiB (29F800) or 512 KiB (29F400)")
        if req.op == "write":
            if req.confirm.strip().upper() != "FLASH":
                raise HTTPException(400, "type FLASH to confirm")
            reads = me7_reads()
            if not reads:
                raise HTTPException(409, "no full ECU read in ME7.5/backups yet. Do a boot-mode read first and keep it safe")
            hanicore = "firmware-hanicore" in img.parts or img.name.lower().startswith("hanicore")
            if not hanicore:  # Bosch image: Bosch checksums must be right
                exe = find_me7sum()
                if not exe:
                    raise HTTPException(409, "me7sum is needed to verify checksums before writing. Run setup")
                rc, errors, txt = CK._me7(exe, img)
                if rc != 0 or errors != 0:
                    raise HTTPException(409, "checksums are not valid. Fix them (Map Editor / ME7.5 Tools) first.\n" + txt[-800:])
        return img

    @r.post("/me7")
    def me7(req: Me7Req):
        img = me7_gate(req)
        args = [sys.executable, "-u", str(WRAP), "--tool", str(TOOL), "--port", req.port.strip(), "--baud", str(int(req.baud))]
        out_path = None
        if req.op == "read":
            out_path = ROOT / "ME7.5/backups" / f"ecu_read_{time.strftime('%Y%m%d-%H%M%S')}.bin"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            args += ["read", str(out_path)]
        elif req.op == "write":
            args += ["write", str(img), "--verify"]
        else:
            args += ["verify", str(img)]

        def gen():
            yield json.dumps({"line": "$ " + " ".join(args[2:])}) + "\n"
            log({"ecu": "me7", "op": req.op, "port": req.port, "image": rel(img) if img else None,
                 "image_sha256": sha(img) if img else None, "event": "start"})
            try:
                p = subprocess.Popen(args, cwd=str(WRAP.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1)
            except Exception as e:
                yield json.dumps({"line": f"! could not start: {e}", "done": True, "rc": -1}) + "\n"
                return
            for line in iter(p.stdout.readline, ""):
                yield json.dumps({"line": line.rstrip("\n")}) + "\n"
            p.wait()
            res = {"done": True, "rc": p.returncode}
            if out_path is not None:
                if p.returncode == 0 and out_path.exists() and out_path.stat().st_size in ME7_SIZES:
                    res["saved"] = rel(out_path)
                    res["sha256"] = sha(out_path)
                elif out_path.exists():
                    out_path.rename(out_path.with_suffix(".incomplete"))
                    res["line"] = "! read did not complete; partial file renamed *.incomplete (not usable as a backup)"
            log({"ecu": "me7", "op": req.op, "event": "end", "rc": p.returncode, "saved": res.get("saved")})
            yield json.dumps(res) + "\n"

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    # ------------------------------------------------------------------ MS43
    @r.post("/ms43/prepare")
    def ms43_prepare(req: PrepReq):
        img_p, bak_p = safe_path(req.bin), safe_path(req.backup)
        if not img_p.is_file():
            raise HTTPException(404, "image not found")
        if req.confirm.strip().upper() != "FLASH":
            raise HTTPException(400, "type FLASH to confirm")
        backups = {b["path"] for b in ms43_backups()}
        if rel(bak_p) not in backups:
            raise HTTPException(409, "choose your ECU's original full read (a 512 KiB MS43 file in MS43/backups that "
                                     "isn't one of this app's working copies). Read it with MS4X Flasher first")
        img = img_p.read_bytes()
        if not M43.looks_like_ms43(img):
            raise HTTPException(400, "not a full 512 KiB MS43 image (OSID 430…/43X… at 0x70008)")
        bad = [x["name"] for x in M43.verify(img) if not x["ok"]]
        if bad:
            raise HTTPException(409, f"checksums invalid ({', '.join(bad)}). Fix them on a working copy first")
        bak = bak_p.read_bytes()
        warn = []
        if bak[0x70008:0x7000E] != img[0x70008:0x7000E]:
            warn.append(f"software changes from {bak[0x70008:0x70010].decode('ascii', 'replace')} to "
                        f"{img[0x70008:0x70010].decode('ascii', 'replace')}. That's a full program+data write in MS4X Flasher")
        out_dir = ROOT / "MS43/flash-ready"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{img_p.stem}_READY_{time.strftime('%Y%m%d-%H%M%S')}.bin"
        shutil.copy2(img_p, out)
        digest = sha(out)
        (out.with_suffix(".sha256")).write_text(f"{digest}  {out.name}\n")
        log({"ecu": "ms43", "op": "prepare", "image": rel(img_p), "ready": rel(out), "sha256": digest, "backup": rel(bak_p)})
        return {"ready": rel(out), "sha256": digest, "warnings": warn}

    return r
