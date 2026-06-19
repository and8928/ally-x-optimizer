"""
Скрипт сборки Ally X Optimizer в единый .exe файл.

Использует PyInstaller для компиляции проекта.
Запуск: py -3.13 build.py
"""

import subprocess
import sys
from pathlib import Path

# Корень проекта
PROJECT_ROOT = Path(__file__).parent.resolve()
ENTRY_POINT = PROJECT_ROOT / "src" / "ally_optimizer" / "main.py"
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build"
APP_NAME = "AllyXOptimizer"


def main() -> None:
    """Запускает PyInstaller для сборки .exe."""

    print(f"[BUILD] Сборка {APP_NAME}...")
    print(f"   Точка входа: {ENTRY_POINT}")
    print(f"   Выход:       {DIST_DIR / APP_NAME}.exe")
    print()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(ENTRY_POINT),
        "--name", APP_NAME,
        "--onefile",             # Один .exe файл
        "--windowed",            # Без консольного окна
        "--noconfirm",           # Перезаписывать без вопросов
        "--clean",               # Очищать кэш перед сборкой
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR),
        "--specpath", str(PROJECT_ROOT),
        # Явно добавляем пакет customtkinter (содержит .json темы)
        "--collect-all", "customtkinter",
        # Добавляем утилиту PresentMon
        "--add-data", f"{PROJECT_ROOT / 'tools' / 'PresentMon-2.4.1-x64.exe'};tools",
        # Добавляем скомпилированный C# сервис (Self-Contained Publish)
        "--add-data", f"{PROJECT_ROOT / 'tools' / 'hw_service' / 'bin' / 'Release' / 'net10.0' / 'win-x64' / 'publish'};tools/hw_service/bin/Release/net10.0/win-x64/publish",
        # Добавляем наш пакет
        "--paths", str(PROJECT_ROOT / "src"),
    ]

    print("[CMD] Команда:")
    print(f"   {' '.join(cmd)}")
    print()

    result = subprocess.run(cmd)

    if result.returncode == 0:
        exe_path = DIST_DIR / f"{APP_NAME}.exe"
        print()
        print(f"[OK] Сборка завершена успешно!")
        print(f"   Файл: {exe_path}")
        if exe_path.exists():
            size_mb = exe_path.stat().st_size / (1024 * 1024)
            print(f"   Размер: {size_mb:.1f} МБ")
    else:
        print()
        print(f"[ERROR] Ошибка сборки (код {result.returncode})")
        sys.exit(1)


if __name__ == "__main__":
    main()
