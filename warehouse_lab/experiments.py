from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
from itertools import product
from pathlib import Path
from typing import Any, Literal

import pandas as pd

from .simulation import RunResult, SimulationConfig, WarehouseSimulation


def expand_param_grid(param_grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    if not param_grid:
        return [{}]
    keys = list(param_grid.keys())
    combos = []
    for values in product(*[param_grid[k] for k in keys]):
        combos.append(dict(zip(keys, values)))
    return combos


Objective = Literal["total_cost", "fill_rate"]


@dataclass
class ExperimentConfig:
    simulation: SimulationConfig
    name: str = "single_run"
    notes: str = ""


@dataclass
class SweepConfig:
    param_name: str = ""
    values: list[float] = field(default_factory=list)
    param_grid: dict[str, list[Any]] = field(default_factory=dict)
    replications: int = 5
    base_seed: int = 42
    objective: Objective = "total_cost"
    min_fill_rate: float = 0.95

    def grid_combos(self) -> list[dict[str, Any]]:
        if self.param_grid:
            return expand_param_grid(self.param_grid)
        if self.param_name and self.values:
            return [{self.param_name: v} for v in self.values]
        return [{}]


@dataclass
class BatchResult:
    runs: list[dict[str, Any]]
    aggregated: list[dict[str, Any]]
    best_candidates: list[dict[str, Any]]
    objective: str = "total_cost"
    min_fill_rate: float = 0.95
    infeasible_count: int = 0


class ExperimentService:
    def __init__(self, history_dir: Path):
        self.history_dir = history_dir
        self.history_dir.mkdir(parents=True, exist_ok=True)

    def run_once(self, cfg: SimulationConfig) -> RunResult:
        sim = WarehouseSimulation(cfg)
        sim.run_to(cfg.horizon_minutes)
        return sim.to_result()

    def run_sweep(self, base_cfg: SimulationConfig, sweep: SweepConfig) -> BatchResult:
        runs: list[dict[str, Any]] = []
        combos = sweep.grid_combos()

        for combo in combos:
            for i in range(sweep.replications):
                cfg_dict = asdict(base_cfg)
                cfg_dict.update(combo)
                cfg_dict["seed"] = sweep.base_seed + i
                cfg = SimulationConfig(**cfg_dict)
                result = self.run_once(cfg)
                row: dict[str, Any] = {"replication": i, **combo}
                row.update(result.kpis)
                row["policy_key"] = json.dumps(combo, sort_keys=True)
                runs.append(row)

        df = pd.DataFrame(runs)
        if df.empty:
            return BatchResult(runs=[], aggregated=[], best_candidates=[], objective=sweep.objective)

        group_cols = [c for c in combos[0].keys()] if combos and combos[0] else ["policy_key"]
        if not group_cols:
            group_cols = ["policy_key"]

        agg_spec: dict[str, tuple[str, str]] = {
            "fill_rate_mean": ("fill_rate", "mean"),
            "fill_rate_var": ("fill_rate", "var"),
            "backorders_mean": ("backorders", "mean"),
            "picked_mean": ("picked", "mean"),
            "avg_pick_lt_mean": ("avg_pick_lt", "mean"),
            "total_cost_mean": ("total_cost", "mean"),
            "total_cost_std": ("total_cost", "std"),
            "holding_cost_mean": ("holding_cost", "mean"),
            "stockout_cost_mean": ("stockout_cost", "mean"),
            "production_cost_mean": ("production_cost", "mean"),
            "labor_cost_mean": ("labor_cost", "mean"),
            "lost_cost_mean": ("lost_cost", "mean"),
        }
        existing = {k: v for k, v in agg_spec.items() if v[0] in df.columns}
        grouped = df.groupby(group_cols, dropna=False).agg(**existing).reset_index()

        feasible = grouped[grouped["fill_rate_mean"] >= sweep.min_fill_rate]
        infeasible_count = len(grouped) - len(feasible)

        if sweep.objective == "total_cost":
            sort_cols = ["total_cost_mean", "backorders_mean"]
            ascending = [True, True]
        else:
            sort_cols = ["fill_rate_mean", "backorders_mean"]
            ascending = [False, True]

        if not feasible.empty:
            best = feasible.sort_values(by=sort_cols, ascending=ascending).head(5)
        else:
            best = grouped.sort_values(by=sort_cols, ascending=ascending).head(5)

        return BatchResult(
            runs=df.to_dict(orient="records"),
            aggregated=grouped.to_dict(orient="records"),
            best_candidates=best.to_dict(orient="records"),
            objective=sweep.objective,
            min_fill_rate=sweep.min_fill_rate,
            infeasible_count=infeasible_count,
        )

    def save_run_record(self, name: str, result: RunResult) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = self.history_dir / f"{name}_{stamp}.json"
        payload = {
            "saved_at": datetime.now().isoformat(),
            "name": name,
            "config": result.config,
            "kpis": result.kpis,
            "timeseries": result.timeseries,
            "events": result.events,
            "pick_lead_times": result.pick_lead_times,
            "inbound_lead_times": result.inbound_lead_times,
            "abc_static": result.abc_static,
            "cost_breakdown": result.cost_breakdown,
        }
        file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return file_path

    def load_history(self) -> list[dict[str, Any]]:
        records = []
        for p in sorted(self.history_dir.glob("*.json"), reverse=True):
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
                payload["file"] = str(p)
                records.append(payload)
            except json.JSONDecodeError:
                continue
        return records
