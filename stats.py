"""Transfer counters and CSV output for the client and server."""

import csv
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Stats:
    packets_sent: int = 0
    retransmissions: int = 0
    timeouts: int = 0
    duplicates: int = 0
    dup_acks: int = 0
    crc_failures: int = 0


def goodput_kbps(byte_count, seconds):
    return byte_count * 8 / (seconds * 1000) if seconds > 0 else 0.0


@contextmanager
def _csv_lock(path):
    # The CSV can be replaced during schema expansion. Lock a stable sibling
    # so parallel writers always acquire the same lock.
    with path.with_name(path.name + ".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


def append_csv(path, row):
    """Append one row, preserving column order and adding newly seen tags."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _csv_lock(path):
        columns = []
        if path.is_file():
            with path.open(encoding="utf-8", newline="") as source:
                columns = next(csv.reader(source), [])

        fields = columns + [key for key in row if key not in columns]
        if columns and fields != columns:
            _add_columns(path, fields, row)
            return

        with path.open("a+", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            if not columns:
                writer.writeheader()
            elif output.tell() and not _ends_with_newline(path):
                output.write("\r\n")
            writer.writerow(row)


def _ends_with_newline(path):
    with path.open("rb") as source:
        source.seek(-1, os.SEEK_END)
        return source.read(1) in (b"\n", b"\r")


def _add_columns(path, fields, row):
    """Replace the CSV atomically when past rows need blank tag values."""
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            with path.open(encoding="utf-8", newline="") as source:
                writer.writerows(csv.DictReader(source))
            writer.writerow(row)
            output.close()
            # NamedTemporaryFile creates the file as 0600. Give the CSV the usual
            # 0644 so a run under sudo leaves it readable by the normal user.
            os.chmod(temporary, 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
