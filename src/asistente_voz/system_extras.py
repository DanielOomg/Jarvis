"""Windows system extras: brightness, screenshots, PC health status, and weather."""

from __future__ import annotations

import ctypes
import json
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_GIB = 1024 ** 3


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_ulong),
        ("dwHighDateTime", ctypes.c_ulong),
    ]


def _filetime_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def get_brightness() -> int | None:
    """Query current monitor brightness (0-100) via PowerShell WMI."""
    ps_cmd = (
        "$b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
        "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty CurrentBrightness; "
        "if ($null -eq $b) { "
        "$b = Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness "
        "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty CurrentBrightness "
        "}; Write-Output $b"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        if completed.returncode != 0:
            return None
        match = re.search(r"\d+", completed.stdout or "")
        if not match:
            return None
        val = int(match.group(0))
        return max(0, min(100, val))
    except Exception:
        return None


def set_brightness(level: int) -> tuple[bool, str]:
    """Set monitor brightness (0-100) via PowerShell WmiMonitorBrightnessMethods."""
    clamped = max(0, min(100, int(level)))
    ps_cmd = (
        "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
        "-ErrorAction SilentlyContinue | Select-Object -First 1; "
        "if ($null -ne $m) { "
        f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={clamped}}} | Out-Null "
        "} else { "
        "$w = Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods "
        "-ErrorAction Stop | Select-Object -First 1; "
        f"$w.WmiSetBrightness(1, {clamped}) "
        "}"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        if completed.returncode == 0:
            return True, f"Brillo ajustado al {clamped}%."
        return False, "No pude cambiar el brillo de la pantalla en este equipo."
    except Exception:
        return False, "No pude cambiar el brillo de la pantalla en este equipo."


def adjust_brightness(delta: int) -> tuple[bool, str]:
    """Adjust monitor brightness relatively by `delta` percentage points."""
    current = get_brightness()
    if current is None:
        return False, "No pude leer el brillo actual de la pantalla."
    target = max(0, min(100, current + int(delta)))
    return set_brightness(target)


def take_screenshot(
    save_dir: Path | None = None,
) -> tuple[bool, str, Path | None]:
    """Capture the full screen using PIL.ImageGrab and save as PNG."""
    try:
        from PIL import ImageGrab
    except Exception:
        return False, "Pillow (PIL.ImageGrab) no está disponible para capturas.", None

    target_dir = (
        Path(save_dir)
        if save_dir is not None
        else Path.home() / "Pictures" / "Screenshots"
    )
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        image = ImageGrab.grab()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = target_dir / f"captura_{timestamp}.png"
        counter = 1
        while filepath.exists():
            filepath = target_dir / f"captura_{timestamp}_{counter}.png"
            counter += 1
        image.save(filepath, format="PNG")
        return True, f"Captura de pantalla guardada como {filepath.name}.", filepath
    except Exception as exc:
        return False, f"No pude tomar la captura de pantalla: {exc}", None


def _sample_cpu_percent(interval: float = 0.15) -> float | None:
    """Sample Windows CPU utilization via kernel32.GetSystemTimes."""
    try:
        kernel32: Any = ctypes.windll.kernel32  # type: ignore[attr-defined]
        idle1, kern1, user1 = _FILETIME(), _FILETIME(), _FILETIME()
        idle2, kern2, user2 = _FILETIME(), _FILETIME(), _FILETIME()

        if not kernel32.GetSystemTimes(
            ctypes.byref(idle1), ctypes.byref(kern1), ctypes.byref(user1)
        ):
            return None
        time.sleep(max(0.01, interval))
        if not kernel32.GetSystemTimes(
            ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(user2)
        ):
            return None

        d_idle = _filetime_to_int(idle2) - _filetime_to_int(idle1)
        d_kern = _filetime_to_int(kern2) - _filetime_to_int(kern1)
        d_user = _filetime_to_int(user2) - _filetime_to_int(user1)
        d_total = d_kern + d_user
        if d_total <= 0:
            return 0.0
        busy = max(0.0, min(100.0, (1.0 - (d_idle / d_total)) * 100.0))
        return round(busy, 1)
    except Exception:
        return None


def _get_memory_status() -> dict[str, Any]:
    try:
        kernel32: Any = ctypes.windll.kernel32  # type: ignore[attr-defined]
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return {}
        total_gb = round(mem.ullTotalPhys / _GIB, 1)
        used_gb = round((mem.ullTotalPhys - mem.ullAvailPhys) / _GIB, 1)
        return {
            "ram_percent": int(mem.dwMemoryLoad),
            "ram_used_gb": used_gb,
            "ram_total_gb": total_gb,
        }
    except Exception:
        return {}


def _get_battery_status() -> dict[str, Any]:
    try:
        kernel32: Any = ctypes.windll.kernel32  # type: ignore[attr-defined]
        pwr = _SYSTEM_POWER_STATUS()
        if not kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
            return {
                "has_battery": False,
                "battery_percent": None,
                "battery_charging": None,
            }
        # BatteryFlag 128 = no system battery; BatteryLifePercent 255 = unknown.
        flag = pwr.BatteryFlag & 0xFF
        pct = pwr.BatteryLifePercent & 0xFF
        ac_status = pwr.ACLineStatus & 0xFF
        if flag == 128 or pct == 255:
            return {
                "has_battery": False,
                "battery_percent": None,
                "battery_charging": None,
            }
        return {
            "has_battery": True,
            "battery_percent": pct,
            "battery_charging": ac_status == 1,
        }
    except Exception:
        return {
            "has_battery": False,
            "battery_percent": None,
            "battery_charging": None,
        }


def _get_disk_status(path: str = "C:\\") -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
        total_gb = round(usage.total / _GIB, 1)
        free_gb = round(usage.free / _GIB, 1)
        used_pct = round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0
        return {
            "disk_free_gb": free_gb,
            "disk_total_gb": total_gb,
            "disk_used_percent": used_pct,
        }
    except Exception:
        return {}


def get_pc_status() -> dict[str, Any]:
    """Return a dictionary with CPU, RAM, C: disk, and battery metrics."""
    status: dict[str, Any] = {
        "cpu_percent": _sample_cpu_percent(),
        "ram_percent": None,
        "ram_used_gb": None,
        "ram_total_gb": None,
        "disk_free_gb": None,
        "disk_total_gb": None,
        "disk_used_percent": None,
        "has_battery": False,
        "battery_percent": None,
        "battery_charging": None,
    }
    status.update(_get_memory_status())
    status.update(_get_disk_status("C:\\"))
    status.update(_get_battery_status())
    return status


def format_pc_status_spanish(status: dict[str, Any] | None = None) -> str:
    """Format PC health metrics as a natural Spanish summary."""
    data = status if status is not None else get_pc_status()
    parts: list[str] = []

    if data.get("cpu_percent") is not None:
        parts.append(f"CPU al {data['cpu_percent']:.0f}%")

    if data.get("ram_percent") is not None and data.get("ram_total_gb") is not None:
        parts.append(
            f"RAM al {data['ram_percent']}% "
            f"({data['ram_used_gb']} de {data['ram_total_gb']} GB)"
        )

    if data.get("disk_free_gb") is not None and data.get("disk_total_gb") is not None:
        parts.append(
            f"disco C con {data['disk_free_gb']} GB libres de {data['disk_total_gb']} GB"
        )

    if data.get("has_battery") and data.get("battery_percent") is not None:
        estado = "cargando" if data.get("battery_charging") else "sin cargador"
        parts.append(f"batería al {data['battery_percent']}% ({estado})")

    if not parts:
        return "No pude obtener el estado del equipo en este momento."

    return "Estado del equipo: " + ", ".join(parts) + "."


def get_weather(city: str = "") -> tuple[bool, str]:
    """Fetch current weather from wttr.in in Spanish without an API key."""
    clean_city = (city or "").strip()
    encoded_city = urllib.parse.quote(clean_city)
    url = f"https://wttr.in/{encoded_city}?format=j1&lang=es"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Jarvis-Assistant/1.0", "Accept-Language": "es"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
        current = payload["current_condition"][0]
        temp_c = current.get("temp_C", "?")
        feels_c = current.get("FeelsLikeC", temp_c)
        humidity = current.get("humidity", "?")

        desc = ""
        lang_es = current.get("lang_es")
        if isinstance(lang_es, list) and lang_es:
            desc = str(lang_es[0].get("value", "")).strip()
        if not desc:
            weather_desc = current.get("weatherDesc")
            if isinstance(weather_desc, list) and weather_desc:
                desc = str(weather_desc[0].get("value", "")).strip()

        location = clean_city
        if not location:
            nearest = payload.get("nearest_area")
            if isinstance(nearest, list) and nearest:
                area_names = nearest[0].get("areaName")
                if isinstance(area_names, list) and area_names:
                    location = str(area_names[0].get("value", "")).strip()
        location = location or "tu ubicación"

        desc_part = f", {desc.lower()}" if desc else ""
        summary = (
            f"En {location} hace {temp_c}°C{desc_part}, "
            f"con sensación térmica de {feels_c}°C y humedad del {humidity}%."
        )
        return True, summary
    except Exception:
        return False, "No pude obtener el clima en este momento."
