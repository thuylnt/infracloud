"""Canonical CSV schemas for the InfraCloud compression study."""

from __future__ import annotations

import csv
import hashlib
import os
import platform
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

SCHEMA_VERSION = "1.5.0"

CODECS = ("none", "snappy", "lz4", "gzip", "zstd")

SHUFFLE_CODECS = ("none", "snappy", "lz4", "zstd")

APPS = ("a1_io", "a2_cpu", "a3_balanced")
CONFIGS = ("C0", "C1", "C2", "C3")
PHASES = ("micro", "S0", "S1", "S2", "S3")
DATA_PROFILES = ("log", "repetitive", "random")

CONFIG_MATRIX = {
    "C0": (False, False),
    "C1": (True, False),
    "C2": (False, True),
    "C3": (True, True),
}

MICRO_COLUMNS: Sequence[str] = (
    "run_id",
    "schema_version",
    "ts_utc",
    "host",
    "cpu_model",
    "backend",
    "phase",
    "scenario",
    "data_profile",
    "sample_bytes",
    "codec",
    "level",
    "rep",
    "compressed_bytes",
    "ratio",
    "comp_wall_s",
    "comp_cpu_s",
    "decomp_wall_s",
    "decomp_cpu_s",
    "comp_mibps",
    "decomp_mibps",
    "comp_cpu_s_per_gib",
    "decomp_cpu_s_per_gib",
    "roundtrip_ok",
)

RUN_COLUMNS: Sequence[str] = (
    "run_id",
    "schema_version",
    "ts_start_utc",
    "ts_end_utc",
    "phase",
    "scenario_tag",
    "app",
    "dataset_size_gb",
    "input_path",
    "storage_codec",
    "storage_level",
    "shuffle_compress",
    "shuffle_codec",
    "config",
    "bw_limit_mbit",
    "rep",
    "sig_rules",
    "status",
    "error",
    "duration_s",
    "verify_s",
    "spark_app_id",
    "input_bytes_read",
    "output_bytes_written",
    "shuffle_read_bytes",
    "shuffle_write_bytes",
    "shuffle_read_records",
    "shuffle_write_records",
    "executor_cpu_time_ns",
    "executor_run_time_ms",
    "jvm_gc_time_ms",
    "peak_execution_memory",
    "result_checksum",
    "num_executors",
    "executor_cores",
    "executor_memory",
    "dfs_replication",
    "spark_version",
    "cluster",
    "git_commit",
    "notes",
)

SYSMETRIC_COLUMNS: Sequence[str] = (
    "ts_utc",
    "host",
    "cpu_cores",
    "cpu_usr_pct",
    "cpu_sys_pct",
    "cpu_iowait_pct",
    "cpu_steal_pct",
    "cpu_idle_pct",
    "disk_read_bytes_s",
    "disk_write_bytes_s",
    "net_rx_bytes_s",
    "net_tx_bytes_s",
    "mem_used_bytes",
)

RUN_METRIC_COLUMNS: Sequence[str] = (
    "run_id",
    "host",
    "samples",
    "window_s",
    "coverage",
    "cpu_seconds",
    "cpu_pct_mean",
    "cpu_pct_p95",
    "iowait_pct_mean",
    "steal_pct_mean",
    "disk_read_bytes",
    "disk_write_bytes",
    "net_rx_bytes",
    "net_tx_bytes",
    "mem_used_bytes_peak",
)

DATASET_COLUMNS: Sequence[str] = (
    "ts_utc",
    "schema_version",
    "host",
    "path",
    "codec",
    "profile",
    "nominal_size_gb",
    "bytes",
    "files",
    "part_mb",
    "entropy_hex_chars",
    "seed",
)

TABLES = {
    "micro_results": MICRO_COLUMNS,
    "runs": RUN_COLUMNS,
    "sysmetrics": SYSMETRIC_COLUMNS,
    "run_metrics": RUN_METRIC_COLUMNS,
    "datasets": DATASET_COLUMNS,
}


def utc_now() -> str:
    """ISO-8601 UTC timestamp, second resolution, 'Z' suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_run_id(**key_fields) -> str:
    """Deterministic 12-hex-char id derived from the run's key fields."""
    payload = "|".join(f"{k}={key_fields[k]}" for k in sorted(key_fields))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def cpu_model() -> str:
    """Best-effort CPU name, recorded so laptop and EC2 numbers never get mixed."""
    try:
        system = platform.system()
        if system == "Linux":
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
        elif system == "Windows":
            return os.environ.get("PROCESSOR_IDENTIFIER", "") or platform.processor()
        elif system == "Darwin":
            return subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip()
    except Exception:
        pass
    return platform.processor() or "unknown"


def git_commit() -> str:
    """Short commit of the working tree, or '' outside a repo."""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except Exception:
        return ""


def hostname() -> str:
    return socket.gethostname()


class CsvWriter:
    """Append-only, schema-checked CSV writer."""

    def __init__(self, path: str | os.PathLike, columns: Sequence[str]):
        self.path = Path(path)
        self.columns = tuple(columns)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists() or self.path.stat().st_size == 0:
            with self.path.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(self.columns)
        else:
            self._check_header()

    def _check_header(self) -> None:
        with self.path.open("r", newline="", encoding="utf-8") as fh:
            found = next(csv.reader(fh), [])
        if tuple(found) != self.columns:
            raise ValueError(
                f"{self.path} has an incompatible header.\n"
                f"  on disk : {found}\n"
                f"  expected: {list(self.columns)}\n"
                "Move the old file aside rather than mixing schema versions."
            )

    def append(self, row: dict) -> None:
        unknown = set(row) - set(self.columns)
        if unknown:
            raise KeyError(f"columns not in schema: {sorted(unknown)}")
        out = []
        for col in self.columns:
            val = row.get(col, "")
            if val is None:
                val = ""
            elif isinstance(val, bool):
                val = "true" if val else "false"
            elif isinstance(val, float):
                val = f"{val:.6g}"
            out.append(val)
        with self.path.open("a", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow(out)

    def rows(self) -> list[dict]:
        """Every row currently in the file, in order."""
        if not self.path.exists():
            return []
        with self.path.open("r", newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def existing_ids(self, column: str = "run_id", only_ok: bool = False) -> set:
        """Ids already present, the basis of resumability."""
        rows = self.rows()
        if not rows or column not in rows[0]:
            return set()
        if not only_ok or "status" not in rows[0]:
            return {r[column] for r in rows if r.get(column)}
        return {r[column] for r in dedupe_runs(rows)
                if r.get(column) and r.get("status") == "ok"}


def dedupe_runs(rows, column: str = "run_id") -> list:
    """One row per run_id: the last successful one, else the last one at all."""
    best: dict = {}
    for row in rows:
        key = row.get(column)
        if not key:
            continue
        prev = best.get(key)
        if prev is None or prev.get("status") != "ok" or row.get("status") == "ok":
            best[key] = row
    return list(best.values())


def open_table(results_dir: str | os.PathLike, table: str) -> CsvWriter:
    """CsvWriter for one of the four canonical tables."""
    if table not in TABLES:
        raise KeyError(f"unknown table {table!r}; expected one of {sorted(TABLES)}")
    return CsvWriter(Path(results_dir) / f"{table}.csv", TABLES[table])


def env_stamp(columns: Sequence[str] | None = None) -> dict:
    """Environment columns shared by every table that records them."""
    stamp = {
        "schema_version": SCHEMA_VERSION,
        "host": hostname(),
        "cpu_model": cpu_model(),
        "ts_utc": utc_now(),
    }
    if columns is None:
        return stamp
    return {k: v for k, v in stamp.items() if k in set(columns)}
