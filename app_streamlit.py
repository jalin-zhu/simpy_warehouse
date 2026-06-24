from __future__ import annotations

from dataclasses import asdict
from io import BytesIO
import json
import math
from pathlib import Path
import time

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd
import streamlit as st

from warehouse_lab.catalog import catalog_abc_table, get_catalog
from warehouse_lab.experiments import ExperimentService, SweepConfig
from warehouse_lab.simulation import SimulationConfig, WarehouseSimulation


ROOT = Path(__file__).parent
EXPORT_DIR = ROOT / "exports"
HISTORY_DIR = ROOT / "history"
PRESET_DIR = EXPORT_DIR / "presets"
EXPORT_DIR.mkdir(exist_ok=True)
PRESET_DIR.mkdir(exist_ok=True)
service = ExperimentService(HISTORY_DIR)

SCENARIOS = {
    "Default": {},
    "High Load": {
        "pick_interval_min": 1.0,
        "pick_interval_max": 3.0,
        "inbound_interval_min": 4.0,
        "inbound_interval_max": 9.0,
    },
    "Low Capacity": {"storage_capacity": 80},
    "High Workforce": {"workers_receiving": 4, "workers_picking": 6},
    "Cost Focused": {
        "storage_capacity": 90,
        "reorder_point_multiplier_a": 0.9,
        "reorder_point_multiplier_b": 0.85,
        "production_batch_size": 3,
        "labor_cost_per_minute": 0.5,
    },
}

SWEEP_PARAMS = [
    "workers_picking",
    "workers_receiving",
    "storage_capacity",
    "pick_interval_min",
    "inbound_interval_min",
    "reorder_point_multiplier_a",
    "reorder_point_multiplier_b",
    "reorder_point_multiplier_c",
    "production_batch_size",
]


def _default_cfg_dict() -> dict:
    return asdict(SimulationConfig())


def _ensure_state() -> None:
    if "cfg" not in st.session_state:
        st.session_state.cfg = _default_cfg_dict()
    if "sim" not in st.session_state:
        st.session_state.sim = None
    if "running" not in st.session_state:
        st.session_state.running = False
    if "step_minutes" not in st.session_state:
        st.session_state.step_minutes = 10.0
    if "speed_x" not in st.session_state:
        st.session_state.speed_x = 1.0
    if "batch_result" not in st.session_state:
        st.session_state.batch_result = None


def _init_sim(cfg: SimulationConfig) -> None:
    st.session_state.sim = WarehouseSimulation(cfg)
    st.session_state.running = False


def _ts_df(sim: WarehouseSimulation) -> pd.DataFrame:
    return pd.DataFrame(sim.timeseries)


def _event_df(sim: WarehouseSimulation) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "time": x.time,
                "event_type": x.event_type,
                "message": x.message,
                "quantity": x.quantity,
                "sku_id": x.sku_id,
            }
            for x in sim.events
        ]
    )


def _render_kpis(sim: WarehouseSimulation) -> None:
    k = sim.kpis()
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Sim Time", f"{k['sim_time']:.1f} min")
    c2.metric("Inventory", f"{k['inventory']:.0f}")
    c3.metric("Fill Rate", f"{k['fill_rate'] * 100:.1f}%")
    c4.metric("Total Cost", f"{k['total_cost']:.1f}")
    c5.metric("Holding Cost", f"{k['holding_cost']:.1f}")
    c6.metric("Stockout Cost", f"{k['stockout_cost']:.1f}")
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("Backorders", f"{k['backorders']:.0f}")
    d2.metric("Production Cost", f"{k['production_cost']:.1f}")
    d3.metric("Lost Inbound", f"{k['lost_inbound']:.0f}")
    d4.metric("Storage Used", f"{k['storage_used']:.1f}")


def _png_from_series(df: pd.DataFrame, cols: list[str], title: str) -> bytes:
    fig, ax = plt.subplots(figsize=(8, 4))
    for col in cols:
        if col in df.columns:
            ax.plot(df["time"], df[col], label=col)
    ax.set_title(title)
    ax.set_xlabel("Time (min)")
    ax.legend()
    fig.tight_layout()
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=140)
    plt.close(fig)
    buf.seek(0)
    return buf.read()


ABC_COLORS = {"A": "#E74C3C", "B": "#F39C12", "C": "#3498DB"}


def _render_warehouse_canvas(sim: WarehouseSimulation) -> plt.Figure:
    """Render a top-down visual canvas of the warehouse state using Matplotlib."""
    fig = plt.figure(figsize=(13, 7.5), facecolor="#FAFAFA")
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1.15], hspace=0.38, wspace=0.32,
                          left=0.05, right=0.97, top=0.94, bottom=0.08)

    ax_stations = fig.add_subplot(gs[0, 0])
    _draw_stations_panel(ax_stations, sim)

    ax_storage = fig.add_subplot(gs[0, 1])
    _draw_storage_grid(ax_storage, sim)

    ax_bars = fig.add_subplot(gs[1, :])
    _draw_sku_bars(ax_bars, sim)

    return fig


def _draw_stations_panel(ax: plt.Axes, sim: WarehouseSimulation) -> None:
    """Draw receiving, picking and production station status."""
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 10)
    ax.axis("off")
    ax.set_title("Station Status", fontsize=11, fontweight="bold", pad=6)

    rec_workers = sim.cfg.workers_receiving
    pick_workers = sim.cfg.workers_picking
    active_rec = sim.active_inbound
    active_pick = sim.active_pick + sim.active_production

    # --- Receiving Zone (left side) ---
    ax.text(1.5, 9.3, "RECEIVING", ha="center", fontsize=9, fontweight="bold", color="#2C3E50")
    for i in range(max(rec_workers, 1)):
        x = 1.5 + (i - (max(rec_workers, 1) - 1) / 2) * 1.3
        y = 8.0
        color = "#27AE60" if i < active_rec else "#BDC3C7"
        ax.add_patch(plt.Circle((x, y), 0.42, facecolor=color, edgecolor="#7F8C8D", linewidth=1.2))
        label = "Busy" if i < active_rec else "Idle"
        ax.text(x, y - 0.75, label, ha="center", fontsize=7, color="#555")
    ax.text(1.5, 6.3, f"{active_rec} / {rec_workers} busy", ha="center", fontsize=8,
            color="#E74C3C" if active_rec >= rec_workers else "#27AE60")

    # --- Picking Zone (right side) ---
    ax.text(8.5, 9.3, "PICKING + PROD", ha="center", fontsize=9, fontweight="bold", color="#2C3E50")
    for i in range(max(pick_workers, 1)):
        x = 8.5 + (i - (max(pick_workers, 1) - 1) / 2) * 1.3
        y = 8.0
        color = "#2980B9" if i < active_pick else "#BDC3C7"
        ax.add_patch(plt.Circle((x, y), 0.42, facecolor=color, edgecolor="#7F8C8D", linewidth=1.2))
        label = "Busy" if i < active_pick else "Idle"
        ax.text(x, y - 0.75, label, ha="center", fontsize=7, color="#555")
    ax.text(8.5, 6.3, f"{active_pick} / {pick_workers} busy", ha="center", fontsize=8,
            color="#E74C3C" if active_pick >= pick_workers else "#2980B9")

    # --- Production Zone (center bottom) ---
    ax.text(5.0, 4.5, "PRODUCTION", ha="center", fontsize=9, fontweight="bold", color="#2C3E50")
    prod_active = sim.active_production > 0
    prod_color = "#8E44AD" if prod_active else "#BDC3C7"
    rect = plt.Rectangle((3.0, 2.8), 4.0, 1.2, facecolor=prod_color, edgecolor="#7F8C8D",
                          linewidth=1.5, alpha=0.85)
    ax.add_patch(rect)
    status_text = f"ACTIVE ({sim.active_production} job)" if prod_active else "IDLE"
    ax.text(5.0, 3.4, status_text, ha="center", va="center", fontsize=9,
            fontweight="bold", color="white" if prod_active else "#555")

    # --- Separator lines ---
    ax.plot([0.2, 9.8], [5.5, 5.5], color="#BDC3C7", linewidth=0.8, linestyle="--")
    ax.plot([5.0, 5.0], [5.5, 9.5], color="#BDC3C7", linewidth=0.8, linestyle="--")


def _draw_storage_grid(ax: plt.Axes, sim: WarehouseSimulation) -> None:
    """Draw storage capacity as a grid heatmap colored by ABC class."""
    capacity = sim.cfg.storage_capacity
    used = sim.storage_used()
    cols = min(15, max(8, int(math.ceil(math.sqrt(capacity * 1.2)))))
    rows = int(math.ceil(capacity / cols))

    # Build cell data: assign ABC classes proportionally based on inventory weight
    abc_weighted: dict[str, float] = {"A": 0.0, "B": 0.0, "C": 0.0}
    for sku_id, qty in sim.inventory.items():
        abc = sim.abc_static.get(sku_id, "C")
        weight = sim.sku_map[sku_id].storage_weight
        abc_weighted[abc] += qty * weight

    total_weighted = sum(abc_weighted.values()) or 1.0
    a_cells = int(round(abc_weighted["A"] / total_weighted * used))
    b_cells = int(round(abc_weighted["B"] / total_weighted * used))
    c_cells = int(round(abc_weighted["C"] / total_weighted * used))
    # Fix rounding
    diff = int(used) - (a_cells + b_cells + c_cells)
    if diff != 0 and c_cells + diff >= 0:
        c_cells += diff

    cell_idx = 0
    grid = np.full((rows, cols), -1, dtype=int)  # -1 = empty, 0=A, 1=B, 2=C
    for _ in range(a_cells):
        if cell_idx < capacity:
            r, c = divmod(cell_idx, cols)
            if r < rows:
                grid[r, c] = 0
            cell_idx += 1
    for _ in range(b_cells):
        if cell_idx < capacity:
            r, c = divmod(cell_idx, cols)
            if r < rows:
                grid[r, c] = 1
            cell_idx += 1
    for _ in range(c_cells):
        if cell_idx < capacity:
            r, c = divmod(cell_idx, cols)
            if r < rows:
                grid[r, c] = 2
            cell_idx += 1

    cmap = plt.matplotlib.colors.ListedColormap([ABC_COLORS["A"], ABC_COLORS["B"], ABC_COLORS["C"], "#ECF0F1"])
    bounds = [-1.5, -0.5, 0.5, 1.5, 2.5]
    norm = plt.matplotlib.colors.BoundaryNorm(bounds, cmap.N)

    ax.imshow(grid, cmap=cmap, norm=norm, aspect="equal", origin="upper")
    ax.set_xticks([])
    ax.set_yticks([])

    pct = used / capacity * 100 if capacity > 0 else 0
    ax.set_title(f"Storage Shelves  —  Used: {used:.0f} / {capacity}  ({pct:.1f}%)",
                 fontsize=11, fontweight="bold", pad=6)

    # Add cell borders by drawing grid lines
    for i in range(rows + 1):
        ax.axhline(y=i - 0.5, color="white", linewidth=0.3)
    for j in range(cols + 1):
        ax.axvline(x=j - 0.5, color="white", linewidth=0.3)

    # Legend
    legend_patches = [
        mpatches.Patch(color=ABC_COLORS["A"], label=f"A  ({abc_weighted['A']:.0f} wt)"),
        mpatches.Patch(color=ABC_COLORS["B"], label=f"B  ({abc_weighted['B']:.0f} wt)"),
        mpatches.Patch(color=ABC_COLORS["C"], label=f"C  ({abc_weighted['C']:.0f} wt)"),
        mpatches.Patch(color="#ECF0F1", label="Free"),
    ]
    ax.legend(handles=legend_patches, loc="lower left", fontsize=7, ncol=2,
              framealpha=0.8, edgecolor="#BDC3C7")


def _draw_sku_bars(ax: plt.Axes, sim: WarehouseSimulation) -> None:
    """Draw per-SKU inventory bar chart with reorder-point reference lines."""
    sku_ids = sorted(sim.inventory.keys())
    levels = [sim.inventory[s] for s in sku_ids]
    rops = [sim.reorder_points.get(s, 0) for s in sku_ids]
    colors = [ABC_COLORS.get(sim.abc_static.get(s, "C"), "#95A5A6") for s in sku_ids]

    x = np.arange(len(sku_ids))
    bars = ax.bar(x, levels, color=colors, edgecolor="white", linewidth=0.6, width=0.55)

    # Reorder point markers
    for i, (rop, level) in enumerate(zip(rops, levels)):
        if rop > 0:
            ax.plot([i - 0.32, i + 0.32], [rop, rop], color="#E74C3C", linewidth=1.8, linestyle="--")

    # Add a dummy line for legend
    ax.plot([], [], color="#E74C3C", linewidth=1.8, linestyle="--", label="Reorder Point")

    ax.set_xticks(x)
    ax.set_xticklabels(sku_ids, fontsize=8)
    ax.set_ylabel("Units", fontsize=9)
    ax.set_title("Inventory by SKU  (— reorder point)", fontsize=11, fontweight="bold", pad=6)
    ax.legend(loc="upper right", fontsize=7, framealpha=0.8)
    ax.set_ylim(bottom=0)

    # Value labels on bars
    for bar, val in zip(bars, levels):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.3,
                    f"{val:.0f}", ha="center", va="bottom", fontsize=7.5, color="#333")

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def _simulate_live_tick() -> None:
    if not st.session_state.running or st.session_state.sim is None:
        return
    sim: WarehouseSimulation = st.session_state.sim
    if sim.env.now >= sim.cfg.horizon_minutes:
        st.session_state.running = False
        return
    sim.step(st.session_state.step_minutes)
    time.sleep(max(0.05, 0.35 / max(st.session_state.speed_x, 0.1)))
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="SimPy Modeling Lab", layout="wide")
    st.title("SimPy 研究型离散事件建模 Web 控制台")
    _ensure_state()

    with st.sidebar:
        st.subheader("Scenario")
        scenario = st.selectbox("Template", list(SCENARIOS.keys()))
        if st.button("Apply Template"):
            cfg = _default_cfg_dict()
            cfg.update(SCENARIOS[scenario])
            st.session_state.cfg = cfg
            st.rerun()

        st.subheader("Catalog & ABC")
        catalog_id = st.session_state.cfg.get("catalog_id", "default")
        st.caption(f"Catalog: {catalog_id}")
        abc_df = pd.DataFrame(catalog_abc_table(catalog_id))
        st.dataframe(abc_df, width="stretch", hide_index=True)
        catalog = get_catalog(catalog_id)
        bom_rows = [
            {"output": r.output_sku, "inputs": ", ".join(f"{k}×{v}" for k, v in r.inputs.items())}
            for r in catalog.recipes
        ]
        st.caption("BOM Recipes")
        st.dataframe(pd.DataFrame(bom_rows), width="stretch", hide_index=True)

        st.subheader("Simulation Parameters")
        cfg = st.session_state.cfg.copy()
        cfg["seed"] = st.number_input("Seed", value=int(cfg.get("seed", 42)), step=1)
        cfg["horizon_minutes"] = st.number_input("Horizon Minutes", value=float(cfg.get("horizon_minutes", 480)), min_value=10.0)
        cfg["sample_interval_minutes"] = st.number_input(
            "Sample Interval", value=float(cfg.get("sample_interval_minutes", 1.0)), min_value=0.1
        )
        cfg["sim_minutes_per_real_second"] = st.number_input(
            "Sim Minutes / Real Second", value=float(cfg.get("sim_minutes_per_real_second", 20)), min_value=1.0
        )
        cfg["inbound_interval_min"] = st.number_input(
            "Inbound Interval Min", value=float(cfg.get("inbound_interval_min", 3)), min_value=0.1
        )
        cfg["inbound_interval_max"] = st.number_input(
            "Inbound Interval Max", value=float(cfg.get("inbound_interval_max", 8)), min_value=0.1
        )
        cfg["pick_interval_min"] = st.number_input(
            "Order Interval Min", value=float(cfg.get("pick_interval_min", 2)), min_value=0.1
        )
        cfg["pick_interval_max"] = st.number_input(
            "Order Interval Max", value=float(cfg.get("pick_interval_max", 6)), min_value=0.1
        )
        cfg["workers_receiving"] = st.number_input(
            "Receiving Workers", value=int(cfg.get("workers_receiving", 2)), min_value=1, step=1
        )
        cfg["workers_picking"] = st.number_input(
            "Picking Workers", value=int(cfg.get("workers_picking", 3)), min_value=1, step=1
        )
        cfg["storage_capacity"] = st.number_input(
            "Storage Capacity", value=int(cfg.get("storage_capacity", 150)), min_value=1, step=1
        )
        cfg["production_batch_size"] = st.number_input(
            "Production Batch Size", value=int(cfg.get("production_batch_size", 4)), min_value=1, step=1
        )
        cfg["reorder_point_multiplier_a"] = st.number_input(
            "Reorder Mult A", value=float(cfg.get("reorder_point_multiplier_a", 1.0)), min_value=0.5, step=0.1
        )
        cfg["reorder_point_multiplier_b"] = st.number_input(
            "Reorder Mult B", value=float(cfg.get("reorder_point_multiplier_b", 1.0)), min_value=0.5, step=0.1
        )
        cfg["reorder_point_multiplier_c"] = st.number_input(
            "Reorder Mult C", value=float(cfg.get("reorder_point_multiplier_c", 1.0)), min_value=0.5, step=0.1
        )
        cfg["labor_cost_per_minute"] = st.number_input(
            "Labor Cost / min", value=float(cfg.get("labor_cost_per_minute", 0.35)), min_value=0.0, step=0.05
        )

        st.session_state.step_minutes = st.number_input(
            "Step Minutes", value=float(st.session_state.step_minutes), min_value=0.5
        )
        st.session_state.speed_x = st.slider(
            "Live Speed", min_value=0.5, max_value=6.0, value=float(st.session_state.speed_x), step=0.5
        )
        st.session_state.cfg = cfg

        st.divider()
        st.subheader("Config Presets")
        preset_name = st.text_input("Preset Name", placeholder="e.g. high_capacity_v1")
        save_col, load_col, del_col = st.columns(3)
        if save_col.button("Save Config", width="stretch"):
            if preset_name.strip():
                safe_name = preset_name.strip().replace(" ", "_").replace("/", "_").replace("\\", "_")
                preset_path = PRESET_DIR / f"{safe_name}.json"
                preset_path.write_text(
                    json.dumps(st.session_state.cfg, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                st.success(f"Saved: {safe_name}")
            else:
                st.warning("Enter a preset name first.")

        preset_files = sorted(PRESET_DIR.glob("*.json"))
        preset_names = [p.stem for p in preset_files] if preset_files else ["(no presets)"]
        selected_preset = load_col.selectbox("Load", preset_names, label_visibility="collapsed")
        if load_col.button("Load Config", width="stretch"):
            if preset_files and selected_preset != "(no presets)":
                selected_path = PRESET_DIR / f"{selected_preset}.json"
                try:
                    loaded_cfg = json.loads(selected_path.read_text(encoding="utf-8"))
                    default = _default_cfg_dict()
                    default.update({k: v for k, v in loaded_cfg.items() if k in default})
                    st.session_state.cfg = default
                    st.success(f"Loaded: {selected_preset}")
                    st.rerun()
                except (json.JSONDecodeError, OSError) as e:
                    st.error(f"Failed to load: {e}")

        if del_col.button("Delete Preset", width="stretch"):
            if preset_files and selected_preset != "(no presets)":
                selected_path = PRESET_DIR / f"{selected_preset}.json"
                try:
                    selected_path.unlink()
                    st.success(f"Deleted: {selected_preset}")
                    st.rerun()
                except OSError as e:
                    st.error(f"Failed to delete: {e}")

    control_col1, control_col2, control_col3, control_col4, control_col5, control_col6 = st.columns(6)
    if control_col1.button("Initialize"):
        _init_sim(SimulationConfig(**st.session_state.cfg))
    if control_col2.button("Start"):
        if st.session_state.sim is None:
            _init_sim(SimulationConfig(**st.session_state.cfg))
        st.session_state.running = True
        st.rerun()
    if control_col3.button("Pause"):
        st.session_state.running = False
    if control_col4.button("Continue"):
        if st.session_state.sim is not None:
            st.session_state.running = True
            st.rerun()
    if control_col5.button("Step"):
        if st.session_state.sim is None:
            _init_sim(SimulationConfig(**st.session_state.cfg))
        st.session_state.sim.step(st.session_state.step_minutes)
    if control_col6.button("Reset"):
        _init_sim(SimulationConfig(**st.session_state.cfg))

    if st.button("Stop & Save Result"):
        st.session_state.running = False
        if st.session_state.sim is not None:
            file_path = service.save_run_record("manual_run", st.session_state.sim.to_result())
            st.success(f"Saved: {file_path}")

    sim = st.session_state.sim
    if sim is None:
        st.info("Initialize simulation to start.")
    else:
        _render_kpis(sim)

        st.subheader("Warehouse Canvas")
        with st.spinner("Rendering canvas..."):
            st.pyplot(_render_warehouse_canvas(sim))

        ts = _ts_df(sim)
        ev = _event_df(sim)

        if not ts.empty:
            st.subheader("Time-Series Charts")
            col_a, col_b = st.columns(2)
            col_a.line_chart(ts.set_index("time")[["inventory", "storage_used"]])
            col_b.line_chart(ts.set_index("time")[["received_total", "picked_total"]])
            col_c, col_d = st.columns(2)
            col_c.line_chart(ts.set_index("time")[["backorders_total", "lost_inbound_total"]])
            col_d.line_chart(ts.set_index("time")[["receiving_utilization", "picking_utilization"]])

            cost_cols = [
                c
                for c in [
                    "total_cost_cum",
                    "holding_cost_cum",
                    "stockout_cost_cum",
                    "production_cost_cum",
                ]
                if c in ts.columns
            ]
            if cost_cols:
                st.subheader("Cost & ABC Inventory")
                col_e, col_f = st.columns(2)
                col_e.line_chart(ts.set_index("time")[cost_cols])
                abc_cols = [c for c in ["inventory_abc_a", "inventory_abc_b", "inventory_abc_c"] if c in ts.columns]
                if abc_cols:
                    col_f.line_chart(ts.set_index("time")[abc_cols])

        st.subheader("Lead Time Distribution")
        dist_col1, dist_col2 = st.columns(2)
        if sim.pick_lead_times:
            dist_col1.bar_chart(pd.DataFrame({"pick_lt": sim.pick_lead_times}))
        if sim.inbound_lead_times:
            dist_col2.bar_chart(pd.DataFrame({"inbound_lt": sim.inbound_lead_times}))

        st.subheader("Event Log")
        types = ["all"] + sorted(ev["event_type"].unique().tolist()) if not ev.empty else ["all"]
        selected = st.selectbox("Filter Event Type", types)
        if not ev.empty:
            shown = ev if selected == "all" else ev[ev["event_type"] == selected]
            page_size = st.selectbox("Page Size", [20, 50, 100], index=1)
            page = st.number_input("Page", min_value=1, value=1, step=1)
            start = (page - 1) * page_size
            end = start + page_size
            st.dataframe(shown.iloc[start:end], width="stretch")
        else:
            st.write("No events yet.")

        st.subheader("Export")
        if not ev.empty:
            st.download_button("Download Events CSV", ev.to_csv(index=False).encode("utf-8"), "events.csv", "text/csv")
        if not ts.empty:
            st.download_button(
                "Download Time-Series CSV",
                ts.to_csv(index=False).encode("utf-8"),
                "timeseries.csv",
                "text/csv",
            )
            overview_cols = ["inventory", "received_total", "picked_total"]
            if "total_cost_cum" in ts.columns:
                overview_cols.append("total_cost_cum")
            png_bytes = _png_from_series(ts, overview_cols, "Inventory/Throughput/Cost Overview")
            st.download_button("Download Chart PNG", png_bytes, "overview_chart.png", "image/png")

        st.subheader("Config Snapshot")
        st.json(st.session_state.cfg)

    st.divider()
    st.header("Batch Research — Cost-Optimal Policy Sweep")
    b1, b2, b3, b4 = st.columns(4)
    sweep_param = b1.selectbox("Sweep Parameter", SWEEP_PARAMS)
    values_text = b2.text_input("Sweep Values (comma-separated)", "0.8,1.0,1.2")
    reps = int(b3.number_input("Replications", min_value=2, value=5, step=1))
    min_fill = b4.slider("Min Fill Rate", min_value=0.5, max_value=1.0, value=0.95, step=0.01)

    obj_col1, obj_col2 = st.columns(2)
    objective = obj_col1.selectbox("Objective", ["total_cost", "fill_rate"], index=0)
    use_grid = obj_col2.checkbox("Multi-parameter grid (add production_batch_size)", value=False)

    if st.button("Run Sweep"):
        values = [float(x.strip()) for x in values_text.split(",") if x.strip()]
        base_cfg = SimulationConfig(**st.session_state.cfg)
        if use_grid:
            param_grid = {sweep_param: values, "production_batch_size": [3, 4, 5]}
            sweep = SweepConfig(
                param_grid=param_grid,
                replications=reps,
                base_seed=int(base_cfg.seed),
                objective=objective,
                min_fill_rate=min_fill,
            )
        else:
            sweep = SweepConfig(
                param_name=sweep_param,
                values=values,
                replications=reps,
                base_seed=int(base_cfg.seed),
                objective=objective,
                min_fill_rate=min_fill,
            )
        with st.spinner("Running sweep..."):
            st.session_state.batch_result = service.run_sweep(base_cfg, sweep)

    if st.session_state.batch_result is not None:
        batch = st.session_state.batch_result
        st.subheader("Sweep Result")
        st.caption(
            f"Objective: {batch.objective} | Min fill rate: {batch.min_fill_rate:.0%} | "
            f"Infeasible policies: {batch.infeasible_count}"
        )
        best_df = pd.DataFrame(batch.best_candidates)
        agg_df = pd.DataFrame(batch.aggregated)
        runs_df = pd.DataFrame(batch.runs)
        st.markdown("**Recommended policies (lowest cost, feasible)**")
        st.dataframe(best_df, width="stretch")

        if not best_df.empty and st.button("Apply Best Policy to Sidebar Config"):
            policy_cols = [c for c in best_df.columns if c in SWEEP_PARAMS]
            row = best_df.iloc[0]
            cfg = st.session_state.cfg.copy()
            for col in policy_cols:
                val = row[col]
                if col in ("workers_picking", "workers_receiving", "storage_capacity", "production_batch_size"):
                    cfg[col] = int(val)
                else:
                    cfg[col] = float(val)
            st.session_state.cfg = cfg
            st.success("Best policy parameters applied.")
            st.rerun()

        if not agg_df.empty:
            chart_cols = [c for c in ["total_cost_mean", "fill_rate_mean", "stockout_cost_mean"] if c in agg_df.columns]
            if chart_cols:
                idx_col = [c for c in agg_df.columns if c in SWEEP_PARAMS or c == "sweep_value"]
                if idx_col:
                    st.line_chart(agg_df.set_index(idx_col[0])[chart_cols])
            st.dataframe(agg_df, width="stretch")
        st.dataframe(runs_df, width="stretch")
        st.download_button(
            "Download Batch CSV",
            runs_df.to_csv(index=False).encode("utf-8"),
            "batch_runs.csv",
            "text/csv",
        )

    st.divider()
    st.header("History")
    history = service.load_history()
    if history:
        choices = [
            f"{x['saved_at']} | cost={x['kpis'].get('total_cost', 0):.0f} | "
            f"fill={x['kpis'].get('fill_rate', 0):.3f} | {Path(x['file']).name}"
            for x in history
        ]
        idx = st.selectbox("Records", range(len(choices)), format_func=lambda i: choices[i])
        rec = history[idx]
        st.json({"saved_at": rec["saved_at"], "kpis": rec["kpis"], "cost_breakdown": rec.get("cost_breakdown", {})})
        if st.button("Load Config From Selected Record"):
            loaded = rec["config"]
            default = _default_cfg_dict()
            default.update({k: v for k, v in loaded.items() if k in default})
            st.session_state.cfg = default
            st.success("Config loaded into sidebar.")
    else:
        st.write("No history yet.")

    _simulate_live_tick()


if __name__ == "__main__":
    main()
