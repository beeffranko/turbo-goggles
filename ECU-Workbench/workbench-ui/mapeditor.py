"""Built-in map editor API (TunerPro-style): browse XDF items, view/edit maps in a bin.

Edits only ever go to *working copies* inside ME7.5/backups or MS43/backups; the
downloaded stock bins are never modified.
"""
from __future__ import annotations

import json
import shutil
import struct
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import xdf as X


class WCReq(BaseModel):
    bin: str
    name: str | None = None


class EditReq(BaseModel):
    xdf: str
    bin: str
    i: int
    cells: list[dict]  # [{r, c, value}] or [{r, c, raw}]



def make_router(ROOT: Path, safe_path) -> APIRouter:
    r = APIRouter(prefix="/api/xdf")
    WC_META = ROOT / "workcopies.json"

    def rel(p: Path) -> str:
        return str(p.relative_to(ROOT)).replace("\\", "/")

    def wc_meta() -> dict:
        try:
            return json.loads(WC_META.read_text())
        except Exception:
            return {}

    def is_workcopy(p: Path) -> bool:
        return p.parent.name == "backups"

    def load_xdf(path: str):
        p = safe_path(path)
        if not p.is_file() or p.suffix.lower() != ".xdf":
            raise HTTPException(404, "XDF not found")
        try:
            return X.load(p)
        except Exception as e:
            raise HTTPException(400, f"could not parse XDF: {e}")

    def item(x, i: int):
        if not 0 <= i < len(x["items"]):
            raise HTTPException(404, "item index out of range")
        return x["items"][i]

    @r.get("/files")
    def files():
        skip = {".git", ".venv", "node_modules"}
        xdfs, bins = [], []
        for p in ROOT.rglob("*"):
            if skip & set(p.parts) or not p.is_file():
                continue
            s = p.suffix.lower()
            if s == ".xdf":
                xdfs.append({"path": rel(p), "size": p.stat().st_size})
            elif s in (".bin", ".ori") and "testdata" not in p.parts and "ecu-corpus" not in p.parts:
                bins.append({"path": rel(p), "size": p.stat().st_size, "workcopy": is_workcopy(p),
                             "source": wc_meta().get(rel(p))})
        xdfs.sort(key=lambda f: f["path"])
        bins.sort(key=lambda f: (not f["workcopy"], f["path"]))
        return {"xdfs": xdfs, "bins": bins}

    @r.get("/index")
    def index(xdf: str):
        x = load_xdf(xdf)
        return {"title": x["title"], "base": x["base"], "desc": x["desc"][:500], "items": X.index(x)}

    @r.get("/item")
    def get_item(xdf: str, bin: str, i: int):
        x = load_xdf(xdf)
        it = item(x, i)
        bp = safe_path(bin)
        if not bp.is_file():
            raise HTTPException(404, "bin not found")
        data = bp.read_bytes()
        try:
            d = X.decode(it, data, x)
        except Exception as e:
            raise HTTPException(400, str(e))
        z = it.get("z") or {}
        emb = z.get("emb") or {}
        out = {
            "i": i, "kind": it["kind"], "title": it["title"], "desc": it["desc"], "cat": it["cat"],
            "rows": it["rows"], "cols": it["cols"], "units": z.get("units", ""), "dec": z.get("dec", 2),
            "eq": z.get("eq"), "min": z.get("min"), "max": z.get("max"),
            "addr": (emb.get("addr") + x["base"]) if emb.get("addr") is not None else None,
            "bits": emb.get("bits"), "signed": bool(emb.get("flags", 0) & 1),
            "x_units": (it.get("x") or {}).get("units", ""), "y_units": (it.get("y") or {}).get("units", ""),
            "x_dec": (it.get("x") or {}).get("dec", 0), "y_dec": (it.get("y") or {}).get("dec", 0),
            "workcopy": is_workcopy(bp), **d,
        }
        out.pop("offsets", None)
        src = wc_meta().get(rel(bp))
        if src and (ROOT / src).is_file():  # original values for change highlighting
            try:
                out["orig_raw"] = X.decode(it, (ROOT / src).read_bytes(), x)["raw"]
            except Exception:
                pass
        return out

    @r.post("/workcopy")
    def workcopy(req: WCReq):
        src = safe_path(req.bin)
        if not src.is_file():
            raise HTTPException(404, "bin not found")
        dest_dir = ROOT / ("ME7.5/backups" if rel(src).startswith("ME7.5") else "MS43/backups")
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = Path(req.name).name if req.name else f"{src.stem}_edit_{time.strftime('%Y%m%d-%H%M%S')}.bin"
        dest = dest_dir / name
        if dest.exists():
            raise HTTPException(409, "a file with that name already exists")
        shutil.copy2(src, dest)
        meta = wc_meta()
        meta[rel(dest)] = meta.get(rel(src), rel(src))  # keep pointing at the true original
        WC_META.write_text(json.dumps(meta, indent=2))
        return {"path": rel(dest), "source": meta[rel(dest)]}

    @r.post("/edit")
    def edit(req: EditReq):
        x = load_xdf(req.xdf)
        it = item(x, req.i)
        bp = safe_path(req.bin)
        if not bp.is_file():
            raise HTTPException(404, "bin not found")
        if not is_workcopy(bp):
            raise HTTPException(403, "this is a stock/source bin — create a working copy first")
        data = bytearray(bp.read_bytes())
        try:
            raw_cells = [c for c in req.cells if "raw" in c]
            val_cells = [c for c in req.cells if "raw" not in c]
            changes = X.encode_cells(it, data, x, val_cells) if val_cells else []
            if raw_cells:  # used by undo: write exact raw integers back
                emb = it["z"]["emb"]
                fmt = X._fmt(emb["bits"], emb["flags"])
                lo, hi = X._range(emb["bits"], emb["flags"])
                offs = X._offsets(emb, x["base"], it["rows"], it["cols"])
                for c in raw_cells:
                    o = offs[int(c["r"])][int(c["c"])]
                    v = max(lo, min(hi, int(c["raw"])))
                    old = struct.unpack_from(fmt, data, o)[0]
                    if old != v:
                        struct.pack_into(fmt, data, o, v)
                        changes.append({"r": c["r"], "c": c["c"], "offset": f"0x{o:X}", "old": old, "new": v})
        except X.EqError as e:
            raise HTTPException(400, f"{e} — this map can't be edited by value")
        except (ValueError, IndexError, KeyError) as e:
            raise HTTPException(400, str(e))
        if changes:
            bp.write_bytes(data)
        return {"changes": changes}

    @r.get("/compare")
    def compare(xdf: str, a: str, b: str):
        x = load_xdf(xdf)
        pa, pb = safe_path(a), safe_path(b)
        da, db = pa.read_bytes(), pb.read_bytes()
        if len(da) != len(db):
            raise HTTPException(400, f"bins differ in size ({len(da)} vs {len(db)})")
        diff_bytes = sum(1 for i in range(len(da)) if da[i] != db[i])
        changed = []
        for i, it in enumerate(x["items"]):
            emb = (it.get("z") or {}).get("emb") or {}
            if emb.get("addr") is None:
                continue
            try:
                offs = X._offsets(emb, x["base"], it["rows"], it["cols"])
            except Exception:
                continue
            size = emb["bits"] // 8
            n = sum(1 for row in offs for o in row if 0 <= o and o + size <= len(da) and da[o:o + size] != db[o:o + size])
            if n:
                changed.append({"i": i, "title": it["title"], "cat": it["cat"], "cells": n})
        return {"diff_bytes": diff_bytes, "items": changed}

    return r
