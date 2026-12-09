import io
import os
import socket
import threading
import time
import unittest

import packet as p
import simnet
from sender import Sender, TransferAborted

TID = 0x1234


class StandInReceiver(threading.Thread):
    """Minimal Go-Back-N receiver used only to test the sender."""

    def __init__(self, loss=0.0, corrupt=0.0, seed=None):
        super().__init__(daemon=True)
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.bind(("127.0.0.1", 0))
        raw.settimeout(0.05)
        self.addr = raw.getsockname()
        self.sock = simnet.wrap(raw, loss=loss, corrupt=corrupt, seed=seed)
        self.out = io.BytesIO()
        self.expected = 0
        self.discarded = 0
        self.stop = threading.Event()

    def run(self):
        while not self.stop.is_set():
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            try:
                pkt = p.decode(data)
            except p.CorruptPacket:
                continue
            if pkt.type != p.DATA:
                continue
            if pkt.seq == self.expected:
                self.out.write(pkt.payload)
                self.expected += 1
            else:
                self.discarded += 1
            self.sock.sendto(p.encode(p.make_ack(TID, self.expected)), addr)

    def close(self):
        self.stop.set()
        self.join()
        self.sock.close()


def dead_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    addr = s.getsockname()
    s.close()
    return addr


def make_sender_socket(loss=0.0, corrupt=0.0, seed=None):
    raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    raw.bind(("127.0.0.1", 0))
    return simnet.wrap(raw, loss=loss, corrupt=corrupt, seed=seed)


class TestSender(unittest.TestCase):
    def transfer(self, data, window, loss=0.0, corrupt=0.0, rto=0.05):
        rx = StandInReceiver(loss=loss, corrupt=corrupt, seed=11)
        rx.start()
        self.addCleanup(rx.close)
        sock = make_sender_socket(loss=loss, corrupt=corrupt, seed=22)
        self.addCleanup(sock.close)
        s = Sender(sock, rx.addr, TID, io.BytesIO(data), len(data), window, rto)
        s.run()
        time.sleep(0.05)
        self.assertEqual(rx.out.getvalue(), data)
        return s, rx

    def test_no_loss_go_back_n(self):
        data = os.urandom(200 * 1024)
        s, _ = self.transfer(data, window=16)
        self.assertEqual(s.retransmissions, 0)
        self.assertEqual(s.max_in_flight, 16)

    def test_stop_and_wait_keeps_one_outstanding(self):
        data = os.urandom(100 * 1024)
        s, _ = self.transfer(data, window=1, loss=0.1)
        self.assertEqual(s.max_in_flight, 1)
        self.assertGreater(s.retransmissions, 0)

    def test_go_back_n_with_loss(self):
        data = os.urandom(300 * 1024)
        s, rx = self.transfer(data, window=16, loss=0.1)
        self.assertLessEqual(s.max_in_flight, 16)
        self.assertGreater(s.timeouts, 0)
        self.assertGreater(rx.discarded, 0)

    def test_corruption_both_ways(self):
        data = os.urandom(100 * 1024)
        s, _ = self.transfer(data, window=8, corrupt=0.05)
        self.assertGreater(s.retransmissions, 0)

    def test_sizes_around_packet_boundary(self):
        for size in (1, 1023, 1024, 1025, 4096):
            with self.subTest(size=size):
                data = os.urandom(size)
                s, _ = self.transfer(data, window=4)
                self.assertEqual(s.total, (size + 1023) // 1024)

    def test_last_flag_only_on_final_packet(self):
        sent = []

        class Recorder:
            def sendto(self, raw, addr):
                sent.append(p.decode(raw))

            def settimeout(self, t):
                pass

            def recvfrom(self, n):
                last = sent[-1]
                return p.encode(p.make_ack(TID, last.seq + 1)), ("127.0.0.1", 9)

        data = os.urandom(3000)
        Sender(Recorder(), ("127.0.0.1", 9), TID, io.BytesIO(data), len(data), 1, 0.1).run()
        self.assertEqual([pkt.is_last for pkt in sent], [False, False, True])

    def test_aborts_after_consecutive_timeouts(self):
        dead = dead_address()
        sock = make_sender_socket()
        self.addCleanup(sock.close)
        s = Sender(sock, dead, TID, io.BytesIO(b"x" * 5000), 5000, 4, rto=0.05,
                   max_timeouts=20)
        start = time.monotonic()
        with self.assertRaises(TransferAborted):
            s.run()
        self.assertEqual(s.timeouts, 20)
        self.assertLess(time.monotonic() - start, 3)

    def test_aborts_on_silence_limit(self):
        dead = dead_address()
        sock = make_sender_socket()
        self.addCleanup(sock.close)
        s = Sender(sock, dead, TID, io.BytesIO(b"x" * 5000), 5000, 4, rto=0.3,
                   max_timeouts=1000, max_silence=1.0)
        start = time.monotonic()
        with self.assertRaises(TransferAborted):
            s.run()
        self.assertLess(time.monotonic() - start, 2)

    def test_ignores_acks_from_other_transfers(self):
        class Noisy:
            def __init__(self):
                self.calls = 0

            def sendto(self, raw, addr):
                pass

            def settimeout(self, t):
                pass

            def recvfrom(self, n):
                self.calls += 1
                if self.calls % 2:
                    return p.encode(p.make_ack(TID + 1, 99)), ("127.0.0.1", 9)
                return p.encode(p.make_ack(TID, 1)), ("127.0.0.1", 9)

        s = Sender(Noisy(), ("127.0.0.1", 9), TID, io.BytesIO(b"abc"), 3, 1, 0.1)
        s.run()
        self.assertEqual(s.base, 1)

    def test_error_from_server_aborts_at_once(self):
        class Erroring:
            def sendto(self, raw, addr):
                pass

            def settimeout(self, t):
                pass

            def recvfrom(self, n):
                return p.encode(p.Packet(p.ERROR, tid=TID)), ("127.0.0.1", 9)

        s = Sender(Erroring(), ("127.0.0.1", 9), TID, io.BytesIO(b"x" * 5000), 5000, 4, 0.3)
        start = time.monotonic()
        with self.assertRaises(TransferAborted):
            s.run()
        self.assertLess(time.monotonic() - start, 0.1)
        self.assertEqual(s.timeouts, 0)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            Sender(None, None, TID, io.BytesIO(b"x"), 1, 0, 0.3)
        with self.assertRaises(ValueError):
            Sender(None, None, TID, io.BytesIO(b"x"), 1, 65, 0.3)
        with self.assertRaises(ValueError):
            Sender(None, None, TID, io.BytesIO(b""), 0, 4, 0.3)


if __name__ == "__main__":
    unittest.main()
