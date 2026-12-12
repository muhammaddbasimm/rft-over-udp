"""End-to-end transfers: Basim's Sender against Asad's Server on localhost.

client.py is not written yet, so the START and FIN exchange the client will do
is reproduced here in upload(). These are the Day 3 checks from the build plan
(C2 to C9 on Windows localhost with --sim-loss).

The 10 MB Go-Back-N run at 10% loss takes a minute or two; it runs only with
RFT_LONG=1 set in the environment.
"""

import hashlib
import io
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

import packet as p
import simnet
from sender import Sender, TransferAborted
from server import Server

RTO = 0.05
LONG = os.environ.get("RFT_LONG") == "1"


class SetupFailed(Exception):
    pass


def request(sock, addr, pkt, want, rto, tries=20):
    """Send pkt until a reply of type `want` with the same tid comes back."""
    raw = p.encode(pkt)
    for _ in range(tries):
        sock.sendto(raw, addr)
        deadline = time.monotonic() + rto
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                data, src = sock.recvfrom(2048)
            except socket.timeout:
                break
            except ConnectionResetError:
                continue
            try:
                reply = p.decode(data)
            except p.CorruptPacket:
                continue
            if src == addr and reply.tid == pkt.tid:
                if reply.type == p.ERROR:
                    raise SetupFailed("server answered ERROR")
                if reply.type == want:
                    return reply
    raise SetupFailed(f"no {p.TYPE_NAMES[want]} after {tries} tries")


def upload(data, server_addr, mode, window, tid, rto=RTO, loss=0.0, seed=None,
           sha=None, sock=None, name="upload.bin"):
    """What client.py will do: START, Sender.run(), FIN. Returns (status, sender)."""
    if sock is None:
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.bind(("127.0.0.1", 0))
        sock = simnet.wrap(raw, loss=loss, seed=seed)
    try:
        info = p.StartInfo(mode, window, len(data),
                           sha or hashlib.sha256(data).digest(), name)
        request(sock, server_addr,
                p.Packet(p.START, tid=tid, payload=p.encode_start(info)), p.START_ACK, rto)
        s = Sender(sock, server_addr, tid, io.BytesIO(data), len(data), window, rto)
        s.run()
        reply = request(sock, server_addr, p.Packet(p.FIN, tid=tid), p.FIN_ACK, rto)
        return p.decode_fin_ack_status(reply.payload), s
    finally:
        sock.close()


class DropFirst:
    """Socket wrapper that drops the first outgoing packet of one type."""

    def __init__(self, sock, ptype):
        self._sock = sock
        self.ptype = ptype
        self.dropped = 0

    def sendto(self, raw, addr):
        if not self.dropped and raw[0] == self.ptype:
            self.dropped += 1
            return len(raw)
        return self._sock.sendto(raw, addr)

    def __getattr__(self, name):
        return getattr(self._sock, name)


class TransferTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.finished = []

    def start_server(self, loss=0.0, seed=None):
        server = Server("127.0.0.1", 0, self.dir, sim_loss=loss, seed=seed,
                        on_finished=lambda key, rx: self.finished.append(rx))
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll": 0.05}, daemon=True)
        thread.start()

        def stop():
            server.stop()
            thread.join(2)
            server.close()
        self.addCleanup(stop)
        return server, stop

    def received(self, name="upload.bin"):
        with open(os.path.join(self.dir, name), "rb") as f:
            return f.read()

    def wait_finished(self, timeout=2.0):
        # The server sends FIN_ACK before its on_finished callback runs, so
        # the client can get here first. In the VM it often does.
        deadline = time.monotonic() + timeout
        while not self.finished and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.finished, "server never reported the transfer finished")
        return self.finished[0]

    def check(self, data, mode, window, loss, tid):
        server, _ = self.start_server(loss=loss, seed=tid)
        t0 = time.monotonic()
        status, s = upload(data, server.addr, mode, window, tid, loss=loss, seed=tid + 1)
        elapsed = time.monotonic() - t0
        self.assertEqual(status, p.VERIFIED)
        self.assertEqual(hashlib.sha256(self.received()).digest(),
                         hashlib.sha256(data).digest())
        self.assertLessEqual(s.max_in_flight, window)
        rx = self.wait_finished()
        print(f"\n  {len(data) // 1024} KiB {'gbn' if mode else 'sw'} N={window} "
              f"loss={loss}: {elapsed:.1f} s, sent {s.packets_sent}, "
              f"retx {s.retransmissions}, timeouts {s.timeouts}, "
              f"rx dup {rx.duplicates}, rx ooo {rx.out_of_order}")
        return s, rx

    # ---- Day 3: first full transfers ---------------------------------

    def test_1mb_stop_and_wait_10pct_loss(self):
        s, rx = self.check(os.urandom(1 << 20), p.MODE_STOP_AND_WAIT, 1, 0.1, 101)
        self.assertEqual(s.max_in_flight, 1)
        self.assertGreater(s.retransmissions, 0)
        self.assertGreater(rx.duplicates, 0)

    def test_1mb_go_back_n_16_10pct_loss(self):
        s, rx = self.check(os.urandom(1 << 20), p.MODE_GO_BACK_N, 16, 0.1, 202)
        self.assertEqual(s.max_in_flight, 16)
        self.assertGreater(rx.out_of_order, 0)

    @unittest.skipUnless(LONG, "set RFT_LONG=1 for the 10 MB run")
    def test_10mb_go_back_n_16_10pct_loss(self):
        self.check(os.urandom(10 << 20), p.MODE_GO_BACK_N, 16, 0.1, 303)

    def test_no_loss_both_modes(self):
        data = os.urandom(200 * 1024)
        server, _ = self.start_server()
        for mode, window, tid in ((p.MODE_STOP_AND_WAIT, 1, 1), (p.MODE_GO_BACK_N, 16, 2)):
            status, s = upload(data, server.addr, mode, window, tid)
            self.assertEqual(status, p.VERIFIED)
            self.assertEqual(s.retransmissions, 0)
        self.assertEqual(self.received(), data)

    # ---- setup, teardown and integrity -------------------------------

    def test_first_start_dropped(self):  # C2
        server, _ = self.start_server()
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.bind(("127.0.0.1", 0))
        sock = DropFirst(raw, p.START)
        data = os.urandom(5000)
        status, _ = upload(data, server.addr, p.MODE_GO_BACK_N, 4, 11, sock=sock)
        self.assertEqual(sock.dropped, 1)
        self.assertEqual(status, p.VERIFIED)

    def test_first_fin_dropped(self):  # C9
        server, _ = self.start_server()
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.bind(("127.0.0.1", 0))
        sock = DropFirst(raw, p.FIN)
        data = os.urandom(5000)
        status, _ = upload(data, server.addr, p.MODE_GO_BACK_N, 4, 12, sock=sock)
        self.assertEqual(sock.dropped, 1)
        self.assertEqual(status, p.VERIFIED)

    def test_altered_hash_reports_integrity_failure(self):  # C8
        server, _ = self.start_server()
        data = os.urandom(10000)
        status, _ = upload(data, server.addr, p.MODE_GO_BACK_N, 8, 13, sha=b"\xff" * 32)
        self.assertEqual(status, p.INTEGRITY_FAIL)

    def test_server_killed_mid_transfer_client_aborts(self):  # C5, O5
        server, stop = self.start_server()
        threading.Timer(0.3, stop).start()
        # 50 MB: on Linux 5 MB finishes in about 0.3 s, before the kill lands.
        data = os.urandom(50 << 20)
        t0 = time.monotonic()
        with self.assertRaises((TransferAborted, SetupFailed)):
            upload(data, server.addr, p.MODE_STOP_AND_WAIT, 1, 14, rto=0.3)
        self.assertLess(time.monotonic() - t0, 10)

    def test_two_clients_at_once(self):
        self.check_two_clients(400 * 1024, 300 * 1024, loss=0.05)

    @unittest.skipUnless(LONG, "set RFT_LONG=1 for concurrent 10 MiB uploads")
    def test_two_10mib_clients_at_once(self):  # C10
        self.check_two_clients(10 << 20, 10 << 20, loss=0.01)

    def check_two_clients(self, first_size, second_size, loss):
        server, _ = self.start_server(loss=loss, seed=9)
        files = {"a.bin": os.urandom(first_size), "b.bin": os.urandom(second_size)}
        results = {}
        start = threading.Barrier(len(files), timeout=5)

        def run(name, tid):
            start.wait()
            results[name] = upload(files[name], server.addr, p.MODE_GO_BACK_N, 16, tid,
                                   loss=loss, seed=tid, name=name)[0]

        threads = [threading.Thread(target=run, args=(n, 500 + i), daemon=True)
                   for i, n in enumerate(files)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertFalse(any(t.is_alive() for t in threads), "concurrent uploads timed out")
        self.assertEqual(results, {"a.bin": p.VERIFIED, "b.bin": p.VERIFIED})
        for name, data in files.items():
            self.assertEqual(self.received(name), data)


if __name__ == "__main__":
    unittest.main()
