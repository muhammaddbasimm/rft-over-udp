"""Decode an RFT capture and check it against the client's CSV.

Capture in the client namespace, in classic pcap format:

    sudo ip netns exec rft-client tshark -i rft-c -F pcap -w captures/run.pcap

Then:

    python3 experiments/check_capture.py captures/run.pcap --port 9000 \
        --layout --compare results/client.csv --seq-out results/run_seq.csv

netem drops packets before the capture point, so frames lost to netem on
the client side never appear. Compare counts on runs without client-side loss.
"""

import argparse
import csv
import os
import struct
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import packet as p  # noqa: E402

LINKTYPE_ETHERNET = 1
LINKTYPE_LINUX_SLL = 113
LINKTYPE_LINUX_SLL2 = 276

FIELDS = [
    (0, 1, "type"), (1, 1, "flags"), (2, 2, "tid"), (4, 4, "seq"), (8, 4, "ack"),
    (12, 2, "window"), (14, 2, "length"), (16, 4, "crc32"),
]


def read_pcap(path):
    with open(path, "rb") as f:
        head = f.read(24)
        if len(head) < 24:
            raise ValueError("file too short to be a pcap")
        magic = struct.unpack("<I", head[:4])[0]
        if magic in (0xA1B2C3D4, 0xA1B23C4D):
            endian = "<"
        elif magic in (0xD4C3B2A1, 0x4D3CB2A1):
            endian = ">"
        elif head[:4] == b"\x0a\x0d\x0d\x0a":
            raise ValueError("this is pcapng: capture with tshark -F pcap")
        else:
            raise ValueError("not a pcap file")
        nano = magic in (0xA1B23C4D, 0x4D3CB2A1)
        linktype = struct.unpack(endian + "I", head[20:24])[0]
        while True:
            rec = f.read(16)
            if len(rec) < 16:
                return
            sec, frac, incl, _ = struct.unpack(endian + "IIII", rec)
            data = f.read(incl)
            yield sec + frac / (1e9 if nano else 1e6), linktype, data


def udp_payload(linktype, frame):
    if linktype == LINKTYPE_ETHERNET:
        off, ethertype = 14, struct.unpack("!H", frame[12:14])[0]
        if ethertype == 0x8100:
            off, ethertype = 18, struct.unpack("!H", frame[16:18])[0]
    elif linktype == LINKTYPE_LINUX_SLL:
        off, ethertype = 16, struct.unpack("!H", frame[14:16])[0]
    elif linktype == LINKTYPE_LINUX_SLL2:
        off, ethertype = 20, struct.unpack("!H", frame[0:2])[0]
    else:
        return None
    if ethertype != 0x0800 or len(frame) < off + 20:
        return None
    ihl = (frame[off] & 0x0F) * 4
    if frame[off + 9] != 17:
        return None
    src = ".".join(str(b) for b in frame[off + 12:off + 16])
    u = off + ihl
    sport, dport, ulen = struct.unpack("!HHH", frame[u:u + 6])
    return src, sport, dport, bytes(frame[u + 8:u + ulen])


def analyse(path, port):
    frames = []
    t0 = None
    for ts, linktype, frame in read_pcap(path):
        parsed = udp_payload(linktype, frame)
        if parsed is None:
            continue
        src, sport, dport, payload = parsed
        if port not in (sport, dport):
            continue
        t0 = ts if t0 is None else t0
        to_server = dport == port
        try:
            pkt = p.decode(payload)
        except p.CorruptPacket:
            pkt = None
        frames.append((ts - t0, to_server, payload, pkt))
    return frames


def summarise(frames):
    by_type = Counter()
    corrupt = 0
    seen = set()
    data_frames = 0
    data_repeats = 0
    for _, to_server, _, pkt in frames:
        if pkt is None:
            corrupt += 1
            continue
        by_type[(p.TYPE_NAMES[pkt.type], "c->s" if to_server else "s->c")] += 1
        if pkt.type == p.DATA and to_server:
            data_frames += 1
            if pkt.seq in seen:
                data_repeats += 1
            seen.add(pkt.seq)
    return {
        "by_type": by_type,
        "corrupt": corrupt,
        "data_frames": data_frames,
        "distinct_seq": len(seen),
        "data_repeats": data_repeats,
    }


def layout(frames):
    last = {}
    for _, _, payload, pkt in frames:
        if pkt is not None:
            last[pkt.type] = (payload, pkt)
    lines = []
    for ptype in sorted(last):
        payload, pkt = last[ptype]
        lines.append(f"{p.TYPE_NAMES[pkt.type]}  ({len(payload)} bytes)")
        for off, size, name in FIELDS:
            raw = payload[off:off + size]
            value = int.from_bytes(raw, "big")
            lines.append(f"  offset {off:2d}  {name:<7} {raw.hex(' '):<12} = {value}")
        lines.append("")
    return "\n".join(lines)


def compare(summary, csv_path):
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return ["client CSV has no rows"]
    row = rows[-1]
    checks = [
        ("DATA packets sent", int(row["packets_sent"]), summary["data_frames"]),
        ("DATA retransmissions", int(row["retransmissions"]), summary["data_repeats"]),
        ("distinct DATA packets", int(row["packets"]), summary["distinct_seq"]),
    ]
    out = [f"last row of {csv_path}: {row['file']} {row['mode']} N={row['window']}"]
    for name, logged, wire in checks:
        mark = "match" if logged == wire else "DIFFERENT"
        out.append(f"  {name:<22} CSV {logged:>7}   wire {wire:>7}   {mark}")
    return out


def write_seq(frames, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_s", "direction", "type", "seq", "ack"])
        for t, to_server, _, pkt in frames:
            if pkt is not None and pkt.type in (p.DATA, p.ACK):
                w.writerow([f"{t:.6f}", "c->s" if to_server else "s->c",
                            p.TYPE_NAMES[pkt.type], pkt.seq, pkt.ack])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Decode an RFT pcap capture")
    ap.add_argument("pcap")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--layout", action="store_true",
                    help="show the header fields of the last packet of each type")
    ap.add_argument("--compare", metavar="CLIENT_CSV",
                    help="compare the capture with the last row of the client CSV")
    ap.add_argument("--seq-out", metavar="CSV",
                    help="write time, seq and ack of every DATA and ACK frame")
    args = ap.parse_args(argv)

    frames = analyse(args.pcap, args.port)
    if not frames:
        print(f"no UDP packets on port {args.port} in {args.pcap}")
        return 1

    s = summarise(frames)
    print(f"{len(frames)} RFT frames over {frames[-1][0]:.2f} s")
    for (name, direction), n in sorted(s["by_type"].items()):
        print(f"  {name:<9} {direction}  {n}")
    print(f"  undecodable (bad CRC) {s['corrupt']}")
    print(f"DATA c->s: {s['data_frames']} frames, {s['distinct_seq']} distinct seq, "
          f"{s['data_repeats']} repeats")

    if args.layout:
        print()
        print(layout(frames))
    if args.compare:
        print()
        print("\n".join(compare(s, args.compare)))
    if args.seq_out:
        write_seq(frames, args.seq_out)
        print(f"\nwrote {args.seq_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
