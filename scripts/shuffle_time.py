"""Recover per-run shuffle timing from the Spark event logs."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

READ_KEYS = ("Shuffle Read Metrics", "Shuffle Read Metrics (Remote)")
WRITE_KEYS = ("Shuffle Write Metrics",)
FETCH_WAIT = ("Fetch Wait Time", "Shuffle Fetch Wait Time")
WRITE_TIME = ("Shuffle Write Time", "Write Time")
READ_BYTES = ("Remote Bytes Read", "Total Bytes Read")
LOCAL_BYTES = ("Local Bytes Read",)
WRITTEN = ("Shuffle Bytes Written",)


def _first(d: dict, keys) -> float:
    for k in keys:
        if k in d:
            return float(d[k] or 0)
    return 0.0


def _sub(d: dict, keys) -> dict:
    for k in keys:
        if isinstance(d.get(k), dict):
            return d[k]
    return {}


def parse_log(path: Path) -> dict:
    """One event log file -> one row of shuffle timings."""
    app_id = ""
    tasks = 0
    fetch_wait_ms = 0.0
    write_time_ns = 0.0
    read_bytes = 0.0
    written_bytes = 0.0
    stage_shuffle_ms = 0.0
    stages_with_shuffle = 0
    unparsed = 0

    reading_stages: set[int] = set()
    stage_window: dict[int, tuple[float, float]] = {}
    stage_tasks: dict[int, int] = {}

    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                unparsed += 1
                continue
            kind = ev.get("Event", "")

            if kind == "SparkListenerApplicationStart":
                app_id = ev.get("App ID", "") or app_id

            elif kind == "SparkListenerTaskEnd":
                tasks += 1
                sid_any = ev.get("Stage ID")
                if sid_any is not None:
                    stage_tasks[int(sid_any)] = stage_tasks.get(int(sid_any), 0) + 1
                tm = ev.get("Task Metrics") or {}
                rd = _sub(tm, READ_KEYS)
                wr = _sub(tm, WRITE_KEYS)
                wait = _first(rd, FETCH_WAIT)
                fetch_wait_ms += wait
                read_bytes += _first(rd, READ_BYTES) + _first(rd, LOCAL_BYTES)
                write_time_ns += _first(wr, WRITE_TIME)
                written_bytes += _first(wr, WRITTEN)
                if wait or _first(rd, READ_BYTES) or _first(rd, LOCAL_BYTES):
                    sid = ev.get("Stage ID")
                    if sid is not None:
                        reading_stages.add(int(sid))

            elif kind == "SparkListenerStageCompleted":
                si = ev.get("Stage Info") or {}
                sid = si.get("Stage ID")
                start = si.get("Submission Time")
                end = si.get("Completion Time")
                if sid is not None and start and end:
                    stage_window[int(sid)] = (float(start), float(end))

    for sid in reading_stages:
        if sid in stage_window:
            start, end = stage_window[sid]
            stage_shuffle_ms += max(0.0, end - start)
            stages_with_shuffle += 1

    scan = [sid for sid in sorted(stage_tasks) if sid not in reading_stages]
    input_tasks = stage_tasks[scan[0]] if scan else 0

    return {
        "spark_app_id": app_id or path.name.split(".")[0],
        "event_log": path.name,
        "tasks": tasks,
        "input_tasks": input_tasks,
        "fetch_wait_ms": round(fetch_wait_ms, 1),
        "shuffle_write_ms": round(write_time_ns / 1e6, 1),
        "shuffle_stage_s": round(stage_shuffle_ms / 1000.0, 3),
        "shuffle_stages": stages_with_shuffle,
        "log_shuffle_read_bytes": int(read_bytes),
        "log_shuffle_write_bytes": int(written_bytes),
        "unparsed_lines": unparsed,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--event-logs", required=True,
                    help="directory of Spark event logs, one file per run")
    ap.add_argument("--results-dir", default=str(_ROOT / "results" / "main"))
    ap.add_argument("--out", help="default: <results-dir>/shuffle_metrics.csv")
    ap.add_argument("--probe", action="store_true",
                    help="parse one log, print what was found, write nothing")
    args = ap.parse_args()

    logs = Path(args.event_logs)
    if not logs.is_dir():
        print(f"error: {logs} is not a directory", file=sys.stderr)
        return 2
    files = sorted(p for p in logs.iterdir()
                   if p.is_file() and not p.name.startswith("."))
    if not files:
        print(f"error: no event logs under {logs}", file=sys.stderr)
        return 2

    if args.probe:
        row = parse_log(files[0])
        print(f"probed {files[0].name}")
        for k, v in row.items():
            print(f"  {k:26s} {v}")
        if row["tasks"] == 0:
            print("\n  !! no SparkListenerTaskEnd events were parsed.")
            print("     The file may be compressed or in another format;")
            print("     send one log to the code owner before downloading all.")
            return 1
        print("\nlooks parseable. Run again without --probe.")
        return 0

    rows = [parse_log(p) for p in files]
    by_app = {r["spark_app_id"]: r for r in rows if r["spark_app_id"]}
    print(f"parsed {len(rows)} event log(s), {len(by_app)} distinct app ids")

    runs_path = Path(args.results_dir) / "runs.csv"
    if not runs_path.exists():
        print(f"error: {runs_path} not found", file=sys.stderr)
        return 2
    runs = list(csv.DictReader(runs_path.open(newline="", encoding="utf-8")))

    joined, missing = [], []
    for r in runs:
        hit = by_app.get(r.get("spark_app_id", ""))
        if not hit:
            missing.append(r["run_id"])
            continue
        joined.append({
            "run_id": r["run_id"],
            "phase": r["phase"],
            "app": r["app"],
            "dataset_size_gb": r["dataset_size_gb"],
            "config": r["config"],
            "storage_codec": r["storage_codec"],
            "shuffle_codec": r["shuffle_codec"],
            "bw_limit_mbit": r["bw_limit_mbit"],
            "rep": r["rep"],
            "duration_s": r["duration_s"],
            **{k: hit[k] for k in ("fetch_wait_ms", "shuffle_write_ms",
                                   "shuffle_stage_s", "shuffle_stages",
                                   "tasks", "input_tasks",
                                   "log_shuffle_read_bytes",
                                   "log_shuffle_write_bytes", "event_log")},
        })

    print(f"joined {len(joined)} of {len(runs)} runs")
    if missing:
        print(f"  {len(missing)} run(s) had no matching event log, "
              f"first few: {', '.join(missing[:5])}")
    if not joined:
        print("error: nothing joined: the app ids do not match", file=sys.stderr)
        return 1

    out = Path(args.out) if args.out else Path(args.results_dir) / "shuffle_metrics.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(joined[0]))
        w.writeheader()
        w.writerows(joined)
    print(f"wrote {out}")

    bad = [j for j in joined if int(j["tasks"]) == 0]
    if bad:
        print(f"warning: {len(bad)} run(s) parsed zero tasks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
