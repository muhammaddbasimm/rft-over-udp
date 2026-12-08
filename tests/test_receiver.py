import hashlib
import os
import shutil
import tempfile
import unittest

import packet as p
from receiver import Receiver, safe_filename

TID = 0x4242
ADDR = ("127.0.0.1", 5555)


def chunks(data):
    return [data[i:i + p.MAX_PAYLOAD] for i in range(0, len(data), p.MAX_PAYLOAD)]


class ReceiverTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def make(self, data, name="file.bin", window=16, sha=None):
        info = p.StartInfo(p.MODE_GO_BACK_N, window, len(data),
                           sha or hashlib.sha256(data).digest(), name)
        rx = Receiver(ADDR, TID, info, self.dir)
        self.addCleanup(rx.close)
        return rx

    def data_pkt(self, seq, chunk, last=False):
        return p.make_data(TID, seq, chunk, last)


class TestReceiverBasics(ReceiverTestCase):
    def test_start_gets_start_ack(self):
        rx = self.make(b"x")
        out = rx.on_packet(p.Packet(p.START, tid=TID))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].type, p.START_ACK)
        self.assertEqual(out[0].tid, TID)

    def test_in_order_data_is_written_and_acked(self):
        data = os.urandom(5000)
        rx = self.make(data)
        parts = chunks(data)
        for seq, chunk in enumerate(parts):
            out = rx.on_packet(self.data_pkt(seq, chunk, seq == len(parts) - 1))
            self.assertEqual(out[0].type, p.ACK)
            self.assertEqual(out[0].ack, seq + 1)
            self.assertEqual(out[0].window, 16)
        rx.close()
        with open(rx.path, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(rx.expected, 5)

    def test_filename_cannot_escape_out_dir(self):
        self.assertEqual(safe_filename("../../etc/passwd"), "passwd")
        self.assertEqual(safe_filename("C:\\Windows\\evil.dll"), "evil.dll")
        self.assertEqual(safe_filename(".."), "unnamed")
        rx = self.make(b"abc", name="../outside.bin")
        self.assertEqual(os.path.dirname(rx.path), self.dir)

    def test_other_tid_is_ignored(self):
        rx = self.make(b"abc")
        self.assertEqual(rx.on_packet(p.make_data(TID + 1, 0, b"abc")), [])
        self.assertEqual(rx.expected, 0)


if __name__ == "__main__":
    unittest.main()
