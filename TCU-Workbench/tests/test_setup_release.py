"""Release-download path with the GitHub API mocked (the real call needs network)."""
from app import setup_mgr


def test_release_downloads_all_assets(tmp_path, monkeypatch):
    rel = {"tag_name": "v1.2.3", "name": "x", "assets": [
        {"name": "Tool.zip", "size": 3, "browser_download_url": "https://example.invalid/Tool.zip"},
        {"name": "Tool.msi", "size": 4, "browser_download_url": "https://example.invalid/Tool.msi"}]}
    got = []
    monkeypatch.setattr(setup_mgr, "fetch_latest_release", lambda repo: rel)
    monkeypatch.setattr(setup_mgr, "_http_download", lambda url, target, *a, **k: (got.append(url), target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"x")))
    monkeypatch.setitem(setup_mgr.DIRS, "gm", tmp_path)
    t = next(t for t in setup_mgr.TASKS if t["id"] == "pcmhammer")
    setup_mgr._release(t)
    assert got == [a["browser_download_url"] for a in rel["assets"]]
    assert (tmp_path / "tools/PcmHammer/release.json").exists()
    assert (tmp_path / "tools/PcmHammer/v1.2.3/Tool.msi").exists()


def test_html_fallback_on_rate_limit(tmp_path, monkeypatch):
    import urllib.error
    html = ('<a href="/LegacyNCE/PcmHammer/releases/download/v9/PcmHammer%20v9.zip">z</a>'
            '<a href="/LegacyNCE/PcmHammer/releases/download/v9/PcmHammer%20v9.zip">dup</a>'
            '<a href="/other/repo/releases/download/v9/evil.exe">x</a>')
    rel = setup_mgr.parse_assets_html("LegacyNCE/PcmHammer", "v9", html)
    assert [a["name"] for a in rel["assets"]] == ["PcmHammer v9.zip"]

    def boom(repo):
        raise urllib.error.HTTPError("u", 403, "rate limited", {}, None)
    got = []
    monkeypatch.setattr(setup_mgr, "fetch_latest_release", boom)
    monkeypatch.setattr(setup_mgr, "fetch_latest_release_html", lambda repo: rel)
    monkeypatch.setattr(setup_mgr, "_http_download", lambda url, target, *a, **k: (got.append(url), target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"x")))
    monkeypatch.setitem(setup_mgr.DIRS, "gm", tmp_path)
    setup_mgr._release(next(t for t in setup_mgr.TASKS if t["id"] == "pcmhammer"))
    assert got == ["https://github.com/LegacyNCE/PcmHammer/releases/download/v9/PcmHammer%20v9.zip"]
