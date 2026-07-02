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

        # Ordered (left→right) panel-container getters for deterministic
        # LEFT/RIGHT hopping between regions (e.g. sidebar ↔ active tab).
        self._panel_getters: list = []

        # Map: id(widget) → original border styles (to restore the highlight)
        self._original_borders: dict[int, tuple[str, int]] = {}
        # Map: id(widget) → original text color (checkbox-like widgets repaint
        # their border with fg_color when checked, hiding the border highlight,
        # so we also recolor the label text as a state-independent indicator).
        self._original_text: dict[int, str] = {}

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

        # Horizontal moves are panel-aware: navigate within the current panel
        # and only hop to a neighbouring panel at the panel's edge. This makes
        # "enter the right pane / go back to sidebar" reliable across the big
        # vertical gap between columns, without falsely hopping while moving
        # between two adjacent controls inside the same panel.
        if direction in ("LEFT", "RIGHT") and self._panel_getters:
            if self._move_horizontal(current, candidates, direction):
                return

        best = self._find_nearest(current, candidates, direction)
        if best is not None:
            self._set_focus(best)

    # ------------------------------------------------------------------
    #  Panel-aware navigation (sidebar ↔ active tab content)
    # ------------------------------------------------------------------

    def set_panels(self, panel_getters: list) -> None:
        """Registers ordered (left→right) container getters.

        Each getter returns a container widget (or ``None``). A LEFT/RIGHT move
        that cannot stay meaningfully inside the current panel hops into the
        adjacent one. Passing an empty list disables hopping (pure XY nav).
        """
        self._panel_getters = list(panel_getters)

    def _resolved_panels(self) -> list:
        panels = []
        for getter in self._panel_getters:
            try:
                panels.append(getter())
            except Exception:
                panels.append(None)
        return panels

    @staticmethod
    def _is_descendant(widget: tk.Widget, container: tk.Widget | None) -> bool:
        """True if ``widget`` is ``container`` or nested inside it.

        Uses Tk widget pathnames (hierarchical, e.g. ``.a.b.c``) so it stays
        correct even when CustomTkinter reparents children of a
        ``CTkScrollableFrame`` into an internal canvas frame.
        """
        if container is None or widget is None:
            return False
        try:
            wp = str(widget)
            cp = str(container)
            return wp == cp or wp.startswith(cp + ".")
        except Exception:
            return False

    def _panel_index(self, widget: tk.Widget, panels: list) -> int | None:
        for i, container in enumerate(panels):
            if self._is_descendant(widget, container):
                return i
        return None

    def _first_focusable_in(
        self,
        container: tk.Widget | None,
        near_y: int | None = None,
    ) -> ctk.CTkBaseClass | None:
        """Returns a focusable widget inside ``container``.

        Prefers the one closest to ``near_y`` (so entering a panel lands near
        the current vertical position), falling back to the top-most.
        """
        if container is None:
            return None
        found: list[ctk.CTkBaseClass] = []
        self._walk_widgets(container, found)
        if not found:
            return None
        if near_y is None:
            return min(found, key=lambda w: self._get_center(w)[1])
        return min(
            found,
            key=lambda w: (abs(self._get_center(w)[1] - near_y), self._get_center(w)[1]),
        )

    def _move_horizontal(
        self,
        current: ctk.CTkBaseClass,
        candidates: list[ctk.CTkBaseClass],
        direction: str,
    ) -> bool:
        """Handles a LEFT/RIGHT move with panel awareness.

        Returns ``True`` if the move was handled (focus set, or intentionally
        kept at an outer edge). Returns ``False`` only when ``current`` is not
        inside any registered panel, letting the caller fall back to plain
        geometric navigation.
        """
        panels = self._resolved_panels()
        ci = self._panel_index(current, panels)
        if ci is None:
            return False  # not in a panel — defer to global geometry

        # Prefer the nearest *genuinely horizontal* neighbour within the same
        # panel. The horizontal cone (|dx| ≥ |dy|) is essential: widgets in a
        # vertical column (e.g. the sidebar checkboxes) have slightly different
        # centre-x due to varying label widths, and without the cone a widget
        # one row below would count as "to the right" and block the panel hop.
        cx, cy = self._get_center(current)
        same_panel = []
        for w in candidates:
            if w is current or self._panel_index(w, panels) != ci:
                continue
            wx, wy = self._get_center(w)
            dx, dy = wx - cx, wy - cy
            if not self._is_in_direction(dx, dy, direction):
                continue
            if abs(dx) < abs(dy):
                continue  # predominantly vertical — not a same-row move
            same_panel.append(w)

        best_same = self._find_nearest(current, same_panel, direction)
        if best_same is not None:
            self._set_focus(best_same)
            return True

        # At the panel edge: hop into the adjacent panel (near the current row).
        ti = ci + (1 if direction == "RIGHT" else -1)
        if 0 <= ti < len(panels):
            target = self._first_focusable_in(
                panels[ti], near_y=self._get_center(current)[1]
            )
            if target is not None:
                self._set_focus(target)
        return True  # handled (no wrap-around past the outermost panels)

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
        )
        # NB: CTkSegmentedButton is intentionally absent — it exposes its
        # segments as inner CTkButtons, which are the real navigation targets.
        # Skipping the container avoids a redundant focus stop between segments.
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

        # Checkbox-like widgets recolor their border to fg_color when checked,
        # which hides the gold border. Recolor the label text too so the focus
        # is visible regardless of the check state.
        if isinstance(widget, (ctk.CTkCheckBox, ctk.CTkSwitch, ctk.CTkRadioButton)):
            try:
                if wid not in self._original_text:
                    self._original_text[wid] = widget.cget("text_color")
                widget.configure(text_color=_FOCUS_BORDER_COLOR)
            except Exception:
                pass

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
        if wid in self._original_text:
            orig_text_color = self._original_text.pop(wid)
            try:
                widget.configure(text_color=orig_text_color)
            except Exception:
                pass
