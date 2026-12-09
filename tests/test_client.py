import io
import os
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr

import client
from server import Server


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "received")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def make_file(self, size, name="upload.bin"):
        path = os.path.join(self.dir, name)
        data = os.urandom(size)
        with open(path, "wb") as f:
            f.write(data)
        return path, data

    def start_server(self, port=0, **kw):
        server = Server("127.0.0.1", port, self.out, **kw)
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll": 0.05}, daemon=True)
        thread.start()

        def stop():
            if server._running:
                server.stop()
                thread.join(2)
                server.close()
        self.addCleanup(stop)
        return server, stop

    def received(self, name="upload.bin"):
        with open(os.path.join(self.out, name), "rb") as f:
            return f.read()

    def test_go_back_n_with_loss_verifies(self):
        path, data = self.make_file(300 * 1024)
        server, _ = self.start_server(sim_loss=0.1, seed=1)
        r = client.upload(path, server.addr, "gbn", 16, rto=0.05, sim_loss=0.1, seed=2)
        self.assertEqual(r["result"], "verified")
        self.assertEqual(self.received(), data)
        self.assertGreater(r["retransmissions"], 0)
        self.assertEqual(r["max_in_flight"], 16)
        self.assertEqual(r["packets"], 300)
        self.assertGreater(r["goodput_kbps"], 0)

    def test_stop_and_wait_forces_window_one(self):
        path, data = self.make_file(50 * 1024)
        server, _ = self.start_server()
        r = client.upload(path, server.addr, "sw", 16, rto=0.05)
        self.assertEqual(r["result"], "verified")
        self.assertEqual(r["window"], 1)
        self.assertEqual(r["max_in_flight"], 1)

    def test_lost_start_and_fin_are_retried(self):
        path, data = self.make_file(20 * 1024)
        server, _ = self.start_server(sim_loss=0.4, seed=5)
        r = client.upload(path, server.addr, "gbn", 4, rto=0.05, max_timeouts=50)
        self.assertEqual(r["result"], "verified")
        self.assertEqual(self.received(), data)

    def test_no_server_aborts_quickly(self):
        path, _ = self.make_file(5000)
        t0 = time.monotonic()
        r = client.upload(path, ("127.0.0.1", 9), "gbn", 4, rto=0.05)
        self.assertEqual(r["result"], "aborted")
        self.assertIn("START_ACK", r["error"])
        self.assertLess(time.monotonic() - t0, 3)

    def test_server_restart_mid_transfer_gives_error(self):
        path, _ = self.make_file(3 << 20)
        server, stop = self.start_server()
        port = server.addr[1]
        result = {}
        t = threading.Thread(target=lambda: result.update(
            client.upload(path, server.addr, "sw", 1, rto=0.2,
                                  sim_loss=0.3, seed=3)))
        t.start()
        time.sleep(0.3)
        stop()
        self.start_server(port=port)
        t0 = time.monotonic()
        t.join(10)
        self.assertEqual(result["result"], "aborted")
        self.assertIn("no record", result["error"])
        self.assertLess(time.monotonic() - t0, 2)

    def test_main_prints_verified_and_exits_zero(self):
        path, _ = self.make_file(10 * 1024)
        server, _ = self.start_server()
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = client.main([path, "--server", "127.0.0.1", "--port", str(server.addr[1]),
                                "--rto", "0.05", "--quiet"])
        self.assertEqual(code, client.EXIT_VERIFIED)
        self.assertTrue(out.getvalue().startswith("verified"))

    def test_main_exits_nonzero_when_aborted(self):
        path, _ = self.make_file(1000)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = client.main([path, "--port", "9", "--rto", "0.05", "--quiet"])
        self.assertEqual(code, client.EXIT_ABORTED)

    def test_progress_line(self):
        path, _ = self.make_file(100 * 1024)
        server, _ = self.start_server()
        err = io.StringIO()
        with redirect_stderr(err):
            r = client.upload(path, server.addr, "sw", 1, rto=0.05, show_progress=True)
        self.assertEqual(r["result"], "verified")
        self.assertIn("100.0%", err.getvalue())

    def test_parse_extra(self):
        self.assertEqual(client.parse_extra(["delay_ms=50", "loss=5"]),
                         {"delay_ms": "50", "loss": "5"})


if __name__ == "__main__":
    unittest.main()
