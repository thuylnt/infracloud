"""Expand config/experiment.yaml into the concrete list of runs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from common import schema


@dataclass(frozen=True)
class RunSpec:
    """One cell of the experiment matrix: one process, one row in runs.csv."""

    phase: str
    scenario_tag: str
    app: str
    size_gb: float
    config: str
    storage_codec: str
    shuffle_codec: str
    bw_limit_mbit: int
    rep: int

    @property
    def size_tag(self) -> str:
        return f"{self.size_gb:g}"

    @property
    def run_id(self) -> str:
        return schema.make_run_id(
            phase=self.phase, app=self.app, size_gb=self.size_tag,
            config=self.config, storage_codec=self.storage_codec,
            shuffle_codec=self.shuffle_codec, bw=self.bw_limit_mbit,
            rep=self.rep, tag=self.scenario_tag,
        )

    def cli_args(self) -> list[str]:
        """Arguments for src/apps/run_app.py, minus environment-specific ones."""
        args = [
            "--app", self.app,
            "--config", self.config,
            "--size-gb", self.size_tag,
            "--phase", self.phase,
            "--scenario-tag", self.scenario_tag,
            "--rep", str(self.rep),
            "--bw-limit-mbit", str(self.bw_limit_mbit),
        ]
        if self.storage_codec != "none":
            args += ["--storage-codec", self.storage_codec]
        if self.shuffle_codec != "none":
            args += ["--shuffle-codec", self.shuffle_codec]
        return args

    def describe(self) -> str:
        return (f"{self.app:13} {self.size_tag:>4}GiB {self.config} "
                f"st={self.storage_codec:7} sh={self.shuffle_codec:7} "
                f"bw={self.bw_limit_mbit or '-':>5} rep={self.rep}")


def _as_list(value, default: Sequence) -> list:
    if value is None:
        return list(default)
    return list(value) if isinstance(value, (list, tuple)) else [value]


def expand_block(phase: str, tag: str, block: dict, defaults: dict) -> list[RunSpec]:
    apps = _as_list(block.get("apps"), defaults.get("apps", []))
    sizes = _as_list(block.get("sizes_gb"), defaults.get("sizes_gb", [10]))
    configs = _as_list(block.get("configs"), defaults.get("configs", ["C0"]))
    reps = int(block.get("reps", defaults.get("reps", 3)))
    bws = _as_list(block.get("bw_limit_mbit"), [0])
    default_codec = defaults.get("default_codec", "snappy")

    storage_pool = _as_list(block.get("storage_codecs"), [default_codec])
    shuffle_pool = _as_list(block.get("shuffle_codecs"), [default_codec])
    storage_pool = [c for c in storage_pool if c != "none"] or [default_codec]
    shuffle_pool = [c for c in shuffle_pool if c != "none"] or [default_codec]

    out: list[RunSpec] = []
    for app in apps:
        for size in sizes:
            for config in configs:
                storage_on, comm_on = schema.CONFIG_MATRIX[config]
                for st in (storage_pool if storage_on else ["none"]):
                    for sh in (shuffle_pool if comm_on else ["none"]):
                        for bw in bws:
                            for rep in range(1, reps + 1):
                                out.append(RunSpec(
                                    phase=phase, scenario_tag=tag, app=app,
                                    size_gb=float(size), config=config,
                                    storage_codec=st, shuffle_codec=sh,
                                    bw_limit_mbit=int(bw), rep=rep,
                                ))
    return out


def expand(cfg: dict, phases: Iterable[str] | None = None) -> list[RunSpec]:
    """Expand every scenario (or only the named phases) into RunSpecs."""
    defaults = {
        "default_codec": cfg.get("compression", {}).get("default_codec", "snappy"),
    }
    wanted = set(phases) if phases else None

    specs: list[RunSpec] = []
    for phase, scenario in (cfg.get("scenarios") or {}).items():
        if wanted and phase not in wanted:
            continue
        tag = scenario.get("tag", phase)
        blocks = scenario.get("blocks")
        if blocks:
            for block in blocks:
                specs += expand_block(
                    phase, f"{tag}:{block.get('name', '')}".rstrip(":"),
                    block, defaults)
        else:
            specs += expand_block(phase, tag, scenario, defaults)

    seen, unique = set(), []
    for spec in specs:
        if spec.run_id not in seen:
            seen.add(spec.run_id)
            unique.append(spec)
    return unique


def load_config(path: str | Path) -> dict:
    import yaml
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)
