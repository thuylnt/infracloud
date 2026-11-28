"""Helpers shared by every Spark job in the study."""

from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path


def ship_sources(spark, src_root: str | os.PathLike) -> str:
    """Zip the project's Python sources and distribute them to the executors."""
    src_root = Path(src_root).resolve()
    archive = Path(tempfile.gettempdir()) / f"ic_src_{os.getpid()}.zip"

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src_root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            zf.write(path, path.relative_to(src_root).as_posix())

    spark.sparkContext.addPyFile(str(archive))
    return str(archive)

_STAGE_FIELDS = {
    "inputBytes": "input_bytes_read",
    "outputBytes": "output_bytes_written",
    "shuffleReadBytes": "shuffle_read_bytes",
    "shuffleWriteBytes": "shuffle_write_bytes",
    "shuffleReadRecords": "shuffle_read_records",
    "shuffleWriteRecords": "shuffle_write_records",
    "executorCpuTime": "executor_cpu_time_ns",
    "executorRunTime": "executor_run_time_ms",
    "jvmGcTime": "jvm_gc_time_ms",
    "peakExecutionMemory": "peak_execution_memory",
}


def collect_stage_metrics(spark, timeout: float = 10.0) -> dict:
    """Sum Spark's own stage counters for the application, via its REST API."""
    import json
    import urllib.error
    import urllib.request

    base = spark.sparkContext.uiWebUrl
    if not base:
        return {}
    app_id = spark.sparkContext.applicationId
    url = f"{base}/api/v1/applications/{app_id}/stages"

    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            stages = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return {}

    best = {}
    for st in stages:
        if st.get("status") != "COMPLETE":
            continue
        sid = st.get("stageId")
        if sid not in best or st.get("attemptId", 0) >= best[sid].get("attemptId", 0):
            best[sid] = st

    totals = {col: 0 for col in _STAGE_FIELDS.values()}
    for st in best.values():
        for field, col in _STAGE_FIELDS.items():
            totals[col] += int(st.get(field, 0) or 0)
    return totals

_TEXT_CODEC_CLASS = {"zstd": "org.apache.hadoop.io.compress.ZStandardCodec"}


def text_codec(name: str) -> str:
    """Value for `.option("compression", ...)` on a text writer."""
    return _TEXT_CODEC_CLASS.get(name, name)
