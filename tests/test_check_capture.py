import csv
import os
import shutil
import struct
import sys
import tempfile
import unittest

import packet as p

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "experiments"))
import check_capture as cc  # noqa: E402

CLIENT = (bytes([10, 200, 1, 1]), 40000)
SERVER = (bytes([10, 200, 1, 2]), 9000)


def frame(payload, src, dst):
    udp = struct.pack("!HHHH", src[1], dst[1], 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                     src[0], dst[0])
    eth = b"\x02" * 6 + b"\x04" * 6 + b"\x08\x00"
    return eth + ip + udp


def write_pcap(path, packets):
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
        for i, (raw, to_server) in enumerate(packets):
            src, dst = (CLIENT, SERVER) if to_server else (SERVER, CLIENT)
            fr = frame(raw, src, dst)
            f.write(struct.pack("<IIII", 1000 + i // 10, (i % 10) * 100000, len(fr), len(fr)))
            f.write(fr)


class TestCheckCapture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.pcap = os.path.join(self.dir, "run.pcap")
        tid = 77
        info = p.StartInfo(p.MODE_GO_BACK_N, 4, 3000, bytes(32), "f.bin")
        pkts = [
            (p.encode(p.Packet(p.START, tid=tid, payload=p.encode_start(info))), True),
            (p.encode(p.Packet(p.START_ACK, tid=tid)), False),
            (p.encode(p.make_data(tid, 0, b"a" * 1024)), True),
            (p.encode(p.make_data(tid, 1, b"b" * 1024)), True),
            (p.encode(p.make_ack(tid, 1, 4)), False),
            (p.encode(p.make_data(tid, 1, b"b" * 1024)), True),
            (p.encode(p.make_data(tid, 2, b"c" * 952, last=True)), True),
            (p.encode(p.make_ack(tid, 3, 4)), False),
            (b"\x03" + b"\x00" * 25, True),
            (p.encode(p.Packet(p.FIN, tid=tid)), True),
            (p.encode(p.Packet(p.FIN_ACK, tid=tid,
                               payload=p.encode_fin_ack_status(p.VERIFIED))), False),
        ]
        write_pcap(self.pcap, pkts)

    def test_summary_counts(self):
        s = cc.summarise(cc.analyse(self.pcap, 9000))
        self.assertEqual(s["data_frames"], 4)
        self.assertEqual(s["distinct_seq"], 3)
        self.assertEqual(s["data_repeats"], 1)
        self.assertEqual(s["corrupt"], 1)
        self.assertEqual(s["by_type"][("ACK", "s->c")], 2)

    def test_layout_shows_offsets(self):
        text = cc.layout(cc.analyse(self.pcap, 9000))
        self.assertIn("offset  1  flags   01           = 1", text)
        self.assertIn("offset  4  seq     00 00 00 02  = 2", text)
        self.assertIn("offset  8  ack     00 00 00 03  = 3", text)
        self.assertIn("offset 14  length  03 b8        = 952", text)

    def test_compare_with_client_csv(self):
        path = os.path.join(self.dir, "client.csv")
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["file", "mode", "window", "packets",
                                              "packets_sent", "retransmissions"])
            w.writeheader()
            w.writerow({"file": "f.bin", "mode": "gbn", "window": 4, "packets": 3,
                        "packets_sent": 4, "retransmissions": 1})
        lines = cc.compare(cc.summarise(cc.analyse(self.pcap, 9000)), path)
        self.assertEqual(sum("match" in line for line in lines), 3)

    def test_seq_out_and_main(self):
        out = os.path.join(self.dir, "seq.csv")
        with open(os.devnull, "w") as null:
            old, sys.stdout = sys.stdout, null
            try:
                code = cc.main([self.pcap, "--layout", "--seq-out", out])
            finally:
                sys.stdout = old
        self.assertEqual(code, 0)
        with open(out) as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 6)

    def test_pcapng_is_rejected_clearly(self):
        path = os.path.join(self.dir, "x.pcapng")
        with open(path, "wb") as f:
            f.write(b"\x0a\x0d\x0d\x0a" + b"\x00" * 30)
        with self.assertRaisesRegex(ValueError, "pcapng"):
            list(cc.read_pcap(path))


if __name__ == "__main__":
    unittest.main()
