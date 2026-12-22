"""Windows folder navigation and safe file/folder moving across folders and drives."""

from __future__ import annotations

import difflib
import os
import re
import shutil
import string
import subprocess
import unicodedata
from pathlib import Path

from asistente_voz.config import AssistantConfig
from asistente_voz.models import ActionResult

CREATE_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_LEADING_NOISE_PATTERNS: tuple[str, ...] = (
    r"^(?:la\s+|el\s+|los\s+|las\s+|un\s+|una\s+)?(?:carpeta|directorio|folder|archivo|fichero)\s+(?:de\s+|del\s+|llamada\s+|llamado\s+)?",
    r"^(?:a\s+la\s+|al\s+|a\s+|en\s+el\s+|en\s+la\s+|en\s+|el\s+|la\s+|los\s+|las\s+|mi\s+|mis\s+)",
)

_PHONETIC_FOLDER_FIXES: tuple[tuple[str, str], ...] = (
    (r"\bapp\s+data\b", "appdata"),
    (r"\bapdata\b", "appdata"),
    (r"\bap\s+data\b", "appdata"),
    (r"\blocal\s+app\s*data\b", "appdata local"),
    (r"\bapp\s*data\s+local\b", "appdata local"),
    (r"\bmaincraft\b", "minecraft"),
    (r"\bmaicra\b", "minecraft"),
)

_DRIVE_PATTERN = re.compile(
    r"^(?:(?:el\s+|al\s+|la\s+)?(?:disco(?:\s+local)?|unidad|particion)\s+)?([a-zA-Z])\s*:?[\\/]?$"
)

_COMPILED_LEADING_NOISE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pat) for pat in _LEADING_NOISE_PATTERNS
)
_COMPILED_PHONETIC_FOLDER_FIXES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pat), replacement) for pat, replacement in _PHONETIC_FOLDER_FIXES
)

# Protected system folder names (resolved case-insensitively) that must never be moved as source.
_PROTECTED_TOP_NAMES: frozenset[str] = frozenset(
    {
        "windows",
        "system32",
        "syswow64",
        "winsxs",
        "program files",
        "program files (x86)",
        "programdata",
        "users",
        "boot",
        "recovery",
        "$recycle.bin",
        "system volume information",
    }
)


def _normalize(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"\s+", " ", no_accents.lower()).strip()
    return cleaned


def _clean_folder_query(text: str) -> str:
    norm = _normalize(text.strip().strip('"').strip("'"))
    if not norm:
        return ""
    for pattern, replacement in _COMPILED_PHONETIC_FOLDER_FIXES:
        norm = pattern.sub(replacement, norm)
    for _ in range(3):
        prev = norm
        for pat in _COMPILED_LEADING_NOISE_PATTERNS:
            norm = pat.sub("", norm).strip()
        if norm == prev:
            break
    return norm


class FileManager:
    """Resolves Windows folders/drives, opens them in Explorer, and safely moves items."""

    def __init__(self, config: AssistantConfig) -> None:
        self.config = config
        self.last_path: str = ""

    def list_drives(self) -> list[str]:
        """Return existing Windows drive roots (e.g. ['C:\\\\', 'D:\\\\'])."""
        drives: list[str] = []
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            try:
                if os.path.isdir(root):
                    drives.append(root)
            except OSError:
                continue
        return drives

    def get_special_folders(self) -> dict[str, Path]:
        """Build mapping of normalized Spanish/English special Windows folder names to Paths."""
        home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
        appdata = Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming"))
        local_appdata = Path(
            os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        )
        temp_dir = Path(
            os.environ.get("TEMP")
            or os.environ.get("TMP")
            or str(local_appdata / "Temp")
        )
        program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        program_files_x86 = Path(
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        )

        desktop = self._detect_user_subfolder(home, ("Desktop", "Escritorio"))
        downloads = self._detect_user_subfolder(home, ("Downloads", "Descargas"))
        documents = self._detect_user_subfolder(home, ("Documents", "Documentos"))
        pictures = self._detect_user_subfolder(home, ("Pictures", "Imágenes", "Imagenes"))
        music = self._detect_user_subfolder(home, ("Music", "Música", "Musica"))
        videos = self._detect_user_subfolder(home, ("Videos", "Vídeos"))

        return {
            "appdata": appdata,
            "roaming": appdata,
            "appdata roaming": appdata,
            "appdata local": local_appdata,
            "localappdata": local_appdata,
            "local": local_appdata,
            "appdata locallow": home / "AppData" / "LocalLow",
            "locallow": home / "AppData" / "LocalLow",
            "escritorio": desktop,
            "desktop": desktop,
            "descargas": downloads,
            "downloads": downloads,
            "documentos": documents,
            "documents": documents,
            "imagenes": pictures,
            "pictures": pictures,
            "fotos": pictures,
            "musica": music,
            "music": music,
            "videos": videos,
            "usuario": home,
            "home": home,
            "perfil": home,
            "temp": temp_dir,
            "temporales": temp_dir,
            "archivos temporales": temp_dir,
            "archivos de programa": program_files,
            "program files": program_files,
            "archivos de programa x86": program_files_x86,
            "program files x86": program_files_x86,
            "minecraft": appdata / ".minecraft",
            ".minecraft": appdata / ".minecraft",
        }

    def open_folder(self, target: str) -> ActionResult:
        """Open a Windows folder (or select a file) in File Explorer."""
        cleaned = target.strip()
        if not cleaned:
            return ActionResult(
                ok=False,
                message="Dime qué carpeta o disco quieres abrir.",
                action="open_folder",
            )

        resolved, ambiguous = self._resolve_item(cleaned, must_exist=True)
        if ambiguous:
            options = ", ".join(str(p) for p in ambiguous[:3])
            return ActionResult(
                ok=False,
                message=f"Encontré varias coincidencias para '{cleaned}': {options}. ¿Cuál quieres abrir?",
                action="open_folder",
                details={"target": cleaned, "ambiguous": True, "candidates": [str(p) for p in ambiguous]},
            )

        if resolved is None:
            return ActionResult(
                ok=False,
                message=f"No encontré la carpeta '{cleaned}' en el PC.",
                action="open_folder",
                details={"target": cleaned},
            )

        try:
            if self._safe_is_file(resolved):
                subprocess.Popen(
                    ["explorer.exe", f"/select,{resolved}"],
                    creationflags=CREATE_NO_WINDOW,
                )
            else:
                os.startfile(str(resolved))  # type: ignore[attr-defined]
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude abrir '{resolved}': {exc}",
                action="open_folder",
                details={"path": str(resolved), "error": str(exc)},
            )

        self.last_path = str(resolved)
        label = resolved.name or str(resolved)
        return ActionResult(
            ok=True,
            message=f"¡Listo! Abriendo {label}.",
            action="open_folder",
            details={"path": str(resolved), "target": cleaned},
        )

    def move_item(self, source: str, destination: str) -> ActionResult:
        """Safely move a file or folder to another folder or drive."""
        src_raw = source.strip()
        dst_raw = destination.strip()
        if not src_raw or not dst_raw:
            return ActionResult(
                ok=False,
                message="Necesito saber qué archivo o carpeta mover y hacia dónde.",
                action="move_item",
                details={"source": src_raw, "destination": dst_raw},
            )

        src_path, src_ambiguous = self._resolve_item(src_raw, must_exist=True)
        if src_ambiguous:
            options = ", ".join(str(p) for p in src_ambiguous[:3])
            return ActionResult(
                ok=False,
                message=f"Encontré varios elementos parecidos a '{src_raw}': {options}. Dime cuál exactamente.",
                action="move_item",
                details={
                    "ambiguous": True,
                    "candidates": [str(p) for p in src_ambiguous],
                },
            )
        if src_path is None:
            return ActionResult(
                ok=False,
                message=f"No encontré '{src_raw}' para moverlo.",
                action="move_item",
                details={"source": src_raw, "destination": dst_raw},
            )

        if self._is_protected_source(src_path):
            return ActionResult(
                ok=False,
                message=(
                    f"Por seguridad, no puedo mover la carpeta crítica del sistema '{src_path}'."
                ),
                action="move_item",
                details={"protected": True, "source": str(src_path)},
            )

        dst_path, dst_ambiguous = self._resolve_item(dst_raw, must_exist=True)
        if dst_ambiguous:
            options = ", ".join(str(p) for p in dst_ambiguous[:3])
            return ActionResult(
                ok=False,
                message=f"Encontré varias carpetas destino parecidas a '{dst_raw}': {options}.",
                action="move_item",
                details={
                    "ambiguous": True,
                    "candidates": [str(p) for p in dst_ambiguous],
                },
            )
        if dst_path is None:
            return ActionResult(
                ok=False,
                message=f"No encontré la carpeta destino '{dst_raw}'.",
                action="move_item",
                details={"source": str(src_path), "destination": dst_raw},
            )

        if not self._safe_is_dir(dst_path):
            return ActionResult(
                ok=False,
                message=f"El destino '{dst_path}' no es una carpeta válida.",
                action="move_item",
                details={"source": str(src_path), "destination": str(dst_path)},
            )

        try:
            src_resolved = src_path.resolve()
        except OSError:
            src_resolved = src_path
        try:
            dst_resolved = dst_path.resolve()
        except OSError:
            dst_resolved = dst_path

        if src_resolved == dst_resolved or (
            self._safe_is_dir(src_resolved) and dst_resolved.is_relative_to(src_resolved)
        ):
            return ActionResult(
                ok=False,
                message="No puedo mover una carpeta dentro de sí misma.",
                action="move_item",
                details={"source": str(src_path), "destination": str(dst_path)},
            )

        final_target = dst_path / src_path.name
        if self._safe_exists(final_target):
            return ActionResult(
                ok=False,
                message=(
                    f"Ya existe '{src_path.name}' en {dst_path}. "
                    "No lo moví para evitar sobrescribir tus archivos."
                ),
                action="move_item",
                details={
                    "conflict": True,
                    "source": str(src_path),
                    "destination": str(final_target),
                },
            )

        try:
            moved_result = shutil.move(str(src_path), str(final_target))
        except Exception as exc:
            return ActionResult(
                ok=False,
                message=f"No pude mover '{src_path.name}' a {dst_path}: {exc}",
                action="move_item",
                details={
                    "source": str(src_path),
                    "destination": str(final_target),
                    "error": str(exc),
                },
            )

        self.last_path = str(moved_result)
        return ActionResult(
            ok=True,
            message=f"¡Hecho! Moví '{src_path.name}' a {dst_path}.",
            action="move_item",
            details={
                "source": str(src_path),
                "destination": str(moved_result),
            },
        )

    def resolve_path(self, target: str, must_exist: bool = True) -> Path | None:
        """Public helper to resolve a folder/drive/item name or path."""
        resolved, ambiguous = self._resolve_item(target, must_exist=must_exist)
        if ambiguous:
            return None
        return resolved

    # ------------------------------------------------------------------
    # Resolution & protection helpers
    # ------------------------------------------------------------------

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
    def _safe_exists(path: Path) -> bool:
        try:
            return path.exists()
        except OSError:
            return False

    @classmethod
    def _detect_user_subfolder(cls, home: Path, candidates: tuple[str, ...]) -> Path:
        onedrive = os.environ.get("OneDrive", "")
        for name in candidates:
            direct = home / name
            if cls._safe_is_dir(direct):
                return direct
        if onedrive:
            for name in candidates:
                od_path = Path(onedrive) / name
                if cls._safe_is_dir(od_path):
                    return od_path
        return home / candidates[0]

    def _resolve_item(
        self, target: str, must_exist: bool = True
    ) -> tuple[Path | None, list[Path]]:
        raw = target.strip().strip('"').strip("'")
        if not raw:
            return None, []

        # 1. Explicit filesystem path (including env vars like %APPDATA%\.minecraft)
        expanded_raw = os.path.expandvars(os.path.expanduser(raw))
        if re.match(r"^[a-zA-Z]:$", expanded_raw):
            expanded_raw = f"{expanded_raw[0].upper()}:\\"
        if (
            os.path.isabs(expanded_raw)
            or "\\" in expanded_raw
            or "/" in expanded_raw
            or (len(expanded_raw) >= 2 and expanded_raw[1] == ":")
        ):
            direct_path = Path(expanded_raw)
            if self._safe_exists(direct_path):
                return direct_path, []
            # Support relative subpaths anchored at a special folder, custom alias, or drive
            # e.g. "Descargas\\fotos", "AppData\\.minecraft", "disco D\\juegos"
            if not os.path.isabs(expanded_raw) and ("\\" in raw or "/" in raw):
                parts = [p.strip() for p in re.split(r"[\\/]+", raw) if p.strip()]
                if len(parts) >= 2:
                    base_path, _ = self._resolve_item(parts[0], must_exist=True)
                    if base_path is not None and self._safe_is_dir(base_path):
                        joined = base_path.joinpath(*parts[1:])
                        if self._safe_exists(joined) or not must_exist:
                            return joined, []
                        if len(parts) == 2:
                            found_sub, ambig_sub = self._search_in_roots(
                                [base_path], _clean_folder_query(parts[1])
                            )
                            if found_sub is not None or ambig_sub:
                                return found_sub, ambig_sub
            if not must_exist and os.path.isabs(expanded_raw):
                return direct_path, []

        cleaned = _clean_folder_query(raw)
        if not cleaned:
            return None, []

        # 2. Custom folder aliases from config (checked dynamically, highest priority)
        custom_aliases = getattr(self.config, "custom_folder_aliases", {}) or {}
        norm_raw = _normalize(raw)
        for alias_key, alias_val in custom_aliases.items():
            norm_key = _normalize(str(alias_key))
            if norm_key and norm_key in (cleaned, norm_raw):
                alias_path = Path(os.path.expandvars(os.path.expanduser(str(alias_val).strip())))
                if not must_exist or self._safe_exists(alias_path):
                    return alias_path, []

        # 3. Drive reference ("disco D", "unidad D", "D:")
        drive_match = _DRIVE_PATTERN.match(cleaned) or _DRIVE_PATTERN.match(norm_raw)
        if drive_match:
            letter = drive_match.group(1).upper()
            drive_path = Path(f"{letter}:\\")
            if not must_exist or self._safe_exists(drive_path):
                return drive_path, []
            return None, []

        # 4. Compound phrasing ("fotos de Descargas", "juegos en el disco D")
        compound_match = re.match(r"^(.+?)\s+(?:de|del|en)\s+(.+)$", cleaned)
        if compound_match:
            item_part = _clean_folder_query(compound_match.group(1))
            parent_part = compound_match.group(2).strip()
            parent_path, _ = self._resolve_item(parent_part, must_exist=True)
            if parent_path is not None and self._safe_is_dir(parent_path) and item_part:
                found, ambig = self._search_in_roots([parent_path], item_part)
                if found is not None or ambig:
                    return found, ambig

        # 5. Built-in special Windows folders
        specials = self.get_special_folders()
        if cleaned in specials:
            candidate = specials[cleaned]
            if not must_exist or self._safe_exists(candidate):
                return candidate, []

        # Check fuzzy match against special folder keys (e.g. "descarga" -> "descargas")
        for key, folder_path in specials.items():
            if difflib.SequenceMatcher(None, cleaned, key).ratio() >= 0.88:
                if not must_exist or self._safe_exists(folder_path):
                    return folder_path, []

        # 6. Automatic search inside Desktop, Downloads, Documents, AppData, and drive roots
        search_roots = self._default_search_roots(specials)
        return self._search_in_roots(search_roots, cleaned)

    def _default_search_roots(self, specials: dict[str, Path]) -> list[Path]:
        ordered: list[Path] = [
            specials["escritorio"],
            specials["descargas"],
            specials["documentos"],
            specials["imagenes"],
            specials["musica"],
            specials["videos"],
            specials["appdata"],
            specials["appdata local"],
            specials["usuario"],
        ]
        for drive in self.list_drives():
            ordered.append(Path(drive))

        unique: list[Path] = []
        seen: set[str] = set()
        for root in ordered:
            key = str(root).lower()
            if key not in seen and self._safe_is_dir(root):
                seen.add(key)
                unique.append(root)
        return unique

    def _search_in_roots(
        self, roots: list[Path], norm_query: str
    ) -> tuple[Path | None, list[Path]]:
        exact_matches: list[Path] = []
        partial_matches: list[tuple[float, Path]] = []
        seen_paths: set[str] = set()

        for root in roots:
            try:
                entries = list(root.iterdir())
            except OSError:
                continue

            for entry in entries:
                key = str(entry).lower()
                if key in seen_paths:
                    continue
                seen_paths.add(key)

                entry_norm = _normalize(entry.name)
                stem_norm = _normalize(entry.stem)

                if norm_query in (entry_norm, stem_norm):
                    exact_matches.append(entry)
                    continue

                if len(norm_query) >= 3 and (
                    norm_query in entry_norm or entry_norm.startswith(norm_query)
                ):
                    ratio = difflib.SequenceMatcher(None, norm_query, entry_norm).ratio()
                    partial_matches.append((max(ratio, 0.75), entry))
                else:
                    ratio = difflib.SequenceMatcher(None, norm_query, entry_norm).ratio()
                    if ratio >= 0.80:
                        partial_matches.append((ratio, entry))

        if len(exact_matches) == 1:
            return exact_matches[0], []
        if len(exact_matches) > 1:
            # Prefer directories over files, otherwise pick highest-priority root order
            dirs = [p for p in exact_matches if self._safe_is_dir(p)]
            if len(dirs) == 1:
                return dirs[0], []
            return exact_matches[0], []

        if len(partial_matches) == 1:
            return partial_matches[0][1], []
        if len(partial_matches) > 1:
            partial_matches.sort(key=lambda pair: -pair[0])
            top_score = partial_matches[0][0]
            close_ties = [
                p for score, p in partial_matches if top_score - score <= 0.08
            ]
            if len(close_ties) == 1:
                return close_ties[0], []
            return None, close_ties

        return None, []

    def _is_protected_source(self, path: Path) -> bool:
        """Protect critical Windows OS directories and drive roots from being moved."""
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path

        # Never allow moving an entire drive root (e.g. C:\, D:\)
        if resolved.parent == resolved:
            return True

        parts_lower = [part.lower() for part in resolved.parts]

        # Block C:\Windows and anything inside Windows\System32 / SysWOW64 / Windows itself
        windir = os.environ.get("WINDIR", r"C:\Windows")
        try:
            win_resolved = Path(windir).resolve()
            if resolved == win_resolved or resolved.is_relative_to(win_resolved):
                return True
        except OSError:
            pass

        # Block Program Files, ProgramData, Users root, and top-level protected folders
        if len(parts_lower) <= 2 and parts_lower[-1] in _PROTECTED_TOP_NAMES:
            return True
        if any(part in {"system32", "syswow64", "winsxs"} for part in parts_lower):
            return True

        # Block moving user profile root or AppData root themselves (subfolders inside them ARE allowed)
        protected_roots: list[Path] = []
        for env_var in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"):
            val = os.environ.get(env_var, "")
            if val:
                try:
                    protected_roots.append(Path(val).resolve())
                except OSError:
                    continue

        if resolved in protected_roots:
            return True

        return False
