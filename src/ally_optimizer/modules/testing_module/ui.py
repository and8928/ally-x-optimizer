import customtkinter as ctk
from typing import Optional
from .orchestrator import TestingOrchestrator, get_tools_dir
from .db import init_db
from .parser import BenchmarkParser
from .analytics_ui import AnalyticsUI
import threading
import sys
import os
from ally_optimizer.cleaner import is_admin, run_as_admin
import uuid

class TestingModuleUI(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        
        # Initialize DB if not already initialized
        init_db()
        
        self.orchestrator = TestingOrchestrator()
        self._idle_cancel = False  # Flag to cancel idle test
        self._load_cancel = False  # Flag to cancel free recording
        self._destroyed = False  # Set in destroy() to block late UI callbacks
        
        # ── Tabview with tabs ──
        self.tabview = ctk.CTkTabview(self, anchor="nw")
        self.tabview.pack(fill="both", expand=True, padx=5, pady=5)
        
        bench_tab = self.tabview.add("🔥 Нагрузка")
        idle_tab = self.tabview.add("😴 Покой")
        analytics_tab = self.tabview.add("📊 Аналитика")
        
        # ══════════════════════════════════════════
        # ── Benchmark (Load) tab ──
        # ══════════════════════════════════════════
        self.title_label = ctk.CTkLabel(bench_tab, text="A/B Testing — Активный режим", font=("Roboto", 22, "bold"))
        self.title_label.pack(pady=10)
        
        ctk.CTkLabel(
            bench_tab,
            text="Запускает бенчмарк FFXV и собирает FPS, фреймтаймы,\nнагрузку CPU/GPU и температуры под нагрузкой.",
            text_color="gray", font=("Roboto", 14)
        ).pack(pady=(0, 10))
        
        # ── Load mode selector ──
        load_mode_frame = ctk.CTkFrame(bench_tab, fg_color="transparent")
        load_mode_frame.pack(pady=5)
        
        ctk.CTkLabel(load_mode_frame, text="Режим:", font=("Roboto", 13)).pack(side="left", padx=(0, 8))
        self.load_mode_var = ctk.StringVar(value="Бенчмарк FFXV")
        self.load_mode_selector = ctk.CTkSegmentedButton(
            load_mode_frame,
            values=["Бенчмарк FFXV", "Свободная запись"],
            variable=self.load_mode_var,
            command=self._on_load_mode_changed,
            font=("Roboto", 13)
        )
        self.load_mode_selector.pack(side="left")
        
        self.load_mode_desc = ctk.CTkLabel(
            bench_tab,
            text="Запуск FFXV → автоостановка после завершения бенчмарка.",
            text_color="gray", font=("Roboto", 12), wraplength=500
        )
        self.load_mode_desc.pack(pady=(2, 5))
        
        self.status_label = ctk.CTkLabel(bench_tab, text="Status: Idle", text_color="gray", font=("Roboto", 14))
        self.status_label.pack(pady=5)
        
        # Timer label for free recording elapsed time
        self.load_timer_label = ctk.CTkLabel(bench_tab, text="", text_color="gray", font=("Roboto", 16))
        self.load_timer_label.pack(pady=2)
        
        load_btn_frame = ctk.CTkFrame(bench_tab, fg_color="transparent")
        load_btn_frame.pack(pady=10)
        
        self.start_btn = ctk.CTkButton(
            load_btn_frame, text="▶ Run Benchmark", command=self.run_benchmark,
            height=48, width=280, font=("Roboto", 15, "bold")
        )
        self.start_btn.pack(side="left", padx=8)
        
        self.load_cancel_btn = ctk.CTkButton(
            load_btn_frame, text="⏹ Остановить", command=self._cancel_load,
            height=48, width=150, fg_color="#E53935", hover_color="#C62828",
            state="disabled", font=("Roboto", 14)
        )
        self.load_cancel_btn.pack(side="left", padx=8)
        
        # ══════════════════════════════════════════
        # ── Idle (Passive) tab ──
        # ══════════════════════════════════════════
        self.idle_title = ctk.CTkLabel(idle_tab, text="A/B Testing — Пассивный режим", font=("Roboto", 22, "bold"))
        self.idle_title.pack(pady=10)
        
        ctk.CTkLabel(
            idle_tab,
            text="Собирает данные о потреблении системы в покое.\n"
                 "Запустите ДО и ПОСЛЕ удаления софта, чтобы увидеть разницу.",
            text_color="gray", font=("Roboto", 14), justify="center"
        ).pack(pady=(0, 10))
        
        # ── Idle duration mode selector ──
        idle_mode_frame = ctk.CTkFrame(idle_tab, fg_color="transparent")
        idle_mode_frame.pack(pady=5)
        
        ctk.CTkLabel(idle_mode_frame, text="Длительность:", font=("Roboto", 13)).pack(side="left", padx=(0, 8))
        self.idle_mode_var = ctk.StringVar(value="10 мин")
        self.idle_mode_selector = ctk.CTkSegmentedButton(
            idle_mode_frame,
            values=["10 мин", "Бессрочно"],
            variable=self.idle_mode_var,
            command=self._on_idle_mode_changed,
            font=("Roboto", 13)
        )
        self.idle_mode_selector.pack(side="left")
        
        self.idle_status = ctk.CTkLabel(idle_tab, text="Status: Готов к запуску", text_color="gray", font=("Roboto", 14))
        self.idle_status.pack(pady=5)
        
        self.idle_progress = ctk.CTkProgressBar(idle_tab, width=400, height=14)
        self.idle_progress.pack(pady=5)
        self.idle_progress.set(0)
        
        self.idle_timer_label = ctk.CTkLabel(idle_tab, text="", text_color="gray", font=("Roboto", 16))
        self.idle_timer_label.pack(pady=2)
        
        btn_frame = ctk.CTkFrame(idle_tab, fg_color="transparent")
        btn_frame.pack(pady=10)
        
        self.idle_start_btn = ctk.CTkButton(
            btn_frame, text="▶ Начать мониторинг (10 мин)", command=self.run_idle_test,
            height=48, width=280, font=("Roboto", 15, "bold")
        )
        self.idle_start_btn.pack(side="left", padx=8)
        
        self.idle_cancel_btn = ctk.CTkButton(
            btn_frame, text="⏹ Остановить", command=self._cancel_idle,
            height=48, width=150, fg_color="#E53935", hover_color="#C62828",
            state="disabled", font=("Roboto", 14)
        )
        self.idle_cancel_btn.pack(side="left", padx=8)
        
        # ══════════════════════════════════════════
        # ── Analytics tab ──
        # ══════════════════════════════════════════
        self.analytics = AnalyticsUI(analytics_tab)
        self.analytics.pack(fill="both", expand=True)

    # ── Thread-safe UI helper ─────────────────────────────────────────────

    def _ui(self, fn, delay: int = 0):
        """Schedule ``fn`` on the Tk main thread, guarding against teardown.

        Background worker threads must never touch widgets directly. This routes
        the update through ``after()`` and skips it if the frame is being (or has
        been) destroyed, preventing ``TclError: invalid command name``.
        """
        if self._destroyed:
            return

        def _safe():
            if self._destroyed:
                return
            try:
                if self.winfo_exists():
                    fn()
            except Exception:
                pass

        try:
            self.after(delay, _safe)
        except Exception:
            pass

    # ── Mode change handlers ──────────────────────────────────────────────

    def _on_load_mode_changed(self, value: str):
        """Updates UI when load mode is switched."""
        if value == "Бенчмарк FFXV":
            self.start_btn.configure(text="▶ Run Benchmark")
            self.load_mode_desc.configure(text="Запуск FFXV → автоостановка после завершения бенчмарка.")
            self.load_cancel_btn.configure(state="disabled")
            self.load_timer_label.configure(text="")
        else:
            self.start_btn.configure(text="▶ Начать запись")
            self.load_mode_desc.configure(
                text="Записывает телеметрию оборудования без привязки к бенчмарку.\n"
                     "Запустите любую игру и остановите запись когда закончите."
            )
            self.load_timer_label.configure(text="")

    def _on_idle_mode_changed(self, value: str):
        """Updates UI when idle duration mode is switched."""
        if value == "10 мин":
            self.idle_start_btn.configure(text="▶ Начать мониторинг (10 мин)")
            self.idle_progress.pack(pady=5)  # Show progress bar
        else:
            self.idle_start_btn.configure(text="▶ Начать мониторинг (до остановки)")
            self.idle_progress.pack_forget()  # Hide progress bar in indefinite mode

    # ── Benchmark (Load) ──────────────────────────────────────────────────

    def run_benchmark(self):
        if not is_admin():
            self.status_label.configure(text="Требуются права Администратора! Перезапускаю...", text_color="red")
            self.after(1000, run_as_admin)
            return
            
        self.start_btn.configure(state="disabled")
        self.load_mode_selector.configure(state="disabled")
        
        mode = self.load_mode_var.get()
        if mode == "Бенчмарк FFXV":
            self.status_label.configure(text="Status: Running Benchmark...", text_color="blue")
            threading.Thread(target=self._benchmark_thread, daemon=True).start()
        else:
            # Free recording mode
            self._load_cancel = False
            self.load_cancel_btn.configure(state="normal")
            self.status_label.configure(text="Status: Свободная запись...", text_color="blue")
            threading.Thread(target=self._free_record_thread, daemon=True).start()
        
    def _benchmark_thread(self):
        import logging
        logger = logging.getLogger(__name__)
        try:
            run_id = f"run_{uuid.uuid4().hex[:6]}"
            
            self.orchestrator.start_service()

            def set_status(text, color="gray"):
                self._ui(lambda: self.status_label.configure(text=text, text_color=color))

            # Phase 1: Idle
            self.orchestrator.start_idle_monitoring(run_id)
            import time
            time.sleep(5)
            
            # Phase 2: Load
            set_status("Status: Running Load (FFXV)...", "blue")
            pm_path = os.path.join(get_tools_dir(), "PresentMon-2.4.1-x64.exe")
            if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
                # FFXV benchmark ships next to the .exe, not inside the bundle.
                ffxv_path = os.path.join(os.path.dirname(sys.executable), "tools", "SquareEnix", "FINAL FANTASY XV BENCHMARK", "ffxv.exe")
            else:
                ffxv_path = os.path.join(get_tools_dir(), "SquareEnix", "FINAL FANTASY XV BENCHMARK", "ffxv.exe")

            self.orchestrator.start_load_monitoring(run_id, pm_path, ffxv_path)
            
            # Phase 3: Stop
            self.orchestrator.stop_monitoring()
            set_status("Status: Parsing Results...", "blue")
            
            # Parse results
            results = {"fps_avg": 0, "fps_1_low": 0}
            if hasattr(self.orchestrator, 'pm_csv_path'):
                results = BenchmarkParser.parse_presentmon_csv(self.orchestrator.pm_csv_path)
                
            from .db import save_summary, save_frametimes
            save_summary(run_id, "FFXV", results['fps_avg'], results['fps_1_low'], 0.0, 0.0)
            
            if hasattr(self.orchestrator, 'pm_csv_path'):
                save_frametimes(run_id, self.orchestrator.pm_csv_path)
            
            res_text = f"Status: Completed\nAvg FPS: {results['fps_avg']} | 1% Low: {results['fps_1_low']}"
            if results['fps_avg'] == 0.0:
                res_text += "\n(Нет данных! Запустите программу в Боевом Режиме - требуются права Админа для PresentMon)"
                
            set_status(res_text, "green")
            self._ui(lambda: self.start_btn.configure(state="normal"))
            self._ui(lambda: self.load_mode_selector.configure(state="normal"))
            
            # Auto-refresh analytics
            self._ui(self.analytics.refresh_runs, delay=500)
        except Exception as e:
            logger.error(f"Exception in _benchmark_thread: {e}", exc_info=True)
            self._ui(lambda: self.status_label.configure(text=f"Критическая Ошибка: {e}", text_color="red"))
            self._ui(lambda: self.start_btn.configure(state="normal"))
            self._ui(lambda: self.load_mode_selector.configure(state="normal"))

    def _cancel_load(self):
        """Cancels free recording."""
        self._load_cancel = True

    def _free_record_thread(self):
        """Free recording mode — records HW telemetry until manually stopped."""
        import logging
        import time
        logger = logging.getLogger(__name__)
        
        try:
            run_id = f"free_{uuid.uuid4().hex[:6]}"
            
            self.orchestrator.start_service()
            self.orchestrator.send_command(f"START_LOAD {run_id}")
            
            # Start PresentMon without binding to a specific process
            pm_path = os.path.join(get_tools_dir(), "PresentMon-2.4.1-x64.exe")

            csv_path = os.path.join(os.path.dirname(self.orchestrator.db_path), f"pm_{run_id}.csv")
            self.orchestrator.pm_csv_path = csv_path
            
            try:
                import subprocess
                self.orchestrator.pm_proc = subprocess.Popen([
                    pm_path,
                    "--output_file", csv_path,
                    "--stop_existing_session",
                    "--no_console_stats",
                    "--v1_metrics"
                ], creationflags=subprocess.CREATE_NO_WINDOW)
                logger.info("PresentMon started (free recording, no process filter).")
            except Exception as e:
                logger.error(f"Failed to start PresentMon: {e}")
            
            start_time = time.time()
            
            while not self._load_cancel:
                elapsed = time.time() - start_time
                mins = int(elapsed) // 60
                secs = int(elapsed) % 60
                
                self._ui(lambda m=mins, s=secs: self.load_timer_label.configure(
                    text=f"⏱ Запись: {m:02d}:{s:02d}"
                ))
                time.sleep(1)
            
            # Stop everything
            self.orchestrator.stop_monitoring()
            
            actual_duration = int(time.time() - start_time)
            
            def set_status(text, color):
                self._ui(lambda: self.status_label.configure(text=text, text_color=color))
            
            set_status("Status: Parsing Results...", "blue")
            
            # Parse PresentMon CSV if available
            results = {"fps_avg": 0, "fps_1_low": 0}
            if os.path.exists(csv_path):
                try:
                    results = BenchmarkParser.parse_presentmon_csv(csv_path)
                except Exception as e:
                    logger.warning(f"Failed to parse PresentMon CSV: {e}")
            
            from .db import save_summary, save_frametimes
            save_summary(run_id, f"FreeRecord ({actual_duration}s)", results['fps_avg'], results['fps_1_low'], 0.0, 0.0)
            
            if os.path.exists(csv_path):
                save_frametimes(run_id, csv_path)
            
            res_text = f"Status: Запись завершена ({actual_duration} сек)"
            if results['fps_avg'] > 0:
                res_text += f"\nAvg FPS: {results['fps_avg']} | 1% Low: {results['fps_1_low']}"
            
            set_status(res_text, "green")
            self._ui(lambda: self.load_timer_label.configure(text="Готово!"))
            self._ui(lambda: self.start_btn.configure(state="normal"))
            self._ui(lambda: self.load_cancel_btn.configure(state="disabled"))
            self._ui(lambda: self.load_mode_selector.configure(state="normal"))
            
            # Auto-refresh analytics
            self._ui(self.analytics.refresh_runs, delay=500)
            
        except Exception as e:
            logger.error(f"Exception in _free_record_thread: {e}", exc_info=True)
            self._ui(lambda: self.status_label.configure(text=f"Ошибка: {e}", text_color="red"))
            self._ui(lambda: self.start_btn.configure(state="normal"))
            self._ui(lambda: self.load_cancel_btn.configure(state="disabled"))
            self._ui(lambda: self.load_mode_selector.configure(state="normal"))

    # ── Idle (Passive) Test ───────────────────────────────────────────────

    def run_idle_test(self):
        if not is_admin():
            self.idle_status.configure(text="Требуются права Администратора! Перезапускаю...", text_color="red")
            self.after(1000, run_as_admin)
            return
        
        self._idle_cancel = False
        self.idle_start_btn.configure(state="disabled")
        self.idle_cancel_btn.configure(state="normal")
        self.idle_mode_selector.configure(state="disabled")
        self.idle_status.configure(text="Status: Мониторинг покоя...", text_color="blue")
        self.idle_progress.set(0)

        # Read Tk variable on the main thread, then hand the value to the worker.
        mode = self.idle_mode_var.get()
        threading.Thread(target=self._idle_test_thread, args=(mode,), daemon=True).start()

    def _cancel_idle(self):
        self._idle_cancel = True

    def _idle_test_thread(self, mode: str):
        import logging
        import time
        logger = logging.getLogger(__name__)

        is_indefinite = (mode == "Бессрочно")
        DURATION = None if is_indefinite else 600  # 10 minutes or indefinite
        
        try:
            run_id = f"idle_{uuid.uuid4().hex[:6]}"
            
            self.orchestrator.start_service()
            self.orchestrator.start_idle_test_monitoring(run_id)
            
            start_time = time.time()
            
            while True:
                elapsed = time.time() - start_time
                
                if is_indefinite:
                    # Count UP — show elapsed time
                    mins = int(elapsed) // 60
                    secs = int(elapsed) % 60
                    self._ui(lambda m=mins, s=secs: self.idle_timer_label.configure(
                        text=f"⏱ Прошло: {m:02d}:{s:02d}"
                    ))
                else:
                    # Count DOWN — show remaining time + progress bar
                    remaining = max(0, DURATION - elapsed)
                    progress = min(1.0, elapsed / DURATION)
                    mins = int(remaining) // 60
                    secs = int(remaining) % 60
                    
                    self._ui(lambda p=progress: self.idle_progress.set(p))
                    self._ui(lambda m=mins, s=secs: self.idle_timer_label.configure(
                        text=f"Осталось: {m:02d}:{s:02d}"
                    ))
                
                # Check stop conditions
                if self._idle_cancel:
                    break
                if not is_indefinite and elapsed >= DURATION:
                    break
                
                time.sleep(1)
            
            # Stop monitoring
            self.orchestrator.stop_monitoring()
            
            actual_duration = int(time.time() - start_time)
            
            if self._idle_cancel:
                status_text = f"Status: Остановлено вручную ({actual_duration} сек)"
                color = "orange"
            else:
                status_text = f"Status: Завершено! ({actual_duration} сек)"
                color = "green"
            
            # Save idle summary to DB
            from .db import save_idle_summary
            save_idle_summary(run_id, actual_duration)
            
            self._ui(lambda: self.idle_status.configure(text=status_text, text_color=color))
            self._ui(lambda: self.idle_progress.set(1.0))
            self._ui(lambda: self.idle_timer_label.configure(text="Готово!"))
            self._ui(lambda: self.idle_start_btn.configure(state="normal"))
            self._ui(lambda: self.idle_cancel_btn.configure(state="disabled"))
            self._ui(lambda: self.idle_mode_selector.configure(state="normal"))
            
            # Auto-refresh analytics
            self._ui(self.analytics.refresh_runs, delay=500)
            
        except Exception as e:
            logger.error(f"Exception in _idle_test_thread: {e}", exc_info=True)
            self._ui(lambda: self.idle_status.configure(text=f"Ошибка: {e}", text_color="red"))
            self._ui(lambda: self.idle_start_btn.configure(state="normal"))
            self._ui(lambda: self.idle_cancel_btn.configure(state="disabled"))
            self._ui(lambda: self.idle_mode_selector.configure(state="normal"))

    # ── Cleanup ───────────────────────────────────────────────────────────

    def destroy(self):
        self._destroyed = True  # Block any queued UI callbacks before teardown
        self._idle_cancel = True
        self._load_cancel = True
        self.orchestrator.shutdown()
        super().destroy()
