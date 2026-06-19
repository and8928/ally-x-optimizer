"""
Пространственный менеджер фокуса (XY Focus Navigation).

Реализует Console-first навигацию для портативных ПК:
- **XY-навигация:** D-Pad/стик перемещает фокус к геометрически ближайшему
  виджету в заданном направлении (вместо линейного tk_focusNext).
- **Reveal Focus:** Яркая рамка вокруг активного элемента, чтобы пользователь
  с геймпадом всегда видел текущую позицию.
- **Focus Engagement:** Составные контролы (списки чекбоксов, ScrollableFrame)
  работают по схеме «A — войти, B — выйти», предотвращая ловушки фокуса.
"""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk

import customtkinter as ctk

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Цвета визуализации фокуса
# ---------------------------------------------------------------------------

_FOCUS_BORDER_COLOR = "#FFD700"   # Золотой — яркий и контрастный на тёмном фоне
_FOCUS_BORDER_WIDTH = 3
_ENGAGED_BORDER_COLOR = "#00E5FF"  # Голубой — подсветка Engaged-состояния
_DEFAULT_BORDER_COLOR = "#333333"
_DEFAULT_BORDER_WIDTH = 1


# ---------------------------------------------------------------------------
#  XYFocusManager
# ---------------------------------------------------------------------------

class XYFocusManager:
    """Менеджер пространственной навигации для CustomTkinter.

    Управляет фокусом на основе геометрических координат виджетов,
    а не порядка их создания.

    Args:
        root: Корневое окно ``CTk``.
    """

    def __init__(self, root: ctk.CTk) -> None:
        self._root = root
        self._focused_widget: ctk.CTkBaseClass | None = None

        # Engagement: виджет-контейнер, в который «вошёл» пользователь.
        # Пока не None — навигация ограничена дочерними элементами этого контейнера.
        self._engaged_container: ctk.CTkBaseClass | None = None

        # Множество контейнеров, для которых включён Focus Engagement.
        self._engageable_containers: set[int] = set()

        # Карта: id(контейнера) → оригинальные стили рамки (для восстановления)
        self._original_borders: dict[int, tuple[str, int]] = {}

        # Подписываемся на глобальные события фокуса для визуализации
        root.bind_all("<FocusIn>", self._on_focus_in, add="+")
        root.bind_all("<FocusOut>", self._on_focus_out, add="+")

    # ------------------------------------------------------------------
    #  Регистрация Engageable-контейнеров
    # ------------------------------------------------------------------

    def register_engageable(self, container: ctk.CTkBaseClass) -> None:
        """Регистрирует контейнер для режима Focus Engagement.

        После регистрации D-Pad будет «пропускать» этот контейнер,
        пока пользователь не нажмёт A (Engage).
        """
        self._engageable_containers.add(id(container))

    # ------------------------------------------------------------------
    #  Публичные методы навигации
    # ------------------------------------------------------------------

    def move(self, direction: str) -> None:
        """Перемещает фокус в заданном направлении.

        Args:
            direction: Одно из ``"UP"``, ``"DOWN"``, ``"LEFT"``, ``"RIGHT"``.
        """
        current = self._get_current_focus()
        if current is None:
            # Фокуса нет — ставим на первый доступный виджет
            candidates = self._collect_focusable_widgets()
            if candidates:
                self._set_focus(candidates[0])
            return

        candidates = self._collect_focusable_widgets()
        if not candidates:
            return

        best = self._find_nearest(current, candidates, direction)
        if best is not None:
            self._set_focus(best)

    def engage(self) -> None:
        """Входит в составной контрол (Focus Engagement — кнопка A).

        Если текущий элемент — зарегистрированный engageable-контейнер,
        навигация переключается внутрь него.
        """
        current = self._get_current_focus()
        if current is None:
            return

        # Проверяем, является ли текущий виджет (или его родитель) engageable
        container = self._find_engageable_ancestor(current)
        if container is not None and self._engaged_container is None:
            self._engaged_container = container
            self._highlight_engaged(container, True)
            # Ставим фокус на первый дочерний элемент контейнера
            children = self._collect_focusable_widgets(scope=container)
            if children:
                self._set_focus(children[0])
            logger.debug("Engaged into container: %s", container)
            return

        # Если уже внутри engaged — обычное нажатие (toggle чекбокса и т.д.)
        # Пусть вызывающий код обработает нажатие A как space/enter

    def disengage(self) -> None:
        """Выходит из составного контрола (кнопка B).

        Возвращает фокус на сам контейнер и снимает Engaged-подсветку.
        """
        if self._engaged_container is not None:
            container = self._engaged_container
            self._highlight_engaged(container, False)
            self._engaged_container = None
            # Ставим фокус обратно на первый focusable рядом с контейнером
            # (или на сам контейнер, если он focusable)
            self._set_focus_nearest_to(container)
            logger.debug("Disengaged from container: %s", container)
            return True
        return False

    @property
    def is_engaged(self) -> bool:
        """True, если навигация ограничена дочерними элементами контейнера."""
        return self._engaged_container is not None

    # ------------------------------------------------------------------
    #  Сбор фокусируемых виджетов
    # ------------------------------------------------------------------

    def _collect_focusable_widgets(
        self,
        scope: ctk.CTkBaseClass | None = None,
    ) -> list[ctk.CTkBaseClass]:
        """Рекурсивно собирает все видимые интерактивные виджеты.

        Args:
            scope: Если задан, ищет только внутри этого контейнера.
                   Если None — ищет по всему окну (или внутри engaged).
        """
        root = scope or self._engaged_container or self._root
        result: list[ctk.CTkBaseClass] = []
        self._walk_widgets(root, result, skip_engageable=(scope is None and self._engaged_container is None))
        return result

    def _walk_widgets(
        self,
        widget: tk.Widget,
        result: list[ctk.CTkBaseClass],
        skip_engageable: bool,
    ) -> None:
        """Рекурсивный обход дерева виджетов."""
        # Пропускаем невидимые
        try:
            if not widget.winfo_ismapped():
                return
        except Exception:
            return

        is_interactive = self._is_focusable(widget)

        # Если виджет — engageable контейнер и мы НЕ внутри него,
        # добавляем его целиком как один «блок» и не заходим внутрь.
        if skip_engageable and id(widget) in self._engageable_containers:
            if is_interactive:
                result.append(widget)
            return

        if is_interactive:
            result.append(widget)

        # Обходим детей
        for child in widget.winfo_children():
            self._walk_widgets(child, result, skip_engageable)

    @staticmethod
    def _is_focusable(widget: tk.Widget) -> bool:
        """Проверяет, может ли виджет получить фокус."""
        focusable_types = (
            ctk.CTkButton,
            ctk.CTkCheckBox,
            ctk.CTkSwitch,
            ctk.CTkRadioButton,
            ctk.CTkSlider,
            ctk.CTkEntry,
            ctk.CTkComboBox,
            ctk.CTkOptionMenu,
            ctk.CTkSegmentedButton,
        )
        if not isinstance(widget, focusable_types):
            return False

        # Пропускаем disabled
        try:
            state = widget.cget("state")
            if state == "disabled":
                return False
        except Exception:
            pass

        return True

    # ------------------------------------------------------------------
    #  Геометрический поиск ближайшего виджета
    # ------------------------------------------------------------------

    def _find_nearest(
        self,
        current: ctk.CTkBaseClass,
        candidates: list[ctk.CTkBaseClass],
        direction: str,
    ) -> ctk.CTkBaseClass | None:
        """Находит ближайший виджет в заданном направлении.

        Алгоритм:
        1. Вычисляет центр текущего виджета.
        2. Фильтрует кандидатов: оставляет только тех, чей центр
           находится в нужном «полупространстве» (с допуском ±20°).
        3. Из оставшихся выбирает ближайшего по евклидову расстоянию
           с весовым коэффициентом для перпендикулярного отклонения.
        """
        cx, cy = self._get_center(current)
        best_widget = None
        best_score = float("inf")

        for widget in candidates:
            if widget is current:
                continue

            wx, wy = self._get_center(widget)
            dx = wx - cx
            dy = wy - cy

            # Проверяем, находится ли кандидат в нужном направлении
            if not self._is_in_direction(dx, dy, direction):
                continue

            # Вычисляем «стоимость» перехода:
            # Основная ось (по направлению) + штраф за перпендикулярное отклонение
            primary, secondary = self._decompose(dx, dy, direction)
            score = abs(primary) + abs(secondary) * 2.5
            if score < best_score:
                best_score = score
                best_widget = widget

        return best_widget

    @staticmethod
    def _is_in_direction(dx: float, dy: float, direction: str) -> bool:
        """Проверяет, лежит ли вектор (dx, dy) в полупространстве direction."""
        # Минимальный порог, чтобы избежать переходов на «себя»
        threshold = 2
        if direction == "UP":
            return dy < -threshold
        elif direction == "DOWN":
            return dy > threshold
        elif direction == "LEFT":
            return dx < -threshold
        elif direction == "RIGHT":
            return dx > threshold
        return False

    @staticmethod
    def _decompose(dx: float, dy: float, direction: str) -> tuple[float, float]:
        """Разбивает вектор на компоненту по направлению и перпендикулярную."""
        if direction in ("UP", "DOWN"):
            return (dy, dx)
        else:
            return (dx, dy)

    @staticmethod
    def _get_center(widget: ctk.CTkBaseClass) -> tuple[int, int]:
        """Возвращает центр виджета в абсолютных координатах экрана."""
        try:
            x = widget.winfo_rootx()
            y = widget.winfo_rooty()
            w = widget.winfo_width()
            h = widget.winfo_height()
            return (x + w // 2, y + h // 2)
        except Exception:
            return (0, 0)

    # ------------------------------------------------------------------
    #  Установка фокуса
    # ------------------------------------------------------------------

    def _get_current_focus(self) -> ctk.CTkBaseClass | None:
        """Возвращает текущий виджет с фокусом (или сохранённый)."""
        try:
            focused = self._root.focus_get()
            if focused and self._is_focusable(focused):
                return focused
        except Exception:
            pass
        return self._focused_widget

    def _set_focus(self, widget: ctk.CTkBaseClass) -> None:
        """Программно устанавливает фокус на виджет."""
        try:
            widget.focus_set()
            self._focused_widget = widget
            # Обеспечиваем видимость виджета (scroll into view)
            self._ensure_visible(widget)
        except Exception as exc:
            logger.warning("Не удалось установить фокус на %s: %s", widget, exc)

    def _set_focus_nearest_to(self, reference: ctk.CTkBaseClass) -> None:
        """Ставит фокус на ближайший focusable виджет рядом с reference."""
        candidates = self._collect_focusable_widgets()
        if not candidates:
            return
        # Просто берём первый кандидат — это грубое решение,
        # но для disengage достаточно
        ref_cx, ref_cy = self._get_center(reference)
        best = min(candidates, key=lambda w: math.dist(
            (ref_cx, ref_cy), self._get_center(w)
        ))
        self._set_focus(best)

    @staticmethod
    def _ensure_visible(widget: ctk.CTkBaseClass) -> None:
        """Прокручивает родительский ScrollableFrame, чтобы виджет был виден."""
        parent = widget.master
        # Поднимаемся по дереву, ищем CTkScrollableFrame
        depth = 0
        while parent is not None and depth < 15:
            if isinstance(parent, ctk.CTkScrollableFrame):
                # Вычисляем относительную позицию виджета внутри scroll-области
                try:
                    # У CTkScrollableFrame внутренний Canvas
                    canvas = None
                    for child in parent.winfo_children():
                        if child.winfo_class() == "Canvas":
                            canvas = child
                            break
                    if canvas is None:
                        return

                    # Координаты виджета относительно canvas
                    wy = widget.winfo_rooty() - canvas.winfo_rooty()
                    canvas_height = canvas.winfo_height()
                    scroll_region = canvas.cget("scrollregion")
                    if not scroll_region:
                        return
                    total_height = int(scroll_region.split()[3])
                    if total_height <= canvas_height:
                        return

                    # Текущее положение скролла
                    current_top = canvas.yview()[0] * total_height
                    current_bottom = canvas.yview()[1] * total_height

                    widget_top = current_top + wy
                    widget_bottom = widget_top + widget.winfo_height()

                    # Прокручиваем, если виджет выходит за границы видимой области
                    if widget_top < current_top:
                        fraction = max(0, widget_top - 20) / total_height
                        canvas.yview_moveto(fraction)
                    elif widget_bottom > current_bottom:
                        fraction = min(1, (widget_bottom + 20 - canvas_height) / total_height)
                        canvas.yview_moveto(fraction)
                except Exception:
                    pass
                return
            parent = parent.master
            depth += 1

    # ------------------------------------------------------------------
    #  Визуализация фокуса (Reveal Focus)
    # ------------------------------------------------------------------

    def _on_focus_in(self, event: tk.Event) -> None:
        """Подсвечивает виджет при получении фокуса."""
        widget = event.widget
        if not self._is_focusable(widget):
            return

        self._focused_widget = widget

        # Сохраняем оригинальные стили рамки
        try:
            wid = id(widget)
            if wid not in self._original_borders:
                orig_color = widget.cget("border_color") if hasattr(widget, "cget") else _DEFAULT_BORDER_COLOR
                orig_width = widget.cget("border_width") if hasattr(widget, "cget") else _DEFAULT_BORDER_WIDTH
                self._original_borders[wid] = (orig_color, orig_width)

            widget.configure(
                border_color=_FOCUS_BORDER_COLOR,
                border_width=_FOCUS_BORDER_WIDTH,
            )
        except Exception:
            pass  # Некоторые виджеты не поддерживают border_color

    def _on_focus_out(self, event: tk.Event) -> None:
        """Снимает подсветку при потере фокуса."""
        widget = event.widget
        wid = id(widget)
        if wid in self._original_borders:
            orig_color, orig_width = self._original_borders.pop(wid)
            try:
                widget.configure(
                    border_color=orig_color,
                    border_width=orig_width,
                )
            except Exception:
                pass

    # ------------------------------------------------------------------
    #  Подсветка Engaged-контейнера
    # ------------------------------------------------------------------

    def _highlight_engaged(self, container: ctk.CTkBaseClass, engaged: bool) -> None:
        """Переключает визуальное состояние Engaged-контейнера."""
        try:
            if engaged:
                cid = id(container)
                if cid not in self._original_borders:
                    orig_color = container.cget("border_color") if hasattr(container, "cget") else _DEFAULT_BORDER_COLOR
                    orig_width = container.cget("border_width") if hasattr(container, "cget") else _DEFAULT_BORDER_WIDTH
                    self._original_borders[cid] = (orig_color, orig_width)
                container.configure(
                    border_color=_ENGAGED_BORDER_COLOR,
                    border_width=_FOCUS_BORDER_WIDTH,
                )
            else:
                cid = id(container)
                if cid in self._original_borders:
                    orig_color, orig_width = self._original_borders.pop(cid)
                    container.configure(
                        border_color=orig_color,
                        border_width=orig_width,
                    )
        except Exception:
            pass
