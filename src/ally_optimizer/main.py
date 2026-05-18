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

from ally_optimizer.cleaner import (
    apply_tweak,
    create_restore_point,
    is_admin,
    remove_app,
    run_as_admin,
)
from ally_optimizer.config import (
    ALL_APPS,
    ALL_PROFILES,
    ALL_TWEAKS,
    DEFAULT_TWEAKS,
    SYSTEM_PROGRAMS,
    UWP_APPS,
    AppEntry,
    Profile,
    TweakEntry,
)
from ally_optimizer.gamepad import GamepadPoller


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

    # Размер окна
    WINDOW_WIDTH = 900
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

        # --- Сборка интерфейса ---
        self._build_ui()

        # Применяем начальное состояние
        self._apply_profiles_logic()
        self._on_manual_mode_changed()

        # Загрузка сохранённых настроек (перезаписывает дефолты)
        self._load_settings()

        self._setup_keyboard_navigation()

        # --- Запуск фонового опроса геймпада ---
        self._gamepad = GamepadPoller(
            button_callback=lambda btn: self.after(0, self._handle_gamepad_button, btn),
            stick_callback=lambda act: self.after(0, self._handle_gamepad_stick, act),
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
        gamepad_bar = ctk.CTkFrame(self, fg_color=_COLORS["bg_dark"], height=24)
        gamepad_bar.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 5))
        gamepad_bar.grid_propagate(False)
        ctk.CTkLabel(
            gamepad_bar,
            text="🎮 [Стик / D-Pad] Навигация  |  [A] Выбрать  |  [B] Назад  |  [LB / RB] Вкладки  |  [X] Все  |  [Y] Снять",
            font=ctk.CTkFont(size=11),
            text_color=_COLORS["text_muted"],
        ).pack(side="left", padx=10)

    def _build_header(self) -> None:
        """Заголовок приложения."""
        header_frame = ctk.CTkFrame(self, fg_color=_COLORS["bg_card"], height=60)
        header_frame.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 5))
        header_frame.grid_propagate(False)

        title_label = ctk.CTkLabel(
            header_frame,
            text="⚡ ALLY X OPTIMIZER",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=_COLORS["accent"],
        )
        title_label.pack(side="left", padx=20, pady=10)

        subtitle = ctk.CTkLabel(
            header_frame,
            text=":)",
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_secondary"],
        )
        subtitle.pack(side="left", padx=10, pady=10)

        _btn_style = {
            "fg_color": "transparent",
            "text_color": _COLORS["text_secondary"],
            "width": 80,
            "height": 28,
            "font": ctk.CTkFont(size=12),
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
            command=lambda: webbrowser.open("https://github.com/and8928/ally-optimizer"),
            hover_color=_COLORS["bg_card_hover"],
            **_btn_style,
        )
        btn_github.pack(side="right", padx=5, pady=10)

        # Индикатор режима
        mode_text = "🛡️ Безопасный режим (Dry Run)" if self._dry_run_var.get() else "⚠️ Боевой режим"
        self._mode_label = ctk.CTkLabel(
            header_frame,
            text=mode_text,
            font=ctk.CTkFont(size=12),
            text_color=_COLORS["warning"],
        )
        self._mode_label.pack(side="right", padx=20, pady=10)

    def _build_sidebar(self) -> None:
        """Левая панель с выбором профилей сохранения."""
        sidebar = ctk.CTkFrame(
            self,
            width=250,
            fg_color=_COLORS["bg_card"],
            border_color=_COLORS["border"],
            border_width=1,
        )
        sidebar.grid(row=1, column=0, sticky="ns", padx=(10, 5), pady=5)
        sidebar.pack_propagate(False)

        # --- Заголовок секции ---
        ctk.CTkLabel(
            sidebar,
            text="ИСКЛЮЧЕНИЯ (ОСТАВИТЬ)",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=_COLORS["text_primary"],
        ).pack(padx=15, pady=(15, 10), anchor="w")

        # --- Свитчи для профилей ---
        for profile in ALL_PROFILES:
            switch = ctk.CTkSwitch(
                sidebar,
                text=profile.name,
                variable=self._profile_vars[profile.name],
                command=self._on_profiles_changed,
                font=ctk.CTkFont(size=13, weight="bold"),
                text_color=_COLORS["text_primary"],
                progress_color=_COLORS["success"],
            )
            switch.pack(padx=20, pady=(10, 0), anchor="w")

            ctk.CTkLabel(
                sidebar,
                text=profile.description,
                font=ctk.CTkFont(size=11),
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
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=_COLORS["accent"],
            progress_color=_COLORS["accent"],
        )
        manual_switch.pack(padx=20, pady=(10, 0), anchor="w")

        ctk.CTkLabel(
            sidebar,
            text="Разблокировать вкладки справа для ручного снятия галочек.",
            font=ctk.CTkFont(size=11),
            text_color=_COLORS["text_muted"],
            wraplength=200,
            justify="left",
        ).pack(padx=35, pady=(0, 10), anchor="w")

        # --- Кнопка сброса настроек ---
        btn_reset = ctk.CTkButton(
            sidebar,
            text="🔄 Сбросить настройки",
            command=self._reset_to_defaults,
            font=ctk.CTkFont(size=12),
            fg_color=_COLORS["bg_dark"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_muted"],
            height=30,
        )
        btn_reset.pack(padx=20, pady=(15, 10), fill="x")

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
            "⚙️ Система и Edge  [RB]",
        ]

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
        self._populate_tweak_tab(tab_tweaks)

    def _build_tab_control_bar(
        self,
        parent: ctk.CTkFrame,
        tab_key: str,
        label_prefix: str,
    ) -> ctk.CTkLabel:
        """Создаёт панель управления вверху вкладки со счётчиком и кнопками."""
        control_frame = ctk.CTkFrame(parent, fg_color=_COLORS["bg_dark"], height=36)
        control_frame.pack(fill="x", padx=5, pady=(5, 0))
        control_frame.pack_propagate(False)

        count_label = ctk.CTkLabel(
            control_frame,
            text=f"{label_prefix}: 0 из 0",
            font=ctk.CTkFont(size=12),
            text_color=_COLORS["text_secondary"],
        )
        count_label.pack(side="left", padx=10)

        btn_deselect = ctk.CTkButton(
            control_frame,
            text="Снять все [Y]",
            command=lambda: self._bulk_select_tab(tab_key, False),
            font=ctk.CTkFont(size=11),
            fg_color="transparent",
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_secondary"],
            width=100,
            height=26,
        )
        btn_deselect.pack(side="right", padx=(0, 10))

        btn_select = ctk.CTkButton(
            control_frame,
            text="Выбрать все [X]",
            command=lambda: self._bulk_select_tab(tab_key, True),
            font=ctk.CTkFont(size=11),
            fg_color="transparent",
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_secondary"],
            width=110,
            height=26,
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
            row_frame.pack(fill="x", pady=2)

            var = ctk.BooleanVar(value=False)
            cb = ctk.CTkCheckBox(
                row_frame,
                text=app.display_name,
                variable=var,
                command=self._on_checkbox_toggled,
                font=ctk.CTkFont(size=13),
                text_color=_COLORS["text_primary"],
                fg_color=_COLORS["accent"],
                hover_color=_COLORS["accent_hover"],
                border_color=_COLORS["border"],
            )
            cb.pack(side="left", padx=10, pady=3)

            if app.description:
                desc_label = ctk.CTkLabel(
                    row_frame,
                    text=app.description,
                    font=ctk.CTkFont(size=11),
                    text_color=_COLORS["text_muted"],
                )
                desc_label.pack(side="left", padx=(5, 10), pady=3)

            self._app_checkboxes[key] = (var, cb)

    def _populate_tweak_tab(self, parent: ctk.CTkFrame) -> None:
        """Заполняет вкладку твиков."""
        scroll = ctk.CTkScrollableFrame(
            parent,
            fg_color="transparent",
            scrollbar_button_color=_COLORS["border"],
            scrollbar_button_hover_color=_COLORS["accent_dim"],
        )
        scroll.pack(fill="both", expand=True, padx=5, pady=5)

        for tweak_id, tweak in ALL_TWEAKS.items():
            row_frame = ctk.CTkFrame(scroll, fg_color="transparent")
            row_frame.pack(fill="x", pady=2)

            var = ctk.BooleanVar(value=False)

            text_color = _COLORS["danger"] if tweak.is_dangerous else _COLORS["text_primary"]
            cb = ctk.CTkCheckBox(
                row_frame,
                text=tweak.display_name,
                variable=var,
                command=self._on_checkbox_toggled,
                font=ctk.CTkFont(size=13),
                text_color=text_color,
                fg_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["accent"],
                hover_color=_COLORS["accent_hover"],
                border_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["border"],
            )
            cb.pack(side="left", padx=10, pady=3)

            prefix = "⚠️ " if tweak.is_dangerous else ""
            desc_label = ctk.CTkLabel(
                row_frame,
                text=f"{prefix}{tweak.description}",
                font=ctk.CTkFont(size=11),
                text_color=_COLORS["danger"] if tweak.is_dangerous else _COLORS["text_muted"],
            )
            desc_label.pack(side="left", padx=(5, 10), pady=3)

            self._tweak_checkboxes[tweak_id] = (var, cb)

    def _on_checkbox_toggled(self) -> None:
        """Обработчик ручного клика по любому чекбоксу — сохраняет и обновляет счётчики."""
        self._save_settings()
        self._update_counts()

    def _update_counts(self) -> None:
        """Подсчитывает и обновляет метки выбранных элементов на вкладках."""
        uwp_total = len(UWP_APPS)
        uwp_checked = sum(1 for key in UWP_APPS if self._app_checkboxes[key][0].get())
        self._uwp_count_label.configure(text=f"Выбрано UWP: {uwp_checked} из {uwp_total}")

        sys_total = len(SYSTEM_PROGRAMS)
        sys_checked = sum(1 for key in SYSTEM_PROGRAMS if self._app_checkboxes[key][0].get())
        self._sys_count_label.configure(text=f"Выбрано программ: {sys_checked} из {sys_total}")

        tweak_total = len(ALL_TWEAKS)
        tweak_checked = sum(1 for key in ALL_TWEAKS if self._tweak_checkboxes[key][0].get())
        self._tweak_count_label.configure(text=f"Выбрано твиков: {tweak_checked} из {tweak_total}")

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
                self._tweak_checkboxes[key][0].set(state)

        self._save_settings()
        self._update_counts()

    def _build_bottom_panel(self) -> None:
        """Нижняя панель: кнопка запуска + лог + прогресс-бар."""
        bottom = ctk.CTkFrame(self, fg_color=_COLORS["bg_card"], height=220)
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(5, 10))
        bottom.grid_propagate(False)
        bottom.grid_columnconfigure(0, weight=1)

        # --- Кнопка запуска ---
        btn_frame = ctk.CTkFrame(bottom, fg_color="transparent")
        btn_frame.grid(row=0, column=0, sticky="ew", padx=15, pady=(10, 5))

        self._start_button = ctk.CTkButton(
            btn_frame,
            text="🚀  НАЧАТЬ ОПТИМИЗАЦИЮ",
            font=ctk.CTkFont(size=16, weight="bold"),
            height=45,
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
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=_COLORS["warning"],
            fg_color=_COLORS["warning"],
            hover_color=_COLORS["warning"],
            border_color=_COLORS["border"],
        )
        self._dryrun_cb.pack(side="right", padx=(10, 0))

        self._restore_cb = ctk.CTkCheckBox(
            btn_frame,
            text="Точка восстановления",
            variable=self._restore_point_var,
            command=self._on_restore_cb_clicked,
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_primary"],
            fg_color=_COLORS["success"],
            hover_color=_COLORS["success"],
            border_color=_COLORS["border"],
        )
        self._restore_cb.pack(side="right", padx=10)

        # --- Лог ---
        self._log_textbox = ctk.CTkTextbox(
            bottom,
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=_COLORS["bg_dark"],
            text_color=_COLORS["text_secondary"],
            border_color=_COLORS["border"],
            border_width=1,
            state="disabled",
            wrap="word",
        )
        self._log_textbox.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        bottom.grid_rowconfigure(1, weight=1)

    # -----------------------------------------------------------------------
    #  Сохранение / загрузка настроек (Persistence)
    # -----------------------------------------------------------------------

    def _get_settings_filepath(self) -> str:
        """Возвращает путь к файлу настроек в %APPDATA%."""
        appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
        settings_dir = os.path.join(appdata, "AllyOptimizer")
        os.makedirs(settings_dir, exist_ok=True)
        return os.path.join(settings_dir, "settings.json")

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

    def _load_settings(self) -> None:
        """Загружает сохранённую конфигурацию из файла."""
        self._loading = True
        filepath = self._get_settings_filepath()
        if not os.path.isfile(filepath):
            return
        try:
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

            for key, val in data.get("apps", {}).items():
                if key in self._app_checkboxes:
                    self._app_checkboxes[key][0].set(val)

            for tid, val in data.get("tweaks", {}).items():
                if tid in self._tweak_checkboxes:
                    self._tweak_checkboxes[tid][0].set(val)

            self._on_manual_mode_changed()
            self._update_counts()
        except Exception as exc:  # noqa: BLE001
            print(f"Ошибка загрузки настроек: {exc}")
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

    def _on_manual_mode_changed(self) -> None:
        """Переключает доступность вкладок для ручного редактирования."""
        is_manual = self._manual_mode_var.get()
        state = "normal" if is_manual else "disabled"

        for _, (_, cb) in self._app_checkboxes.items():
            cb.configure(state=state)

        for _, (_, cb) in self._tweak_checkboxes.items():
            cb.configure(state=state)
            

        if not is_manual:
            self._apply_profiles_logic()

        self._save_settings()

    def _on_profiles_changed(self) -> None:
        """Обработчик переключения профилей (свитчей)."""
        if not self._manual_mode_var.get():
            self._apply_profiles_logic()
        self._save_settings()

    def _apply_profiles_logic(self) -> None:
        """Пересчитывает чекбоксы на основе включенных защитных профилей."""
        # Собираем все приложения, которые нужно ОСТАВИТЬ
        protected: set[str] = set()
        for profile in ALL_PROFILES:
            if self._profile_vars[profile.name].get():
                protected.update(profile.protected_apps)

        # 1. Приложения: всё, что НЕ в списке защищенных, помечается на удаление
        for key, (var, cb) in self._app_checkboxes.items():
            should_remove = key not in protected
            var.set(should_remove)

        # 2. Твики: всегда применяем дефолтные, если профиль не меняет логику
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
        """Модальное окно с предупреждением об отключении точки восстановления."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("⚠️ Предупреждение")
        dialog.geometry("480x240")
        dialog.resizable(False, False)
        dialog.configure(fg_color=_COLORS["bg_dark"])
        dialog.transient(self)
        dialog.grab_set()

        # Центрируем относительно главного окна
        dialog.after(10, lambda: dialog.focus_force())

        ctk.CTkLabel(
            dialog,
            text="⚠️ ВНИМАНИЕ",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=_COLORS["danger"],
        ).pack(pady=(20, 10))

        ctk.CTkLabel(
            dialog,
            text=(
                "Без точки восстановления откатить изменения\n"
                "будет НЕВОЗМОЖНО!\n\n"
                "Вы уверены, что хотите отключить бэкап?"
            ),
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_primary"],
            justify="center",
        ).pack(pady=(0, 15))

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(pady=(0, 20))

        countdown = {"value": 10}

        btn_confirm = ctk.CTkButton(
            btn_frame,
            text=f"Да, отключить ({countdown['value']})",
            state="disabled",
            width=200,
            height=36,
            fg_color=_COLORS["accent_dim"],
            hover_color=_COLORS["danger"],
            text_color=_COLORS["text_muted"],
            font=ctk.CTkFont(size=13),
        )
        btn_confirm.pack(side="left", padx=10)

        def _on_confirm() -> None:
            self._restore_point_var.set(False)
            dialog.destroy()

        def _on_cancel() -> None:
            dialog.destroy()

        btn_cancel = ctk.CTkButton(
            btn_frame,
            text="Отмена",
            command=_on_cancel,
            width=120,
            height=36,
            fg_color=_COLORS["bg_card"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_primary"],
            font=ctk.CTkFont(size=13),
        )
        btn_cancel.pack(side="left", padx=10)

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
                )

        dialog.after(1000, _tick)

    # -----------------------------------------------------------------------
    #  Диалог "О программе"
    # -----------------------------------------------------------------------

    def _show_about_dialog(self) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("О программе")
        dialog.geometry("400x260")
        dialog.resizable(False, False)
        dialog.configure(fg_color=_COLORS["bg_dark"])
        dialog.transient(self)
        dialog.grab_set()
        dialog.after(10, lambda: dialog.focus_force())

        ctk.CTkLabel(
            dialog,
            text="⚡ ALLY X OPTIMIZER",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=_COLORS["accent"],
        ).pack(pady=(25, 5))

        ctk.CTkLabel(
            dialog,
            text="Версия 0.1.18",
            font=ctk.CTkFont(size=13),
            text_color=_COLORS["text_secondary"],
        ).pack(pady=(0, 15))

        ctk.CTkLabel(
            dialog,
            text=(
                "Утилита для оптимизации Windows 11\n"
                "на консоли Asus ROG Ally (X | xbox | xbox ally X).\n\n"
                "Удаление UWP-мусора, отключение\n"
                "фоновых процессов и телеметрии."
            ),
            font=ctk.CTkFont(size=12),
            text_color=_COLORS["text_primary"],
            justify="center",
        ).pack(pady=(0, 20))

        ctk.CTkButton(
            dialog,
            text="Закрыть",
            command=dialog.destroy,
            width=120,
            height=32,
            fg_color=_COLORS["bg_card"],
            hover_color=_COLORS["bg_card_hover"],
            text_color=_COLORS["text_primary"],
        ).pack()

    # -----------------------------------------------------------------------
    #  Геймпад-навигация
    # -----------------------------------------------------------------------

    def _setup_keyboard_navigation(self) -> None:
        def _focus_next(event: Any) -> str | None:
            focused = self.focus_get()
            if focused and not isinstance(focused, ctk.CTkTextbox):
                next_widget = focused.tk_focusNext()
                if next_widget:
                    next_widget.focus()
                return "break"
            return None

        def _focus_prev(event: Any) -> str | None:
            focused = self.focus_get()
            if focused and not isinstance(focused, ctk.CTkTextbox):
                prev_widget = focused.tk_focusPrev()
                if prev_widget:
                    prev_widget.focus()
                return "break"
            return None

        self.bind_all("<Down>", _focus_next)
        self.bind_all("<Up>", _focus_prev)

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

    def _get_current_tab_key(self) -> str:
        """Возвращает ключ текущей вкладки для _bulk_select_tab."""
        current = self._tabview.get()
        if "UWP" in current:
            return "uwp"
        if "Программы" in current:
            return "programs"
        return "tweaks"

    def _handle_gamepad_button(self, button_name: str) -> None:
        """Обрабатывает нажатия физических кнопок геймпада."""
        if self._is_cleaning:
            return

        if button_name == "LEFT_SHOULDER":
            self._cycle_tabs(-1)
        elif button_name == "RIGHT_SHOULDER":
            self._cycle_tabs(1)
        elif button_name in ("DPAD_UP", "DPAD_DOWN"):
            self._handle_gamepad_stick(button_name)
        elif button_name == "A":
            self.event_generate("<space>")
        elif button_name == "B":
            self.focus_set()
        elif button_name == "X":
            self._bulk_select_tab(self._get_current_tab_key(), True)
        elif button_name == "Y":
            self._bulk_select_tab(self._get_current_tab_key(), False)

    def _handle_gamepad_stick(self, action_name: str) -> None:
        """Обрабатывает преобразованные события аналоговых стиков."""
        if self._is_cleaning:
            return
        if action_name == "DPAD_UP":
            self.event_generate("<Up>")
        elif action_name == "DPAD_DOWN":
            self.event_generate("<Down>")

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
            if var.get():
                app = ALL_APPS.get(key)
                if app:
                    apps_to_remove.append((key, app))

        # Собираем список твиков
        tweaks_to_apply: list[str] = []
        for tweak_id, (var, _cb) in self._tweak_checkboxes.items():
            if var.get():
                tweaks_to_apply.append(tweak_id)

        if not apps_to_remove and not tweaks_to_apply:
            self._write_log("ℹ️  Ничего не выбрано для очистки.")
            return

        # Блокируем кнопку и запускаем очистку в фоне
        self._is_cleaning = True
        self._start_button.configure(state="disabled", text="⏳ Выполняется...")
        self._progress.set(0)

        thread = threading.Thread(
            target=self._cleaning_worker,
            args=(apps_to_remove, tweaks_to_apply, dry_run),
            daemon=True,
        )
        thread.start()

    def _cleaning_worker(
        self,
        apps: list[tuple[str, AppEntry]],
        tweaks: list[str],
        dry_run: bool,
    ) -> None:
        """Рабочий поток очистки. Выполняет все операции последовательно."""
        total_steps = len(apps) + len(tweaks)
        if self._restore_point_var.get():
            total_steps += 1  # Доп. шаг — создание точки восстановления

        current_step = 0

        mode_label = "[DRY RUN] " if dry_run else ""
        self._write_log(f"\n{'='*50}")
        self._write_log(f"  {mode_label}Начало оптимизации")
        self._write_log(f"  Приложений к удалению: {len(apps)}")
        self._write_log(f"  Твиков к применению:   {len(tweaks)}")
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
        self._start_button.configure(state="normal", text="🚀  НАЧАТЬ ОПТИМИЗАЦИЮ")


# ---------------------------------------------------------------------------
#  Точка входа
# ---------------------------------------------------------------------------

def main() -> None:
    """Запускает приложение Ally X Optimizer."""
    app = AllyOptimizerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
