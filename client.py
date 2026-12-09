"""RFT client: uploads one file to the server over UDP.

    python client.py FILE --server 127.0.0.1 --port 9000 --mode gbn --window 16 --rto 0.3
"""

import argparse
import datetime
import hashlib
import os
import random
import socket
import sys
import threading
import time

import packet as p
import simnet
from sender import Sender, TransferAborted

RCVBUF = 4 * 1024 * 1024

EXIT_VERIFIED = 0
EXIT_INTEGRITY_FAIL = 1
EXIT_ABORTED = 2


class SetupFailed(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.digest()


def make_socket(loss=0.0, corrupt=0.0, seed=None):
    raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)
    except OSError:
        pass
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        # Windows only: stop ICMP port-unreachable from surfacing as
        # ConnectionResetError on later recvfrom calls.
        raw.ioctl(socket.SIO_UDP_CONNRESET, False)
    raw.bind(("0.0.0.0", 0))
    return simnet.wrap(raw, loss=loss, corrupt=corrupt, seed=seed)


class ControlChannel:
    def __init__(self, sock, addr, tid, rto, max_tries):
        self.sock = sock
        self.addr = addr
        self.tid = tid
        self.rto = rto
        self.max_tries = max_tries
        self.retransmissions = 0

    def request(self, pkt, want):
        raw = p.encode(pkt)
        for attempt in range(self.max_tries):
            if attempt:
                self.retransmissions += 1
            self.sock.sendto(raw, self.addr)
            reply = self._wait(want, time.monotonic() + self.rto)
            if reply is not None:
                return reply
        raise SetupFailed(f"no {p.TYPE_NAMES[want]} after {self.max_tries} tries")

    def _wait(self, want, deadline):
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                data, src = self.sock.recvfrom(2048)
            except socket.timeout:
                return None
            except ConnectionResetError:
                continue
            if src != self.addr:
                continue
            try:
                reply = p.decode(data)
            except p.CorruptPacket:
                continue
            if reply.tid != self.tid:
                continue
            if reply.type == p.ERROR:
                raise SetupFailed("server answered ERROR")
            if reply.type == want:
                return reply


class Progress:
    def __init__(self, sender, file_size, stream=None, interval=1.0):
        self.sender = sender
        self.file_size = file_size
        self.stream = stream or sys.stderr
        self.interval = interval
        self.t0 = time.monotonic()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self.show()
        self.stream.write("\n")
        self.stream.flush()

    def _loop(self):
        while not self._stop.wait(self.interval):
            self.show()

    def show(self):
        s = self.sender
        done = min(s.base * p.MAX_PAYLOAD, self.file_size)
        elapsed = time.monotonic() - self.t0
        rate = done * 8 / elapsed / 1000 if elapsed > 0 else 0.0
        self.stream.write(
            f"\r{100 * done / self.file_size:5.1f}%  sent {s.packets_sent}  "
            f"retx {s.retransmissions}  {elapsed:6.1f} s  {rate:8.1f} kbps ")
        self.stream.flush()


def upload(path, server_addr, mode="gbn", window=16, rto=0.3, max_timeouts=20,
           max_silence=9.0, sock=None, sim_loss=0.0, sim_corrupt=0.0, seed=None,
           show_progress=False, tid=None):
    if mode == "sw":
        window = 1
    file_size = os.path.getsize(path)
    digest = sha256_file(path)
    tid = tid if tid is not None else random.randint(1, 0xFFFF)
    own_sock = sock is None
    if own_sock:
        sock = make_socket(sim_loss, sim_corrupt, seed)

    result = {
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
        "file": os.path.basename(path),
        "mode": mode,
        "window": window,
        "rto": rto,
        "file_size": file_size,
        "packets": (file_size + p.MAX_PAYLOAD - 1) // p.MAX_PAYLOAD,
        "result": "aborted",
        "error": "",
    }

    ctl = ControlChannel(sock, server_addr, tid, rto, max_timeouts)
    sender = None
    t0 = time.monotonic()
    try:
        info = p.StartInfo(p.MODE_GO_BACK_N if mode == "gbn" else p.MODE_STOP_AND_WAIT,
                           window, file_size, digest, os.path.basename(path))
        ctl.request(p.Packet(p.START, tid=tid, payload=p.encode_start(info)), p.START_ACK)

        with open(path, "rb") as f:
            sender = Sender(sock, server_addr, tid, f, file_size, window, rto,
                            max_timeouts=max_timeouts, max_silence=max_silence)
            if show_progress:
                with Progress(sender, file_size):
                    sender.run()
            else:
                sender.run()

        reply = ctl.request(p.Packet(p.FIN, tid=tid), p.FIN_ACK)
        status = p.decode_fin_ack_status(reply.payload)
        result["result"] = "verified" if status == p.VERIFIED else "integrity_fail"
    except (SetupFailed, TransferAborted) as e:
        result["error"] = str(e)
    finally:
        elapsed = time.monotonic() - t0
        if own_sock:
            sock.close()

    result["completion_s"] = round(elapsed, 3)
    result["goodput_kbps"] = (round(file_size * 8 / elapsed / 1000, 1)
                              if result["result"] == "verified" else 0.0)
    result["control_retx"] = ctl.retransmissions
    for name in ("packets_sent", "retransmissions", "timeouts", "dup_acks",
                 "crc_failures", "max_in_flight"):
        result[name] = getattr(sender, name, 0)
    result["overhead"] = (round(result["packets_sent"] / result["packets"], 3)
                          if result["packets"] else 0.0)
    return result


def parse_extra(items):
    extra = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise argparse.ArgumentTypeError(f"--tag needs key=value, got {item!r}")
        extra[key] = value
    return extra


def main(argv=None):
    ap = argparse.ArgumentParser(description="Reliable file transfer over UDP: client")
    ap.add_argument("file")
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--mode", choices=("sw", "gbn"), default="gbn")
    ap.add_argument("--window", type=int, default=16)
    ap.add_argument("--rto", type=float, default=0.3, help="retransmission timeout, seconds")
    ap.add_argument("--max-timeouts", type=int, default=20)
    ap.add_argument("--sim-loss", type=float, default=0.0)
    ap.add_argument("--sim-corrupt", type=float, default=0.0)
    ap.add_argument("--csv", help="append one row with this run's statistics")
    ap.add_argument("--tag", action="append", default=[], metavar="KEY=VALUE",
                    help="extra CSV column, e.g. --tag delay_ms=50 --tag loss=5")
    ap.add_argument("-q", "--quiet", action="store_true", help="no progress line")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.file):
        ap.error(f"{args.file} is not a file")
    if os.path.getsize(args.file) == 0:
        ap.error("file is empty")
    if args.mode == "gbn" and not 1 <= args.window <= 64:
        ap.error("--window must be 1 to 64")
    try:
        extra = parse_extra(args.tag)
    except argparse.ArgumentTypeError as e:
        ap.error(str(e))

    result = upload(args.file, (args.server, args.port), args.mode, args.window, args.rto,
                    max_timeouts=args.max_timeouts, sim_loss=args.sim_loss,
                    sim_corrupt=args.sim_corrupt, show_progress=not args.quiet)

    if result["result"] == "verified":
        print(f"verified: {result['file_size']} bytes in {result['completion_s']} s, "
              f"{result['goodput_kbps']} kbps, {result['retransmissions']} retransmissions")
        code = EXIT_VERIFIED
    elif result["result"] == "integrity_fail":
        print("integrity failure: the server's SHA-256 does not match the file")
        code = EXIT_INTEGRITY_FAIL
    else:
        print(f"error: transfer aborted ({result['error']})", file=sys.stderr)
        code = EXIT_ABORTED

    if args.csv:
        import stats
        stats.append_csv(args.csv, {**result, **extra})
    return code


if __name__ == "__main__":
    sys.exit(main())
