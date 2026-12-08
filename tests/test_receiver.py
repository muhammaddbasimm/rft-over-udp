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


class TestReceiverReliability(ReceiverTestCase):
    def feed(self, rx, data, order):
        parts = chunks(data)
        acks = []
        for seq in order:
            out = rx.on_packet(self.data_pkt(seq, parts[seq], seq == len(parts) - 1))
            acks.append(out[0].ack)
        return acks

    def fin(self, rx):
        out = rx.on_packet(p.Packet(p.FIN, tid=TID))
        self.assertEqual(out[0].type, p.FIN_ACK)
        return p.decode_fin_ack_status(out[0].payload)

    def test_duplicate_is_discarded_and_reacked(self):
        data = os.urandom(3 * 1024)
        rx = self.make(data)
        acks = self.feed(rx, data, [0, 0, 1, 1, 2])
        self.assertEqual(acks, [1, 1, 2, 2, 3])
        self.assertEqual(rx.duplicates, 2)
        self.assertEqual(rx.out_of_order, 0)
        self.assertEqual(self.fin(rx), p.VERIFIED)

    def test_out_of_order_is_discarded_and_last_ack_repeated(self):
        # Figure 3 in the report: DATA 2 lost, DATA 3 discarded, ACK 2 again.
        data = os.urandom(4 * 1024)
        rx = self.make(data)
        acks = self.feed(rx, data, [0, 1, 3, 2, 3])
        self.assertEqual(acks, [1, 2, 2, 3, 4])
        self.assertEqual(rx.out_of_order, 1)
        self.assertEqual(rx.discarded, 1)
        self.assertEqual(self.fin(rx), p.VERIFIED)

    def test_go_back_n_resend_after_loss(self):
        data = os.urandom(10 * 1024 + 7)
        rx = self.make(data)
        # 0..3 arrive, 4 lost, 5..7 discarded, timeout resends 4..7, then the rest.
        self.feed(rx, data, [0, 1, 2, 3, 5, 6, 7, 4, 5, 6, 7, 8, 9, 10])
        self.assertEqual(rx.out_of_order, 3)
        self.assertEqual(rx.bytes_written, len(data))
        self.assertEqual(self.fin(rx), p.VERIFIED)
        with open(rx.path, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_fin_with_wrong_hash_reports_integrity_failure(self):
        data = os.urandom(2000)
        rx = self.make(data, sha=b"\x00" * 32)
        self.feed(rx, data, [0, 1])
        self.assertEqual(self.fin(rx), p.INTEGRITY_FAIL)
        self.assertEqual(rx.summary()["status"], "integrity_fail")

    def test_fin_before_all_data_is_integrity_failure(self):
        data = os.urandom(3000)
        rx = self.make(data)
        self.feed(rx, data, [0])
        self.assertEqual(self.fin(rx), p.INTEGRITY_FAIL)

    def test_repeated_fin_gets_same_answer(self):
        data = os.urandom(1500)
        rx = self.make(data)
        self.feed(rx, data, [0, 1])
        self.assertEqual(self.fin(rx), p.VERIFIED)
        self.assertTrue(rx.finished)
        self.assertEqual(self.fin(rx), p.VERIFIED)
        self.assertEqual(rx.fin_repeats, 1)

    def test_data_after_fin_is_reacked_not_written(self):
        data = os.urandom(1024)
        rx = self.make(data)
        self.feed(rx, data, [0])
        self.fin(rx)
        acks = self.feed(rx, data, [0])
        self.assertEqual(acks, [1])
        self.assertEqual(rx.bytes_written, 1024)

    def test_repeated_start_resets_nothing(self):
        data = os.urandom(3 * 1024)
        rx = self.make(data)
        rx.on_packet(p.Packet(p.START, tid=TID))
        self.feed(rx, data, [0, 1])
        out = rx.on_packet(p.Packet(p.START, tid=TID))
        self.assertEqual(out[0].type, p.START_ACK)
        self.assertEqual(rx.expected, 2)
        self.assertEqual(rx.start_repeats, 1)

    def test_oversized_payload_is_not_written(self):
        rx = self.make(b"x" * 10)
        out = rx.on_packet(self.data_pkt(0, b"y" * 20, last=True))
        self.assertEqual(out[0].ack, 0)
        self.assertEqual(rx.bytes_written, 0)

    def test_crc_failures_are_counted(self):
        rx = self.make(b"abc")
        rx.count_crc_failure()
        rx.count_crc_failure()
        self.assertEqual(rx.summary()["crc_failures"], 2)


if __name__ == "__main__":
    unittest.main()
