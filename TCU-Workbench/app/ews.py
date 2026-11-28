"""EWS / ISN workbench for standalone transmission swaps.

Scope and limits (read app/ews.py header or the UI 'What this does/doesn't do' panel):

  * This reads identity and the stored ISN from a module YOU have on the bench, over
    UDS/ISO-TP, and compares the ISN of two modules (e.g. your DME and EGS) so you can
    tell whether they are already paired.
  * For a matched pair you own, it can align an EEPROM DUMP you supply: write a new copy
    with the ISN bytes replaced, keeping a backup. It edits a file; it does not write the
    module. Writing back to the module, and any SecurityAccess key, is done by YOUR tool.
  * It does NOT compute a manufacturer SecurityAccess seed->key, ship patched
    "EWS-delete" firmware, program keys, or defeat an immobiliser on a car you are
    driving. Those are the theft-enabling parts and are intentionally absent.

"EWS unlock" for a standalone gearbox means the EGS stops demanding the DME pairing so it
will shift on the bench. The legitimate routes are documented in STANDALONE_OPTIONS below.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import DIRS

# BMW module diagnostic addressing (ISO-TP physical request/response). These are the common
# UDS addresses; confirm against your car — they are marked unverified in the UI.
MODULES = {
    "egs_8hp": {"name": "EGS (ZF 8HP transmission)", "tx": 0x6F1, "rx": 0x612, "verified": False,
                "note": "Some tester setups use the 0x6F1 gateway tester address with target 0x18; others talk 0x0612/0x0672 directly. Check with your capture."},
    "dme": {"name": "DME (engine)", "tx": 0x6F1, "rx": 0x612, "verified": False,
            "note": "DME diagnostic address varies by platform (MSD/MEVD…). Set rx/tx from your car."},
    "custom": {"name": "Custom address", "tx": 0x7E1, "rx": 0x7E9, "verified": True, "note": "Enter your own request/response IDs."},
}

# Identifier DIDs are configurable because the BMW ISN DID is proprietary and platform-specific.
DEFAULT_DIDS = {
    "VIN": 0xF190,
    "ISN": 0xF1A0,          # PLACEHOLDER. Set the real ISN DID for your module.
    "HW_number": 0xF191,
    "SW_number": 0xF194,
    "Supplier": 0xF18A,
}

STANDALONE_OPTIONS = [
    {"title": "Keep the matching DME", "risk": "low",
     "text": "Run the paired DME on the bench/car so the ISN check passes untouched. The most reliable route and it changes nothing in the EGS. If you have the donor's DME, do this."},
    {"title": "Align the ISN (re-pair a pair you own)", "risk": "medium",
     "text": "Write the DME's ISN into the EGS (or vice-versa) so a mismatched but owned pair matches. Read both ISNs here to confirm, align the EEPROM dump, then write it back with your tool. Back up both modules first."},
    {"title": "EWS-delete the EGS firmware", "risk": "high",
     "text": "A tuning tool patches the EGS so it ignores the ISN entirely. Needed when you have no matching DME. Use a tool that explicitly supports your EGS hardware, on your own unit, after a full backup. This app does not generate that patch — it gives you the backup/verify workflow and a slot for your tool."},
]

REFUSALS = [
    "Computing a BMW SecurityAccess seed→key (the immobiliser secret).",
    "Generating or shipping patched 'EWS-delete' firmware binaries.",
    "Programming or cloning keys, or any immobiliser bypass on a vehicle you are driving.",
]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def backups_dir() -> Path:
    d = DIRS["backups"] / "ews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_backup(label: str, blob: bytes, meta: dict) -> dict:
    ts = _now()
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:40] or "module"
    base = backups_dir() / f"{safe}_{ts}"
    base.with_suffix(".bin").write_bytes(blob)
    rec = {"label": label, "time": ts, "size": len(blob), "file": str(base.with_suffix(".bin")),
           "sha256": _sha(blob), **meta}
    base.with_suffix(".json").write_text(json.dumps(rec, indent=2))
    return rec


def list_backups() -> list[dict]:
    out = []
    for j in sorted(backups_dir().glob("*.json"), reverse=True):
        try:
            out.append(json.loads(j.read_text()))
        except (OSError, ValueError):
            pass
    return out


def _sha(b: bytes) -> str:
    import hashlib
    return hashlib.sha256(b).hexdigest()


# ---------------------------------------------------------------- live read
def read_identity(bus, tx_id: int, rx_id: int, dids: dict[str, int], isn_label: str = "ISN") -> dict:
    """Read configured DIDs from a module on the bench. Diagnostic read only."""
    from .uds import NegativeResponse, UdsClient
    from .isotp import IsoTp
    tp = IsoTp(bus, tx_id=tx_id, rx_id=rx_id)
    cli = UdsClient(tp)
    try:
        cli.session(0x03)
    except Exception:
        pass  # some modules answer DIDs in default session
    out: dict = {"tx": f"0x{tx_id:X}", "rx": f"0x{rx_id:X}", "time": time.time(), "fields": {}}
    for name, did in dids.items():
        try:
            raw = cli.read_did(did)
            out["fields"][name] = {"did": f"0x{did:04X}", "hex": raw.hex(" "),
                                   "ascii": _ascii(raw), "bytes": list(raw)}
        except NegativeResponse as e:
            out["fields"][name] = {"did": f"0x{did:04X}", "error": str(e)}
        except Exception as e:  # noqa: BLE001
            out["fields"][name] = {"did": f"0x{did:04X}", "error": str(e)}
    isn = out["fields"].get(isn_label, {})
    out["isn_hex"] = isn.get("hex")
    return out


def _ascii(b: bytes) -> str:
    return "".join(chr(c) if 32 <= c < 127 else "." for c in b)


# ------------------------------------------------------------- isn compare
def compare_isn(a_hex: str | None, b_hex: str | None) -> dict:
    a = _parse_hex(a_hex)
    b = _parse_hex(b_hex)
    if a is None or b is None:
        return {"status": "incomplete", "a": a_hex, "b": b_hex}
    return {"status": "match" if a == b else "mismatch", "a": a.hex(" "), "b": b.hex(" "),
            "length_match": len(a) == len(b)}


def _parse_hex(s: str | None) -> bytes | None:
    if not s:
        return None
    try:
        return bytes.fromhex(s.replace(" ", "").replace(":", ""))
    except ValueError:
        return None


# --------------------------------------------------- eeprom dump alignment
def find_bytes(dump: bytes, needle: bytes) -> list[int]:
    if not needle:
        return []
    out, start = [], 0
    while True:
        i = dump.find(needle, start)
        if i < 0:
            break
        out.append(i)
        start = i + 1
    return out


def align_isn_in_dump(dump: bytes, old_isn: bytes, new_isn: bytes) -> tuple[bytes, list[int]]:
    """Return a copy of `dump` with every occurrence of old_isn replaced by new_isn.

    For a matched pair you own. len(new_isn) must equal len(old_isn) so offsets are preserved.
    Caller must keep the original (save_backup) before writing the result anywhere.
    """
    if len(old_isn) != len(new_isn):
        raise ValueError("new ISN must be the same length as the old ISN")
    if not old_isn:
        raise ValueError("old ISN is empty")
    offs = find_bytes(dump, old_isn)
    if not offs:
        raise ValueError("old ISN not found in this dump — check the ISN and that this is the right EEPROM region")
    out = bytearray(dump)
    for o in offs:
        out[o:o + len(new_isn)] = new_isn
    return bytes(out), offs
