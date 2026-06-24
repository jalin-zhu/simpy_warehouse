from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .experiments import ExperimentService, SweepConfig
from .simulation import SimulationConfig


Objective = Literal["total_cost", "fill_rate"]


@dataclass
class CostBreakdown:
    holding_cost: float
    stockout_cost: float
    lost_cost: float
    labor_cost: float
    production_cost: float
    total_cost: float
    fill_rate: float
    backorders: float


@dataclass
class PolicyRecommendation:
    best_candidates: list[dict[str, Any]]
    aggregated: list[dict[str, Any]]
    objective: str
    min_fill_rate: float
    feasible_count: int


def evaluate_policy(cfg: SimulationConfig, service: ExperimentService | None = None) -> CostBreakdown:
    if service is None:
        from pathlib import Path

        service = ExperimentService(Path("."))
    result = service.run_once(cfg)
    k = result.kpis
    return CostBreakdown(
        holding_cost=k.get("holding_cost", 0.0),
        stockout_cost=k.get("stockout_cost", 0.0),
        lost_cost=k.get("lost_cost", 0.0),
        labor_cost=k.get("labor_cost", 0.0),
        production_cost=k.get("production_cost", 0.0),
        total_cost=k.get("total_cost", 0.0),
        fill_rate=k.get("fill_rate", 0.0),
        backorders=k.get("backorders", 0.0),
    )


def recommend_policy(
    base_cfg: SimulationConfig,
    sweep: SweepConfig,
    service: ExperimentService,
) -> PolicyRecommendation:
    batch = service.run_sweep(base_cfg, sweep)
    feasible = [
        row
        for row in batch.aggregated
        if row.get("fill_rate_mean", 0.0) >= sweep.min_fill_rate
    ]
    return PolicyRecommendation(
        best_candidates=batch.best_candidates,
        aggregated=batch.aggregated,
        objective=sweep.objective,
        min_fill_rate=sweep.min_fill_rate,
        feasible_count=len(feasible),
    )
