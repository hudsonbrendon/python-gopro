from pygopro.protocol import (
    Reassembler,
    fragment,
    frame_header,
    iter_packets,
    parse_id_values,
    parse_tlv,
    pb_decode,
    pb_encode,
    pb_str,
)


def test_headers():
    assert frame_header(3) == b"\x03"
    assert frame_header(31) == b"\x1f"
    assert frame_header(32) == b"\x20\x20"
    assert frame_header(0x1FFF) == b"\x3f\xff"
    assert frame_header(0x2000) == b"\x40\x20\x00"


def test_fragment_single_packet_when_it_fits():
    payload = bytes(range(29))
    assert fragment(payload, 512) == [b"\x1d" + payload]


def test_fragment_and_reassemble_roundtrip():
    payload = bytes(range(200))
    packets = fragment(payload, 20)
    assert all(len(p) <= 20 for p in packets)
    assert all(p[0] == 0x80 for p in packets[1:])
    assert list(iter_packets(packets)) == [payload]


def test_reassembler_general_header():
    r = Reassembler()
    assert r.feed(bytes([0x03, 0x3C, 0x00, 0x01])) == b"\x3c\x00\x01"


def test_protobuf_roundtrip():
    raw = pb_encode([(1, "CASA_396_5G"), (2, "s3cret"), (3, 300), (4, True)])
    msg = pb_decode(raw)
    assert pb_str(msg, 1) == "CASA_396_5G"
    assert pb_str(msg, 2) == "s3cret"
    assert msg[3] == [300]
    assert msg[4] == [1]


def test_cohn_status_message():
    # NotifyCOHNStatus captured from a MAX2 (password replaced)
    raw = pb_encode([(1, 1), (2, 27), (3, "gopro"), (4, "x"), (5, "192.168.31.101"), (6, 1), (7, "Home"), (8, "0457479ab60a")])
    m = pb_decode(raw)
    assert m[2] == [27]
    assert pb_str(m, 5) == "192.168.31.101"


def test_tlv_parsers():
    # Get Hardware Info answer body: model(4 bytes), name, ...
    body = b"\x04\x00\x00\x00\x40\x04MAX2"
    vals = parse_tlv(body)
    assert int.from_bytes(vals[0], "big") == 64
    assert vals[1] == b"MAX2"
    assert parse_id_values(bytes([70, 1, 89, 54, 4, 0x03, 0xCB, 0x34, 0x33])) == {70: b"\x59", 54: b"\x03\xcb\x34\x33"}
