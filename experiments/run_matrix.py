"""Run the test matrix (report Section 7.2) in the Linux VM, 5 runs per configuration.

Run from the repository root as root (netem and namespaces need it):

    sudo python3 experiments/run_matrix.py S1 S8          # correctness
    sudo python3 experiments/run_matrix.py S2 S3 S5       # Asad's sweeps
    sudo python3 experiments/run_matrix.py S4             # Basim's window sweep
    sudo python3 experiments/run_matrix.py all --runs 3   # everything, fewer runs
    python3 experiments/run_matrix.py S2 --dry-run        # print the plan only

Each single-client run goes through experiments/run_transfer.sh, which sets
netem on both ends of the veth link, runs client.py with --tag scenario=Sx and
clears netem afterwards. S5 sets netem once and starts two clients together.

Every scenario writes results/<sx>_client.csv (one row per client run) and
results/<sx>_server.csv (one row per finished transfer). The runner also
checks the received file's SHA-256 itself and appends a line per run to
results/matrix_log.csv.

A run that already has a verified row in the client CSV is skipped, so an
interrupted matrix can be restarted with the same command. Use --fresh to
run everything again.
"""

import argparse
import csv
import hashlib
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPERIMENTS = ROOT / "experiments"
sys.path.insert(0, str(ROOT))

import stats  # noqa: E402

SERVER_IP = "10.200.1.2"
CLIENT_NS = "rft-client"
SERVER_NS = "rft-server"

FILES = {"1mb": 1 << 20, "10mb": 10 << 20}
MODES = (("sw", 1), ("gbn", 16))


@dataclass
class Config:
    scenario: str
    config: str            # unique name inside the scenario, e.g. sw_d50_l5
    file: str              # key of FILES
    mode: str
    window: int
    delay_ms: float = 0
    loss: float = 0
    duplicate: float = 0
    reorder: float = 0
    corrupt: float = 0
    clients: int = 1
    tags: dict = field(default_factory=dict)

    def netem(self):
        return {"DELAY_MS": self.delay_ms, "LOSS": self.loss, "DUPLICATE": self.duplicate,
                "REORDER": self.reorder, "CORRUPT": self.corrupt}


def num(x):
    return f"{x:g}"


def scenario_configs(name):
    out = []
    if name == "S1":       # normal operation, no netem
        for f in ("1mb", "10mb"):
            for mode, n in MODES:
                out.append(Config("S1", f"{mode}_{f}", f, mode, n))
    elif name == "S2":     # delay sweep, 0% loss
        for d in (10, 50, 100):
            for mode, n in MODES:
                out.append(Config("S2", f"{mode}_d{d}", "1mb", mode, n, delay_ms=d))
    elif name == "S3":     # loss sweep at 50 ms one-way delay
        for loss in (0, 1, 5, 10):
            for mode, n in MODES:
                out.append(Config("S3", f"{mode}_l{loss}", "1mb", mode, n,
                                  delay_ms=50, loss=loss))
    elif name == "S4":     # window sweep at 50 ms, 0% and 5% loss
        for loss in (0, 5):
            for n in (1, 2, 4, 8, 16, 32, 64):
                out.append(Config("S4", f"gbn_n{n}_l{loss}", "1mb", "gbn", n,
                                  delay_ms=50, loss=loss))
    elif name == "S5":     # two clients at once
        out.append(Config("S5", "gbn_2clients", "10mb", "gbn", 16,
                          delay_ms=10, loss=1, clients=2))
    elif name == "S8":     # duplication, reordering, corruption, each with 10 ms delay
        for kind, pct in (("duplicate", 5), ("reorder", 25), ("corrupt", 1)):
            for mode, n in MODES:
                c = Config("S8", f"{mode}_{kind}{pct}", "1mb", mode, n, delay_ms=10)
                setattr(c, kind, pct)
                out.append(c)
    else:
        raise ValueError(f"unknown scenario {name} (S6 and S7 are run by hand)")
    return out


ALL = ("S1", "S2", "S3", "S4", "S5", "S8")


# ---- helpers ---------------------------------------------------------------

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def make_test_files(testdir):
    testdir.mkdir(exist_ok=True)
    paths = {}
    for key, size in FILES.items():
        for suffix in ("", "_b"):      # _b is the second client's file in S5
            path = testdir / f"{key}{suffix}.bin"
            if not path.is_file() or path.stat().st_size != size:
                with open(path, "wb") as f:
                    f.write(os.urandom(size))
            paths[key + suffix] = path
    return paths


def done_runs(csv_path):
    """(config, run, client) triples that already have a verified row."""
    done = set()
    if not csv_path.is_file():
        return done
    with open(csv_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("result") == "verified":
                done.add((row.get("config"), row.get("run"), row.get("client", "1")))
    return done


def sh(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def ensure_link():
    if not Path(f"/run/netns/{CLIENT_NS}").exists():
        print("creating namespaces and veth link")
        sh(["bash", str(EXPERIMENTS / "setup_net.sh"), "up"])


def set_netem(cfg=None):
    if cfg is None:
        sh(["bash", str(EXPERIMENTS / "set_netem.sh"), "--clear"])
    else:
        n = cfg.netem()
        sh(["bash", str(EXPERIMENTS / "set_netem.sh"),
            "--delay-ms", num(n["DELAY_MS"]), "--loss", num(n["LOSS"]),
            "--duplicate", num(n["DUPLICATE"]), "--reorder", num(n["REORDER"]),
            "--corrupt", num(n["CORRUPT"])])


class ServerProcess:
    def __init__(self, port, received, csv_path, log_path):
        self.cmd = ["ip", "netns", "exec", SERVER_NS, sys.executable, str(ROOT / "server.py"),
                    "--host", SERVER_IP, "--port", str(port), "--out", str(received),
                    "--csv", str(csv_path)]
        self.log_path = log_path
        self.proc = None

    def __enter__(self):
        self.log = open(self.log_path, "a", encoding="utf-8")
        self.proc = subprocess.Popen(self.cmd, stdout=self.log, stderr=subprocess.STDOUT,
                                     cwd=ROOT)
        time.sleep(1.0)
        if self.proc.poll() is not None:
            raise RuntimeError(f"server exited at once, see {self.log_path}")
        return self

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()


def client_cmd(cfg, path, csv_path, port, rto, run, client_no, direct):
    args = [str(path), str(csv_path)] if not direct else []
    opts = ["--port", str(port), "--mode", cfg.mode, "--window", str(cfg.window),
            "--rto", num(rto), "-q",
            "--tag", f"scenario={cfg.scenario}", "--tag", f"config={cfg.config}",
            "--tag", f"run={run}", "--tag", f"client={client_no}"]
    if not direct:
        # run_transfer.sh sets and clears netem and adds the netem tags itself.
        return ["bash", str(EXPERIMENTS / "run_transfer.sh"), *args, *opts]
    n = cfg.netem()
    return ["ip", "netns", "exec", CLIENT_NS, sys.executable, str(ROOT / "client.py"),
            str(path), *opts, "--server", SERVER_IP, "--csv", str(csv_path),
            "--tag", f"delay_ms={num(n['DELAY_MS'])}", "--tag", f"loss={num(n['LOSS'])}",
            "--tag", f"duplicate={num(n['DUPLICATE'])}", "--tag", f"reorder={num(n['REORDER'])}",
            "--tag", f"corrupt={num(n['CORRUPT'])}"]


# ---- runner ----------------------------------------------------------------

def run_scenario(name, args, files, results):
    configs = scenario_configs(name)
    tag = name.lower()
    client_csv = results / f"{tag}_client.csv"
    server_csv = results / f"{tag}_server.csv"
    log_csv = results / "matrix_log.csv"
    received = ROOT / "received" / tag
    done = set() if args.fresh else done_runs(client_csv)

    todo = [(c, r) for c in configs for r in range(1, args.runs + 1)
            if not all((c.config, str(r), str(k)) in done for k in range(1, c.clients + 1))]
    print(f"\n=== {name}: {len(configs)} configurations x {args.runs} runs, "
          f"{len(todo)} to do ===", flush=True)
    if args.dry_run:
        for c, r in todo:
            for k in range(1, c.clients + 1):
                f = files[c.file + ("_b" if k == 2 else "")]
                print("  " + " ".join(client_cmd(c, f, client_csv, args.port, args.rto,
                                                 r, k, c.clients > 1)))
        return 0
    if not todo:
        return 0

    received.mkdir(parents=True, exist_ok=True)
    failures = 0
    with ServerProcess(args.port, received, server_csv, results / f"{tag}_server.log"):
        for i, (cfg, run) in enumerate(todo, 1):
            t0 = time.monotonic()
            paths = [files[cfg.file + ("_b" if k == 2 else "")]
                     for k in range(1, cfg.clients + 1)]
            if cfg.clients == 1:
                cmd = client_cmd(cfg, paths[0], client_csv, args.port, args.rto, run, 1, False)
                procs = [subprocess.Popen(cmd, env={**os.environ, **{k: num(v) for k, v in
                                                                      cfg.netem().items()}},
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          text=True, cwd=ROOT)]
            else:
                set_netem(cfg)
                procs = [subprocess.Popen(client_cmd(cfg, path, client_csv, args.port,
                                                     args.rto, run, k, True),
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          text=True, cwd=ROOT)
                         for k, path in enumerate(paths, 1)]
            outputs, codes = [], []
            for proc in procs:
                try:
                    out, _ = proc.communicate(timeout=args.timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    out, _ = proc.communicate()
                    out += "\nkilled by run_matrix timeout"
                outputs.append(out.strip().splitlines()[-1] if out.strip() else "")
                codes.append(proc.returncode)
            if cfg.clients > 1:
                set_netem(None)

            time.sleep(0.5)   # let the server write the file and its CSV row
            for k, path in enumerate(paths, 1):
                got = received / path.name
                match = got.is_file() and sha256_file(got) == sha256_file(path)
                ok = codes[k - 1] == 0 and match
                failures += not ok
                stats.append_csv(log_csv, {
                    "time": datetime.now().isoformat(timespec="seconds"),
                    "scenario": cfg.scenario, "config": cfg.config, "run": run, "client": k,
                    "exit_code": codes[k - 1], "hash_match": match,
                    "seconds": round(time.monotonic() - t0, 1), "last_line": outputs[k - 1],
                })
                print(f"[{i}/{len(todo)}] {name} {cfg.config} run {run}"
                      f"{f' client {k}' if cfg.clients > 1 else ''}: "
                      f"{'OK' if ok else 'FAIL'}  {outputs[k - 1]}", flush=True)
            time.sleep(args.gap)
    return failures


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="+", metavar="SCENARIO",
                    help="S1 S2 S3 S4 S5 S8, or 'all'")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--rto", type=float, default=0.3)
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--timeout", type=float, default=1800,
                    help="kill a client run after this many seconds")
    ap.add_argument("--gap", type=float, default=1.0, help="pause between runs, seconds")
    ap.add_argument("--results", default=str(ROOT / "results"))
    ap.add_argument("--fresh", action="store_true", help="ignore rows already in the CSVs")
    ap.add_argument("--dry-run", action="store_true", help="print the commands only")
    args = ap.parse_args(argv)

    names = []
    for s in args.scenarios:
        names.extend(ALL if s.lower() == "all" else [s.upper()])
    for s in names:
        scenario_configs(s)            # fail early on a bad name

    results = Path(args.results)
    results.mkdir(exist_ok=True)
    files = make_test_files(ROOT / "testfiles") if not args.dry_run else \
        {k + s: ROOT / "testfiles" / f"{k}{s}.bin" for k in FILES for s in ("", "_b")}

    if not args.dry_run:
        if os.name != "posix" or os.geteuid() != 0:
            ap.error("run as root inside the Linux VM (sudo python3 ...), or use --dry-run")
        ensure_link()
        set_netem(None)

    failures = 0
    t0 = time.monotonic()
    try:
        for name in names:
            failures += run_scenario(name, args, files, results)
    finally:
        if not args.dry_run:
            set_netem(None)
            # Files written as root: hand them back to the user who ran sudo.
            uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
            if uid and gid:
                for path in [results, *results.iterdir(), ROOT / "received", ROOT / "testfiles"]:
                    for p in ([path] + (list(path.rglob("*")) if path.is_dir() else [])):
                        try:
                            os.chown(p, int(uid), int(gid))
                        except OSError:
                            pass
    if not args.dry_run:
        print(f"\nfinished in {(time.monotonic() - t0) / 60:.1f} min, {failures} failed runs")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
