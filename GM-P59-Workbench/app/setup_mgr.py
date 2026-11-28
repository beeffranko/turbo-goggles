"""Auto-downloader: GitHub release assets + git clones, streamed as NDJSON progress events.

Every step is best-effort: a missing repo, rate limit or blocked network yields a warning event and
the next step continues. Set GITHUB_TOKEN to lift the anonymous API rate limit.
GM_P59_GITHUB_API overrides the API base (used by the tests).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

RELEASES = [
    # (step name, [candidate owner/repo, ...], dest)
    ("PCM Hammer", ["LegacyNCE/PcmHammer", "LegacyNsfw/PcmHammer"], "tools/PcmHammer"),
    ("Universal Patcher", ["joukoy/UniversalPatcher"], "tools/UniversalPatcher"),
]
CLONES = [
    # (step name, [candidate urls], dest, required)
    ("P59 XDF definitions (PCM-Hacking-XDFs)", ["https://github.com/LegacyNCE/PCM-Hacking-XDFs.git"],
     "xdf-os-patches/PCM-Hacking-XDFs", False),
    ("LS engine repository (BoredTruckOwner)", ["https://github.com/BoredTruckOwner/LS_Based_Engine_Repository.git"],
     "xdf-os-patches/LS_Based_Engine_Repository", False),
]
DIRS = ["tools", "xdf-os-patches", "stock-bins", "backups"]
UA = "gm-p59-workbench"


def api_base() -> str:
    return os.environ.get("GM_P59_GITHUB_API", "https://api.github.com").rstrip("/")


def _headers(api=True) -> dict:
    h = {"User-Agent": UA}
    if api:
        h["Accept"] = "application/vnd.github+json"
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and api:
        h["Authorization"] = f"Bearer {tok}"
    return h


def ev(**k) -> str:
    return json.dumps(k) + "\n"


def pick_asset(assets: list[dict]) -> dict | None:
    """Prefer a compiled zip; skip source archives, symbols and checksums."""
    def bad(n):
        n = n.lower()
        return any(t in n for t in ("source", "src", ".pdb", ".sha", ".md5", ".sig", ".txt"))
    cands = [a for a in assets if not bad(a.get("name", ""))]
    for ext in (".zip", ".7z", ".exe", ".msi"):
        for a in cands:
            if a["name"].lower().endswith(ext):
                return a
    return cands[0] if cands else None


def safe_extract(zpath: Path, dest: Path) -> int:
    dest = dest.resolve()
    n = 0
    with zipfile.ZipFile(zpath) as z:
        for m in z.infolist():
            target = (dest / m.filename).resolve()
            if target != dest and dest not in target.parents:
                continue  # path traversal — skip
            if m.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


def _download(url: str, out: Path, step: str, base_pct: float, span: float):
    req = urllib.request.Request(url, headers=_headers(api=False))
    with urllib.request.urlopen(req, timeout=60) as r, open(out, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, 0.0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if time.time() - last > 0.25:
                last = time.time()
                frac = got / total if total else 0
                yield ev(step=step, status="running", pct=round(base_pct + span * frac, 1),
                         msg=f"downloading {out.name}: {got/1e6:.1f}" + (f" / {total/1e6:.1f} MB" if total else " MB"))


def release_step(root: Path, name: str, repos: list[str], rel: str, base_pct: float, span: float):
    dest = root / rel
    marker = dest / ".release.json"
    last_err = None
    for repo in repos:
        yield ev(step=name, status="running", pct=round(base_pct, 1), msg=f"querying {repo} latest release")
        try:
            req = urllib.request.Request(f"{api_base()}/repos/{repo}/releases/latest", headers=_headers())
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode())
        except Exception as e:
            last_err = f"{repo}: {str(e)[:120]}"
            continue
        tag = data.get("tag_name", "latest")
        if marker.exists():
            try:
                if json.loads(marker.read_text()).get("tag") == tag:
                    yield ev(step=name, status="ok", pct=round(base_pct + span, 1), msg=f"already at {tag} ({repo})")
                    return
            except Exception:
                pass
        asset = pick_asset(data.get("assets", []))
        if not asset:
            last_err = f"{repo} {tag}: no downloadable asset"
            continue
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / asset["name"]
        try:
            yield from _download(asset["browser_download_url"], out, name, base_pct, span * 0.9)
            msg = f"downloaded {asset['name']} ({tag}) from {repo}"
            if out.suffix.lower() == ".zip":
                n = safe_extract(out, dest)
                msg += f", extracted {n} files"
            marker.write_text(json.dumps({"repo": repo, "tag": tag, "asset": asset["name"], "at": time.time()}))
            yield ev(step=name, status="ok", pct=round(base_pct + span, 1), msg=msg)
            return
        except Exception as e:
            last_err = f"{repo}: {str(e)[:160]}"
    yield ev(step=name, status="warn", pct=round(base_pct + span, 1),
             msg=f"release not fetched ({last_err}). Download manually from the Tools tab links into {rel}/")


_PCT = re.compile(r"(Receiving objects|Resolving deltas):\s+(\d+)%")


def clone_step(root: Path, name: str, urls: list[str], rel: str, base_pct: float, span: float):
    dest = root / rel
    if not shutil.which("git"):
        yield ev(step=name, status="warn", pct=round(base_pct + span, 1), msg="git not on PATH — install Git to fetch XDFs")
        return
    if (dest / ".git").exists():
        yield ev(step=name, status="running", pct=round(base_pct, 1), msg=f"updating {rel}")
        r = subprocess.run(["git", "-C", str(dest), "pull", "--ff-only", "-q"], capture_output=True, text=True, timeout=300)
        yield ev(step=name, status="ok" if r.returncode == 0 else "warn", pct=round(base_pct + span, 1),
                 msg="updated" if r.returncode == 0 else "pull failed — kept existing copy")
        return
    last = ""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # a missing/private repo must not hang on a password prompt
    for url in urls:
        yield ev(step=name, status="running", pct=round(base_pct, 1), msg=f"cloning {url}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.Popen(["git", "clone", "--depth", "1", "--progress", url, str(dest)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
        buf, tail = b"", ""
        while True:
            ch = p.stderr.read(1)
            if not ch:
                break
            if ch in (b"\r", b"\n"):
                line = buf.decode(errors="replace")
                buf = b""
                tail = line or tail
                m = _PCT.search(line)
                if m:
                    frac = int(m.group(2)) / 100 * (0.8 if m.group(1).startswith("Rec") else 1)
                    yield ev(step=name, status="running", pct=round(base_pct + span * frac, 1), msg=line.strip()[:120])
            else:
                buf += ch
        p.wait()
        if p.returncode == 0:
            yield ev(step=name, status="ok", pct=round(base_pct + span, 1), msg=f"cloned {url}")
            return
        last = tail.strip()[-160:]
        shutil.rmtree(dest, ignore_errors=True)
    yield ev(step=name, status="warn", pct=round(base_pct + span, 1),
             msg=f"not available ({last or 'clone failed'}) — skipped; repo may be private, renamed or removed")


def run(root: Path):
    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    yield ev(step="folders", status="ok", pct=2, msg="created " + ", ".join(d + "/" for d in DIRS))
    steps = [("rel", *r) for r in RELEASES] + [("git", *c[:3]) for c in CLONES]
    span = 96 / len(steps)
    results = {}
    for i, s in enumerate(steps):
        base = 2 + i * span
        gen = release_step(root, s[1], s[2], s[3], base, span) if s[0] == "rel" else clone_step(root, s[1], s[2], s[3], base, span)
        status = "warn"
        for line in gen:
            st = json.loads(line).get("status")
            if st in ("ok", "warn", "error"):
                status = st
            yield line
        results[s[1]] = status
    xdfs = sorted(str(p.relative_to(root)) for p in (root / "xdf-os-patches").rglob("*.xdf"))
    p59 = [x for x in xdfs if "12587603" in x or "12592618" in x]
    yield ev(step="verify", status="ok", pct=100, msg=f"{len(xdfs)} XDFs on disk, {len(p59)} for P59 OS 12587603/12592618")
    yield ev(done=True, ok=all(v == "ok" for v in results.values()), results=results, p59_xdfs=p59[:50])
