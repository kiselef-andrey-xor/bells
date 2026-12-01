# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec для BellsPlayer (--onedir, portable, окно без консоли)
import sys
from pathlib import Path

block_cipher = None

PROJECT = SPECPATH  # каталог со spec-файлом
SRC = Path(PROJECT) / "src"

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=[
        # иконка нужна программе (иконки трея рисуются кодом, но exe-иконку
        # и «О программе» ссылается на assets при наличии)
        (str(Path(PROJECT) / "assets" / "BellsPlayer.ico"), "assets"),
    ],
    hiddenimports=[
        "bellsplayer",
        "bellsplayer.paths",
        "bellsplayer.config",
        "bellsplayer.schedule_model",
        "bellsplayer.week_parity",
        "bellsplayer.log_setup",
        "bellsplayer.ringer",
        "bellsplayer.single_instance",
        "bellsplayer.autostart",
        "bellsplayer.window_ladder",
        "bellsplayer.audio.base",
        "bellsplayer.audio.vlc_player",
        "bellsplayer.audio.dummy_player",
        "bellsplayer.audio.fallback_player",
        "bellsplayer.ui.icons",
        "bellsplayer.ui.main_window",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # уменьшение размера и исключение лишнего
        "tkinter", "unittest", "pydoc_data", "distutils",
        "setuptools", "pip", "test", "xmlrpc", "pdb",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BellsPlayer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX часто ломает VLC-сборки и триггерит антивирусы
    console=False,      # без консольного окна (ТЗ 8: консольные окна не поставляются)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(Path(PROJECT) / "assets" / "BellsPlayer.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BellsPlayer",
)
