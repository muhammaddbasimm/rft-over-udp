import hashlib
import os
import shutil
import socket
import tempfile
import threading
import unittest

import packet as p
from server import Server


class ServerThread:
    """Runs a Server on a free localhost port in a background thread."""

    def __init__(self, out_dir, **kw):
        self.server = Server("127.0.0.1", 0, out_dir, **kw)
        self.addr = self.server.addr
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll": 0.05}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.stop()
        self.thread.join(2)
        self.server.close()


class Client:
    def __init__(self, server_addr, tid):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(1.0)
        self.server = server_addr
        self.tid = tid

    def send(self, pkt):
        self.sock.sendto(p.encode(pkt), self.server)

    def send_raw(self, raw):
        self.sock.sendto(raw, self.server)

    def recv(self):
        data, _ = self.sock.recvfrom(2048)
        return p.decode(data)

    def call(self, pkt):
        self.send(pkt)
        return self.recv()

    def start(self, data, name, window=16):
        info = p.StartInfo(p.MODE_GO_BACK_N, window, len(data),
                           hashlib.sha256(data).digest(), name)
        return self.call(p.Packet(p.START, tid=self.tid, payload=p.encode_start(info)))

    def data(self, seq, chunk, last=False):
        return self.call(p.make_data(self.tid, seq, chunk, last))

    def fin(self):
        return self.call(p.Packet(p.FIN, tid=self.tid))

    def close(self):
        self.sock.close()


class TestServer(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def client(self, srv, tid):
        c = Client(srv.addr, tid)
        self.addCleanup(c.close)
        return c

    def upload(self, c, data, name):
        self.assertEqual(c.start(data, name).type, p.START_ACK)
        parts = [data[i:i + 1024] for i in range(0, len(data), 1024)]
        for seq, chunk in enumerate(parts):
            ack = c.data(seq, chunk, seq == len(parts) - 1)
            self.assertEqual((ack.type, ack.ack), (p.ACK, seq + 1))
        reply = c.fin()
        self.assertEqual(reply.type, p.FIN_ACK)
        return p.decode_fin_ack_status(reply.payload)

    def test_single_upload_verifies(self):
        data = os.urandom(20 * 1024 + 3)
        with ServerThread(self.dir) as srv:
            status = self.upload(self.client(srv, 7), data, "one.bin")
        self.assertEqual(status, p.VERIFIED)
        with open(os.path.join(self.dir, "one.bin"), "rb") as f:
            self.assertEqual(f.read(), data)

    def test_repeated_start_resets_nothing(self):
        data = os.urandom(3 * 1024)
        with ServerThread(self.dir) as srv:
            c = self.client(srv, 9)
            c.start(data, "r.bin")
            c.data(0, data[:1024])
            again = c.start(data, "r.bin")
            self.assertEqual(again.type, p.START_ACK)
            self.assertEqual(c.data(1, data[1024:2048]).ack, 2)
            self.assertEqual(len(srv.server.transfers), 1)

    def test_transfers_separated_by_tid_and_address(self):
        a_data, b_data = os.urandom(5000), os.urandom(7000)
        with ServerThread(self.dir) as srv:
            a = self.client(srv, 100)
            b = self.client(srv, 100)  # same tid, different port
            a.start(a_data, "a.bin")
            b.start(b_data, "b.bin")
            self.assertEqual(len(srv.server.transfers), 2)
            # Interleave the two uploads packet by packet.
            for seq in range(7):
                for c, d in ((a, a_data), (b, b_data)):
                    chunk = d[seq * 1024:(seq + 1) * 1024]
                    if chunk:
                        c.data(seq, chunk, (seq + 1) * 1024 >= len(d))
            self.assertEqual(p.decode_fin_ack_status(a.fin().payload), p.VERIFIED)
            self.assertEqual(p.decode_fin_ack_status(b.fin().payload), p.VERIFIED)

    def test_corrupt_packet_dropped_without_reply(self):
        data = os.urandom(2048)
        with ServerThread(self.dir) as srv:
            c = self.client(srv, 5)
            c.start(data, "c.bin")
            raw = bytearray(p.encode(p.make_data(5, 0, data[:1024])))
            raw[30] ^= 0x10
            c.send_raw(bytes(raw))
            c.sock.settimeout(0.3)
            with self.assertRaises(socket.timeout):
                c.recv()
            c.sock.settimeout(1.0)
            self.assertEqual(srv.server.crc_failures, 1)
            rx = next(iter(srv.server.transfers.values()))
            self.assertEqual(rx.crc_failures, 1)
            self.assertEqual(rx.expected, 0)

    def test_data_for_unknown_transfer_gets_error(self):
        with ServerThread(self.dir) as srv:
            c = self.client(srv, 77)
            reply = c.data(0, b"hello")
            self.assertEqual(reply.type, p.ERROR)

    def test_repeated_fin_answered_during_linger_then_dropped(self):
        data = os.urandom(1000)
        with ServerThread(self.dir, linger=0.3) as srv:
            c = self.client(srv, 3)
            self.assertEqual(self.upload(c, data, "l.bin"), p.VERIFIED)
            again = c.fin()
            self.assertEqual(p.decode_fin_ack_status(again.payload), p.VERIFIED)
        srv.server.cleanup(now=float("inf"))
        self.assertEqual(srv.server.transfers, {})

    def test_idle_transfer_is_dropped(self):
        server = Server("127.0.0.1", 0, self.dir, idle_timeout=30)
        self.addCleanup(server.close)
        c = self.client(server, 4)
        c.send(p.Packet(p.START, tid=4, payload=p.encode_start(
            p.StartInfo(p.MODE_STOP_AND_WAIT, 1, 10, b"\x00" * 32, "idle.bin"))))
        server.step(1.0)
        self.assertEqual(len(server.transfers), 1)
        key = next(iter(server.transfers))
        server.cleanup(now=server.last_seen[key] + 29)
        self.assertEqual(len(server.transfers), 1)
        server.cleanup(now=server.last_seen[key] + 31)
        self.assertEqual(server.transfers, {})


if __name__ == "__main__":
    unittest.main()
