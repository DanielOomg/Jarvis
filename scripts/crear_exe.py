"""Construye Jarvis.exe y, con --watch, lo reconstruye al cambiar el código."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IGNORED = {".venv", "build", "dist", "__pycache__", ".git"}


def sources() -> dict[Path, int]:
    found: dict[Path, int] = {}
    for base in (ROOT / "src", ROOT / "assets", ROOT / "packaging"):
        paths = [base] if base.is_file() else base.rglob("*") if base.exists() else []
        for path in paths:
            if path.is_file() and not any(part in IGNORED for part in path.parts):
                if path.suffix in {".py", ".json", ".ico", ".spec"}:
                    try:
                        found[path] = path.stat().st_mtime_ns
                    except OSError:
                        pass
    return found


def sync_llama_runtime() -> None:
    """Copia llama-server.exe y DLLs de runtime/llama/ a dist/llama_runtime/."""
    src_dir = ROOT / "runtime" / "llama"
    if not src_dir.is_dir():
        return
    dst_dir = ROOT / "dist" / "llama_runtime"
    dst_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[Path] = []
    server_exe = src_dir / "llama-server.exe"
    if server_exe.is_file():
        candidates.append(server_exe)
    for dll in sorted(src_dir.glob("*.dll"), key=lambda p: p.name.lower()):
        if dll.is_file():
            candidates.append(dll)
    if not candidates:
        return
    expected_names = {p.name.lower() for p in candidates}
    removed = 0
    for stale in list(dst_dir.glob("*.dll")):
        if stale.name.lower() not in expected_names:
            try:
                stale.unlink()
                removed += 1
            except OSError:
                pass
    copied = 0
    skipped = 0
    for src_file in candidates:
        dst_file = dst_dir / src_file.name
        try:
            if dst_file.is_file():
                src_stat = src_file.stat()
                dst_stat = dst_file.stat()
                if (
                    src_stat.st_size == dst_stat.st_size
                    and int(src_stat.st_mtime) == int(dst_stat.st_mtime)
                ):
                    skipped += 1
                    continue
            shutil.copy2(src_file, dst_file)
            copied += 1
        except OSError as exc:
            print(
                f"Advertencia: no se pudo copiar {src_file.name} a {dst_dir}: {exc}",
                flush=True,
            )
    extra = f", {removed} obsoletos eliminados" if removed else ""
    print(
        f"Motor llama sincronizado en {dst_dir} ({copied} copiados, {skipped} sin cambios{extra}).",
        flush=True,
    )


def build() -> bool:
    staged_dir = ROOT / "build" / "staged"
    staged_dir.mkdir(parents=True, exist_ok=True)
    staged_exe = staged_dir / "Jarvis.exe"
    pending_exe = staged_dir / "Jarvis.pending"
    destination = ROOT / "dist" / "Jarvis.exe"
    destination.parent.mkdir(parents=True, exist_ok=True)
    venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
    builder_python = venv_python if venv_python.is_file() else Path(sys.executable)
    command = [
        str(builder_python), "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(staged_dir),
        "--workpath", str(ROOT / "build" / "Jarvis"),
        str(ROOT / "packaging" / "Jarvis.spec"),
    ]
    print("\nConstruyendo Jarvis.exe…", flush=True)
    build_env = os.environ.copy()
    python_root = Path(sys.base_prefix)
    tcl_library = python_root / "tcl" / "tcl8.6"
    tk_library = python_root / "tcl" / "tk8.6"
    python_dlls = python_root / "DLLs"
    if tcl_library.is_dir() and tk_library.is_dir() and python_dlls.is_dir():
        build_env["TCL_LIBRARY"] = str(tcl_library)
        build_env["TK_LIBRARY"] = str(tk_library)
        build_env["PATH"] = str(python_dlls) + os.pathsep + build_env.get("PATH", "")
    result = subprocess.run(command, cwd=ROOT, env=build_env)
    if result.returncode == 0:
        os.replace(staged_exe, pending_exe)
        try:
            os.replace(pending_exe, destination)
        except OSError as exc:
            print(
                f"No se pudo reemplazar Jarvis.exe. El nuevo ejecutable quedó preparado en {pending_exe}. "
                f"Cierra Jarvis y ejecuta 'python scripts/crear_exe.py --replace-staged': {exc}",
                flush=True,
            )
            return False
        sync_llama_runtime()
        print(f"Listo: {destination}", flush=True)
        return True
    print("Falló la compilación. Revisa el error anterior.", flush=True)
    return False


def replace_staged() -> bool:
    staged_exe = ROOT / "build" / "staged" / "Jarvis.pending"
    destination = ROOT / "dist" / "Jarvis.exe"
    if not staged_exe.is_file():
        print("No existe un ejecutable preparado; ejecuta primero python scripts/crear_exe.py.")
        return False
    try:
        os.replace(staged_exe, destination)
    except OSError as exc:
        print(f"Cierra Jarvis para reemplazar el ejecutable: {exc}")
        return False
    sync_llama_runtime()
    print(f"Actualizado: {destination}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true", help="Reconstruir al cambiar fuentes .py o config.json")
    parser.add_argument("--replace-staged", action="store_true", help="Instalar el Jarvis.exe ya compilado en build/staged")
    args = parser.parse_args()
    if args.replace_staged:
        replace_staged()
        return
    if not build() or not args.watch:
        return
    print("Vigilando cambios. Ctrl+C para terminar.", flush=True)
    previous = sources()
    while True:
        time.sleep(1)
        current = sources()
        if current != previous:
            time.sleep(0.8)  # espera a que termine de guardarse el archivo
            previous = sources()
            build()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nVigilancia detenida.")
