"""UDS / KWP2000 client (subset) + an ECU simulator for bench testing without hardware.

Services implemented: DiagnosticSessionControl (0x10), ReadDataByIdentifier (0x22),
SecurityAccess (0x27, plumbing only), ReadMemoryByAddress (0x23). Writes are NOT
implemented against live modules here; see app.ews for why.

SecurityAccess seed->key is deliberately NOT computed: the manufacturer key algorithm
is the immobiliser secret. The client sends a key the caller supplies; it never derives one.
"""
from __future__ import annotations

import threading
import time

from .isotp import IsoTp, IsoTpServer

NRC = {
    0x10: "general reject", 0x11: "service not supported", 0x12: "sub-function not supported",
    0x13: "incorrect message length", 0x22: "conditions not correct", 0x24: "request sequence error",
    0x31: "request out of range", 0x33: "security access denied", 0x35: "invalid key",
    0x36: "exceeded number of attempts", 0x37: "required time delay not expired", 0x78: "response pending",
}


class NegativeResponse(Exception):
    def __init__(self, service: int, code: int):
        self.service = service
        self.code = code
        super().__init__(f"negative response to 0x{service:02X}: 0x{code:02X} ({NRC.get(code, 'unknown')})")


class UdsClient:
    def __init__(self, tp: IsoTp, p2: float = 1.0, p2_star: float = 5.0):
        self.tp = tp
        self.p2 = p2
        self.p2_star = p2_star

    def request(self, payload: bytes, expect: bool = True) -> bytes:
        self.tp.send(payload)
        if not expect:
            return b""
        deadline = time.monotonic() + self.p2
        while True:
            resp = self.tp.recv(timeout=max(0.0, deadline - time.monotonic()))
            if resp and resp[0] == 0x7F and len(resp) >= 3 and resp[2] == 0x78:
                deadline = time.monotonic() + self.p2_star  # response pending
                continue
            break
        if resp and resp[0] == 0x7F:
            raise NegativeResponse(resp[1] if len(resp) > 1 else 0, resp[2] if len(resp) > 2 else 0)
        if expect and resp and resp[0] != (payload[0] + 0x40):
            raise ValueError(f"unexpected positive response 0x{resp[0]:02X} to service 0x{payload[0]:02X}")
        return resp

    def session(self, sub: int = 0x03) -> bytes:
        return self.request(bytes([0x10, sub]))

    def read_did(self, did: int) -> bytes:
        r = self.request(bytes([0x22, did >> 8, did & 0xFF]))
        return r[3:]  # strip SID + echoed DID

    def security_request_seed(self, level: int = 0x01) -> bytes:
        return self.request(bytes([0x27, level]))[2:]

    def security_send_key(self, key: bytes, level: int = 0x02) -> bytes:
        """Send a key the CALLER computed/obtained. This client never derives the key."""
        return self.request(bytes([0x27, level]) + key)

    def read_memory(self, address: int, size: int, addr_bytes: int = 4, size_bytes: int = 2) -> bytes:
        fmt = (size_bytes << 4) | addr_bytes
        req = bytes([0x23, fmt]) + address.to_bytes(addr_bytes, "big") + size.to_bytes(size_bytes, "big")
        return self.request(req)[1:]


# --------------------------------------------------------------------------- sim
class EcuSim:
    """A toy UDS server so the UI/tests work on a virtual bus. NOT a real ECU model."""

    def __init__(self, bus, rx_id: int, tx_id: int, dids: dict[int, bytes], memory: bytes = b"",
                 seed: bytes = b"\x11\x22\x33\x44"):
        self.srv = IsoTpServer(bus, rx_id=rx_id, tx_id=tx_id)
        self.dids = dids
        self.memory = memory
        self.seed = seed
        self._unlocked = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

    def _loop(self):
        while not self._stop.is_set():
            try:
                req = self.srv.recv(timeout=0.3)
            except Exception:
                continue
            resp = self._handle(req)
            if resp:
                try:
                    self.srv.send(resp)
                except Exception:
                    pass

    def _nrc(self, sid: int, code: int) -> bytes:
        return bytes([0x7F, sid, code])

    def _handle(self, req: bytes) -> bytes:
        if not req:
            return b""
        sid = req[0]
        if sid == 0x10:
            return bytes([0x50, req[1], 0x00, 0x32, 0x01, 0xF4])
        if sid == 0x22:
            did = (req[1] << 8) | req[2]
            if did in self.dids:
                return bytes([0x62, req[1], req[2]]) + self.dids[did]
            return self._nrc(sid, 0x31)
        if sid == 0x27:
            level = req[1]
            if level & 1:  # request seed
                return bytes([0x67, level]) + self.seed
            self._unlocked = True  # accepts any key (sim only)
            return bytes([0x67, level])
        if sid == 0x23:
            fmt = req[1]
            ab, sb = fmt & 0xF, fmt >> 4
            addr = int.from_bytes(req[2:2 + ab], "big")
            size = int.from_bytes(req[2 + ab:2 + ab + sb], "big")
            if addr + size > len(self.memory):
                return self._nrc(sid, 0x31)
            return bytes([0x63]) + self.memory[addr:addr + size]
        return self._nrc(sid, 0x11)
