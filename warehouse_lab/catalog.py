from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

AbcClass = Literal["A", "B", "C"]
SkuType = Literal["raw", "component", "finished"]


@dataclass
class SkuMaster:
    sku_id: str
    name: str
    unit_value: float
    holding_cost_per_day: float
    stockout_penalty: float
    annual_demand_units: float
    base_reorder_point: float
    sku_type: SkuType
    storage_weight: float = 1.0
    demand_interval_scale: float = 1.0
    inbound_qty_min: int = 5
    inbound_qty_max: int = 20
    order_qty_min: int = 2
    order_qty_max: int = 12


@dataclass
class BomRecipe:
    output_sku: str
    inputs: dict[str, float]
    cycle_time_min: float = 4.0
    cycle_time_max: float = 8.0
    variable_cost_per_unit: float = 1.5


@dataclass
class CatalogConfig:
    skus: list[SkuMaster]
    recipes: list[BomRecipe]
    abc_threshold_a: float = 0.80
    abc_threshold_b: float = 0.95

    def sku_by_id(self) -> dict[str, SkuMaster]:
        return {s.sku_id: s for s in self.skus}

    def recipes_by_output(self) -> dict[str, BomRecipe]:
        return {r.output_sku: r for r in self.recipes}


def classify_abc(
    skus: list[SkuMaster],
    threshold_a: float = 0.80,
    threshold_b: float = 0.95,
) -> dict[str, AbcClass]:
    """Classify SKUs by annual consumption value (classic ABC pareto)."""
    values = [(s.sku_id, s.annual_demand_units * s.unit_value) for s in skus]
    values.sort(key=lambda x: x[1], reverse=True)
    total = sum(v for _, v in values)
    if total <= 0:
        return {sku_id: "C" for sku_id, _ in values}

    result: dict[str, AbcClass] = {}
    cumulative = 0.0
    for sku_id, val in values:
        cumulative += val / total
        if cumulative <= threshold_a:
            result[sku_id] = "A"
        elif cumulative <= threshold_b:
            result[sku_id] = "B"
        else:
            result[sku_id] = "C"
    return result


def default_initial_inventory(catalog: CatalogConfig) -> dict[str, int]:
    return {
        "RAW_A1": 25,
        "RAW_A2": 22,
        "COMP_B1": 18,
        "FG_X": 12,
        "FG_Y": 10,
    }


def build_default_catalog() -> CatalogConfig:
    skus = [
        SkuMaster(
            sku_id="RAW_A1",
            name="High-Value Raw A1",
            unit_value=48.0,
            holding_cost_per_day=2.4,
            stockout_penalty=120.0,
            annual_demand_units=5200,
            base_reorder_point=18,
            sku_type="raw",
            storage_weight=1.0,
            demand_interval_scale=1.0,
        ),
        SkuMaster(
            sku_id="RAW_A2",
            name="High-Value Raw A2",
            unit_value=42.0,
            holding_cost_per_day=2.1,
            stockout_penalty=105.0,
            annual_demand_units=4800,
            base_reorder_point=16,
            sku_type="raw",
            storage_weight=1.0,
            demand_interval_scale=1.0,
        ),
        SkuMaster(
            sku_id="COMP_B1",
            name="Semi-Finished B1",
            unit_value=18.0,
            holding_cost_per_day=0.9,
            stockout_penalty=45.0,
            annual_demand_units=3600,
            base_reorder_point=14,
            sku_type="component",
            storage_weight=1.2,
            demand_interval_scale=1.4,
        ),
        SkuMaster(
            sku_id="FG_X",
            name="Finished Good X",
            unit_value=95.0,
            holding_cost_per_day=1.2,
            stockout_penalty=180.0,
            annual_demand_units=6200,
            base_reorder_point=10,
            sku_type="finished",
            storage_weight=1.5,
            demand_interval_scale=0.85,
            order_qty_min=3,
            order_qty_max=10,
        ),
        SkuMaster(
            sku_id="FG_Y",
            name="Finished Good Y",
            unit_value=88.0,
            holding_cost_per_day=1.0,
            stockout_penalty=165.0,
            annual_demand_units=5800,
            base_reorder_point=9,
            sku_type="finished",
            storage_weight=1.5,
            demand_interval_scale=0.9,
            order_qty_min=3,
            order_qty_max=9,
        ),
    ]
    recipes = [
        BomRecipe(
            output_sku="FG_X",
            inputs={"RAW_A1": 2.0, "COMP_B1": 1.0},
            cycle_time_min=4.0,
            cycle_time_max=7.0,
            variable_cost_per_unit=3.5,
        ),
        BomRecipe(
            output_sku="FG_Y",
            inputs={"RAW_A2": 1.0, "COMP_B1": 2.0},
            cycle_time_min=5.0,
            cycle_time_max=8.0,
            variable_cost_per_unit=3.0,
        ),
    ]
    return CatalogConfig(skus=skus, recipes=recipes)


CATALOG_REGISTRY: dict[str, CatalogConfig] = {
    "default": build_default_catalog(),
}


def get_catalog(catalog_id: str = "default") -> CatalogConfig:
    if catalog_id not in CATALOG_REGISTRY:
        raise ValueError(f"Unknown catalog_id: {catalog_id}")
    return CATALOG_REGISTRY[catalog_id]


def catalog_abc_table(catalog_id: str = "default") -> list[dict]:
    catalog = get_catalog(catalog_id)
    abc = classify_abc(catalog.skus, catalog.abc_threshold_a, catalog.abc_threshold_b)
    rows = []
    for sku in catalog.skus:
        annual_value = sku.annual_demand_units * sku.unit_value
        rows.append(
            {
                "sku_id": sku.sku_id,
                "name": sku.name,
                "abc_class": abc[sku.sku_id],
                "annual_demand_units": sku.annual_demand_units,
                "unit_value": sku.unit_value,
                "annual_value": annual_value,
                "holding_cost_per_day": sku.holding_cost_per_day,
                "sku_type": sku.sku_type,
            }
        )
    rows.sort(key=lambda r: r["annual_value"], reverse=True)
    return rows
