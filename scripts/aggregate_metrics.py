"""Fold the per-node time series onto each run's time window."""

from __future__ import annotations

import argparse
import bisect
import csv
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from common import schema  # noqa: E402

CLUSTER = "__cluster__"


def parse_ts(value: str) -> float | None:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%dT%H:%M:%SZ") \
            .replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, AttributeError):
        return None


def fnum(value: str):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def p95(values: list[float]):
    if not values:
        return ""
    s = sorted(values)
    k = 0.95 * (len(s) - 1)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def sysmetric_files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            out += sorted(p.glob("sysmetrics*.csv"))
        elif p.exists():
            out.append(p)
        else:
            out += sorted(Path().glob(raw))
    return out


def load_series(files: list[Path], nominal: float | None):
    """{host: (times[], samples[])}, sorted by time, with a dt per sample."""
    raw: dict[str, list[dict]] = {}
    for path in files:
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                t = parse_ts(row.get("ts_utc", ""))
                if t is None:
                    continue
                raw.setdefault(row.get("host", "?"), []).append({"t": t, **row})

    deltas: list[float] = []
    for rows in raw.values():
        rows.sort(key=lambda r: r["t"])
        deltas += [b["t"] - a["t"] for a, b in zip(rows, rows[1:])
                   if 0 < b["t"] - a["t"] < 60]
    interval = nominal or (statistics.median(deltas) if deltas else 1.0)

    series = {}
    for host, rows in raw.items():
        prev_t = None
        for row in rows:
            dt = interval if prev_t is None else row["t"] - prev_t
            row["dt"] = dt if 0 < dt <= 2 * interval else interval
            prev_t = row["t"]
        series[host] = ([r["t"] for r in rows], rows)
    return series, interval


def aggregate_host(rows: list[dict], window_s: float) -> dict:
    sampled_s = sum(r["dt"] for r in rows)
    cores = fnum(rows[0].get("cpu_cores", "")) or 1.0

    cpu_s = 0.0
    busy_vals: list[float] = []
    w_busy = w_io = w_steal = w_total = 0.0
    sums = {"disk_read": 0.0, "disk_write": 0.0, "net_rx": 0.0, "net_tx": 0.0}
    mem_peak = 0.0

    for r in rows:
        dt = r["dt"]
        usr, sysp = fnum(r.get("cpu_usr_pct", "")), fnum(r.get("cpu_sys_pct", ""))
        if usr is not None and sysp is not None:
            busy = usr + sysp
            busy_vals.append(busy)
            cpu_s += busy / 100.0 * cores * dt
            w_busy += busy * dt
            w_io += (fnum(r.get("cpu_iowait_pct", "")) or 0.0) * dt
            w_steal += (fnum(r.get("cpu_steal_pct", "")) or 0.0) * dt
            w_total += dt
        for key, col in (("disk_read", "disk_read_bytes_s"),
                         ("disk_write", "disk_write_bytes_s"),
                         ("net_rx", "net_rx_bytes_s"),
                         ("net_tx", "net_tx_bytes_s")):
            sums[key] += (fnum(r.get(col, "")) or 0.0) * dt
        mem_peak = max(mem_peak, fnum(r.get("mem_used_bytes", "")) or 0.0)

    return {
        "samples": len(rows),
        "window_s": round(window_s, 3),
        "coverage": round(sampled_s / window_s, 3) if window_s > 0 else "",
        "cpu_seconds": cpu_s,
        "cpu_pct_mean": (w_busy / w_total) if w_total else "",
        "cpu_pct_p95": p95(busy_vals),
        "iowait_pct_mean": (w_io / w_total) if w_total else "",
        "steal_pct_mean": (w_steal / w_total) if w_total else "",
        "disk_read_bytes": round(sums["disk_read"]),
        "disk_write_bytes": round(sums["disk_write"]),
        "net_rx_bytes": round(sums["net_rx"]),
        "net_tx_bytes": round(sums["net_tx"]),
        "mem_used_bytes_peak": round(mem_peak),
        "_busy_vals": busy_vals,
    }


def aggregate_cluster(per_host: dict[str, dict], window_s: float) -> dict:
    hosts = list(per_host.values())
    total_samples = sum(h["samples"] for h in hosts)
    pooled = [v for h in hosts for v in h["_busy_vals"]]

    def weighted(field: str):
        num = sum(h[field] * h["samples"] for h in hosts
                  if isinstance(h[field], float))
        den = sum(h["samples"] for h in hosts if isinstance(h[field], float))
        return (num / den) if den else ""

    return {
        "samples": total_samples,
        "window_s": round(window_s, 3),
        "coverage": min((h["coverage"] for h in hosts
                         if isinstance(h["coverage"], float)), default=""),
        "cpu_seconds": sum(h["cpu_seconds"] for h in hosts),
        "cpu_pct_mean": weighted("cpu_pct_mean"),
        "cpu_pct_p95": p95(pooled),
        "iowait_pct_mean": weighted("iowait_pct_mean"),
        "steal_pct_mean": weighted("steal_pct_mean"),
        "disk_read_bytes": sum(h["disk_read_bytes"] for h in hosts),
        "disk_write_bytes": sum(h["disk_write_bytes"] for h in hosts),
        "net_rx_bytes": sum(h["net_rx_bytes"] for h in hosts),
        "net_tx_bytes": sum(h["net_tx_bytes"] for h in hosts),
        "mem_used_bytes_peak": sum(h["mem_used_bytes_peak"] for h in hosts),
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results-dir", default=str(_ROOT / "results" / "main"),
                    help="holds runs.csv; run_metrics.csv is written here")
    ap.add_argument("--sysmetrics", nargs="+", required=True,
                    help="sysmetrics CSV files, or directories holding them")
    ap.add_argument("--interval", type=float,
                    help="sampling interval in seconds; inferred when omitted")
    ap.add_argument("--rerun", action="store_true",
                    help="recompute runs already present in run_metrics.csv")
    ap.add_argument("--min-coverage", type=float, default=0.9,
                    help="warn below this fraction of the window (default 0.9)")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()

    results = Path(args.results_dir)
    runs_path = results / "runs.csv"
    if not runs_path.exists():
        print(f"error: {runs_path} not found", file=sys.stderr)
        return 2

    files = sysmetric_files(args.sysmetrics)
    if not files:
        print(f"error: no sysmetrics files matched {args.sysmetrics}",
              file=sys.stderr)
        return 2
    series, interval = load_series(files, args.interval)
    print(f"sysmetrics: {len(files)} file(s), {len(series)} host(s), "
          f"interval {interval:g}s  [{', '.join(sorted(series))}]")

    with runs_path.open(newline="", encoding="utf-8") as fh:
        runs = list(csv.DictReader(fh))
    deduped = schema.dedupe_runs(runs)
    if len(deduped) < len(runs):
        print(f"runs.csv  : {len(runs)} rows -> {len(deduped)} runs "
              f"({len(runs) - len(deduped)} superseded by a retry)")
    runs = deduped

    rm_path = results / "run_metrics.csv"
    if args.rerun and rm_path.exists():
        rm_path.unlink()
        print(f"--rerun: discarded the previous {rm_path.name}")

    writer = schema.open_table(results, "run_metrics")
    done = set() if args.rerun else writer.existing_ids()

    written = skipped = 0
    no_data: list[str] = []
    thin: list[tuple[str, float]] = []
    stolen: list[tuple[str, float]] = []
    rows_out: list[tuple[str, dict]] = []

    for run in runs:
        run_id = run.get("run_id", "")
        if not run_id or run_id in done:
            skipped += 1
            continue
        t0, t1 = parse_ts(run.get("ts_start_utc", "")), parse_ts(run.get("ts_end_utc", ""))
        if t0 is None or t1 is None or t1 <= t0:
            no_data.append(f"{run_id} (no usable time window)")
            continue
        window_s = t1 - t0

        per_host: dict[str, dict] = {}
        for host, (times, rows) in series.items():
            lo = bisect.bisect_right(times, t0)
            hi = bisect.bisect_right(times, t1)
            if hi > lo:
                per_host[host] = aggregate_host(rows[lo:hi], window_s)

        if not per_host:
            no_data.append(run_id)
            continue

        cluster = aggregate_cluster(per_host, window_s)
        for host, agg in sorted(per_host.items()):
            agg.pop("_busy_vals", None)
            rows_out.append((run_id, {"run_id": run_id, "host": host, **agg}))
        rows_out.append((run_id, {"run_id": run_id, "host": CLUSTER, **cluster}))

        cov = cluster["coverage"]
        if isinstance(cov, float) and cov < args.min_coverage:
            thin.append((run_id, cov))
        steal = cluster["steal_pct_mean"]
        if isinstance(steal, float) and steal > 1.0:
            stolen.append((run_id, steal))
        written += 1

    for _, row in rows_out:
        writer.append(row)

    print(f"runs        : {len(runs)}")
    print(f"aggregated  : {written}" + (f"   (skipped {skipped} already done)"
                                        if skipped else ""))
    print(f"rows written: {len(rows_out)} -> {results / 'run_metrics.csv'}")

    if no_data:
        print(f"\n  {len(no_data)} run(s) have NO monitoring data at all:")
        for item in no_data[:10]:
            print(f"    {item}")
        print("    -> the collector was not running, or the node clocks "
              "disagree with the driver's")
    if thin:
        print(f"\n  {len(thin)} run(s) below {args.min_coverage:.0%} coverage "
              "-- integrals understated, do not plot as complete:")
        for run_id, cov in thin[:10]:
            print(f"    {run_id}  coverage={cov:.0%}")
    if stolen:
        print(f"\n  {len(stolen)} run(s) with CPU steal above 1%: the "
              "hypervisor took time away, timings are disturbed:")
        for run_id, steal in stolen[:10]:
            print(f"    {run_id}  steal={steal:.1f}%")
    if not (no_data or thin or stolen):
        print("\nevery run is fully covered by monitoring data.")

    if args.summary:
        print(f"\n{'run_id':14} {'cov':>5} {'cpu_s':>9} {'disk_r':>10} "
              f"{'disk_w':>10} {'net_tx':>10} {'cpu%':>6}")
        for run_id, row in rows_out:
            if row["host"] != CLUSTER:
                continue
            gib = lambda v: f"{v / 2**30:.2f}G"  # noqa: E731
            cpu = row["cpu_pct_mean"]
            print(f"{run_id:14} {row['coverage']:>5} {row['cpu_seconds']:>9.1f} "
                  f"{gib(row['disk_read_bytes']):>10} "
                  f"{gib(row['disk_write_bytes']):>10} "
                  f"{gib(row['net_tx_bytes']):>10} "
                  f"{(f'{cpu:.1f}' if isinstance(cpu, float) else ''):>6}")

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
