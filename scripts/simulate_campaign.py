"""Stand-in for src/apps/run_app.py, for testing the RUNNER without a cluster."""

import argparse
import hashlib
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from common import schema  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("script", nargs="?")
for f in ("--app", "--config", "--phase", "--scenario-tag", "--storage-codec",
          "--shuffle-codec", "--dataset-base", "--results-dir", "--cluster",
          "--output", "--output-codec", "--master"):
    p.add_argument(f, default="")
for f in ("--size-gb",):
    p.add_argument(f, type=float, default=1.0)
for f in ("--rep", "--bw-limit-mbit", "--sig-rules"):
    p.add_argument(f, type=int, default=0)
p.add_argument("--no-event-log", action="store_true")
a = p.parse_args()

st = a.storage_codec or "none"
sh = a.shuffle_codec or "none"
size_tag = f"{a.size_gb:g}"
rid = schema.make_run_id(phase=a.phase, app=a.app, size_gb=size_tag,
                         config=a.config, storage_codec=st, shuffle_codec=sh,
                         bw=a.bw_limit_mbit, rep=a.rep, tag=a.scenario_tag)
base = {"a1_io": 18.0, "a2_cpu": 160.0, "a3_balanced": 26.0}[a.app]
secs = base * a.size_gb
if a.bw_limit_mbit == 100:
    secs *= 4.4
if st != "none":
    secs *= 0.8
if sh != "none":
    secs *= 0.95
secs *= random.uniform(0.97, 1.03)

row = {
    "run_id": rid, "phase": a.phase, "scenario_tag": a.scenario_tag,
    "app": a.app, "dataset_size_gb": size_tag, "config": a.config,
    "storage_codec": st, "shuffle_codec": sh,
    "bw_limit_mbit": a.bw_limit_mbit, "rep": a.rep,
    "sig_rules": a.sig_rules, "cluster": a.cluster,
    "storage_level": "true" if st != "none" else "false",
    "shuffle_compress": "true" if sh != "none" else "false",
    "num_executors": 3, "executor_cores": 2, "executor_memory": "5g",
    "dfs_replication": 2, "spark_version": "3.5.3",
    "input_bytes_read": int(a.size_gb * 1024**3),
    "output_bytes_written": int(a.size_gb * 1024**3) if a.app == "a3_balanced" else 0,
    "shuffle_read_bytes": int(a.size_gb * 1024**3) if a.app == "a3_balanced" else 0,
    "shuffle_write_bytes": int(a.size_gb * 1024**3) if a.app == "a3_balanced" else 0,
    "executor_cpu_time_ns": int(secs * 2e9),
    "duration_s": round(secs, 3), "status": "ok",
    "result_checksum": hashlib.sha1(a.app.encode()).hexdigest()[:16],
}
row.update(schema.env_stamp())
if Path(a.results_dir).resolve() == (ROOT / "results" / "main").resolve():
    sys.exit("refusing to write invented rows into results/main")
t = schema.open_table(a.results_dir, "runs")
t.append({k: v for k, v in row.items() if k in t.columns})
print(f"fake ok {rid} {secs:.1f}s")
