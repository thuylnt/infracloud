"""Build the HDFS datasets for the main experiment, project brief s.5.4."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "src"))

from pyspark.sql import SparkSession                       # noqa: E402

from common import schema                                  # noqa: E402
from common.sparkutil import ship_sources, text_codec      # noqa: E402
from common.synth import BYTES_PER_LINE, PROFILES          # noqa: E402

GIB = 1024 * 1024 * 1024
MIB = 1024 * 1024

TEXT_CODECS = ("none", "snappy", "lz4", "gzip", "zstd", "bzip2", "deflate")


def _partition_lines(index: int, lines_per_part: int, profile: str, seed: int,
                     kwargs: dict):
    """Generate one partition's lines. Runs on the executor."""
    from common.synth import PROFILES as _P
    gen = _P[profile]
    return gen(lines_per_part, seed=seed + index,
               start_index=index * lines_per_part, **kwargs)


def cmd_create(spark: SparkSession, args) -> None:
    target_bytes = int(args.size_gb * GIB)
    per_line = BYTES_PER_LINE[args.profile]
    total_lines = target_bytes // per_line
    num_parts = max(1, round(target_bytes / (args.part_mb * MIB)))
    lines_per_part = total_lines // num_parts

    kwargs = {}
    if args.profile == "log":
        kwargs["entropy_hex_chars"] = args.entropy_hex_chars

    print(f"creating {args.size_gb} GiB  profile={args.profile}  "
          f"parts={num_parts}  lines/part={lines_per_part:,}  "
          f"total lines={lines_per_part * num_parts:,}")

    sc = spark.sparkContext
    rdd = (sc.parallelize(range(num_parts), num_parts)
             .flatMap(lambda i: _partition_lines(
                 i, lines_per_part, args.profile, args.seed, kwargs)))

    df = rdd.map(lambda s: (s,)).toDF(["value"])
    writer = df.write.mode("overwrite")
    if args.codec != "none":
        writer = writer.option("compression", text_codec(args.codec))
    writer.text(args.out)
    print(f"wrote {args.out}")


def cmd_derive(spark: SparkSession, args) -> None:
    """Re-encode an existing dataset under another codec, content unchanged."""
    print(f"deriving {args.out}  codec={args.codec}  from {args.src}")
    df = spark.read.text(args.src)
    writer = df.write.mode("overwrite")
    if args.codec != "none":
        writer = writer.option("compression", text_codec(args.codec))
    writer.text(args.out)
    print(f"wrote {args.out}")


def report_size(spark: SparkSession, path: str) -> tuple[int, int]:
    """Stored size and file count, straight from the Hadoop FileSystem API."""
    jvm = spark.sparkContext._jvm
    hconf = spark.sparkContext._jsc.hadoopConfiguration()
    jpath = jvm.org.apache.hadoop.fs.Path(path)
    fs = jpath.getFileSystem(hconf)
    summary = fs.getContentSummary(jpath)
    nbytes = summary.getLength()
    nfiles = summary.getFileCount()
    print(f"  {path}\n    {nbytes:,} bytes  ({nbytes / GIB:.3f} GiB)  "
          f"in {nfiles} files")
    return nbytes, nfiles


def _inherit(results_dir, src_path: str) -> dict:
    """Carry profile/seed/entropy from the source row when deriving."""
    table = Path(results_dir) / "datasets.csv"
    if not table.exists():
        return {}
    import csv
    with table.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("path") == src_path]
    if not rows:
        return {}
    last = rows[-1]
    return {k: last.get(k, "") for k in
            ("profile", "nominal_size_gb", "part_mb", "entropy_hex_chars", "seed")}


def record_dataset(results_dir, args, nbytes: int, nfiles: int) -> None:
    """Append one row of the datasets table."""
    row = {
        **schema.env_stamp(schema.DATASET_COLUMNS),
        "path": args.out,
        "codec": args.codec,
        "bytes": nbytes,
        "files": nfiles,
    }
    if args.cmd == "create":
        row.update({
            "profile": args.profile,
            "nominal_size_gb": f"{args.size_gb:g}",
            "part_mb": args.part_mb,
            "entropy_hex_chars": args.entropy_hex_chars,
            "seed": args.seed,
        })
    else:
        row.update(_inherit(results_dir, args.src))
    schema.open_table(results_dir, "datasets").append(row)
    print(f"  recorded in {Path(results_dir) / 'datasets.csv'}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", required=True, help="output path (hdfs:// or file://)")
    common.add_argument("--codec", default="none", choices=TEXT_CODECS)
    common.add_argument("--app-name", default="gen-dataset")
    common.add_argument("--results-dir", default=str(_ROOT / "results" / "main"),
                        help="where datasets.csv is appended")

    c = sub.add_parser("create", parents=[common], help="generate a new dataset")
    c.add_argument("--size-gb", type=float, required=True)
    c.add_argument("--profile", default="log", choices=sorted(PROFILES))
    c.add_argument("--part-mb", type=int, default=128,
                   help="target size of each part file before compression")
    c.add_argument("--entropy-hex-chars", type=int, default=12,
                   help="compressibility knob; must match the micro-benchmark")
    c.add_argument("--seed", type=int, default=20261112)

    d = sub.add_parser("derive", parents=[common],
                       help="re-encode an existing dataset under another codec")
    d.add_argument("--src", required=True)

    args = ap.parse_args()

    spark = (SparkSession.builder
             .appName(f"{args.app_name}-{args.cmd}-{args.codec}")
             .getOrCreate())
    ship_sources(spark, _ROOT / "src")
    try:
        if args.cmd == "create":
            cmd_create(spark, args)
        else:
            cmd_derive(spark, args)
        nbytes, nfiles = report_size(spark, args.out)
        record_dataset(args.results_dir, args, nbytes, nfiles)
    finally:
        spark.stop()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
