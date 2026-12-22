"""Universal Windows application discovery, fuzzy search, launching, and safe closing."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

from asistente_voz.config import AssistantConfig
from asistente_voz.models import ActionResult

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Critical Windows processes that must NEVER be terminated via taskkill.
PROTECTED_PROCESSES: frozenset[str] = frozenset(
    {
        "explorer.exe",
        "csrss.exe",
        "lsass.exe",
        "winlogon.exe",
        "system",
        "svchost.exe",
        "smss.exe",
        "services.exe",
        "wininit.exe",
        "dwm.exe",
        "ntoskrnl.exe",
        "registry",
        "system idle process",
        "lsaiso.exe",
        "sihost.exe",
        "conhost.exe",
        "audiodg.exe",
        "spoolsv.exe",
        "fontdrvhost.exe",
        "runtimebroker.exe",
        "taskhostw.exe",
        "securityhealthservice.exe",
    }
)

PROTECTED_PROCESS_STEMS: frozenset[str] = frozenset(
    proc[:-4] if proc.endswith(".exe") else proc for proc in PROTECTED_PROCESSES
)

# Leading Spanish articles and filler words stripped before matching app names.
_LEADING_ARTICLES: frozenset[str] = frozenset(
    {"el", "la", "los", "las", "un", "una", "unos", "unas", "aplicacion", "app", "programa"}
)

# Typical Spanish speech-to-text phonetic misrecognitions mapped to canonical names.
_PHONETIC_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"\bopera\s+ge\s+equis\b", "opera gx"),
    (r"\boperar\s+gx\b", "opera gx"),
    (r"\boperar\s+ge\s+equis\b", "opera gx"),
    (r"\boperagx\b", "opera gx"),
    (r"\boperar\b", "opera"),
    (r"\bmain\s+craft\b", "minecraft"),
    (r"\bmi\s+craft\b", "minecraft"),
    (r"\bmaincraft\b", "minecraft"),
    (r"\bmaicra\b", "minecraft"),
    (r"\bmaincra\b", "minecraft"),
    (r"\bdiscor[dt]?\b", "discord"),
    (r"\bguasap\b", "whatsapp"),
    (r"\bwasap\b", "whatsapp"),
    (r"\bwasa\b", "whatsapp"),
    (r"\bwhat\s+app\b", "whatsapp"),
    (r"\bwhats\s+app\b", "whatsapp"),
    (r"\bistagram\b", "instagram"),
    (r"\bintagram\b", "instagram"),
    (r"\byutub[e]?\b", "youtube"),
    (r"\byutu\b", "youtube"),
    (r"\byo\s+tuve\b", "youtube"),
    (r"\bespotifai\b", "spotify"),
    (r"\bspotifai\b", "spotify"),
)

_COMPILED_PHONETIC_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), replacement) for pattern, replacement in _PHONETIC_REPLACEMENTS
)

# Built-in Spanish & common Windows application aliases.
BUILTIN_APP_SPECS: dict[str, dict[str, Any]] = {
    "calculadora": {
        "name": "Calculadora",
        "target": "calc.exe",
        "kind": "executable",
        "process_name": "CalculatorApp.exe",
        "fallback_processes": ("calc.exe",),
        "prefer_discovered": False,
        "aliases": ("calculadora", "calc", "calculator"),
    },
    "bloc de notas": {
        "name": "Bloc de notas",
        "target": "notepad.exe",
        "kind": "executable",
        "process_name": "notepad.exe",
        "prefer_discovered": False,
        "aliases": ("bloc de notas", "block de notas", "notepad", "notas"),
    },
    "explorador": {
        "name": "Explorador de archivos",
        "target": "explorer.exe",
        "kind": "executable",
        "process_name": "explorer.exe",
        "prefer_discovered": False,
        "aliases": (
            "explorador",
            "explorador de archivos",
            "archivos",
            "mis archivos",
            "file explorer",
        ),
    },
    "configuracion": {
        "name": "Configuración",
        "target": "ms-settings:",
        "kind": "uri",
        "process_name": "SystemSettings.exe",
        "prefer_discovered": False,
        "aliases": (
            "configuracion",
            "ajustes",
            "opciones",
            "configuracion de windows",
            "settings",
        ),
    },
    "camara": {
        "name": "Cámara",
        "target": "microsoft.windows.camera:",
        "kind": "uri",
        "process_name": "WindowsCamera.exe",
        "prefer_discovered": False,
        "aliases": ("camara", "camera", "camara de windows"),
    },
    "terminal": {
        "name": "Terminal",
        "target": "cmd.exe",
        "kind": "executable",
        "process_name": "cmd.exe",
        "fallback_processes": ("WindowsTerminal.exe",),
        "prefer_discovered": False,
        "aliases": ("terminal", "consola", "simbolo del sistema", "cmd"),
    },
    "powershell": {
        "name": "PowerShell",
        "target": "powershell.exe",
        "kind": "executable",
        "process_name": "powershell.exe",
        "fallback_processes": ("pwsh.exe",),
        "prefer_discovered": False,
        "aliases": ("powershell", "windows powershell"),
    },
    "administrador de tareas": {
        "name": "Administrador de tareas",
        "target": "taskmgr.exe",
        "kind": "executable",
        "process_name": "Taskmgr.exe",
        "prefer_discovered": False,
        "aliases": (
            "administrador de tareas",
            "gestor de tareas",
            "task manager",
            "taskmgr",
        ),
    },
    "paint": {
        "name": "Paint",
        "target": "mspaint.exe",
        "kind": "executable",
        "process_name": "mspaint.exe",
        "prefer_discovered": False,
        "aliases": ("paint", "mspaint", "dibujo"),
    },
    "panel de control": {
        "name": "Panel de control",
        "target": "control.exe",
        "kind": "executable",
        "process_name": "control.exe",
        "prefer_discovered": False,
        "aliases": ("panel de control", "control panel"),
    },
    "recortes": {
        "name": "Herramienta Recortes",
        "target": "ms-screenclip:",
        "kind": "uri",
        "process_name": "SnippingTool.exe",
        "prefer_discovered": True,
        "search_terms": ("herramienta recortes", "snipping tool", "recortes"),
        "aliases": ("recortes", "herramienta recortes", "captura de pantalla"),
    },
    "tienda": {
        "name": "Microsoft Store",
        "target": "ms-windows-store:",
        "kind": "uri",
        "process_name": "WinStore.App.exe",
        "prefer_discovered": False,
        "aliases": ("tienda", "microsoft store", "store"),
    },
    "minecraft launcher": {
        "name": "Minecraft Launcher",
        "target": "MinecraftLauncher.exe",
        "kind": "executable",
        "process_name": "Minecraft.exe",
        "fallback_processes": ("MinecraftLauncher.exe", "javaw.exe"),
        "prefer_discovered": True,
        "uwp_prefixes": ("Microsoft.4297127D64EC6",),
        "search_terms": (
            "minecraft launcher",
            "tlauncher",
            "prism launcher",
            "lunar client",
            "minecraft",
        ),
        "aliases": (
            "minecraft launcher",
            "launcher de minecraft",
            "launcher del minecraft",
            "lanzador de minecraft",
            "lanzador del minecraft",
            "minecraftlauncher",
        ),
    },
    "minecraft": {
        "name": "Minecraft",
        "target": "MinecraftLauncher.exe",
        "kind": "executable",
        "process_name": "Minecraft.Windows.exe",
        "fallback_processes": ("javaw.exe", "Minecraft.exe", "MinecraftLauncher.exe"),
        "prefer_discovered": True,
        "uwp_prefixes": ("Microsoft.4297127D64EC6", "Microsoft.MinecraftUWP"),
        "search_terms": (
            "minecraft",
            "minecraft launcher",
            "tlauncher",
            "prism launcher",
            "lunar client",
        ),
        "aliases": ("minecraft", "mc"),
    },
    "tlauncher": {
        "name": "TLauncher",
        "target": "TLauncher.exe",
        "kind": "executable",
        "process_name": "javaw.exe",
        "fallback_processes": ("TLauncher.exe",),
        "prefer_discovered": True,
        "search_terms": ("tlauncher",),
        "aliases": ("tlauncher", "t launcher"),
    },
    "prism launcher": {
        "name": "Prism Launcher",
        "target": "prismlauncher.exe",
        "kind": "executable",
        "process_name": "prismlauncher.exe",
        "prefer_discovered": True,
        "search_terms": ("prism launcher", "prismlauncher"),
        "aliases": ("prism launcher", "prismlauncher", "prism"),
    },
    "lunar client": {
        "name": "Lunar Client",
        "target": "Lunar Client.exe",
        "kind": "executable",
        "process_name": "Lunar Client.exe",
        "prefer_discovered": True,
        "search_terms": ("lunar client", "lunar"),
        "aliases": ("lunar client", "lunar"),
    },
    "opera gx": {
        "name": "Opera GX",
        "target": "opera.exe",
        "kind": "executable",
        "process_name": "opera.exe",
        "prefer_discovered": True,
        "search_terms": ("opera gx", "opera gx browser", "opera"),
        "aliases": ("opera gx", "operagx", "opera"),
    },
    "chrome": {
        "name": "Google Chrome",
        "target": "chrome.exe",
        "kind": "executable",
        "process_name": "chrome.exe",
        "prefer_discovered": True,
        "search_terms": ("google chrome", "chrome"),
        "aliases": ("chrome", "google chrome"),
    },
    "edge": {
        "name": "Microsoft Edge",
        "target": "msedge.exe",
        "kind": "executable",
        "process_name": "msedge.exe",
        "prefer_discovered": True,
        "search_terms": ("microsoft edge", "edge", "msedge"),
        "aliases": ("edge", "microsoft edge", "msedge"),
    },
    "firefox": {
        "name": "Mozilla Firefox",
        "target": "firefox.exe",
        "kind": "executable",
        "process_name": "firefox.exe",
        "prefer_discovered": True,
        "search_terms": ("firefox", "mozilla firefox"),
        "aliases": ("firefox", "mozilla firefox"),
    },
    "brave": {
        "name": "Brave",
        "target": "brave.exe",
        "kind": "executable",
        "process_name": "brave.exe",
        "prefer_discovered": True,
        "search_terms": ("brave", "brave browser"),
        "aliases": ("brave", "brave browser"),
    },
    "word": {
        "name": "Microsoft Word",
        "target": "winword.exe",
        "kind": "executable",
        "process_name": "WINWORD.EXE",
        "prefer_discovered": True,
        "search_terms": ("word", "microsoft word", "winword"),
        "aliases": ("word", "microsoft word", "winword"),
    },
    "excel": {
        "name": "Microsoft Excel",
        "target": "excel.exe",
        "kind": "executable",
        "process_name": "EXCEL.EXE",
        "prefer_discovered": True,
        "search_terms": ("excel", "microsoft excel"),
        "aliases": ("excel", "microsoft excel"),
    },
    "powerpoint": {
        "name": "Microsoft PowerPoint",
        "target": "powerpnt.exe",
        "kind": "executable",
        "process_name": "POWERPNT.EXE",
        "prefer_discovered": True,
        "search_terms": ("powerpoint", "microsoft powerpoint", "powerpnt"),
        "aliases": ("powerpoint", "power point", "microsoft powerpoint", "powerpnt"),
    },
    "outlook": {
        "name": "Microsoft Outlook",
        "target": "outlook.exe",
        "kind": "executable",
        "process_name": "OUTLOOK.EXE",
        "fallback_processes": ("olk.exe",),
        "prefer_discovered": True,
        "search_terms": ("outlook", "microsoft outlook"),
        "aliases": ("outlook", "correo outlook"),
    },
    "vscode": {
        "name": "Visual Studio Code",
        "target": "Code.exe",
        "kind": "executable",
        "process_name": "Code.exe",
        "prefer_discovered": True,
        "search_terms": ("visual studio code", "code"),
        "aliases": ("vscode", "vs code", "visual studio code", "code"),
    },
    "spotify": {
        "name": "Spotify",
        "target": "Spotify.exe",
        "kind": "executable",
        "process_name": "Spotify.exe",
        "prefer_discovered": True,
        "uwp_prefixes": ("SpotifyAB.SpotifyMusic",),
        "web_fallback": "https://open.spotify.com",
        "sidebar_app": "spotify",
        "search_terms": ("spotify",),
        "aliases": ("spotify",),
    },
    "discord": {
        "name": "Discord",
        "target": "Discord.exe",
        "kind": "executable",
        "process_name": "Discord.exe",
        "prefer_discovered": True,
        "uwp_prefixes": ("com.squirrel.Discord",),
        "web_fallback": "https://discord.com/app",
        "sidebar_app": "discord",
        "search_terms": ("discord",),
        "aliases": ("discord",),
    },
    "whatsapp": {
        "name": "WhatsApp",
        "target": "WhatsApp.exe",
        "kind": "executable",
        "process_name": "WhatsApp.exe",
        "prefer_discovered": True,
        "uwp_prefixes": ("5319275A.WhatsAppDesktop", "WhatsApp"),
        "web_fallback": "https://web.whatsapp.com",
        "sidebar_app": "whatsapp",
        "search_terms": ("whatsapp", "whatsapp desktop"),
        "aliases": ("whatsapp",),
    },
    "instagram": {
        "name": "Instagram",
        "target": "Instagram.exe",
        "kind": "executable",
        "process_name": "Instagram.exe",
        "prefer_discovered": True,
        "uwp_prefixes": ("Facebook.InstagramBeta", "Instagram"),
        "web_fallback": "https://www.instagram.com",
        "sidebar_app": "instagram",
        "search_terms": ("instagram",),
        "aliases": ("instagram",),
    },
    "steam": {
        "name": "Steam",
        "target": "steam.exe",
        "kind": "executable",
        "process_name": "steam.exe",
        "prefer_discovered": True,
        "search_terms": ("steam",),
        "aliases": ("steam",),
    },
    "telegram": {
        "name": "Telegram",
        "target": "Telegram.exe",
        "kind": "executable",
        "process_name": "Telegram.exe",
        "prefer_discovered": True,
        "uwp_prefixes": ("TelegramMessengerLLP.TelegramDesktop",),
        "web_fallback": "https://web.telegram.org",
        "sidebar_app": "telegram",
        "search_terms": ("telegram", "telegram desktop"),
        "aliases": ("telegram",),
    },
    "vlc": {
        "name": "VLC Media Player",
        "target": "vlc.exe",
        "kind": "executable",
        "process_name": "vlc.exe",
        "prefer_discovered": True,
        "search_terms": ("vlc", "vlc media player"),
        "aliases": ("vlc", "vlc media player"),
    },
    "obs": {
        "name": "OBS Studio",
        "target": "obs64.exe",
        "kind": "executable",
        "process_name": "obs64.exe",
        "prefer_discovered": True,
        "search_terms": ("obs studio", "obs"),
        "aliases": ("obs", "obs studio"),
    },
}

# Flattened lookup: normalized alias -> canonical key in BUILTIN_APP_SPECS
BUILTIN_ALIAS_LOOKUP: dict[str, str] = {}
for _canonical_key, _spec in BUILTIN_APP_SPECS.items():
    for _alias in _spec["aliases"]:
        BUILTIN_ALIAS_LOOKUP[_alias] = _canonical_key

_LOW_PRIORITY_KEYWORDS: tuple[str, ...] = (
    "uninstall",
    "desinstalar",
    "readme",
    "leeme",
    "manual",
    "help",
    "ayuda",
    "documentation",
    "website",
    "updater",
    "actualizador",
)

_SOURCE_PRIORITY: dict[str, int] = {
    "custom_alias": 6,
    "startapps": 5,
    "known_path": 4,
    "registry": 3,
    "desktop": 3,
    "start_menu": 2,
    "builtin_alias": 1,
}


def normalize_text(text: str) -> str:
    """Lowercase, remove diacritics/accents, and normalize whitespace."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    )
    cleaned = re.sub(r"[^\w\s.\-]", " ", without_accents.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def clean_app_query(query: str) -> str:
    """Normalize Spanish articles and typical STT phonetic mistakes in an app query."""
    norm = normalize_text(query)
    if not norm:
        return ""

    # Strip leading Spanish articles/fillers ("el minecraft" -> "minecraft")
    tokens = norm.split()
    while len(tokens) > 1 and tokens[0] in _LEADING_ARTICLES:
        tokens.pop(0)
    cleaned = " ".join(tokens)

    # Apply phonetic STT corrections
    for pattern, replacement in _COMPILED_PHONETIC_REPLACEMENTS:
        cleaned = pattern.sub(replacement, cleaned)

    return re.sub(r"\s+", " ", cleaned).strip()


def _infer_target_kind(target: str) -> str:
    """Infer launch kind from a raw path, URI, or command string."""
    stripped = target.strip().strip('"')
    lower = stripped.lower()
    if lower.endswith(".lnk"):
        return "shortcut"
    if re.match(r"^[a-z][a-z0-9+.\-]*:(?![\\/])", lower):
        return "uri"
    if lower.startswith(("http://", "https://")):
        return "uri"
    return "executable"


def _infer_process_name(target: str, fallback_name: str = "") -> str:
    """Infer an executable process image name (.exe) from a target or app name."""
    cleaned = target.strip().strip('"')
    if cleaned.lower().endswith(".exe"):
        return Path(cleaned).name
    if fallback_name:
        slug = re.sub(r"[^a-zA-Z0-9._\-]", "", normalize_text(fallback_name).replace(" ", ""))
        if slug:
            return f"{slug}.exe"
    return ""


def _is_protected_process(process_name: str) -> bool:
    """Return True if process_name refers to a critical Windows system process."""
    normalized = process_name.strip().strip('"').lower()
    if not normalized:
        return False
    base = Path(normalized).name
    stem = base[:-4] if base.endswith(".exe") else base
    return base in PROTECTED_PROCESSES or stem in PROTECTED_PROCESS_STEMS


class AppLauncher:
    """Discovers, searches, launches, and safely closes Windows applications."""

    def __init__(
        self, config: AssistantConfig, browser_controller: Any | None = None
    ) -> None:
        self.config = config
        self.browser_controller = browser_controller
        self._index: list[dict[str, str]] = []
        self._discovered_index: list[dict[str, str]] = []
        self._indexed: bool = False

    def refresh_index(self) -> list[dict[str, str]]:
        """Rebuild the full Windows application index from all discovery sources."""
        discovered: list[dict[str, str]] = []
        discovered.extend(self._discover_start_apps())
        discovered.extend(self._discover_start_menu_shortcuts())
        discovered.extend(self._discover_desktop_shortcuts())
        discovered.extend(self._discover_registry_app_paths())
        discovered.extend(self._discover_known_install_paths())

        self._discovered_index = self._deduplicate_entries(discovered)

        combined: list[dict[str, str]] = []
        combined.extend(self._build_custom_alias_entries())
        combined.extend(self._discovered_index)
        combined.extend(self._build_builtin_alias_entries())

        self._index = self._deduplicate_entries(combined)
        self._indexed = True
        return [dict(item) for item in self._index]

    def list_apps(self, limit: int = 50) -> list[str]:
        """Return sorted unique display names of discovered applications."""
        if not self._indexed:
            self.refresh_index()

        seen: set[str] = set()
        names: list[str] = []

        for alias_name in self.config.custom_app_aliases:
            norm = normalize_text(alias_name)
            if norm and norm not in seen:
                seen.add(norm)
                names.append(alias_name.strip())

        for entry in self._index:
            display = entry.get("name", "").strip()
            norm = normalize_text(display)
            if display and norm and norm not in seen:
                seen.add(norm)
                names.append(display)

        names.sort(key=lambda item: normalize_text(item))
        if limit is not None and limit > 0:
            return names[:limit]
        return names

    def suggest_apps(self, query: str, limit: int = 3) -> list[str]:
        """Return the closest matching application display names for a failed lookup."""
        cleaned = clean_app_query(query)
        if not cleaned:
            return []
        if not self._indexed:
            self.refresh_index()

        scored: list[tuple[float, str]] = []
        seen_norm: set[str] = set()

        for entry in self._index:
            name = entry.get("name", "").strip()
            cand_norm = normalize_text(name)
            if not cand_norm or cand_norm in seen_norm:
                continue
            seen_norm.add(cand_norm)
            score = self._score_candidate(cleaned, cand_norm)
            if score >= 0.35:
                scored.append((score, name))

        scored.sort(key=lambda pair: (-pair[0], normalize_text(pair[1])))
        return [name for _, name in scored[:limit]]

    def find_app(self, query: str) -> dict[str, str] | None:
        """Find the best matching application using aliases and accent-tolerant fuzzy search."""
        return self._find_app_internal(query, allow_custom_redirect=True)

    def open_app(self, name: str) -> ActionResult:
        """Find and launch an application by name or alias."""
        cleaned = name.strip()
        if not cleaned:
            return ActionResult(
                ok=False,
                message="Dime qué aplicación quieres abrir y la lanzo enseguida.",
                action="open_app",
                details={"suggestions": []},
            )

        app = self.find_app(cleaned)
        if app is None:
            suggestions = self.suggest_apps(cleaned, limit=3)
            if suggestions:
                sug_text = ", ".join(suggestions)
                msg = (
                    f"No encontré '{cleaned}' exactamente. "
                    f"¿Te refieres a {sug_text}?"
                )
            else:
                msg = f"No encontré ninguna aplicación llamada '{cleaned}' instalada en el PC."
            return ActionResult(
                ok=False,
                message=msg,
                action="open_app",
                details={"query": cleaned, "suggestions": suggestions},
            )

        if app.get("source") == "builtin_alias" and app.get("kind") == "executable":
            target = app.get("target", "").strip()
            if not self._is_launchable_executable(target):
                if app.get("web_fallback") or app.get("sidebar_app"):
                    return self._open_web_fallback(app)
                suggestions = self.suggest_apps(cleaned, limit=3)
                return ActionResult(
                    ok=False,
                    message=(
                        f"No encontré {app['name']} instalado en tu PC. "
                        "¿Quieres que lo busque de otra forma?"
                    ),
                    action="open_app",
                    details={
                        "app": app,
                        "not_installed": True,
                        "suggestions": suggestions,
                    },
                )

        try:
            self._launch_entry(app)
        except Exception as exc:
            if app.get("web_fallback") or app.get("sidebar_app"):
                return self._open_web_fallback(app)
            return ActionResult(
                ok=False,
                message=(
                    f"No pude abrir {app['name']} ahora mismo; "
                    "¿quieres que la busque de otra forma?"
                ),
                action="open_app",
                details={"app": app, "error": str(exc)},
            )

        return ActionResult(
            ok=True,
            message=f"¡Listo! Abriendo {app['name']}.",
            action="open_app",
            details={"app": app},
        )

    def close_app(self, name: str) -> ActionResult:
        """Safely terminate an application using taskkill, protecting critical Windows processes."""
        cleaned = name.strip()
        if not cleaned:
            return ActionResult(
                ok=False,
                message="Dime qué aplicación quieres cerrar.",
                action="close_app",
            )

        candidates, display_name = self._resolve_process_candidates(cleaned)
        if not candidates:
            return ActionResult(
                ok=False,
                message=f"No pude identificar el proceso de '{cleaned}' para cerrarlo.",
                action="close_app",
                details={"query": cleaned},
            )

        # Protect critical Windows system processes BEFORE touching taskkill.
        for candidate in candidates:
            if _is_protected_process(candidate):
                return ActionResult(
                    ok=False,
                    message=(
                        f"Por seguridad, no puedo cerrar el proceso crítico de Windows '{candidate}'."
                    ),
                    action="close_app",
                    details={"protected": True, "process": candidate, "query": cleaned},
                )

        last_error = ""
        last_returncode = -1
        for proc in candidates:
            try:
                proc_result = subprocess.run(
                    ["taskkill", "/IM", proc, "/F"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                last_error = str(exc)
                continue

            last_returncode = proc_result.returncode
            if proc_result.returncode == 0:
                return ActionResult(
                    ok=True,
                    message=f"¡Hecho! Cerré {display_name}.",
                    action="close_app",
                    details={
                        "name": display_name,
                        "process": proc,
                        "stdout": proc_result.stdout.strip(),
                    },
                )
            last_error = (proc_result.stderr or proc_result.stdout or "").strip()

        return ActionResult(
            ok=False,
            message=f"No encontré '{display_name}' en ejecución para cerrarlo.",
            action="close_app",
            details={
                "name": display_name,
                "attempted_processes": candidates,
                "returncode": last_returncode,
                "error": last_error,
            },
        )

    # ------------------------------------------------------------------
    # Discovery sources
    # ------------------------------------------------------------------

    def _discover_start_apps(self) -> list[dict[str, str]]:
        """Discover Win32 and Microsoft Store/UWP apps via PowerShell Get-StartApps."""
        ps_command = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$OutputEncoding = [System.Text.Encoding]::UTF8; "
            "@(Get-StartApps) | Select-Object Name, AppID | ConvertTo-Json -Depth 2 -Compress"
        )
        try:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    ps_command,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            return []

        if completed.returncode != 0:
            return []

        raw_output = (completed.stdout or "").lstrip("\ufeff").strip()
        if not raw_output:
            return []

        try:
            parsed = json.loads(raw_output)
        except json.JSONDecodeError:
            return []

        if isinstance(parsed, dict):
            items = [parsed]
        elif isinstance(parsed, list):
            items = parsed
        else:
            return []

        entries: list[dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            app_name = str(item.get("Name") or "").strip()
            app_id = str(item.get("AppID") or "").strip()
            if not app_name or not app_id:
                continue
            proc_name = ""
            if app_id.lower().endswith(".exe"):
                proc_name = Path(app_id).name
            entries.append(
                {
                    "name": app_name,
                    "target": app_id,
                    "kind": "startapp",
                    "source": "startapps",
                    "process_name": proc_name,
                }
            )
        return entries

    def _discover_start_menu_shortcuts(self) -> list[dict[str, str]]:
        """Scan Windows Start Menu directories for .lnk application shortcuts."""
        roots: list[Path] = []
        program_data = os.environ.get("ProgramData", "")
        app_data = os.environ.get("AppData", "")

        if program_data:
            roots.append(
                Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            )
        if app_data:
            roots.append(
                Path(app_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            )

        return self._scan_lnk_roots(roots, source="start_menu", recursive=True)

    def _discover_desktop_shortcuts(self) -> list[dict[str, str]]:
        """Scan user, public, and OneDrive Desktop folders for .lnk shortcuts."""
        roots: list[Path] = []
        user_profile = os.environ.get("USERPROFILE", "")
        public_dir = os.environ.get("PUBLIC", "")
        onedrive = os.environ.get("OneDrive", "")

        if user_profile:
            roots.append(Path(user_profile) / "Desktop")
            roots.append(Path(user_profile) / "Escritorio")
        if onedrive:
            roots.append(Path(onedrive) / "Desktop")
            roots.append(Path(onedrive) / "Escritorio")
        if public_dir:
            roots.append(Path(public_dir) / "Desktop")

        # Deduplicate resolved roots
        unique_roots: list[Path] = []
        seen: set[str] = set()
        for root in roots:
            key = str(root).lower()
            if key not in seen:
                seen.add(key)
                unique_roots.append(root)

        return self._scan_lnk_roots(unique_roots, source="desktop", recursive=False)

    @staticmethod
    def _safe_is_dir(path: Path) -> bool:
        try:
            return path.is_dir()
        except OSError:
            return False

    @staticmethod
    def _safe_is_file(path: Path) -> bool:
        try:
            return path.is_file()
        except OSError:
            return False

    @staticmethod
    def _scan_lnk_roots(
        roots: list[Path], source: str, recursive: bool
    ) -> list[dict[str, str]]:
        entries: list[dict[str, str]] = []
        for root in roots:
            try:
                if not root.is_dir():
                    continue
                if recursive:
                    for dirpath, _dirnames, filenames in os.walk(root):
                        for filename in filenames:
                            if not filename.lower().endswith(".lnk"):
                                continue
                            full_path = Path(dirpath) / filename
                            entries.append(
                                {
                                    "name": full_path.stem.strip(),
                                    "target": str(full_path),
                                    "kind": "shortcut",
                                    "source": source,
                                    "process_name": "",
                                }
                            )
                else:
                    for item in root.iterdir():
                        try:
                            is_lnk = item.is_file() and item.suffix.lower() == ".lnk"
                        except OSError:
                            continue
                        if is_lnk:
                            entries.append(
                                {
                                    "name": item.stem.strip(),
                                    "target": str(item),
                                    "kind": "shortcut",
                                    "source": source,
                                    "process_name": "",
                                }
                            )
            except OSError:
                continue
        return entries

    def _discover_registry_app_paths(self) -> list[dict[str, str]]:
        """Read installed executable paths from Windows Registry App Paths."""
        if winreg is None:
            return []

        hives_and_paths: list[tuple[Any, str]] = [
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
            ),
            (
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
            ),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
            ),
        ]

        entries: list[dict[str, str]] = []
        for hive, subkey_path in hives_and_paths:
            try:
                root_key = winreg.OpenKey(hive, subkey_path)
            except OSError:
                continue

            with root_key:
                idx = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(root_key, idx)
                    except OSError:
                        break
                    idx += 1

                    try:
                        with winreg.OpenKey(root_key, subkey_name) as app_key:
                            raw_value, _ = winreg.QueryValueEx(app_key, "")
                    except OSError:
                        continue

                    if not raw_value:
                        continue

                    expanded = os.path.expandvars(str(raw_value).strip().strip('"'))
                    if not expanded:
                        continue

                    exe_path = Path(expanded)
                    display_name = Path(subkey_name).stem.strip()
                    proc_name = (
                        exe_path.name
                        if exe_path.name.lower().endswith(".exe")
                        else subkey_name
                    )
                    if not display_name:
                        continue

                    entries.append(
                        {
                            "name": display_name,
                            "target": expanded,
                            "kind": "executable",
                            "source": "registry",
                            "process_name": proc_name,
                        }
                    )

        return entries

    def _discover_known_install_paths(self) -> list[dict[str, str]]:
        """Probe well-known Windows install locations (Minecraft Launcher, Opera GX, etc.)."""
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        appdata = os.environ.get("APPDATA", "")
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")

        known_candidates: list[tuple[str, str, str]] = [
            (
                "Minecraft Launcher",
                str(Path(pf86) / "Minecraft Launcher" / "MinecraftLauncher.exe"),
                "MinecraftLauncher.exe",
            ),
            (
                "Minecraft Launcher",
                str(Path(pf) / "Minecraft Launcher" / "MinecraftLauncher.exe"),
                "MinecraftLauncher.exe",
            ),
            (
                "Minecraft Launcher",
                str(Path(local_appdata) / "Programs" / "Minecraft Launcher" / "MinecraftLauncher.exe")
                if local_appdata
                else "",
                "MinecraftLauncher.exe",
            ),
            (
                "TLauncher",
                str(Path(appdata) / ".minecraft" / "TLauncher.exe") if appdata else "",
                "javaw.exe",
            ),
            (
                "Prism Launcher",
                str(Path(local_appdata) / "Programs" / "PrismLauncher" / "prismlauncher.exe")
                if local_appdata
                else "",
                "prismlauncher.exe",
            ),
            (
                "Lunar Client",
                str(Path(local_appdata) / "Programs" / "launcher" / "Lunar Client.exe")
                if local_appdata
                else "",
                "Lunar Client.exe",
            ),
            (
                "Opera GX",
                str(Path(local_appdata) / "Programs" / "Opera GX" / "launcher.exe")
                if local_appdata
                else "",
                "opera.exe",
            ),
            (
                "Opera GX",
                str(Path(local_appdata) / "Programs" / "Opera GX" / "opera.exe")
                if local_appdata
                else "",
                "opera.exe",
            ),
            (
                "Opera GX",
                str(Path(pf) / "Opera GX" / "launcher.exe"),
                "opera.exe",
            ),
        ]

        entries: list[dict[str, str]] = []
        for display_name, path_str, proc_name in known_candidates:
            if not path_str:
                continue
            try:
                exists = os.path.isfile(path_str)
            except OSError:
                exists = False
            if exists:
                entries.append(
                    {
                        "name": display_name,
                        "target": path_str,
                        "kind": "executable",
                        "source": "known_path",
                        "process_name": proc_name,
                    }
                )
        return entries

    def _build_custom_alias_entries(self) -> list[dict[str, str]]:
        entries: list[dict[str, str]] = []
        for alias_name, target in (self.config.custom_app_aliases or {}).items():
            clean_alias = str(alias_name).strip()
            clean_target = str(target).strip()
            if not clean_alias or not clean_target:
                continue
            entries.append(
                {
                    "name": clean_alias,
                    "target": clean_target,
                    "kind": _infer_target_kind(clean_target),
                    "source": "custom_alias",
                    "process_name": _infer_process_name(clean_target, clean_alias),
                }
            )
        return entries

    def _build_builtin_alias_entries(self) -> list[dict[str, str]]:
        entries: list[dict[str, str]] = []
        for spec in BUILTIN_APP_SPECS.values():
            entries.append(
                {
                    "name": str(spec["name"]),
                    "target": str(spec["target"]),
                    "kind": str(spec["kind"]),
                    "source": "builtin_alias",
                    "process_name": str(spec.get("process_name", "")),
                }
            )
        return entries

    def _deduplicate_entries(
        self, entries: list[dict[str, str]]
    ) -> list[dict[str, str]]:
        """Keep the highest-priority entry for each normalized application name."""
        best_by_norm: dict[str, dict[str, str]] = {}
        for entry in entries:
            norm = normalize_text(entry.get("name", ""))
            if not norm:
                continue
            existing = best_by_norm.get(norm)
            if existing is None:
                best_by_norm[norm] = dict(entry)
                continue

            new_prio = _SOURCE_PRIORITY.get(entry.get("source", ""), 0)
            old_prio = _SOURCE_PRIORITY.get(existing.get("source", ""), 0)
            if new_prio > old_prio:
                merged = dict(entry)
                if not merged.get("process_name") and existing.get("process_name"):
                    merged["process_name"] = existing["process_name"]
                best_by_norm[norm] = merged
            elif not existing.get("process_name") and entry.get("process_name"):
                existing["process_name"] = entry["process_name"]

        return list(best_by_norm.values())

    # ------------------------------------------------------------------
    # Search & matching
    # ------------------------------------------------------------------

    def _find_app_internal(
        self, query: str, allow_custom_redirect: bool = True
    ) -> dict[str, str] | None:
        raw_query = query.strip().strip('"')
        norm_query = clean_app_query(raw_query)
        if not norm_query:
            return None

        norm_stem = norm_query[:-4].strip() if norm_query.endswith(".exe") else norm_query

        # 1. Dynamic check on config.custom_app_aliases (highest priority).
        custom_match = self._match_custom_alias(norm_query, norm_stem)
        if custom_match is not None:
            if allow_custom_redirect and self._looks_like_app_name(custom_match["target"]):
                redirected = self._find_app_internal(
                    custom_match["target"], allow_custom_redirect=False
                )
                if redirected is not None:
                    resolved = dict(redirected)
                    resolved["name"] = custom_match["name"]
                    resolved["source"] = "custom_alias"
                    return resolved
            return custom_match

        if not self._indexed:
            self.refresh_index()

        # 2. Exact built-in Spanish alias resolution.
        builtin_key = BUILTIN_ALIAS_LOOKUP.get(norm_query) or BUILTIN_ALIAS_LOOKUP.get(
            norm_stem
        )
        if builtin_key is None:
            compact_q = norm_stem.replace(" ", "")
            for alias_key, canon in BUILTIN_ALIAS_LOOKUP.items():
                if alias_key.replace(" ", "") == compact_q:
                    builtin_key = canon
                    break

        if builtin_key is not None:
            return self._resolve_builtin_spec(BUILTIN_APP_SPECS[builtin_key])

        # 3. Direct search across discovered index + built-in aliases with fuzzy scoring.
        best_entry, best_score = self._best_scored_match(norm_stem, self._discovered_index)
        alias_entry, alias_score = self._best_builtin_fuzzy_match(norm_stem)

        if alias_entry is not None and alias_score > best_score:
            best_entry, best_score = alias_entry, alias_score

        if best_entry is not None and best_score >= 0.65:
            return dict(best_entry)

        # 4. If user provided an existing direct file path.
        if self._safe_is_file(Path(raw_query)):
            return {
                "name": Path(raw_query).stem,
                "target": raw_query,
                "kind": _infer_target_kind(raw_query),
                "source": "direct_path",
                "process_name": _infer_process_name(raw_query),
            }

        return None

    def _match_custom_alias(
        self, norm_query: str, norm_stem: str
    ) -> dict[str, str] | None:
        aliases = self.config.custom_app_aliases or {}
        if not aliases:
            return None

        best_match: tuple[float, str, str] | None = None
        q_compact = norm_stem.replace(" ", "")

        for raw_key, raw_target in aliases.items():
            norm_key = normalize_text(str(raw_key))
            if not norm_key or not str(raw_target).strip():
                continue
            if norm_key in (norm_query, norm_stem) or norm_key.replace(" ", "") == q_compact:
                target_str = str(raw_target).strip()
                return {
                    "name": str(raw_key).strip(),
                    "target": target_str,
                    "kind": _infer_target_kind(target_str),
                    "source": "custom_alias",
                    "process_name": _infer_process_name(target_str, str(raw_key)),
                }

            ratio = difflib.SequenceMatcher(None, norm_stem, norm_key).ratio()
            if ratio >= 0.84 and (best_match is None or ratio > best_match[0]):
                best_match = (ratio, str(raw_key).strip(), str(raw_target).strip())

        if best_match is not None:
            _, key_name, target_str = best_match
            return {
                "name": key_name,
                "target": target_str,
                "kind": _infer_target_kind(target_str),
                "source": "custom_alias",
                "process_name": _infer_process_name(target_str, key_name),
            }
        return None

    def _resolve_builtin_spec(self, spec: dict[str, Any]) -> dict[str, str]:
        """Resolve a built-in spec, preferring a real discovered app if configured."""
        if spec.get("prefer_discovered"):
            # Check UWP AppID prefix matches first (e.g. Minecraft Launcher Microsoft.4297127D64EC6_*)
            uwp_prefixes: tuple[str, ...] = tuple(spec.get("uwp_prefixes", ()))
            if uwp_prefixes:
                for prefix in uwp_prefixes:
                    for entry in self._discovered_index:
                        if entry.get("kind") == "startapp" and entry.get("target", "").lower().startswith(
                            prefix.lower()
                        ):
                            resolved = dict(entry)
                            if not resolved.get("process_name") and spec.get("process_name"):
                                resolved["process_name"] = str(spec["process_name"])
                            return resolved

            search_terms: tuple[str, ...] = tuple(spec.get("search_terms", ()))
            for term in search_terms:
                found, score = self._best_scored_match(
                    normalize_text(term), self._discovered_index
                )
                if found is not None and score >= 0.85:
                    resolved = dict(found)
                    if not resolved.get("process_name") and spec.get("process_name"):
                        resolved["process_name"] = str(spec["process_name"])
                    return resolved

        entry: dict[str, str] = {
            "name": str(spec["name"]),
            "target": str(spec["target"]),
            "kind": str(spec["kind"]),
            "source": "builtin_alias",
            "process_name": str(spec.get("process_name", "")),
        }
        if spec.get("web_fallback"):
            entry["web_fallback"] = str(spec["web_fallback"])
        if spec.get("sidebar_app"):
            entry["sidebar_app"] = str(spec["sidebar_app"])
        return entry

    def _best_builtin_fuzzy_match(
        self, norm_query: str
    ) -> tuple[dict[str, str] | None, float]:
        best_spec: dict[str, Any] | None = None
        best_score = 0.0
        for alias_key, canonical_key in BUILTIN_ALIAS_LOOKUP.items():
            score = self._score_candidate(norm_query, alias_key)
            if score > best_score:
                best_score = score
                best_spec = BUILTIN_APP_SPECS[canonical_key]

        if best_spec is not None and best_score >= 0.72:
            return self._resolve_builtin_spec(best_spec), best_score
        return None, 0.0

    def _best_scored_match(
        self, norm_query: str, candidates: list[dict[str, str]]
    ) -> tuple[dict[str, str] | None, float]:
        best_entry: dict[str, str] | None = None
        best_score = 0.0
        best_prio = -1

        for entry in candidates:
            cand_norm = normalize_text(entry.get("name", ""))
            if not cand_norm:
                continue
            cand_stem = (
                cand_norm[:-4].strip() if cand_norm.endswith(".exe") else cand_norm
            )
            score = max(
                self._score_candidate(norm_query, cand_norm),
                self._score_candidate(norm_query, cand_stem),
            )
            prio = _SOURCE_PRIORITY.get(entry.get("source", ""), 0)
            if score > best_score + 1e-6 or (
                abs(score - best_score) <= 1e-6 and prio > best_prio
            ):
                best_score = score
                best_entry = entry
                best_prio = prio

        return best_entry, best_score

    @staticmethod
    def _score_candidate(norm_query: str, cand_norm: str) -> float:
        """Compute fuzzy similarity score [0.0, 1.0] tolerating accents, spacing, and typos."""
        if not norm_query or not cand_norm:
            return 0.0

        q_compact = norm_query.replace(" ", "")
        c_compact = cand_norm.replace(" ", "")

        if norm_query == cand_norm or q_compact == c_compact:
            score = 1.0
        elif cand_norm.startswith(norm_query + " "):
            extra_ratio = min(len(norm_query) / max(len(cand_norm), 1), 1.0)
            score = 0.90 + 0.07 * extra_ratio
        elif re.search(rf"\b{re.escape(norm_query)}\b", cand_norm):
            extra_ratio = min(len(norm_query) / max(len(cand_norm), 1), 1.0)
            score = 0.85 + 0.07 * extra_ratio
        elif cand_norm.startswith(norm_query) and len(norm_query) >= 3:
            extra_ratio = min(len(norm_query) / max(len(cand_norm), 1), 1.0)
            score = 0.76 + 0.07 * extra_ratio
        elif norm_query in cand_norm and len(norm_query) >= 3:
            extra_ratio = min(len(norm_query) / max(len(cand_norm), 1), 1.0)
            score = 0.72 + 0.08 * extra_ratio
        else:
            seq_ratio = difflib.SequenceMatcher(None, norm_query, cand_norm).ratio()
            compact_ratio = difflib.SequenceMatcher(None, q_compact, c_compact).ratio()
            score = max(seq_ratio, compact_ratio)

            cand_tokens = cand_norm.split()
            if " " not in norm_query and len(cand_tokens) > 1 and len(norm_query) >= 4:
                token_best = max(
                    difflib.SequenceMatcher(None, norm_query, tok).ratio()
                    for tok in cand_tokens
                )
                score = max(score, token_best * 0.90)

        if not any(kw in norm_query for kw in _LOW_PRIORITY_KEYWORDS):
            if any(kw in cand_norm for kw in _LOW_PRIORITY_KEYWORDS):
                score = max(0.0, score - 0.30)

        return min(1.0, score)

    @staticmethod
    def _looks_like_app_name(target: str) -> bool:
        stripped = target.strip().strip('"')
        lower = stripped.lower()
        if any(sep in stripped for sep in ("\\", "/", ":")):
            return False
        if lower.endswith((".exe", ".lnk", ".bat", ".cmd", ".msc", ".com")):
            return False
        return True

    # ------------------------------------------------------------------
    # Launch & Close helpers
    # ------------------------------------------------------------------

    def _is_launchable_executable(self, target: str) -> bool:
        """Return True if an executable exists on disk, PATH, or Windows Registry App Paths."""
        cleaned = target.strip().strip('"')
        if not cleaned:
            return False
        if self._safe_is_file(Path(cleaned)):
            return True
        if shutil.which(cleaned):
            return True
        if winreg is not None and cleaned.lower().endswith(".exe"):
            exe_name = Path(cleaned).name
            hives = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
            roots = (
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
            )
            for hive in hives:
                for base_key in roots:
                    try:
                        with winreg.OpenKey(hive, f"{base_key}\\{exe_name}") as app_key:
                            raw_val, _ = winreg.QueryValueEx(app_key, "")
                    except OSError:
                        continue
                    expanded = os.path.expandvars(str(raw_val or "").strip().strip('"'))
                    if expanded and self._safe_is_file(Path(expanded)):
                        return True
        return False

    def _open_web_fallback(self, app: dict[str, str]) -> ActionResult:
        """Open a chat/media app in Opera GX sidebar or web URL when desktop/UWP is missing."""
        browser_ctrl = self.browser_controller
        if browser_ctrl is None:
            from asistente_voz.browser_controller import BrowserController

            browser_ctrl = BrowserController(self.config)

        app_name = app.get("name", "la aplicación")
        sidebar_app = app.get("sidebar_app", "").strip()
        web_url = app.get("web_fallback", "").strip()

        try:
            if sidebar_app and hasattr(browser_ctrl, "open_sidebar_app"):
                res = browser_ctrl.open_sidebar_app(sidebar_app)
                if res.ok:
                    return ActionResult(
                        ok=True,
                        message=(
                            f"No encontré {app_name} instalado en tu PC, "
                            "así que te lo abrí en Opera GX."
                        ),
                        action="open_app",
                        details={
                            "app": app,
                            "fallback": "opera_gx",
                            "browser_result": res.details,
                        },
                    )
            if web_url and hasattr(browser_ctrl, "open_url"):
                res = browser_ctrl.open_url(web_url, browser_name="opera_gx")
                if res.ok:
                    return ActionResult(
                        ok=True,
                        message=(
                            f"No encontré {app_name} instalado en tu PC, "
                            "así que te lo abrí en Opera GX."
                        ),
                        action="open_app",
                        details={
                            "app": app,
                            "fallback": "web",
                            "url": web_url,
                            "browser_result": res.details,
                        },
                    )
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=(
                    f"No encontré {app_name} instalado ni pude abrir su versión web en Opera GX."
                ),
                action="open_app",
                details={"app": app, "error": str(exc)},
            )

        return ActionResult(
            ok=False,
            message=(
                f"No encontré {app_name} instalado ni pude abrir su versión web en Opera GX."
            ),
            action="open_app",
            details={"app": app},
        )

    def _launch_entry(self, app: dict[str, str]) -> None:
        kind = app.get("kind", "executable")
        target = app.get("target", "").strip()
        if not target:
            raise ValueError("Objetivo de lanzamiento vacío.")

        if kind == "startapp":
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{target}"],
                creationflags=CREATE_NO_WINDOW,
            )
            return

        if kind in ("shortcut", "uri"):
            os.startfile(target)  # type: ignore[attr-defined]
            return

        target_path = Path(target)
        if self._safe_is_file(target_path):
            if target_path.suffix.lower() == ".lnk":
                os.startfile(str(target_path))  # type: ignore[attr-defined]
            else:
                subprocess.Popen([str(target_path)], creationflags=CREATE_NO_WINDOW)
            return

        resolved_on_path = shutil.which(target)
        if resolved_on_path:
            subprocess.Popen([resolved_on_path], creationflags=CREATE_NO_WINDOW)
            return

        os.startfile(target)  # type: ignore[attr-defined]

    def _resolve_process_candidates(self, name: str) -> tuple[list[str], str]:
        """Resolve candidate .exe process names and a friendly display name."""
        raw = name.strip().strip('"')
        norm = clean_app_query(raw)
        norm_stem = norm[:-4].strip() if norm.endswith(".exe") else norm

        if _is_protected_process(raw):
            proc = Path(raw).name
            if not proc.lower().endswith(".exe") and proc.lower() not in (
                "system",
                "registry",
                "system idle process",
            ):
                proc = f"{proc}.exe"
            return [proc], raw

        custom_entry = self._match_custom_alias(norm, norm_stem)
        if custom_entry is not None:
            proc = custom_entry.get("process_name") or _infer_process_name(
                custom_entry.get("target", ""), custom_entry.get("name", "")
            )
            if proc:
                return [proc], custom_entry["name"]

        builtin_key = BUILTIN_ALIAS_LOOKUP.get(norm) or BUILTIN_ALIAS_LOOKUP.get(norm_stem)
        if builtin_key is None:
            compact = norm_stem.replace(" ", "")
            for alias_key, canon in BUILTIN_ALIAS_LOOKUP.items():
                if alias_key.replace(" ", "") == compact:
                    builtin_key = canon
                    break

        if builtin_key is not None:
            spec = BUILTIN_APP_SPECS[builtin_key]
            candidates: list[str] = []
            primary = str(spec.get("process_name", "")).strip()
            if primary:
                candidates.append(primary)
            for fb in spec.get("fallback_processes", ()):
                fb_str = str(fb).strip()
                if fb_str and fb_str not in candidates:
                    candidates.append(fb_str)
            return candidates, str(spec["name"])

        if raw.lower().endswith(".exe"):
            exe_name = Path(raw).name
            return [exe_name], exe_name

        found = self.find_app(raw)
        if found is not None:
            candidates = []
            proc = found.get("process_name", "").strip()
            if proc:
                candidates.append(proc)
            inferred = _infer_process_name(found.get("target", ""), found.get("name", ""))
            if inferred and inferred not in candidates:
                candidates.append(inferred)
            if candidates:
                return candidates, found["name"]

        derived = _infer_process_name("", raw)
        return ([derived] if derived else []), raw
