"""Minimal ISO 15765-2 (ISO-TP) transport over python-can.

Standard 11/29-bit addressing, single + multi-frame, block-size/STmin flow control.
Enough to carry UDS/KWP requests to a TCU/DME on the bench. Testable on a virtual bus
against app.uds.EcuSim with no hardware.
"""
from __future__ import annotations

import time

try:
    import can
except ImportError:  # pragma: no cover
    can = None

N_PCI_SF = 0x0  # single frame
N_PCI_FF = 0x1  # first frame
N_PCI_CF = 0x2  # consecutive frame
N_PCI_FC = 0x3  # flow control


class IsoTpError(Exception):
    pass


class IsoTp:
    def __init__(self, bus, tx_id: int, rx_id: int, extended_id: bool | None = None,
                 padding: int | None = 0x00, stmin: float = 0.0, blocksize: int = 0, timeout: float = 1.0):
        self.bus = bus
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.ext = (tx_id > 0x7FF) if extended_id is None else extended_id
        self.padding = padding
        self.stmin = stmin
        self.blocksize = blocksize
        self.timeout = timeout

    # --------------------------------------------------------------- helpers
    def _frame(self, data: bytes) -> "can.Message":
        d = bytearray(data)
        if self.padding is not None:
            d += bytes([self.padding]) * (8 - len(d))
        return can.Message(arbitration_id=self.tx_id, data=bytes(d), is_extended_id=self.ext)

    def _recv_raw(self, deadline: float):
        while time.monotonic() < deadline:
            msg = self.bus.recv(timeout=max(0.0, deadline - time.monotonic()))
            if msg is not None and msg.arbitration_id == self.rx_id:
                return bytes(msg.data)
        return None

    # ----------------------------------------------------------------- send
    def send(self, payload: bytes) -> None:
        if len(payload) <= 7:
            self.bus.send(self._frame(bytes([N_PCI_SF << 4 | len(payload)]) + payload))
            return
        if len(payload) > 0xFFF:
            raise IsoTpError("payload too long for single-frame length encoding")
        first = bytes([N_PCI_FF << 4 | (len(payload) >> 8), len(payload) & 0xFF]) + payload[:6]
        self.bus.send(self._frame(first))
        fc = self._wait_fc()
        bs, stmin = fc
        idx, sn, sent_in_block = 6, 1, 0
        while idx < len(payload):
            chunk = payload[idx:idx + 7]
            self.bus.send(self._frame(bytes([N_PCI_CF << 4 | (sn & 0xF)]) + chunk))
            idx += 7
            sn += 1
            sent_in_block += 1
            if stmin:
                time.sleep(stmin)
            if bs and sent_in_block == bs and idx < len(payload):
                bs, stmin = self._wait_fc()
                sent_in_block = 0

    def _wait_fc(self) -> tuple[int, float]:
        deadline = time.monotonic() + self.timeout
        while True:
            data = self._recv_raw(deadline)
            if data is None:
                raise IsoTpError("timeout waiting for flow control")
            if (data[0] >> 4) != N_PCI_FC:
                continue
            fs = data[0] & 0xF
            if fs == 1:  # WAIT
                deadline = time.monotonic() + self.timeout
                continue
            if fs == 2:  # OVERFLOW
                raise IsoTpError("receiver reported overflow")
            bs = data[1]
            raw = data[2]
            stmin = raw / 1000.0 if raw <= 0x7F else (raw - 0xF0) / 1e6 if 0xF1 <= raw <= 0xF9 else 0.0
            return bs, stmin

    # -------------------------------------------------------------- receive
    def recv(self, timeout: float | None = None) -> bytes:
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        data = self._recv_raw(deadline)
        if data is None:
            raise IsoTpError("timeout waiting for response")
        pci = data[0] >> 4
        if pci == N_PCI_SF:
            n = data[0] & 0xF
            return data[1:1 + n]
        if pci != N_PCI_FF:
            raise IsoTpError(f"unexpected PCI 0x{pci:X} starting a response")
        total = ((data[0] & 0xF) << 8) | data[1]
        buf = bytearray(data[2:8])
        # send flow control: clear-to-send
        self.bus.send(self._frame(bytes([N_PCI_FC << 4 | 0, self.blocksize,
                                          int(self.stmin * 1000) & 0x7F])))
        sn = 1
        while len(buf) < total:
            d = self._recv_raw(deadline)
            if d is None:
                raise IsoTpError("timeout waiting for consecutive frame")
            if (d[0] >> 4) != N_PCI_CF:
                continue
            if (d[0] & 0xF) != (sn & 0xF):
                raise IsoTpError(f"consecutive-frame sequence error (want {sn & 0xF}, got {d[0] & 0xF})")
            buf += d[1:8]
            sn += 1
        return bytes(buf[:total])


class IsoTpServer:
    """Transport side used by EcuSim: waits for a request on rx_id, replies on tx_id."""

    def __init__(self, bus, rx_id: int, tx_id: int, extended_id: bool | None = None, padding: int | None = 0x00):
        # mirror of IsoTp with swapped ids
        self.tp = IsoTp(bus, tx_id=tx_id, rx_id=rx_id, extended_id=extended_id, padding=padding)

    def recv(self, timeout: float | None = None) -> bytes:
        return self.tp.recv(timeout=timeout)

    def send(self, payload: bytes) -> None:
        self.tp.send(payload)
