"""Receiver side of one transfer. Holds the state, never touches the socket.

The server decodes each datagram and hands the Packet to Receiver.on_packet,
which returns the packets to send back (START_ACK, ACK or FIN_ACK).
"""

import logging
import os

import packet as p

log = logging.getLogger("receiver")


def safe_filename(name):
    """Keep only the last path component so a START cannot write outside out_dir."""
    base = os.path.basename(name.replace("\\", "/"))
    if base in ("", ".", ".."):
        base = "unnamed"
    return base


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

        os.makedirs(out_dir, exist_ok=True)
        self.path = os.path.join(out_dir, safe_filename(start_info.filename))
        self.file = open(self.path, "wb")

        self.packets_received = 0
        self.acks_sent = 0

    def on_packet(self, pkt):
        self.packets_received += 1
        if pkt.tid != self.tid:
            return []
        if pkt.type == p.START:
            return [p.Packet(p.START_ACK, tid=self.tid)]
        if pkt.type == p.DATA:
            return self._on_data(pkt)
        return []

    def _on_data(self, pkt):
        if pkt.seq == self.expected:
            self.file.write(pkt.payload)
            self.bytes_written += len(pkt.payload)
            self.expected += 1
        return [self._ack()]

    def _ack(self):
        self.acks_sent += 1
        return p.make_ack(self.tid, self.expected, self.info.window)

    def close(self):
        if self.file and not self.file.closed:
            self.file.close()
