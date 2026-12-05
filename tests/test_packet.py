import hashlib
import struct
import unittest

import packet as p


class TestHeader(unittest.TestCase):
    def test_header_is_20_bytes(self):
        self.assertEqual(p.HEADER_SIZE, 20)

    def test_every_type_round_trips(self):
        for ptype in p.TYPE_NAMES:
            pkt = p.Packet(ptype, flags=1, tid=0xBEEF, seq=123456, ack=654321,
                           window=16, payload=b"hello")
            self.assertEqual(p.decode(p.encode(pkt)), pkt)

    def test_empty_and_full_payload(self):
        for size in (0, 1, p.MAX_PAYLOAD):
            pkt = p.make_data(7, 3, bytes(range(256)) * 4 if size == p.MAX_PAYLOAD else b"x" * size)
            out = p.decode(p.encode(pkt))
            self.assertEqual(out.payload, pkt.payload)
            self.assertEqual(len(p.encode(pkt)), p.HEADER_SIZE + size)

    def test_max_field_values(self):
        pkt = p.Packet(p.DATA, 0xFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFF, b"")
        self.assertEqual(p.decode(p.encode(pkt)), pkt)

    def test_fields_at_documented_offsets(self):
        raw = p.encode(p.Packet(p.ACK, 0x01, 0x1234, 0x01020304, 0x0A0B0C0D, 0x0010, b"ab"))
        self.assertEqual(raw[0], p.ACK)
        self.assertEqual(raw[1], 0x01)
        self.assertEqual(raw[2:4], b"\x12\x34")
        self.assertEqual(raw[4:8], b"\x01\x02\x03\x04")
        self.assertEqual(raw[8:12], b"\x0a\x0b\x0c\x0d")
        self.assertEqual(raw[12:14], b"\x00\x10")
        self.assertEqual(raw[14:16], b"\x00\x02")
        self.assertEqual(raw[20:], b"ab")

    def test_last_flag(self):
        self.assertTrue(p.make_data(1, 9, b"end", last=True).is_last)
        self.assertFalse(p.make_data(1, 9, b"mid").is_last)


class TestCorruption(unittest.TestCase):
    def setUp(self):
        self.raw = p.encode(p.make_data(42, 5, b"some file bytes" * 10))

    def test_every_single_bit_flip_is_caught(self):
        for i in range(len(self.raw)):
            for bit in range(8):
                bad = bytearray(self.raw)
                bad[i] ^= 1 << bit
                with self.assertRaises(p.CorruptPacket):
                    p.decode(bytes(bad))

    def test_too_short(self):
        for n in (0, 1, 19):
            with self.assertRaises(p.CorruptPacket):
                p.decode(self.raw[:n])

    def test_truncated_payload(self):
        with self.assertRaises(p.CorruptPacket):
            p.decode(self.raw[:-1])

    def test_extra_bytes(self):
        with self.assertRaises(p.CorruptPacket):
            p.decode(self.raw + b"\x00")

    def test_unknown_type_with_valid_crc(self):
        fields = (99, 0, 1, 0, 0, 0, 0)
        crc = __import__("zlib").crc32(struct.pack(p.HEADER_FMT, *fields, 0))
        raw = struct.pack(p.HEADER_FMT, *fields, crc)
        with self.assertRaises(p.CorruptPacket):
            p.decode(raw)


class TestEncodeRejects(unittest.TestCase):
    def test_payload_too_big(self):
        with self.assertRaises(ValueError):
            p.encode(p.make_data(1, 0, b"x" * (p.MAX_PAYLOAD + 1)))

    def test_field_out_of_range(self):
        with self.assertRaises(ValueError):
            p.encode(p.Packet(p.DATA, tid=0x10000))
        with self.assertRaises(ValueError):
            p.encode(p.Packet(p.DATA, seq=-1))

    def test_unknown_type(self):
        with self.assertRaises(ValueError):
            p.encode(p.Packet(0))


class TestStart(unittest.TestCase):
    def test_round_trip(self):
        info = p.StartInfo(p.MODE_GO_BACK_N, 16, 10 * 1024 * 1024,
                           hashlib.sha256(b"data").digest(), "report final.pdf")
        pkt = p.Packet(p.START, tid=5, payload=p.encode_start(info))
        out = p.decode(p.encode(pkt))
        self.assertEqual(p.decode_start(out.payload), info)

    def test_unicode_name(self):
        info = p.StartInfo(p.MODE_STOP_AND_WAIT, 1, 1, bytes(32), "tasveer.jpg")
        self.assertEqual(p.decode_start(p.encode_start(info)), info)

    def test_longest_name_fits_in_one_packet(self):
        info = p.StartInfo(p.MODE_GO_BACK_N, 64, 5, bytes(32), "a" * p.MAX_FILENAME)
        payload = p.encode_start(info)
        self.assertEqual(len(payload), p.MAX_PAYLOAD)
        with self.assertRaises(ValueError):
            p.encode_start(p.StartInfo(1, 64, 5, bytes(32), "a" * (p.MAX_FILENAME + 1)))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            p.encode_start(p.StartInfo(1, 16, 5, b"short", "f"))
        with self.assertRaises(ValueError):
            p.encode_start(p.StartInfo(1, 16, 5, bytes(32), ""))
        with self.assertRaises(ValueError):
            p.encode_start(p.StartInfo(9, 16, 5, bytes(32), "f"))
        with self.assertRaises(p.CorruptPacket):
            p.decode_start(b"\x01" * 10)


class TestFinAck(unittest.TestCase):
    def test_round_trip(self):
        for status in (p.VERIFIED, p.INTEGRITY_FAIL):
            self.assertEqual(p.decode_fin_ack_status(p.encode_fin_ack_status(status)), status)

    def test_bad(self):
        with self.assertRaises(p.CorruptPacket):
            p.decode_fin_ack_status(b"")
        with self.assertRaises(p.CorruptPacket):
            p.decode_fin_ack_status(b"\x05")


if __name__ == "__main__":
    unittest.main()
