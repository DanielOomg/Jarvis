"""Windows browser controller prioritizing Opera GX, sidebar apps, link selection, search, hotkeys, and smooth scrolling."""

from __future__ import annotations

import ctypes
import html
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

from asistente_voz.config import AssistantConfig
from asistente_voz.models import ActionResult

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows Virtual-Key constants for ctypes.windll.user32.keybd_event
VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_R = 0x52
VK_T = 0x54
VK_W = 0x57

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120

_EXTENDED_KEYS: frozenset[int] = frozenset({VK_LEFT, VK_RIGHT})

BROWSER_DISPLAY_NAMES: dict[str, str] = {
    "opera_gx": "Opera GX",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "firefox": "Mozilla Firefox",
    "default": "el navegador predeterminado",
}

BROWSER_PROCESS_HINTS: dict[str, tuple[str, ...]] = {
    "opera_gx": ("opera",),
    "chrome": ("chrome",),
    "edge": ("msedge",),
    "brave": ("brave",),
    "firefox": ("firefox",),
}

BROWSER_ALIASES: dict[str, str] = {
    "opera gx": "opera_gx",
    "operagx": "opera_gx",
    "opera_gx": "opera_gx",
    "opera": "opera_gx",
    "operar": "opera_gx",
    "gx": "opera_gx",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "edge",
    "microsoft edge": "edge",
    "msedge": "edge",
    "brave": "brave",
    "brave browser": "brave",
    "firefox": "firefox",
    "mozilla": "firefox",
    "mozilla firefox": "firefox",
    "default": "default",
    "predeterminado": "default",
    "sistema": "default",
}

POPULAR_SITES: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "whatsapp": "https://web.whatsapp.com",
    "discord": "https://discord.com/app",
    "twitch": "https://www.twitch.tv",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "messenger": "https://www.messenger.com",
    "telegram": "https://web.telegram.org",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "chatgpt": "https://chatgpt.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "wikipedia": "https://es.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "mercadolibre": "https://www.mercadolibre.com",
    "mercado libre": "https://www.mercadolibre.com",
    "reddit": "https://www.reddit.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "mapas": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "traductor": "https://translate.google.com",
    "google traductor": "https://translate.google.com",
    "translate": "https://translate.google.com",
}

SIDEBAR_APPS: dict[str, dict[str, Any]] = {
    "whatsapp": {
        "display": "WhatsApp",
        "labels": ("WhatsApp",),
        "url": "https://web.whatsapp.com",
        "aliases": ("whatsapp", "guasap", "wasap", "wasa", "what app", "whats app"),
    },
    "discord": {
        "display": "Discord",
        "labels": ("Discord",),
        "url": "https://discord.com/app",
        "aliases": ("discord", "discor", "discort"),
    },
    "instagram": {
        "display": "Instagram",
        "labels": ("Instagram",),
        "url": "https://www.instagram.com",
        "aliases": ("instagram", "istagram", "intagram", "insta"),
    },
    "messenger": {
        "display": "Messenger",
        "labels": ("Messenger", "Facebook Messenger"),
        "url": "https://www.messenger.com",
        "aliases": ("messenger", "facebook messenger"),
    },
    "telegram": {
        "display": "Telegram",
        "labels": ("Telegram",),
        "url": "https://web.telegram.org",
        "aliases": ("telegram",),
    },
    "spotify": {
        "display": "Spotify",
        "labels": ("Spotify", "Player", "Reproductor"),
        "url": "https://open.spotify.com",
        "aliases": ("spotify", "espotifai", "spotifai"),
    },
    "twitch": {
        "display": "Twitch",
        "labels": ("Twitch",),
        "url": "https://www.twitch.tv",
        "aliases": ("twitch",),
    },
    "x": {
        "display": "X",
        "labels": ("X", "Twitter"),
        "url": "https://x.com",
        "aliases": ("x", "twitter"),
    },
    "chatgpt": {
        "display": "ChatGPT",
        "labels": ("ChatGPT",),
        "url": "https://chatgpt.com",
        "aliases": ("chatgpt", "chat gpt"),
    },
}

_SIDEBAR_ALIAS_MAP: dict[str, str] = {}
for _sb_key, _sb_spec in SIDEBAR_APPS.items():
    for _sb_alias in _sb_spec["aliases"]:
        _SIDEBAR_ALIAS_MAP[_sb_alias] = _sb_key

SEARCH_ENGINES: dict[str, tuple[str, str]] = {
    "google": ("Google", "https://www.google.com/search?q={query}"),
    "youtube": ("YouTube", "https://www.youtube.com/results?search_query={query}"),
    "wikipedia": ("Wikipedia", "https://es.wikipedia.org/w/index.php?search={query}"),
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/?q={query}"),
}

BROWSER_SHORTCUTS: dict[str, tuple[tuple[int, ...], str]] = {
    "new_tab": ((VK_CONTROL, VK_T), "Abriendo una nueva pestaña."),
    "close_tab": ((VK_CONTROL, VK_W), "Cerrando la pestaña actual."),
    "next_tab": ((VK_CONTROL, VK_TAB), "Cambiando a la pestaña siguiente."),
    "prev_tab": ((VK_CONTROL, VK_SHIFT, VK_TAB), "Cambiando a la pestaña anterior."),
    "reload": ((VK_CONTROL, VK_R), "Recargando la página."),
    "back": ((VK_MENU, VK_LEFT), "Volviendo a la página anterior."),
    "forward": ((VK_MENU, VK_RIGHT), "Avanzando a la página siguiente."),
}

SHORTCUT_ALIASES: dict[str, str] = {
    "new_tab": "new_tab",
    "nueva pestana": "new_tab",
    "close_tab": "close_tab",
    "cerrar pestana": "close_tab",
    "cierra pestana": "close_tab",
    "next_tab": "next_tab",
    "pestana siguiente": "next_tab",
    "siguiente pestana": "next_tab",
    "prev_tab": "prev_tab",
    "previous_tab": "prev_tab",
    "pestana anterior": "prev_tab",
    "reload": "reload",
    "refresh": "reload",
    "recarga": "reload",
    "recargar": "reload",
    "back": "back",
    "atras": "back",
    "volver": "back",
    "forward": "forward",
    "adelante": "forward",
}

_SCROLL_DIRECTION_ALIASES: dict[str, str] = {
    "down": "down",
    "abajo": "down",
    "baja": "down",
    "bajar": "down",
    "up": "up",
    "arriba": "up",
    "sube": "up",
    "subir": "up",
}

_SCROLL_AMOUNT_STEPS: dict[str, tuple[str, int]] = {
    "little": ("little", 3),
    "poco": ("little", 3),
    "poquito": ("little", 3),
    "un poco": ("little", 3),
    "de poquito": ("little", 3),
    "suave": ("little", 3),
    "medium": ("medium", 6),
    "medio": ("medium", 6),
    "normal": ("medium", 6),
    "page": ("page", 12),
    "pagina": ("page", 12),
    "mucho": ("page", 12),
    "bastante": ("page", 12),
}


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents.lower()).strip()


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class BrowserController:
    """Controls Windows browsers (prioritizing Opera GX), sidebar apps, link clicks, search, hotkeys, and scroll."""

    def __init__(self, config: AssistantConfig) -> None:
        self.config = config
        self.last_search_query: str = ""
        self.last_search_engine: str = "google"
        self.last_browser: str = ""
        self._scroll_step_delay: float = 0.015

    @staticmethod
    def _safe_isfile(path_str: str) -> bool:
        if not path_str:
            return False
        try:
            return os.path.isfile(path_str)
        except OSError:
            return False

    def detect_browsers(self) -> dict[str, str]:
        """Auto-detect installed browsers on Windows, prioritizing Opera GX."""
        detected: dict[str, str] = {}

        local_appdata = os.environ.get("LOCALAPPDATA", "")
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        program_files_x86 = os.environ.get(
            "PROGRAMFILES(X86)", r"C:\Program Files (x86)"
        )

        candidate_paths: dict[str, list[str]] = {
            "opera_gx": [
                str(Path(local_appdata) / "Programs" / "Opera GX" / "launcher.exe")
                if local_appdata
                else "",
                str(Path(local_appdata) / "Programs" / "Opera GX" / "opera.exe")
                if local_appdata
                else "",
                str(Path(program_files) / "Opera GX" / "launcher.exe"),
                str(Path(program_files) / "Opera GX" / "opera.exe"),
                str(Path(program_files_x86) / "Opera GX" / "launcher.exe"),
                str(Path(program_files_x86) / "Opera GX" / "opera.exe"),
            ],
            "chrome": [
                str(Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe"),
                str(
                    Path(program_files_x86)
                    / "Google"
                    / "Chrome"
                    / "Application"
                    / "chrome.exe"
                ),
                str(Path(local_appdata) / "Google" / "Chrome" / "Application" / "chrome.exe")
                if local_appdata
                else "",
            ],
            "edge": [
                str(
                    Path(program_files_x86)
                    / "Microsoft"
                    / "Edge"
                    / "Application"
                    / "msedge.exe"
                ),
                str(Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                str(Path(local_appdata) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
                if local_appdata
                else "",
            ],
            "brave": [
                str(
                    Path(program_files)
                    / "BraveSoftware"
                    / "Brave-Browser"
                    / "Application"
                    / "brave.exe"
                ),
                str(
                    Path(program_files_x86)
                    / "BraveSoftware"
                    / "Brave-Browser"
                    / "Application"
                    / "brave.exe"
                ),
                str(
                    Path(local_appdata)
                    / "BraveSoftware"
                    / "Brave-Browser"
                    / "Application"
                    / "brave.exe"
                )
                if local_appdata
                else "",
            ],
            "firefox": [
                str(Path(program_files) / "Mozilla Firefox" / "firefox.exe"),
                str(Path(program_files_x86) / "Mozilla Firefox" / "firefox.exe"),
                str(Path(local_appdata) / "Mozilla Firefox" / "firefox.exe")
                if local_appdata
                else "",
            ],
        }

        registry_app_paths: dict[str, tuple[str, ...]] = {
            "opera_gx": ("opera.exe", "launcher.exe"),
            "chrome": ("chrome.exe",),
            "edge": ("msedge.exe",),
            "brave": ("brave.exe",),
            "firefox": ("firefox.exe",),
        }

        for browser_id in ("opera_gx", "chrome", "edge", "brave", "firefox"):
            found_exe = ""
            for path_str in candidate_paths[browser_id]:
                if self._safe_isfile(path_str):
                    found_exe = path_str
                    break

            if not found_exe:
                found_exe = self._find_browser_in_registry(
                    browser_id, registry_app_paths[browser_id]
                )

            if found_exe:
                detected[browser_id] = found_exe

        return detected

    def resolve_url(self, url_or_site: str) -> str:
        """Resolve a Spanish site name, custom site, domain, or full URL into an https URL."""
        raw = url_or_site.strip()
        if not raw:
            return ""

        norm = _normalize(raw)
        norm_compact = norm.replace(" ", "")

        for site_key, site_url in (self.config.custom_sites or {}).items():
            norm_key = _normalize(str(site_key))
            if norm_key and (norm_key == norm or norm_key.replace(" ", "") == norm_compact):
                return self._ensure_scheme(str(site_url).strip())

        if norm in POPULAR_SITES:
            return POPULAR_SITES[norm]
        if norm_compact in POPULAR_SITES:
            return POPULAR_SITES[norm_compact]

        if re.match(r"^https?://", raw, flags=re.IGNORECASE):
            return raw

        if " " not in raw and ("." in raw or raw.lower().startswith("localhost")):
            return self._ensure_scheme(raw)

        encoded = urllib.parse.quote_plus(raw)
        return f"https://www.google.com/search?q={encoded}"

    def open_browser(self, browser_name: str = "") -> ActionResult:
        """Open the requested browser (or preferred browser, prioritizing Opera GX)."""
        browser_key, exe_path, used_fallback = self._select_browser(browser_name)
        display_name = BROWSER_DISPLAY_NAMES.get(browser_key, browser_key)

        try:
            if exe_path:
                subprocess.Popen([exe_path], creationflags=CREATE_NO_WINDOW)
            else:
                webbrowser.open("https://www.google.com")
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude abrir {display_name} ahora mismo; ¿quieres que intente con otro navegador?",
                action="open_browser",
                details={"browser": browser_key, "error": str(exc)},
            )

        self.last_browser = browser_key
        if used_fallback and browser_name.strip():
            requested_display = BROWSER_DISPLAY_NAMES.get(
                self._normalize_browser_key(browser_name), browser_name.strip()
            )
            msg = f"No encontré {requested_display} instalado; abriendo {display_name}."
        else:
            msg = f"¡Listo! Abriendo {display_name}."

        return ActionResult(
            ok=True,
            message=msg,
            action="open_browser",
            details={
                "browser": browser_key,
                "executable": exe_path or "webbrowser",
                "fallback": used_fallback,
            },
        )

    def open_url(self, url_or_site: str, browser_name: str = "") -> ActionResult:
        """Open a site name or URL in Opera GX (or the specified/preferred browser)."""
        cleaned = url_or_site.strip()
        if not cleaned:
            return ActionResult(
                ok=False,
                message="Dime qué sitio o enlace quieres abrir.",
                action="open_url",
            )

        url = self.resolve_url(cleaned)
        browser_key, exe_path, used_fallback = self._select_browser(browser_name)
        display_name = BROWSER_DISPLAY_NAMES.get(browser_key, browser_key)

        try:
            self._launch_url(url, exe_path)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude abrir {cleaned} en {display_name} ahora mismo.",
                action="open_url",
                details={"url": url, "browser": browser_key, "error": str(exc)},
            )

        self.last_browser = browser_key
        return ActionResult(
            ok=True,
            message=f"¡Listo! Abriendo {cleaned} en {display_name}.",
            action="open_url",
            details={
                "url": url,
                "browser": browser_key,
                "executable": exe_path or "webbrowser",
                "fallback": used_fallback,
            },
        )

    def search_web(
        self, query: str, engine: str = "google", browser_name: str = ""
    ) -> ActionResult:
        """Search the web on Google, YouTube, Wikipedia, or DuckDuckGo using Opera GX or chosen browser."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return ActionResult(
                ok=False,
                message="Dime qué quieres buscar en internet.",
                action="web_search",
            )

        engine_key = _normalize(engine) or "google"
        if engine_key not in SEARCH_ENGINES:
            engine_key = "google"
        engine_display, url_template = SEARCH_ENGINES[engine_key]

        encoded_query = urllib.parse.quote_plus(cleaned_query)
        search_url = url_template.format(query=encoded_query)

        browser_key, exe_path, used_fallback = self._select_browser(browser_name)
        browser_display = BROWSER_DISPLAY_NAMES.get(browser_key, browser_key)

        try:
            self._launch_url(search_url, exe_path)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude realizar la búsqueda en {engine_display} ahora mismo.",
                action="web_search",
                details={
                    "query": cleaned_query,
                    "engine": engine_key,
                    "url": search_url,
                    "browser": browser_key,
                    "error": str(exc),
                },
            )

        self.last_search_query = cleaned_query
        self.last_search_engine = engine_key
        self.last_browser = browser_key

        return ActionResult(
            ok=True,
            message=f"¡Allá vamos! Buscando '{cleaned_query}' en {engine_display} con {browser_display}.",
            action="web_search",
            details={
                "query": cleaned_query,
                "engine": engine_key,
                "url": search_url,
                "browser": browser_key,
                "executable": exe_path or "webbrowser",
                "fallback": used_fallback,
            },
        )

    def open_sidebar_app(self, app_name: str) -> ActionResult:
        """Focus Opera GX and activate a sidebar app via UIA, falling back to its web URL in Opera GX."""
        raw = app_name.strip()
        norm = _normalize(raw)
        if not norm:
            return ActionResult(
                ok=False,
                message="Dime qué app del panel lateral de Opera GX quieres abrir.",
                action="open_sidebar_app",
            )

        canonical = _SIDEBAR_ALIAS_MAP.get(norm) or _SIDEBAR_ALIAS_MAP.get(
            norm.replace(" ", "")
        )
        if canonical is not None:
            spec = SIDEBAR_APPS[canonical]
            display_name = str(spec["display"])
            labels: tuple[str, ...] = tuple(spec["labels"])
            web_url = str(spec["url"])
        else:
            canonical = norm
            display_name = raw
            labels = (raw,)
            web_url = self.resolve_url(raw)

        focused = self._focus_browser_window("opera_gx")
        if not focused:
            self.open_browser("opera_gx")
            time.sleep(0.5)
            focused = self._focus_browser_window("opera_gx")

        if focused and self._uia_click_opera_sidebar(labels):
            self.last_browser = "opera_gx"
            return ActionResult(
                ok=True,
                message=f"¡Listo! Abrí {display_name} en el panel lateral de Opera GX.",
                action="open_sidebar_app",
                details={
                    "app": canonical,
                    "display": display_name,
                    "method": "opera_sidebar_uia",
                    "browser": "opera_gx",
                },
            )

        # Fallback: open its web version directly in Opera GX and inform clearly
        web_result = self.open_url(web_url, browser_name="opera_gx")
        if not web_result.ok:
            return ActionResult(
                ok=False,
                message=f"No encontré {display_name} en el panel lateral ni pude abrir su web en Opera GX.",
                action="open_sidebar_app",
                details={"app": canonical, "error": web_result.message},
            )

        self.last_browser = web_result.details.get("browser", "opera_gx")
        return ActionResult(
            ok=True,
            message=(
                f"No vi {display_name} visible en el panel lateral de Opera GX, "
                f"así que te abrí su versión web en {BROWSER_DISPLAY_NAMES.get(self.last_browser, 'Opera GX')}."
            ),
            action="open_sidebar_app",
            details={
                "app": canonical,
                "display": display_name,
                "method": "web_fallback",
                "url": web_url,
                "browser": self.last_browser,
            },
        )

    def click_result_link(self, index: int, browser_name: str = "") -> ActionResult:
        """Open/invoke the 1-based #index visible hyperlink via UIA or fallback to last search results."""
        try:
            idx = int(index)
        except (TypeError, ValueError):
            idx = 0

        if idx < 1:
            return ActionResult(
                ok=False,
                message="Indícame un número de enlace válido a partir del 1.",
                action="click_result_link",
                details={"index": index},
            )

        target_browser = (
            self._normalize_browser_key(browser_name)
            or self.last_browser
            or self._normalize_browser_key(self.config.preferred_browser or "opera_gx")
            or "opera_gx"
        )

        # 1. Try UI Automation against the focused browser window
        self._focus_browser_window(target_browser)
        uia_hit = self._uia_invoke_link(target_browser, idx)
        if uia_hit is not None:
            self.last_browser = target_browser
            label = uia_hit.get("label", "").strip()
            hit_url = uia_hit.get("url", "").strip()
            msg = (
                f"¡Hecho! Abrí el enlace #{idx}: {label}."
                if label
                else f"¡Hecho! Abrí el enlace #{idx}."
            )
            return ActionResult(
                ok=True,
                message=msg,
                action="click_result_link",
                details={
                    "index": idx,
                    "method": "uia",
                    "browser": target_browser,
                    "label": label,
                    "url": hit_url,
                },
            )

        # 2. Smart fallback using last_search_query when page hyperlinks aren't exposed via UIA
        if self.last_search_query:
            links = self._fetch_search_result_links(
                self.last_search_query, self.last_search_engine
            )
            if len(links) >= idx:
                chosen_url = links[idx - 1]
                open_res = self.open_url(chosen_url, browser_name=target_browser)
                if open_res.ok:
                    return ActionResult(
                        ok=True,
                        message=(
                            f"¡Listo! Abriendo el resultado #{idx} de '{self.last_search_query}'."
                        ),
                        action="click_result_link",
                        details={
                            "index": idx,
                            "method": "web_fallback",
                            "url": chosen_url,
                            "query": self.last_search_query,
                            "engine": self.last_search_engine,
                            "browser": open_res.details.get("browser", target_browser),
                        },
                    )

        return ActionResult(
            ok=False,
            message=f"No pude localizar el enlace #{idx} en la página actual.",
            action="click_result_link",
            details={"index": idx, "browser": target_browser},
        )

    def scroll(self, direction: str = "down", amount: str = "little") -> ActionResult:
        """Smoothly scroll the active window using Windows mouse_event (MOUSEEVENTF_WHEEL)."""
        dir_key = _SCROLL_DIRECTION_ALIASES.get(_normalize(direction))
        if dir_key is None:
            return ActionResult(
                ok=False,
                message=f"Dirección de desplazamiento no reconocida: '{direction}'.",
                action="browser_scroll",
                details={"direction": direction, "amount": amount},
            )

        amt_norm = _normalize(str(amount or "little"))
        if amt_norm in _SCROLL_AMOUNT_STEPS:
            amount_key, steps = _SCROLL_AMOUNT_STEPS[amt_norm]
        elif amt_norm.isdigit():
            steps = max(1, min(int(amt_norm), 20))
            amount_key = f"{steps}_steps"
        else:
            amount_key, steps = ("little", 3)

        step_delta = -WHEEL_DELTA if dir_key == "down" else WHEEL_DELTA
        try:
            self._emit_wheel_scroll(step_delta, steps)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="No pude desplazar la pantalla en este momento.",
                action="browser_scroll",
                details={"direction": dir_key, "amount": amount_key, "error": str(exc)},
            )

        verb = "Bajando" if dir_key == "down" else "Subiendo"
        if amount_key == "little":
            msg = f"¡Listo! {verb} un poquito."
        elif amount_key == "page":
            msg = f"¡Listo! {verb} bastante la página."
        else:
            msg = f"¡Listo! {verb} la página."

        return ActionResult(
            ok=True,
            message=msg,
            action="browser_scroll",
            details={
                "direction": dir_key,
                "amount": amount_key,
                "steps": steps,
                "delta_per_step": step_delta,
            },
        )

    def browser_shortcut(self, action: str) -> ActionResult:
        """Send a native Windows browser keyboard shortcut via ctypes user32.keybd_event."""
        norm_action = _normalize(action)
        canonical = SHORTCUT_ALIASES.get(norm_action) or SHORTCUT_ALIASES.get(
            norm_action.replace(" ", "_")
        )
        if canonical is None or canonical not in BROWSER_SHORTCUTS:
            return ActionResult(
                ok=False,
                message=f"Atajo de navegador no reconocido: '{action}'.",
                action="browser_shortcut",
                details={"requested_action": action},
            )

        keys, message = BROWSER_SHORTCUTS[canonical]
        try:
            self._send_hotkey(keys)
        except Exception as exc:
            return ActionResult(
                ok=False,
                message="No pude ejecutar ese atajo en el navegador ahora mismo.",
                action="browser_shortcut",
                details={"shortcut": canonical, "error": str(exc)},
            )

        return ActionResult(
            ok=True,
            message=message,
            action="browser_shortcut",
            details={"shortcut": canonical, "keys": list(keys)},
        )

    def switch_tab(
        self,
        tab_query: str = "",
        browser_name: str = "",
        index: int = 0,
    ) -> ActionResult:
        """Focus the browser window and switch to an already-open tab by title, 1-based index, or first open tab."""
        browser_key = self._normalize_browser_key(browser_name) if browser_name else ""
        if not browser_key:
            browser_key = self.last_browser or "opera_gx"
        display = BROWSER_DISPLAY_NAMES.get(browser_key, browser_key)

        self._focus_browser_window(browser_key)
        self.last_browser = browser_key

        clean_query = tab_query.strip()
        if index and 1 <= index <= 9:
            vk_digit = 0x30 + index
            try:
                self._send_hotkey((VK_CONTROL, vk_digit))
                return ActionResult(
                    ok=True,
                    message=f"¡Listo! Cambié a la pestaña #{index} en {display}.",
                    action="switch_tab",
                    details={"browser": browser_key, "index": index, "method": "hotkey"},
                )
            except Exception as exc:
                return ActionResult(
                    ok=False,
                    message=f"No pude cambiar a la pestaña #{index} en {display} ahora mismo.",
                    action="switch_tab",
                    details={"browser": browser_key, "index": index, "error": str(exc)},
                )

        try:
            matched_tab = self._uia_select_tab(browser_key, clean_query)
        except Exception:
            matched_tab = None

        if matched_tab:
            return ActionResult(
                ok=True,
                message=f"¡Listo! Cambié a la pestaña «{matched_tab}» en {display}.",
                action="switch_tab",
                details={"browser": browser_key, "tab": matched_tab, "method": "uia"},
            )

        # Fallback seguro sin abrir búsquedas en Google: ir a la pestaña #1 (Ctrl+1)
        try:
            self._send_hotkey((VK_CONTROL, 0x31))
            if clean_query:
                msg = (
                    f"No vi una pestaña exacta llamada «{clean_query}», "
                    f"así que te llevé a la primera pestaña abierta en {display}."
                )
            else:
                msg = f"¡Listo! Te llevé a la pestaña abierta en {display}."
            return ActionResult(
                ok=True,
                message=msg,
                action="switch_tab",
                details={"browser": browser_key, "query": clean_query, "method": "ctrl_1_fallback"},
            )
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude cambiar de pestaña en {display} ahora mismo.",
                action="switch_tab",
                details={"browser": browser_key, "error": str(exc)},
            )

    def _uia_select_tab(self, browser_key: str, tab_query: str = "") -> str | None:
        """Select an already-open TabItem inside the browser window via Windows UI Automation."""
        proc_names = BROWSER_PROCESS_HINTS.get(browser_key, ("opera", "chrome", "msedge"))
        proc_array = ",".join(_ps_quote(p) for p in proc_names)
        norm_q = _normalize(tab_query)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$names = @({proc_array})
$proc = Get-Process -Name $names -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $win) {{ exit 1 }}
$tabCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem)
$tabs = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tabCond)
if (-not $tabs -or $tabs.Count -eq 0) {{ exit 1 }}
$query = {_ps_quote(norm_q)}
$chosen = $null
foreach ($t in $tabs) {{
    $tname = ($t.Current.Name + "").Trim()
    if (-not $tname) {{ continue }}
    if ($query) {{
        if ($tname.ToLowerInvariant().Contains($query)) {{
            $chosen = $t
            break
        }}
    }} else {{
        $selPat = $null
        $isSel = $false
        if ($t.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$selPat)) {{
            $isSel = [bool]$selPat.Current.IsSelected
        }}
        if (-not $isSel) {{
            $chosen = $t
            break
        }}
    }}
}}
if (-not $chosen) {{ $chosen = $tabs[0] }}
$pat = $null
if ($chosen.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pat)) {{
    $pat.Select()
    Write-Output ($chosen.Current.Name + "").Trim()
    exit 0
}}
if ($chosen.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {{
    $pat.Invoke()
    Write-Output ($chosen.Current.Name + "").Trim()
    exit 0
}}
exit 1
"""
        raw = self._run_powershell(ps_script, timeout=8).lstrip("\ufeff").strip()
        return raw or None

    # ------------------------------------------------------------------
    # Internal helpers (browser selection, UIA, search fallback, input)
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_scheme(url: str) -> str:
        if re.match(r"^https?://", url, flags=re.IGNORECASE):
            return url
        if url.lower().startswith("localhost"):
            return f"http://{url}"
        return f"https://{url}"

    @staticmethod
    def _normalize_browser_key(browser_name: str) -> str:
        norm = _normalize(browser_name)
        if not norm:
            return ""
        return BROWSER_ALIASES.get(norm, norm.replace(" ", "_"))

    def _select_browser(self, browser_name: str = "") -> tuple[str, str, bool]:
        """Choose (browser_key, executable_path, used_fallback)."""
        requested = self._normalize_browser_key(browser_name)
        preferred = self._normalize_browser_key(
            self.config.preferred_browser or "opera_gx"
        )
        target_key = requested or preferred or "opera_gx"

        if target_key == "default":
            return "default", "", False

        detected = self.detect_browsers()
        if target_key in detected:
            return target_key, detected[target_key], False

        for fallback_key in ("opera_gx", preferred, "chrome", "edge", "brave", "firefox"):
            if fallback_key and fallback_key in detected:
                return fallback_key, detected[fallback_key], True

        return "default", "", True

    def _launch_url(self, url: str, exe_path: str) -> None:
        if exe_path:
            subprocess.Popen([exe_path, url], creationflags=CREATE_NO_WINDOW)
        else:
            webbrowser.open(url)

    def _focus_browser_window(self, browser_key: str) -> bool:
        """Bring an existing browser window to the foreground using PowerShell Win32 API."""
        proc_names = BROWSER_PROCESS_HINTS.get(browser_key, ("opera", "chrome", "msedge"))
        proc_array = ",".join(_ps_quote(p) for p in proc_names)
        ps_script = f"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class WinFocus {{
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
}}
"@ -ErrorAction SilentlyContinue
$names = @({proc_array})
$proc = Get-Process -Name $names -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
if ($proc) {{
    [WinFocus]::ShowWindowAsync($proc.MainWindowHandle, 9) | Out-Null
    [WinFocus]::SetForegroundWindow($proc.MainWindowHandle) | Out-Null
    Write-Output "OK"
}}
"""
        output = self._run_powershell(ps_script, timeout=5)
        return "OK" in output

    def _uia_click_opera_sidebar(self, labels: tuple[str, ...]) -> bool:
        """Use Windows UI Automation to find and click a sidebar button in Opera GX."""
        label_array = ",".join(_ps_quote(lbl.lower()) for lbl in labels)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$proc = Get-Process -Name "opera" -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
if (-not $proc) {{ exit 1 }}
$root = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $root) {{ exit 1 }}
$targets = @({label_array})
$cond = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem))
)
$elements = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
foreach ($el in $elements) {{
    $name = ($el.Current.Name + "").Trim().ToLower()
    if (-not $name) {{ continue }}
    foreach ($t in $targets) {{
        if ($name -eq $t -or $name.Contains($t)) {{
            $pattern = $null
            if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {{
                $pattern.Invoke()
                Write-Output "CLICKED"
                exit 0
            }}
            if ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {{
                $pattern.Select()
                Write-Output "CLICKED"
                exit 0
            }}
        }}
    }}
}}
exit 1
"""
        output = self._run_powershell(ps_script, timeout=8)
        return "CLICKED" in output

    def _uia_invoke_link(self, browser_key: str, index: int) -> dict[str, str] | None:
        """Locate and invoke the 1-based #index visible Hyperlink in the active browser window."""
        proc_names = BROWSER_PROCESS_HINTS.get(browser_key, ("opera", "chrome", "msedge"))
        proc_array = ",".join(_ps_quote(p) for p in proc_names)
        ps_script = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$names = @({proc_array})
$proc = Get-Process -Name $names -ErrorAction SilentlyContinue | Where-Object {{ $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
if (-not $proc) {{ exit 1 }}
$win = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
if (-not $win) {{ exit 1 }}
$docCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
$doc = $win.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $docCond)
$scopeRoot = if ($doc) {{ $doc }} else {{ $win }}
$linkCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Hyperlink)
$links = $scopeRoot.FindAll([System.Windows.Automation.TreeScope]::Descendants, $linkCond)
$valid = New-Object System.Collections.ArrayList
foreach ($lnk in $links) {{
    if ($lnk.Current.IsOffscreen) {{ continue }}
    $rect = $lnk.Current.BoundingRectangle
    if ($rect.Width -lt 12 -or $rect.Height -lt 8) {{ continue }}
    $txt = ($lnk.Current.Name + "").Trim()
    if (-not $txt -or $txt.Length -lt 2) {{ continue }}
    [void]$valid.Add($lnk)
}}
$idx = {index} - 1
if ($idx -lt 0 -or $idx -ge $valid.Count) {{ exit 1 }}
$chosen = $valid[$idx]
$url = ""
$valPat = $null
if ($chosen.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valPat)) {{
    $url = ($valPat.Current.Value + "").Trim()
}}
$invPat = $null
if ($chosen.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invPat)) {{
    $invPat.Invoke()
    @{{ label = ($chosen.Current.Name + "").Trim(); url = $url }} | ConvertTo-Json -Compress
    exit 0
}}
exit 1
"""
        raw = self._run_powershell(ps_script, timeout=8).lstrip("\ufeff").strip()
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if isinstance(data, dict):
            return {
                "label": str(data.get("label") or ""),
                "url": str(data.get("url") or ""),
            }
        return None

    def _fetch_search_result_links(self, query: str, engine: str = "google") -> list[str]:
        """Fetch real search result URLs as fallback when browser UIA doesn't expose page links."""
        clean_q = query.strip()
        if not clean_q:
            return []

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }

        if engine == "wikipedia":
            api_url = (
                "https://es.wikipedia.org/w/api.php?action=opensearch&format=json&limit=10&search="
                + urllib.parse.quote_plus(clean_q)
            )
            try:
                req = urllib.request.Request(api_url, headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(payload, list) and len(payload) >= 4 and isinstance(payload[3], list):
                    return [str(u) for u in payload[3] if isinstance(u, str) and u.startswith("http")]
            except Exception:
                return []
            return []

        effective_q = f"site:youtube.com {clean_q}" if engine == "youtube" else clean_q
        ddg_url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(effective_q)
        try:
            req = urllib.request.Request(ddg_url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                page_html = resp.read().decode("utf-8", errors="replace")
        except Exception:
            return []

        return self._extract_links_from_ddg_html(page_html)

    @staticmethod
    def _extract_links_from_ddg_html(page_html: str) -> list[str]:
        links: list[str] = []
        seen: set[str] = set()
        pattern = re.compile(
            r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"',
            flags=re.IGNORECASE,
        )
        for match in pattern.finditer(page_html):
            raw_href = html.unescape(match.group(1)).strip()
            resolved = raw_href
            if "uddg=" in raw_href:
                parsed = urllib.parse.urlparse(raw_href)
                qs = urllib.parse.parse_qs(parsed.query)
                if "uddg" in qs and qs["uddg"]:
                    resolved = qs["uddg"][0]
            if resolved.startswith("//"):
                resolved = "https:" + resolved
            if resolved.startswith(("http://", "https://")) and resolved not in seen:
                seen.add(resolved)
                links.append(resolved)
        return links

    @staticmethod
    def _run_powershell(script: str, timeout: int = 8) -> str:
        try:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
            if completed.returncode == 0:
                return (completed.stdout or "").strip()
        except Exception:
            pass
        return ""

    def _find_browser_in_registry(
        self, browser_id: str, exe_names: tuple[str, ...]
    ) -> str:
        """Query Windows Registry App Paths (and StartMenuInternet for Opera GX)."""
        if winreg is None:
            return ""

        hives = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
        app_paths_roots = (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
        )

        if browser_id == "opera_gx":
            start_menu_path = self._find_opera_gx_start_menu_registry()
            if start_menu_path:
                return start_menu_path

        for hive in hives:
            for base_key in app_paths_roots:
                for exe_name in exe_names:
                    try:
                        with winreg.OpenKey(hive, f"{base_key}\\{exe_name}") as key:
                            raw_val, _ = winreg.QueryValueEx(key, "")
                    except OSError:
                        continue

                    if not raw_val:
                        continue
                    candidate = os.path.expandvars(str(raw_val).strip().strip('"'))
                    if not self._safe_isfile(candidate):
                        continue
                    if browser_id == "opera_gx" and "opera gx" not in candidate.lower():
                        continue
                    return candidate

        return ""

    def _find_opera_gx_start_menu_registry(self) -> str:
        """Look up Opera GX registered under Clients\\StartMenuInternet."""
        if winreg is None:
            return ""
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                root = winreg.OpenKey(hive, r"SOFTWARE\Clients\StartMenuInternet")
            except OSError:
                continue
            with root:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(root, idx)
                    except OSError:
                        break
                    idx += 1
                    if "operagx" not in sub_name.lower() and "opera gx" not in sub_name.lower():
                        continue
                    try:
                        with winreg.OpenKey(
                            root, f"{sub_name}\\shell\\open\\command"
                        ) as cmd_key:
                            cmd_val, _ = winreg.QueryValueEx(cmd_key, "")
                    except OSError:
                        continue
                    cleaned = self._extract_exe_from_command(str(cmd_val))
                    if self._safe_isfile(cleaned):
                        return cleaned
        return ""

    @staticmethod
    def _extract_exe_from_command(command: str) -> str:
        text = os.path.expandvars(command.strip())
        if not text:
            return ""
        if text.startswith('"'):
            end_quote = text.find('"', 1)
            if end_quote > 1:
                return text[1:end_quote]
        match = re.search(r"([A-Za-z]:\\[^\"']+\.exe)", text, flags=re.IGNORECASE)
        if match:
            return match.group(1)
        return text.split()[0]

    def _emit_wheel_scroll(self, step_delta: int, steps: int) -> None:
        """Emit smooth Windows mouse wheel scroll steps via user32.mouse_event."""
        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
        for i in range(steps):
            user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, step_delta, 0)
            if i + 1 < steps and self._scroll_step_delay > 0:
                time.sleep(self._scroll_step_delay)

    def _send_hotkey(self, keys: tuple[int, ...]) -> None:
        """Press keys in sequence and release in reverse order using user32.keybd_event."""
        user32: Any = ctypes.windll.user32  # type: ignore[attr-defined]
        for vk in keys:
            flags = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_KEYS else 0
            user32.keybd_event(vk, 0, flags, 0)
        for vk in reversed(keys):
            flags = KEYEVENTF_KEYUP | (
                KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_KEYS else 0
            )
            user32.keybd_event(vk, 0, flags, 0)
