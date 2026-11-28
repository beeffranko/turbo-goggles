"""Tests: P59 validator, adapter classification, API endpoints, GitHub release downloader (mocked)."""
import io
import json
import shutil
import struct
import subprocess
import sys
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import adapters  # noqa: E402
import p59bin  # noqa: E402
import setup_mgr  # noqa: E402

LIB = APP.parent / "xdf-os-patches" / "LS_Based_Engine_Repository" / ".BIN Files"


def make_p59(os_id=12592618, vin="1GCEK19T83Z169590", hw=12589463) -> bytes:
    b = bytearray(b"\xA5" * p59bin.P59_SIZE)
    for i in range(0, len(b), 7):
        b[i] = i % 251
    struct.pack_into(">I", b, 0x504, os_id)
    b[0x4021:0x4021 + 17] = vin.encode()
    b[0x4020] = 0
    b[0x4032] = 0
    struct.pack_into(">I", b, 0x9000, hw)
    struct.pack_into(">I", b, 0x8004, 12591922)
    return bytes(b)


# ------------------------------------------------------------------ validator
def test_valid_p59():
    r = p59bin.inspect(make_p59())
    assert r["ok"] and r["size"] == 1_048_576
    assert r["os_id"] == 12592618 and r["os_id_source"] == "0x504"
    assert r["vin"] == "1GCEK19T83Z169590" and r["vin_candidates"][0]["check_digit_ok"]
    assert r["hardware"][0]["hw"] == 12589463
    assert r["segments"][0]["id"] == 12591922


def test_rejects_512k_p01():
    d = make_p59(os_id=12212156)[: p59bin.P01_SIZE]
    r = p59bin.inspect(d)
    assert not r["ok"] and r["pcm_guess"].startswith("P01")
    assert any("512 KB" in e and "brick" in e for e in r["errors"])


@pytest.mark.parametrize("size", [0, 1, 1_048_575, 1_048_577, 2_097_152])
def test_rejects_wrong_sizes(size):
    assert not p59bin.inspect(b"\x11" * size)["ok"]


def test_rejects_padded_and_mirrored_and_blank():
    half = make_p59()[: p59bin.P01_SIZE]
    assert not p59bin.inspect(half + b"\xFF" * p59bin.P01_SIZE)["ok"]
    assert not p59bin.inspect(half + half)["ok"]
    assert not p59bin.inspect(b"\xFF" * p59bin.P59_SIZE)["ok"]


def test_p01_os_in_1mb_rejected():
    assert not p59bin.inspect(make_p59(os_id=12202088))["ok"]


def test_vin_check_digit():
    assert p59bin.vin_check_digit_ok("1GCEK19T83Z169590")
    assert not p59bin.vin_check_digit_ok("1GCEK19T93Z169590")


@pytest.mark.skipif(not LIB.exists(), reason="community library not cloned")
def test_real_library_images():
    p59 = [p for p in (LIB / "P59_1Mb").rglob("*.bin") if p.stat().st_size == p59bin.P59_SIZE]
    assert p59, "expected P59 images in the library"
    for p in p59:
        r = p59bin.inspect(p.read_bytes(), p.name)
        assert r["ok"], (p.name, r["errors"])
        digits = "".join(c for c in p.name if c.isdigit())
        if r["os_id"] and str(r["os_id"]) in p.name:
            assert str(r["os_id"]) in digits
    for p in list((LIB / "P01_512Kb").rglob("*.bin"))[:10]:
        assert not p59bin.inspect(p.read_bytes())["ok"]


# ------------------------------------------------------------------ adapters
def test_adapter_classification():
    assert adapters.classify("COM5", "OBDLink SX", vid=0x0403, pid=0x6015)["grade"] == "recommended"
    assert adapters.classify("COM6", "USB Serial Port", manufacturer="AllPro", vid=0x0403, pid=0x6001)["family"] == "allpro"
    c = adapters.classify("/dev/ttyUSB0", "USB-SERIAL CH340", vid=0x1A86, pid=0x7523)
    assert c["grade"] == "avoid" and "ELM327" in c["note"]
    assert adapters.classify("/dev/ttyUSB1", "FT232R USB UART", vid=0x0403, pid=0x6001)["family"] == "ftdi"
    assert 2000000 in adapters.classify("COM3", "STN2120")["baud"]
    assert isinstance(adapters.scan()["ports"], list)


# ------------------------------------------------------------------ API
@pytest.fixture()
def client(tmp_path, monkeypatch):
    for d in setup_mgr.DIRS:
        (tmp_path / d).mkdir()
    monkeypatch.setenv("GM_P59_ROOT", str(tmp_path))
    import importlib
    import server
    importlib.reload(server)
    monkeypatch.setattr(server, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(server, "LOCAL_PINS", tmp_path / "pins.local.json")
    from fastapi.testclient import TestClient
    return TestClient(server.app), tmp_path


def test_api_status_ports_pinouts(client):
    c, _ = client
    s = c.get("/api/status").json()
    assert s["first_run"] and s["app"] == "GM P59 Workbench"
    assert "ports" in c.get("/api/ports").json()
    p = c.get("/api/pinouts").json()
    assert any(r["from"] == "Blue C1-58" and r["to"] == "OBD2 pin 2" for r in p["bench"])
    assert c.post("/api/pinouts", json={"id": "ckp", "pin": "C2-42"}).status_code == 200
    assert next(r for r in c.get("/api/pinouts").json()["harness"] if r["id"] == "ckp")["pin"] == "C2-42"
    html = c.get("/").text
    assert "GM P59" in html and c.get("/static/diagrams.js").status_code == 200


def test_api_validate_and_backup(client):
    c, root = client
    r = c.post("/api/validate-bin", files={"file": ("read.bin", make_p59(), "application/octet-stream")},
               data={"save_to": "backups"}).json()
    assert r["ok"] and r["saved"].startswith("backups/P59_12592618_1GCEK19T83Z169590_")
    saved = root / r["saved"]
    assert saved.stat().st_size == 1_048_576 and (saved.parent / (saved.name + ".sha256")).exists()
    bad = c.post("/api/validate-bin", files={"file": ("p01.bin", b"\0" * 524288)}, data={"save_to": "backups"}).json()
    assert not bad["ok"] and bad["saved"] is None
    assert len(list((root / "backups").glob("*.bin"))) == 1
    files = c.get("/api/files").json()
    assert files["bins"][0]["ok"] and files["bins"][0]["os_id"] == 12592618
    assert c.post("/api/validate-path", json={"path": r["saved"]}).json()["ok"]
    assert c.post("/api/validate-path", json={"path": "../../etc/passwd"}).status_code == 400


def test_api_launch_errors(client):
    c, _ = client
    assert c.post("/api/launch", json={"tool": "pcmhammer"}).status_code == 404
    assert c.post("/api/launch", json={"tool": "tunerpro"}).status_code == 404
    assert c.post("/api/launch", json={"tool": "rm"}).status_code == 400


# ------------------------------------------------------------------ downloader (mock GitHub)
@pytest.fixture()
def fake_github(tmp_path):
    srv_root = tmp_path / "gh"
    (srv_root / "dl").mkdir(parents=True)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("PcmHammer/PcmHammer.exe", b"MZ fake")
        z.writestr("../evil.txt", b"nope")
    (srv_root / "dl" / "PcmHammer.zip").write_bytes(zbuf.getvalue())
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("UniversalPatcher.exe", b"MZ fake")
    (srv_root / "dl" / "UniversalPatcher.zip").write_bytes(zbuf.getvalue())
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(srv_root)))
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    for repo, asset in (("LegacyNsfw/PcmHammer", "PcmHammer.zip"), ("joukoy/UniversalPatcher", "UniversalPatcher.zip")):
        d = srv_root / "repos" / repo / "releases"
        d.mkdir(parents=True)
        (d / "latest").write_text(json.dumps({"tag_name": "v1.2.3", "assets": [
            {"name": "Source code.zip", "browser_download_url": base + "/nope"},
            {"name": asset, "browser_download_url": f"{base}/dl/{asset}"}]}))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield base
    httpd.shutdown()


@pytest.mark.skipif(not shutil.which("git"), reason="git missing")
def test_setup_downloads_and_clones(tmp_path, fake_github, monkeypatch):
    monkeypatch.setenv("GM_P59_GITHUB_API", fake_github)
    src = tmp_path / "xdfsrc"
    (src / "P59").mkdir(parents=True)
    (src / "P59" / "Operating System 12592618 - 1Mb.xdf").write_text("<XDFFORMAT/>")
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    subprocess.run(["git", "-C", str(src), "add", "."], check=True)
    subprocess.run(["git", "-C", str(src), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True)
    monkeypatch.setattr(setup_mgr, "CLONES", [
        ("good", [src.as_uri()], "xdf-os-patches/good", False),
        ("missing", [(tmp_path / "does-not-exist").as_uri()], "xdf-os-patches/missing", False)])
    root = tmp_path / "wb"
    events = [json.loads(l) for l in setup_mgr.run(root)]
    final = events[-1]
    assert final["done"]
    res = final["results"]
    assert res["PCM Hammer"] == "ok", events  # LegacyNCE 404s, falls back to LegacyNsfw
    assert res["Universal Patcher"] == "ok" and res["good"] == "ok" and res["missing"] == "warn"
    assert (root / "tools/PcmHammer/PcmHammer/PcmHammer.exe").exists()
    assert not (root / "tools/evil.txt").exists() and not (root / "evil.txt").exists()
    assert (root / "tools/UniversalPatcher/UniversalPatcher.exe").exists()
    assert final["p59_xdfs"] == ["xdf-os-patches/good/P59/Operating System 12592618 - 1Mb.xdf"]
    pcts = [e["pct"] for e in events if "pct" in e]
    assert pcts == sorted(pcts) and pcts[-1] == 100
    # second run: release already current
    again = [json.loads(l) for l in setup_mgr.run(root)]
    assert any("already at v1.2.3" in (e.get("msg") or "") for e in again)
