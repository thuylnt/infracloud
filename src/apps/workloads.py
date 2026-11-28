"""The three workloads, project brief section 3."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable, Optional

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import LongType

from apps import signatures
from common.sparkutil import text_codec


@dataclass
class Result:
    checksum: str
    rows: int
    note: str = ""
    verify: Optional[Callable[[], "tuple[str, int]"]] = None


def _fields(df: DataFrame) -> DataFrame:
    parts = F.split(F.col("value"), " ")
    return df.select(
        parts.getItem(1).alias("ip"),
        parts.getItem(3).alias("path"),
        parts.getItem(4).alias("status"),
        F.col("value"),
    )


def _checksum(df: DataFrame, *cols: str) -> tuple[str, int]:
    """Order-independent content checksum plus a row count."""
    agg = [F.count(F.lit(1)).alias("n")] + [
        F.sum(F.crc32(F.col(c).cast("string"))).alias(f"s_{c}") for c in cols
    ]
    row = df.agg(*agg).collect()[0]
    payload = "|".join(str(row[f"s_{c}"]) for c in cols)
    return hashlib.sha1(payload.encode()).hexdigest()[:16], row["n"]


def a1_io(spark: SparkSession, input_path: str, args) -> Result:
    """Full scan, cheap predicate, group by client IP."""
    df = spark.read.text(input_path)
    hits = df.filter(F.col("value").contains(" 200 "))
    grouped = _fields(hits).groupBy("ip").agg(F.count(F.lit(1)).alias("hits"))
    checksum, rows = _checksum(grouped, "ip", "hits")
    return Result(checksum, rows, "scan + filter + groupBy(ip)")


def _make_scan_udf(n_rules: int):
    """Match each log line against `n_rules` signature patterns."""
    rules = tuple(signatures.compile_rules(n_rules))

    def _scan(value: str) -> int:
        if value is None:
            return 0
        for i, rx in enumerate(rules, 1):
            if rx.search(value):
                return i
        return 0

    return F.udf(_scan, LongType())


def a2_cpu(spark: SparkSession, input_path: str, args) -> Result:
    """Match every record against a set of regular-expression signatures."""
    n_rules = int(getattr(args, "sig_rules", 0) or signatures.TOTAL)
    scan_udf = _make_scan_udf(n_rules)
    df = spark.read.text(input_path)
    scanned = df.select(scan_udf(F.col("value")).alias("rule"), F.col("value"))
    agg = scanned.agg(
        F.count(F.lit(1)).alias("n"),
        F.sum(F.col("rule")).alias("s"),
        F.sum(F.when(F.col("rule") > 0, F.lit(1)).otherwise(F.lit(0))).alias("hits"),
        F.sum(F.crc32(F.col("value"))).alias("c"),
    ).collect()[0]
    payload = f"{agg['n']}|{agg['s']}|{agg['hits']}|{agg['c']}"
    checksum = hashlib.sha1(payload.encode()).hexdigest()[:16]
    return Result(checksum, agg["n"], f"signature scan, {n_rules} rules")


def a3_balanced(spark: SparkSession, input_path: str, args) -> Result:
    """Parse, sort globally by key, write the full output back out."""
    out = getattr(args, "output", None)
    df = _fields(spark.read.text(input_path)).select(
        F.col("ip"), F.col("path"), F.col("value")
    )
    ordered = df.orderBy("ip", "path")

    if out:
        writer = ordered.select("value").write.mode("overwrite")
        codec = getattr(args, "output_codec", None)
        if codec and codec != "none":
            writer = writer.option("compression", text_codec(codec))
        writer.text(out)

        def _verify() -> "tuple[str, int]":
            return _checksum(spark.read.text(out), "value")

        return Result("", 0, "parse + global sort + write", verify=_verify)

    checksum, rows = _checksum(ordered, "ip", "path")
    return Result(checksum, rows, "parse + global sort (no write)")

WORKLOADS = {
    "a1_io": a1_io,
    "a2_cpu": a2_cpu,
    "a3_balanced": a3_balanced,
}
