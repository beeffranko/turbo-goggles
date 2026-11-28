"""Unified checksum status / repair for any bin in the workbench.

MS43 (512 KiB, OSID 430…/43X…): built-in ms43_checksum (all five records).
ME7.x: ME7Sum (open source), run as a subprocess.
Repairs are only done in place on working copies (files in a backups/ folder).
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import ms43_checksum as M


class FixReq(BaseModel):
    bin: str


def detect(img: bytes, path: Path) -> str:
    if M.looks_like_ms43(img):
        return "ms43"
    if len(img) in (0x80000, 0x100000) and (path.as_posix().startswith("ME7") or "/ME7.5/" in path.as_posix()):
        return "me7"
    return "unknown"


def _me7(exe, src: Path, out: Path | None = None):
    args = [exe, str(src)] + ([str(out)] if out else [])
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    txt = r.stdout + r.stderr
    m = re.search(r"(\d+) (?:uncorrectable )?error\(s\)", txt)
    errors = int(m.group(1)) if m else None
    return r.returncode, errors, txt


def make_router(ROOT: Path, safe_path, find_me7sum) -> APIRouter:
    r = APIRouter(prefix="/api/checksum")

    def status_of(p: Path):
        img = p.read_bytes()
        kind = detect(img, p.relative_to(ROOT))
        if kind == "ms43":
            try:
                recs = M.verify(img)
            except M.ChecksumError as e:
                return {"type": "ms43", "ok": False, "error": str(e), "records": []}
            return {"type": "ms43", "ok": all(x["ok"] for x in recs), "records": recs,
                    "bad": [x["name"] for x in recs if not x["ok"]]}
        if kind == "me7":
            exe = find_me7sum()
            if not exe:
                return {"type": "me7", "ok": None, "error": "me7sum not available. Run setup or set its path", "records": []}
            rc, errors, txt = _me7(exe, p)
            return {"type": "me7", "ok": rc == 0 and errors == 0, "errors": errors, "log": txt[-4000:], "records": []}
        return {"type": "unknown", "ok": None, "error": "not a recognised MS43 or ME7 image", "records": []}

    @r.get("")
    def get_status(bin: str):
        p = safe_path(bin)
        if not p.is_file():
            raise HTTPException(404, "bin not found")
        return status_of(p)

    @r.post("/fix")
    def fix(req: FixReq):
        p = safe_path(req.bin)
        if not p.is_file():
            raise HTTPException(404, "bin not found")
        if p.parent.name != "backups":
            raise HTTPException(403, "checksums are only repaired on working copies; make one first")
        img = p.read_bytes()
        kind = detect(img, p.relative_to(ROOT))
        if kind == "ms43":
            try:
                fixed, _ = M.fix(img)
            except M.ChecksumError as e:
                raise HTTPException(400, str(e))
            changed = sum(a != b for a, b in zip(img, fixed))
            p.write_bytes(fixed)
            return {"changed_bytes": changed, **status_of(p)}
        if kind == "me7":
            exe = find_me7sum()
            if not exe:
                raise HTTPException(500, "me7sum not available. Run setup or set its path in Overview")
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "fixed.bin"
                rc, errors, txt = _me7(exe, p, out)
                if out.exists():
                    new = out.read_bytes()
                    changed = sum(a != b for a, b in zip(img, new))
                    p.write_bytes(new)
                elif rc == 0:
                    changed = 0  # nothing to correct
                else:
                    raise HTTPException(400, "ME7Sum could not correct this image:\n" + txt[-1500:])
            return {"changed_bytes": changed, **status_of(p)}
        raise HTTPException(400, "not a recognised MS43 or ME7 image")

    return r
