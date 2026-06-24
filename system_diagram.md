# SimPy 多SKU仓储制造系统 — 研究框架与数学模型全景图

```mermaid
graph TB
    %% ==================== 1. 系统配置层 ====================
    subgraph CONFIG["🔧 系统配置层 System Configuration"]
        direction TB
        CFG["SimulationConfig<br/>━━━━━━━━━━━━━━<br/>C = 库容上限<br/>W<sub>r</sub>, W<sub>p</sub> = 工位数<br/>T<sub>H</sub> = 仿真时长<br/>seed = 随机种子"]
        CAT["CatalogConfig<br/>━━━━━━━━━━━━━━<br/>SKU 主数据<br/>BOM 配方<br/>ABC 阈值 θ<sub>A</sub>=0.80 θ<sub>B</sub>=0.95"]
    end

    %% ==================== 2. ABC分类与策略层 ====================
    subgraph ABC_MOD["📊 ABC 帕累托分类与差异化策略"]
        direction TB
        ABC_CALC["V<sub>i</sub> = D̄<sub>i</sub> × u<sub>i</sub><br/>P<sub>k</sub> = ΣV<sub>(j)</sub> / ΣV<br/>━━━━━━━━━━━━━━<br/>P<sub>k</sub> ≤ 0.80 → A 类<br/>0.80 &lt; P<sub>k</sub> ≤ 0.95 → B 类<br/>P<sub>k</sub> &gt; 0.95 → C 类"]
        ABC_OUT["输出<br/>━━━━━━━━<br/>ROP<sub>i</sub> = r<sub>i</sub> × m<sub>ABC</sub><br/>入库权重 w<sub>ABC</sub>(3:2:1)<br/>需求频率比例 s<sub>i</sub>"]
    end

    %% ==================== 3. 随机过程输入层 ====================
    subgraph STOCH["🎲 随机过程输入层 Stochastic Inputs"]
        direction LR
        IN_GEN["入库生成器<br/>━━━━━━━━━━━━━━<br/>τ<sub>in</sub> ~ U(t<sub>min</sub>, t<sub>max</sub>)<br/>SKU ~ Weighted(ABC)<br/>q<sub>in</sub> ~ Int Uniform"]
        ORD_GEN["订单生成器 (仅成品)<br/>━━━━━━━━━━━━━━<br/>τ<sub>ord</sub> ~ U(s<sub>i</sub>·p<sub>min</sub>, s<sub>i</sub>·p<sub>max</sub>)<br/>q<sub>ord</sub> ~ Int Uniform"]
        PROD_SCH["生产调度器<br/>━━━━━━━━━━━━━━<br/>每 T<sub>check</sub> 检查<br/>If I<sub>FG</sub> &lt; ROP<sub>FG</sub> → 触发生产"]
    end

    %% ==================== 4. 资源竞争与排队 ====================
    subgraph QUEUE["🏭 工作站资源竞争 (排队论)"]
        direction TB
        RECV_RES["收货工位 W<sub>r</sub><br/>━━━━━━━━━━━━━━<br/>t<sub>recv</sub> + t<sub>put</sub><br/>FCFS 排队规则<br/>~ M/G/W<sub>r</sub> 系统"]
        PICK_RES["拣货工位 W<sub>p</sub><br/>━━━━━━━━━━━━━━<br/>t<sub>pick</sub> ~ U(0.8, 2.0)<br/>共享: 出库 + 生产<br/>~ M/G/W<sub>p</sub> 系统"]
    end

    %% ==================== 5. 核心库存 & BOM ====================
    subgraph CORE["📦 核心库存动态 & BOM 生产"]
        direction TB
        INV["多SKU库存状态<br/>━━━━━━━━━━━━━━<br/>S(t) = Σ I<sub>i</sub>(t)·w<sub>i</sub> ≤ C<br/>dI/dt = +到货 −拣货 −BOM消耗 +产出"]
        BOM["BOM 配方矩阵<br/>━━━━━━━━━━━━━━<br/>R<sub>FG_X</sub> = {2×RAW_A1 + 1×COMP_B1}<br/>R<sub>FG_Y</sub> = {1×RAW_A2 + 2×COMP_B1}<br/>Feasible ⇔ ∀i: I<sub>i</sub> ≥ a<sub>j,i</sub>·B"]
        PROD_OUT["批量生产输出<br/>━━━━━━━━━━━━━━<br/>消耗: I<sub>i</sub> ← I<sub>i</sub> − a<sub>j,i</sub>·B<br/>产出: I<sub>j</sub> ← I<sub>j</sub> + B<br/>t<sub>prod</sub> ~ U(t<sub>cyc_min</sub>, t<sub>cyc_max</sub>)"]
    end

    %% ==================== 6. 事件与数据记录 ====================
    subgraph DATA["📝 事件记录与时序数据"]
        direction LR
        EVT_LOG["EventRecord 事件日志<br/>━━━━━━━━━━━━━━<br/>{时间, 类型, 消息, 数量, SKU}<br/>类型: inbound/outbound/<br/>backorder/production_start/<br/>production_complete/<br/>bom_consume/rejected"]
        TS_SAMPLE["metrics_sampler 时序采样<br/>━━━━━━━━━━━━━━<br/>每 Δt=1min 采样<br/>{inventory, storage_used,<br/>received, picked,<br/>backorders, utilization,<br/>costs_cum, abc_inv}"]
    end

    %% ==================== 7. 全链路成本模型 ====================
    subgraph COST["💰 全链路成本模型"]
        direction TB
        C_HOLD["持有成本 C<sub>h</sub><br/>━━━━━━━━━━━━━━<br/>Σ<sub>k</sub> Σ<sub>i</sub> I<sub>i</sub>(t<sub>k</sub>)·h<sub>i</sub>·Δt/1440"]
        C_STOCK["缺货成本 C<sub>s</sub><br/>━━━━━━━━━━━━━━<br/>Σ<sub>k</sub> Σ<sub>i</sub> ΔB<sub>i</sub>·p<sub>i</sub><br/>(新增欠单×惩罚单价)"]
        C_LABOR["人工成本 C<sub>l</sub><br/>━━━━━━━━━━━━━━<br/>Σ<sub>k</sub> (U<sub>r</sub>·W<sub>r</sub>+U<sub>p</sub>·W<sub>p</sub>)·c<sub>l</sub>·Δt"]
        C_REJ["拒收损失 C<sub>r</sub><br/>━━━━━━━━━━━━━━<br/>Σ q<sub>lost</sub>·u<sub>i</sub><br/>(拒收量×单位价值)"]
        C_PROD["生产变动成本 C<sub>p</sub><br/>━━━━━━━━━━━━━━<br/>Σ B·v<sub>j</sub><br/>(批次×单位变动成本)"]
        C_TOTAL["总成本<br/>━━━━━━━━━━━━━━<br/>C<sub>total</sub> = C<sub>h</sub>+C<sub>s</sub>+C<sub>l</sub>+C<sub>r</sub>+C<sub>p</sub>"]
    end

    %% ==================== 8. 性能指标 ====================
    subgraph KPI["📈 关键性能指标 KPIs"]
        direction LR
        FR["Fill Rate<br/>━━━━━━━━━━━━━━<br/>FR = D<sub>fulfilled</sub> / (D<sub>fulfilled</sub> + B<sub>total</sub>)"]
        LT["Lead Time<br/>━━━━━━━━━━━━━━<br/>L̄<sub>pick</sub> = 1/N Σ (t<sub>end</sub>−t<sub>start</sub>)<br/>L̄<sub>in</sub> = 1/N Σ (t<sub>end</sub>−t<sub>start</sub>)"]
        UTIL["资源利用率<br/>━━━━━━━━━━━━━━<br/>U<sub>r</sub> = 活跃收货/ max(1,W<sub>r</sub>)<br/>U<sub>p</sub> = (活跃拣货+生产)/max(1,W<sub>p</sub>)"]
        ABC_INV["ABC 分层库存<br/>━━━━━━━━━━━━━━<br/>I<sub>A</sub>(t), I<sub>B</sub>(t), I<sub>C</sub>(t)"]
    end

    %% ==================== 9. 批量实验优化 ====================
    subgraph OPT["🔬 批量实验与策略优化"]
        direction TB
        SWEEP["参数扫描 Θ<br/>━━━━━━━━━━━━━━<br/>单参数: Θ={θ<sub>1</sub>,...,θ<sub>m</sub>}<br/>多参数: Θ=Θ<sub>1</sub>×...×Θ<sub>K</sub>"]
        REP["独立重复 ×R<br/>━━━━━━━━━━━━━━<br/>seed<sub>r</sub>=base_seed+r<br/>r=0,1,...,R−1"]
        AGG["聚合统计<br/>━━━━━━━━━━━━━━<br/>C̄(θ) = 1/R Σ C<sup>(r)</sup><sub>total</sub><br/>FR̄(θ) = 1/R Σ FR<sup>(r)</sup>"]
        FILTER["可行性筛选<br/>━━━━━━━━━━━━━━<br/>Θ<sub>feasible</sub> = {θ | FR̄(θ) ≥ FR<sub>min</sub>}"]
        BEST["最优策略<br/>━━━━━━━━━━━━━━<br/>min C̄(θ)<br/>s.t. FR̄(θ) ≥ FR<sub>min</sub>"]
    end

    %% ==================== 10. 可视化输出 ====================
    subgraph VIZ["🖼️ 可视化输出"]
        direction LR
        CANVAS["仓库状态画布<br/>━━━━━━━━<br/>工位状态<br/>库容热力图<br/>SKU柱状图"]
        CHARTS["时序图表<br/>━━━━━━━━<br/>库存/吞吐<br/>利用率<br/>累积成本<br/>ABC分层"]
        EXPORT["数据导出<br/>━━━━━━━━<br/>Events CSV<br/>TimeSeries CSV<br/>Chart PNG"]
    end

    %% ============ 数据流连接 ============
    CFG --> CAT
    CAT --> ABC_CALC
    ABC_CALC --> ABC_OUT
    
    ABC_OUT -->|"ROP<sub>i</sub>"| PROD_SCH
    ABC_OUT -->|"w<sub>ABC</sub>"| IN_GEN
    ABC_OUT -->|"s<sub>i</sub>"| ORD_GEN
    
    CFG -->|"W<sub>r</sub>,W<sub>p</sub>"| RECV_RES
    CFG -->|"W<sub>r</sub>,W<sub>p</sub>"| PICK_RES
    CFG -->|"C, T<sub>H</sub>"| INV
    
    IN_GEN -->|"到货任务"| RECV_RES
    ORD_GEN -->|"出库任务"| PICK_RES
    PROD_SCH -->|"生产任务"| PICK_RES
    PROD_SCH -->|"检查BOM"| BOM
    
    RECV_RES -->|"q<sub>accept</sub> = min(q, ⌊(C−S)/w⌋)"| INV
    PICK_RES -->|"出库: I←I−q"| INV
    PICK_RES -->|"缺货: B←B+short"| INV
    
    BOM -->|"消耗原料"| INV
    INV -->|"生产输出"| PROD_OUT
    PROD_OUT -->|"I<sub>FG</sub>←I<sub>FG</sub>+B"| INV
    
    INV --> EVT_LOG
    INV --> TS_SAMPLE
    RECV_RES --> EVT_LOG
    PICK_RES --> EVT_LOG
    BOM --> EVT_LOG
    
    TS_SAMPLE --> C_HOLD
    TS_SAMPLE --> C_STOCK
    TS_SAMPLE --> C_LABOR
    INV --> C_REJ
    PROD_OUT --> C_PROD
    
    C_HOLD --> C_TOTAL
    C_STOCK --> C_TOTAL
    C_LABOR --> C_TOTAL
    C_REJ --> C_TOTAL
    C_PROD --> C_TOTAL
    
    C_TOTAL --> FR
    INV --> FR
    EVT_LOG --> LT
    TS_SAMPLE --> UTIL
    TS_SAMPLE --> ABC_INV
    
    FR --> SWEEP
    C_TOTAL --> SWEEP
    SWEEP --> REP
    REP --> AGG
    AGG --> FILTER
    FILTER -->|"可行策略"| BEST
    BEST -->|"参数写回"| CFG
    
    TS_SAMPLE --> CANVAS
    TS_SAMPLE --> CHARTS
    EVT_LOG --> EXPORT
    TS_SAMPLE --> EXPORT
    CHARTS --> EXPORT

    %% ============ 样式 ============
    style CONFIG fill:#E3F2FD,stroke:#1565C0,stroke-width:2px
    style ABC_MOD fill:#FFF3E0,stroke:#E65100,stroke-width:2px
    style STOCH fill:#E8F5E9,stroke:#2E7D32,stroke-width:2px
    style QUEUE fill:#FCE4EC,stroke:#C62828,stroke-width:2px
    style CORE fill:#F3E5F5,stroke:#6A1B9A,stroke-width:2px
    style DATA fill:#E0F7FA,stroke:#00695C,stroke-width:2px
    style COST fill:#FFF8E1,stroke:#F57F17,stroke-width:2px
    style KPI fill:#E8EAF6,stroke:#283593,stroke-width:2px
    style OPT fill:#EFEBE9,stroke:#3E2723,stroke-width:2px
    style VIZ fill:#F1F8E9,stroke:#33691E,stroke-width:2px
```
