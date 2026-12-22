from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

APP_VERSION: str = "5.5.0"
GITHUB_REPO: str = "DanielOomg/Jarvis"
DEFAULT_INSTALLER_ASSET: str = "Jarvis-Setup.exe"
_GITHUB_API_RELEASE_URL = "https://api.github.com/repos/{repo}/releases/latest"
_CHUNK_SIZE = 65536
_LEADING_DIGITS_RE = re.compile(r"^(\d+)")


@dataclass
class UpdateInfo:
    """Información sobre la disponibilidad de una actualización de Jarvis."""

    current_version: str
    latest_version: str
    has_update: bool
    release_url: str = ""
    download_url: str = ""
    asset_name: str = ""
    release_notes: str = ""
    error: str = ""


def parse_version(tag: str) -> tuple[int, ...]:
    """Convierte una etiqueta semver (p. ej. 'v5.1.0' o '5.0.2-beta') en tupla de enteros."""
    if not isinstance(tag, str):
        return (0,)
    cleaned = tag.strip()
    if not cleaned:
        return (0,)
    cleaned = re.sub(r"^[vV]+", "", cleaned).strip()
    # Quitar sufijos de pre-release o metadatos de compilación (-beta.1, +build.2)
    cleaned = re.split(r"[-+]", cleaned, maxsplit=1)[0].strip()
    if not cleaned:
        return (0,)

    parts: list[int] = []
    for raw_part in cleaned.split("."):
        match = _LEADING_DIGITS_RE.match(raw_part.strip())
        if not match:
            break
        parts.append(int(match.group(1)))

    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Devuelve True si `latest` representa una versión estrictamente mayor que `current`."""
    latest_tuple = parse_version(latest)
    current_tuple = parse_version(current)
    max_len = max(len(latest_tuple), len(current_tuple))
    padded_latest = latest_tuple + (0,) * (max_len - len(latest_tuple))
    padded_current = current_tuple + (0,) * (max_len - len(current_tuple))
    return padded_latest > padded_current


def _select_installer_asset(
    assets: list[dict[str, Any]],
    preferred_name: str = DEFAULT_INSTALLER_ASSET,
) -> tuple[str, str]:
    """Encuentra el instalador preferido (Jarvis-Setup.exe) o un .exe alternativo."""
    if not isinstance(assets, list):
        return "", ""

    preferred_lower = preferred_name.lower()
    fallback_exe: tuple[str, str] = ("", "")

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        if not name or not url:
            continue
        name_lower = name.lower()
        if name_lower == preferred_lower:
            return name, url
        if not fallback_exe[0] and name_lower.endswith(".exe"):
            fallback_exe = (name, url)

    return fallback_exe


def check_for_updates(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO,
    timeout: float = 6.0,
) -> UpdateInfo:
    """Consulta la API de GitHub Releases para comprobar si existe una nueva versión."""
    api_url = _GITHUB_API_RELEASE_URL.format(repo=repo.strip("/"))
    fallback_release_url = f"https://github.com/{repo.strip('/')}/releases"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Jarvis/{current_version}",
    }
    request = urllib.request.Request(api_url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read()
        payload = json.loads(raw_bytes.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            has_update=False,
            release_url=fallback_release_url,
            error=f"Error HTTP {exc.code} al consultar GitHub Releases.",
        )
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            has_update=False,
            release_url=fallback_release_url,
            error=f"No se pudo conectar con GitHub ({reason}).",
        )
    except (OSError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            has_update=False,
            release_url=fallback_release_url,
            error=f"Error al procesar la respuesta de actualización: {exc}",
        )

    if not isinstance(payload, dict):
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            has_update=False,
            release_url=fallback_release_url,
            error="Respuesta inesperada del servidor de actualizaciones.",
        )

    raw_tag = str(payload.get("tag_name") or payload.get("name") or "").strip()
    latest_version = re.sub(r"^[vV]+", "", raw_tag).strip() or current_version
    release_url = str(payload.get("html_url") or fallback_release_url).strip()
    release_notes = str(payload.get("body") or "").strip()
    asset_name, download_url = _select_installer_asset(payload.get("assets") or [])
    has_update = is_newer_version(latest_version, current_version)

    return UpdateInfo(
        current_version=current_version,
        latest_version=latest_version,
        has_update=has_update,
        release_url=release_url,
        download_url=download_url,
        asset_name=asset_name,
        release_notes=release_notes,
    )


def download_update(
    update_info: UpdateInfo,
    dest_dir: Path | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    timeout: float = 60.0,
) -> Path:
    """Descarga el instalador indicado en `update_info` y devuelve su ruta local."""
    download_url = (update_info.download_url or "").strip()
    if not download_url:
        raise ValueError("No hay URL de descarga disponible para esta actualización.")

    target_dir = Path(dest_dir) if dest_dir is not None else Path(tempfile.gettempdir()) / "JarvisUpdates"
    target_dir.mkdir(parents=True, exist_ok=True)

    raw_name = (update_info.asset_name or DEFAULT_INSTALLER_ASSET).strip()
    safe_name = Path(raw_name.replace("\\", "/")).name or DEFAULT_INSTALLER_ASSET
    final_path = target_dir / safe_name
    part_path = target_dir / f"{safe_name}.part"

    request = urllib.request.Request(
        download_url,
        headers={"User-Agent": f"Jarvis/{update_info.current_version or APP_VERSION}"},
        method="GET",
    )

    downloaded = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_length_hdr = response.headers.get("Content-Length") if response.headers else None
            try:
                total_bytes = int(content_length_hdr) if content_length_hdr else 0
            except (TypeError, ValueError):
                total_bytes = 0

            with part_path.open("wb") as fh:
                while True:
                    chunk = response.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback is not None:
                        progress_callback(downloaded, total_bytes)

        part_path.replace(final_path)
    except Exception:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        raise

    return final_path


def launch_installer(installer_path: Path | str) -> bool:
    """Ejecuta el instalador descargado de forma desacoplada sin bloquear Jarvis."""
    path = Path(installer_path)
    if not path.is_file():
        return False

    kwargs: dict[str, Any] = {"close_fds": True}
    if os.name == "nt":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["creationflags"] = detached | new_group

    try:
        subprocess.Popen([str(path)], **kwargs)
        return True
    except OSError:
        return False
