"""
Модуль нативной поддержки геймпада через XInput.

Содержит фоновый поток ``GamepadPoller``, который опрашивает состояние
Xbox-контроллера (включая встроенный геймпад Asus ROG Ally (X | xbox | xbox ally X) в режиме
«Геймпад») и передаёт события нажатий/стиков в callback-функции.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)

# Безопасный импорт XInput — при отсутствии библиотеки геймпад просто не работает.
try:
    import XInput  # type: ignore[import-untyped]
except ImportError:
    XInput = None  # type: ignore[assignment]
    logger.warning(
        "Библиотека XInput-Python не установлена. "
        "Нативный геймпад недоступен (pip install XInput-Python)."
    )


class GamepadPoller(threading.Thread):
    """Фоновый поток для опроса состояния геймпада через XInput.

    Args:
        button_callback: Вызывается при нажатии кнопки. Получает строку
            с именем кнопки (``"A"``, ``"LEFT_SHOULDER"``, ``"DPAD_DOWN"`` и т.д.).
        stick_callback: Вызывается при значительном наклоне левого стика
            (преобразованном в дискретные ``"DPAD_UP"`` / ``"DPAD_DOWN"``).
    """

    # Порог наклона стика (0.0 – 1.0), при котором генерируется событие
    STICK_THRESHOLD = 0.5
    # Задержка повтора события стика (сек), чтобы не спамить
    STICK_COOLDOWN = 0.25
    # Интервал опроса контроллера (~60 Гц)
    POLL_INTERVAL = 0.015

    def __init__(
        self,
        button_callback: Callable[[str], None],
        stick_callback: Callable[[str], None],
        right_stick_callback: Callable[[float, float], None] | None = None,
    ) -> None:
        super().__init__(name="GamepadPoller", daemon=True)
        self._button_callback = button_callback
        self._stick_callback = stick_callback
        self._right_stick_callback = right_stick_callback
        self._running = False
        self._last_stick_time = 0.0

    # ------------------------------------------------------------------

    def run(self) -> None:
        """Главный цикл потока. Опрашивает контроллер и генерирует события."""
        if XInput is None:
            logger.info("XInput недоступен — поток геймпада не запущен.")
            return

        self._running = True
        logger.info("Поток опроса геймпада запущен.")

        while self._running:
            try:
                # Проверяем подключение контроллера 0 (основной)
                if not XInput.get_connected()[0]:
                    time.sleep(1.0)
                    continue

                # --- Кнопки (event-driven) ---
                for event in XInput.get_events():
                    if event.user_index != 0:
                        continue
                    if event.type == XInput.EVENT_BUTTON_PRESSED:
                        self._button_callback(event.button)

                # --- Левый аналоговый стик → дискретные события (4 направления) ---
                state = XInput.get_state(0)
                sticks = XInput.get_thumb_values(state)
                left_x = sticks[0][0]  # от -1.0 (влево) до +1.0 (вправо)
                left_y = sticks[0][1]  # от -1.0 (вниз) до +1.0 (вверх)

                now = time.time()
                if now - self._last_stick_time > self.STICK_COOLDOWN:
                    # Вертикальная ось (приоритет, если наклон больше)
                    if abs(left_y) >= abs(left_x) and abs(left_y) > self.STICK_THRESHOLD:
                        if left_y > 0:
                            self._stick_callback("DPAD_UP")
                        else:
                            self._stick_callback("DPAD_DOWN")
                        self._last_stick_time = now
                    # Горизонтальная ось
                    elif abs(left_x) > self.STICK_THRESHOLD:
                        if left_x > 0:
                            self._stick_callback("DPAD_RIGHT")
                        else:
                            self._stick_callback("DPAD_LEFT")
                        self._last_stick_time = now

                # --- Правый стик → аналоговые события (для скролла) ---
                if self._right_stick_callback is not None:
                    right_x = sticks[1][0]
                    right_y = sticks[1][1]
                    if abs(right_x) > 0.1 or abs(right_y) > 0.1:  # Мертвая зона
                        self._right_stick_callback(right_x, right_y)

                time.sleep(self.POLL_INTERVAL)

            except Exception as exc:  # noqa: BLE001
                logger.error("Ошибка в потоке геймпада: %s", exc)
                time.sleep(1.0)

        logger.info("Поток опроса геймпада остановлен.")

    def stop(self) -> None:
        """Останавливает цикл опроса."""
        self._running = False
