"""
Главное окно Ally X Optimizer.

Графический интерфейс на CustomTkinter:
- Выбор пресета (Radio Buttons).
- Ручная настройка (вкладки с чекбоксами).
- Кнопка запуска очистки + прогресс-бар + лог.
"""

from __future__ import annotations

import json
import os
import threading
import webbrowser
from typing import Any

import customtkinter as ctk

import sys
from pathlib import Path
import logging

# Configure root logger
if getattr(sys, 'frozen', False):
    exe_dir = os.path.dirname(sys.executable)
else:
    exe_dir = os.path.dirname(os.path.abspath(__file__))
log_file_path = os.path.join(exe_dir, "ally_optimizer.log")
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler(log_file_path, encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)

# Add src directory to PYTHONPATH when run directly
src_dir = Path(__file__).resolve().parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from ally_optimizer.cleaner import (
    apply_tweak,
    create_restore_point,
    is_admin,
    remove_app,
    run_as_admin,
    revert_tweak,
)
from ally_optimizer.scanner import scan_uwp_apps, scan_winget_apps, scan_tweaks
from ally_optimizer.config import (
    ALL_APPS,
    ALL_PROFILES,
    ALL_TWEAKS,
    DEFAULT_TWEAKS,
    SYSTEM_PROGRAMS,
    UWP_APPS,
    AppEntry,
    TweakCategory,
)
from ally_optimizer.gamepad import GamepadPoller
from ally_optimizer.xy_focus import XYFocusManager

try:
    from ally_optimizer.modules.testing_module import TestingModuleUI
    TESTING_MODULE_AVAILABLE = True
except ImportError:
    TESTING_MODULE_AVAILABLE = False


# ---------------------------------------------------------------------------
#  Цветовая палитра (стилистика ROG)
# ---------------------------------------------------------------------------

_COLORS = {
    "bg_dark": "#0D0D0D",
    "bg_card": "#1A1A1A",
    "bg_card_hover": "#242424",
    "accent": "#FF0032",       # ROG Red
    "accent_hover": "#CC0029",
    "accent_dim": "#4D000F",
    "text_primary": "#FFFFFF",
    "text_secondary": "#A0A0A0",
    "text_muted": "#666666",
    "success": "#00C853",
    "warning": "#FFB300",
    "danger": "#FF1744",
    "border": "#333333",
}


# ---------------------------------------------------------------------------
#  Класс приложения
# ---------------------------------------------------------------------------

class AllyOptimizerApp(ctk.CTk):
    """Главное окно Ally X Optimizer."""

    # Размер окна (оптимизировано под 1920x1080 @ 150% → ~1280x720 логических)
    WINDOW_WIDTH = 1000
    WINDOW_HEIGHT = 700

    def __init__(self) -> None:
        super().__init__()

        # --- Настройка окна ---
        self.title("Ally X Optimizer")
        self.geometry(f"{self.WINDOW_WIDTH}x{self.WINDOW_HEIGHT}")
        self.minsize(800, 600)

        # Тёмная тема
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        self.configure(fg_color=_COLORS["bg_dark"])

        # --- Переменные состояния ---
        self._profile_vars: dict[str, ctk.BooleanVar] = {
            p.name: ctk.BooleanVar(value=False) for p in ALL_PROFILES
        }
        self._manual_mode_var = ctk.BooleanVar(value=False)

        self._restore_point_var = ctk.BooleanVar(value=True)
        self._dry_run_var = ctk.BooleanVar(value=True)  # По умолчанию безопасный режим

        # Словари для хранения чекбоксов: ключ → (BooleanVar, CTkCheckBox)
        self._app_checkboxes: dict[str, tuple[ctk.BooleanVar, ctk.CTkCheckBox]] = {}
        self._tweak_checkboxes: dict[str, tuple[ctk.BooleanVar, ctk.CTkCheckBox]] = {}

        # Флаг выполнения очистки (для блокировки кнопки)
        self._is_cleaning = False
        self._loading = False  # True во время загрузки настроек
        self._log_visible = True  # Состояние видимости лога
        self._initial_state: dict[str, dict[str, bool]] = {"apps": {}, "tweaks": {}}
        self._scan_completed = False

        # --- XY Focus Manager (пространственная навигация) ---
        self._focus_mgr = XYFocusManager(self)

        # --- Сборка интерфейса ---
        self._build_ui()

        self._focus_mgr.set_panels([
            lambda: getattr(self, "_sidebar", None),
            self._active_tab_frame,
        ])

        # Применяем начальное состояние
        self._on_manual_mode_changed()

        # Загрузка сохранённых настроек (перезаписывает дефолты)
        self._load_settings()

        self._setup_keyboard_navigation()
        self._start_scan()

        # --- Start the background gamepad poller ---
        # A single poller for the whole app. Dialogs no longer spawn their own
        # pollers (that caused a race over the global XInput event queue); they
        # push their handlers onto a stack — see push/pop_gamepad_handler.
        self._gp_handler_stack: list[dict] = []
        self._gamepad = GamepadPoller(
            button_callback=lambda btn: self.after(0, self._handle_gamepad_button, btn),
            stick_callback=lambda act: self.after(0, self._handle_gamepad_stick, act),
            right_stick_callback=lambda rx, ry: self.after(0, self._handle_gamepad_right_stick, rx, ry),
        )
        self._gamepad.start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # -----------------------------------------------------------------------
    #  Построение интерфейса
    # -----------------------------------------------------------------------

    def _build_ui(self) -> None:
        """Собирает все элементы интерфейса."""

        # Главный контейнер с двумя колонками
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # --- Заголовок ---
        self._build_header()

        # --- Левая панель (пресеты) ---
        self._build_sidebar()

        # --- Центральная панель (вкладки с чекбоксами) ---
        self._build_main_panel()

        # --- Нижняя панель (кнопки, лог) ---
        self._build_bottom_panel()

        # --- Строка подсказок геймпада ---
        gamepad_bar = ctk.CTkFrame(self, fg_color=_COLORS["bg_dark"], height=32)
        gamepad_bar.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 5))
        gamepad_bar.grid_propagate(False)
        ctk.CTkLabel(
            gamepad_bar,
            text="🎮 [D-Pad / Стик] Навигация  |  [A] Войти / Выбрать  |  [B] Выйти / Назад  |  [LB / RB] Вкладки  |  [X] Все  |  [Y] Снять",
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_muted"],
        ).pack(side="left", padx=10)

    def _build_header(self) -> None:
        """Заголовок приложения."""
        header_frame = ctk.CTkFrame(self, fg_color=_COLORS["bg_card"], height=64)
        header_frame.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 5))
        header_frame.grid_propagate(False)

        title_label = ctk.CTkLabel(
            header_frame,
            text="⚡ ALLY X OPTIMIZER",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=_COLORS["accent"],
        )
        title_label.pack(side="left", padx=20, pady=10)

        subtitle = ctk.CTkLabel(
            header_frame,
            text=":)",
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["text_secondary"],
        )
        subtitle.pack(side="left", padx=10, pady=10)

        _btn_style = {
            "fg_color": "transparent",
            "text_color": _COLORS["text_secondary"],
            "width": 100,
            "height": 40,
            "font": ctk.CTkFont(size=14),
        }

        btn_exit = ctk.CTkButton(
            header_frame,
            text="Выход",
            command=self._on_close,
            hover_color=_COLORS["danger"],
            **_btn_style,
        )
        btn_exit.pack(side="right", padx=(5, 15), pady=10)

        btn_about = ctk.CTkButton(
            header_frame,
            text="О программе",
            command=self._show_about_dialog,
            hover_color=_COLORS["bg_card_hover"],
            **_btn_style,
        )
        btn_about.pack(side="right", padx=5, pady=10)

        btn_github = ctk.CTkButton(
            header_frame,
            text="GitHub",
            command=lambda: webbrowser.open("https://github.com/and8928/ally-x-optimizer"),
            hover_color=_COLORS["bg_card_hover"],
            **_btn_style,
        )
        btn_github.pack(side="right", padx=5, pady=10)

        # Индикатор режима
        mode_text = "🛡️ Безопасный режим (Dry Run)" if self._dry_run_var.get() else "⚠️ Боевой режим"
        self._mode_label = ctk.CTkLabel(
            header_frame,
            text=mode_text,
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["warning"],
        )
        self._mode_label.pack(side="right", padx=20, pady=10)

    def _build_sidebar(self) -> None:
        """Левая панель с выбором профилей сохранения."""
        sidebar = ctk.CTkScrollableFrame(
            self,
            width=250,
            fg_color=_COLORS["bg_card"],
            border_color=_COLORS["border"],
            border_width=1,
            scrollbar_button_color=_COLORS["border"],
            scrollbar_button_hover_color=_COLORS["accent_dim"],
        )
        sidebar.grid(row=1, column=0, sticky="ns", padx=(10, 5), pady=5)
        self._sidebar = sidebar

        # --- Заголовок секции ---
        ctk.CTkLabel(
            sidebar,
            text="ИСКЛЮЧЕНИЯ (ОСТАВИТЬ)",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=_COLORS["text_primary"],
        ).pack(padx=15, pady=(15, 10), anchor="w")

        # --- Свитчи для профилей ---
        for profile in ALL_PROFILES:
            switch = ctk.CTkSwitch(
                sidebar,
                text=profile.name,
                variable=self._profile_vars[profile.name],
                command=self._on_profiles_changed,
                font=ctk.CTkFont(size=14, weight="bold"),
                switch_width=48,
                switch_height=26,
                text_color=_COLORS["text_primary"],
                progress_color=_COLORS["success"],
            )
            switch.pack(padx=20, pady=(12, 0), anchor="w")

            ctk.CTkLabel(
                sidebar,
                text=profile.description,
                font=ctk.CTkFont(size=12),
                text_color=_COLORS["text_muted"],
                wraplength=200,
                justify="left",
            ).pack(padx=35, pady=(0, 10), anchor="w")

        # --- Разделитель ---
        separator = ctk.CTkFrame(sidebar, height=1, fg_color=_COLORS["border"])
        separator.pack(fill="x", padx=15, pady=5)

        # --- Ручная настройка ---
        manual_switch = ctk.CTkSwitch(
            sidebar,
            text="🔧 Ручная настройка",
            variable=self._manual_mode_var,
            command=self._on_manual_mode_changed,
            font=ctk.CTkFont(size=14, weight="bold"),
            switch_width=48,
            switch_height=26,
            text_color=_COLORS["accent"],
            progress_color=_COLORS["accent"],
        )
        manual_switch.pack(padx=20, pady=(10, 0), anchor="w")

        ctk.CTkLabel(
            sidebar,
            text="Разблокировать вкладки справа для ручного снятия галочек.",
            font=ctk.CTkFont(size=12),
            text_color=_COLORS["text_muted"],
            wraplength=200,
            justify="left",
        ).pack(padx=35, pady=(0, 10), anchor="w")

        # --- Кнопки управления ---
        btn_frame_bottom = ctk.CTkFrame(sidebar, fg_color="transparent")
        btn_frame_bottom.pack(fill="x", padx=20, pady=(15, 10))

        btn_refresh = ctk.CTkButton(
            btn_frame_bottom,
            text="🔄 Обновить",
            command=self._start_scan,
            font=ctk.CTkFont(size=14),
            fg_color=_COLORS["accent_dim"],
            hover_color=_COLORS["accent"],
            text_color=_COLORS["text_primary"],
            height=44,
        )
        btn_refresh.pack(side="left", fill="x", expand=True, padx=(0, 5))

        btn_reset = ctk.CTkButton(
            btn_frame_bottom,
            text="Сбросить",
            command=self._reset_to_defaults,
            font=ctk.CTkFont(size=14),
            fg_color=_COLORS["bg_dark"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_muted"],
            height=44,
        )
        btn_reset.pack(side="right", fill="x", expand=True, padx=(5, 0))

    def _build_main_panel(self) -> None:
        """Центральная панель с вкладками для ручной настройки."""
        main_frame = ctk.CTkFrame(self, fg_color="transparent")
        main_frame.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=5)
        main_frame.grid_rowconfigure(0, weight=1)
        main_frame.grid_columnconfigure(0, weight=1)

        # --- Tabview ---
        self._tabview = ctk.CTkTabview(
            main_frame,
            fg_color=_COLORS["bg_card"],
            segmented_button_fg_color=_COLORS["bg_dark"],
            segmented_button_selected_color=_COLORS["accent"],
            segmented_button_selected_hover_color=_COLORS["accent_hover"],
            segmented_button_unselected_color=_COLORS["bg_card"],
            segmented_button_unselected_hover_color=_COLORS["bg_card_hover"],
        )
        self._tabview.grid(row=0, column=0, sticky="nsew")

        # Названия вкладок с подсказками геймпада
        self._tab_names = [
            "[LB]  📦 UWP Приложения",
            "💻 Программы",
            "⚙️ Система и Edge",
            "🚀 Ryzen Z2 Extreme  [RB]",
        ]
        
        if TESTING_MODULE_AVAILABLE:
            self._tab_names.append("📊 A/B Тестирование")

        # --- Вкладка 1: UWP Приложения ---
        tab_uwp = self._tabview.add(self._tab_names[0])
        self._uwp_count_label = self._build_tab_control_bar(
            tab_uwp, "uwp", "Выбрано UWP"
        )
        self._populate_app_tab(tab_uwp, UWP_APPS)

        # --- Вкладка 2: Системные программы ---
        tab_sys = self._tabview.add(self._tab_names[1])
        self._sys_count_label = self._build_tab_control_bar(
            tab_sys, "programs", "Выбрано программ"
        )
        self._populate_app_tab(tab_sys, SYSTEM_PROGRAMS)

        # --- Вкладка 3: Твики ОС ---
        tab_tweaks = self._tabview.add(self._tab_names[2])
        self._tweak_count_label = self._build_tab_control_bar(
            tab_tweaks, "tweaks", "Выбрано твиков"
        )
        self._populate_tweak_tab(tab_tweaks, [TweakCategory.EDGE, TweakCategory.WIDGETS, TweakCategory.TELEMETRY])

        # --- Вкладка 4: Ryzen Z2 Extreme ---
        tab_z2 = self._tabview.add(self._tab_names[3])
        self._z2_count_label = self._build_tab_control_bar(
            tab_z2, "z2_tweaks", "Выбрано твиков Z2"
        )
        self._populate_tweak_tab(tab_z2, [TweakCategory.RYZEN_Z2_EXTREME])
        self._build_z2_control_panel(tab_z2)

        # --- Вкладка 5: Тестирование (Fat build) ---
        if TESTING_MODULE_AVAILABLE:
            tab_testing = self._tabview.add(self._tab_names[4])
            self._testing_ui = TestingModuleUI(tab_testing)
            self._testing_ui.pack(fill="both", expand=True, padx=5, pady=5)

    def _build_tab_control_bar(
        self,
        parent: ctk.CTkFrame,
        tab_key: str,
        label_prefix: str,
    ) -> ctk.CTkLabel:
        """Создаёт панель управления вверху вкладки со счётчиком и кнопками."""
        control_frame = ctk.CTkFrame(parent, fg_color=_COLORS["bg_dark"], height=44)
        control_frame.pack(fill="x", padx=5, pady=(5, 0))
        control_frame.pack_propagate(False)

        count_label = ctk.CTkLabel(
            control_frame,
            text=f"{label_prefix}: 0 из 0",
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["text_secondary"],
        )
        count_label.pack(side="left", padx=10)

        btn_deselect = ctk.CTkButton(
            control_frame,
            text="Снять все [Y]",
            command=lambda: self._bulk_select_tab(tab_key, False),
            font=ctk.CTkFont(size=13),
            fg_color="transparent",
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_secondary"],
            width=120,
            height=36,
        )
        btn_deselect.pack(side="right", padx=(0, 10))

        btn_select = ctk.CTkButton(
            control_frame,
            text="Выбрать все [X]",
            command=lambda: self._bulk_select_tab(tab_key, True),
            font=ctk.CTkFont(size=13),
            fg_color="transparent",
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_secondary"],
            width=130,
            height=36,
        )
        btn_select.pack(side="right", padx=0)

        return count_label

    def _populate_app_tab(
        self,
        parent: ctk.CTkFrame,
        apps: dict[str, AppEntry],
    ) -> None:
        """Заполняет вкладку чекбоксами для приложений."""
        # Прокручиваемый фрейм
        scroll = ctk.CTkScrollableFrame(
            parent,
            fg_color="transparent",
            scrollbar_button_color=_COLORS["border"],
            scrollbar_button_hover_color=_COLORS["accent_dim"],
        )
        scroll.pack(fill="both", expand=True, padx=5, pady=5)

        for key, app in apps.items():
            row_frame = ctk.CTkFrame(scroll, fg_color="transparent")
            row_frame.pack(fill="x", pady=4)

            var = ctk.BooleanVar(value=False)
            cb = ctk.CTkCheckBox(
                row_frame,
                text=app.display_name,
                variable=var,
                command=self._on_checkbox_toggled,
                font=ctk.CTkFont(size=14),
                text_color=_COLORS["text_primary"],
                fg_color=_COLORS["accent"],
                hover_color=_COLORS["accent_hover"],
                border_color=_COLORS["border"],
                checkbox_width=28,
                checkbox_height=28,
            )
            cb.pack(side="left", padx=12, pady=5)

            if app.description:
                desc_label = ctk.CTkLabel(
                    row_frame,
                    text=app.description,
                    font=ctk.CTkFont(size=12),
                    text_color=_COLORS["text_muted"],
                )
                desc_label.pack(side="left", padx=(5, 10), pady=5)

            self._app_checkboxes[key] = (var, cb)

    def _populate_tweak_tab(self, parent: ctk.CTkFrame, allowed_categories: list[TweakCategory]) -> None:
        """Заполняет вкладку твиков."""
        scroll = ctk.CTkScrollableFrame(
            parent,
            fg_color="transparent",
            scrollbar_button_color=_COLORS["border"],
            scrollbar_button_hover_color=_COLORS["accent_dim"],
        )
        scroll.pack(fill="both", expand=True, padx=5, pady=5)

        for tweak_id, tweak in ALL_TWEAKS.items():
            if tweak.category not in allowed_categories:
                continue
            row_frame = ctk.CTkFrame(scroll, fg_color="transparent")
            row_frame.pack(fill="x", pady=4)

            var = ctk.BooleanVar(value=False)

            text_color = _COLORS["danger"] if tweak.is_dangerous else _COLORS["text_primary"]
            cb = ctk.CTkCheckBox(
                row_frame,
                text=tweak.display_name,
                variable=var,
                command=self._on_checkbox_toggled,
                font=ctk.CTkFont(size=14),
                text_color=text_color,
                fg_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["accent"],
                hover_color=_COLORS["accent_hover"],
                border_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["border"],
                checkbox_width=28,
                checkbox_height=28,
            )
            cb.pack(side="left", padx=12, pady=5)

            prefix = "⚠️ " if tweak.is_dangerous else ""
            desc_label = ctk.CTkLabel(
                row_frame,
                text=f"{prefix}{tweak.description}",
                font=ctk.CTkFont(size=12),
                text_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["text_muted"],
            )
            desc_label.pack(side="left", padx=(5, 10), pady=5)

            self._tweak_checkboxes[tweak_id] = (var, cb)

    def _on_checkbox_toggled(self) -> None:
        """Обработчик ручного клика по любому чекбоксу — сохраняет и обновляет счётчики."""
        self._save_settings()
        self._update_counts()

    def _build_z2_control_panel(self, parent: ctk.CTkFrame) -> None:
        panel = ctk.CTkFrame(parent, fg_color="transparent")
        panel.pack(fill="x", padx=10, pady=(5, 10))
        
        btn_apply = ctk.CTkButton(
            panel,
            text="Применить Z2 Оптимизации",
            command=self._on_apply_z2,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=_COLORS["accent"],
            hover_color=_COLORS["accent_hover"],
            height=40,
        )
        btn_apply.pack(side="left", expand=True, fill="x", padx=(0, 5))

        btn_revert = ctk.CTkButton(
            panel,
            text="Отменить Z2 Оптимизации",
            command=self._on_revert_z2,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=_COLORS["bg_card_hover"],
            hover_color=_COLORS["border"],
            text_color=_COLORS["text_primary"],
            height=40,
        )
        btn_revert.pack(side="left", expand=True, fill="x", padx=(5, 0))

    def _on_apply_z2(self) -> None:
        self._run_z2_task("apply")

    def _on_revert_z2(self) -> None:
        self._run_z2_task("revert")

    def _run_z2_task(self, action: str) -> None:
        if self._is_cleaning:
            return
            
        dry_run = self._dry_run_var.get()
        if not dry_run and not is_admin():
            self._write_log("⚠️  Требуются права администратора. Перезапуск...")
            self._save_settings()
            run_as_admin()
            return
        
        selected = [
            tid for tid, (var, _) in self._tweak_checkboxes.items()
            if var.get() and ALL_TWEAKS[tid].category == TweakCategory.RYZEN_Z2_EXTREME
        ]
        if not selected:
            self._write_log("ℹ️  Нет выбранных твиков Z2.")
            return
            
        self._is_cleaning = True
        self._start_button.configure(state="disabled")
        self._progress.set(0)
        if not self._log_visible:
            self._toggle_log()
            
        def worker() -> None:
            self._write_log(f"\n{'='*50}")
            self._write_log(f"  Начинаем {'применение' if action == 'apply' else 'откат'} Z2 твиков...")
            self._write_log(f"{'='*50}\n")
            
            total = len(selected)
            for i, tid in enumerate(selected):
                if action == "apply":
                    apply_tweak(tid, log=self._write_log, dry_run=dry_run)
                else:
                    revert_tweak(tid, log=self._write_log, dry_run=dry_run)
                self.after(0, self._update_progress, (i+1)/total)
                
            self._write_log(f"\n{'='*50}")
            self._write_log("✅ Завершено.")
            self._write_log(f"{'='*50}\n")
            
            self.after(0, lambda: self._start_button.configure(state="normal", text="🚀  НАЧАТЬ ОПТИМИЗАЦИЮ"))
            self.after(0, lambda: setattr(self, "_is_cleaning", False))
            
        threading.Thread(target=worker, daemon=True).start()

    def _update_counts(self) -> None:
        """Подсчитывает и обновляет метки выбранных элементов на вкладках."""
        uwp_total = len(UWP_APPS)
        uwp_checked = sum(1 for key in UWP_APPS if self._app_checkboxes[key][0].get())
        self._uwp_count_label.configure(text=f"Выбрано UWP: {uwp_checked} из {uwp_total}")

        sys_total = len(SYSTEM_PROGRAMS)
        sys_checked = sum(1 for key in SYSTEM_PROGRAMS if self._app_checkboxes[key][0].get())
        self._sys_count_label.configure(text=f"Выбрано программ: {sys_checked} из {sys_total}")

        tweak_total = sum(1 for t in ALL_TWEAKS.values() if t.category != TweakCategory.RYZEN_Z2_EXTREME)
        tweak_checked = sum(1 for tid, (var, _) in self._tweak_checkboxes.items() if var.get() and ALL_TWEAKS[tid].category != TweakCategory.RYZEN_Z2_EXTREME)
        self._tweak_count_label.configure(text=f"Выбрано твиков: {tweak_checked} из {tweak_total}")

        z2_total = sum(1 for t in ALL_TWEAKS.values() if t.category == TweakCategory.RYZEN_Z2_EXTREME)
        z2_checked = sum(1 for tid, (var, _) in self._tweak_checkboxes.items() if var.get() and ALL_TWEAKS[tid].category == TweakCategory.RYZEN_Z2_EXTREME)
        if hasattr(self, "_z2_count_label"):
            self._z2_count_label.configure(text=f"Выбрано твиков Z2: {z2_checked} из {z2_total}")

    def _bulk_select_tab(self, tab_key: str, state: bool) -> None:
        """Устанавливает значение state для всех чекбоксов на указанной вкладке."""
        if not self._manual_mode_var.get():
            return

        if tab_key == "uwp":
            for key in UWP_APPS:
                self._app_checkboxes[key][0].set(state)
        elif tab_key == "programs":
            for key in SYSTEM_PROGRAMS:
                self._app_checkboxes[key][0].set(state)
        elif tab_key == "tweaks":
            for key in ALL_TWEAKS:
                if ALL_TWEAKS[key].category != TweakCategory.RYZEN_Z2_EXTREME:
                    self._tweak_checkboxes[key][0].set(state)
        elif tab_key == "z2_tweaks":
            for key in ALL_TWEAKS:
                if ALL_TWEAKS[key].category == TweakCategory.RYZEN_Z2_EXTREME:
                    self._tweak_checkboxes[key][0].set(state)

        self._save_settings()
        self._update_counts()

    def _build_bottom_panel(self) -> None:
        """Нижняя панель: кнопка запуска + лог + прогресс-бар."""
        self._bottom_panel = ctk.CTkFrame(self, fg_color=_COLORS["bg_card"], height=240)
        self._bottom_panel.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(5, 10))
        self._bottom_panel.grid_propagate(False)
        self._bottom_panel.grid_columnconfigure(0, weight=1)

        # --- Кнопка запуска ---
        btn_frame = ctk.CTkFrame(self._bottom_panel, fg_color="transparent")
        btn_frame.grid(row=0, column=0, sticky="ew", padx=15, pady=(10, 5))

        self._start_button = ctk.CTkButton(
            btn_frame,
            text="🚀  ПРИМЕНИТЬ ИЗМЕНЕНИЯ",
            font=ctk.CTkFont(size=16, weight="bold"),
            height=48,
            fg_color=_COLORS["accent"],
            hover_color=_COLORS["accent_hover"],
            text_color=_COLORS["text_primary"],
            command=self._on_start_cleaning,
        )
        self._start_button.pack(side="left", padx=(0, 10))

        # Прогресс-бар
        self._progress = ctk.CTkProgressBar(
            btn_frame,
            progress_color=_COLORS["accent"],
            fg_color=_COLORS["bg_dark"],
            height=12,
        )
        self._progress.pack(side="left", fill="x", expand=True, padx=15, pady=5)
        self._progress.set(0)

        # Галочки настроек
        self._dryrun_cb = ctk.CTkCheckBox(
            btn_frame,
            text="Dry Run",
            variable=self._dry_run_var,
            command=self._on_dryrun_changed,
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=_COLORS["warning"],
            fg_color=_COLORS["warning"],
            hover_color=_COLORS["warning"],
            border_color=_COLORS["border"],
            checkbox_width=26,
            checkbox_height=26,
        )
        self._dryrun_cb.pack(side="right", padx=(10, 0))

        self._restore_cb = ctk.CTkCheckBox(
            btn_frame,
            text="Точка восстановления",
            variable=self._restore_point_var,
            command=self._on_restore_cb_clicked,
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["text_primary"],
            fg_color=_COLORS["success"],
            hover_color=_COLORS["success"],
            border_color=_COLORS["border"],
            checkbox_width=26,
            checkbox_height=26,
        )
        self._restore_cb.pack(side="right", padx=10)

        # Кнопка сворачивания лога
        self._btn_toggle_log = ctk.CTkButton(
            btn_frame,
            text="Скрыть лог",
            command=self._toggle_log,
            width=120,
            height=36,
            fg_color="transparent",
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_secondary"],
            border_color=_COLORS["border"],
            border_width=1,
            font=ctk.CTkFont(size=13),
        )
        self._btn_toggle_log.pack(side="right", padx=10)

        # --- Лог ---
        self._log_textbox = ctk.CTkTextbox(
            self._bottom_panel,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=_COLORS["bg_dark"],
            text_color=_COLORS["text_secondary"],
            border_color=_COLORS["border"],
            border_width=1,
            state="disabled",
            wrap="word",
        )
        self._log_textbox.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self._bottom_panel.grid_rowconfigure(1, weight=1)

        # Сворачиваем лог по умолчанию (для экономии места)
        self._toggle_log()

    def _toggle_log(self) -> None:
        if self._log_visible:
            self._log_textbox.grid_remove()
            self._bottom_panel.configure(height=72)
            self._btn_toggle_log.configure(text="Показать лог")
            self._log_visible = False
        else:
            self._log_textbox.grid()
            self._bottom_panel.configure(height=240)
            self._btn_toggle_log.configure(text="Скрыть лог")
            self._log_visible = True

    # -----------------------------------------------------------------------
    #  Сохранение / загрузка настроек (Persistence)
    # -----------------------------------------------------------------------

    def _get_settings_filepath(self) -> str:
        """Возвращает путь к файлу настроек в %APPDATA%."""
        appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
        settings_dir = os.path.join(appdata, "AllyOptimizer")
        os.makedirs(settings_dir, exist_ok=True)
        return os.path.join(settings_dir, "settings.json")

    def _start_scan(self) -> None:
        """Запускает фоновое сканирование состояния системы."""
        self._start_button.configure(state="disabled", text="⏳ Сканирование системы...")
        self._write_log("🔎 Начинаем сканирование системы...")

        def _scan_worker():
            uwp_status = scan_uwp_apps(UWP_APPS)
            winget_status = scan_winget_apps(SYSTEM_PROGRAMS)
            tweak_status = scan_tweaks(ALL_TWEAKS)

            app_status = {**uwp_status, **winget_status}

            def _update_ui():
                self._initial_state["apps"] = app_status
                self._initial_state["tweaks"] = tweak_status
                self._scan_completed = True
                
                # Устанавливаем доступность чекбоксов (disabled для удаленных)
                for key, (_, cb) in self._app_checkboxes.items():
                    is_installed = app_status.get(key, False)
                    if not is_installed:
                        cb.configure(state="disabled")
                    else:
                        cb.configure(state="normal" if self._manual_mode_var.get() else "disabled")
                        
                for tid, (_, cb) in self._tweak_checkboxes.items():
                    cb.configure(state="normal" if self._manual_mode_var.get() else "disabled")
                    
                # Устанавливаем галочки в зависимости от режима,
                # НО при старте мы ВСЕГДА показываем реальное состояние системы.
                # Профили будут применяться только если пользователь их переключит.
                self._revert_ui_to_system_state()
                
                # Применяем профили только если хоть один профиль активен и ручной режим выключен
                if not self._manual_mode_var.get():
                    any_profile_active = any(var.get() for var in self._profile_vars.values())
                    if any_profile_active:
                        self._apply_profiles_logic()
                    
                self._update_counts()
                self._start_button.configure(state="normal", text="🚀  ПРИМЕНИТЬ ИЗМЕНЕНИЯ")
                self._write_log("✅ Сканирование завершено. Состояния актуализированы.")
                
            self.after(0, _update_ui)

        threading.Thread(target=_scan_worker, daemon=True).start()

    def _save_settings(self) -> None:
        """Сохраняет текущую конфигурацию UI в файл настроек."""
        if self._loading:
            return
        try:
            data = {
                "dry_run": self._dry_run_var.get(),
                "restore_point": self._restore_point_var.get(),
                "manual_mode": self._manual_mode_var.get(),
                "profiles": {
                    p.name: self._profile_vars[p.name].get()
                    for p in ALL_PROFILES
                },
                "apps": {
                    key: var.get()
                    for key, (var, _) in self._app_checkboxes.items()
                },
                "tweaks": {
                    tid: var.get()
                    for tid, (var, _) in self._tweak_checkboxes.items()
                },
            }
            filepath = self._get_settings_filepath()
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            print(f"Ошибка сохранения настроек: {exc}")

    def _revert_ui_to_system_state(self) -> None:
        """Сбрасывает галочки в UI на фактическое состояние системы."""
        if not self._scan_completed:
            return
        for key, (var, _) in self._app_checkboxes.items():
            var.set(self._initial_state.get("apps", {}).get(key, False))
        for tid, (var, _) in self._tweak_checkboxes.items():
            var.set(self._initial_state.get("tweaks", {}).get(tid, False))
        self._update_counts()

    def _on_manual_mode_changed(self) -> None:
        """Переключает доступность вкладок для ручного редактирования."""
        if not self._scan_completed:
            return
            
        is_manual = self._manual_mode_var.get()
        state = "normal" if is_manual else "disabled"

        for key, (_, cb) in self._app_checkboxes.items():
            if self._initial_state.get("apps", {}).get(key, False):
                cb.configure(state=state)

        for _, (_, cb) in self._tweak_checkboxes.items():
            cb.configure(state=state)

        if not is_manual:
            self._apply_profiles_logic()
        else:
            self._revert_ui_to_system_state()

        self._save_settings()

    def _load_settings(self) -> None:
        """Loads the saved configuration from file."""
        self._loading = True
        try:
            filepath = self._get_settings_filepath()
            if not os.path.isfile(filepath):
                return
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            if "dry_run" in data:
                self._dry_run_var.set(data["dry_run"])
                self._on_dryrun_changed()
            if "restore_point" in data:
                self._restore_point_var.set(data["restore_point"])
            if "manual_mode" in data:
                self._manual_mode_var.set(data["manual_mode"])

            for name, val in data.get("profiles", {}).items():
                if name in self._profile_vars:
                    self._profile_vars[name].set(val)

            # We no longer load checkboxes from settings — they come from the system scanner.
            # But manual_mode and profiles are loaded.

            self._on_manual_mode_changed()
            self._update_counts()
        except Exception as exc:  # noqa: BLE001
            print(f"Error loading settings: {exc}")
        finally:
            self._loading = False

    def _reset_to_defaults(self) -> None:
        """Сбрасывает все настройки к значениям по умолчанию."""
        self._dry_run_var.set(True)
        self._restore_point_var.set(True)
        self._manual_mode_var.set(False)
        self._on_dryrun_changed()

        for var in self._profile_vars.values():
            var.set(False)

        self._apply_profiles_logic()
        self._on_manual_mode_changed()
        self._save_settings()

    # -----------------------------------------------------------------------
    #  Логика профилей и ручной настройки
    # -----------------------------------------------------------------------

        # Оставлены только правильные реализации методов
        
    def _on_profiles_changed(self) -> None:
        """Обработчик переключения профилей (свитчей)."""
        if not self._scan_completed:
            return
        if not self._manual_mode_var.get():
            any_profile_active = any(var.get() for var in self._profile_vars.values())
            if any_profile_active:
                self._apply_profiles_logic()
            else:
                self._revert_ui_to_system_state()
        self._save_settings()

    def _apply_profiles_logic(self) -> None:
        """Пересчитывает чекбоксы на основе включенных защитных профилей."""
        if not self._scan_completed:
            return
            
        # Сначала сбрасываем к реальному состоянию, чтобы отталкиваться от него
        self._revert_ui_to_system_state()
        
        # Собираем все приложения, которые нужно ОСТАВИТЬ
        protected: set[str] = set()
        for profile in ALL_PROFILES:
            if self._profile_vars[profile.name].get():
                protected.update(profile.protected_apps)

        # 1. Apps: everything NOT in the protected list is marked for removal (unchecked).
        # If an app is already removed, we leave it alone (it is unchecked and disabled).
        # Check actual installed state via _initial_state, not the widget state:
        # in non-manual mode the checkboxes of installed apps are also disabled, so the
        # old check cb.cget("state") != "disabled" silenced every app.
        for key, (var, cb) in self._app_checkboxes.items():
            is_installed = self._initial_state.get("apps", {}).get(key, False)
            # App is installed and not protected by a profile — uncheck it (will be removed)
            if is_installed and key not in protected:
                var.set(False)

        # 2. Твики: профили не должны слепо сбрасывать твики, 
        # но если мы хотим, чтобы они применяли дефолтные твики:
        for tweak_id, (var, cb) in self._tweak_checkboxes.items():
            should_apply = tweak_id in DEFAULT_TWEAKS
            var.set(should_apply)

        self._update_counts()

    def _on_dryrun_changed(self) -> None:
        """Обновляет индикатор режима в заголовке."""
        if self._dry_run_var.get():
            self._mode_label.configure(
                text="🛡️ Безопасный режим (Dry Run)",
                text_color=_COLORS["warning"],
            )
        else:
            self._mode_label.configure(
                text="⚠️ Боевой режим",
                text_color=_COLORS["danger"],
            )
        self._save_settings()

    # -----------------------------------------------------------------------
    #  Защитное окно для точки восстановления
    # -----------------------------------------------------------------------

    def _on_restore_cb_clicked(self) -> None:
        """Обработчик клика по чекбоксу 'Точка восстановления'."""
        if not self._restore_point_var.get():
            # Пользователь снял галочку — возвращаем и показываем диалог
            self._restore_point_var.set(True)
            self._show_restore_warning()

    def _show_restore_warning(self) -> None:
        """Modal window warning about disabling the restore point.

        Supports gamepad and keyboard-arrow navigation.
        """
        dialog = ctk.CTkToplevel(self)
        dialog.title("⚠️ Предупреждение")
        dialog.geometry("500x280")
        dialog.resizable(False, False)
        dialog.configure(fg_color=_COLORS["bg_dark"])
        dialog.transient(self)
        dialog.grab_set()

        # Center relative to the main window
        dialog.after(10, lambda: dialog.focus_force())

        ctk.CTkLabel(
            dialog,
            text="⚠️ ВНИМАНИЕ",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=_COLORS["danger"],
            anchor="center",
        ).pack(pady=(25, 10), fill="x")

        ctk.CTkLabel(
            dialog,
            text=(
                "Без точки восстановления откатить изменения\n"
                "будет НЕВОЗМОЖНО!\n\n"
                "Вы уверены, что хотите отключить бэкап?"
            ),
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["text_primary"],
            justify="center",
            anchor="center",
        ).pack(pady=(0, 15), fill="x")

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(pady=(0, 20))

        countdown = {"value": 10}

        btn_confirm = ctk.CTkButton(
            btn_frame,
            text=f"Да, отключить ({countdown['value']})",
            state="disabled",
            width=220,
            height=48,
            fg_color=_COLORS["accent_dim"],
            hover_color=_COLORS["danger"],
            text_color=_COLORS["text_muted"],
            font=ctk.CTkFont(size=14),
            border_width=2,
            border_color=_COLORS["accent_dim"],
        )
        btn_confirm.pack(side="left", padx=10)

        def _on_confirm() -> None:
            self._restore_point_var.set(False)
            _close_dialog()

        def _close_dialog() -> None:
            self.pop_gamepad_handler(_gp_entry)
            if dialog.winfo_exists():
                dialog.destroy()

        btn_cancel = ctk.CTkButton(
            btn_frame,
            text="Отмена",
            command=_close_dialog,
            width=140,
            height=48,
            fg_color=_COLORS["bg_card"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_primary"],
            font=ctk.CTkFont(size=14),
            border_width=2,
            border_color=_COLORS["border"],
        )
        btn_cancel.pack(side="left", padx=10)

        # --- Gamepad and arrow-key navigation ---
        buttons = [btn_confirm, btn_cancel]
        focus_idx = {"current": 1}  # Start on "Cancel" (the safe choice)

        def _highlight(idx: int) -> None:
            for i, btn in enumerate(buttons):
                if i == idx:
                    btn.configure(border_color="#FFD700", border_width=3)
                    btn.focus_set()
                else:
                    if i == 0:
                        btn.configure(border_color=_COLORS["accent_dim"], border_width=2)
                    else:
                        btn.configure(border_color=_COLORS["border"], border_width=2)

        def _move(direction: int) -> None:
            focus_idx["current"] = (focus_idx["current"] + direction) % len(buttons)
            _highlight(focus_idx["current"])

        def _activate() -> None:
            btn = buttons[focus_idx["current"]]
            if str(btn.cget("state")) != "disabled":
                btn.invoke()

        dialog.bind("<Left>", lambda e: _move(-1))
        dialog.bind("<Right>", lambda e: _move(1))
        dialog.bind("<Up>", lambda e: _move(-1))
        dialog.bind("<Down>", lambda e: _move(1))
        dialog.bind("<Return>", lambda e: _activate())
        dialog.bind("<space>", lambda e: _activate())
        dialog.bind("<Escape>", lambda e: _close_dialog())

        def _on_gp_button(btn_name: str) -> None:
            if btn_name in ("DPAD_LEFT", "DPAD_UP"):
                dialog.after(0, _move, -1)
            elif btn_name in ("DPAD_RIGHT", "DPAD_DOWN"):
                dialog.after(0, _move, 1)
            elif btn_name == "A":
                dialog.after(0, _activate)
            elif btn_name == "B":
                dialog.after(0, _close_dialog)

        def _on_gp_stick(action: str) -> None:
            if action in ("DPAD_LEFT", "DPAD_UP"):
                dialog.after(0, _move, -1)
            elif action in ("DPAD_RIGHT", "DPAD_DOWN"):
                dialog.after(0, _move, 1)

        _gp_entry = self.push_gamepad_handler(button=_on_gp_button, stick=_on_gp_stick)
        dialog.protocol("WM_DELETE_WINDOW", _close_dialog)

        dialog.after(100, _highlight, 1)

        # --- Countdown ---
        def _tick() -> None:
            if not dialog.winfo_exists():
                return
            countdown["value"] -= 1
            if countdown["value"] > 0:
                btn_confirm.configure(text=f"Да, отключить ({countdown['value']})")
                dialog.after(1000, _tick)
            else:
                btn_confirm.configure(
                    text="Да, отключить",
                    state="normal",
                    fg_color=_COLORS["danger"],
                    text_color=_COLORS["text_primary"],
                    command=_on_confirm,
                    border_color=_COLORS["danger"],
                )
                # Refresh the highlight if focus is on this button
                _highlight(focus_idx["current"])

        dialog.after(1000, _tick)

    # -----------------------------------------------------------------------
    #  Диалог "О программе"
    # -----------------------------------------------------------------------

    def _show_about_dialog(self) -> None:
        """The "About" dialog with gamepad support."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("О программе")
        dialog.geometry("420x280")
        dialog.resizable(False, False)
        dialog.configure(fg_color=_COLORS["bg_dark"])
        dialog.transient(self)
        dialog.grab_set()
        dialog.after(10, lambda: dialog.focus_force())

        ctk.CTkLabel(
            dialog,
            text="⚡ ALLY X OPTIMIZER",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=_COLORS["accent"],
            anchor="center",
        ).pack(pady=(25, 5), fill="x")

        ctk.CTkLabel(
            dialog,
            text="Версия 0.1.18",
            font=ctk.CTkFont(size=14),
            text_color=_COLORS["text_secondary"],
            anchor="center",
        ).pack(pady=(0, 15), fill="x")

        ctk.CTkLabel(
            dialog,
            text=(
                "Утилита для оптимизации Windows 11\n"
                "на консоли Asus ROG Ally (X | xbox | xbox ally X).\n\n"
                "Удаление UWP-мусора, отключение\n"
                "фоновых процессов и телеметрии."
            ),
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_primary"],
            justify="center",
            anchor="center",
        ).pack(pady=(0, 20), fill="x")

        def _close() -> None:
            self.pop_gamepad_handler(_gp_entry)
            if dialog.winfo_exists():
                dialog.destroy()

        btn_close = ctk.CTkButton(
            dialog,
            text="Закрыть",
            command=_close,
            width=160,
            height=48,
            fg_color=_COLORS["bg_card"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_primary"],
            font=ctk.CTkFont(size=14),
            border_width=3,
            border_color="#FFD700",
        )
        btn_close.pack()
        btn_close.focus_set()

        # Arrows / Enter / Escape → close
        dialog.bind("<Return>", lambda e: _close())
        dialog.bind("<space>", lambda e: _close())
        dialog.bind("<Escape>", lambda e: _close())

        # Gamepad: A or B → close
        def _on_gp_button(btn_name: str) -> None:
            if btn_name in ("A", "B"):
                dialog.after(0, _close)

        _gp_entry = self.push_gamepad_handler(button=_on_gp_button, stick=lambda _: None)
        dialog.protocol("WM_DELETE_WINDOW", _close)

    # -----------------------------------------------------------------------
    #  Геймпад-навигация
    # -----------------------------------------------------------------------

    def _setup_keyboard_navigation(self) -> None:
        """Привязывает стрелки клавиатуры к XY Focus Manager."""
        def _on_arrow(direction: str) -> callable:
            def handler(event: Any) -> str | None:
                focused = self.focus_get()
                if focused and isinstance(focused, ctk.CTkTextbox):
                    return None  # В текстовых полях стрелки работают как обычно
                self._focus_mgr.move(direction)
                return "break"
            return handler

        self.bind_all("<Down>", _on_arrow("DOWN"))
        self.bind_all("<Up>", _on_arrow("UP"))
        self.bind_all("<Left>", _on_arrow("LEFT"))
        self.bind_all("<Right>", _on_arrow("RIGHT"))
        
        # Привязываем Enter к действию кнопки A (которое включает клик/ЛКМ)
        self.bind_all("<Return>", lambda e: self.after(0, self._handle_gamepad_button, "A"))

    # -----------------------------------------------------------------------
    #  Нативная поддержка геймпада (XInput)
    # -----------------------------------------------------------------------

    def _on_close(self) -> None:
        """Обработчик закрытия окна — останавливает поток геймпада."""
        self._gamepad.stop()
        self.destroy()

    def _cycle_tabs(self, direction: int) -> None:
        """Переключает вкладки по кругу: -1 назад, +1 вперёд."""
        current = self._tabview.get()
        if current not in self._tab_names:
            return
        idx = self._tab_names.index(current)
        new_idx = (idx + direction) % len(self._tab_names)
        self._tabview.set(self._tab_names[new_idx])

    def _active_tab_frame(self) -> ctk.CTkFrame | None:
        try:
            return self._tabview.tab(self._tabview.get())
        except Exception:
            return None

    def _get_current_tab_key(self) -> str | None:
        """Возвращает ключ текущей вкладки для _bulk_select_tab."""
        current = self._tabview.get()
        if "UWP" in current:
            return "uwp"
        if "Программы" in current:
            return "programs"
        if "Система" in current:
            return "tweaks"
        if "Z2" in current or "Ryzen" in current:
            return "z2_tweaks"
        return None

    # ── Input handler stack (for modal dialogs) ──────────────────────────

    def push_gamepad_handler(self, button=None, stick=None) -> dict:
        """Registers a dialog's input handlers on top of the stack.

        While an entry is on the stack the single shared poller routes all
        button/stick events to it instead of the main window. Returns the entry
        so the caller can remove exactly its own handler later.
        """
        entry = {"button": button, "stick": stick}
        self._gp_handler_stack.append(entry)
        return entry

    def pop_gamepad_handler(self, entry: dict | None = None) -> None:
        """Removes a previously pushed handler. Safe to call more than once."""
        if not self._gp_handler_stack:
            return
        if entry is None:
            self._gp_handler_stack.pop()
        else:
            try:
                self._gp_handler_stack.remove(entry)
            except ValueError:
                pass

    def _handle_gamepad_button(self, button_name: str) -> None:
        """Handles physical gamepad button presses.

        Console-first navigation:
        - D-Pad / Stick → XY navigation (spatial)
        - A → activate the focused element
        - B → clear focus
        - LB/RB → switch tabs
        - X/Y → select all / deselect all
        """
        # A modal dialog on the stack gets first dibs on the input.
        if self._gp_handler_stack:
            handler = self._gp_handler_stack[-1].get("button")
            if handler:
                handler(button_name)
            return
        if self._is_cleaning:
            return
        # Ignore input while a modal window is open (Toplevel with grab_set)
        if self.grab_current() is not None and self.grab_current() != self:
            return

        if button_name == "LEFT_SHOULDER":
            self._cycle_tabs(-1)
        elif button_name == "RIGHT_SHOULDER":
            self._cycle_tabs(1)
        elif button_name in ("DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"):
            self._handle_gamepad_stick(button_name)
        elif button_name == "A":
            # Flat navigation: A immediately activates the focused widget
            focused = self._focus_mgr._get_current_focus()
            if focused:
                if hasattr(focused, "_open_dropdown_menu"):
                    focused._open_dropdown_menu()
                    return
                elif hasattr(focused, "_dropdown_menu") and hasattr(focused._dropdown_menu, "open"):
                    focused._dropdown_menu.open()
                    return

                # For buttons (CTkButton)
                if hasattr(focused, "invoke"):
                    focused.invoke()
                    return
                # For checkboxes and switches (CTkCheckBox, CTkSwitch)
                elif hasattr(focused, "toggle"):
                    focused.toggle()
                    return
                else:
                    # Simulate a left click at the widget center
                    try:
                        cx, cy = focused.winfo_width() // 2, focused.winfo_height() // 2
                        focused.event_generate("<Button-1>", x=cx, y=cy)
                        focused.event_generate("<ButtonRelease-1>", x=cx, y=cy)
                        return
                    except Exception:
                        pass

            # If nothing matched — generic activation (space/enter)
            self.event_generate("<space>")
        elif button_name == "B":
            # Flat navigation: B clears focus
            self.focus_set()
        elif button_name == "X":
            focused = self._focus_mgr._get_current_focus()
            if focused:
                if hasattr(focused, "_open_dropdown_menu"):
                    focused._open_dropdown_menu()
                    return
                elif hasattr(focused, "_dropdown_menu") and hasattr(focused._dropdown_menu, "open"):
                    focused._dropdown_menu.open()
                    return
            tab_key = self._get_current_tab_key()
            if tab_key:
                self._bulk_select_tab(tab_key, True)
        elif button_name == "Y":
            tab_key = self._get_current_tab_key()
            if tab_key:
                self._bulk_select_tab(tab_key, False)
        elif button_name == "RIGHT_THUMB":
            focused = self._focus_mgr._get_current_focus()
            if focused:
                if hasattr(focused, "_open_dropdown_menu"):
                    focused._open_dropdown_menu()
                elif hasattr(focused, "_dropdown_menu") and hasattr(focused._dropdown_menu, "open"):
                    focused._dropdown_menu.open()

    def _handle_gamepad_stick(self, action_name: str) -> None:
        """Handles the discretized analog-stick events.

        Uses the XY Focus Manager for spatial navigation instead of
        linear widget cycling.
        """
        # Delegate to a modal dialog's handler if one is active.
        if self._gp_handler_stack:
            handler = self._gp_handler_stack[-1].get("stick")
            if handler:
                handler(action_name)
            return
        if self._is_cleaning:
            return
        if self.grab_current() is not None and self.grab_current() != self:
            return

        direction_map = {
            "DPAD_UP": "UP",
            "DPAD_DOWN": "DOWN",
            "DPAD_LEFT": "LEFT",
            "DPAD_RIGHT": "RIGHT",
        }
        direction = direction_map.get(action_name)
        if direction:
            self._focus_mgr.move(direction)

    def _handle_gamepad_right_stick(self, x: float, y: float) -> None:
        """Handles scrolling with the right stick."""
        # Modal dialogs don't use right-stick scrolling — swallow it while open.
        if self._gp_handler_stack:
            return
        if self._is_cleaning:
            return
        if self.grab_current() is not None and self.grab_current() != self:
            return
            
        focused = self._focus_mgr._get_current_focus()
        scroll_frame = None
        
        # 1. Look for a scroll container around the current focus
        if focused:
            parent = focused.master
            while parent is not None:
                if isinstance(parent, ctk.CTkScrollableFrame):
                    scroll_frame = parent
                    break
                parent = parent.master
                
        # 2. If not found — take the first visible scroll container
        if not scroll_frame:
            def _find_scroll(w):
                if isinstance(w, ctk.CTkScrollableFrame) and w.winfo_ismapped():
                    return w
                try:
                    for child in w.winfo_children():
                        res = _find_scroll(child)
                        if res: return res
                except Exception:
                    pass
                return None
            scroll_frame = _find_scroll(self)
                
        # Perform the scroll
        if scroll_frame and hasattr(scroll_frame, "_parent_canvas"):
            try:
                if abs(y) > 0.2:
                    # y > 0 (up) -> scroll up (-1)
                    units = -2 if y > 0 else 2
                    scroll_frame._parent_canvas.yview_scroll(units, "units")
            except Exception:
                pass

    # -----------------------------------------------------------------------
    #  Логирование в UI
    # -----------------------------------------------------------------------

    def _write_log(self, message: str) -> None:
        """Потокобезопасная запись сообщения в текстовое поле лога.

        Используется ``after()`` для безопасного обновления из фонового потока.
        """
        def _update() -> None:
            self._log_textbox.configure(state="normal")
            self._log_textbox.insert("end", message + "\n")
            self._log_textbox.see("end")
            self._log_textbox.configure(state="disabled")

        self.after(0, _update)

    def _update_progress(self, value: float) -> None:
        """Потокобезопасное обновление прогресс-бара (0.0 … 1.0)."""
        self.after(0, lambda: self._progress.set(value))

    # -----------------------------------------------------------------------
    #  Запуск очистки
    # -----------------------------------------------------------------------

    def _on_start_cleaning(self) -> None:
        """Обработчик нажатия кнопки «Начать оптимизацию»."""
        if self._is_cleaning:
            return

        dry_run = self._dry_run_var.get()

        # Проверяем права администратора (только в боевом режиме)
        if not dry_run and not is_admin():
            self._write_log("⚠️  Требуются права администратора. Перезапуск...")
            self._save_settings()  # Сохраняем перед перезапуском!
            run_as_admin()
            return

        # Собираем список приложений для удаления
        apps_to_remove: list[tuple[str, AppEntry]] = []
        for key, (var, _cb) in self._app_checkboxes.items():
            was_installed = self._initial_state.get("apps", {}).get(key, False)
            if was_installed and not var.get():
                app = ALL_APPS.get(key)
                if app:
                    apps_to_remove.append((key, app))

        # Собираем список твиков
        tweaks_to_apply: list[str] = []
        tweaks_to_revert: list[str] = []
        for tweak_id, (var, _cb) in self._tweak_checkboxes.items():
            was_applied = self._initial_state.get("tweaks", {}).get(tweak_id, False)
            if not was_applied and var.get():
                tweaks_to_apply.append(tweak_id)
            elif was_applied and not var.get():
                tweak = ALL_TWEAKS.get(tweak_id)
                if tweak and tweak.can_revert:
                    tweaks_to_revert.append(tweak_id)

        if not apps_to_remove and not tweaks_to_apply and not tweaks_to_revert:
            self._write_log("ℹ️  Нет изменений для применения.")
            return

        # Блокируем кнопку и запускаем очистку в фоне
        self._is_cleaning = True
        self._start_button.configure(state="disabled", text="⏳ Выполняется...")
        self._progress.set(0)
        
        if not self._log_visible:
            self._toggle_log()

        thread = threading.Thread(
            target=self._cleaning_worker,
            args=(apps_to_remove, tweaks_to_apply, tweaks_to_revert, dry_run),
            daemon=True,
        )
        thread.start()

    def _cleaning_worker(
        self,
        apps: list[tuple[str, AppEntry]],
        tweaks: list[str],
        tweaks_to_revert: list[str],
        dry_run: bool,
    ) -> None:
        """Рабочий поток очистки. Выполняет все операции последовательно."""
        total_steps = len(apps) + len(tweaks) + len(tweaks_to_revert)
        if self._restore_point_var.get():
            total_steps += 1  # Доп. шаг — создание точки восстановления

        current_step = 0

        mode_label = "[DRY RUN] " if dry_run else ""
        self._write_log(f"\n{'='*50}")
        self._write_log(f"  Начало оптимизации")
        self._write_log(f"  Приложений к удалению: {len(apps)}")
        self._write_log(f"  Твиков к применению:   {len(tweaks)}")
        self._write_log(f"  Твиков к отмене:       {len(tweaks_to_revert)}")
        self._write_log(f"{'='*50}\n")

        # --- Точка восстановления ---
        if self._restore_point_var.get():
            rp_ok = create_restore_point(log=self._write_log, dry_run=dry_run)
            current_step += 1
            self._update_progress(current_step / total_steps)

            if not rp_ok and not dry_run:
                self._write_log("")
                self._write_log("❌ КРИТИЧЕСКАЯ ОШИБКА: точка восстановления не создана!")
                self._write_log("   Оптимизация ОСТАНОВЛЕНА для безопасности.")
                self._write_log("   Исправьте проблему и попробуйте снова.")
                self._write_log(f"{'='*50}\n")
                self.after(0, self._on_cleaning_finished)
                return

        # --- Удаление приложений ---
        success_count = 0
        fail_count = 0
        for _key, app in apps:
            result = remove_app(app, log=self._write_log, dry_run=dry_run)
            if result:
                success_count += 1
            else:
                fail_count += 1
            current_step += 1
            self._update_progress(current_step / total_steps)

        # --- Применение твиков ---
        for tweak_id in tweaks:
            apply_tweak(tweak_id, log=self._write_log, dry_run=dry_run)
            current_step += 1
            self._update_progress(current_step / total_steps)

        # --- Откат твиков ---
        for tweak_id in tweaks_to_revert:
            revert_tweak(tweak_id, log=self._write_log, dry_run=dry_run)
            current_step += 1
            self._update_progress(current_step / total_steps)

        # --- Итог ---
        self._write_log(f"\n{'='*50}")
        self._write_log(f"  {mode_label}Оптимизация завершена!")
        self._write_log(f"  ✅ Успешно: {success_count}   ❌ Ошибок: {fail_count}")
        self._write_log(f"{'='*50}\n")

        # Разблокируем кнопку
        self.after(0, self._on_cleaning_finished)

    def _on_cleaning_finished(self) -> None:
        """Вызывается в главном потоке после завершения очистки."""
        self._is_cleaning = False
        self._start_button.configure(state="normal", text="🚀  ПРИМЕНИТЬ ИЗМЕНЕНИЯ")
        self._start_scan()


# ---------------------------------------------------------------------------
#  Точка входа
# ---------------------------------------------------------------------------

def main() -> None:
    """Запускает приложение Ally X Optimizer.

    При старте проверяет наличие прав администратора.
    Если прав нет — показывает диалог с предложением перезапуска.
    """
    if not is_admin():
        _show_admin_prompt()
    else:
        app = AllyOptimizerApp()
        app.mainloop()


def _show_admin_prompt() -> None:
    """Показывает окно с запросом на запуск от имени администратора.

    Поддерживает навигацию геймпадом (D-Pad/стик + A) и стрелками клавиатуры.
    """
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")

    prompt = ctk.CTk()
    prompt.title("Ally X Optimizer — Требуются права")
    prompt.geometry("520x300")
    prompt.resizable(False, False)
    prompt.configure(fg_color=_COLORS["bg_dark"])

    # Центрирование окна
    prompt.eval("tk::PlaceWindow . center")

    # --- Иконка + Заголовок ---
    ctk.CTkLabel(
        prompt,
        text="🛡️",
        font=ctk.CTkFont(size=48),
        anchor="center",
    ).pack(pady=(30, 5), fill="x")

    ctk.CTkLabel(
        prompt,
        text="Требуются права администратора",
        font=ctk.CTkFont(size=20, weight="bold"),
        text_color=_COLORS["warning"],
        anchor="center",
    ).pack(pady=(0, 10), fill="x")

    ctk.CTkLabel(
        prompt,
        text=(
            "Для применения твиков реестра, удаления системных приложений\n"
            "и создания точек восстановления необходимы права администратора.\n\n"
            "Вы можете продолжить без прав (в режиме Dry Run)."
        ),
        font=ctk.CTkFont(size=14),
        text_color=_COLORS["text_secondary"],
        justify="center",
        anchor="center",
    ).pack(pady=(0, 20), fill="x")

    # --- Кнопки ---
    btn_frame = ctk.CTkFrame(prompt, fg_color="transparent")
    btn_frame.pack(pady=(0, 20))

    def _restart_as_admin() -> None:
        gamepad.stop()
        prompt.destroy()
        run_as_admin()

    def _continue_without() -> None:
        gamepad.stop()
        prompt.destroy()
        app = AllyOptimizerApp()
        app.mainloop()

    btn_admin = ctk.CTkButton(
        btn_frame,
        text="🔑  Запустить от Администратора",
        command=_restart_as_admin,
        font=ctk.CTkFont(size=15, weight="bold"),
        height=48,
        width=280,
        fg_color=_COLORS["accent"],
        hover_color=_COLORS["accent_hover"],
        text_color=_COLORS["text_primary"],
        border_width=2,
        border_color=_COLORS["accent"],
    )
    btn_admin.pack(side="left", padx=10)

    btn_skip = ctk.CTkButton(
        btn_frame,
        text="Продолжить без прав",
        command=_continue_without,
        font=ctk.CTkFont(size=14),
        height=48,
        width=180,
        fg_color=_COLORS["bg_card"],
        hover_color=_COLORS["bg_card_hover"],
        text_color=_COLORS["text_secondary"],
        border_color=_COLORS["border"],
        border_width=2,
    )
    btn_skip.pack(side="left", padx=10)

    # --- Навигация стрелками и геймпадом ---
    buttons = [btn_admin, btn_skip]
    focus_idx = {"current": 0}

    def _highlight(idx: int) -> None:
        """Подсвечивает выбранную кнопку золотой рамкой."""
        for i, btn in enumerate(buttons):
            if i == idx:
                btn.configure(border_color="#FFD700", border_width=3)
                btn.focus_set()
            else:
                # Восстанавливаем оригинальные рамки
                if i == 0:
                    btn.configure(border_color=_COLORS["accent"], border_width=2)
                else:
                    btn.configure(border_color=_COLORS["border"], border_width=2)

    def _move_focus(direction: int) -> None:
        """Переключает фокус между кнопками: -1 влево, +1 вправо."""
        focus_idx["current"] = (focus_idx["current"] + direction) % len(buttons)
        _highlight(focus_idx["current"])

    def _activate() -> None:
        """Нажимает текущую кнопку."""
        buttons[focus_idx["current"]].invoke()

    # Стрелки клавиатуры
    prompt.bind_all("<Left>", lambda e: _move_focus(-1))
    prompt.bind_all("<Right>", lambda e: _move_focus(1))
    prompt.bind_all("<Up>", lambda e: _move_focus(-1))
    prompt.bind_all("<Down>", lambda e: _move_focus(1))
    prompt.bind_all("<Return>", lambda e: _activate())
    prompt.bind_all("<space>", lambda e: _activate())

    # Геймпад
    def _on_gamepad_button(btn_name: str) -> None:
        if btn_name in ("DPAD_LEFT", "LEFT_SHOULDER"):
            prompt.after(0, _move_focus, -1)
        elif btn_name in ("DPAD_RIGHT", "RIGHT_SHOULDER"):
            prompt.after(0, _move_focus, 1)
        elif btn_name in ("DPAD_UP",):
            prompt.after(0, _move_focus, -1)
        elif btn_name in ("DPAD_DOWN",):
            prompt.after(0, _move_focus, 1)
        elif btn_name == "A":
            prompt.after(0, _activate)

    def _on_gamepad_stick(action: str) -> None:
        if action in ("DPAD_LEFT", "DPAD_UP"):
            prompt.after(0, _move_focus, -1)
        elif action in ("DPAD_RIGHT", "DPAD_DOWN"):
            prompt.after(0, _move_focus, 1)

    gamepad = GamepadPoller(
        button_callback=_on_gamepad_button,
        stick_callback=_on_gamepad_stick,
    )
    gamepad.start()

    # Подсвечиваем первую кнопку по умолчанию
    prompt.after(100, _highlight, 0)

    prompt.mainloop()


if __name__ == "__main__":
    main()
