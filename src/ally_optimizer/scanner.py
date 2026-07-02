import os
import subprocess
import winreg
from fnmatch import fnmatch

def scan_uwp_apps(uwp_dict: dict) -> dict[str, bool]:
    """Сканирует установленные UWP приложения."""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-AppxPackage | Select-Object -ExpandProperty Name"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        installed = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    except Exception:
        installed = []
    
    status = {}
    for key, app in uwp_dict.items():
        pattern = app.package_id
        status[key] = any(fnmatch(pkg, pattern) for pkg in installed)
    return status

_WINGET_ID_ALIASES: dict[str, list[str]] = {
    "Microsoft.Office.Desktop": [
        "Microsoft.Office.Desktop",
        "Microsoft.Office",
        "Microsoft.Office365",
    ],
}


def _winget_has(package_id: str) -> bool:
    for candidate in _WINGET_ID_ALIASES.get(package_id, [package_id]):
        try:
            res = subprocess.run(
                [
                    "winget", "list",
                    "--id", candidate,
                    "--exact",
                    "--accept-source-agreements",
                    "--disable-interactivity",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            continue
        if res.returncode == 0 and candidate.lower() in (res.stdout or "").lower():
            return True
    return False


def scan_winget_apps(winget_dict: dict) -> dict[str, bool]:
    """Сканирует приложения Winget."""
    status = {}
    for key, app in winget_dict.items():
        status[key] = _winget_has(app.package_id)
    return status

def _check_registry(hive: int, key_path: str, value_name: str, expected_value: int | str) -> bool:
    try:
        with winreg.OpenKey(hive, key_path) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return val == expected_value
    except OSError:
        return False

def check_tweak_applied(tweak_id: str) -> bool:
    if tweak_id == "edge_disable_background":
        v1 = _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", "BackgroundModeEnabled", 0)
        v2 = _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", "StartupBoostEnabled", 0)
        return v1 and v2
    elif tweak_id == "widgets_disable":
        return _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Dsh", "AllowNewsAndInterests", 0)
    elif tweak_id == "telemetry_disable":
        return _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 0)
    elif tweak_id == "edge_uninstall":
        edge_base = r"C:\Program Files (x86)\Microsoft\Edge\Application"
        if not os.path.exists(edge_base):
            return True
        return not any(d for d in os.listdir(edge_base) if d[0].isdigit())
    elif tweak_id == "z2_vbs_disable":
        return _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard", "EnableVirtualizationBasedSecurity", 0)
    elif tweak_id == "z2_memory_compression":
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-MMAgent | Select-Object -ExpandProperty MemoryCompression"],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            return "False" in res.stdout
        except Exception:
            return False
    elif tweak_id == "z2_amd_events":
        try:
            res = subprocess.run(
                ["sc", "query", "AmdExternalEventsUtility"],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            return "STATE" in res.stdout and "STOPPED" in res.stdout
        except Exception:
            return True
    elif tweak_id == "z2_fso_gamedvr":
        v1 = _check_registry(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0)
        v2 = _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\GameDVR", "AllowGameDVR", 0)
        return v1 and v2
    elif tweak_id == "z2_mpo_ulps":
        return _check_registry(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "OverlayTestMode", 5)
    elif tweak_id == "z2_etw_telemetry":
        try:
            res = subprocess.run(
                ["sc", "query", "DiagTrack"],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            return "STATE" in res.stdout and "STOPPED" in res.stdout
        except Exception:
            return True
    return False

def scan_tweaks(tweaks_dict: dict) -> dict[str, bool]:
    """Сканирует примененные твики."""
    status = {}
    for key in tweaks_dict.keys():
        status[key] = check_tweak_applied(key)
    return status
