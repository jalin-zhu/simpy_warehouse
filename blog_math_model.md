# 基于 SimPy 的多 SKU 仓储制造系统离散事件仿真数学模型详解

> **摘要**：本文详细介绍了一个面向工业工程与运筹学研究的多 SKU 仓储制造系统的离散事件仿真数学模型。该系统基于 SimPy 框架构建，集成了 ABC 帕累托分类、BOM 驱动的生产装配、全链路成本核算以及参数扫描优化策略选择。文章从数学模型角度系统阐述了库存动态、入库/出库随机过程、工作站排队竞争、成本累积以及批量实验优化的数学表达，并结合 Python 代码实现逐层剖析。

---

## 1. 系统概述与数学符号约定

本系统建模了一个多品种仓储制造环境，其中包含三类库存单元（SKU）：原料（raw）、半成品（component）和成品（finished）。系统在统一的库容约束下运行，成品通过 BOM 配方从原料和半成品装配而来，客户订单仅针对成品触发。

### 1.1 核心符号表

| 符号 | 含义 |
|------|------|
| \(\mathcal{S}\) | 全部 SKU 集合 |
| \(\mathcal{S}_r, \mathcal{S}_f\) | 原料/半成品集合，成品集合 |
| \(I_i(t)\) | SKU \(i\) 在时刻 \(t\) 的库存水平 |
| \(w_i\) | SKU \(i\) 的库容权重系数 |
| \(C\) | 仓库总库容上限 |
| \(S(t) = \sum_{i} I_i(t) w_i\) | 时刻 \(t\) 的库容使用量 |
| \(r_i\) | SKU \(i\) 的基础再订货点 |
| \(R_i\) | SKU \(i\) 的实际再订货点 |
| \(B\) | 生产批次大小 |
| \(a_{j,i}\) | 成品 \(j\) 的 BOM 系数（每批消耗 SKU \(i\) 的数量） |

---

## 2. ABC 分类模型

### 2.1 数学原理

ABC 分类基于帕累托法则（Pareto Principle），按年消耗金额对 SKU 进行排序和分层。年消耗金额定义为：

\[
V_i = \bar{D}_i \cdot u_i
\]

其中 \(\bar{D}_i\) 为 SKU \(i\) 的年需求预测量（`annual_demand_units`），\(u_i\) 为 SKU \(i\) 的单位价值（`unit_value`）。

将所有 SKU 按 \(V_i\) 降序排列后，计算每个 SKU 的累计价值占比：

\[
P_k = \frac{\sum_{j=1}^{k} V_{(j)}}{\sum_{j=1}^{n} V_{(j)}}
\]

其中 \(V_{(j)}\) 表示降序排列后的第 \(j\) 个值。分类规则为：

| 条件 | 分类 |
|------|------|
| \(P_k \leq \theta_A\) | A 类（系统默认 \(\theta_A = 0.80\)） |
| \(\theta_A < P_k \leq \theta_B\) | B 类（系统默认 \(\theta_B = 0.95\)） |
| \(P_k > \theta_B\) | C 类 |

这意味着年消耗金额最高的前 80% 贡献者归为 A 类，接下来的 15% 归为 B 类，末尾 5% 归为 C 类。

### 2.2 代码实现

```python
def classify_abc(skus, threshold_a=0.80, threshold_b=0.95):
    values = [(s.sku_id, s.annual_demand_units * s.unit_value) for s in skus]
    values.sort(key=lambda x: x[1], reverse=True)
    total = sum(v for _, v in values)
    result = {}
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
```

### 2.3 ABC 分类在系统中的作用

ABC 分类直接影响三个关键机制：

1. **再订货点差异化**：不同类别采用不同的安全库存乘数；
2. **入库 SKU 选择权重**：A 类 SKU 在随机入库生成中的权重为 3，B 类为 2，C 类为 1；
3. **需求到达频率**：通过 `demand_interval_scale` 调整成品的订单间隔。

---

## 3. 库存动态模型

### 3.1 库存状态方程

系统采用多 SKU 统一库容模型。时刻 \(t\) 的库容使用量为：

\[
S(t) = \sum_{i \in \mathcal{S}} I_i(t) \cdot w_i
\]

库容约束要求：

\[
S(t) \leq C, \quad \forall t
\]

其中 \(w_i\) 为 SKU \(i\) 的库容权重。成品类（FG_X, FG_Y）的 \(w_i = 1.5\)，半成品（COMP_B1）的 \(w_i = 1.2\)，原料的 \(w_i = 1.0\)，体现了不同 SKU 对仓储空间的差异化占用。

### 3.2 库存变化量

库存水平的变化由四种事件驱动：

\[
\frac{dI_i}{dt} = \delta_{\text{inbound}}^{(i)} - \delta_{\text{pick}}^{(i)} - \delta_{\text{bom\_consume}}^{(i)} + \delta_{\text{production}}^{(i)}
\]

其中各项分别为：入库到货量、出库拣货量、BOM 消耗量和生产产出量。在离散事件仿真中，这些变化在事件发生时刻瞬时完成。

### 3.3 初始库存

系统通过 `default_initial_inventory()` 函数为每个 SKU 设定初始库存：

\[
I_i(0) = I_i^0
\]

默认配置中：RAW_A1 = 25, RAW_A2 = 22, COMP_B1 = 18, FG_X = 12, FG_Y = 10。

---

## 4. 入库流程的随机过程模型

### 4.1 入库间隔时间

入库到货是一个泊松型到达过程，两次到货之间的时间间隔服从均匀分布：

\[
\tau_{\text{in}} \sim \text{Uniform}(t_{\text{in}}^{\min}, t_{\text{in}}^{\max})
\]

系统默认 \(t_{\text{in}}^{\min} = 3.0\) 分钟，\(t_{\text{in}}^{\max} = 8.0\) 分钟。

### 4.2 SKU 加权随机选择

每次入库从原料和半成品 SKU 中按 ABC 权重随机选择一个：

\[
P(\text{选择 SKU } i) = \frac{w_{\text{ABC}}(i)}{\sum_{k \in \mathcal{S}_r} w_{\text{ABC}}(k)}
\]

其中 ABC 权重函数为：

\[
w_{\text{ABC}}(i) = \begin{cases}
3.0, & \text{ABC}(i) = \text{A} \\
2.0, & \text{ABC}(i) = \text{B} \\
1.0, & \text{ABC}(i) = \text{C}
\end{cases}
\]

### 4.3 入库数量和接收处理

入库数量服从离散均匀分布：

\[
q_{\text{in}} \sim \text{UniformInt}(q_i^{\min}, q_i^{\max})
\]

接收处理时间分为两个阶段——卸货时间和上架时间：

\[
t_{\text{recv}} \sim \text{Uniform}(t_r^{\min}, t_r^{\max}), \quad t_{\text{put}} \sim \text{Uniform}(t_p^{\min}, t_p^{\max})
\]

**容量受限的接收模型**：实际入库量受剩余库容限制：

\[
q_{\text{accept}} = \min\left(q_{\text{in}}, \left\lfloor \frac{C - S(t)}{w_i} \right\rfloor\right)
\]

\[
q_{\text{lost}} = q_{\text{in}} - q_{\text{accept}}
\]

### 4.4 工作站的排队竞争

入库处理需要获取收货工作站资源。系统设有 \(W_r\) 个收货工位（默认 2 个），每个入库任务以 **先到先服务（FCFS）** 的排队规则竞争资源。这构成了一个 \(M/G/W_r\) 排队系统——到达间隔服从均匀分布，服务时间为两阶段处理时间之和。

---

## 5. 出库订单的随机过程模型

### 5.1 订单到达过程

订单仅针对成品 SKU 生成。对于成品 SKU \(i\)，订单间隔时间考虑需求频率差异化：

\[
\tau_{\text{order}}^{(i)} \sim \text{Uniform}(s_i \cdot p_{\min}, s_i \cdot p_{\max})
\]

其中 \(s_i\) 为 SKU \(i\) 的需求间隔比例系数（`demand_interval_scale`）。系统默认成品 FG_X 的 \(s = 0.85\)，FG_Y 的 \(s = 0.90\)，意味着 A 类成品（FG_X）的订单频率高于 B 类成品（FG_Y）。

### 5.2 订单数量分布

\[
q_{\text{order}}^{(i)} \sim \text{UniformInt}(q_i^{\min \text{-order}}, q_i^{\max \text{-order}})
\]

FG_X 的订单数量范围为 \([3, 10]\)，FG_Y 为 \([3, 9]\)。

### 5.3 缺货处理

当可用库存不足以满足订单时，执行部分出库并生成欠单（backorders）：

\[
q_{\text{fulfill}} = \min(q_{\text{order}}, I_i(t))
\]

\[
q_{\text{short}} = q_{\text{order}} - q_{\text{fulfill}}
\]

\[
I_i(t^+) = I_i(t) - q_{\text{fulfill}}, \quad B_i(t^+) = B_i(t) + q_{\text{short}}
\]

其中 \(B_i(t)\) 为 SKU \(i\) 的累计欠单量。

### 5.4 工作站资源竞争

订单履行和 BOM 装配生产共享同一套拣货工作站资源（`picking` resource）。取货处理时间服从均匀分布：

\[
t_{\text{pick}} \sim \text{Uniform}(0.8, 2.0) \text{ 分钟}
\]

---

## 6. BOM 生产制造模型

### 6.1 BOM 配方的数学表示

BOM（物料清单）定义了成品与原料之间的生产关系。对于成品 SKU \(j\)，其配方为：

\[
\mathcal{R}_j = \{(i, a_{j,i}) \mid i \in \mathcal{S}_r \cup \mathcal{S}_c\}
\]

其中 \(a_{j,i}\) 为每批次生产成品 \(j\) 所消耗的 SKU \(i\) 的数量。默认目录中：

\[
\begin{aligned}
\mathcal{R}_{\text{FG\_X}} &= \{(\text{RAW\_A1}, 2.0), (\text{COMP\_B1}, 1.0)\} \\
\mathcal{R}_{\text{FG\_Y}} &= \{(\text{RAW\_A2}, 1.0), (\text{COMP\_B1}, 2.0)\}
\end{aligned}
\]

### 6.2 生产触发机制——再订货点策略

系统采用 \((r, Q)\) 型补货策略的变体。每 \(T_{\text{check}}\) 分钟（默认 2.0 分钟），检查成品库存：

\[
\text{If } I_j(t) < R_j, \text{ then trigger production}
\]

其中再订货点 \(R_j\) 的计算公式为：

\[
R_j = r_j^{\text{base}} \cdot m(\text{ABC}_j)
\]

\(r_j^{\text{base}}\) 为基础再订货点（`base_reorder_point`），\(m(\cdot)\) 为 ABC 乘数：

\[
m(\text{ABC}) = \begin{cases}
m_A, & \text{ABC} = A \\
m_B, & \text{ABC} = B \\
m_C, & \text{ABC} = C
\end{cases}
\]

默认配置下 \(m_A = m_B = m_C = 1.0\)，可通过侧边栏参数调整以实现差异化的补货策略。

### 6.3 生产可行性条件与双阶段检查

生产需要在两个时间点检查原料充足性——生产启动时和生产完成时（防止生产期间原料被其他流程消耗）：

\[
\text{Feasible}(j) = \bigwedge_{(i, a_{j,i}) \in \mathcal{R}_j} \left[ I_i(t) \geq a_{j,i} \cdot B \right]
\]

如果不满足，则触发 `production_shortage` 事件并中止生产。

### 6.4 生产时间与资源消耗

生产时间服从均匀分布：

\[
t_{\text{prod}}^{(j)} \sim \text{Uniform}(t_j^{\min}, t_j^{\max})
\]

FG_X 的周期时间为 \([4.0, 7.0]\) 分钟，FG_Y 为 \([5.0, 8.0]\) 分钟。

生产完成后：

\[
\begin{aligned}
I_i(t^+) &= I_i(t) - a_{j,i} \cdot B, \quad \forall (i, a_{j,i}) \in \mathcal{R}_j \\
I_j(t^+) &= I_j(t) + B
\end{aligned}
\]

---

## 7. 全链路成本模型

### 7.1 持有成本（Holding Cost）

持有成本按时间累积，体现库存占用的资金成本和仓储费用。采用离散化累加方式：

\[
C_h(T) = \sum_{k} \sum_{i \in \mathcal{S}} I_i(t_k) \cdot h_i \cdot \frac{\Delta t}{1440}
\]

其中 \(h_i\) 为 SKU \(i\) 的每日单位持有成本（`holding_cost_per_day`），\(\Delta t\) 为采样间隔（默认 1.0 分钟），除以 1440 将分钟转换为天。

### 7.2 缺货惩罚成本（Stockout Cost）

缺货成本按新增欠单的一次性惩罚计算：

\[
C_s(T) = \sum_{k} \sum_{i \in \mathcal{S}} \max(0, B_i(t_k) - B_i(t_{k-1})) \cdot p_i
\]

其中 \(p_i\) 为 SKU \(i\) 的单位缺货惩罚金额（`stockout_penalty`）。该模型假定每次缺货发生时立即产生惩罚成本，而不随时间累积。

### 7.3 人工成本（Labor Cost）

人工成本按工时消耗计算，基于工作站的实时利用率：

\[
C_{\text{labor}}(T) = \int_0^T \left( U_r(t) \cdot W_r + U_p(t) \cdot W_p \right) \cdot c_l \; dt
\]

离散化形式：

\[
C_{\text{labor}}(T) = \sum_k \left( \frac{A_r(t_k)}{\max(1, W_r)} \cdot W_r + \frac{A_p(t_k) + A_{\text{prod}}(t_k)}{\max(1, W_p)} \cdot W_p \right) \cdot c_l \cdot \Delta t
\]

其中：
- \(A_r(t), A_p(t), A_{\text{prod}}(t)\) 分别为收货、拣货、生产中活跃的任务数；
- \(W_r, W_p\) 为收货和拣货工位数量；
- \(c_l\) 为每分钟人工费率（`labor_cost_per_minute`），默认 0.35。

### 7.4 拒收损失成本（Rejection Cost）

因库容不足导致的入库拒收损失按 SKU 单位价值计算：

\[
C_{\text{rej}}(T) = \sum_{k} q_{\text{lost}}^{(k)} \cdot u_k
\]

其中 \(q_{\text{lost}}^{(k)}\) 为第 \(k\) 次拒收事件中损失的货物数量，\(u_k\) 为对应 SKU 的单位价值。

### 7.5 生产变动成本（Production Cost）

每次生产完成时累加：

\[
C_{\text{prod}}(T) = \sum_m B \cdot v_j^{(m)}
\]

其中 \(v_j^{(m)}\) 为第 \(m\) 次生产中成品 \(j\) 的单位变动成本（`variable_cost_per_unit`）：FG_X 为 3.5，FG_Y 为 3.0。

### 7.6 总成本

\[
C_{\text{total}}(T) = C_h(T) + C_s(T) + C_{\text{labor}}(T) + C_{\text{rej}}(T) + C_{\text{prod}}(T)
\]

---

## 8. 关键性能指标的数学定义

### 8.1 订单满足率（Fill Rate）

\[
FR = \frac{\sum_{i} D_i^{\text{fulfilled}}}{\sum_{i} D_i^{\text{fulfilled}} + \sum_i B_i(T)}
\]

其中 \(D_i^{\text{fulfilled}}\) 为 SKU \(i\) 累计满足的订单数量（`total_picked[i]`），\(B_i(T)\) 为仿真结束时 SKU \(i\) 的累计欠单量。该指标衡量了系统从库存直接满足客户需求的能力。

### 8.2 平均前置时间（Average Lead Time）

出库平均前置时间：

\[
\bar{L}_{\text{pick}} = \frac{1}{N_p} \sum_{k=1}^{N_p} (t_k^{\text{complete}} - t_k^{\text{create}})
\]

入库平均前置时间：

\[
\bar{L}_{\text{inbound}} = \frac{1}{N_r} \sum_{k=1}^{N_r} (t_k^{\text{complete}} - t_k^{\text{create}})
\]

### 8.3 资源利用率

收货工作站利用率：

\[
U_r = \frac{\text{active\_inbound}}{\max(1, W_r)}
\]

拣货工作站利用率（含生产任务）：

\[
U_p = \frac{\text{active\_pick} + \text{active\_production}}{\max(1, W_p)}
\]

### 8.4 ABC 分层库存

\[
I_{\text{ABC}}(t) = \sum_{\{i: \text{ABC}(i) = c\}} I_i(t), \quad c \in \{A, B, C\}
\]

---

## 9. 参数扫描与策略优化模型

### 9.1 批量实验的数学框架

系统支持通过参数扫描进行策略优化。对于单参数扫描，定义参数值集合：

\[
\Theta = \{\theta_1, \theta_2, \ldots, \theta_m\}
\]

对于多参数网格扫描，定义参数值集合的笛卡尔积：

\[
\Theta = \Theta_1 \times \Theta_2 \times \cdots \times \Theta_K
\]

对每个参数组合 \(\theta \in \Theta\)，执行 \(R\) 次独立重复仿真（通过递增 seed 实现随机数独立）：

\[
\text{seed}_r = \text{base\_seed} + r, \quad r = 0, 1, \ldots, R-1
\]

### 9.2 聚合统计

对每个策略 \(\theta\) 的 \(R\) 次重复结果进行聚合：

\[
\bar{C}(\theta) = \frac{1}{R} \sum_{r=1}^{R} C_{\text{total}}^{(r)}(\theta), \quad \sigma_C(\theta) = \sqrt{\frac{1}{R} \sum_{r=1}^{R} (C_{\text{total}}^{(r)}(\theta) - \bar{C}(\theta))^2}
\]

\[
\overline{FR}(\theta) = \frac{1}{R} \sum_{r=1}^{R} FR^{(r)}(\theta)
\]

### 9.3 约束优化问题

最优策略选择表述为一个带约束的组合优化问题：

\[
\begin{aligned}
\min_{\theta \in \Theta} \quad & \bar{C}(\theta) \\
\text{s.t.} \quad & \overline{FR}(\theta) \geq FR_{\min}
\end{aligned}
\]

其中 \(FR_{\min}\) 为用户设定的最低填充率阈值（默认 0.95）。

在实现中，首先筛选可行策略集：

\[
\Theta_{\text{feasible}} = \{\theta \in \Theta \mid \overline{FR}(\theta) \geq FR_{\min}\}
\]

然后在可行集中按总成本均值升序排列，选取 Top 5 个候选策略。若无可行策略，则在全部策略中选取最优者。

### 9.4 目标函数选择的灵活性

系统支持两种优化目标：
- **成本最小化**：\(\text{objective} = \text{"total\_cost"}\)，按 `total_cost_mean` 升序；
- **填充率最大化**：\(\text{objective} = \text{"fill\_rate"}\)，按 `fill_rate_mean` 降序。

---

## 10. 可复现性保障

所有随机过程均基于 `random.Random(seed)` 的梅森旋转（Mersenne Twister）伪随机数生成器。通过固定 `seed` 参数，可确保相同的仿真配置产生完全一致的输出结果。批量实验中，每次重复使用的 seed 为 `base_seed + r`，保证了各次重复之间的独立性。

---

## 11. 总结

本文构建的离散事件仿真数学模型完整覆盖了多 SKU 仓储制造系统的核心运作逻辑：

- **ABC 帕累托分类**为差异化的库存管理策略提供了定量基础；
- **统一库容约束**下各 SKU 按权重竞争空间资源；
- **BOM 驱动的生产**将原料/半成品转化为成品，形成多级库存依赖关系；
- **全链路成本模型**（持有、缺货、人工、拒收、生产）为经济性评估提供了全面视角；
- **参数扫描优化**以总成本最小化且满足服务水平的双重目标，辅助决策者选择最优运营策略。

该模型的模块化设计（`catalog.py`、`simulation.py`、`experiments.py`、`optimization.py`）使其易于扩展和定制，可应用于不同的工业场景研究。

---

> **参考文献与代码仓库**：本文所述模型完整实现在 [SimPy Warehouse Demo](https://github.com) 项目中，运行 `streamlit run app_streamlit.py` 即可通过 Web GUI 进行交互式仿真实验。
