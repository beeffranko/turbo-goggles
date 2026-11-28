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


def _pairs(v, name):
    """'6:3.33, 8:1.41' or [[6,3.33],[8,1.41]] -> sorted [(6.0,3.33),(8.0,1.41)]"""
    if v in (None, "", []):
        return []
    items = v if isinstance(v, list) else [x for x in str(v).replace(";", ",").split(",") if x.strip()]
    out = []
    for it in items:
        a, b = (it if isinstance(it, (list, tuple)) else str(it).split(":"))
        out.append((_num(a, name), _num(b, name)))
    if len(out) < 2:
        raise ValueError(f"{name}: give at least two V:ms points")
    return sorted(out)


def _interp(pts, x):
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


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
        a, b0 = (k2 - k1) / (v2 - v1), k1 - v1 * (k2 - k1) / (v2 - v1)
        e.append({"item": "id_map_tab__v_saf", "grid": lambda d, it: [[a * yv + b0] for yv in d["y"]],
                  "why": f"Linear MAP sensor: {k1:g} kPa @ {v1:g} V … {k2:g} kPa @ {v2:g} V (clamped to the table's range)"})

    b = p.get("boost") or {}
    mode = {"off": 0, "fixed": 1, "closed_loop": 2}.get(b.get("mode", "off"))
    if mode is None:
        raise ValueError("Boost mode must be off, fixed or closed_loop")
    e.append({"item": "c_conf_bc", "value": mode, "why": "Boost controller: " + ["not active", "fixed duty cycle", "closed loop"][mode]})
    if b.get("overboost_kpa") not in (None, ""):
        ob = _num(b["overboost_kpa"], "Overboost threshold (kPa)")
        e.append({"item": "c_ob_thr_ron98", "value": ob, "round": "down", "why": "Overboost protection threshold (absolute kPa), rounded down to the map step"})
        if fuel.get("flex"):
            e.append({"item": "c_ob_thr_e85", "value": ob, "round": "down", "why": "Same threshold on E85"})

    lim = p.get("limits") or {}
    e.append({"item": "c_conf_n_max", "value": 1 if lim.get("limiter") == "ignition" else 0,
              "why": "Rev limiter: " + ("ignition cut" if lim.get("limiter") == "ignition" else "fuel cut")})
    lc = {"off": 0, "clutch": 1, "clutch_cruise": 2}.get(lim.get("launch", "off"))
    if lc is None:
        raise ValueError("Launch control must be off, clutch or clutch_cruise")
    e.append({"item": "c_conf_lc", "value": lc, "why": "Launch control: " + ["off", "clutch pressed", "cruise LED + clutch"][lc]})
    if lc and lim.get("launch_rpm") not in (None, ""):
        e.append({"item": "c_lc_n_max", "value": _num(lim["launch_rpm"], "Launch rpm"), "round": "down", "why": "Launch control rpm (rounded down to the map step)"})
    # injector dead time vs battery voltage, from data-sheet points
    dt = _pairs((p.get("injectors") or {}).get("deadtime"), "Dead-time points")
    if dt:
        e.append({"item": "ip_ti_add_dly__vb", "grid": lambda d, it: [[_interp(dt, yv)] for yv in d["y"]],
                  "why": "Dead time interpolated from your data-sheet points " + ", ".join(f"{v:g} V→{t:g} ms" for v, t in dt)})

    # rev limiters per gear (soft and hard), manual or automatic
    tr = "at" if lim.get("transmission") == "at" else "mt"
    for key, item, label in (("rev_soft_rpm", f"id_n_max_{tr}__gear", "soft"), ("rev_hard_rpm", f"id_n_max_max_{tr}__gear", "hard")):
        if lim.get(key) not in (None, ""):
            rpm = _num(lim[key], f"Rev limit ({label})")
            e.append({"item": item, "grid": (lambda v: lambda d, it: [[v] * it["cols"] for _ in range(it["rows"])])(rpm),
                      "round": "down", "why": f"{label.capitalize()} rev limit {rpm:g} rpm in every gear ({tr.upper()}), rounded down to the map step"})
    if lim.get("rev_soft_rpm") not in (None, "") and lim.get("rev_hard_rpm") not in (None, ""):
        if float(lim["rev_soft_rpm"]) > float(lim["rev_hard_rpm"]):
            raise ValueError("Soft rev limit must not be above the hard rev limit")

    # boost target per gear: keep the table's rpm ramp, scale each gear row to its target
    tg = (b.get("targets_kpa") or "")
    if str(tg).strip() and mode:
        tl = [_num(t, "Boost target") for t in str(tg).replace(";", ",").split(",") if t.strip()]

        def boost_grid(d, it, tl=tl):
            rows = []
            for r in range(it["rows"]):
                tgt = tl[r] if r < len(tl) else tl[-1]
                cur = d["values"][r]
                hi = max(cur)
                rows.append([tgt * v / hi if hi else tgt for v in cur])
            return rows
        for fuel_key in (["ron98", "e85"] if fuel.get("flex") else ["ron98"]):
            e.append({"item": f"ip_bc_map_req_{fuel_key}__gear__n", "grid": boost_grid,
                      "why": "Each gear row scaled so its peak = your target (" + ", ".join(f"{t:g}" for t in tl) +
                             " kPa abs); the existing rpm ramp shape is kept. Fine-tune it in the Map Editor"})
        if b.get("overboost_kpa") not in (None, "") and float(b["overboost_kpa"]) < max(tl) + 10:
            raise ValueError(f"Overboost cut ({b['overboost_kpa']} kPa) should be at least 10 kPa above the highest boost target ({max(tl):g} kPa)")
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
        if ed.get("grid"):
            zmin, zmax = (it["z"].get("min"), it["z"].get("max"))
            vals = d["values"]
            grid = ed["grid"](d, it)
            cells = []
            for r in range(it["rows"]):
                for c in range(it["cols"]):
                    v = grid[r][c]
                    if zmin is not None:
                        v = max(zmin, v)
                    if zmax is not None:
                        v = min(zmax, v)
                    cells.append({"r": r, "c": c, "value": v, **({"round": ed["round"]} if ed.get("round") else {})})
            flat = [v for r in vals for v in r if v is not None]
            nv = [c["value"] for c in cells]
            rng = lambda a: f"{min(a):.2f} … {max(a):.2f}" if min(a) != max(a) else f"{a[0]:.2f}"  # noqa: E731
            row.update({"cells": cells, "current": rng(flat), "new": rng(nv), "table": True})
        else:
            cur = d["values"][0][0]
            row.update({"cells": [{"r": 0, "c": 0, "value": ed["value"], **({"round": ed["round"]} if ed.get("round") else {})}], "current": cur, "new": ed["value"]})
        # what the bin will actually hold (quantised to the map's resolution)
        trial = bytearray(data)
        try:
            ch = X.encode_cells(it, trial, x, row["cells"])
        except (X.EqError, ValueError) as e:
            row.update({"found": False, "note": str(e)})
            out.append(row)
            continue
        row["changes"] = len(ch)
        if "cells" in row and not ed.get("grid"):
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
        cs_note = None
        try:
            import ms43_checksum as M43
            if M43.looks_like_ms43(data):
                data, _ = M43.fix(data)
                cs_note = "MS43 checksums recalculated and verified"
        except Exception as e:  # never write a half-fixed image silently
            raise HTTPException(500, f"changes not written: checksum repair failed ({e})")
        bp.write_bytes(data)
        # provenance next to the bin: which profile produced this working copy
        side = bp.with_suffix(".profile.json")
        side.write_text(json.dumps({"applied_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "profile": req.profile,
                                    "xdf": req.xdf, "edits": applied}, indent=2), encoding="utf-8")
        return {"applied": applied, "checksums": cs_note, "record": str(side.relative_to(ROOT)).replace("\\", "/")}

    return r
