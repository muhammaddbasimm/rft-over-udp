"""Graphs 1-5 and Tables 1-3 (report Section 7.6) from the results CSVs.

    python3 experiments/plot.py [--results results] [--out results/graphs]

Reads results/s<N>_client.csv and s<N>_server.csv written by run_matrix.py,
plus results/s6_seq.csv from check_capture.py. Each point is the mean over
the runs of one configuration, error bars are the sample standard deviation.
Only verified runs count towards time, goodput and retransmissions; failed
runs are reported in the tables. Anything whose CSV is missing is skipped
with a note, so the script can be run while the matrix is still going.

Writes PNGs to --out and the tables, plus the O1 and O2 checks, to
<out>/tables.md.
"""

import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODE_LABEL = {"sw": "Stop-and-wait", "gbn": "Go-Back-N (N = 16)"}
MODE_STYLE = {"sw": dict(color="#d1495b", marker="o"), "gbn": dict(color="#00798c", marker="s")}


# ---- loading ---------------------------------------------------------------

def read_csv(path):
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def fnum(row, key, default=0.0):
    try:
        return float(row.get(key, "") or default)
    except ValueError:
        return default


def join_server(client_rows, server_rows):
    """Attach receiver counters to client rows.

    The server CSV carries no scenario tags, but run_matrix runs one server per
    scenario and transfers one at a time (S5 two at a time), so the server rows
    are in the same order as the client runs that reached FIN. Match each such
    client row with the next server row for the same file name.
    """
    pending = defaultdict(list)
    for row in server_rows:
        pending[row.get("file")].append(row)
    for row in client_rows:
        row["_server"] = {}
        if row.get("result") in ("verified", "integrity_fail"):
            queue = pending.get(row.get("file"))
            if queue:
                row["_server"] = queue.pop(0)
    return client_rows


def load(results, scenario):
    tag = scenario.lower()
    rows = read_csv(results / f"{tag}_client.csv")
    return join_server(rows, read_csv(results / f"{tag}_server.csv"))


def mean_std(values):
    values = list(values)
    if not values:
        return math.nan, math.nan
    if len(values) == 1:
        return values[0], 0.0
    return statistics.mean(values), statistics.stdev(values)


def group(rows, *keys):
    out = defaultdict(list)
    for row in rows:
        out[tuple(row.get(k, "") for k in keys)].append(row)
    return out


def ok(rows):
    return [r for r in rows if r.get("result") == "verified"]


def fmt(m, s, digits=2):
    if math.isnan(m):
        return "n/a"
    return f"{m:.{digits}f} ± {s:.{digits}f}"


# ---- graphs ----------------------------------------------------------------

def line_plot(ax, rows, x_key, y_key, mode):
    points = []
    for (x,), runs in sorted(group([r for r in rows if r.get("mode") == mode], x_key).items(),
                             key=lambda kv: float(kv[0][0] or 0)):
        good = ok(runs)
        if good:
            m, s = mean_std(fnum(r, y_key) for r in good)
            points.append((float(x), m, s))
    if points:
        xs, ms, ss = zip(*points)
        ax.errorbar(xs, ms, yerr=ss, capsize=4, label=MODE_LABEL[mode], **MODE_STYLE[mode])
    return points


def save(fig, out, name, notes):
    path = out / name
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    notes.append(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")


def graph1(results, out, notes):
    rows = load(results, "S2")
    if not ok(rows):
        return notes.append("Graph 1 skipped: no verified S2 runs")
    fig, ax = plt.subplots(figsize=(6, 4))
    for mode in ("sw", "gbn"):
        line_plot(ax, rows, "delay_ms", "completion_s", mode)
    ax.set(xlabel="One-way delay (ms)", ylabel="Completion time (s)",
           title="Graph 1. Completion time against delay, 1 MB, 0% loss")
    ax.grid(alpha=0.3)
    ax.legend()
    save(fig, out, "graph1_delay_completion.png", notes)


def graph2_3(results, out, notes):
    rows = load(results, "S3")
    if not ok(rows):
        return notes.append("Graphs 2 and 3 skipped: no verified S3 runs")
    for name, key, ylabel, title in (
            ("graph2_loss_goodput.png", "goodput_kbps", "Goodput (kbps)",
             "Graph 2. Goodput against loss, 1 MB, 50 ms delay"),
            ("graph3_loss_retransmissions.png", "retransmissions", "DATA retransmissions",
             "Graph 3. Retransmissions against loss, 1 MB, 50 ms delay")):
        fig, ax = plt.subplots(figsize=(6, 4))
        for mode in ("sw", "gbn"):
            line_plot(ax, rows, "loss", key, mode)
        ax.set(xlabel="Loss in each direction (%)", ylabel=ylabel, title=title)
        ax.grid(alpha=0.3)
        ax.legend()
        save(fig, out, name, notes)


def graph4(results, out, notes):
    rows = load(results, "S4")
    if not ok(rows):
        return notes.append("Graph 4 skipped: no verified S4 runs")
    fig, ax = plt.subplots(figsize=(6, 4))
    for loss, color in (("0", "#00798c"), ("5", "#edae49")):
        points = []
        for (n,), runs in group([r for r in rows if r.get("loss") == loss], "window").items():
            good = ok(runs)
            if good:
                m, s = mean_std(fnum(r, "goodput_kbps") for r in good)
                points.append((int(n), m, s))
        if points:
            points.sort()
            xs, ms, ss = zip(*points)
            ax.errorbar(xs, ms, yerr=ss, capsize=4, marker="o", color=color,
                        label=f"{loss}% loss")
    ax.set_xscale("log", base=2)
    ax.set_xticks([1, 2, 4, 8, 16, 32, 64], labels=["1", "2", "4", "8", "16", "32", "64"])
    ax.set(xlabel="Window size N", ylabel="Goodput (kbps)",
           title="Graph 4. Goodput against window, 1 MB, 50 ms delay")
    ax.grid(alpha=0.3)
    ax.legend()
    save(fig, out, "graph4_window_goodput.png", notes)


def graph5(results, out, notes):
    rows = read_csv(results / "s6_seq.csv")
    if not rows:
        return notes.append("Graph 5 skipped: results/s6_seq.csv not found")
    data = [(fnum(r, "time_s"), fnum(r, "seq")) for r in rows
            if r.get("type") == "DATA" and r.get("direction") == "c->s"]
    acks = [(fnum(r, "time_s"), fnum(r, "ack")) for r in rows
            if r.get("type") == "ACK" and r.get("direction") == "s->c"]
    fig, ax = plt.subplots(figsize=(7, 4))
    if data:
        ax.scatter(*zip(*data), s=2, color="#00798c", label="DATA sent (seq)")
    if acks:
        ax.scatter(*zip(*acks), s=2, color="#edae49", label="ACK received (ack)")
    gap = largest_gap([t for t, _ in data])
    if gap:
        ax.axvspan(gap[0], gap[1], color="#d1495b", alpha=0.12,
                   label=f"no progress {gap[1] - gap[0]:.1f} s")
        notes.append(f"Graph 5: longest gap between new DATA sequence numbers "
                     f"{gap[1] - gap[0]:.2f} s, from {gap[0]:.2f} s")
    ax.set(xlabel="Time since first packet (s)", ylabel="Sequence number",
           title="Graph 5. Sequence number against time, 10 MB, 3 s outage (S6)")
    ax.grid(alpha=0.3)
    ax.legend(markerscale=4, loc="upper left")
    save(fig, out, "graph5_s6_outage_seq.png", notes)


def largest_gap(times_of_new_seq):
    times = sorted(times_of_new_seq)
    if len(times) < 2:
        return None
    best = max(zip(times, times[1:]), key=lambda ab: ab[1] - ab[0])
    return best if best[1] - best[0] > 0.5 else None


# ---- tables ----------------------------------------------------------------

def table1(results):
    rows = load(results, "S1")
    if not rows:
        return ["Table 1 skipped: no S1 rows", ""]
    lines = ["### Table 1. S1, normal operation (no netem)", "",
             "| Mode | File | Verified | Completion (s) | Goodput (kbps) | Retransmissions |",
             "|---|---|---|---|---|---|"]
    for (mode, size), runs in sorted(group(rows, "mode", "file_size").items(),
                                     key=lambda kv: (kv[0][0] != "sw", int(kv[0][1] or 0))):
        good = ok(runs)
        lines.append(f"| {MODE_LABEL.get(mode, mode)} | {int(size) // (1 << 20)} MB "
                     f"| {len(good)}/{len(runs)} "
                     f"| {fmt(*mean_std(fnum(r, 'completion_s') for r in good))} "
                     f"| {fmt(*mean_std(fnum(r, 'goodput_kbps') for r in good), 0)} "
                     f"| {fmt(*mean_std(fnum(r, 'retransmissions') for r in good), 1)} |")
    return lines + [""]


def table2(results):
    rows = load(results, "S5")
    if not rows:
        return ["Table 2 skipped: no S5 rows", ""]
    lines = ["### Table 2. S5, two clients at once (10 MB each, 10 ms delay, 1% loss)", "",
             "| Run | Client | Result | Completion (s) | Goodput (kbps) | Retransmissions |",
             "|---|---|---|---|---|---|"]
    for row in sorted(rows, key=lambda r: (int(r.get("run") or 0), r.get("client", ""))):
        lines.append(f"| {row.get('run')} | {row.get('client')} | {row.get('result')} "
                     f"| {fnum(row, 'completion_s'):.2f} | {fnum(row, 'goodput_kbps'):.0f} "
                     f"| {fnum(row, 'retransmissions'):.0f} |")
    for client, runs in sorted(group(rows, "client").items()):
        good = ok(runs)
        lines.append(f"| mean | {client[0]} | {len(good)}/{len(runs)} verified "
                     f"| {fmt(*mean_std(fnum(r, 'completion_s') for r in good))} "
                     f"| {fmt(*mean_std(fnum(r, 'goodput_kbps') for r in good), 0)} "
                     f"| {fmt(*mean_std(fnum(r, 'retransmissions') for r in good), 1)} |")
    return lines + [""]


def table3(results):
    lines = ["### Table 3. S7 and S8, pass or fail with counters", "",
             "| Scenario | Configuration | Pass | Retransmissions | Receiver discarded "
             "(dup + out of order) | Receiver CRC failures | Notes |",
             "|---|---|---|---|---|---|---|"]
    s7 = read_csv(results / "s7_client.csv")
    for row in s7:
        after, how = s7_shutdown_to_exit(row)
        passed = row.get("result") == "aborted" and after is not None and after < 10
        lines.append(f"| S7 | {MODE_LABEL.get(row.get('mode'), row.get('mode'))}, server killed "
                     f"| {'yes' if passed else 'no'} "
                     f"| {fnum(row, 'retransmissions'):.0f} | - | - "
                     f"| {row.get('result')}: {row.get('error', '')}. "
                     f"Server shutdown to client exit {how}. "
                     f"Whole run {fnum(row, 'completion_s'):.1f} s, most of it before the kill. |")
    if not s7:
        lines.append("| S7 | (results/s7_client.csv not found) | | | | | |")
    notes = []
    if s7:
        notes += ["", "**S7 timing.** O5 allows 10 s from server shutdown to client exit, "
                  "not from the start of the upload, so `completion_s` is not the measure. "
                  "The client CSV has no shutdown timestamp. A `shutdown_to_exit_s` column is "
                  "used when present. Otherwise the time is derived from the counters: every "
                  "timeout in these runs came after the kill (ACKs flowed until then), and the "
                  "sender aborts after 20 consecutive timeouts, so the client exits about "
                  "timeouts x RTO after the server stops (up to one RTO more, plus timer "
                  "overshoot). The sender's 9 s no-progress limit caps it in any case."]
    s8 = load(results, "S8")
    for (config,), runs in sorted(group(s8, "config").items()):
        good = ok(runs)
        srv = [r["_server"] for r in good if r.get("_server")]
        lines.append(
            f"| S8 | {config} | {len(good)}/{len(runs)} "
            f"| {fmt(*mean_std(fnum(r, 'retransmissions') for r in good), 1)} "
            f"| {fmt(*mean_std(fnum(s, 'duplicates') + fnum(s, 'out_of_order') for s in srv), 1)} "
            f"| {fmt(*mean_std(fnum(s, 'crc_failures') for s in srv), 1)} | |")
    if not s8:
        lines.append("| S8 | (results/s8_client.csv not found) | | | | | |")
    corrupt = [r["_server"] for r in ok(s8) if "corrupt" in r.get("config", "") and r.get("_server")]
    if corrupt and not any(fnum(srv, "crc_failures") for srv in corrupt):
        notes += ["", f"**S8 corruption.** All {len(corrupt)} transfers with netem corruption "
                  "verified, but the receiver counted zero CRC32 failures. netem corrupts the "
                  "packet after the UDP checksum is computed, so the receiving kernel's UDP "
                  "checksum most likely drops the datagram before it reaches the application "
                  "(Linux counts these as UDP InCsumErrors), and the sender recovers it as a loss. Application-level CRC rejection is shown by "
                  "the damaged-packet test in tests/test_server.py and by `--sim-corrupt`, "
                  "which flips a bit before the socket computes the UDP checksum."]
    return lines + notes + [""]


def s7_shutdown_to_exit(row):
    """Seconds from server shutdown to client exit, and how it was obtained."""
    if row.get("shutdown_to_exit_s"):
        t = fnum(row, "shutdown_to_exit_s")
        return t, f"{t:.1f} s (measured)"
    timeouts, rto = fnum(row, "timeouts"), fnum(row, "rto", 0.3)
    if row.get("result") != "aborted" or not timeouts:
        return None, "unknown"
    low = timeouts * rto
    return low + rto, f"about {low:.1f} to {low + rto:.1f} s ({timeouts:.0f} timeouts x {rto:g} s RTO)"


def objective_checks(results):
    lines = ["### Objective checks", ""]
    total = verified = 0
    for s in ("S1", "S2", "S3", "S4", "S5", "S8"):
        rows = load(results, s)
        total += len(rows)
        verified += len(ok(rows))
    lines.append(f"- O1: {verified} of {total} transfers verified "
                 f"(SHA-256 match reported by the server).")
    log = read_csv(results / "matrix_log.csv")
    if log:
        bad = [r for r in log if r.get("hash_match") != "True"]
        lines.append(f"- O1 (runner's own hash check): {len(log) - len(bad)} of {len(log)} "
                     f"received files match the original.")
    s2 = ok(load(results, "S2"))
    sw = [fnum(r, "goodput_kbps") for r in s2 if r.get("mode") == "sw" and r.get("delay_ms") == "50"]
    gbn = [fnum(r, "goodput_kbps") for r in s2 if r.get("mode") == "gbn" and r.get("delay_ms") == "50"]
    if sw and gbn:
        ratio = statistics.mean(gbn) / statistics.mean(sw)
        lines.append(f"- O2: at 50 ms delay and 0% loss, Go-Back-N N = 16 gives "
                     f"{statistics.mean(gbn):.0f} kbps against {statistics.mean(sw):.0f} kbps "
                     f"for stop-and-wait, {ratio:.1f} times. Target at least 5: "
                     f"{'met' if ratio >= 5 else 'NOT met'}.")
    else:
        lines.append("- O2: needs S2 runs at 50 ms for both modes.")
    s5 = load(results, "S5")
    if s5:
        both = all(len([r for r in runs if r.get("result") == "verified"]) == 2
                   for runs in group(s5, "run").values())
        lines.append(f"- O3: two concurrent clients verified in every S5 run: "
                     f"{'yes' if both else 'no'}.")
    s7 = read_csv(results / "s7_client.csv")
    if s7:
        parts = []
        for row in s7:
            after, how = s7_shutdown_to_exit(row)
            parts.append(f"{MODE_LABEL.get(row.get('mode'), row.get('mode'))} {how}")
        met = all(r.get("result") == "aborted" and (s7_shutdown_to_exit(r)[0] or 99) < 10
                  for r in s7)
        lines.append(f"- O5: with the server killed the client aborted, server shutdown to "
                     f"client exit: {'; '.join(parts)}. Limit 10 s: {'met' if met else 'NOT met'}.")
    return lines + [""]


def per_config_summary(results):
    lines = ["### All configurations (mean ± std over verified runs)", "",
             "| Scenario | Config | Verified | Completion (s) | Goodput (kbps) | Retx | Timeouts |",
             "|---|---|---|---|---|---|---|"]
    for s in ("S1", "S2", "S3", "S4", "S5", "S8"):
        for (config,), runs in sorted(group(load(results, s), "config").items()):
            good = ok(runs)
            lines.append(f"| {s} | {config} | {len(good)}/{len(runs)} "
                         f"| {fmt(*mean_std(fnum(r, 'completion_s') for r in good))} "
                         f"| {fmt(*mean_std(fnum(r, 'goodput_kbps') for r in good), 0)} "
                         f"| {fmt(*mean_std(fnum(r, 'retransmissions') for r in good), 1)} "
                         f"| {fmt(*mean_std(fnum(r, 'timeouts') for r in good), 1)} |")
    return lines + [""]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=str(ROOT / "results"))
    ap.add_argument("--out", default=None, help="default: <results>/graphs")
    args = ap.parse_args(argv)
    results = Path(args.results)
    out = Path(args.out) if args.out else results / "graphs"
    out.mkdir(parents=True, exist_ok=True)

    notes = []
    graph1(results, out, notes)
    graph2_3(results, out, notes)
    graph4(results, out, notes)
    graph5(results, out, notes)

    md = ["# Results tables", "",
          "Generated by experiments/plot.py. Values are mean ± sample standard deviation "
          "over verified runs.", ""]
    md += table1(results) + table2(results) + table3(results)
    md += objective_checks(results) + per_config_summary(results)
    (out / "tables.md").write_text("\n".join(md), encoding="utf-8")
    notes.append(f"wrote {out / 'tables.md'}")
    print("\n".join(notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
