"""
Spatial focus manager (XY Focus Navigation).

Implements console-first navigation for handheld PCs:
- **XY navigation:** the D-Pad/stick moves focus to the geometrically nearest
  widget in the given direction (instead of linear tk_focusNext).
- **Reveal Focus:** a bright border around the active element so a gamepad user
  can always see the current position.
- **Flat navigation:** all interactive widgets (including checkboxes inside a
  ScrollableFrame) are navigated directly; button A activates the element,
  B clears focus. Long lists are scrolled via _ensure_visible.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk

import customtkinter as ctk

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Focus visualization colors
# ---------------------------------------------------------------------------

_FOCUS_BORDER_COLOR = "#FFD700"   # Gold — bright and high-contrast on a dark background
_FOCUS_BORDER_WIDTH = 3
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

        # Map: id(widget) → original border styles (to restore the highlight)
        self._original_borders: dict[int, tuple[str, int]] = {}

        # Subscribe to global focus events for visualization
        root.bind_all("<FocusIn>", self._on_focus_in, add="+")
        root.bind_all("<FocusOut>", self._on_focus_out, add="+")

    # ------------------------------------------------------------------
    #  Public navigation methods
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
        """No-op (kept for backward compatibility).

        Previously implemented the Focus Engagement model ("A — enter the list"),
        but it was removed in favor of flat XY navigation: interactive widgets
        (including checkboxes inside a ScrollableFrame) are navigated directly.
        Element activation on button A is handled by the caller in main.py.
        """
        return

    def disengage(self) -> bool:
        """No-op (kept for backward compatibility).

        Returns:
            Always ``False`` — flat navigation has no Engaged state, so button B
            is always treated as "clear focus".
        """
        return False

    @property
    def is_engaged(self) -> bool:
        """Always ``False`` — Engagement mode is disabled (flat navigation)."""
        return False

    # ------------------------------------------------------------------
    #  Collecting focusable widgets
    # ------------------------------------------------------------------

    def _collect_focusable_widgets(
        self,
        scope: ctk.CTkBaseClass | None = None,
    ) -> list[ctk.CTkBaseClass]:
        """Recursively collects all visible interactive widgets.

        Flat XY navigation: interactive widgets (including checkboxes inside a
        ScrollableFrame) enter navigation directly, without Engagement mode.

        Args:
            scope: If set, searches only inside this container.
                   If None — searches the whole window.
        """
        root = scope or self._root
        result: list[ctk.CTkBaseClass] = []
        self._walk_widgets(root, result)
        return result

    def _walk_widgets(
        self,
        widget: tk.Widget,
        result: list[ctk.CTkBaseClass],
    ) -> None:
        """Recursive widget-tree traversal."""
        # Skip invisible widgets
        try:
            if not widget.winfo_ismapped():
                return
        except Exception:
            return

        if self._is_focusable(widget):
            result.append(widget)

        # Always recurse into children (list containers are not skipped)
        for child in widget.winfo_children():
            self._walk_widgets(child, result)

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
