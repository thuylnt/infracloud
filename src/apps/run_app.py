"""Single entry point for every measured Spark run."""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from pyspark.sql import SparkSession                        # noqa: E402

from apps.workloads import WORKLOADS                        # noqa: E402
from common import schema                                   # noqa: E402
from common.sparkutil import collect_stage_metrics, ship_sources  # noqa: E402


def resolve_config(args) -> tuple[str, bool, str]:
    """Turn --config C0..C3 into (storage_codec, shuffle_compress, shuffle_codec)."""
    storage_on, comm_on = schema.CONFIG_MATRIX[args.config]

    if storage_on and args.storage_codec == "none":
        raise SystemExit(
            f"--config {args.config} enables storage compression but "
            "--storage-codec none disables it. Use --config C0 (or C2) for the "
            "uncompressed storage baseline."
        )
    if not storage_on and args.storage_codec and args.storage_codec != "none":
        raise SystemExit(
            f"--config {args.config} disables storage compression, so "
            f"--storage-codec {args.storage_codec} has no effect. Use C1 or C3."
        )

    if comm_on and args.shuffle_codec == "none":
        raise SystemExit(
            f"--config {args.config} enables shuffle compression but "
            "--shuffle-codec none disables it. Use --config C0 (or C1) for the "
            "uncompressed shuffle baseline."
        )
    if not comm_on and args.shuffle_codec and args.shuffle_codec != "none":
        raise SystemExit(
            f"--config {args.config} disables shuffle compression, so "
            f"--shuffle-codec {args.shuffle_codec} has no effect. Use C2 or C3."
        )

    storage_codec = (args.storage_codec or args.default_codec) if storage_on else "none"
    shuffle_codec = (args.shuffle_codec or args.default_codec) if comm_on else "none"
    return storage_codec, comm_on, shuffle_codec


def build_session(args, shuffle_compress: bool, shuffle_codec: str) -> SparkSession:
    b = (SparkSession.builder
         .appName(f"ic-{args.app}-{args.config}-{args.rep}")
         .config("spark.shuffle.compress", "true" if shuffle_compress else "false")
         .config("spark.shuffle.spill.compress", "true" if shuffle_compress else "false")
         .config("spark.eventLog.enabled", "true" if args.event_log else "false"))

    if args.event_log:
        b = b.config("spark.eventLog.dir", args.event_log_dir)

    if shuffle_codec != "none":
        b = b.config("spark.io.compression.codec", shuffle_codec)
        if shuffle_codec == "zstd":
            b = b.config("spark.io.compression.zstd.level", str(args.zstd_level))

    if args.master:
        b = b.master(args.master)
    for item in args.conf or []:
        key, _, value = item.partition("=")
        b = b.config(key, value)
    return b.getOrCreate()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--app", required=True, choices=sorted(WORKLOADS))
    ap.add_argument("--config", default="C0", choices=sorted(schema.CONFIG_MATRIX))

    src = ap.add_argument_group("input")
    src.add_argument("--dataset-base", default="hdfs:///data",
                     help="datasets are looked up as <base>/ds_<size>g_<codec>")
    src.add_argument("--size-gb", type=float, required=True)
    src.add_argument("--input", help="explicit path, overrides the lookup")
    src.add_argument("--output", help="where app 3 writes its sorted output")
    src.add_argument("--output-codec", default="none")

    comp = ap.add_argument_group("compression")
    comp.add_argument("--storage-codec", help="overrides the C-matrix default")
    comp.add_argument("--shuffle-codec", help="overrides the C-matrix default")
    comp.add_argument("--default-codec", default="snappy",
                      help="codec used when the C-matrix enables a level "
                           "without the scenario naming one")
    comp.add_argument("--zstd-level", type=int, default=3)

    exp = ap.add_argument_group("experiment bookkeeping")
    exp.add_argument("--phase", default="S0", choices=sorted(schema.PHASES))
    exp.add_argument("--scenario-tag", default="")
    exp.add_argument("--rep", type=int, default=1)
    exp.add_argument("--bw-limit-mbit", type=int, default=0)
    exp.add_argument("--cluster", default="docker-local")
    exp.add_argument("--results-dir", default=str(_ROOT / "results" / "main"))
    exp.add_argument("--notes", default="")

    wl = ap.add_argument_group("workload tuning")
    wl.add_argument("--sig-rules", type=int, default=40,
                    help="app 2 only: how many signature patterns to match "
                         "per record (max 121). Calibrate in phase S0")

    sp = ap.add_argument_group("spark")
    sp.add_argument("--master")
    sp.add_argument("--conf", action="append", metavar="K=V")
    sp.add_argument("--event-log", action="store_true", default=True)
    sp.add_argument("--no-event-log", dest="event_log", action="store_false")
    sp.add_argument("--event-log-dir", default="hdfs:///spark-logs")

    args = ap.parse_args()

    storage_codec, shuffle_compress, shuffle_codec = resolve_config(args)
    size_tag = f"{args.size_gb:g}"
    input_path = args.input or \
        f"{args.dataset_base.rstrip('/')}/ds_{size_tag}g_{storage_codec}"

    run_id = schema.make_run_id(
        phase=args.phase, app=args.app, size_gb=size_tag, config=args.config,
        storage_codec=storage_codec, shuffle_codec=shuffle_codec,
        bw=args.bw_limit_mbit, rep=args.rep, tag=args.scenario_tag,
    )

    row = {
        "run_id": run_id,
        "schema_version": schema.SCHEMA_VERSION,
        "phase": args.phase,
        "scenario_tag": args.scenario_tag,
        "app": args.app,
        "dataset_size_gb": size_tag,
        "input_path": input_path,
        "storage_codec": storage_codec,
        "storage_level": args.zstd_level if storage_codec == "zstd" else "",
        "shuffle_compress": shuffle_compress,
        "shuffle_codec": shuffle_codec,
        "config": args.config,
        "bw_limit_mbit": args.bw_limit_mbit,
        "rep": args.rep,
        "sig_rules": args.sig_rules if args.app == "a2_cpu" else "",
        "cluster": args.cluster,
        "git_commit": schema.git_commit(),
        "notes": args.notes,
    }

    print(f"run_id={run_id}  app={args.app}  config={args.config}  "
          f"storage={storage_codec}  shuffle={shuffle_codec if shuffle_compress else 'off'}  "
          f"input={input_path}")

    spark = build_session(args, shuffle_compress, shuffle_codec)
    ship_sources(spark, _ROOT / "src")
    spark.sparkContext.setLogLevel("WARN")

    conf = spark.sparkContext.getConf()
    row.update({
        "spark_version": spark.version,
        "spark_app_id": spark.sparkContext.applicationId,
        "executor_cores": conf.get("spark.executor.cores", ""),
        "executor_memory": conf.get("spark.executor.memory", ""),
        "num_executors": conf.get("spark.executor.instances", ""),
        "dfs_replication": conf.get("spark.hadoop.dfs.replication", ""),
    })

    row["ts_start_utc"] = schema.utc_now()
    t0 = time.perf_counter()
    try:
        result = WORKLOADS[args.app](spark, input_path, args)
        row["duration_s"] = time.perf_counter() - t0

        checksum, rows = result.checksum, result.rows
        if result.verify is not None:
            t_verify = time.perf_counter()
            checksum, rows = result.verify()
            row["verify_s"] = round(time.perf_counter() - t_verify, 3)

        row["ts_end_utc"] = schema.utc_now()
        row["status"] = "ok"
        row["result_checksum"] = checksum
        row["notes"] = (args.notes + " " + result.note).strip()
        row.update(collect_stage_metrics(spark))
        _v = row.get("verify_s")
        extra = f"  verify={_v}s" if _v not in (None, "") else ""
        print(f"OK  {row['duration_s']:.2f}s{extra}  rows={rows:,}  "
              f"checksum={checksum}")
    except Exception as exc:                       # noqa: BLE001 - recorded, not swallowed
        row["duration_s"] = time.perf_counter() - t0
        row["ts_end_utc"] = schema.utc_now()
        row["status"] = "failed"
        row["error"] = f"{type(exc).__name__}: {exc}".replace("\n", " ")[:500]
        print(f"FAILED after {row['duration_s']:.2f}s", file=sys.stderr)
        traceback.print_exc()
    finally:
        spark.stop()

    schema.open_table(args.results_dir, "runs").append(row)
    print(f"-> {Path(args.results_dir) / 'runs.csv'}")
    return 0 if row["status"] == "ok" else 1

if __name__ == "__main__":
    raise SystemExit(main())
