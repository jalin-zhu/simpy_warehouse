import random
import statistics
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk, messagebox

import simpy


@dataclass
class Config:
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


class WarehouseSimulation:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.env = simpy.Environment()
        self.running = False
        self.done = False

        self.receiving = simpy.Resource(self.env, capacity=cfg.workers_receiving)
        self.picking = simpy.Resource(self.env, capacity=cfg.workers_picking)
        self.storage = simpy.Container(
            self.env,
            capacity=cfg.storage_capacity,
            init=min(cfg.initial_inventory, cfg.storage_capacity),
        )

        self.total_received = 0
        self.total_picked = 0
        self.backorders = 0
        self.lost_inbound = 0

        self.pick_lead_times = []
        self.inbound_lead_times = []
        self.inventory_history = []
        self.utilization_history = []
        self.event_log = []

        self.active_inbound = 0
        self.active_pick = 0

        self.env.process(self.inbound_generator())
        self.env.process(self.order_generator())
        self.env.process(self.metrics_sampler())

    def sample(self, a: float, b: float) -> float:
        return random.uniform(a, b)

    def log(self, msg: str):
        ts = f"t={self.env.now:6.2f}"
        self.event_log.append(f"[{ts}] {msg}")
        if len(self.event_log) > 250:
            self.event_log = self.event_log[-250:]

    def inbound_generator(self):
        while True:
            yield self.env.timeout(self.sample(self.cfg.inbound_interval_min, self.cfg.inbound_interval_max))
            qty = random.randint(5, 20)
            self.env.process(self.handle_inbound(qty))

    def order_generator(self):
        while True:
            yield self.env.timeout(self.sample(self.cfg.pick_interval_min, self.cfg.pick_interval_max))
            qty = random.randint(2, 12)
            self.env.process(self.handle_pick_order(qty))

    def handle_inbound(self, qty: int):
        created_at = self.env.now
        self.active_inbound += 1
        with self.receiving.request() as req:
            yield req
            receive_time = self.sample(self.cfg.receive_time_min, self.cfg.receive_time_max)
            yield self.env.timeout(receive_time)

            putaway_time = self.sample(self.cfg.putaway_time_min, self.cfg.putaway_time_max)
            yield self.env.timeout(putaway_time)

            free_space = self.cfg.storage_capacity - self.storage.level
            accepted = min(qty, int(free_space))
            lost = qty - accepted
            if accepted > 0:
                yield self.storage.put(accepted)
                self.total_received += accepted
                self.log(f"入库 {accepted} 件 (到货 {qty} 件)")
            if lost > 0:
                self.lost_inbound += lost
                self.log(f"库容不足，拒收入库 {lost} 件")

        self.inbound_lead_times.append(self.env.now - created_at)
        self.active_inbound -= 1

    def handle_pick_order(self, qty: int):
        created_at = self.env.now
        self.active_pick += 1
        with self.picking.request() as req:
            yield req
            pick_time = self.sample(self.cfg.pick_time_min, self.cfg.pick_time_max)
            yield self.env.timeout(pick_time)

            if self.storage.level >= qty:
                yield self.storage.get(qty)
                self.total_picked += qty
                self.log(f"出库 {qty} 件")
            else:
                short = qty - int(self.storage.level)
                if self.storage.level > 0:
                    partial = int(self.storage.level)
                    yield self.storage.get(partial)
                    self.total_picked += partial
                    self.log(f"部分出库 {partial}/{qty} 件")
                self.backorders += short
                self.log(f"缺货 {short} 件，形成欠单")

        self.pick_lead_times.append(self.env.now - created_at)
        self.active_pick -= 1

    def metrics_sampler(self):
        while True:
            self.inventory_history.append((self.env.now, self.storage.level))
            rec_util = self.active_inbound / max(1, self.cfg.workers_receiving)
            pick_util = self.active_pick / max(1, self.cfg.workers_picking)
            self.utilization_history.append((self.env.now, rec_util, pick_util))
            if len(self.inventory_history) > 500:
                self.inventory_history = self.inventory_history[-500:]
            if len(self.utilization_history) > 500:
                self.utilization_history = self.utilization_history[-500:]
            yield self.env.timeout(1.0)

    def step(self, dt_minutes: float):
        self.env.run(until=self.env.now + max(0.0, dt_minutes))

    def kpis(self):
        fill_rate = 0.0
        demand = self.total_picked + self.backorders
        if demand > 0:
            fill_rate = self.total_picked / demand

        avg_pick_lt = statistics.mean(self.pick_lead_times) if self.pick_lead_times else 0.0
        avg_inbound_lt = statistics.mean(self.inbound_lead_times) if self.inbound_lead_times else 0.0

        rec_util = self.active_inbound / max(1, self.cfg.workers_receiving)
        pick_util = self.active_pick / max(1, self.cfg.workers_picking)

        return {
            "sim_time": self.env.now,
            "inventory": self.storage.level,
            "received": self.total_received,
            "picked": self.total_picked,
            "backorders": self.backorders,
            "lost_inbound": self.lost_inbound,
            "fill_rate": fill_rate,
            "avg_pick_lt": avg_pick_lt,
            "avg_inbound_lt": avg_inbound_lt,
            "rec_util": rec_util,
            "pick_util": pick_util,
        }


class WarehouseApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SimPy 仓库管理教学模型")
        self.geometry("1360x860")
        self.minsize(1200, 760)

        self.cfg_vars = {}
        self.sim = None
        self.last_tick = None
        self.running = False

        self.make_styles()
        self.build_ui()
        self.reset_simulation()

    def make_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Header.TLabel", font=("Microsoft YaHei UI", 13, "bold"))
        style.configure("Kpi.TLabel", font=("Consolas", 11))

    def build_ui(self):
        root = ttk.Frame(self, padding=10)
        root.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(root)
        left.pack(side=tk.LEFT, fill=tk.Y)

        center = ttk.Frame(root)
        center.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 12))

        right = ttk.Frame(root)
        right.pack(side=tk.LEFT, fill=tk.Y)

        self.build_control_panel(left)
        self.build_visual_panel(center)
        self.build_log_panel(right)

    def build_control_panel(self, parent):
        ttk.Label(parent, text="控制台", style="Header.TLabel").pack(anchor="w", pady=(0, 8))

        ctrl = ttk.LabelFrame(parent, text="参数")
        ctrl.pack(fill=tk.X)

        fields = [
            ("sim_minutes_per_real_second", "仿真速度(分钟/秒)", 20.0),
            ("inbound_interval_min", "到货间隔最小", 3.0),
            ("inbound_interval_max", "到货间隔最大", 8.0),
            ("pick_interval_min", "订单间隔最小", 2.0),
            ("pick_interval_max", "订单间隔最大", 6.0),
            ("workers_receiving", "收货工位数", 2),
            ("workers_picking", "拣货工位数", 3),
            ("storage_capacity", "库容上限", 150),
            ("initial_inventory", "初始库存", 60),
        ]

        for i, (key, label, default) in enumerate(fields):
            ttk.Label(ctrl, text=label).grid(row=i, column=0, sticky="w", padx=6, pady=4)
            var = tk.StringVar(value=str(default))
            self.cfg_vars[key] = var
            ttk.Entry(ctrl, textvariable=var, width=12).grid(row=i, column=1, sticky="e", padx=6, pady=4)

        btns = ttk.Frame(parent)
        btns.pack(fill=tk.X, pady=10)
        self.btn_start = ttk.Button(btns, text="启动", command=self.start_simulation)
        self.btn_pause = ttk.Button(btns, text="暂停", command=self.pause_simulation)
        self.btn_reset = ttk.Button(btns, text="重置", command=self.reset_simulation)
        self.btn_step = ttk.Button(btns, text="单步(10分钟)", command=lambda: self.manual_step(10.0))
        self.btn_export = ttk.Button(btns, text="导出日志", command=self.export_logs)

        self.btn_start.pack(fill=tk.X, pady=2)
        self.btn_pause.pack(fill=tk.X, pady=2)
        self.btn_reset.pack(fill=tk.X, pady=2)
        self.btn_step.pack(fill=tk.X, pady=2)
        self.btn_export.pack(fill=tk.X, pady=2)

        kpi_box = ttk.LabelFrame(parent, text="关键指标")
        kpi_box.pack(fill=tk.X, pady=(8, 0))

        self.kpi_text = tk.Text(kpi_box, height=16, width=36, font=("Consolas", 10))
        self.kpi_text.pack(fill=tk.X, padx=4, pady=4)
        self.kpi_text.configure(state=tk.DISABLED)

    def build_visual_panel(self, parent):
        ttk.Label(parent, text="仓库可视化", style="Header.TLabel").pack(anchor="w", pady=(0, 8))

        self.canvas = tk.Canvas(parent, bg="#f9fbfc", highlightthickness=1, highlightbackground="#c8d0d8")
        self.canvas.pack(fill=tk.BOTH, expand=True)

    def build_log_panel(self, parent):
        ttk.Label(parent, text="事件日志", style="Header.TLabel").pack(anchor="w", pady=(0, 8))

        self.log_text = tk.Text(parent, width=44, height=45, font=("Consolas", 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log_text.configure(state=tk.DISABLED)

    def parse_config(self) -> Config:
        try:
            cfg = Config(
                sim_minutes_per_real_second=float(self.cfg_vars["sim_minutes_per_real_second"].get()),
                inbound_interval_min=float(self.cfg_vars["inbound_interval_min"].get()),
                inbound_interval_max=float(self.cfg_vars["inbound_interval_max"].get()),
                pick_interval_min=float(self.cfg_vars["pick_interval_min"].get()),
                pick_interval_max=float(self.cfg_vars["pick_interval_max"].get()),
                workers_receiving=int(self.cfg_vars["workers_receiving"].get()),
                workers_picking=int(self.cfg_vars["workers_picking"].get()),
                storage_capacity=int(self.cfg_vars["storage_capacity"].get()),
                initial_inventory=int(self.cfg_vars["initial_inventory"].get()),
            )
        except ValueError as exc:
            raise ValueError(f"参数格式错误: {exc}")

        if cfg.inbound_interval_min <= 0 or cfg.inbound_interval_max < cfg.inbound_interval_min:
            raise ValueError("到货间隔参数无效")
        if cfg.pick_interval_min <= 0 or cfg.pick_interval_max < cfg.pick_interval_min:
            raise ValueError("订单间隔参数无效")
        if cfg.workers_receiving <= 0 or cfg.workers_picking <= 0:
            raise ValueError("工位数必须大于0")
        if cfg.storage_capacity <= 0:
            raise ValueError("库容必须大于0")
        if cfg.sim_minutes_per_real_second <= 0:
            raise ValueError("仿真速度必须大于0")
        if cfg.initial_inventory < 0:
            raise ValueError("初始库存不能为负数")
        if cfg.initial_inventory > cfg.storage_capacity:
            raise ValueError("初始库存不能超过库容上限")
        return cfg

    def reset_simulation(self):
        try:
            cfg = self.parse_config()
        except ValueError as e:
            messagebox.showerror("参数错误", str(e))
            return

        self.running = False
        self.last_tick = None
        self.sim = WarehouseSimulation(cfg)
        self.refresh_all()

    def start_simulation(self):
        if self.running:
            return
        self.running = True
        self.last_tick = time.time()
        self.tick_loop()

    def pause_simulation(self):
        self.running = False

    def manual_step(self, minutes: float):
        if self.running:
            return
        if self.sim is None:
            return
        self.sim.step(minutes)
        self.refresh_all()

    def tick_loop(self):
        if not self.running:
            return

        now = time.time()
        elapsed = max(0.0, min(5.0, now - (self.last_tick or now)))
        self.last_tick = now
        dt_sim = max(0.2, elapsed * self.sim.cfg.sim_minutes_per_real_second)

        self.sim.step(dt_sim)
        self.refresh_all()
        self.after(120, self.tick_loop)

    def refresh_all(self):
        self.render_kpis()
        self.render_log()
        self.render_canvas()

    def render_kpis(self):
        k = self.sim.kpis()
        text = (
            f"仿真时间: {k['sim_time']:.1f} 分钟\n"
            f"当前库存: {k['inventory']:.0f} 件\n"
            f"累计入库: {k['received']} 件\n"
            f"累计出库: {k['picked']} 件\n"
            f"欠单量: {k['backorders']} 件\n"
            f"拒收入库: {k['lost_inbound']} 件\n"
            f"订单满足率: {k['fill_rate']*100:.1f}%\n"
            f"平均拣货LT: {k['avg_pick_lt']:.2f} 分钟\n"
            f"平均入库LT: {k['avg_inbound_lt']:.2f} 分钟\n"
            f"收货利用率: {k['rec_util']*100:.0f}%\n"
            f"拣货利用率: {k['pick_util']*100:.0f}%\n"
        )
        self.kpi_text.configure(state=tk.NORMAL)
        self.kpi_text.delete("1.0", tk.END)
        self.kpi_text.insert(tk.END, text)
        self.kpi_text.configure(state=tk.DISABLED)

    def render_log(self):
        logs = self.sim.event_log[-120:]
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.insert(tk.END, "\n".join(logs))
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def render_canvas(self):
        c = self.canvas
        c.delete("all")
        w = max(600, c.winfo_width())
        h = max(480, c.winfo_height())

        margin = 24
        rack_x1 = margin
        rack_y1 = 40
        rack_x2 = int(w * 0.64)
        rack_y2 = h - 70

        c.create_rectangle(rack_x1, rack_y1, rack_x2, rack_y2, outline="#274c77", width=2, fill="#e8f1f8")
        c.create_text(rack_x1 + 8, rack_y1 - 14, text="库存货架区", anchor="w", font=("Microsoft YaHei UI", 10, "bold"))

        level = self.sim.storage.level
        cap = self.sim.cfg.storage_capacity
        fill = 0 if cap <= 0 else level / cap
        fill_w = int((rack_x2 - rack_x1 - 4) * fill)
        c.create_rectangle(rack_x1 + 2, rack_y1 + 2, rack_x1 + 2 + fill_w, rack_y2 - 2, outline="", fill="#4ea8de")

        c.create_text((rack_x1 + rack_x2) // 2, (rack_y1 + rack_y2) // 2,
                      text=f"{int(level)}/{cap} 件", font=("Consolas", 18, "bold"), fill="#0c3b5e")

        dock_x1 = rack_x2 + 24
        dock_x2 = w - margin
        recv_y1 = 50
        recv_y2 = int(h * 0.45)
        pick_y1 = recv_y2 + 20
        pick_y2 = h - 70

        c.create_rectangle(dock_x1, recv_y1, dock_x2, recv_y2, outline="#2a9d8f", width=2, fill="#e9fff9")
        c.create_text(dock_x1 + 8, recv_y1 - 14, text="收货工位", anchor="w", font=("Microsoft YaHei UI", 10, "bold"))
        c.create_rectangle(dock_x1, pick_y1, dock_x2, pick_y2, outline="#e76f51", width=2, fill="#fff3ef")
        c.create_text(dock_x1 + 8, pick_y1 - 14, text="拣货工位", anchor="w", font=("Microsoft YaHei UI", 10, "bold"))

        rec_total = self.sim.cfg.workers_receiving
        pick_total = self.sim.cfg.workers_picking
        rec_busy = self.sim.active_inbound
        pick_busy = self.sim.active_pick

        self.draw_worker_slots(c, dock_x1, recv_y1, dock_x2, recv_y2, rec_total, rec_busy, "#2a9d8f")
        self.draw_worker_slots(c, dock_x1, pick_y1, dock_x2, pick_y2, pick_total, pick_busy, "#e76f51")

        self.draw_mini_trend(c, rack_x1, h - 56, rack_x2, h - 16)

    def draw_worker_slots(self, c, x1, y1, x2, y2, total, busy, color):
        total = max(1, total)
        pad = 10
        width = x2 - x1 - pad * 2
        cell_w = width / total
        for i in range(total):
            bx1 = x1 + pad + i * cell_w
            bx2 = bx1 + cell_w - 6
            by1 = y1 + 18
            by2 = y2 - 12
            busy_flag = i < busy
            c.create_rectangle(
                bx1, by1, bx2, by2,
                fill=color if busy_flag else "#ffffff",
                outline=color,
                width=1,
            )

    def draw_mini_trend(self, c, x1, y1, x2, y2):
        c.create_rectangle(x1, y1, x2, y2, outline="#888", fill="#fff")
        c.create_text(x1 + 4, y1 - 2, text="库存趋势", anchor="sw", font=("Microsoft YaHei UI", 9))

        hist = self.sim.inventory_history
        if len(hist) < 2:
            return

        vals = [v for _, v in hist[-60:]]
        vmin = 0
        vmax = max(1, self.sim.cfg.storage_capacity)
        dx = (x2 - x1 - 8) / max(1, len(vals) - 1)

        pts = []
        for i, v in enumerate(vals):
            px = x1 + 4 + i * dx
            py = y2 - 4 - ((v - vmin) / (vmax - vmin)) * (y2 - y1 - 8)
            pts.extend((px, py))

        c.create_line(*pts, fill="#1d3557", width=2, smooth=True)

    def export_logs(self):
        name = time.strftime("warehouse_logs_%Y%m%d_%H%M%S.txt")
        with open(name, "w", encoding="utf-8") as f:
            f.write("\n".join(self.sim.event_log))
        messagebox.showinfo("导出成功", f"日志已导出到: {name}")


if __name__ == "__main__":
    app = WarehouseApp()
    app.mainloop()
