"""
Модуль очистки системы.

Содержит функции для:
- Проверки и запроса прав администратора.
- Создания точки восстановления Windows.
- Удаления UWP-приложений (через PowerShell Remove-AppxPackage).
- Удаления системных программ (через winget uninstall).
- Применения системных твиков (реестр / групповые политики).

Все деструктивные операции поддерживают режим ``dry_run``,
при котором команды только логируются, но не выполняются.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import winreg
from typing import Callable

from ally_optimizer.config import AppCategory, AppEntry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
#  Тип callback-функции для вывода логов в UI
# ---------------------------------------------------------------------------
# Сигнатура: log_callback(message: str) -> None
LogCallback = Callable[[str], None]


def _default_log(message: str) -> None:
    """Логирует в стандартный logging, если UI-callback не задан."""
    logger.info(message)


# ---------------------------------------------------------------------------
#  Права администратора
# ---------------------------------------------------------------------------

def is_admin() -> bool:
    """Проверяет, запущен ли текущий процесс с правами администратора."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0  # type: ignore[attr-defined]
    except AttributeError:
        # На не-Windows системах (для отладки) считаем, что прав нет.
        return False


def run_as_admin() -> None:
    """Перезапускает текущий скрипт с запросом прав администратора (UAC).

    После вызова текущий процесс завершается (``sys.exit``),
    а новый процесс запускается с повышенными правами.
    """
    script = os.path.abspath(sys.argv[0])
    params = " ".join(sys.argv[1:])

    # ShellExecute с глаголом "runas" запускает процесс от имени админа.
    ctypes.windll.shell32.ShellExecuteW(  # type: ignore[attr-defined]
        None,           # hwnd
        "runas",        # lpOperation — запрос повышения прав
        sys.executable, # lpFile      — путь к python.exe
        f'"{script}" {params}',  # lpParameters
        None,           # lpDirectory
        1,              # nShowCmd (SW_SHOWNORMAL)
    )
    sys.exit(0)


# ---------------------------------------------------------------------------
#  Точка восстановления
# ---------------------------------------------------------------------------

def create_restore_point(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Создаёт точку восстановления Windows.

    Перед созданием временно отключает ограничение Windows
    на создание не более 1 точки в 24 часа (через реестр).
    Использует ASCII-описание для надёжной работы с любой кодировкой.

    Args:
        log: Callback для вывода сообщений в UI.
        dry_run: Если True — только логирует команду.

    Returns:
        True, если точка создана (или dry_run), False при ошибке.
    """
    # ASCII-описание, чтобы избежать проблем с кодировкой (OEM / CP1251 / UTF-8)
    description = "Ally_X_Optimizer_Restore_Point"
    reg_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\SystemRestore"
    freq_value_name = "SystemRestorePointCreationFrequency"

    log("⏳ Создание точки восстановления...")

    if dry_run:
        log(f"   [DRY RUN] Реестр: HKLM\\{reg_path}\\{freq_value_name} = 0")
        log(f"   [DRY RUN] PowerShell: Enable-ComputerRestore -Drive 'C:\\'")
        log(f"   [DRY RUN] PowerShell: Checkpoint-Computer -Description '{description}'")
        return True

    # 1. Временно отключаем ограничение частоты создания точек (DWORD = 0)
    try:
        key = winreg.CreateKeyEx(
            winreg.HKEY_LOCAL_MACHINE,
            reg_path,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY,
        )
        winreg.SetValueEx(key, freq_value_name, 0, winreg.REG_DWORD, 0)
        winreg.CloseKey(key)
        log("   ⚙️ Ограничение частоты создания точек отключено.")
    except OSError as exc:
        log(f"   ⚠️ Не удалось отключить лимит частоты: {exc}. Пробуем продолжить...")

    # 2. Включаем защиту системы на диске C: (безопасный вызов списком аргументов)
    enable_cmd = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-Command", "Enable-ComputerRestore -Drive 'C:\\'",
    ]
    # 3. Создаём точку восстановления
    create_cmd = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-Command",
        f"Checkpoint-Computer -Description '{description}' -RestorePointType 'MODIFY_SETTINGS'",
    ]

    try:
        subprocess.run(enable_cmd, capture_output=True, text=True, check=True)
        subprocess.run(create_cmd, capture_output=True, text=True, check=True)
        log("✅ Точка восстановления создана успешно.")
        return True
    except subprocess.CalledProcessError as exc:
        error_msg = exc.stderr.strip() if exc.stderr else str(exc)
        log(f"❌ Ошибка при создании точки восстановления: {error_msg}")
        return False
    except Exception as exc:  # noqa: BLE001
        log(f"❌ Системная ошибка при создании точки восстановления: {exc}")
        return False


# ---------------------------------------------------------------------------
#  Удаление UWP-приложений
# ---------------------------------------------------------------------------

def remove_uwp_app(
    app: AppEntry,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Удаляет UWP-приложение через ``Get-AppxPackage | Remove-AppxPackage``.

    Удаление выполняется для **всех пользователей** (``-AllUsers``).

    Args:
        app: Описание приложения из ``config.py``.
        log: Callback для вывода сообщений.
        dry_run: Если True — только логирует.

    Returns:
        True при успешном удалении (или dry_run), False при ошибке.
    """
    pattern = app.package_id  # Напр. "*BingWeather*"
    cmd = (
        f'powershell -NoProfile -Command "'
        f"Get-AppxPackage '{pattern}' -AllUsers | Remove-AppxPackage -AllUsers"
        f'"'
    )

    log(f"🗑️  Удаление UWP: {app.display_name}...")

    if dry_run:
        log(f"   [DRY RUN] {cmd}")
        return True

    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
        )
        # Remove-AppxPackage не всегда возвращает ненулевой код при ошибке,
        # поэтому дополнительно проверяем stderr.
        if result.returncode != 0 or (result.stderr and "error" in result.stderr.lower()):
            # Пакет может быть уже удалён — это не ошибка.
            if "not found" in (result.stderr or "").lower() or not result.stderr.strip():
                log(f"   ⚠️  {app.display_name} — уже удалено или не найдено.")
                return True
            log(f"   ❌ Ошибка: {result.stderr.strip()}")
            return False

        log(f"   ✅ {app.display_name} — удалено.")
        return True

    except Exception as exc:  # noqa: BLE001
        log(f"   ❌ Исключение при удалении {app.display_name}: {exc}")
        return False


# ---------------------------------------------------------------------------
#  Удаление системных программ (через winget)
# ---------------------------------------------------------------------------

def uninstall_program(
    app: AppEntry,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Удаляет программу через ``winget uninstall``.

    Args:
        app: Описание приложения из ``config.py``.
        log: Callback для вывода сообщений.
        dry_run: Если True — только логирует.

    Returns:
        True при успехе, False при ошибке.
    """
    winget_id = app.package_id  # Напр. "Microsoft.OneDrive"
    cmd = (
        f'winget uninstall --id "{winget_id}" '
        f"--silent --accept-source-agreements --disable-interactivity"
    )

    log(f"🗑️  Удаление программы: {app.display_name}...")

    if dry_run:
        log(f"   [DRY RUN] {cmd}")
        return True

    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip() if result.stderr else ""
            stdout = result.stdout.strip() if result.stdout else ""
            if "no installed package" in (stderr + stdout).lower():
                log(f"   ⚠️  {app.display_name} — не установлено.")
                return True
            log(f"   ❌ Ошибка: {stderr or stdout}")
            return False

        log(f"   ✅ {app.display_name} — удалено.")
        return True

    except Exception as exc:  # noqa: BLE001
        log(f"   ❌ Исключение: {exc}")
        return False


# ---------------------------------------------------------------------------
#  Удаление приложения (универсальный маршрутизатор)
# ---------------------------------------------------------------------------

def remove_app(
    app: AppEntry,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Удаляет приложение, выбирая метод по категории (UWP или WINGET).

    Args:
        app: Описание приложения.
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True при успехе, False при ошибке.
    """
    if app.category == AppCategory.UWP:
        return remove_uwp_app(app, log=log, dry_run=dry_run)
    if app.category == AppCategory.WINGET:
        return uninstall_program(app, log=log, dry_run=dry_run)

    log(f"   ❌ Неизвестная категория для {app.display_name}: {app.category}")
    return False


# ---------------------------------------------------------------------------
#  Системные твики — Edge
# ---------------------------------------------------------------------------

def _set_registry_value(
    hive: int,
    key_path: str,
    value_name: str,
    value_data: int | str,
    value_type: int = winreg.REG_DWORD,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Создаёт или изменяет значение в реестре Windows.

    Если ключ (папка) не существует — создаёт его рекурсивно.

    Args:
        hive: Корень реестра (напр. ``winreg.HKEY_LOCAL_MACHINE``).
        key_path: Путь к ключу (напр. ``SOFTWARE\\Policies\\Microsoft\\Edge``).
        value_name: Имя параметра.
        value_data: Данные параметра.
        value_type: Тип параметра (REG_DWORD, REG_SZ и т.д.).
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True при успехе, False при ошибке.
    """
    hive_names = {
        winreg.HKEY_LOCAL_MACHINE: "HKLM",
        winreg.HKEY_CURRENT_USER: "HKCU",
    }
    hive_name = hive_names.get(hive, str(hive))
    full_path = f"{hive_name}\\{key_path}\\{value_name}"

    if dry_run:
        log(f"   [DRY RUN] Реестр: {full_path} = {value_data}")
        return True

    try:
        key = winreg.CreateKeyEx(
            hive,
            key_path,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY,
        )
        winreg.SetValueEx(key, value_name, 0, value_type, value_data)
        winreg.CloseKey(key)
        log(f"   ✅ Реестр: {full_path} = {value_data}")
        return True
    except OSError as exc:
        log(f"   ❌ Ошибка реестра ({full_path}): {exc}")
        return False


def disable_edge_background(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Отключает фоновую работу и автозапуск Microsoft Edge.

    Изменяемые ключи реестра:
    - ``HKLM\\SOFTWARE\\Policies\\Microsoft\\Edge\\BackgroundModeEnabled`` = 0
    - ``HKLM\\SOFTWARE\\Policies\\Microsoft\\Edge\\StartupBoostEnabled`` = 0
    - ``HKCU\\SOFTWARE\\Microsoft\\Edge\\Main\\AllowPrelaunch`` = 0

    Args:
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True если все ключи установлены, False при хотя бы одной ошибке.
    """
    log("🔧 Отключение фонового режима Microsoft Edge...")
    success = True

    # Запретить Edge работать в фоне (через Group Policy)
    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Edge",
        "BackgroundModeEnabled",
        0,
        log=log, dry_run=dry_run,
    )

    # Отключить Startup Boost (предварительную загрузку Edge при старте)
    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Edge",
        "StartupBoostEnabled",
        0,
        log=log, dry_run=dry_run,
    )

    # Запретить предзапуск Edge для текущего пользователя
    success &= _set_registry_value(
        winreg.HKEY_CURRENT_USER,
        r"SOFTWARE\Microsoft\Edge\Main",
        "AllowPrelaunch",
        0,
        log=log, dry_run=dry_run,
    )

    return success


def revert_edge_background(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Включает фоновую работу и автозапуск Microsoft Edge."""
    log("↩️ Включение фонового режима Microsoft Edge...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", "BackgroundModeEnabled", 1, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", "StartupBoostEnabled", 1, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Edge\Main", "AllowPrelaunch", 1, log=log, dry_run=dry_run)
    return success


def uninstall_edge_hardcore(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Агрессивное удаление Microsoft Edge из системы.

    Использует встроенный деинсталлятор Edge с флагом ``--force-uninstall``.

    .. warning::
        Это может повлиять на работу некоторых компонентов Windows,
        завязанных на Edge (WebView2, встроенные веб-страницы настроек).

    Args:
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True при успехе, False при ошибке.
    """
    log("⚠️  Полное удаление Microsoft Edge (HARDCORE)...")

    # Ищем путь к деинсталлятору Edge.
    # Стандартный путь: C:\Program Files (x86)\Microsoft\Edge\Application\<version>\Installer\setup.exe
    edge_base = r"C:\Program Files (x86)\Microsoft\Edge\Application"

    if dry_run:
        log(f"   [DRY RUN] Поиск Edge в {edge_base}...")
        log("   [DRY RUN] setup.exe --uninstall --system-level --force-uninstall")
        return True

    if not os.path.isdir(edge_base):
        log("   ⚠️  Папка Edge не найдена — возможно, уже удалён.")
        return True

    # Находим папки с версиями (напр. 120.0.2210.133)
    versions = [
        d for d in os.listdir(edge_base)
        if os.path.isdir(os.path.join(edge_base, d)) and d[0].isdigit()
    ]

    if not versions:
        log("   ⚠️  Версии Edge не найдены — возможно, уже удалён.")
        return True

    success = True
    for version in versions:
        setup_path = os.path.join(edge_base, version, "Installer", "setup.exe")
        if not os.path.isfile(setup_path):
            log(f"   ⚠️  setup.exe не найден для версии {version}.")
            continue

        cmd = f'"{setup_path}" --uninstall --system-level --force-uninstall'
        log(f"   🔨 Удаление Edge {version}...")

        try:
            result = subprocess.run(
                cmd, shell=True, capture_output=True, text=True,
            )
            if result.returncode != 0:
                log(f"   ❌ Ошибка (код {result.returncode}): {result.stderr.strip()}")
                success = False
            else:
                log(f"   ✅ Edge {version} удалён.")
        except Exception as exc:  # noqa: BLE001
            log(f"   ❌ Исключение: {exc}")
            success = False

    return success


# ---------------------------------------------------------------------------
#  Системные твики — Виджеты
# ---------------------------------------------------------------------------

def disable_widgets(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Полностью отключает панель виджетов Windows (боковая реклама).

    Изменяемые ключи:
    - ``HKLM\\SOFTWARE\\Policies\\Microsoft\\Dsh\\AllowNewsAndInterests`` = 0
    - ``HKLM\\SOFTWARE\\Microsoft\\PolicyManager\\default\\NewsAndInterests\\AllowNewsAndInterests\\value`` = 0

    Args:
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True если все ключи установлены.
    """
    log("🔧 Отключение виджетов (боковая панель)...")
    success = True

    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Dsh",
        "AllowNewsAndInterests",
        0,
        log=log, dry_run=dry_run,
    )

    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\PolicyManager\default\NewsAndInterests\AllowNewsAndInterests",
        "value",
        0,
        log=log, dry_run=dry_run,
    )

    return success


def revert_widgets(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Включает панель виджетов Windows."""
    log("↩️ Включение виджетов (боковая панель)...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Dsh", "AllowNewsAndInterests", 1, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\PolicyManager\default\NewsAndInterests\AllowNewsAndInterests", "value", 1, log=log, dry_run=dry_run)
    return success


# ---------------------------------------------------------------------------
#  Системные твики — Телеметрия
# ---------------------------------------------------------------------------

def disable_telemetry(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Ограничивает отправку телеметрии Windows до минимального уровня.

    Изменяемые ключи:
    - ``HKLM\\SOFTWARE\\Policies\\Microsoft\\Windows\\DataCollection\\AllowTelemetry`` = 0
    - ``HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\DataCollection\\AllowTelemetry`` = 0

    Args:
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True если все ключи установлены.
    """
    log("🔧 Ограничение телеметрии Windows...")
    success = True

    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
        "AllowTelemetry",
        0,
        log=log, dry_run=dry_run,
    )

    success &= _set_registry_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection",
        "AllowTelemetry",
        0,
        log=log, dry_run=dry_run,
    )

    return success


def revert_telemetry(
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Возвращает телеметрию Windows на стандартный уровень (3 = Full)."""
    log("↩️ Возврат телеметрии Windows на стандартный уровень...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 3, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection", "AllowTelemetry", 3, log=log, dry_run=dry_run)
    return success


# ---------------------------------------------------------------------------
#  Системные твики — Ryzen Z2 Extreme
# ---------------------------------------------------------------------------

def apply_z2_vbs_disable(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Отключение VBS и Изоляции ядра...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard", "EnableVirtualizationBasedSecurity", 0, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled", 0, log=log, dry_run=dry_run)
    
    cmd = "bcdedit /set hypervisorlaunchtype off"
    if dry_run:
        log(f"   [DRY RUN] cmd: {cmd}")
    else:
        try:
            subprocess.run(cmd, shell=True, capture_output=True, check=True)
            log("   ✅ VBS отключен в bcdedit.")
        except subprocess.CalledProcessError as e:
            log(f"   ❌ Ошибка bcdedit: {e}")
            success = False
    return success

def revert_z2_vbs_disable(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Включение VBS и Изоляции ядра...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard", "EnableVirtualizationBasedSecurity", 1, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled", 1, log=log, dry_run=dry_run)
    
    cmd = "bcdedit /set hypervisorlaunchtype auto"
    if dry_run:
        log(f"   [DRY RUN] cmd: {cmd}")
    else:
        try:
            subprocess.run(cmd, shell=True, capture_output=True, check=True)
            log("   ✅ VBS включен в bcdedit.")
        except subprocess.CalledProcessError as e:
            log(f"   ❌ Ошибка bcdedit: {e}")
            success = False
    return success

def _run_ps_command(
    cmd: str,
    desc: str,
    log: LogCallback,
    dry_run: bool,
    *,
    soft: bool = False,
) -> bool:

    if dry_run:
        log(f"   [DRY RUN] PowerShell: {cmd}")
        return True
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except Exception as e:  # launch failure (powershell missing, etc.)
        log(f"   ❌ Не удалось запустить PowerShell ({desc}): {e}")
        return False

    if result.returncode == 0:
        log(f"   ✅ {desc}")
        return True

    err_lines = [ln for ln in (result.stderr or "").splitlines() if ln.strip()]
    detail = err_lines[-1].strip() if err_lines else f"код выхода {result.returncode}"
    if soft:
        log(f"   ⚠️ {desc}: пропущено ({detail})")
        return True
    log(f"   ❌ Ошибка PowerShell ({desc}): {detail}")
    return False

def apply_z2_memory_compression(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Отключение Сжатия памяти...")
    return _run_ps_command("Disable-MMAgent -mc", "Сжатие памяти отключено", log, dry_run)

def revert_z2_memory_compression(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Включение Сжатия памяти...")
    return _run_ps_command("Enable-MMAgent -mc", "Сжатие памяти включено", log, dry_run)

def apply_z2_amd_events(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Деактивация AMD External Events Utility...")
    success = True
    success &= _run_ps_command('Stop-Service -Name "AmdExternalEventsUtility" -Force -ErrorAction SilentlyContinue', "Служба остановлена", log, dry_run, soft=True)
    success &= _run_ps_command('Set-Service -Name "AmdExternalEventsUtility" -StartupType Disabled -ErrorAction SilentlyContinue', "Служба отключена", log, dry_run, soft=True)
    return success

def revert_z2_amd_events(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Активация AMD External Events Utility...")
    success = True
    success &= _run_ps_command('Set-Service -Name "AmdExternalEventsUtility" -StartupType Automatic -ErrorAction SilentlyContinue', "Автозапуск службы включен", log, dry_run, soft=True)
    success &= _run_ps_command('Start-Service -Name "AmdExternalEventsUtility" -ErrorAction SilentlyContinue', "Служба запущена", log, dry_run, soft=True)
    return success

def apply_z2_fso_gamedvr(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Отключение FSO и GameDVR...")
    success = True
    success &= _set_registry_value(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_FSEBehaviorMode", 2, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\GameDVR", "AllowGameDVR", 0, log=log, dry_run=dry_run)
    return success

def revert_z2_fso_gamedvr(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Включение FSO и GameDVR...")
    success = True
    success &= _set_registry_value(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 1, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_FSEBehaviorMode", 0, log=log, dry_run=dry_run)
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\GameDVR", "AllowGameDVR", 1, log=log, dry_run=dry_run)
    return success

def _set_ulps(value: int, log: LogCallback, dry_run: bool) -> bool:
    base_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    success = True
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_path) as key:
            i = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(key, i)
                    i += 1
                    subkey_path = f"{base_path}\\{subkey_name}"
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey_path) as subkey:
                            try:
                                winreg.QueryValueEx(subkey, "EnableUlps")
                                _set_registry_value(winreg.HKEY_LOCAL_MACHINE, subkey_path, "EnableUlps", value, log=log, dry_run=dry_run)
                            except OSError:
                                pass # Value doesn't exist, skip
                    except OSError:
                        pass
                except OSError:
                    break
    except OSError as exc:
        if not dry_run:
            log(f"   ⚠️ Ошибка доступа к классу видеоадаптеров (ULPS): {exc}")
            success = False
    return success

def apply_z2_mpo_ulps(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Отключение MPO и ULPS...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "OverlayTestMode", 5, log=log, dry_run=dry_run)
    success &= _set_ulps(0, log, dry_run)
    return success

def revert_z2_mpo_ulps(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Включение MPO и ULPS...")
    success = True
    success &= _set_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "OverlayTestMode", 0, log=log, dry_run=dry_run)
    success &= _set_ulps(1, log, dry_run)
    return success

def apply_z2_etw_telemetry(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("🔧 [Z2] Отключение службы DiagTrack (ETW)...")
    success = True
    success &= _run_ps_command('Stop-Service -Name "DiagTrack" -Force -ErrorAction SilentlyContinue', "Служба остановлена", log, dry_run, soft=True)
    success &= _run_ps_command('Set-Service -Name "DiagTrack" -StartupType Disabled -ErrorAction SilentlyContinue', "Служба отключена", log, dry_run, soft=True)
    return success

def revert_z2_etw_telemetry(log: LogCallback = _default_log, dry_run: bool = False) -> bool:
    log("↩️ [Z2] Активация службы DiagTrack (ETW)...")
    success = True
    success &= _run_ps_command('Set-Service -Name "DiagTrack" -StartupType Automatic -ErrorAction SilentlyContinue', "Автозапуск службы включен", log, dry_run, soft=True)
    success &= _run_ps_command('Start-Service -Name "DiagTrack" -ErrorAction SilentlyContinue', "Служба запущена", log, dry_run, soft=True)
    return success


# ---------------------------------------------------------------------------
#  Диспетчер твиков (маршрутизатор)
# ---------------------------------------------------------------------------

# Маппинг tweak_id → функция-обработчик (Применение).
APPLY_HANDLERS: dict[str, Callable[..., bool]] = {
    "edge_disable_background": disable_edge_background,
    "edge_uninstall": uninstall_edge_hardcore,
    "widgets_disable": disable_widgets,
    "telemetry_disable": disable_telemetry,
    "z2_vbs_disable": apply_z2_vbs_disable,
    "z2_memory_compression": apply_z2_memory_compression,
    "z2_amd_events": apply_z2_amd_events,
    "z2_fso_gamedvr": apply_z2_fso_gamedvr,
    "z2_mpo_ulps": apply_z2_mpo_ulps,
    "z2_etw_telemetry": apply_z2_etw_telemetry,
}

# Маппинг tweak_id → функция-обработчик (Откат).
REVERT_HANDLERS: dict[str, Callable[..., bool]] = {
    "edge_disable_background": revert_edge_background,
    "widgets_disable": revert_widgets,
    "telemetry_disable": revert_telemetry,
    "z2_vbs_disable": revert_z2_vbs_disable,
    "z2_memory_compression": revert_z2_memory_compression,
    "z2_amd_events": revert_z2_amd_events,
    "z2_fso_gamedvr": revert_z2_fso_gamedvr,
    "z2_mpo_ulps": revert_z2_mpo_ulps,
    "z2_etw_telemetry": revert_z2_etw_telemetry,
}


def apply_tweak(
    tweak_id: str,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Применяет системный твик по его идентификатору.

    Args:
        tweak_id: Ключ из ``ALL_TWEAKS`` / ``APPLY_HANDLERS``.
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True при успехе.
    """
    handler = APPLY_HANDLERS.get(tweak_id)
    if handler is None:
        log(f"❌ Неизвестный твик: {tweak_id}")
        return False
    return handler(log=log, dry_run=dry_run)

def revert_tweak(
    tweak_id: str,
    log: LogCallback = _default_log,
    dry_run: bool = False,
) -> bool:
    """Отменяет (откатывает) системный твик по его идентификатору.

    Args:
        tweak_id: Ключ из ``ALL_TWEAKS`` / ``REVERT_HANDLERS``.
        log: Callback для логирования.
        dry_run: Режим эмуляции.

    Returns:
        True при успехе.
    """
    handler = REVERT_HANDLERS.get(tweak_id)
    if handler is None:
        log(f"❌ Нет функции отката для твика: {tweak_id}")
        return False
    return handler(log=log, dry_run=dry_run)
