"""Minimal TunerPro XDF engine: parse definitions, decode/encode map data in a bin.

Supports what the MS4x XDFs (and typical ME7 XDFs) use:
  XDFTABLE (x/y/z axes, embedded or linked axes, LABEL axes), XDFCONSTANT, XDFFLAG,
  BASEOFFSET, EMBEDDEDDATA (8/16/32-bit, signed, LSB-first, column-major), MATH equations.
Equations are evaluated with a restricted AST evaluator (no eval of arbitrary code).
"""
from __future__ import annotations

import ast
import math
import operator
import struct
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

# ---------------------------------------------------------------- equations
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FN = {"abs": abs, "sqrt": math.sqrt, "log": math.log, "exp": math.exp,
       "min": min, "max": max, "round": round, "floor": math.floor, "ceil": math.ceil}


class EqError(ValueError):
    pass


@lru_cache(maxsize=4096)
def compile_eq(src: str):
    s = (src or "X").strip().replace("^", "**")
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as e:
        raise EqError(f"cannot parse equation '{src}'") from e

    def chk(n):
        if isinstance(n, ast.Expression):
            return chk(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return
        if isinstance(n, ast.Name):
            if n.id not in ("X", "x"):
                raise EqError(f"unknown variable '{n.id}' in equation '{src}'")
            return
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            chk(n.left); chk(n.right); return
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
            chk(n.operand); return
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FN and not n.keywords:
            for a in n.args:
                chk(a)
            return
        raise EqError(f"unsupported syntax in equation '{src}'")

    chk(tree)

    def ev(n, X):
        if isinstance(n, ast.Expression):
            return ev(n.body, X)
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            return X
        if isinstance(n, ast.BinOp):
            return _BIN[type(n.op)](ev(n.left, X), ev(n.right, X))
        if isinstance(n, ast.UnaryOp):
            return _UN[type(n.op)](ev(n.operand, X))
        return _FN[n.func.id](*[ev(a, X) for a in n.args])

    return lambda X: float(ev(tree, X))


def inverse(eq: str, value: float, lo: int, hi: int) -> int:
    """Raw integer in [lo,hi] whose converted value is closest to `value`.
    Linear equations are solved directly; others by bisection on each side of 0
    (handles k/X style equations that are undefined at 0)."""
    f0 = compile_eq(eq)

    def f(x):
        try:
            v = f0(x)
            return v if math.isfinite(v) else None
        except (ZeroDivisionError, ValueError, OverflowError):
            return None

    pts = [p for p in (lo, lo + 1, lo + 2, 1, 2, 3, hi) if lo <= p <= hi]
    vals = [(p, f(p)) for p in pts if f(p) is not None]
    if len(vals) >= 3:
        (p0, a), (p1, b) = vals[0], vals[1]
        if p1 != p0 and b != a:
            k = (b - a) / (p1 - p0)
            if all(abs(v - (a + k * (p - p0))) <= 1e-9 * max(1.0, abs(v)) for p, v in vals):
                raw = p0 + round((value - a) / k)
                return max(lo, min(hi, raw))

    def bisect(L, H):
        if L > H or f(L) is None or f(H) is None:
            return []
        inc = f(H) >= f(L)
        while H - L > 1:
            m = (L + H) // 2
            fm = f(m)
            if fm is None:
                break
            if (fm < value) == inc:
                L = m
            else:
                H = m
        return [L, H]

    cands = []
    if lo < 0:
        cands += bisect(lo, -1) + bisect(1, hi) + [0]
    else:
        cands += bisect(lo, hi) if f(lo) is not None else bisect(lo + 1, hi)
    cands = [c for c in cands if f(c) is not None]
    if not cands:
        raise EqError(f"cannot invert equation '{eq}'")
    return min(cands, key=lambda c: abs(f(c) - value))


# ---------------------------------------------------------------- parsing
def _int(s, d=0):
    if s is None or s == "":
        return d
    s = str(s).strip()
    try:
        return int(s, 16) if s.lower().startswith("0x") else int(float(s))
    except ValueError:
        return d


def _float(s, d=None):
    try:
        return float(s)
    except (TypeError, ValueError):
        return d


def _emb(el):
    e = el.find("EMBEDDEDDATA") if el is not None else None
    if e is None:
        return None
    a = e.get("mmedaddress")
    return {
        "addr": _int(a, None) if a is not None else None,
        "bits": _int(e.get("mmedelementsizebits"), 8),
        "flags": _int(e.get("mmedtypeflags"), 0),
        "rows": _int(e.get("mmedrowcount"), 1) or 1,
        "cols": _int(e.get("mmedcolcount"), 1) or 1,
        "major": _int(e.get("mmedmajorstridebits"), 0),
    }


def _math(el):
    m = el.find("MATH") if el is not None else None
    return (m.get("equation") if m is not None else "X") or "X"


def _txt(el, tag, d=""):
    t = el.find(tag) if el is not None else None
    return (t.text or "").strip() if t is not None and t.text else d


def _axis(t, aid):
    for a in t.findall("XDFAXIS"):
        if a.get("id") == aid:
            emb = a.find("embedinfo")
            return {
                "count": _int(_txt(a, "indexcount"), 1) or 1,
                "emb": _emb(a), "eq": _math(a), "units": _txt(a, "units"),
                "dec": _int(_txt(a, "decimalpl"), 2),
                "link": _int(emb.get("linkobjid"), None) if emb is not None and emb.get("linkobjid") else None,
                "labels": [l.get("value") for l in a.findall("LABEL")],
                "min": _float(_txt(a, "min")), "max": _float(_txt(a, "max")),
            }
    return None


@lru_cache(maxsize=8)
def _load(path: str, mtime: float):
    root = ET.parse(path).getroot()
    hdr = root.find("XDFHEADER")
    bo = hdr.find("BASEOFFSET") if hdr is not None else None
    base = _int(bo.get("offset"), 0) if bo is not None else 0
    if bo is not None and bo.get("subtract") == "1":
        base = -base
    cats = {_int(c.get("index")): c.get("name") for c in (hdr.findall("CATEGORY") if hdr is not None else [])}
    items, byid = [], {}

    def catname(el):
        cm = el.find("CATEGORYMEM")
        if cm is None:
            return "Uncategorized"
        # CATEGORYMEM category = CATEGORY index + 1
        return cats.get(_int(cm.get("category"), 0) - 1, "Uncategorized")

    for el in root:
        kind = {"XDFTABLE": "table", "XDFCONSTANT": "constant", "XDFFLAG": "flag"}.get(el.tag)
        if not kind:
            continue
        uid = _int(el.get("uniqueid"), None)
        it = {"uid": uid, "kind": kind, "title": _txt(el, "title", "(untitled)"),
              "desc": _txt(el, "description"), "cat": catname(el)}
        if kind == "table":
            it["x"], it["y"], it["z"] = _axis(el, "x"), _axis(el, "y"), _axis(el, "z")
            z = it["z"] or {}
            ze = z.get("emb") or {}
            yc = (it["y"] or {}).get("count", 1)
            xc = (it["x"] or {}).get("count", 1)
            it["rows"] = ze.get("rows", 1) if ze.get("rows", 1) > 1 else yc
            it["cols"] = ze.get("cols", 1) if ze.get("cols", 1) > 1 else xc
        elif kind == "constant":
            it["z"] = {"emb": _emb(el), "eq": _math(el), "units": _txt(el, "units"),
                       "dec": _int(_txt(el, "decimalpl"), 2), "min": _float(_txt(el, "min")),
                       "max": _float(_txt(el, "max"))}
            it["rows"] = it["cols"] = 1
        else:  # flag
            it["z"] = {"emb": _emb(el), "mask": _int(_txt(el, "mask"), 1)}
            it["rows"] = it["cols"] = 1
        items.append(it)
        if uid is not None:
            byid[uid] = it
    title = _txt(hdr, "deftitle") if hdr is not None else ""
    return {"base": base, "title": title, "items": items, "byid": byid,
            "desc": _txt(hdr, "description") if hdr is not None else ""}


def load(path: str | Path):
    p = Path(path)
    return _load(str(p), p.stat().st_mtime)


# ---------------------------------------------------------------- data access
def _fmt(bits, flags):
    n = {8: "b", 16: "h", 32: "i"}.get(bits)
    if not n:
        raise ValueError(f"unsupported element size {bits}")
    if not flags & 0x01:
        n = n.upper()
    return ("<" if flags & 0x02 else ">") + n


def _range(bits, flags):
    return (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if flags & 0x01 else (0, (1 << bits) - 1)


def _offsets(emb, base, rows, cols):
    """Byte offsets of each [r][c] element; column-major when flag 0x04."""
    size = emb["bits"] // 8
    a0 = emb["addr"] + base
    out = []
    for r in range(rows):
        row = []
        for c in range(cols):
            i = (c * rows + r) if emb["flags"] & 0x04 else (r * cols + c)
            if emb["major"] > 0 and not emb["flags"] & 0x04:
                row.append(a0 + r * (emb["major"] // 8) + c * size)
            else:
                row.append(a0 + i * size)
        out.append(row)
    return out


def _conv(eq):
    try:
        f = compile_eq(eq)
    except EqError as e:
        return None, str(e)

    def safe(x):
        try:
            return f(x)
        except (ZeroDivisionError, ValueError, OverflowError):
            return None
    return safe, None


def read_raw(data: bytes, emb, base, rows, cols):
    fmt, size = _fmt(emb["bits"], emb["flags"]), emb["bits"] // 8
    offs = _offsets(emb, base, rows, cols)
    for row in offs:
        for o in row:
            if o < 0 or o + size > len(data):
                raise ValueError(f"address 0x{o:X} outside the {len(data)}-byte bin — wrong XDF for this bin?")
    return [[struct.unpack_from(fmt, data, o)[0] for o in row] for row in offs], offs


def _axis_values(x, data, xdf, depth=0):
    if not x:
        return None, None
    if x.get("link") is not None and depth < 4:
        lk = xdf["byid"].get(x["link"])
        if lk:
            d = decode(lk, data, xdf, depth + 1)
            vals = [v for row in d["values"] for v in row]
            return vals[: x["count"]] if len(vals) >= x["count"] else vals, d.get("eq_error")
    emb = x.get("emb")
    if emb and emb.get("addr") is not None:
        f, err = _conv(x["eq"])
        raw, _ = read_raw(data, emb, xdf["base"], 1, x["count"])
        return ([f(v) for v in raw[0]] if f else raw[0]), err
    labels = x.get("labels") or []
    if labels and len(labels) >= x["count"]:
        return [_float(v, v) for v in labels[: x["count"]]], None
    return list(range(x["count"])), None


def decode(it, data: bytes, xdf, depth=0):
    z = it["z"]
    emb = z.get("emb")
    if not emb or emb.get("addr") is None:
        return {"values": [[None]], "raw": [[None]], "eq_error": "no address"}
    rows, cols = it["rows"], it["cols"]
    raw, offs = read_raw(data, emb, xdf["base"], rows, cols)
    if it["kind"] == "flag":
        v = [[1 if (r & z["mask"]) == z["mask"] else 0 for r in row] for row in raw]
        return {"values": v, "raw": raw, "offsets": offs, "eq_error": None}
    f, err = _conv(z["eq"])
    vals = [[f(r) for r in row] for row in raw] if f else raw
    out = {"values": vals, "raw": raw, "offsets": offs, "eq_error": err}
    if it["kind"] == "table" and depth == 0:
        out["x"], ex = _axis_values(it.get("x"), data, xdf, depth)
        out["y"], ey = _axis_values(it.get("y"), data, xdf, depth)
        out["axis_error"] = ex or ey
    return out


def encode_cells(it, data: bytearray, xdf, cells):
    """cells: [{r, c, value}] in display units (or 0/1 for flags). Returns change list."""
    z, emb = it["z"], it["z"].get("emb")
    if not emb or emb.get("addr") is None:
        raise ValueError("item has no address")
    fmt, size = _fmt(emb["bits"], emb["flags"]), emb["bits"] // 8
    lo, hi = _range(emb["bits"], emb["flags"])
    offs = _offsets(emb, xdf["base"], it["rows"], it["cols"])
    changes = []
    for c in cells:
        r, k = int(c["r"]), int(c["c"])
        o = offs[r][k]
        old = struct.unpack_from(fmt, data, o)[0]
        if it["kind"] == "flag":
            m = z["mask"]
            new = (old | m) if float(c["value"]) else (old & ~m)
        else:
            compile_eq(z["eq"])  # raises EqError if unusable
            target = float(c["value"])
            new = inverse(z["eq"], target, lo, hi)
            if c.get("round") == "down":  # never store more than asked (limits, cut thresholds)
                f = _conv(z["eq"])[0]
                cands = [n for n in (new - 1, new, new + 1) if lo <= n <= hi and f(n) is not None and f(n) <= target + 1e-9]
                if cands:
                    new = max(cands, key=f)
        if new != old:
            struct.pack_into(fmt, data, o, new)
            changes.append({"r": r, "c": k, "offset": f"0x{o:X}", "old": old, "new": new})
    return changes


def index(xdf):
    out = []
    for i, it in enumerate(xdf["items"]):
        z = it.get("z") or {}
        out.append({"i": i, "kind": it["kind"], "title": it["title"], "desc": it["desc"][:300],
                    "cat": it["cat"], "rows": it["rows"], "cols": it["cols"],
                    "units": z.get("units", ""), "addr": (z.get("emb") or {}).get("addr")})
    return out
