"""ISO-TP transport, UDS read against a simulated ECU, and ISN helpers."""
import can
import pytest

from app import ews
from app.isotp import IsoTp
from app.uds import EcuSim, NegativeResponse, UdsClient


def _bus(name="t"):
    return can.Bus(interface="virtual", channel=name, receive_own_messages=False)


def test_isotp_multiframe_roundtrip():
    """Client sends a long payload; a tiny echo server reassembles and sends it back."""
    import threading
    a, b = _bus("rt"), _bus("rt")
    payload = bytes(range(100))
    srv_tp = IsoTp(b, tx_id=0x7E9, rx_id=0x7E1)
    cli_tp = IsoTp(a, tx_id=0x7E1, rx_id=0x7E9)

    def server():
        got = srv_tp.recv(timeout=2)
        srv_tp.send(got)  # echo
    th = threading.Thread(target=server, daemon=True)
    th.start()
    cli_tp.send(payload)
    assert cli_tp.recv(timeout=2) == payload
    th.join(timeout=2)
    a.shutdown(); b.shutdown()


def test_uds_read_did_via_sim():
    a, b = _bus("uds"), _bus("uds")
    sim = EcuSim(b, rx_id=0x6F1, tx_id=0x612, dids={0xF190: b"WBADEMO0000000000",
                 0xF1A0: bytes.fromhex("A1B2C3D4E5F607")}).start()
    cli = UdsClient(IsoTp(a, tx_id=0x6F1, rx_id=0x612))
    try:
        cli.session(0x03)
        assert cli.read_did(0xF190) == b"WBADEMO0000000000"
        assert cli.read_did(0xF1A0).hex() == "a1b2c3d4e5f607"
        with pytest.raises(NegativeResponse) as e:
            cli.read_did(0x1234)
        assert e.value.code == 0x31
    finally:
        sim.stop(); a.shutdown(); b.shutdown()


def test_read_identity_helper():
    a, b = _bus("id"), _bus("id")
    sim = EcuSim(b, rx_id=0x6F1, tx_id=0x612,
                 dids={0xF190: b"VIN12345678901234", 0xF1A0: bytes.fromhex("0011223344")}).start()
    try:
        res = ews.read_identity(a, 0x6F1, 0x612, {"VIN": 0xF190, "ISN": 0xF1A0})
        assert res["fields"]["VIN"]["ascii"] == "VIN12345678901234"
        assert res["isn_hex"] == "00 11 22 33 44"
    finally:
        sim.stop(); a.shutdown(); b.shutdown()


def test_isn_compare():
    assert ews.compare_isn("A1 B2 C3", "a1b2c3")["status"] == "match"
    assert ews.compare_isn("A1 B2 C3", "a1b2c4")["status"] == "mismatch"
    assert ews.compare_isn("A1B2", None)["status"] == "incomplete"


def test_align_isn_in_dump():
    dump = b"\x00\x01" + bytes.fromhex("deadbeef01") + b"\xff" * 4 + bytes.fromhex("deadbeef01")
    old = bytes.fromhex("deadbeef01")
    new = bytes.fromhex("1122334455")
    out, offs = ews.align_isn_in_dump(dump, old, new)
    assert offs == [2, 11]
    assert out[2:7] == new and out[11:16] == new
    assert len(out) == len(dump)
    with pytest.raises(ValueError):
        ews.align_isn_in_dump(dump, old, b"\x00")  # length mismatch
    with pytest.raises(ValueError):
        ews.align_isn_in_dump(dump, bytes.fromhex("aabbcc"), bytes.fromhex("001122"))  # not found
