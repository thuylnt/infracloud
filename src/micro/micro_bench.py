"""Micro-benchmark of the compression algorithms, project brief section 4."""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from common import schema                      # noqa: E402
from common.synth import make_sample           # noqa: E402
from micro import codecs as codec_lib          # noqa: E402

MIB = 1024 * 1024
GIB = 1024 * MIB


def measure_once(codec, data: bytes, level):
    """One compress + decompress cycle. Returns timings and sizes."""
    t0_w, t0_c = time.perf_counter(), time.process_time()
    blob = codec.compress(data, level)
    t1_w, t1_c = time.perf_counter(), time.process_time()

    t2_w, t2_c = time.perf_counter(), time.process_time()
    out = codec.decompress(blob)
    t3_w, t3_c = time.perf_counter(), time.process_time()

    return {
        "compressed_bytes": len(blob),
        "comp_wall_s": t1_w - t0_w,
        "comp_cpu_s": t1_c - t0_c,
        "decomp_wall_s": t3_w - t2_w,
        "decomp_cpu_s": t3_c - t2_c,
        "_out": out,
    }


def run_config(writer, scenario, profile, data, codec_name, level, reps, env):
    """Measure one (scenario, profile, codec, level) cell for `reps` repetitions."""
    codec = codec_lib.get(codec_name)
    n = len(data)

    warm = measure_once(codec, data, level)
    roundtrip_ok = bytes(warm["_out"]) == data
    if not roundtrip_ok:
        print(f"  !! ROUND-TRIP FAILED for {codec_name} level={level}", file=sys.stderr)
    del warm

    durations = []
    for rep in range(1, reps + 1):
        m = measure_once(codec, data, level)
        del m["_out"]
        durations.append(m["comp_wall_s"])

        ratio = n / m["compressed_bytes"] if m["compressed_bytes"] else float("nan")
        comp_mibps = (n / MIB) / m["comp_wall_s"] if m["comp_wall_s"] > 0 else float("inf")
        decomp_mibps = (n / MIB) / m["decomp_wall_s"] if m["decomp_wall_s"] > 0 else float("inf")

        row = {
            **env,
            "ts_utc": schema.utc_now(),
            "run_id": schema.make_run_id(
                phase="micro", scenario=scenario, profile=profile,
                codec=codec_name, level=level, rep=rep,
                sample_bytes=n, host=env["host"],
            ),
            "backend": codec_lib.BACKEND,
            "phase": "micro",
            "scenario": scenario,
            "data_profile": profile,
            "sample_bytes": n,
            "codec": codec_name,
            "level": "" if level is None else level,
            "rep": rep,
            "compressed_bytes": m["compressed_bytes"],
            "ratio": ratio,
            "comp_wall_s": m["comp_wall_s"],
            "comp_cpu_s": m["comp_cpu_s"],
            "decomp_wall_s": m["decomp_wall_s"],
            "decomp_cpu_s": m["decomp_cpu_s"],
            "comp_mibps": comp_mibps,
            "decomp_mibps": decomp_mibps,
            "comp_cpu_s_per_gib": m["comp_cpu_s"] / (n / GIB),
            "decomp_cpu_s_per_gib": m["decomp_cpu_s"] / (n / GIB),
            "roundtrip_ok": roundtrip_ok,
        }
        writer.append(row)

    median = statistics.median(durations)
    ratio = n / m["compressed_bytes"] if m["compressed_bytes"] else float("nan")
    lvl = "" if level is None else f" L{level}"
    print(
        f"  {codec_name:7}{lvl:4}  {profile:11} "
        f"ratio {ratio:6.2f}x   "
        f"comp {(n / MIB) / median:8.1f} MiB/s   "
        f"decomp {(n / MIB) / statistics.median([m['decomp_wall_s']]):8.1f} MiB/s",
        file=sys.stderr,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenarios", nargs="+", default=["M1", "M2", "M3"],
                    choices=["M1", "M2", "M3"])
    ap.add_argument("--sample-mb", type=int, default=200,
                    help="sample size for M1 and M2 (default 200 MiB)")
    ap.add_argument("--level-sample-mb", type=int, default=50,
                    help="smaller sample for the M3 level sweep (default 50 MiB)")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--level-reps", type=int, default=3)
    ap.add_argument("--entropy-hex-chars", type=int, default=12,
                    help="session-token length: the compressibility knob")
    ap.add_argument("--out", default=str(_ROOT / "results" / "micro"))
    ap.add_argument("--quick", action="store_true",
                    help="tiny sample and 2 reps, for validating the pipeline")
    args = ap.parse_args()

    if args.quick:
        args.sample_mb, args.level_sample_mb = 20, 10
        args.reps, args.level_reps = 2, 2

    writer = schema.open_table(args.out, "micro_results")
    env = schema.env_stamp()
    env.pop("ts_utc")

    print(f"host     : {env['host']}", file=sys.stderr)
    print(f"cpu      : {env['cpu_model']}", file=sys.stderr)
    print(f"backend  : {codec_lib.BACKEND}", file=sys.stderr)
    print(f"output   : {writer.path}\n", file=sys.stderr)

    t_start = time.perf_counter()
    all_codecs = ("none", "snappy", "lz4", "gzip", "zstd")

    if "M1" in args.scenarios:
        print(f"[M1] intrinsic characteristics  "
              f"(log profile, {args.sample_mb} MiB, {args.reps} reps)", file=sys.stderr)
        data = make_sample("log", args.sample_mb * MIB,
                           entropy_hex_chars=args.entropy_hex_chars)
        for name in all_codecs:
            run_config(writer, "M1", "log", data, name,
                       codec_lib.get(name).default_level, args.reps, env)
        del data

    if "M2" in args.scenarios:
        print(f"\n[M2] sensitivity to input entropy  "
              f"({args.sample_mb} MiB, {args.reps} reps)", file=sys.stderr)
        for profile in ("log", "repetitive", "random"):
            kw = {"entropy_hex_chars": args.entropy_hex_chars} if profile == "log" else {}
            data = make_sample(profile, args.sample_mb * MIB, **kw)
            for name in all_codecs:
                run_config(writer, "M2", profile, data, name,
                           codec_lib.get(name).default_level, args.reps, env)
            del data

    if "M3" in args.scenarios:
        print(f"\n[M3] quality-level sweep  "
              f"({args.level_sample_mb} MiB, {args.level_reps} reps)", file=sys.stderr)
        data = make_sample("log", args.level_sample_mb * MIB,
                           entropy_hex_chars=args.entropy_hex_chars)
        for name in all_codecs:
            codec = codec_lib.get(name)
            for level in codec.levels:
                run_config(writer, "M3", "log", data, name, level,
                           args.level_reps, env)
        del data

    print(f"\ndone in {time.perf_counter() - t_start:.1f}s -> {writer.path}",
          file=sys.stderr)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
