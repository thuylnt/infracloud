"""Run the experiment matrix, resumably."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from common import plan, schema  # noqa: E402


def output_path(args) -> str:
    """Where app 3 writes: one fixed path, reused by every run."""
    return f"{args.output_base.rstrip('/')}/a3_out"


def cleanup_cmd(path: str) -> str:
    """Command that removes the app-3 output directory."""
    if path.startswith("file://"):
        return f"rm -rf '{path[len('file://'):]}'"
    return f"hdfs dfs -rm -r -f -skipTrash '{path}'"


def run_one(spec: plan.RunSpec, args) -> tuple[int, float]:
    cmd = list(args.launcher) + [str(_ROOT / "src" / "apps" / "run_app.py")]
    cmd += spec.cli_args()
    cmd += [
        "--dataset-base", args.dataset_base,
        "--results-dir", args.results_dir,
        "--cluster", args.cluster,
    ]
    if args.master:
        cmd += ["--master", args.master]
    if args.sig_rules is not None:
        cmd += ["--sig-rules", str(args.sig_rules)]
    if spec.app == "a3_balanced" and args.output_base:
        cmd += ["--output", output_path(args)]
        cmd += ["--output-codec", spec.storage_codec]
    if not args.event_log:
        cmd += ["--no-event-log"]
    cmd += args.extra or []

    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=not args.verbose, text=True)
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0 and not args.verbose:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-4:]
        for line in tail:
            print(f"      | {line[:120]}")
    return proc.returncode, elapsed


def shell(cmd: str, label: str, verbose: bool) -> bool:
    if not cmd:
        return False
    proc = subprocess.run(cmd, shell=True, capture_output=not verbose, text=True)
    if proc.returncode != 0:
        print(f"      ! {label} failed (rc={proc.returncode}), continuing, "
              "but the measurement hygiene it provides is not in effect")
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(_ROOT / "config" / "experiment.yaml"))
    ap.add_argument("--phases", nargs="+", help="e.g. S0 S1; default: all")
    ap.add_argument("--apps", nargs="+", help="restrict to these apps")
    ap.add_argument("--sizes", nargs="+", type=float, help="restrict to these sizes")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, help="stop after N runs")
    ap.add_argument("--max-rep", type=int, metavar="N",
                    help="run only repetitions 1..N of every cell. Use "
                         "--max-rep 1 for a first pass that covers the whole "
                         "matrix, then re-run without it to add reps 2-3")
    ap.add_argument("--rerun", action="store_true",
                    help="ignore runs.csv and execute everything again")

    env = ap.add_argument_group("environment")
    env.add_argument("--dataset-base", default="hdfs:///data")
    env.add_argument("--output-base",
                     help="parent of app 3's output path; omit to skip writing. "
                          "The output itself goes to <base>/a3_out and is removed "
                          "after every run")
    env.add_argument("--keep-output", action="store_true",
                     help="do not remove app 3's output after each run. For "
                          "debugging a single run; HDFS fills if left on")
    env.add_argument("--results-dir", default=str(_ROOT / "results" / "main"))
    env.add_argument("--cluster", default="aws-ec2")
    env.add_argument("--master")
    env.add_argument("--launcher", nargs="+", default=["python"],
                     help='e.g. --launcher spark-submit --master yarn')
    env.add_argument("--sig-rules", type=int,
                     help="app 2 only. Omit it: the default comes from "
                          "apps.a2_cpu.sig_rules in the config, which is "
                          "the one place the value should live")
    env.add_argument("--event-log", action="store_true", default=True)
    env.add_argument("--no-event-log", dest="event_log", action="store_false")
    env.add_argument("--extra", nargs="*", help="extra args passed to run_app.py")
    env.add_argument("--verbose", action="store_true")

    hyg = ap.add_argument_group("measurement hygiene")
    hyg.add_argument("--drop-cache-cmd", default="",
                     help="shell command clearing the page cache on every node, "
                          "e.g. 'pdsh -w worker[1-3] sync && echo 3 > /proc/sys/vm/drop_caches'")
    hyg.add_argument("--tc-script", default="",
                     help="script taking a Mbit/s limit (0 = clear) as $1")
    hyg.add_argument("--settle-s", type=float, default=0.0,
                     help="pause between runs to let the cluster quiesce. Use "
                          "~10 on the cluster: HDFS block deletion is "
                          "asynchronous, and without the pause that disk I/O "
                          "lands inside the next run's monitoring window")

    args = ap.parse_args()

    hr_from_flag = args.sig_rules is not None
    cfg = plan.load_config(args.config)
    specs = plan.expand(cfg, args.phases)

    if args.sig_rules is None:
        apps_cfg = cfg.get("apps") or {}
        args.sig_rules = (apps_cfg.get("a2_cpu") or {}).get("sig_rules")
    if args.sig_rules is None:
        print("error: no --sig-rules and no apps.a2_cpu.sig_rules in "
              f"{args.config}; app 2 would run at run_app.py's default, "
              "a number nobody chose", file=sys.stderr)
        return 2
    if args.apps:
        specs = [s for s in specs if s.app in args.apps]
    if args.sizes:
        specs = [s for s in specs if s.size_gb in args.sizes]
    if args.max_rep:
        specs = [s for s in specs if s.rep <= args.max_rep]

    table = schema.open_table(args.results_dir, "runs")
    done = set() if args.rerun else table.existing_ids(only_ok=True)
    attempted = set() if args.rerun else table.existing_ids()
    todo = [s for s in specs if s.run_id not in done]
    retries = [s for s in todo if s.run_id in attempted]
    if args.limit:
        todo = todo[: args.limit]

    by_phase = Counter(s.phase for s in specs)
    print(f"planned   : {len(specs)} runs  "
          + "  ".join(f"{p}={n}" for p, n in sorted(by_phase.items())))
    print(f"already   : {len(specs) - len([s for s in specs if s.run_id not in done])}")
    print(f"sig_rules : {args.sig_rules}"
          + ("  (from --sig-rules)" if hr_from_flag else
             f"  (from {Path(args.config).name})"))
    print(f"to run    : {len(todo)}"
          + (f"   (of which {len(retries)} are retries of failed runs)"
             if retries else ""))

    if args.dry_run:
        print()
        for spec in todo:
            print(f"  {spec.run_id}  {spec.describe()}")
        return 0
    if not todo:
        print("nothing to do")
        return 0

    todo.sort(key=lambda s: (s.bw_limit_mbit, s.size_gb, s.storage_codec,
                             s.app, s.config, s.shuffle_codec, s.rep))

    current_bw = None
    failures = 0
    t_start = time.perf_counter()

    for i, spec in enumerate(todo, 1):
        if args.tc_script and spec.bw_limit_mbit != current_bw:
            ok = shell(f"{args.tc_script} {spec.bw_limit_mbit}",
                       f"tc limit {spec.bw_limit_mbit}", args.verbose)
            current_bw = spec.bw_limit_mbit if ok else None
            if not ok:
                failures += 1
                print(f"[{i:4}/{len(todo)}] {spec.describe()}  SKIPPED: "
                      "bandwidth limit not in force, no row written", flush=True)
                continue
        if args.drop_cache_cmd:
            shell(args.drop_cache_cmd, "drop-cache", args.verbose)
        if args.settle_s:
            time.sleep(args.settle_s)

        elapsed_total = time.perf_counter() - t_start
        eta = (elapsed_total / (i - 1) * (len(todo) - i + 1)) if i > 1 else 0
        print(f"[{i:4}/{len(todo)}] {spec.describe()}  "
              f"(eta {eta / 60:.0f}m)", flush=True)

        rc, secs = run_one(spec, args)
        if rc != 0:
            failures += 1
            print(f"      FAILED rc={rc} after {secs:.1f}s "
                  f"(row written with status=failed)")
        else:
            print(f"      ok {secs:.1f}s")

        if spec.app == "a3_balanced" and args.output_base and not args.keep_output:
            shell(cleanup_cmd(output_path(args)), "a3 output cleanup", args.verbose)

    if args.tc_script and current_bw not in (None, 0):
        shell(f"{args.tc_script} 0", "tc clear", args.verbose)

    total = time.perf_counter() - t_start
    print(f"\n{len(todo) - failures}/{len(todo)} succeeded in {total / 60:.1f} min")
    print(f"next: python scripts/check_runs.py "
          f"{Path(args.results_dir) / 'runs.csv'} --summary")
    return 1 if failures else 0

if __name__ == "__main__":
    raise SystemExit(main())
