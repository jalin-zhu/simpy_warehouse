# SimPy 研究型离散事件建模 Web GUI 控制台

本项目已从 Tkinter 版本升级为 Streamlit 研究型建模控制台，支持 **多 SKU、ABC 分类、BOM 生产制造、库存成本核算与参数扫描最优策略**。

## 主要能力

- SimPy 离散事件核心模型（无 GUI 依赖）
- **多 SKU 库存**：统一库容约束（按 SKU 权重占用）
- **ABC 分类**：按年消耗金额帕累托分层（A/B/C），需求频率与补货策略差异化
- **BOM 生产制造**：成品低于补货点时触发装配，消耗原料/半成品
- **成本模型**：持有成本、缺货惩罚、拒收损失、人工成本、生产变动成本
- 单次仿真：初始化/开始/暂停/继续/单步/重置/停止并保存
- 多图表：库存、吞吐、欠单、拒收、工位利用率、**累计成本**、**ABC 分层库存**
- 事件日志筛选与分页（含 `sku_id`、生产事件）
- 导出：事件 CSV、时序 CSV、图表 PNG
- **批量实验**：参数扫描 + 多次重复 + 聚合统计 + **总成本最小选优**（可设 fill rate 下限）
- 历史实验记录：保存与回放配置（含 ABC、成本分解）

## 项目结构

- `warehouse_lab/catalog.py`：SKU 主数据、BOM、ABC 分类、`DEFAULT` 目录
- `warehouse_lab/simulation.py`：`SimulationConfig`、`RunResult`、多 SKU 仿真引擎
- `warehouse_lab/experiments.py`：单参数/多参数网格扫描、成本目标选优
- `warehouse_lab/optimization.py`：`evaluate_policy`、`recommend_policy` 封装
- `app_streamlit.py`：Web GUI 主入口
- `main.py`：旧 Tkinter 兼容示例入口（单 SKU 逻辑，未同步新特性）

## 默认演示目录（catalog `default`）

| SKU | 类型 | BOM |
|-----|------|-----|
| RAW_A1, RAW_A2 | 原料 | 入库采购 |
| COMP_B1 | 半成品 | 入库 + 用于装配 |
| FG_X | 成品 | 2×RAW_A1 + 1×COMP_B1 |
| FG_Y | 成品 | 1×RAW_A2 + 2×COMP_B1 |

## 安装依赖

```bash
pip install -r requirements.txt
```

## 启动 Web 控制台

```bash
streamlit run app_streamlit.py
```

## 建议验证

### 1. 可复现性（固定 seed）

```bash
python -c "
from warehouse_lab.simulation import SimulationConfig, WarehouseSimulation
for _ in range(2):
    s = WarehouseSimulation(SimulationConfig(seed=42, horizon_minutes=200))
    s.run_to(200)
    print(s.kpis()['total_cost'])
"
```

两次输出的 `total_cost` 应完全一致。

### 2. ABC 分类合理性

```bash
python -c "from warehouse_lab.catalog import catalog_abc_table; import pprint; pprint.pp(catalog_abc_table())"
```

高年价值 SKU（如 RAW_A1、FG_X）应归为 A 类。

### 3. BOM 守恒

运行仿真后筛选事件 `bom_consume` 与 `production_complete`：同一批次生产中，各原料消耗量 = BOM 系数 × `production_batch_size`。

### 4. 成本扫描选优

在 Streamlit **Batch Research** 中：

- Objective: `total_cost`
- Sweep Parameter: `reorder_point_multiplier_a`
- Values: `0.8,1.0,1.2`
- Min Fill Rate: `0.95`

最优候选应满足 `fill_rate_mean >= 0.95`，且 `total_cost_mean` 在可行方案中最低。点击 **Apply Best Policy** 将参数写回侧边栏。

### 5. 成本单调性（定性）

在相同 seed 下，提高 `workers_picking` 或 `storage_capacity`，`stockout_cost` 通常下降（总成本趋势可解释）。

## 兼容说明

- 旧版 Tkinter UI 仍保留在 `main.py`。
- 推荐优先使用 Streamlit 入口进行建模研究。
- 历史 JSON 中缺少的新配置字段会使用 `SimulationConfig` 默认值。
