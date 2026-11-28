"""Parts profiles → calculated map edits → preview / apply to a working copy.

A profile describes the hardware (engine, injectors, fuel, load sensor, boost, limits,
gearbox). A *recipe* per firmware turns it into concrete edits on named XDF items.
Every edit carries the formula used, so the preview shows how each number was derived.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import xdf as X

SCHEMA = "workbench.profile/1"
LIB_FILE = Path(__file__).resolve().parent / "partslib" / "parts.json"


class PlanReq(BaseModel):
    profile: dict
    xdf: str
    bin: str


class SaveReq(BaseModel):
    profile: dict


# ------------------------------------------------------------------ recipes
def _num(v, name):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} is missing or not a number")
    if not math.isfinite(f):
        raise ValueError(f"{name} is not a finite number")
    return f


def _eff_flow(p):
    inj = p.get("injectors") or {}
    flow = _num(inj.get("flow_cc_min"), "Injector flow (cc/min)")
    rated = _num(inj.get("rated_bar"), "Injector rated pressure (bar)")
    op = _num((p.get("fuel") or {}).get("pressure_bar"), "Fuel pressure (bar)")
    eff = flow * math.sqrt(op / rated)
    return eff, f"{flow:g} cc/min × √({op:g}/{rated:g} bar) = {eff:.1f} cc/min"


def recipe_ms43x(p):
    """MS43X001 custom firmware: absolute parameters exist for most hardware choices."""
    e = []
    eng, fuel = p.get("engine") or {}, p.get("fuel") or {}
    eff, why = _eff_flow(p)
    e.append({"item": "c_inj_flow", "value": round(eff, 1), "why": "Injector flow at your rail pressure: " + why})
    disp = _num(eng.get("displacement_cc"), "Displacement (cc)")
    e.append({"item": "c_eng_disp", "value": disp / 1000, "why": f"{disp:g} cc → {disp / 1000:.4f} dm³"})
    if fuel.get("density_kg_dm3") not in (None, ""):
        e.append({"item": "c_fuel_density_ron98", "value": _num(fuel["density_kg_dm3"], "Fuel density"), "why": "Your fuel density"})
    if fuel.get("stoich_afr") not in (None, ""):
        e.append({"item": "c_af_stoich_ron98", "value": _num(fuel["stoich_afr"], "Stoich AFR"), "why": "Your stoichiometric AFR"})
    e.append({"item": "c_conf_ff", "value": 1 if fuel.get("flex") else 0, "why": "Flex-fuel sensor fitted" if fuel.get("flex") else "No flex-fuel sensor"})

    load = p.get("load") or {}
    src = load.get("source", "maf")
    code = {"map": 0, "maf": 1, "alpha_n": 2}.get(src)
    if code is None:
        raise ValueError("Load source must be map, maf or alpha_n")
    e.append({"item": "c_conf_load", "value": code, "why": f"Load input = {src.upper().replace('_', '-')} (0 MAP · 1 MAF · 2 Alpha-N)"})
    if src == "map":
        s = load.get("map_sensor") or {}
        v1, k1 = _num(s.get("v1"), "MAP sensor V1"), _num(s.get("kpa1"), "MAP sensor kPa @ V1")
        v2, k2 = _num(s.get("v2"), "MAP sensor V2"), _num(s.get("kpa2"), "MAP sensor kPa @ V2")
        if v2 == v1:
            raise ValueError("MAP sensor V1 and V2 must differ")
        e.append({"item": "id_map_tab__v_saf", "fn": "linear_y", "a": (k2 - k1) / (v2 - v1), "b": k1 - v1 * (k2 - k1) / (v2 - v1),
                  "why": f"Linear MAP sensor: {k1:g} kPa @ {v1:g} V … {k2:g} kPa @ {v2:g} V (clamped to the table's range)"})

    b = p.get("boost") or {}
    mode = {"off": 0, "fixed": 1, "closed_loop": 2}.get(b.get("mode", "off"))
    if mode is None:
        raise ValueError("Boost mode must be off, fixed or closed_loop")
    e.append({"item": "c_conf_bc", "value": mode, "why": "Boost controller: " + ["not active", "fixed duty cycle", "closed loop"][mode]})
    if b.get("overboost_kpa") not in (None, ""):
        ob = _num(b["overboost_kpa"], "Overboost threshold (kPa)")
        e.append({"item": "c_ob_thr_ron98", "value": ob, "why": "Overboost protection threshold (absolute kPa)"})
        if fuel.get("flex"):
            e.append({"item": "c_ob_thr_e85", "value": ob, "why": "Same threshold on E85"})

    lim = p.get("limits") or {}
    e.append({"item": "c_conf_n_max", "value": 1 if lim.get("limiter") == "ignition" else 0,
              "why": "Rev limiter: " + ("ignition cut" if lim.get("limiter") == "ignition" else "fuel cut")})
    lc = {"off": 0, "clutch": 1, "clutch_cruise": 2}.get(lim.get("launch", "off"))
    if lc is None:
        raise ValueError("Launch control must be off, clutch or clutch_cruise")
    e.append({"item": "c_conf_lc", "value": lc, "why": "Launch control: " + ["off", "clutch pressed", "cruise LED + clutch"][lc]})
    if lc and lim.get("launch_rpm") not in (None, ""):
        e.append({"item": "c_lc_n_max", "value": _num(lim["launch_rpm"], "Launch rpm"), "why": "Launch control rpm"})
    return e


def recipe_me7(p):
    """Bosch ME7.x: KRKTE from first principles (needs your own ME7 XDF with a KRKTE item)."""
    eng, fuel = p.get("engine") or {}, p.get("fuel") or {}
    eff, why = _eff_flow(p)
    disp = _num(eng.get("displacement_cc"), "Displacement (cc)")
    cyl = _num(eng.get("cylinders"), "Cylinders")
    rho = _num(fuel.get("density_kg_dm3") or 0.745, "Fuel density")
    afr = _num(fuel.get("stoich_afr") or 14.7, "Stoich AFR")
    mg_ms = eff * rho * 1000 / 60000
    k = (disp / cyl * 1.293 / afr) / mg_ms / 100
    return [{"item": "KRKTE", "value": k,
             "why": f"KRKTE = (Vcyl {disp / cyl:.1f} cc × 1.293 mg/cc ÷ AFR {afr:g}) ÷ {mg_ms:.3f} mg/ms ÷ 100; flow {why}"}]


RECIPES = {
    "ms43x": {"name": "Siemens MS43X001 (standalone custom firmware)", "fn": recipe_ms43x,
              "xdf_hint": "MS43X001"},
    "me7": {"name": "Bosch ME7.x (KRKTE from injectors)", "fn": recipe_me7, "xdf_hint": ""},
}


# ------------------------------------------------------------------ planning
def _find(x, title):
    for i, it in enumerate(x["items"]):
        if it["title"] == title:
            return i, it
    # ME7 XDFs often title items like "KRKTE - Injector constant"
    pat = re.compile(r"^" + re.escape(title) + r"\b", re.I)
    for i, it in enumerate(x["items"]):
        if pat.search(it["title"]):
            return i, it
    return None, None


def build_plan(profile, xdf_path: Path, bin_path: Path):
    kind = (profile.get("ecu") or "").lower()
    if kind not in RECIPES:
        raise ValueError(f"unknown ECU type '{kind}' (expected one of {', '.join(RECIPES)})")
    edits = RECIPES[kind]["fn"](profile)
    x = X.load(xdf_path)
    data = bin_path.read_bytes()
    out = []
    for ed in edits:
        i, it = _find(x, ed["item"])
        row = {"item": ed["item"], "why": ed["why"], "found": it is not None}
        if not it:
            row["note"] = "not in this XDF, so it's skipped"
            out.append(row)
            continue
        d = X.decode(it, data, x)
        row.update({"i": i, "title": it["title"], "units": (it.get("z") or {}).get("units", ""),
                    "rows": it["rows"], "cols": it["cols"], "dec": (it.get("z") or {}).get("dec", 2)})
        if d.get("eq_error"):
            row.update({"found": False, "note": d["eq_error"]})
            out.append(row)
            continue
        if ed.get("fn") == "linear_y":
            axis = d.get("y") or d.get("x") or []
            zmin, zmax = (it["z"].get("min"), it["z"].get("max"))
            vals = d["values"]
            lo = min(v for r in vals for v in r if v is not None)
            hi_cur = max(v for r in vals for v in r if v is not None)
            new = []
            for r in range(it["rows"]):
                v = ed["a"] * axis[r] + ed["b"] if r < len(axis) else vals[r][0]
                v = max(zmin if zmin is not None else 0.0, v)
                if zmax is not None:
                    v = min(zmax, v)
                new.append([v])
            row.update({"cells": [{"r": r, "c": 0, "value": new[r][0]} for r in range(it["rows"])],
                        "current": f"{lo:.1f} … {hi_cur:.1f}", "new": f"{new[0][0]:.1f} … {new[-1][0]:.1f}"})
        else:
            cur = d["values"][0][0]
            row.update({"cells": [{"r": 0, "c": 0, "value": ed["value"]}], "current": cur, "new": ed["value"]})
        # what the bin will actually hold (quantised to the map's resolution)
        trial = bytearray(data)
        try:
            ch = X.encode_cells(it, trial, x, row["cells"])
        except (X.EqError, ValueError) as e:
            row.update({"found": False, "note": str(e)})
            out.append(row)
            continue
        row["changes"] = len(ch)
        if "cells" in row and ed.get("fn") != "linear_y":
            row["stored"] = X.decode(it, bytes(trial), x)["values"][0][0]
        out.append(row)
    return {"recipe": RECIPES[kind]["name"], "edits": out}


def make_router(ROOT: Path, safe_path) -> APIRouter:
    r = APIRouter(prefix="/api/profiles")
    PDIR = ROOT / "profiles"

    def paths(req):
        xp, bp = safe_path(req.xdf), safe_path(req.bin)
        if not xp.is_file() or not bp.is_file():
            raise HTTPException(404, "XDF or bin not found")
        return xp, bp

    @r.get("/library")
    def library():
        return {"recipes": {k: {"name": v["name"], "xdf_hint": v["xdf_hint"]} for k, v in RECIPES.items()},
                **json.loads(LIB_FILE.read_text(encoding="utf-8"))}

    @r.get("")
    def list_profiles():
        PDIR.mkdir(exist_ok=True)
        out = []
        for f in sorted(PDIR.glob("*.json")):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
                out.append({"file": f.name, "name": p.get("name", f.stem), "ecu": p.get("ecu"), "profile": p})
            except Exception:
                continue
        return out

    @r.post("")
    def save(req: SaveReq):
        p = dict(req.profile)
        name = str(p.get("name") or "").strip()
        if not name:
            raise HTTPException(400, "give the profile a name")
        p["schema"] = SCHEMA
        p["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        PDIR.mkdir(exist_ok=True)
        fn = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:60] + ".json"
        (PDIR / fn).write_text(json.dumps(p, indent=2), encoding="utf-8")
        return {"file": fn}

    @r.delete("/{fn}")
    def delete(fn: str):
        f = PDIR / Path(fn).name
        if f.suffix != ".json" or not f.is_file():
            raise HTTPException(404, "no such profile")
        f.unlink()
        return {"deleted": fn}

    @r.post("/plan")
    def plan(req: PlanReq):
        xp, bp = paths(req)
        try:
            return build_plan(req.profile, xp, bp)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.post("/apply")
    def apply(req: PlanReq):
        xp, bp = paths(req)
        if bp.parent.name != "backups":
            raise HTTPException(403, "apply only to a working copy (make one in the Map Editor or here)")
        try:
            pl = build_plan(req.profile, xp, bp)
        except ValueError as e:
            raise HTTPException(400, str(e))
        x = X.load(xp)
        data = bytearray(bp.read_bytes())
        applied = []
        for ed in pl["edits"]:
            if not ed.get("found") or not ed.get("cells"):
                continue
            ch = X.encode_cells(x["items"][ed["i"]], data, x, ed["cells"])
            applied.append({"item": ed["title"], "bytes": len(ch)})
        bp.write_bytes(data)
        # provenance next to the bin: which profile produced this working copy
        side = bp.with_suffix(".profile.json")
        side.write_text(json.dumps({"applied_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "profile": req.profile,
                                    "xdf": req.xdf, "edits": applied}, indent=2), encoding="utf-8")
        return {"applied": applied, "record": str(side.relative_to(ROOT)).replace("\\", "/")}

    return r
