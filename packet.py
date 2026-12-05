"""Packet format: 20-byte header (!BBHIIHHI) + up to 1024 bytes of payload."""

import struct
import zlib
from dataclasses import dataclass

START = 1
START_ACK = 2
DATA = 3
ACK = 4
FIN = 5
FIN_ACK = 6
ERROR = 7

TYPE_NAMES = {
    START: "START",
    START_ACK: "START_ACK",
    DATA: "DATA",
    ACK: "ACK",
    FIN: "FIN",
    FIN_ACK: "FIN_ACK",
    ERROR: "ERROR",
}

FLAG_LAST = 0x01

HEADER_FMT = "!BBHIIHHI"
HEADER_SIZE = struct.calcsize(HEADER_FMT)
MAX_PAYLOAD = 1024
CRC_OFFSET = 16

MODE_STOP_AND_WAIT = 0
MODE_GO_BACK_N = 1

VERIFIED = 0
INTEGRITY_FAIL = 1

START_FMT = "!BHQ32s"
START_FIXED_SIZE = struct.calcsize(START_FMT)
MAX_FILENAME = MAX_PAYLOAD - START_FIXED_SIZE


class CorruptPacket(Exception):
    pass


@dataclass
class Packet:
    type: int
    flags: int = 0
    tid: int = 0
    seq: int = 0
    ack: int = 0
    window: int = 0
    payload: bytes = b""

    @property
    def is_last(self):
        return bool(self.flags & FLAG_LAST)

    def __str__(self):
        name = TYPE_NAMES.get(self.type, f"TYPE{self.type}")
        text = f"{name} tid={self.tid}"
        if self.type == DATA:
            text += f" seq={self.seq} len={len(self.payload)}"
            if self.is_last:
                text += " last"
        elif self.type == ACK:
            text += f" ack={self.ack} win={self.window}"
        return text


def _check_range(name, value, bits):
    if not 0 <= value < (1 << bits):
        raise ValueError(f"{name}={value} does not fit in {bits} bits")


def encode(pkt):
    if pkt.type not in TYPE_NAMES:
        raise ValueError(f"unknown packet type {pkt.type}")
    if len(pkt.payload) > MAX_PAYLOAD:
        raise ValueError(f"payload is {len(pkt.payload)} bytes, max {MAX_PAYLOAD}")
    _check_range("flags", pkt.flags, 8)
    _check_range("tid", pkt.tid, 16)
    _check_range("seq", pkt.seq, 32)
    _check_range("ack", pkt.ack, 32)
    _check_range("window", pkt.window, 16)

    fields = (pkt.type, pkt.flags, pkt.tid, pkt.seq, pkt.ack, pkt.window,
              len(pkt.payload))
    header = struct.pack(HEADER_FMT, *fields, 0)
    crc = zlib.crc32(header + pkt.payload)
    return struct.pack(HEADER_FMT, *fields, crc) + pkt.payload


def decode(data):
    if len(data) < HEADER_SIZE:
        raise CorruptPacket(f"only {len(data)} bytes, header needs {HEADER_SIZE}")

    ptype, flags, tid, seq, ack, window, length, crc = struct.unpack_from(HEADER_FMT, data)
    payload = bytes(data[HEADER_SIZE:])

    if length != len(payload):
        raise CorruptPacket(f"length field says {length}, got {len(payload)} payload bytes")

    zeroed = bytes(data[:CRC_OFFSET]) + b"\x00\x00\x00\x00" + payload
    if zlib.crc32(zeroed) != crc:
        raise CorruptPacket("CRC32 mismatch")

    if ptype not in TYPE_NAMES:
        raise CorruptPacket(f"unknown packet type {ptype}")

    return Packet(ptype, flags, tid, seq, ack, window, payload)


def make_data(tid, seq, chunk, last=False):
    return Packet(DATA, FLAG_LAST if last else 0, tid, seq, 0, 0, chunk)


def make_ack(tid, ack, window=0):
    return Packet(ACK, 0, tid, 0, ack, window)


@dataclass
class StartInfo:
    mode: int
    window: int
    file_size: int
    sha256: bytes
    filename: str


def encode_start(info):
    if info.mode not in (MODE_STOP_AND_WAIT, MODE_GO_BACK_N):
        raise ValueError(f"unknown mode {info.mode}")
    if len(info.sha256) != 32:
        raise ValueError("sha256 must be 32 bytes")
    name = info.filename.encode("utf-8")
    if not name:
        raise ValueError("file name is empty")
    if len(name) > MAX_FILENAME:
        raise ValueError(f"file name is {len(name)} bytes, max {MAX_FILENAME}")
    _check_range("window", info.window, 16)
    _check_range("file_size", info.file_size, 64)
    return struct.pack(START_FMT, info.mode, info.window, info.file_size, info.sha256) + name


def decode_start(payload):
    if len(payload) <= START_FIXED_SIZE:
        raise CorruptPacket("START payload too short")
    mode, window, file_size, sha = struct.unpack_from(START_FMT, payload)
    if mode not in (MODE_STOP_AND_WAIT, MODE_GO_BACK_N):
        raise CorruptPacket(f"START has unknown mode {mode}")
    try:
        name = payload[START_FIXED_SIZE:].decode("utf-8")
    except UnicodeDecodeError:
        raise CorruptPacket("START file name is not valid UTF-8")
    return StartInfo(mode, window, file_size, sha, name)


def encode_fin_ack_status(status):
    if status not in (VERIFIED, INTEGRITY_FAIL):
        raise ValueError(f"unknown FIN_ACK status {status}")
    return bytes([status])


def decode_fin_ack_status(payload):
    if len(payload) != 1 or payload[0] not in (VERIFIED, INTEGRITY_FAIL):
        raise CorruptPacket("bad FIN_ACK payload")
    return payload[0]
