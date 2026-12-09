"""Go-Back-N sender. Stop-and-wait is the same sender with window = 1."""

import socket
import time

import packet as p

MIN_WINDOW = 1
MAX_WINDOW = 64


class TransferAborted(Exception):
    pass


class Sender:
    def __init__(self, sock, addr, tid, fileobj, file_size, window, rto,
                 max_timeouts=20, max_silence=9.0, on_progress=None):
        if not MIN_WINDOW <= window <= MAX_WINDOW:
            raise ValueError(f"window must be {MIN_WINDOW} to {MAX_WINDOW}")
        if rto <= 0:
            raise ValueError("rto must be positive")
        if file_size < 1:
            raise ValueError("file is empty")

        self.sock = sock
        self.addr = addr
        self.tid = tid
        self.fileobj = fileobj
        self.window = window
        self.rto = rto
        self.max_timeouts = max_timeouts
        self.max_silence = max_silence
        self.on_progress = on_progress

        self.total = (file_size + p.MAX_PAYLOAD - 1) // p.MAX_PAYLOAD
        self.base = 0
        self.nextseq = 0
        self.in_flight = {}
        self.deadline = None

        self.packets_sent = 0
        self.retransmissions = 0
        self.timeouts = 0
        self.dup_acks = 0
        self.crc_failures = 0
        self.max_in_flight = 0

    def run(self):
        consecutive_timeouts = 0
        last_progress = time.monotonic()

        while self.base < self.total:
            self._fill_window()

            now = time.monotonic()
            if self.deadline is not None and now >= self.deadline:
                self.timeouts += 1
                consecutive_timeouts += 1
                if consecutive_timeouts >= self.max_timeouts:
                    raise TransferAborted(
                        f"{consecutive_timeouts} timeouts in a row, receiver not responding")
                self._resend_window()
                continue

            if now - last_progress > self.max_silence:
                raise TransferAborted(f"no new ACK for {self.max_silence:.0f} s")

            ack = self._wait_for_ack()
            if ack is None:
                continue

            if self.base < ack <= self.nextseq:
                for seq in range(self.base, ack):
                    self.in_flight.pop(seq, None)
                self.base = ack
                consecutive_timeouts = 0
                last_progress = time.monotonic()
                if self.base == self.nextseq:
                    self.deadline = None
                else:
                    self.deadline = last_progress + self.rto
                if self.on_progress:
                    self.on_progress(self.base, self.total)
            else:
                self.dup_acks += 1

    def _fill_window(self):
        while self.nextseq < self.base + self.window and self.nextseq < self.total:
            chunk = self.fileobj.read(p.MAX_PAYLOAD)
            last = self.nextseq == self.total - 1
            raw = p.encode(p.make_data(self.tid, self.nextseq, chunk, last))
            self.in_flight[self.nextseq] = raw
            self._send(raw)
            if self.deadline is None:
                self.deadline = time.monotonic() + self.rto
            self.nextseq += 1
            self.max_in_flight = max(self.max_in_flight, self.nextseq - self.base)

    def _resend_window(self):
        for seq in range(self.base, self.nextseq):
            self._send(self.in_flight[seq])
            self.retransmissions += 1
        self.deadline = time.monotonic() + self.rto

    def _send(self, raw):
        self.sock.sendto(raw, self.addr)
        self.packets_sent += 1

    def _wait_for_ack(self):
        wait = self.deadline - time.monotonic() if self.deadline is not None else self.rto
        self.sock.settimeout(max(wait, 0.001))
        try:
            data, addr = self.sock.recvfrom(2048)
        except socket.timeout:
            return None
        except ConnectionResetError:
            # Windows reports an ICMP port-unreachable from an earlier sendto
            # this way. Linux ignores it. Either way the receiver is gone,
            # so treat it like silence and let the timer decide.
            return None

        if addr != self.addr:
            return None
        try:
            pkt = p.decode(data)
        except p.CorruptPacket:
            self.crc_failures += 1
            return None
        if pkt.tid != self.tid:
            return None
        if pkt.type == p.ERROR:
            raise TransferAborted("server has no record of this transfer")
        if pkt.type != p.ACK:
            return None
        return pkt.ack
