"""Scenario M4, turn the micro-benchmark into a prediction."""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]

MIB_S_TO_MBIT_S = 8 * 1.048576

REFERENCE_CHANNELS = {
    "ebs_baseline_312Mbit": 312 / MIB_S_TO_MBIT_S,
    "ebs_gp3_volume_125MBps": 125 / 1.048576,
    "net_baseline_390Mbit": 390 / MIB_S_TO_MBIT_S,
    "net_burst_12500Mbit": 12500 / MIB_S_TO_MBIT_S,
    "net_1Gbit_tc": 1000 / MIB_S_TO_MBIT_S,
    "net_100Mbit_tc": 100 / MIB_S_TO_MBIT_S,
}


def load_m1(path: Path, scenario: str = "M1", profile: str = "log") -> dict:
    """Median ratio / Tc / Td per (codec, level) from the micro results."""
    buckets = defaultdict(lambda: defaultdict(list))
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["scenario"] != scenario or row["data_profile"] != profile:
                continue
            if row["codec"] == "none":
                continue
            key = (row["codec"], row["level"])
            buckets[key]["ratio"].append(float(row["ratio"]))
            buckets[key]["tc"].append(float(row["comp_mibps"]))
            buckets[key]["td"].append(float(row["decomp_mibps"]))
    return {k: {m: statistics.median(v) for m, v in d.items()}
            for k, d in buckets.items()}


def breakeven_mibps(ratio: float, tc: float, td: float, cores: int = 1) -> float:
    """BW_crit in MiB/s. Returns 0.0 when compression can never pay off."""
    if ratio <= 1.0:
        return 0.0
    return (1.0 - 1.0 / ratio) / (1.0 / tc + 1.0 / td) * cores


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--micro-csv",
                    default=str(_ROOT / "results" / "micro" / "micro_results.csv"))
    ap.add_argument("--out", default=str(_ROOT / "results" / "micro" / "breakeven.csv"))
    ap.add_argument("--cores", type=int, default=2,
                    help="cores per worker used for the parallel correction "
                         "(2 = m7i-flex.large)")
    ap.add_argument("--scenario", default="M1")
    ap.add_argument("--profile", default="log")
    args = ap.parse_args()

    src = Path(args.micro_csv)
    if not src.exists():
        print(f"no micro results at {src}; run micro_bench.py first", file=sys.stderr)
        return 1

    data = load_m1(src, args.scenario, args.profile)
    if not data:
        print(f"no rows for scenario={args.scenario} profile={args.profile}",
              file=sys.stderr)
        return 1

    hosts = set()
    with src.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("cpu_model"):
                hosts.add(row["cpu_model"])
    print(f"micro source : {src}")
    print(f"measured on  : {', '.join(sorted(hosts)) or 'unknown'}")
    if "ec2" not in str(src):
        print("  !! this looks like laptop data. For the report, run "
              "micro_bench.py on a cluster node and pass --micro-csv.")
    print()

    cols = ["codec", "level", "ratio", "comp_mibps", "decomp_mibps",
            "breakeven_mibps_1core", "breakeven_mbit_1core",
            f"breakeven_mibps_{args.cores}core", f"breakeven_mbit_{args.cores}core"]
    cols += [f"pays_off_{name}" for name in REFERENCE_CHANNELS]

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)

        header = (f"{'codec':8} {'lvl':>4} {'ratio':>7} {'Tc':>9} {'Td':>9} "
                  f"{'BWcrit/1c':>12} {'BWcrit/'+str(args.cores)+'c':>12}   verdict")
        print(header)
        print("-" * len(header))

        for (codec, level), m in sorted(data.items(),
                                        key=lambda kv: -kv[1]["ratio"]):
            r, tc, td = m["ratio"], m["tc"], m["td"]
            b1 = breakeven_mibps(r, tc, td, 1)
            bn = breakeven_mibps(r, tc, td, args.cores)
            verdicts = {name: bn > bw for name, bw in REFERENCE_CHANNELS.items()}

            w.writerow([codec, level, f"{r:.4f}", f"{tc:.2f}", f"{td:.2f}",
                        f"{b1:.2f}", f"{b1 * MIB_S_TO_MBIT_S:.1f}",
                        f"{bn:.2f}", f"{bn * MIB_S_TO_MBIT_S:.1f}"]
                       + ["yes" if verdicts[n] else "no" for n in REFERENCE_CHANNELS])

            wins = [n.replace("net_", "").replace("ebs_gp3_disk_125MBps", "disk")
                    for n, v in verdicts.items() if v]
            print(f"{codec:8} {level or '-':>4} {r:>6.2f}x {tc:>8.1f} {td:>8.1f} "
                  f"{b1:>9.1f} MiB/s {bn:>9.1f} MiB/s   "
                  f"pays off on: {', '.join(wins) if wins else 'NOTHING'}")

    print("\nreference channels (MiB/s): "
          + ", ".join(f"{k}={v:.0f}" for k, v in REFERENCE_CHANNELS.items()))
    print(f"written to {out}")
    print("\nRecord these predictions in the report before running S1/S2. "
          "The point is to test them, not to fit them afterwards.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
