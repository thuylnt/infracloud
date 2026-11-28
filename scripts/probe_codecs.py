"""Codec availability probe, run this first on any new cluster."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from pyspark.sql import SparkSession  # noqa: E402
from common.sparkutil import text_codec  # noqa: E402

TEXT_CODECS = ["none", "snappy", "lz4", "gzip", "zstd", "bzip2", "deflate"]
PARQUET_CODECS = ["none", "snappy", "gzip", "lz4", "zstd"]
SHUFFLE_CODECS = ["lz4", "snappy", "zstd", "lzf"]


def du_bytes(path: str) -> int:
    if path.startswith("hdfs://"):
        return int(subprocess.check_output(["hdfs", "dfs", "-du", "-s", path]).split()[0])
    local = path.replace("file://", "")
    return int(subprocess.check_output(["du", "-sb", local]).split()[0])


def probe_writes(spark, data: str, kind: str, codecs, outdir: str):
    df = spark.read.text(data)
    df.cache()
    df.count()
    base = None
    print(f"\n=== {kind.upper()} output codecs ===")
    for codec in codecs:
        target = f"{outdir}/{kind}_{codec}"
        try:
            name = text_codec(codec) if kind == "text" else codec
            writer = df.write.mode("overwrite").option("compression", name)
            getattr(writer, kind)(target)
            size = du_bytes(target)
            if codec == "none":
                base = size
            ratio = f"{base / size:5.2f}x" if base else "    -"
            print(f"  {kind}/{codec:8}: OK    {size:>13,} bytes   {ratio}")
        except Exception as exc:
            msg = str(exc).splitlines()[0][:90]
            print(f"  {kind}/{codec:8}: FAIL  {msg}")
    df.unpersist()


def probe_shuffle(codecs):
    print("\n=== SHUFFLE codecs (spark.io.compression.codec) ===")
    for codec in codecs:
        try:
            spark = (SparkSession.builder
                     .appName(f"probe-shuffle-{codec}")
                     .master("local[2]")
                     .config("spark.io.compression.codec", codec)
                     .config("spark.shuffle.compress", "true")
                     .config("spark.shuffle.spill.compress", "true")
                     .getOrCreate())
            spark.sparkContext.setLogLevel("ERROR")
            df = spark.range(0, 500_000).repartition(8)
            df.groupBy((df.id % 97).alias("k")).count().collect()
            print(f"  shuffle/{codec:8}: OK")
            spark.stop()
        except Exception as exc:
            print(f"  shuffle/{codec:8}: FAIL  {str(exc).splitlines()[0][:90]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="an existing uncompressed dataset")
    ap.add_argument("--outdir", default="file:///tmp/ic/probe")
    ap.add_argument("--skip-shuffle", action="store_true")
    args = ap.parse_args()

    spark = (SparkSession.builder.appName("probe-codecs")
             .master("local[4]").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    print(f"spark {spark.version}")
    try:
        probe_writes(spark, args.data, "text", TEXT_CODECS, args.outdir)
        probe_writes(spark, args.data, "parquet", PARQUET_CODECS, args.outdir)
    finally:
        spark.stop()

    if not args.skip_shuffle:
        probe_shuffle(SHUFFLE_CODECS)

    print("\nAny fail above must be resolved, or documented as an exclusion, "
          "before the measurement campaign starts.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
