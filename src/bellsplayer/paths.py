# -*- coding: utf-8 -*-
"""BellsPlayer — утилиты работы с путями и portable-режимом.

Все данные (config.json, schedule.json, logs/, music/, music_breaks/)
лежат рядом с исполняемым файлом. При работе из исходников — рядом
с корнем проекта (папка src/..).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "BellsPlayer"
APP_VERSION = "1.0.2"


def is_frozen() -> bool:
    """True, когда программа собрана PyInstaller в exe."""
    return getattr(sys, "frozen", False)


def app_dir() -> Path:
    """Каталог с данными (рядом с exe или с исходниками)."""
    if is_frozen():
        # PyInstaller --onedir: sys.executable лежит внутри BellsPlayer/
        return Path(sys.executable).resolve().parent
    # Исходники: src/bellsplayer/... -> поднимаемся до корня пакета src/
    p = Path(__file__).resolve()
    # .../src/bellsplayer/paths.py -> .../src/bellsplayer -> .../src -> корень
    return p.parent.parent.parent


def data_file(name: str) -> Path:
    """Путь к файлу данных в каталоге программы (config.json и т.п.)."""
    return app_dir() / name


def default_music_dir() -> Path:
    return app_dir() / "music"


def default_music_breaks_dir() -> Path:
    return app_dir() / "music_breaks"


def logs_dir() -> Path:
    return app_dir() / "logs"


def vlc_plugin_path_hints() -> list[str]:
    """Каталоги, где может лежать portable-VLC (папка vlc/ рядом с exe).

    Сначала portable (приоритет), затем системные установки.
    """
    hints: list[str] = []
    base = app_dir()
    for sub in ("vlc", "VLC", "vlc-portable"):
        cand = base / sub
        if cand.is_dir():
            hints.append(str(cand))
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        pf = os.environ.get(env)
        if pf:
            cand = Path(pf) / "VideoLAN" / "VLC"
            if cand.is_dir():
                hints.append(str(cand))
    return hints


def ensure_dirs() -> None:
    """Создать служебные папки, если их нет (music создаётся при поставке)."""
    for d in (logs_dir(),):
        d.mkdir(parents=True, exist_ok=True)
