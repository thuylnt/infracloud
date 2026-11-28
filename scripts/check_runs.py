"""Validate runs.csv before anyone plots anything."""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from common import schema  # noqa: E402


def load(path: str) -> tuple[list[dict], int]:
    """Rows that count, plus how many were superseded by a later retry."""
    with open(path, newline="", encoding="utf-8") as fh:
        raw = list(csv.DictReader(fh))
    rows = schema.dedupe_runs(raw)
    return rows, len(raw) - len(rows)


def check_status(rows) -> int:
    failed = [r for r in rows if r["status"] != "ok"]
    print(f"runs        : {len(rows)}  ({len(failed)} failed)")
    for r in failed[:10]:
        print(f"  FAILED {r['run_id']}  {r['app']:12} {r['config']} "
              f"{r['storage_codec']:7} -> {r['error'][:70]}")
    if len(failed) > 10:
        print(f"  ... and {len(failed) - 10} more")
    return len(failed)


def check_checksums(rows) -> int:
    """The transparency guard. Any mismatch invalidates the affected group."""
    groups = defaultdict(set)
    for r in rows:
        if r["status"] != "ok" or not r["result_checksum"]:
            continue
        groups[(r["app"], r["dataset_size_gb"])].add(r["result_checksum"])

    bad = {k: v for k, v in groups.items() if len(v) > 1}
    print(f"\nchecksum groups : {len(groups)}  ({len(bad)} inconsistent)")
    for (app, size), sums in bad.items():
        print(f"  MISMATCH {app} @ {size} GiB -> {len(sums)} distinct checksums")
        for r in rows:
            if (r["app"], r["dataset_size_gb"]) == (app, size) and r["status"] == "ok":
                print(f"      {r['result_checksum']}  storage={r['storage_codec']:7} "
                      f"shuffle={r['shuffle_codec']:7} config={r['config']}")
    if not bad and groups:
        print("  all identical, compression is transparent and timings are comparable")
    return len(bad)


def check_variability(rows, warn_cv: float = 0.15) -> int:
    """Coefficient of variation per configuration, across repetitions."""
    groups = defaultdict(list)
    for r in rows:
        if r["status"] != "ok":
            continue
        key = (r["phase"], r["app"], r["dataset_size_gb"], r["config"],
               r["storage_codec"], r["shuffle_codec"], r["bw_limit_mbit"])
        groups[key].append(float(r["duration_s"]))

    singles = [k for k, v in groups.items() if len(v) < 2]
    noisy = []
    for key, vals in groups.items():
        if len(vals) < 2:
            continue
        mean = statistics.mean(vals)
        cv = statistics.stdev(vals) / mean if mean else 0.0
        if cv > warn_cv:
            noisy.append((cv, key, mean, vals))

    print(f"\nconfigurations  : {len(groups)}  "
          f"({len(singles)} with a single repetition)")
    if singles:
        print("  error bars need >= 2 reps; these have one:")
        for key in singles[:5]:
            print(f"      {key[1]:12} {key[2]:>5} GiB  {key[3]}  {key[4]}")
        if len(singles) > 5:
            print(f"      ... and {len(singles) - 5} more")

    if noisy:
        print(f"  {len(noisy)} configurations vary more than {warn_cv:.0%}:")
        for cv, key, mean, vals in sorted(noisy, reverse=True)[:8]:
            spread = ", ".join(f"{v:.1f}" for v in vals)
            print(f"      cv={cv:5.1%}  {key[1]:12} {key[4]:7} "
                  f"mean={mean:6.1f}s  [{spread}]")
        print("  high variance usually means the OS page cache was not dropped "
              "between runs, or the cluster was shared.")
    return len(noisy)


def summarise(rows) -> None:
    by = defaultdict(list)
    for r in rows:
        if r["status"] == "ok":
            by[(r["app"], r["config"], r["storage_codec"], r["shuffle_codec"],
                r["dataset_size_gb"], r["bw_limit_mbit"])
               ].append(float(r["duration_s"]))
    if not by:
        return
    head = ("app", "cfg", "storage", "shuffle", "GiB", "Mbit", "n",
            "median_s", "cv")
    print(f"\n{head[0]:13} {head[1]:4} {head[2]:8} {head[3]:8} {head[4]:>5} "
          f"{head[5]:>5} {head[6]:>3} {head[7]:>9} {head[8]:>6}")
    print("-" * 70)
    for (app, cfg, st, sh, size, bw), vals in sorted(by.items()):
        med = statistics.median(vals)
        cv = (statistics.stdev(vals) / statistics.mean(vals)) if len(vals) > 1 else 0.0
        bw_s = "-" if str(bw) in ("0", "") else str(bw)
        print(f"{app:13} {cfg:4} {st:8} {sh:8} {size:>5} {bw_s:>5} "
              f"{len(vals):>3} {med:>9.2f} {cv:>5.1%}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs_csv", nargs="?", default="results/main/runs.csv")
    ap.add_argument("--warn-cv", type=float, default=0.15)
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()

    try:
        rows, superseded = load(args.runs_csv)
    except FileNotFoundError:
        print(f"no such file: {args.runs_csv}", file=sys.stderr)
        return 2
    if not rows:
        print("runs.csv is empty")
        return 2
    if superseded:
        print(f"note        : {superseded} row(s) superseded by a later retry "
              "of the same run_id; only the surviving row is checked")

    failed = check_status(rows)
    mismatched = check_checksums(rows)
    check_variability(rows, args.warn_cv)
    if args.summary:
        summarise(rows)

    print()
    if mismatched:
        print("Unsafe to analyse: a checksum mismatch means the pipeline "
              "computed different results under different codecs.")
        return 1
    if failed:
        print(f"{failed} failed run(s), re-run them before analysis. The "
              "runner retries anything whose latest row is not ok, so the fix "
              "is to re-issue the same command:")
        print("    python scripts/run_matrix.py --phases <phase>   "
              "# or scripts/campaign.sh run")
        return 1
    print("runs.csv looks consistent.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
