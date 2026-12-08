"""Receiver side of one transfer. Holds the state, never touches the socket.

The server decodes each datagram and hands the Packet to Receiver.on_packet,
which returns the packets to send back (START_ACK, ACK or FIN_ACK).

Go-Back-N receiver (report Section 5.4):
  1. DATA with seq == expected: write it, expected += 1, ACK expected.
  2. DATA with any other seq: discard, count it, ACK expected again.
  3. Bad CRC: the server drops it before it gets here and calls
     count_crc_failure(). Nothing is sent back.
  4. FIN: close the file, SHA-256 it, reply FIN_ACK with VERIFIED or
     INTEGRITY_FAIL. A repeated FIN gets the same FIN_ACK again.
"""

import hashlib
import logging
import os
import time

import packet as p

log = logging.getLogger("receiver")


def safe_filename(name):
    """Keep only the last path component so a START cannot write outside out_dir."""
    base = os.path.basename(name.replace("\\", "/"))
    if base in ("", ".", ".."):
        base = "unnamed"
    return base


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.digest()


class Receiver:
    def __init__(self, addr, tid, start_info, out_dir):
        self.addr = addr
        self.tid = tid
        self.info = start_info
        self.out_dir = out_dir

        self.total = (start_info.file_size + p.MAX_PAYLOAD - 1) // p.MAX_PAYLOAD
        self.expected = 0
        self.bytes_written = 0
        self.finished = False
        self.finished_at = None
        self.status = None

        os.makedirs(out_dir, exist_ok=True)
        self.path = os.path.join(out_dir, safe_filename(start_info.filename))
        self.file = open(self.path, "wb")

        self.started_at = time.monotonic()
        self.packets_received = 0
        self.data_received = 0
        self.duplicates = 0       # seq < expected: already written
        self.out_of_order = 0     # seq > expected: a gap before it
        self.crc_failures = 0
        self.acks_sent = 0
        self.start_repeats = 0
        self.fin_repeats = 0

    @property
    def discarded(self):
        return self.duplicates + self.out_of_order

    def on_packet(self, pkt):
        self.packets_received += 1
        if pkt.tid != self.tid:
            return []
        if pkt.type == p.START:
            return self._on_start()
        if pkt.type == p.DATA:
            return self._on_data(pkt)
        if pkt.type == p.FIN:
            return self._on_fin()
        return []

    def count_crc_failure(self):
        self.crc_failures += 1

    def _on_start(self):
        # A repeated START means our START_ACK was lost. Answer again and
        # reset nothing.
        if self.packets_received > 1:
            self.start_repeats += 1
        return [p.Packet(p.START_ACK, tid=self.tid)]

    def _on_data(self, pkt):
        self.data_received += 1
        if self.finished:
            self.duplicates += 1
            return [self._ack()]

        if pkt.seq == self.expected and self._fits(pkt):
            self.file.write(pkt.payload)
            self.bytes_written += len(pkt.payload)
            self.expected += 1
        elif pkt.seq < self.expected:
            self.duplicates += 1
        else:
            self.out_of_order += 1
        return [self._ack()]

    def _fits(self, pkt):
        """Reject a payload that would run past the file size from START."""
        if self.bytes_written + len(pkt.payload) > self.info.file_size:
            log.warning("%s tid=%d seq=%d would exceed file size, dropped",
                        self.addr, self.tid, pkt.seq)
            return False
        return True

    def _on_fin(self):
        if self.finished:
            self.fin_repeats += 1
        else:
            self._finish()
        payload = p.encode_fin_ack_status(self.status)
        return [p.Packet(p.FIN_ACK, tid=self.tid, payload=payload)]

    def _finish(self):
        self.close()
        size_ok = self.bytes_written == self.info.file_size
        hash_ok = size_ok and sha256_of(self.path) == self.info.sha256
        self.status = p.VERIFIED if hash_ok else p.INTEGRITY_FAIL
        self.finished = True
        self.finished_at = time.monotonic()
        if hash_ok:
            log.info("%s tid=%d %s verified (%d bytes)",
                     self.addr, self.tid, self.path, self.bytes_written)
        else:
            log.warning("%s tid=%d %s INTEGRITY FAILURE (got %d of %d bytes)",
                        self.addr, self.tid, self.path,
                        self.bytes_written, self.info.file_size)

    def _ack(self):
        self.acks_sent += 1
        return p.make_ack(self.tid, self.expected, self.info.window)

    def close(self):
        if self.file and not self.file.closed:
            self.file.close()

    def summary(self):
        return {
            "file": self.info.filename,
            "mode": "gbn" if self.info.mode == p.MODE_GO_BACK_N else "sw",
            "window": self.info.window,
            "file_size": self.info.file_size,
            "bytes_written": self.bytes_written,
            "packets_received": self.packets_received,
            "data_received": self.data_received,
            "duplicates": self.duplicates,
            "out_of_order": self.out_of_order,
            "crc_failures": self.crc_failures,
            "acks_sent": self.acks_sent,
            "status": {p.VERIFIED: "verified", p.INTEGRITY_FAIL: "integrity_fail"}
                      .get(self.status, "incomplete"),
        }
