# -*- coding: utf-8 -*-
"""Общие фикстуры тестов BellsPlayer."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# src/ в sys.path для запуска тестов без установки пакета
SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bellsplayer.config import AppConfig            # noqa: E402
from bellsplayer.schedule_model import Schedule      # noqa: E402


@pytest.fixture
def config(tmp_path) -> AppConfig:
    c = AppConfig()
    c.music_dir = str(tmp_path / "music")
    c.music_breaks_dir = str(tmp_path / "music_breaks")
    (tmp_path / "music").mkdir(exist_ok=True)
    (tmp_path / "music_breaks").mkdir(exist_ok=True)
    return c


@pytest.fixture
def schedule() -> Schedule:
    return Schedule()


@pytest.fixture
def mp3_factory(tmp_path):
    """Создаёт «валидные» фиктивные mp3 (содержимое неважно — DummyPlayer)."""

    def make(folder: str = "music", name: str = "t.mp3", duration: float = 300.0):
        d = tmp_path / folder
        d.mkdir(exist_ok=True, parents=True)
        p = d / name
        p.write_bytes(b"ID3 fake mp3 content for tests")
        return str(p), duration

    return make
