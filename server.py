"""RFT server: one UDP socket, a selectors loop, one Receiver per transfer.

Transfers are keyed by (client ip, client port, transfer id), so several
clients can upload at once on the same port.

    python server.py --port 9000 --out received/ [--csv results/server.csv]
"""

import argparse
import logging
import selectors
import socket
import struct
import time
from datetime import datetime, timezone

import packet as p
import simnet
from receiver import Receiver
from stats import append_csv, goodput_kbps

log = logging.getLogger("server")

LINGER_AFTER_FIN = 5.0    # keep a finished transfer so a repeated FIN is answered
IDLE_TIMEOUT = 30.0       # drop a transfer after this long with no packets
RCVBUF = 4 * 1024 * 1024  # a window of 64 full packets arrives in one burst


class Server:
    def __init__(self, host="0.0.0.0", port=9000, out_dir="received",
                 sim_loss=0.0, sim_corrupt=0.0, seed=None,
                 linger=LINGER_AFTER_FIN, idle_timeout=IDLE_TIMEOUT,
                 on_finished=None):
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)
        except OSError:
            pass
        raw.bind((host, port))
        raw.setblocking(False)
        self.raw = raw
        self.sock = simnet.wrap(raw, loss=sim_loss, corrupt=sim_corrupt, seed=seed)
        self.addr = raw.getsockname()

        self.out_dir = out_dir
        self.linger = linger
        self.idle_timeout = idle_timeout
        self.on_finished = on_finished

        self.sel = selectors.DefaultSelector()
        self.sel.register(raw, selectors.EVENT_READ)

        self.transfers = {}   # (ip, port, tid) -> Receiver
        self.last_seen = {}   # (ip, port, tid) -> time.monotonic()
        self.reported = set()

        self.crc_failures = 0
        self.unknown_packets = 0
        self.packets_in = 0
        self.packets_out = 0
        self._running = False

    # ---- main loop ----------------------------------------------------

    def serve_forever(self, poll=0.5):
        self._running = True
        log.info("listening on %s:%d, writing to %s", *self.addr, self.out_dir)
        while self._running:
            self.step(poll)

    def stop(self):
        self._running = False

    def step(self, timeout=0.5):
        """Wait up to `timeout` for packets, handle all that are queued, clean up."""
        for _key, _mask in self.sel.select(timeout):
            self._drain()
        self.cleanup()

    def _drain(self):
        while True:
            try:
                data, addr = self.raw.recvfrom(2048)
            except BlockingIOError:
                return
            except ConnectionResetError:
                # Windows: ICMP port unreachable from a client that has gone.
                continue
            except OSError:
                return
            self.packets_in += 1
            self.handle_datagram(data, addr)

    # ---- packet handling ----------------------------------------------

    def handle_datagram(self, data, addr):
        try:
            pkt = p.decode(data)
        except p.CorruptPacket as e:
            self._count_crc_failure(data, addr, e)
            return

        key = (addr[0], addr[1], pkt.tid)
        rx = self.transfers.get(key)

        if rx is None:
            if pkt.type != p.START:
                self.unknown_packets += 1
                log.debug("%s tid=%d: %s for unknown transfer", addr, pkt.tid, pkt)
                self._send(p.Packet(p.ERROR, tid=pkt.tid), addr)
                return
            rx = self._new_transfer(pkt, addr, key)
            if rx is None:
                return

        self.last_seen[key] = time.monotonic()
        for reply in rx.on_packet(pkt):
            self._send(reply, addr)

        if rx.finished and key not in self.reported:
            self.reported.add(key)
            if self.on_finished:
                self.on_finished(key, rx)

    def _new_transfer(self, pkt, addr, key):
        try:
            info = p.decode_start(pkt.payload)
        except p.CorruptPacket as e:
            log.warning("%s tid=%d: bad START (%s)", addr, pkt.tid, e)
            self._send(p.Packet(p.ERROR, tid=pkt.tid), addr)
            return None
        try:
            rx = Receiver(addr, pkt.tid, info, self.out_dir)
        except OSError as e:
            log.error("%s tid=%d: cannot open output file (%s)", addr, pkt.tid, e)
            self._send(p.Packet(p.ERROR, tid=pkt.tid), addr)
            return None
        self.transfers[key] = rx
        mode = "gbn" if info.mode == p.MODE_GO_BACK_N else "stop-and-wait"
        log.info("%s tid=%d: START %s, %d bytes, %s N=%d",
                 addr, pkt.tid, info.filename, info.file_size, mode, info.window)
        return rx

    def _count_crc_failure(self, data, addr, err):
        self.crc_failures += 1
        # The header may itself be damaged, so the tid is only a best guess.
        # Count it against the transfer if one matches, never act on it.
        if len(data) >= p.HEADER_SIZE:
            tid = struct.unpack_from("!H", data, 2)[0]
            rx = self.transfers.get((addr[0], addr[1], tid))
            if rx is not None:
                rx.count_crc_failure()
        log.debug("%s: dropped corrupt packet (%s)", addr, err)

    def _send(self, pkt, addr):
        try:
            self.sock.sendto(p.encode(pkt), addr)
            self.packets_out += 1
        except OSError as e:
            log.debug("%s: sendto failed (%s)", addr, e)

    # ---- cleanup ------------------------------------------------------

    def cleanup(self, now=None):
        now = time.monotonic() if now is None else now
        for key in list(self.transfers):
            rx = self.transfers[key]
            if rx.finished and now - rx.finished_at >= self.linger:
                self._drop(key, "finished")
            elif now - self.last_seen.get(key, now) >= self.idle_timeout:
                self._drop(key, "idle")

    def _drop(self, key, why):
        rx = self.transfers.pop(key)
        self.last_seen.pop(key, None)
        self.reported.discard(key)
        rx.close()
        if why == "idle" and not rx.finished:
            log.warning("%s tid=%d: no packets for %.0f s, dropped after %d of %d packets",
                        rx.addr, rx.tid, self.idle_timeout, rx.expected, rx.total)

    def close(self):
        for key in list(self.transfers):
            self._drop(key, "shutdown")
        self.sel.close()
        self.raw.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Reliable file transfer over UDP: server")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--out", default="received", help="directory for received files")
    ap.add_argument("--sim-loss", type=float, default=0.0,
                    help="drop this fraction of outgoing packets (testing without netem)")
    ap.add_argument("--sim-corrupt", type=float, default=0.0,
                    help="flip a bit in this fraction of outgoing packets")
    ap.add_argument("--csv", help="append one CSV row per finished transfer")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s: %(message)s", datefmt="%H:%M:%S")

    def report(key, rx):
        s = rx.summary()
        log.info("%s:%d tid=%d done: %s, %d data pkts, %d dup, %d out-of-order, %d CRC fail",
                 key[0], key[1], key[2], s["status"], s["data_received"],
                 s["duplicates"], s["out_of_order"], s["crc_failures"])
        if args.csv:
            elapsed = rx.finished_at - rx.started_at
            row = {
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "client_ip": key[0],
                "client_port": key[1],
                "transfer_id": key[2],
                **s,
                "completion_s": round(elapsed, 6),
                "goodput_kbps": round(goodput_kbps(s["bytes_written"], elapsed), 3)
                if rx.status == p.VERIFIED else 0.0,
            }
            try:
                append_csv(args.csv, row)
            except OSError as exc:
                log.error("could not write transfer statistics to %s: %s", args.csv, exc)

    server = Server(args.host, args.port, args.out, args.sim_loss, args.sim_corrupt,
                    on_finished=report)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        server.close()


if __name__ == "__main__":
    main()
