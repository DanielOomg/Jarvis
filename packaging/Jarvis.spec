# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys

ROOT = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
PYTHON_ROOT = Path(sys.base_prefix)

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = [
    'numpy', 'speech_recognition', 'sounddevice', 'soundfile',
    '_tkinter',
    'PIL', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFilter', 'PIL.ImageTk',
]
datas.append((str(ROOT / 'assets' / 'jarvis.ico'), 'assets'))
tkinter_source = PYTHON_ROOT / 'Lib' / 'tkinter'
if tkinter_source.is_dir():
    # PyInstaller's tkinter hook omits the stdlib package when Tcl cannot be
    # initialized during analysis; bundle its pure Python modules explicitly.
    datas.append((str(tkinter_source), 'tkinter'))
for source, destination in (
    (PYTHON_ROOT / 'tcl' / 'tcl8.6', 'tcl/tcl8.6'),
    (PYTHON_ROOT / 'tcl' / 'tk8.6', 'tcl/tk8.6'),
):
    if source.is_dir():
        datas.append((str(source), destination))
for dll_name in ('tcl86t.dll', 'tk86t.dll'):
    dll_path = PYTHON_ROOT / 'DLLs' / dll_name
    if dll_path.is_file():
        binaries.append((str(dll_path), '.'))
tmp_ret = collect_all('asistente_voz')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('edge_tts')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('PIL')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
a = Analysis(
    [str(ROOT / 'src' / 'main.py')],
    pathex=[str(ROOT / 'src')],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(ROOT / 'packaging' / 'rthook_tkinter.py')],
    # SpeechRecognition detects extras optionally installed in the build venv
    # (Whisper/librosa/torch), but Jarvis never uses them. Excluding them keeps
    # unneeded native AI extensions out of the Windows executable.
    excludes=['qwen_tts', 'librosa', 'torch', 'torchaudio', 'torchvision'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Jarvis',
    icon=str(ROOT / 'assets' / 'jarvis.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
