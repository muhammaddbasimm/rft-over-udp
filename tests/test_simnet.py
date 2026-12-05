import socket
import unittest

import packet as p
import simnet


def udp_pair():
    a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    a.bind(("127.0.0.1", 0))
    b.bind(("127.0.0.1", 0))
    b.settimeout(0.2)
    return a, b


class TestSimnet(unittest.TestCase):
    def test_no_impairment_returns_plain_socket(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.assertIs(simnet.wrap(s), s)
        s.close()

    def test_loss_rate_roughly_right(self):
        a, b = udp_pair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        b.settimeout(0.05)
        lossy = simnet.wrap(a, loss=0.3, seed=1)
        n = 1000
        received = 0
        for _ in range(n):
            lossy.sendto(b"x", b.getsockname())
            try:
                b.recvfrom(100)
                received += 1
            except socket.timeout:
                pass
        self.assertEqual(received + lossy.dropped, n)
        self.assertTrue(0.25 < lossy.dropped / n < 0.35, lossy.dropped)

    def test_corruption_is_caught_by_crc(self):
        a, b = udp_pair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        bad = simnet.wrap(a, corrupt=0.99, seed=2)
        raw = p.encode(p.make_data(1, 0, b"payload" * 20))
        caught = 0
        for _ in range(50):
            bad.sendto(raw, b.getsockname())
            data, _ = b.recvfrom(2000)
            if data != raw:
                with self.assertRaises(p.CorruptPacket):
                    p.decode(data)
                caught += 1
        self.assertEqual(caught, bad.corrupted)

    def test_passes_other_calls_through(self):
        a, b = udp_pair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        w = simnet.wrap(a, loss=0.1)
        self.assertEqual(w.getsockname(), a.getsockname())
        self.assertEqual(w.fileno(), a.fileno())


if __name__ == "__main__":
    unittest.main()
