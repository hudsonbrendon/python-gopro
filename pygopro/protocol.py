"""Wire helpers: BLE packet framing, TLV payloads and a tiny protobuf codec.

ponytail: hand-written protobuf (varint + length-delimited only) instead of depending on the
generated Open GoPro bindings; the messages we use only carry those two wire types.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

# --- framing ---------------------------------------------------------------------------------------

CONTINUATION = 0x80


def frame_header(length: int) -> bytes:
    """Header for a message of ``length`` payload bytes (general 5-bit / extended 13 / 16 bit)."""
    if length < 0x20:
        return bytes([length])
    if length < 0x2000:
        return bytes([0x20 | (length >> 8), length & 0xFF])
    if length < 0x10000:
        return bytes([0x40, length >> 8, length & 0xFF])
    raise ValueError("message too long")


def fragment(payload: bytes, packet_size: int = 20) -> list[bytes]:
    """Split a message into BLE packets.

    The MAX2 rejects continuation packets written with response (GATT 0xD1), so callers should
    pass the negotiated ``mtu - 3`` as ``packet_size`` and normally get a single packet.
    """
    msg = frame_header(len(payload)) + payload
    if len(msg) <= packet_size:
        return [msg]
    packets = [msg[:packet_size]]
    rest = msg[packet_size:]
    step = packet_size - 1
    while rest:
        packets.append(bytes([CONTINUATION]) + rest[:step])
        rest = rest[step:]
    return packets


@dataclass
class Reassembler:
    """Rebuilds notification messages from packets."""

    _buf: bytearray = field(default_factory=bytearray)
    _need: int = 0

    def feed(self, packet: bytes | bytearray) -> bytes | None:
        """Feed one notification; returns a complete message or None."""
        if not packet:
            return None
        head = packet[0]
        if head & CONTINUATION:
            self._buf += packet[1:]
        else:
            kind = (head >> 5) & 0x3
            if kind == 0:
                self._need, self._buf = head & 0x1F, bytearray(packet[1:])
            elif kind == 1:
                self._need, self._buf = ((head & 0x1F) << 8) | packet[1], bytearray(packet[2:])
            else:
                self._need, self._buf = (packet[1] << 8) | packet[2], bytearray(packet[3:])
        if len(self._buf) >= self._need:
            done, self._buf, self._need = bytes(self._buf[: self._need]), bytearray(), 0
            return done
        return None


# --- TLV -------------------------------------------------------------------------------------------


def tlv_command(command_id: int, *params: bytes) -> bytes:
    """``[id][len][value]...`` body used by command/setting/query characteristics."""
    out = bytes([command_id])
    for p in params:
        out += bytes([len(p)]) + p
    return out


def parse_tlv(data: bytes) -> list[bytes]:
    """Length-prefixed values (hardware info, AP lists...)."""
    out: list[bytes] = []
    i = 0
    while i < len(data):
        n = data[i]
        out.append(data[i + 1 : i + 1 + n])
        i += 1 + n
    return out


def parse_id_values(data: bytes) -> dict[int, bytes]:
    """``[id][len][value]...`` (status / setting query responses)."""
    out: dict[int, bytes] = {}
    i = 0
    while i + 1 < len(data):
        ident, n = data[i], data[i + 1]
        out[ident] = data[i + 2 : i + 2 + n]
        i += 2 + n
    return out


def as_int(value: bytes) -> int:
    return int.from_bytes(value, "big") if value else 0


# --- protobuf --------------------------------------------------------------------------------------


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def pb_encode(fields: Iterable[tuple[int, int | bool | str | bytes]]) -> bytes:
    """Encode (field_number, value) pairs; ints/bools as varint, str/bytes length-delimited."""
    out = bytearray()
    for number, value in fields:
        if isinstance(value, (str, bytes, bytearray)):
            raw = value.encode() if isinstance(value, str) else bytes(value)
            out += _varint(number << 3 | 2) + _varint(len(raw)) + raw
        else:
            out += _varint(number << 3) + _varint(int(value))
    return bytes(out)


def _read_varint(data: bytes, i: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        b = data[i]
        i += 1
        value |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            return value, i


def pb_decode(data: bytes) -> dict[int, list[int | bytes]]:
    """Decode into {field: [values...]} (repeated-safe). Fixed32/64 are skipped."""
    out: dict[int, list[int | bytes]] = {}
    i = 0
    while i < len(data):
        key, i = _read_varint(data, i)
        number, wire = key >> 3, key & 7
        value: int | bytes
        if wire == 0:
            value, i = _read_varint(data, i)
        elif wire == 2:
            n, i = _read_varint(data, i)
            value = data[i : i + n]
            i += n
        elif wire == 1:
            value, i = int.from_bytes(data[i : i + 8], "little"), i + 8
        elif wire == 5:
            value, i = int.from_bytes(data[i : i + 4], "little"), i + 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        out.setdefault(number, []).append(value)
    return out


def pb_first(msg: dict[int, list[int | bytes]], number: int, default=None):
    vals = msg.get(number)
    return vals[0] if vals else default


def pb_str(msg: dict[int, list[int | bytes]], number: int, default: str = "") -> str:
    v = pb_first(msg, number)
    return v.decode(errors="replace") if isinstance(v, bytes) else default


def iter_packets(packets: Iterable[bytes]) -> Iterator[bytes]:
    """Convenience for tests: reassemble a sequence of packets into messages."""
    r = Reassembler()
    for p in packets:
        m = r.feed(p)
        if m is not None:
            yield m
