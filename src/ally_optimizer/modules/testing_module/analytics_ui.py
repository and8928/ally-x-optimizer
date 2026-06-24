import customtkinter as ctk
import logging
from .db import get_all_runs, calculate_scores, get_all_idle_runs, get_idle_per_module_stats

logger = logging.getLogger(__name__)

# ── Icon mapping for hardware module types ──
MODULE_ICONS = {
    "cpu": "🧠",
    "gpu": "🎮",
    "radeon": "🎮",
    "geforce": "🎮",
    "memory": "💾",
    "ram": "💾",
    "battery": "🔋",
    "network": "🌐",
    "ethernet": "🌐",
    "wi-fi": "🌐",
    "storage": "💿",
    "disk": "💿",
    "nvme": "💿",
    "ssd": "💿",
    "motherboard": "🔧",
    "nuvoton": "🔧",
}


def _get_module_icon(module_name: str) -> str:
    """Returns an appropriate emoji icon for a hardware module name."""
    name_lower = module_name.lower()
    for keyword, icon in MODULE_ICONS.items():
        if keyword in name_lower:
            return icon
    return "📦"


class ScoreCard(ctk.CTkFrame):
    """A single score card widget displaying a score with label and color."""
    
    def __init__(self, master, title: str, color: str, **kwargs):
        super().__init__(master, corner_radius=12, border_width=2, border_color=color, **kwargs)
        
        self.title_label = ctk.CTkLabel(
            self, text=title, font=("Roboto", 13, "bold"),
            text_color=color
        )
        self.title_label.pack(pady=(10, 2))
        
        self.score_label = ctk.CTkLabel(
            self, text="—", font=("Roboto", 36, "bold"),
            text_color=color
        )
        self.score_label.pack(pady=(0, 2))
        
        self.detail_label = ctk.CTkLabel(
            self, text="", font=("Roboto", 11),
            text_color="gray", wraplength=180, justify="center"
        )
        self.detail_label.pack(pady=(0, 10), padx=8)
    
    def set_score(self, score, detail_text: str = ""):
        self.score_label.configure(text=str(score))
        self.detail_label.configure(text=detail_text)


class AnalyticsUI(ctk.CTkFrame):
    """Analytics tab UI with sub-tabs for Load and Idle test results."""
    
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.runs_map = {}
        self.idle_runs_map = {}
        
        # Sub-tabview: Load vs Idle analytics
        self.sub_tabs = ctk.CTkTabview(self, anchor="nw")
        self.sub_tabs.pack(fill="both", expand=True, padx=5, pady=5)
        
        load_tab = self.sub_tabs.add("🔥 Нагрузка")
        idle_tab = self.sub_tabs.add("😴 Покой")
        
        # ══════════════════════════════════════════
        # ── Load Analytics ──
        # ══════════════════════════════════════════
        self._build_load_analytics(load_tab)
        
        # ══════════════════════════════════════════
        # ── Idle Analytics ──
        # ══════════════════════════════════════════
        self._build_idle_analytics(idle_tab)
        
        # Load data on startup
        self._refresh_runs()
    
    def _build_load_analytics(self, parent):
        """Builds the load test analytics UI."""
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        
        # Header
        header = ctk.CTkFrame(scroll, fg_color="transparent")
        header.pack(fill="x", padx=15, pady=(10, 5))
        
        ctk.CTkLabel(header, text="📊 Аналитика бенчмарков", font=("Roboto", 18, "bold")).pack(side="left")
        ctk.CTkButton(header, text="🔄 Обновить", width=100, height=28, command=self._refresh_runs).pack(side="right")
        
        # Run selector
        selector_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        selector_frame.pack(fill="x", padx=15, pady=5)
        ctk.CTkLabel(selector_frame, text="Прогон:", font=("Roboto", 13)).pack(side="left", padx=(0, 8))
        
        self.run_selector = ctk.CTkComboBox(
            selector_frame, values=["Нет данных"],
            width=400, command=self._on_run_selected, state="readonly"
        )
        self.run_selector.pack(side="left", fill="x", expand=True)
        
        # Score cards
        cards_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        cards_frame.pack(fill="x", padx=15, pady=10)
        cards_frame.columnconfigure((0, 1, 2), weight=1)
        
        self.perf_card = ScoreCard(cards_frame, "🚀 Производительность", "#4FC3F7")
        self.perf_card.grid(row=0, column=0, padx=5, sticky="nsew")
        
        self.stability_card = ScoreCard(cards_frame, "📐 Стабильность", "#66BB6A")
        self.stability_card.grid(row=0, column=1, padx=5, sticky="nsew")
        
        self.efficiency_card = ScoreCard(cards_frame, "⚡ Эффективность", "#FFA726")
        self.efficiency_card.grid(row=0, column=2, padx=5, sticky="nsew")
        
        # Detailed stats
        details_frame = ctk.CTkFrame(scroll, corner_radius=10)
        details_frame.pack(fill="both", expand=True, padx=15, pady=(5, 15))
        
        ctk.CTkLabel(details_frame, text="Подробная статистика", font=("Roboto", 14, "bold")).pack(pady=(10, 5))
        
        self.details_text = ctk.CTkTextbox(details_frame, font=("Consolas", 12), height=200, state="disabled", wrap="word")
        self.details_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))
    
    def _build_idle_analytics(self, parent):
        """Builds the idle test analytics UI."""
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        # Header
        header = ctk.CTkFrame(scroll, fg_color="transparent")
        header.pack(fill="x", padx=15, pady=(10, 5))
        
        ctk.CTkLabel(header, text="😴 Аналитика покоя", font=("Roboto", 18, "bold")).pack(side="left")
        ctk.CTkButton(header, text="🔄 Обновить", width=100, height=28, command=self._refresh_runs).pack(side="right")
        
        # Idle run selector
        selector_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        selector_frame.pack(fill="x", padx=15, pady=5)
        ctk.CTkLabel(selector_frame, text="Прогон:", font=("Roboto", 13)).pack(side="left", padx=(0, 8))
        
        self.idle_selector = ctk.CTkComboBox(
            selector_frame, values=["Нет данных"],
            width=400, command=self._on_idle_selected, state="readonly"
        )
        self.idle_selector.pack(side="left", fill="x", expand=True)
        
        # Idle stat cards (summary)
        idle_cards = ctk.CTkFrame(scroll, fg_color="transparent")
        idle_cards.pack(fill="x", padx=15, pady=10)
        idle_cards.columnconfigure((0, 1, 2, 3, 4), weight=1)
        
        self.idle_cpu_card = ScoreCard(idle_cards, "🧠 CPU Load", "#4FC3F7")
        self.idle_cpu_card.grid(row=0, column=0, padx=4, sticky="nsew")
        
        self.idle_gpu_card = ScoreCard(idle_cards, "🎮 GPU Load", "#66BB6A")
        self.idle_gpu_card.grid(row=0, column=1, padx=4, sticky="nsew")
        
        self.idle_temp_card = ScoreCard(idle_cards, "🌡️ GPU Temp", "#FFA726")
        self.idle_temp_card.grid(row=0, column=2, padx=4, sticky="nsew")
        
        self.idle_ram_card = ScoreCard(idle_cards, "💾 RAM Used", "#AB47BC")
        self.idle_ram_card.grid(row=0, column=3, padx=4, sticky="nsew")

        self.idle_bat_card = ScoreCard(idle_cards, "🔋 Battery", "#EF5350")
        self.idle_bat_card.grid(row=0, column=4, padx=4, sticky="nsew")
        
        # ── Per-module breakdown section ──
        module_frame = ctk.CTkFrame(scroll, corner_radius=10)
        module_frame.pack(fill="both", expand=True, padx=15, pady=(5, 10))
        
        ctk.CTkLabel(module_frame, text="📦 Разбивка по модулям", font=("Roboto", 14, "bold")).pack(pady=(10, 5))
        
        self.module_details_text = ctk.CTkTextbox(
            module_frame, font=("Consolas", 11), height=280,
            state="disabled", wrap="word"
        )
        self.module_details_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        
        # Comparison section
        compare_frame = ctk.CTkFrame(scroll, corner_radius=10)
        compare_frame.pack(fill="both", expand=True, padx=15, pady=(5, 15))
        
        ctk.CTkLabel(compare_frame, text="Сравнение (ДО / ПОСЛЕ)", font=("Roboto", 14, "bold")).pack(pady=(10, 5))
        
        self.idle_details_text = ctk.CTkTextbox(compare_frame, font=("Consolas", 12), height=200, state="disabled", wrap="word")
        self.idle_details_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    # ── Data loading ──────────────────────────────────────────────────────

    def refresh_runs(self):
        """Public entry point to reload all runs (safe to call from other UIs)."""
        self._refresh_runs()

    def _refresh_runs(self):
        """Reloads all runs from the database."""
        # Load benchmark runs
        runs = get_all_runs()
        self.runs_map.clear()
        
        if not runs:
            self.run_selector.configure(values=["Нет данных"])
            self.run_selector.set("Нет данных")
            self._clear_scores()
        else:
            display_values = []
            for run_id, timestamp, bench_name, fps_avg, fps_1_low in runs:
                display = f"{run_id}  |  {bench_name}  |  {timestamp}  |  FPS: {fps_avg}"
                display_values.append(display)
                self.runs_map[display] = run_id
            self.run_selector.configure(values=display_values)
            self.run_selector.set(display_values[0])
            self._on_run_selected(display_values[0])
        
        # Load idle runs
        idle_runs = get_all_idle_runs()
        self.idle_runs_map.clear()
        
        if not idle_runs:
            self.idle_selector.configure(values=["Нет данных"])
            self.idle_selector.set("Нет данных")
            self._clear_idle()
        else:
            idle_display = []
            for row in idle_runs:
                run_id, timestamp, duration, cpu_l, gpu_l, cpu_t, gpu_t, ram, vram, samples, bat_pwr = row
                display = f"{run_id}  |  {timestamp}  |  {duration}с  |  CPU: {cpu_l}%"
                idle_display.append(display)
                self.idle_runs_map[display] = row
            self.idle_selector.configure(values=idle_display)
            self.idle_selector.set(idle_display[0])
            self._on_idle_selected(idle_display[0])
            
            # Auto-build comparison if ≥2 idle runs
            if len(idle_runs) >= 2:
                self._build_comparison(idle_runs)

    # ── Load test callbacks ───────────────────────────────────────────────

    def _on_run_selected(self, selection: str):
        run_id = self.runs_map.get(selection)
        if not run_id:
            return
        
        scores = calculate_scores(run_id)
        details = scores.get("details", {})
        
        perf_detail = f"Avg FPS: {details.get('fps_avg', 0)}\n1% Low: {details.get('fps_1_low', 0)}"
        self.perf_card.set_score(scores["performance"], perf_detail)
        
        stab_detail = f"StDev: {details.get('frametime_stdev', 0)} ms\nСтаттеры: {details.get('stutter_count', 0)} ({details.get('stutter_pct', 0)}%)"
        self.stability_card.set_score(scores["stability"], stab_detail)
        
        eff_detail = f"CPU Load: {details.get('cpu_load_avg', 0)}%\nGPU Load: {details.get('gpu_load_avg', 0)}%"
        self.efficiency_card.set_score(scores["efficiency"], eff_detail)
        
        lines = []
        lines.append("═══ ПРОИЗВОДИТЕЛЬНОСТЬ ═══")
        lines.append(f"  Avg FPS:            {details.get('fps_avg', '—')}")
        lines.append(f"  1% Low FPS:         {details.get('fps_1_low', '—')}")
        lines.append(f"  Балл:               {scores['performance']}")
        lines.append("")
        lines.append("═══ СТАБИЛЬНОСТЬ ═══")
        lines.append(f"  Кадров (после 30с): {details.get('frame_count', '—')}")
        lines.append(f"  Avg Frametime:      {details.get('frametime_avg_ms', '—')} ms")
        lines.append(f"  StDev Frametime:    {details.get('frametime_stdev', '—')} ms")
        lines.append(f"  P95 Frametime:      {details.get('frametime_p95_ms', '—')} ms")
        lines.append(f"  P99 Frametime:      {details.get('frametime_p99_ms', '—')} ms")
        lines.append(f"  Статтеры (>2x avg): {details.get('stutter_count', '—')} ({details.get('stutter_pct', '—')}%)")
        lines.append(f"  GPU Active avg:     {details.get('gpu_active_avg_ms', '—')} ms")
        lines.append(f"  Балл:               {scores['stability']}")
        lines.append("")
        lines.append("═══ ЭФФЕКТИВНОСТЬ ═══")
        lines.append(f"  CPU Load (avg):     {details.get('cpu_load_avg', '—')}%")
        lines.append(f"  GPU Load (avg):     {details.get('gpu_load_avg', '—')}%")
        lines.append(f"  CPU Temp (avg):     {details.get('cpu_temp_avg', '—')}°C")
        lines.append(f"  GPU Temp (avg):     {details.get('gpu_temp_avg', '—')}°C")
        lines.append(f"  VRAM Used (avg):    {details.get('gpu_mem_used_avg', '—')} MB")
        lines.append(f"  RAM Used (avg):     {details.get('ram_used_avg', '—')} GB")
        lines.append(f"  HW Samples:         {details.get('hw_sample_count', '—')}")
        lines.append(f"  Балл:               {scores['efficiency']}")
        
        self.details_text.configure(state="normal")
        self.details_text.delete("1.0", "end")
        self.details_text.insert("1.0", "\n".join(lines))
        self.details_text.configure(state="disabled")

    # ── Idle test callbacks ───────────────────────────────────────────────

    def _on_idle_selected(self, selection: str):
        row = self.idle_runs_map.get(selection)
        if not row:
            return
        
        run_id, timestamp, duration, cpu_l, gpu_l, cpu_t, gpu_t, ram, vram, samples, bat_pwr = row
        
        self.idle_cpu_card.set_score(f"{cpu_l}%", f"Avg за {duration}с\n{samples} замеров")
        self.idle_gpu_card.set_score(f"{gpu_l}%", f"D3D 3D Load")
        self.idle_temp_card.set_score(f"{gpu_t}°", f"GPU VR SoC")
        self.idle_ram_card.set_score(f"{ram}G", f"VRAM: {vram} MB")
        self.idle_bat_card.set_score(f"{bat_pwr} W", f"Discharge Rate")
        
        # ── Fill per-module breakdown ──
        self._fill_module_breakdown(run_id, samples)
    
    def _fill_module_breakdown(self, run_id: str, sample_count: int):
        """Fills the per-module details textbox with sensor data grouped by hardware module."""
        module_stats = get_idle_per_module_stats(run_id)
        
        self.module_details_text.configure(state="normal")
        self.module_details_text.delete("1.0", "end")
        
        if not module_stats:
            self.module_details_text.insert("1.0", "  Нет данных для разбивки по модулям.\n")
            self.module_details_text.configure(state="disabled")
            return
        
        modules = module_stats["modules"]
        lines = []
        lines.append(f"  Всего замеров: {module_stats['sample_count']}    |    Модулей: {len(modules)}")
        lines.append(f"  {'═' * 60}")
        lines.append("")
        
        # Sort modules for consistent display
        sorted_modules = sorted(modules.keys())
        
        for module_name in sorted_modules:
            sensors = modules[module_name]
            icon = _get_module_icon(module_name)
            lines.append(f"  {icon} {module_name}")
            lines.append(f"  {'─' * 55}")
            
            # Sort sensors by name for readability
            for sensor_name in sorted(sensors.keys()):
                value = sensors[sensor_name]
                # Format value: integers vs floats
                try:
                    import math
                    if isinstance(value, float) and math.isnan(value):
                        val_str = "NaN"
                    elif value == int(value):
                        val_str = f"{int(value)}"
                    else:
                        val_str = f"{value:.2f}"
                except (ValueError, TypeError):
                    val_str = str(value)
                lines.append(f"    {sensor_name:<40} {val_str:>10}")
            
            lines.append("")
        
        self.module_details_text.insert("1.0", "\n".join(lines))
        self.module_details_text.configure(state="disabled")
    
    def _build_comparison(self, idle_runs):
        """Compares the latest two idle runs and shows delta, including per-module breakdown."""
        latest = idle_runs[0]   # newest
        previous = idle_runs[1]  # second newest
        
        lines = []
        lines.append(f"  Сравнение:  {previous[0]} (РАНЬШЕ)  vs  {latest[0]} (ПОЗЖЕ)")
        lines.append(f"  {'─' * 55}")
        
        # ── Summary-level comparison (existing) ──
        labels = [
            ("Battery Pwr W", 10), ("CPU Load %", 3), ("GPU Load %", 4), ("CPU Temp °C", 5),
            ("GPU Temp °C", 6), ("RAM Used GB", 7), ("VRAM Used MB", 8),
        ]
        
        for label, idx in labels:
            old_val = previous[idx] or 0
            new_val = latest[idx] or 0
            delta = new_val - old_val
            arrow = "↓" if delta < 0 else "↑" if delta > 0 else "="
            color_hint = "✅" if delta <= 0 else "⚠️"
            if "Battery" in label and new_val == 0 and old_val == 0:
                continue # Skip battery if no data available
            lines.append(f"  {color_hint} {label:<16}  {old_val:>8.2f}  →  {new_val:>8.2f}  ({arrow} {abs(delta):.2f})")
        
        lines.append("")
        lines.append(f"  Замеров: {previous[9]} → {latest[9]}")
        lines.append(f"  Время:   {previous[2]} → {latest[2]}")
        
        # ── Per-module comparison ──
        prev_module_stats = get_idle_per_module_stats(previous[0])
        latest_module_stats = get_idle_per_module_stats(latest[0])
        
        if prev_module_stats and latest_module_stats:
            prev_modules = prev_module_stats["modules"]
            lat_modules = latest_module_stats["modules"]
            
            # Find all modules present in either run
            all_module_names = sorted(set(list(prev_modules.keys()) + list(lat_modules.keys())))
            
            lines.append("")
            lines.append(f"  {'═' * 55}")
            lines.append(f"  📦 РАЗБИВКА ПО МОДУЛЯМ (дельта)")
            lines.append(f"  {'═' * 55}")
            
            for module_name in all_module_names:
                prev_sensors = prev_modules.get(module_name, {})
                lat_sensors = lat_modules.get(module_name, {})
                
                # Get all sensor keys from both
                all_sensors = sorted(set(list(prev_sensors.keys()) + list(lat_sensors.keys())))
                
                if not all_sensors:
                    continue
                
                icon = _get_module_icon(module_name)
                lines.append(f"")
                lines.append(f"  {icon} {module_name}")
                lines.append(f"  {'─' * 55}")
                
                for sensor_name in all_sensors:
                    old_v = prev_sensors.get(sensor_name, 0.0)
                    new_v = lat_sensors.get(sensor_name, 0.0)
                    delta = new_v - old_v
                    
                    if abs(delta) < 0.01:
                        continue  # Skip sensors with no meaningful change
                    
                    arrow = "↓" if delta < 0 else "↑"
                    hint = "✅" if delta <= 0 else "⚠️"
                    
                    # Truncate long sensor names
                    s_name = sensor_name[:30] if len(sensor_name) > 30 else sensor_name
                    lines.append(f"    {hint} {s_name:<30} {old_v:>8.2f} → {new_v:>8.2f} ({arrow}{abs(delta):.2f})")
        
        self.idle_details_text.configure(state="normal")
        self.idle_details_text.delete("1.0", "end")
        self.idle_details_text.insert("1.0", "\n".join(lines))
        self.idle_details_text.configure(state="disabled")

    # ── Clear methods ─────────────────────────────────────────────────────

    def _clear_scores(self):
        self.perf_card.set_score(0, "Нет данных")
        self.stability_card.set_score(0, "Нет данных")
        self.efficiency_card.set_score(0, "Нет данных")
        self.details_text.configure(state="normal")
        self.details_text.delete("1.0", "end")
        self.details_text.configure(state="disabled")
    
    def _clear_idle(self):
        self.idle_cpu_card.set_score("—", "Нет данных")
        self.idle_gpu_card.set_score("—", "Нет данных")
        self.idle_temp_card.set_score("—", "Нет данных")
        self.idle_ram_card.set_score("—", "Нет данных")
        self.idle_bat_card.set_score("—", "Нет данных")
        self.module_details_text.configure(state="normal")
        self.module_details_text.delete("1.0", "end")
        self.module_details_text.configure(state="disabled")
        self.idle_details_text.configure(state="normal")
        self.idle_details_text.delete("1.0", "end")
        self.idle_details_text.configure(state="disabled")
