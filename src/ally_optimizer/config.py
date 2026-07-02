"""
Конфигурация Ally X Optimizer.

Содержит:
- Полный каталог UWP-приложений и системных программ с маппингом
  на системные идентификаторы пакетов.
- Определения пресетов (какие приложения удалять в каждом режиме).
- Определения системных твиков (Edge, виджеты, телеметрия).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


# ---------------------------------------------------------------------------
#  Перечисления (Enums)
# ---------------------------------------------------------------------------

class AppCategory(Enum):
    """Категория приложения — определяет способ удаления."""
    UWP = auto()          # Удаление через Remove-AppxPackage
    WINGET = auto()       # Удаление через winget uninstall


class TweakCategory(Enum):
    """Категория системного твика — для группировки во вкладках UI."""
    EDGE = auto()
    WIDGETS = auto()
    TELEMETRY = auto()
    RYZEN_Z2_EXTREME = auto()


# ---------------------------------------------------------------------------
#  Структуры данных (Dataclasses)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AppEntry:
    """Описание одного приложения, доступного для удаления."""
    display_name: str
    package_id: str       # UWP: wildcard для Get-AppxPackage, WINGET: ID пакета
    category: AppCategory
    description: str = ""


@dataclass(frozen=True)
class TweakEntry:
    """Описание одного системного твика (реестр / политики)."""
    display_name: str
    tweak_id: str
    category: TweakCategory
    description: str = ""
    is_dangerous: bool = False
    can_revert: bool = False


@dataclass(frozen=True)
class Profile:
    """Профиль сохранения — описывает, какие приложения НЕ нужно удалять."""
    name: str
    description: str
    protected_apps: frozenset[str]  # Ключи из ALL_APPS, которые будут оставлены


# ---------------------------------------------------------------------------
#  Каталог UWP-приложений
# ---------------------------------------------------------------------------
# Ключ словаря = уникальный ID для использования в пресетах.
# Значение = AppEntry с данными для удаления.
#
# Источник данных: System_Report.txt (winget list + Get-AppxPackage)
# ---------------------------------------------------------------------------

UWP_APPS: dict[str, AppEntry] = {
    # --- Явный мусор (безопасно удалять на любой конфигурации) ---
    "bing_news": AppEntry(
        display_name="Новости (Bing News)",
        package_id="*BingNews*",
        category=AppCategory.UWP,
        description="Агрегатор новостей Microsoft",
    ),
    "bing_weather": AppEntry(
        display_name="MSN Погода",
        package_id="*BingWeather*",
        category=AppCategory.UWP,
        description="Фоновый виджет погоды",
    ),
    "bing_search": AppEntry(
        display_name="Microsoft Bing",
        package_id="*BingSearch*",
        category=AppCategory.UWP,
        description="Поиск Bing, встроенный в систему.",
    ),
    "solitaire": AppEntry(
        display_name="Solitaire и казуальные игры",
        package_id="*MicrosoftSolitaireCollection*",
        category=AppCategory.UWP,
        description="Косынка с рекламой. Занимает место.",
    ),
    "clipchamp": AppEntry(
        display_name="Clipchamp (видеоредактор)",
        package_id="*Clipchamp*",
        category=AppCategory.UWP,
        description="Встроенный видеоредактор Microsoft. Тяжёлый.",
    ),
    "feedback_hub": AppEntry(
        display_name="Центр отзывов",
        package_id="*WindowsFeedbackHub*",
        category=AppCategory.UWP,
        description="Отправка отзывов в Microsoft",
    ),
    "get_help": AppEntry(
        display_name="Техническая поддержка (Get Help)",
        package_id="*GetHelp*",
        category=AppCategory.UWP,
        description="Справка Microsoft",
    ),
    "quick_assist": AppEntry(
        display_name="Быстрая помощь (Quick Assist)",
        package_id="*QuickAssist*",
        category=AppCategory.UWP,
        description="Удалённая помощь",
    ),
    "ms_family": AppEntry(
        display_name="Microsoft Family",
        package_id="*MicrosoftFamily*",
        category=AppCategory.UWP,
        description="Родительский контроль",
    ),
    "ms_todo": AppEntry(
        display_name="Microsoft To Do",
        package_id="*Todos*",
        category=AppCategory.UWP,
        description="Менеджер задач",
    ),
    "ms_teams": AppEntry(
        display_name="Microsoft Teams",
        package_id="*MSTeams*",
        category=AppCategory.UWP,
        description="Мессенджер/видеоконференции. Работает в фоне.",
    ),
    "whiteboard": AppEntry(
        display_name="Microsoft Whiteboard",
        package_id="*Whiteboard*",
        category=AppCategory.UWP,
        description="Интерактивная доска",
    ),
    "power_automate": AppEntry(
        display_name="Power Automate",
        package_id="*PowerAutomateDesktop*",
        category=AppCategory.UWP,
        description="Автоматизация бизнес-процессов",
    ),
    "outlook": AppEntry(
        display_name="Outlook для Windows",
        package_id="*OutlookForWindows*",
        category=AppCategory.UWP,
        description="Почтовый клиент. Работает в фоне.",
    ),
    "your_phone": AppEntry(
        display_name="Связь с телефоном",
        package_id="*YourPhone*",
        category=AppCategory.UWP,
        description="Синхронизация с Android-телефоном.",
    ),
    "mixed_reality": AppEntry(
        display_name="Mixed Reality Link",
        package_id="*MixedReality*",
        category=AppCategory.UWP,
        description="Поддержка VR-гарнитур",
    ),
    "dev_home": AppEntry(
        display_name="Windows Dev Home",
        package_id="*DevHome*",
        category=AppCategory.UWP,
        description="Инструменты разработчика",
    ),
    "cross_device": AppEntry(
        display_name="Узел взаимодействия между устройствами",
        package_id="*CrossDevice*",
        category=AppCategory.UWP,
        description="Синхронизация между ПК. Работает в фоне.",
    ),

    # --- Системные утилиты (удаление зависит от пресета) ---
    "alarms": AppEntry(
        display_name="Часы и будильники",
        package_id="*WindowsAlarms*",
        category=AppCategory.UWP,
        description="Будильники, таймеры, мировое время.",
    ),
    "sound_recorder": AppEntry(
        display_name="Звукозапись Windows",
        package_id="*WindowsSoundRecorder*",
        category=AppCategory.UWP,
        description="Диктофон. Минимальное приложение.",
    ),
    "calculator": AppEntry(
        display_name="Калькулятор Windows",
        package_id="*WindowsCalculator*",
        category=AppCategory.UWP,
        description="Стандартный калькулятор.",
    ),
    "camera": AppEntry(
        display_name="Камера Windows",
        package_id="*WindowsCamera*",
        category=AppCategory.UWP,
        description="Приложение камеры. На Ally нет камеры.",
    ),
    "paint": AppEntry(
        display_name="Paint",
        package_id="*Microsoft.Paint*",
        category=AppCategory.UWP,
        description="Графический редактор.",
    ),
    "sticky_notes": AppEntry(
        display_name="Записки (Sticky Notes)",
        package_id="*MicrosoftStickyNotes*",
        category=AppCategory.UWP,
        description="Стикеры на рабочем столе.",
    ),
    "notepad": AppEntry(
        display_name="Блокнот Windows",
        package_id="*WindowsNotepad*",
        category=AppCategory.UWP,
        description="Текстовый редактор. Осторожно: это замена классического Notepad.",
    ),
    "screen_sketch": AppEntry(
        display_name="Ножницы (Snipping Tool)",
        package_id="*ScreenSketch*",
        category=AppCategory.UWP,
        description="Инструмент для скриншотов.",
    ),
    "photos": AppEntry(
        display_name="Фотографии (Microsoft)",
        package_id="*Microsoft.Windows.Photos*",
        category=AppCategory.UWP,
        description="Просмотрщик фотографий.",
    ),

    # --- Медиа ---
    "media_player": AppEntry(
        display_name="Медиаплеер Windows",
        package_id="*ZuneMusic*",
        category=AppCategory.UWP,
        description="Стандартный медиаплеер (Groove → Media Player).",
    ),
}


# ---------------------------------------------------------------------------
#  Каталог системных программ (удаление через winget)
# ---------------------------------------------------------------------------

SYSTEM_PROGRAMS: dict[str, AppEntry] = {
    "office_365": AppEntry(
        display_name="Microsoft 365 (Office)",
        package_id="Microsoft.Office.Desktop",
        category=AppCategory.WINGET,
        description="Пакет Office (Word, Excel, PowerPoint и т.д.).",
    ),
    "onedrive": AppEntry(
        display_name="Microsoft OneDrive",
        package_id="Microsoft.OneDrive",
        category=AppCategory.WINGET,
        description="Облачное хранилище. Работает в фоне, ~180 МБ ОЗУ.",
    ),
}


# ---------------------------------------------------------------------------
#  Объединённый каталог (для удобства обращения из UI и пресетов)
# ---------------------------------------------------------------------------

ALL_APPS: dict[str, AppEntry] = {**UWP_APPS, **SYSTEM_PROGRAMS}


# ---------------------------------------------------------------------------
#  Системные твики
# ---------------------------------------------------------------------------

ALL_TWEAKS: dict[str, TweakEntry] = {
    "edge_disable_background": TweakEntry(
        display_name="Отключить фоновый режим Edge",
        tweak_id="edge_disable_background",
        category=TweakCategory.EDGE,
        description=(
            "Запрещает Edge работать в фоне после закрытия окна "
            "и отключает предварительную загрузку при старте Windows."
        ),
        can_revert=True,
    ),
    "edge_uninstall": TweakEntry(
        display_name="Полностью удалить Microsoft Edge",
        tweak_id="edge_uninstall",
        category=TweakCategory.EDGE,
        description=(
            "Агрессивное удаление Edge из системы. "
            "Может сломать некоторые веб-компоненты Windows!"
        ),
        is_dangerous=True,
        can_revert=False,
    ),
    "widgets_disable": TweakEntry(
        display_name="Отключить виджеты (боковая панель)",
        tweak_id="widgets_disable",
        category=TweakCategory.WIDGETS,
        description=(
            "Полностью отключает панель виджетов Windows "
            "(реклама, новости, погода на боковой панели)."
        ),
        can_revert=True,
    ),
    "telemetry_disable": TweakEntry(
        display_name="Ограничить телеметрию Windows",
        tweak_id="telemetry_disable",
        category=TweakCategory.TELEMETRY,
        description=(
            "Устанавливает минимальный уровень отправки "
            "диагностических данных в Microsoft."
        ),
        can_revert=True,
    ),
    "z2_vbs_disable": TweakEntry(
        display_name="Отключение VBS & HVCI (Изоляция ядра)",
        tweak_id="z2_vbs_disable",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description=(
            "Внимание (Античиты): Приводит к ошибке VAN9003 и блокировке запуска игр с Riot Vanguard "
            "(Valorant, League of Legends) на Windows 11. Vanguard жестко требует включенной "
            "изоляции ядра (HVCI/VBS)."
        ),
        is_dangerous=True,
        can_revert=True,
    ),
    "z2_memory_compression": TweakEntry(
        display_name="Отключение Сжатия памяти (Memory Compression)",
        tweak_id="z2_memory_compression",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description="Снижает задержки ценой большего использования ОЗУ.",
        can_revert=True,
    ),
    "z2_amd_events": TweakEntry(
        display_name="Деактивация AMD External Events Utility",
        tweak_id="z2_amd_events",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description="Отключает фоновую службу AMD для снижения оверхеда.",
        can_revert=True,
    ),
    "z2_fso_gamedvr": TweakEntry(
        display_name="Отключение Fullscreen Optimizations & GameDVR",
        tweak_id="z2_fso_gamedvr",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description="Отключает оверлеи Windows и полноэкранные оптимизации.",
        can_revert=True,
    ),
    "z2_mpo_ulps": TweakEntry(
        display_name="Отключение MPO & ULPS (AMD Driver Tweaks)",
        tweak_id="z2_mpo_ulps",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description="Отключает Multi-Plane Overlay и энергосбережение ULPS.",
        can_revert=True,
    ),
    "z2_etw_telemetry": TweakEntry(
        display_name="Подавление ETW Автологгеров",
        tweak_id="z2_etw_telemetry",
        category=TweakCategory.RYZEN_Z2_EXTREME,
        description=(
            "Внимание (Античиты): Отключение инфраструктуры ETW может расцениваться "
            "Kernel-Level античитами как Defense Evasion. Чревато ошибками VAN 1067, "
            "BSOD и аппаратными банами."
        ),
        is_dangerous=True,
        can_revert=True,
    ),
}


# ---------------------------------------------------------------------------
#  Профили сохранения (Что НЕ удалять)
# ---------------------------------------------------------------------------

PROFILE_MEDIA = Profile(
    name="🎬 Оставить Медиа",
    description="Сохраняет Медиаплеер и Фотографии для просмотра контента.",
    protected_apps=frozenset({"media_player", "photos"}),
)

PROFILE_OFFICE = Profile(
    name="📄 Оставить Офис",
    description="Сохраняет Office 365, OneDrive и Outlook.",
    protected_apps=frozenset({"office_365", "onedrive", "outlook"}),
)

PROFILE_UTILITIES = Profile(
    name="🧮 Оставить Утилиты",
    description="Сохраняет Калькулятор, Блокнот, Будильники, Ножницы, Paint и Записки.",
    protected_apps=frozenset({
        "alarms", "sound_recorder", "calculator", "paint", 
        "sticky_notes", "notepad", "screen_sketch"
    }),
)

ALL_PROFILES: list[Profile] = [
    PROFILE_MEDIA,
    PROFILE_OFFICE,
    PROFILE_UTILITIES,
]

# Твики, которые включены по умолчанию во всех режимах
DEFAULT_TWEAKS: frozenset[str] = frozenset({
    "edge_disable_background",
    "widgets_disable",
    "telemetry_disable",
})


# ---------------------------------------------------------------------------
#  Список приложений, которые НЕЛЬЗЯ трогать (для справки и валидации)
# ---------------------------------------------------------------------------
# Эти пакеты критически важны для работы Asus ROG Ally (X | xbox | xbox ally X).
# Никогда не включать их в пресеты и не показывать в UI для удаления.

PROTECTED_PACKAGES: list[str] = [
    # === ASUS / ROG (управление консолью) ===
    "*ArmouryCrate*",
    "*ASUSCommandCenter*",
    "*AsusOptimization*",
    "*AsusAppService*",
    "*AsusSwitch*",
    "*AsusSystemAnalysis*",
    "*AsusSystemDiagnosis*",
    "*AsusSoftwareManager*",
    "*AsHotplugCtrl*",
    "*ROGLiveService*",
    "*ROGScreenManager*",
    "*AacAmbientLighting*",
    "*AsusOSD*",
    "*GameSDK*",
    "*GlideX*",
    "*LightingService*",
    "*AURA*",
    # === AMD (GPU / чипсет) ===
    "*AMDRadeon*",
    "*amdpmf*",
    # === Xbox / Gaming (встроенный геймпад и Game Pass) ===
    "*GamingApp*",          # Xbox App
    "*GamingServices*",     # Службы игр
    "*XboxGamingOverlay*",  # Game Bar
    "*XboxIdentityProvider*",
    "*Xbox.TCUI*",
    "*GameInput*",
    # === Системные компоненты Windows ===
    "*WindowsStore*",       # Microsoft Store
    "*AppInstaller*",       # winget
    "*WindowsTerminal*",    # Терминал
    "*SecHealthUI*",        # Безопасность Windows
    # === Рантаймы и кодеки ===
    "*VCLibs*",
    "*NET.Native*",
    "*WindowsAppRuntime*",
    "*WinAppRuntime*",
    "*DirectX*",
    "*HEVCVideoExtension*",
    "*VP9VideoExtensions*",
    "*WebpImageExtension*",
    "*HEIFImageExtension*",
    "*RawImageExtension*",
    "*AVCEncoder*",
    "*WebMediaExtensions*",
    # === Аудио ===
    "*DolbyAccess*",
    "*DolbyDigitalPlus*",
    "*RealtekAudio*",
    # === AI / ML (Windows AI, NPU) ===
    "*WindowsWorkload*",
    "*AutoSuperResolution*",  # Auto Super Resolution (RSR/FSR?)
    "*aimgr*",
]
