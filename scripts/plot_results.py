"""Draw the figures the brief's section 6 requires."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt   # noqa: E402
import pandas as pd               # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

GIB = 2 ** 30

SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
MARKERS = ["o", "s", "^", "D", "v"]

CODEC_ORDER = ["none", "snappy", "lz4", "gzip", "zstd"]
CONFIG_ORDER = ["C0", "C1", "C2", "C3"]
APP_ORDER = ["a1_io", "a2_cpu", "a3_balanced"]
APP_LABEL = {"a1_io": "App 1, I/O-bound",
             "a2_cpu": "App 2, CPU-bound",
             "a3_balanced": "App 3, balanced"}

INK = "#0b0b0b"
INK_SOFT = "#52514e"
GRID = "#dcdcd8"


def style(key: str, order: list[str]) -> tuple[str, str]:
    i = order.index(key) % len(SLOTS) if key in order else len(SLOTS) - 1
    return SLOTS[i], MARKERS[i]


def new_axes(title: str, xlabel: str, ylabel: str):
    fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=200)
    ax.set_title(title, color=INK, fontsize=11, loc="left", pad=10)
    ax.set_xlabel(xlabel, color=INK_SOFT, fontsize=9)
    ax.set_ylabel(ylabel, color=INK_SOFT, fontsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK_SOFT, labelsize=8, length=3)
    return fig, ax


def value_fmt(values) -> str:
    """Pick a format that keeps a significant digit at any magnitude."""
    top = max((abs(v) for v in values if v == v), default=0)
    return "%.2f" if top < 2 else ("%.1f" if top < 20 else "%.0f")


def save(fig, ax, out_dir: Path, name: str, table: pd.DataFrame, legend=True):
    handles, labels = ax.get_legend_handles_labels()
    if legend and handles:
        ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 1.0),
                  ncols=min(len(handles), 3), frameon=False, fontsize=8,
                  labelcolor=INK_SOFT, borderaxespad=0.0, columnspacing=1.6,
                  handlelength=1.4)
        ax.set_title(ax.get_title(loc="left"), loc="left", color=INK,
                     fontsize=11, pad=30)
    fig.tight_layout()
    img = out_dir / f"{name}.png"
    fig.savefig(img, facecolor="white")
    plt.close(fig)
    table.to_csv(out_dir / f"{name}.csv", index=False)
    print(f"  wrote {img.name}  (+ {name}.csv, {len(table)} rows)")


def load(results_dir: Path) -> dict:
    out = {}
    runs_path = results_dir / "runs.csv"
    if not runs_path.exists():
        raise SystemExit(f"error: {runs_path} not found")
    runs = pd.read_csv(runs_path)
    before = len(runs)
    runs = runs[runs["status"] == "ok"].copy()
    if len(runs) < before:
        print(f"note: dropped {before - len(runs)} failed run(s)")
    before = len(runs)
    runs = runs.drop_duplicates(subset="run_id", keep="last")
    if len(runs) < before:
        print(f"note: dropped {before - len(runs)} duplicate run_id row(s)")

    rm_path = results_dir / "run_metrics.csv"
    if rm_path.exists():
        rm = pd.read_csv(rm_path)
        rm = rm[rm["host"] == "__cluster__"].drop(columns=["host"])
        thin = rm[pd.to_numeric(rm["coverage"], errors="coerce") < 0.9]
        if len(thin):
            print(f"note: dropped {len(thin)} run(s) with monitoring coverage "
                  "below 90%, rerun them rather than plotting them")
            rm = rm.drop(thin.index)
        runs = runs.merge(rm, on="run_id", how="left")
    else:
        print("note: no run_metrics.csv, figures 2, 3 and 4 need it")

    out["runs"] = runs
    for cand in (results_dir.parent / "micro" / "ec2" / "micro_results.csv",
                 results_dir.parent / "micro" / "micro_results.csv",
                 _ROOT / "results" / "micro" / "ec2" / "micro_results.csv",
                 _ROOT / "results" / "micro" / "micro_results.csv"):
        if cand.exists():
            if "ec2" not in cand.parts:
                print(f"note: micro-benchmark read from {cand}, which is not "
                      "the cluster measurement")
            out["micro"] = pd.read_csv(cand)
            break
    else:
        out["micro"] = None

    ds_path = results_dir / "datasets.csv"
    out["datasets"] = pd.read_csv(ds_path) if ds_path.exists() else None

    sh_path = results_dir / "shuffle_metrics.csv"
    out["shuffle"] = pd.read_csv(sh_path) if sh_path.exists() else None
    if out["shuffle"] is None:
        print("note: no shuffle_metrics.csv, figure 9 needs it "
              "(scripts/shuffle_time.py)")
    return out


def agg(df: pd.DataFrame, by: list[str], value: str, stat: str) -> pd.DataFrame:
    """Central value and spread across repetitions, the error bars of section 6."""
    df = df.dropna(subset=[value])
    if df.empty:
        return pd.DataFrame()
    centre = df.groupby(by)[value].median() if stat == "median" \
        else df.groupby(by)[value].mean()
    out = pd.DataFrame({
        value: centre,
        "sd": df.groupby(by)[value].std().fillna(0.0),
        "n": df.groupby(by)[value].size(),
    }).reset_index()
    return out


def end_labels(ax, entries):
    """Label each line at its right-hand end, nudged apart when they collide."""
    lo, hi = ax.get_ylim()
    x0, x1 = ax.get_xlim()
    gap = (hi - lo) * 0.045
    dx = (x1 - x0) * 0.015
    placed: list[float] = []
    for x, y, text, colour in sorted(entries, key=lambda e: e[1]):
        y_text = y
        for taken in placed:
            if abs(y_text - taken) < gap:
                y_text = taken + gap
        placed.append(y_text)
        ax.text(x + dx, y_text, text, color=colour, fontsize=8,
                va="center", ha="left", clip_on=False)


def size_sweep(runs, out_dir, stat, value, scale, title, ylabel, name,
               series_col="storage_codec", order=None):
    """One line per series, dataset size on x, with error bars."""
    order = order or CODEC_ORDER
    df = runs.dropna(subset=[value]) if value in runs else pd.DataFrame()
    if df.empty:
        print(f"  skipped {name}: no {value} data yet")
        return
    df = df[df["dataset_size_gb"].notna()]

    apps = [a for a in APP_ORDER if a in set(df["app"])]
    for app in apps:
        sub = df[df["app"] == app]
        table = agg(sub, ["dataset_size_gb", series_col], value, stat)
        fname = f"{name}_{app}"
        if table.empty or table["dataset_size_gb"].nunique() < 2:
            n = table["dataset_size_gb"].nunique() if len(table) else 0
            print(f"  skipped {fname}: needs at least two dataset sizes "
                  f"(have {n})")
            continue

        fig, ax = new_axes(f"{title}, {APP_LABEL.get(app, app)}",
                           "Dataset size (GiB)", ylabel)
        marks = []
        for key in [k for k in order if k in set(table[series_col])]:
            s = table[table[series_col] == key].sort_values("dataset_size_gb")
            colour, marker = style(key, order)
            ax.errorbar(s["dataset_size_gb"], s[value] / scale,
                        yerr=s["sd"] / scale, label=key, color=colour,
                        marker=marker, markersize=5, linewidth=2, capsize=3,
                        elinewidth=1)
            last = s.iloc[-1]
            marks.append((last["dataset_size_gb"], last[value] / scale,
                          key, colour))
        ax.set_xticks(sorted(table["dataset_size_gb"].unique()))
        ax.margins(x=0.14)
        end_labels(ax, marks)
        save(fig, ax, out_dir, fname, table)


def fig5_ratio(micro, datasets, out_dir, name="fig5_ratio_by_codec"):
    """Compression ratio per algorithm: the micro prediction next to HDFS."""
    rows = []
    if micro is not None and "scenario" in micro:
        m = micro[(micro["scenario"] == "M1") & (micro["data_profile"] == "log")]
        for codec, grp in m.groupby("codec"):
            rows.append({"codec": codec, "source": "micro-benchmark",
                         "ratio": grp["ratio"].median()})

    if datasets is not None and not datasets.empty:
        d = datasets.drop_duplicates(subset=["path"], keep="last")
        base = d[d["codec"] == "none"].set_index("nominal_size_gb")["bytes"]
        for codec, grp in d[d["codec"] != "none"].groupby("codec"):
            vals = [base[size] / row["bytes"]
                    for size, row in grp.set_index("nominal_size_gb").iterrows()
                    if size in base.index and row["bytes"] > 0]
            if vals:
                rows.append({"codec": codec, "source": "stored in HDFS",
                             "ratio": sum(vals) / len(vals)})
    else:
        print("  note: no datasets.csv, fig5 shows the micro-benchmark only. "
              "Run generate_dataset.py with --results-dir to record the "
              "stored sizes section 5.1 asks for.")

    table = pd.DataFrame(rows)
    if table.empty:
        print(f"  skipped {name}: neither micro nor Spark ratios available")
        return

    codecs = [c for c in CODEC_ORDER if c in set(table["codec"]) and c != "none"]
    sources = list(dict.fromkeys(table["source"]))
    fig, ax = new_axes("Compression ratio by algorithm",
                       "", "Ratio (original / compressed)")
    width = 0.8 / max(len(sources), 1)
    for i, source in enumerate(sources):
        xs, ys = [], []
        for j, codec in enumerate(codecs):
            hit = table[(table["codec"] == codec) & (table["source"] == source)]
            if not hit.empty:
                xs.append(j + (i - (len(sources) - 1) / 2) * width)
                ys.append(hit["ratio"].iloc[0])
        colour, _ = style(source, sources)
        bars = ax.bar(xs, ys, width * 0.92, label=source, color=colour)
        ax.bar_label(bars, fmt="%.2f", fontsize=7, color=INK_SOFT, padding=2)
        del bars
    ax.set_xticks(range(len(codecs)))
    ax.set_xticklabels(codecs)
    save(fig, ax, out_dir, name, table)


def grouped_bars(runs, out_dir, stat, x_col, x_order, series_col, series_order,
                 title, name, xlabel=""):
    table = agg(runs, [x_col, series_col], "duration_s", stat)
    if table.empty:
        print(f"  skipped {name}: no data")
        return
    xs = [v for v in x_order if v in set(table[x_col])]
    series = [v for v in series_order if v in set(table[series_col])]
    if not xs or not series:
        print(f"  skipped {name}: no data")
        return

    fig, ax = new_axes(title, xlabel, "Execution time (s)")
    width = 0.8 / len(series)
    for i, key in enumerate(series):
        pos, vals, errs = [], [], []
        for j, xv in enumerate(xs):
            hit = table[(table[x_col] == xv) & (table[series_col] == key)]
            if not hit.empty:
                pos.append(j + (i - (len(series) - 1) / 2) * width)
                vals.append(hit["duration_s"].iloc[0])
                errs.append(hit["sd"].iloc[0])
        colour, _ = style(key, series_order)
        label = APP_LABEL.get(key, key)
        bars = ax.bar(pos, vals, width * 0.92, yerr=errs, capsize=3,
                      label=label, color=colour,
                      error_kw={"elinewidth": 1, "ecolor": INK_SOFT})
        ax.bar_label(bars, fmt=value_fmt(table["duration_s"]), fontsize=7,
                     color=INK_SOFT, padding=2)
    ax.set_xticks(range(len(xs)))
    ax.set_xticklabels([APP_LABEL.get(v, v) for v in xs], fontsize=8)
    save(fig, ax, out_dir, name, table)


def fig7_workload_panels(runs, out_dir, stat, name="fig7_time_vs_workload"):
    """The project description's curve of execution time vs. workload type."""
    df = runs[runs["phase"] == "S3"] if "phase" in runs else runs
    if df.empty:
        df = runs
    table = agg(df, ["app", "config"], "duration_s", stat)
    if table.empty:
        print(f"  skipped {name}: no data")
        return
    apps = [a for a in APP_ORDER if a in set(table["app"])]
    cfgs = [c for c in CONFIG_ORDER if c in set(table["config"])]
    if not apps or not cfgs:
        print(f"  skipped {name}: no data")
        return

    fig, axes = plt.subplots(1, len(apps), figsize=(2.65 * len(apps), 3.6),
                             dpi=200)
    axes = list(axes) if len(apps) > 1 else [axes]
    for ax, app in zip(axes, apps):
        hit = table[table["app"] == app].set_index("config")
        vals = [float(hit["duration_s"].get(c, float("nan"))) for c in cfgs]
        errs = [float(hit["sd"].get(c, 0.0)) for c in cfgs]
        bars = ax.bar(range(len(cfgs)), vals, 0.66, yerr=errs, capsize=3,
                      color=[style(c, CONFIG_ORDER)[0] for c in cfgs],
                      error_kw={"elinewidth": 1, "ecolor": INK_SOFT})
        ax.bar_label(bars, fmt=value_fmt(vals), fontsize=7, color=INK_SOFT,
                     padding=2)
        ax.set_title(APP_LABEL.get(app, app), color=INK, fontsize=9.5,
                     loc="left", pad=6)
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels(cfgs, fontsize=8)
        top = max((v for v in vals if v == v), default=1.0)
        ax.set_ylim(0, top * 1.24)
        ax.grid(axis="y", color=GRID, linewidth=0.7)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(GRID)
        ax.tick_params(colors=INK_SOFT, labelsize=8, length=3)
    axes[0].set_ylabel("Execution time (s)", color=INK_SOFT, fontsize=9)
    fig.suptitle("Execution time vs. workload type, by configuration",
                 color=INK, fontsize=11, x=0.012, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    img = out_dir / f"{name}.png"
    fig.savefig(img, facecolor="white")
    plt.close(fig)
    table.to_csv(out_dir / f"{name}.csv", index=False)
    print(f"  wrote {img.name}  (+ {name}.csv, {len(table)} rows)")


def fig8_bandwidth(runs, out_dir, stat, name="fig8_time_vs_bandwidth"):
    """The crossover: at which link speed does shuffle compression start to pay?"""
    df = runs[runs["bw_limit_mbit"].notna()]
    if df.empty or df["bw_limit_mbit"].nunique() < 2:
        print(f"  skipped {name}: needs runs at two or more bandwidth limits")
        return
    cell = [c for c in ("dataset_size_gb", "storage_codec", "shuffle_codec")
            if c in df.columns]
    picked = []
    for app in sorted(set(df["app"])):
        sub = df[df["app"] == app]
        swept = sub.groupby("config")["bw_limit_mbit"].nunique()
        sub = sub[sub["config"].isin(swept[swept >= 2].index)]
        throttled = sub[sub["bw_limit_mbit"] > 0]
        if cell and not throttled.empty:
            keys = set(map(tuple, throttled[cell].astype(str).to_numpy()))
            same = sub[cell].astype(str).apply(tuple, axis=1).isin(keys)
            sub = sub[same]
        if not sub.empty and sub["bw_limit_mbit"].nunique() >= 2:
            picked.append((app, sub))
    if not picked:
        print(f"  skipped {name}: no configuration was swept across bandwidths")
        return
    for app, sub in picked:
        _fig8_one(sub, out_dir, stat,
                  f"{name}_{app}" if len(picked) > 1 else name,
                  APP_LABEL.get(app, app))


def _fig8_one(df, out_dir, stat, name, app_label):
    table = agg(df, ["bw_limit_mbit", "config"], "duration_s", stat)
    order = sorted(table["bw_limit_mbit"].unique(), key=lambda v: (v == 0, v))
    pos = {v: i for i, v in enumerate(order)}

    fig, ax = new_axes(f"Execution time vs. link bandwidth, {app_label}",
                       "Per-node egress limit (Mbit/s)", "Execution time (s)")
    for cfg in [c for c in CONFIG_ORDER if c in set(table["config"])]:
        s = table[table["config"] == cfg].copy()
        s["x"] = s["bw_limit_mbit"].map(pos)
        s = s.sort_values("x")
        colour, marker = style(cfg, CONFIG_ORDER)
        label = {"C0": "C0, no compression",
                 "C2": "C2, shuffle compressed"}.get(cfg, cfg)
        ax.errorbar(s["x"], s["duration_s"], yerr=s["sd"], label=label,
                    color=colour, marker=marker, markersize=5, linewidth=2,
                    capsize=3, elinewidth=1)
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels(["unthrottled" if v == 0 else f"{v:g}" for v in order])
    save(fig, ax, out_dir, name, table)


def cluster_cores(results_dir: Path, runs: pd.DataFrame) -> int | None:
    """Executor cores in the whole cluster, for turning summed task time into a wall-clock equivalent."""
    cores = pd.to_numeric(runs.get("executor_cores"), errors="coerce").dropna()
    per = int(cores.mode().iloc[0]) if len(cores) else None
    workers = None
    for cand in (results_dir / "config" / "experiment.yaml",
                 results_dir.parent.parent / "config" / "experiment.yaml",
                 _ROOT / "config" / "experiment.yaml"):
        if cand.exists():
            try:
                from common.plan import load_config
                workers = (load_config(cand).get("cluster") or {}).get("num_workers")
            except Exception:
                workers = None
            break
    if per and workers:
        return per * int(workers)
    return None


def fig9_shuffle_wait(shuffle, runs, out_dir, results_dir,
                      name="fig9_shuffle_wait"):
    """Where the shuffle stage spends its time as the link gets narrower."""
    if shuffle is None or shuffle.empty:
        print(f"  skipped {name}: no shuffle_metrics.csv")
        return
    cores = cluster_cores(results_dir, runs)
    if not cores:
        print(f"  skipped {name}: cannot tell how many executor cores the "
              "cluster had, so summed task time cannot be scaled")
        return

    df = shuffle.copy()
    df["bw"] = pd.to_numeric(df["bw_limit_mbit"], errors="coerce").fillna(0)
    swept = df[df["bw"] > 0]
    if swept.empty:
        print(f"  skipped {name}: no throttled runs")
        return
    app = swept.groupby("app")["log_shuffle_read_bytes"].median().idxmax()
    size = swept[swept["app"] == app]["dataset_size_gb"].mode().iloc[0]
    keep = df[(df["app"] == app) & (df["dataset_size_gb"] == size)]
    cfgs = sorted(set(swept[swept["app"] == app]["config"]))
    keep = keep[keep["config"].isin(cfgs)]
    cell = ["storage_codec", "shuffle_codec"]
    keys = set(map(tuple, swept[swept["app"] == app][cell].astype(str).to_numpy()))
    keep = keep[keep[cell].astype(str).apply(tuple, axis=1).isin(keys)]
    if keep.empty or keep["bw"].nunique() < 2:
        print(f"  skipped {name}: not enough rows after matching the cell")
        return

    g = keep.groupby(["bw", "config"]).agg(
        n=("run_id", "size"),
        stage_s=("shuffle_stage_s", "median"),
        fetch_sum_s=("fetch_wait_ms", lambda s: s.median() / 1000.0),
        shuffle_read_gib=("log_shuffle_read_bytes",
                          lambda s: s.median() / GIB)).reset_index()
    g["wait_s"] = g["fetch_sum_s"] / cores
    g["wait_s"] = g[["wait_s", "stage_s"]].min(axis=1)
    g["rest_s"] = g["stage_s"] - g["wait_s"]
    g["wait_pct"] = (100 * g["wait_s"] / g["stage_s"]).round(1)

    order = sorted(g["bw"].unique(), key=lambda v: (v == 0, v))
    cfg_order = [c for c in CONFIG_ORDER if c in set(g["config"])]
    fig, ax = new_axes(
        f"Where the shuffle stage goes, {APP_LABEL.get(app, app)}, {size:g} GiB",
        "Per-node egress limit (Mbit/s)", "Shuffle stage (s)")
    width = 0.8 / max(len(cfg_order), 1)
    for i, cfg in enumerate(cfg_order):
        pos, wait, rest, lab = [], [], [], []
        for j, bw in enumerate(order):
            hit = g[(g["bw"] == bw) & (g["config"] == cfg)]
            if hit.empty:
                continue
            pos.append(j + (i - (len(cfg_order) - 1) / 2) * width)
            wait.append(hit["wait_s"].iloc[0])
            rest.append(hit["rest_s"].iloc[0])
            lab.append(f"{hit['wait_pct'].iloc[0]:.0f}%")
        colour, _ = style(cfg, CONFIG_ORDER)
        label = {"C0": "C0, no compression",
                 "C2": "C2, shuffle compressed"}.get(cfg, cfg)
        ax.bar(pos, wait, width * 0.92, color=colour, label=label,
               edgecolor="white", linewidth=1)
        bars = ax.bar(pos, rest, width * 0.92, bottom=wait, color=colour,
                      alpha=0.28, edgecolor="white", linewidth=1)
        ax.bar_label(bars, labels=lab, fontsize=7, color=INK_SOFT, padding=2)
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels(["unthrottled" if v == 0 else f"{v:g}" for v in order])
    from matplotlib.patches import Patch
    handles, labels = ax.get_legend_handles_labels()
    handles += [Patch(facecolor=INK_SOFT),
                Patch(facecolor=INK_SOFT, alpha=0.28)]
    labels += ["blocked waiting for shuffle blocks", "rest of the stage"]
    ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 1.0),
              ncols=2, frameon=False, fontsize=8, labelcolor=INK_SOFT,
              borderaxespad=0.0, columnspacing=1.6, handlelength=1.4)
    ax.set_title(ax.get_title(loc="left"), loc="left", color=INK,
                 fontsize=11, pad=44)
    save(fig, ax, out_dir, name, g, legend=False)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results-dir", default=str(_ROOT / "results" / "main"))
    ap.add_argument("--out-dir", help="default: <results-dir>/figures")
    ap.add_argument("--stat", choices=("mean", "median"), default="median",
                    help="central value across repetitions (default median; "
                         "error bars are the standard deviation either way)")
    ap.add_argument("--only", nargs="+", type=int,
                    help="figure numbers to draw, e.g. --only 1 6")
    args = ap.parse_args()

    results = Path(args.results_dir)
    out_dir = Path(args.out_dir) if args.out_dir else results / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)

    data = load(results)
    runs, micro, datasets = data["runs"], data["micro"], data["datasets"]
    shuffle = data["shuffle"]
    print(f"{len(runs)} usable run(s); figures -> {out_dir}")

    want = set(args.only) if args.only else set(range(1, 10))
    bw_all = runs
    if "bw_limit_mbit" in runs:
        runs = runs[runs["bw_limit_mbit"].fillna(0) == 0]

    storage = runs
    if "shuffle_compress" in runs:
        off = runs["shuffle_compress"].astype(str).str.lower()
        storage = runs[off.isin(["false", "", "nan", "none"])]
        if storage.empty:
            storage = runs

    if 1 in want:
        size_sweep(storage, out_dir, args.stat, "duration_s", 1,
                   "Execution time vs. dataset size", "Execution time (s)",
                   "fig1_time_vs_size")
    if 2 in want:
        size_sweep(storage, out_dir, args.stat, "cpu_seconds", 1,
                   "CPU consumption vs. dataset size",
                   "CPU time, whole cluster (s)", "fig2_cpu_vs_size")
    if 3 in want:
        size_sweep(storage, out_dir, args.stat, "disk_read_bytes", GIB,
                   "Disk read volume vs. dataset size",
                   "Disk read, whole cluster (GiB)", "fig3_disk_vs_size")
    if 4 in want:
        size_sweep(storage, out_dir, args.stat, "net_tx_bytes", GIB,
                   "Network traffic vs. dataset size",
                   "Bytes sent, whole cluster (GiB)", "fig4_net_vs_size",
                   series_col="config", order=CONFIG_ORDER)
    if 5 in want:
        fig5_ratio(micro, datasets, out_dir)
    if 6 in want:
        s3 = runs[runs["phase"] == "S3"] if "phase" in runs else runs
        grouped_bars(s3 if not s3.empty else runs, out_dir, args.stat,
                     "config", CONFIG_ORDER, "app", APP_ORDER,
                     "Execution time vs. compression configuration",
                     "fig6_time_vs_config")
    if 7 in want:
        fig7_workload_panels(runs, out_dir, args.stat)
    if 8 in want:
        fig8_bandwidth(bw_all, out_dir, args.stat)
    if 9 in want:
        fig9_shuffle_wait(shuffle, bw_all, out_dir, results)

    print("\nEvery figure has a .csv beside it with the exact numbers plotted "
          "-- quote those in the report rather than reading the image.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
