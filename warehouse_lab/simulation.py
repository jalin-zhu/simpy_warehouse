from __future__ import annotations

from dataclasses import asdict, dataclass, field
import random
import statistics
from typing import Any

import simpy

from .catalog import (
    AbcClass,
    BomRecipe,
    CatalogConfig,
    SkuMaster,
    classify_abc,
    default_initial_inventory,
    get_catalog,
)


@dataclass
class SimulationConfig:
    sim_minutes_per_real_second: float = 20.0
    inbound_interval_min: float = 3.0
    inbound_interval_max: float = 8.0
    pick_interval_min: float = 2.0
    pick_interval_max: float = 6.0
    receive_time_min: float = 1.0
    receive_time_max: float = 3.0
    pick_time_min: float = 0.8
    pick_time_max: float = 2.0
    putaway_time_min: float = 0.6
    putaway_time_max: float = 1.5
    workers_receiving: int = 2
    workers_picking: int = 3
    storage_capacity: int = 150
    initial_inventory: int = 60
    seed: int = 42
    horizon_minutes: float = 480.0
    sample_interval_minutes: float = 1.0
    catalog_id: str = "default"
    initial_inventory_by_sku: dict[str, int] | None = None
    reorder_point_multiplier_a: float = 1.0
    reorder_point_multiplier_b: float = 1.0
    reorder_point_multiplier_c: float = 1.0
    production_batch_size: int = 4
    labor_cost_per_minute: float = 0.35
    production_check_interval_min: float = 2.0

    def validate(self) -> None:
        if self.inbound_interval_min <= 0 or self.inbound_interval_max < self.inbound_interval_min:
            raise ValueError("Invalid inbound interval range")
        if self.pick_interval_min <= 0 or self.pick_interval_max < self.pick_interval_min:
            raise ValueError("Invalid order interval range")
        if self.workers_receiving <= 0 or self.workers_picking <= 0:
            raise ValueError("Worker counts must be positive")
        if self.storage_capacity <= 0:
            raise ValueError("Storage capacity must be positive")
        if self.horizon_minutes <= 0:
            raise ValueError("Horizon must be positive")
        if self.sample_interval_minutes <= 0:
            raise ValueError("Sample interval must be positive")
        if self.production_batch_size <= 0:
            raise ValueError("Production batch size must be positive")
        get_catalog(self.catalog_id)


@dataclass
class EventRecord:
    time: float
    event_type: str
    message: str
    quantity: int
    sku_id: str = ""


@dataclass
class RunResult:
    config: dict[str, Any]
    kpis: dict[str, float]
    timeseries: list[dict[str, float]]
    events: list[dict[str, Any]]
    pick_lead_times: list[float]
    inbound_lead_times: list[float]
    abc_static: dict[str, str] = field(default_factory=dict)
    cost_breakdown: dict[str, float] = field(default_factory=dict)


class WarehouseSimulation:
    def __init__(self, cfg: SimulationConfig):
        cfg.validate()
        self.cfg = cfg
        self.catalog: CatalogConfig = get_catalog(cfg.catalog_id)
        self.sku_map = self.catalog.sku_by_id()
        self.recipe_map = self.catalog.recipes_by_output()
        self.abc_static = classify_abc(
            self.catalog.skus,
            self.catalog.abc_threshold_a,
            self.catalog.abc_threshold_b,
        )
        self.reorder_points = self._build_reorder_points()

        self.rng = random.Random(cfg.seed)
        self.env = simpy.Environment()
        self.receiving = simpy.Resource(self.env, capacity=cfg.workers_receiving)
        self.picking = simpy.Resource(self.env, capacity=cfg.workers_picking)

        init = cfg.initial_inventory_by_sku or default_initial_inventory(self.catalog)
        self.inventory: dict[str, float] = {sku_id: float(init.get(sku_id, 0)) for sku_id in self.sku_map}

        self.total_received: dict[str, float] = {sku_id: 0.0 for sku_id in self.sku_map}
        self.total_picked: dict[str, float] = {sku_id: 0.0 for sku_id in self.sku_map}
        self.backorders: dict[str, float] = {sku_id: 0.0 for sku_id in self.sku_map}
        self.lost_inbound = 0
        self.lost_inbound_cost = 0.0
        self.active_inbound = 0
        self.active_pick = 0
        self.active_production = 0

        self.holding_cost = 0.0
        self.stockout_cost = 0.0
        self.labor_cost = 0.0
        self.production_cost = 0.0
        self._prev_backorders = {sku_id: 0.0 for sku_id in self.sku_map}

        self.pick_lead_times: list[float] = []
        self.inbound_lead_times: list[float] = []
        self.events: list[EventRecord] = []
        self.timeseries: list[dict[str, float]] = []

        self._inbound_skus = [s for s in self.catalog.skus if s.sku_type in ("raw", "component")]
        self._finished_skus = [s for s in self.catalog.skus if s.sku_type == "finished"]

        self.env.process(self.inbound_generator())
        for sku in self._finished_skus:
            self.env.process(self.order_generator(sku))
        self.env.process(self.production_scheduler())
        self.env.process(self.metrics_sampler())

    def _abc_multiplier(self, abc: AbcClass) -> float:
        if abc == "A":
            return self.cfg.reorder_point_multiplier_a
        if abc == "B":
            return self.cfg.reorder_point_multiplier_b
        return self.cfg.reorder_point_multiplier_c

    def _build_reorder_points(self) -> dict[str, float]:
        points: dict[str, float] = {}
        for sku in self.catalog.skus:
            abc = self.abc_static[sku.sku_id]
            points[sku.sku_id] = sku.base_reorder_point * self._abc_multiplier(abc)
        return points

    def storage_used(self) -> float:
        return sum(self.inventory[s] * self.sku_map[s].storage_weight for s in self.inventory)

    def storage_free(self) -> float:
        return max(0.0, self.cfg.storage_capacity - self.storage_used())

    def total_inventory_units(self) -> float:
        return sum(self.inventory.values())

    def sample(self, a: float, b: float) -> float:
        return self.rng.uniform(a, b)

    def randint(self, a: int, b: int) -> int:
        return self.rng.randint(a, b)

    def log(self, event_type: str, message: str, quantity: int = 0, sku_id: str = "") -> None:
        self.events.append(
            EventRecord(
                time=self.env.now,
                event_type=event_type,
                message=message,
                quantity=quantity,
                sku_id=sku_id,
            )
        )

    def _weighted_inbound_sku(self) -> SkuMaster:
        weights = []
        for sku in self._inbound_skus:
            abc = self.abc_static[sku.sku_id]
            w = {"A": 3.0, "B": 2.0, "C": 1.0}[abc]
            weights.append(w)
        return self.rng.choices(self._inbound_skus, weights=weights, k=1)[0]

    def inbound_generator(self):
        while True:
            yield self.env.timeout(self.sample(self.cfg.inbound_interval_min, self.cfg.inbound_interval_max))
            sku = self._weighted_inbound_sku()
            qty = self.randint(sku.inbound_qty_min, sku.inbound_qty_max)
            self.env.process(self.handle_inbound(sku.sku_id, qty))

    def order_generator(self, sku: SkuMaster):
        scale = max(0.2, sku.demand_interval_scale)
        while True:
            lo = self.cfg.pick_interval_min * scale
            hi = self.cfg.pick_interval_max * scale
            yield self.env.timeout(self.sample(lo, hi))
            qty = self.randint(sku.order_qty_min, sku.order_qty_max)
            self.env.process(self.handle_pick_order(sku.sku_id, qty))

    def production_scheduler(self):
        while True:
            yield self.env.timeout(self.cfg.production_check_interval_min)
            for output_sku, recipe in self.recipe_map.items():
                if self.inventory.get(output_sku, 0) < self.reorder_points.get(output_sku, 0):
                    self.env.process(self.run_production(recipe))

    def _can_produce(self, recipe: BomRecipe, batches: int) -> bool:
        for input_sku, per_batch in recipe.inputs.items():
            need = per_batch * batches
            if self.inventory.get(input_sku, 0) < need:
                return False
        return True

    def run_production(self, recipe: BomRecipe):
        batches = self.cfg.production_batch_size
        output = recipe.output_sku
        if not self._can_produce(recipe, batches):
            self.log(
                "production_shortage",
                f"Cannot produce {output}: insufficient BOM for {batches} batch(es)",
                batches,
                output,
            )
            return

        self.active_production += 1
        self.log("production_start", f"Start production {output} x{batches}", batches, output)
        with self.picking.request() as req:
            yield req
            yield self.env.timeout(self.sample(recipe.cycle_time_min, recipe.cycle_time_max))
            if not self._can_produce(recipe, batches):
                self.log(
                    "production_shortage",
                    f"Production aborted {output}: BOM consumed by other flows",
                    batches,
                    output,
                )
                self.active_production -= 1
                return

            for input_sku, per_batch in recipe.inputs.items():
                consumed = per_batch * batches
                self.inventory[input_sku] -= consumed
                self.log("bom_consume", f"Consumed {consumed} of {input_sku}", int(consumed), input_sku)

            produced = float(batches)
            self.inventory[output] = self.inventory.get(output, 0) + produced
            self.production_cost += recipe.variable_cost_per_unit * produced
            self.log("production_complete", f"Produced {produced} of {output}", int(produced), output)
        self.active_production -= 1

    def handle_inbound(self, sku_id: str, qty: int):
        sku = self.sku_map[sku_id]
        created_at = self.env.now
        self.active_inbound += 1
        with self.receiving.request() as req:
            yield req
            yield self.env.timeout(self.sample(self.cfg.receive_time_min, self.cfg.receive_time_max))
            yield self.env.timeout(self.sample(self.cfg.putaway_time_min, self.cfg.putaway_time_max))

            unit_weight = sku.storage_weight
            free_units = int(self.storage_free() / unit_weight) if unit_weight > 0 else 0
            accepted = min(qty, free_units)
            lost = qty - accepted
            if accepted > 0:
                self.inventory[sku_id] = self.inventory.get(sku_id, 0) + accepted
                self.total_received[sku_id] += accepted
                self.log("inbound", f"Inbound {sku_id} accepted {accepted}/{qty}", accepted, sku_id)
            if lost > 0:
                self.lost_inbound += lost
                self.lost_inbound_cost += lost * sku.unit_value
                self.log("rejected", f"Inbound {sku_id} rejected {lost}/{qty}", lost, sku_id)
        self.inbound_lead_times.append(self.env.now - created_at)
        self.active_inbound -= 1

    def handle_pick_order(self, sku_id: str, qty: int):
        sku = self.sku_map[sku_id]
        created_at = self.env.now
        self.active_pick += 1
        with self.picking.request() as req:
            yield req
            yield self.env.timeout(self.sample(self.cfg.pick_time_min, self.cfg.pick_time_max))
            available = int(self.inventory.get(sku_id, 0))
            if available >= qty:
                self.inventory[sku_id] -= qty
                self.total_picked[sku_id] += qty
                self.log("outbound", f"Outbound {sku_id} fulfilled {qty}/{qty}", qty, sku_id)
            else:
                partial = available
                short = qty - partial
                if partial > 0:
                    self.inventory[sku_id] -= partial
                    self.total_picked[sku_id] += partial
                    self.log(
                        "outbound_partial",
                        f"Outbound {sku_id} partial {partial}/{qty}",
                        partial,
                        sku_id,
                    )
                self.backorders[sku_id] += short
                self.log("backorder", f"Backorder {sku_id} created {short}", short, sku_id)
        self.pick_lead_times.append(self.env.now - created_at)
        self.active_pick -= 1

    def _accumulate_interval_costs(self, dt: float) -> None:
        days_fraction = dt / 1440.0
        for sku_id, level in self.inventory.items():
            sku = self.sku_map[sku_id]
            self.holding_cost += level * sku.holding_cost_per_day * days_fraction

        for sku_id, bo in self.backorders.items():
            delta = bo - self._prev_backorders[sku_id]
            if delta > 0:
                self.stockout_cost += delta * self.sku_map[sku_id].stockout_penalty
            self._prev_backorders[sku_id] = bo

        rec_util = self.active_inbound / max(1, self.cfg.workers_receiving)
        pick_util = (self.active_pick + self.active_production) / max(1, self.cfg.workers_picking)
        self.labor_cost += (rec_util * self.cfg.workers_receiving + pick_util * self.cfg.workers_picking) * (
            self.cfg.labor_cost_per_minute * dt
        )

    def _inventory_by_abc(self) -> dict[str, float]:
        agg = {"A": 0.0, "B": 0.0, "C": 0.0}
        for sku_id, level in self.inventory.items():
            agg[self.abc_static[sku_id]] += level
        return agg

    def metrics_sampler(self):
        while True:
            dt = self.cfg.sample_interval_minutes
            self._accumulate_interval_costs(dt)

            abc_inv = self._inventory_by_abc()
            total_cost = (
                self.holding_cost
                + self.stockout_cost
                + self.lost_inbound_cost
                + self.labor_cost
                + self.production_cost
            )
            rec_util = self.active_inbound / max(1, self.cfg.workers_receiving)
            pick_util = (self.active_pick + self.active_production) / max(1, self.cfg.workers_picking)

            self.timeseries.append(
                {
                    "time": self.env.now,
                    "inventory": self.total_inventory_units(),
                    "storage_used": self.storage_used(),
                    "received_total": sum(self.total_received.values()),
                    "picked_total": sum(self.total_picked.values()),
                    "backorders_total": sum(self.backorders.values()),
                    "lost_inbound_total": float(self.lost_inbound),
                    "receiving_utilization": rec_util,
                    "picking_utilization": pick_util,
                    "holding_cost_cum": self.holding_cost,
                    "stockout_cost_cum": self.stockout_cost,
                    "lost_cost_cum": self.lost_inbound_cost,
                    "labor_cost_cum": self.labor_cost,
                    "production_cost_cum": self.production_cost,
                    "total_cost_cum": total_cost,
                    "inventory_abc_a": abc_inv["A"],
                    "inventory_abc_b": abc_inv["B"],
                    "inventory_abc_c": abc_inv["C"],
                }
            )
            yield self.env.timeout(dt)

    def step(self, dt_minutes: float) -> None:
        self.env.run(until=self.env.now + max(0.0, dt_minutes))

    def run_to(self, target_minutes: float) -> None:
        self.env.run(until=target_minutes)

    def total_cost(self) -> float:
        return (
            self.holding_cost
            + self.stockout_cost
            + self.lost_inbound_cost
            + self.labor_cost
            + self.production_cost
        )

    def kpis(self) -> dict[str, float]:
        total_picked = sum(self.total_picked.values())
        total_backorders = sum(self.backorders.values())
        demand = total_picked + total_backorders
        fill_rate = total_picked / demand if demand > 0 else 0.0
        abc_inv = self._inventory_by_abc()
        return {
            "sim_time": float(self.env.now),
            "inventory": self.total_inventory_units(),
            "storage_used": self.storage_used(),
            "received": sum(self.total_received.values()),
            "picked": total_picked,
            "backorders": total_backorders,
            "lost_inbound": float(self.lost_inbound),
            "fill_rate": fill_rate,
            "avg_pick_lt": statistics.mean(self.pick_lead_times) if self.pick_lead_times else 0.0,
            "avg_inbound_lt": statistics.mean(self.inbound_lead_times) if self.inbound_lead_times else 0.0,
            "holding_cost": self.holding_cost,
            "stockout_cost": self.stockout_cost,
            "lost_cost": self.lost_inbound_cost,
            "labor_cost": self.labor_cost,
            "production_cost": self.production_cost,
            "total_cost": self.total_cost(),
            "inventory_abc_a": abc_inv["A"],
            "inventory_abc_b": abc_inv["B"],
            "inventory_abc_c": abc_inv["C"],
        }

    def to_result(self) -> RunResult:
        k = self.kpis()
        return RunResult(
            config=asdict(self.cfg),
            kpis=k,
            timeseries=self.timeseries.copy(),
            events=[asdict(x) for x in self.events],
            pick_lead_times=self.pick_lead_times.copy(),
            inbound_lead_times=self.inbound_lead_times.copy(),
            abc_static=dict(self.abc_static),
            cost_breakdown={
                "holding_cost": k["holding_cost"],
                "stockout_cost": k["stockout_cost"],
                "lost_cost": k["lost_cost"],
                "labor_cost": k["labor_cost"],
                "production_cost": k["production_cost"],
                "total_cost": k["total_cost"],
            },
        )
