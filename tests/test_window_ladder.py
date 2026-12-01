# -*- coding: utf-8 -*-
"""Тесты диагностической лесенки показа окна (bellsplayer.window_ladder).

Проверяются: разбор флагов (--window-stage/--diag-seconds), границы
стадий, исполнение всех 7 стадий в offscreen-режиме (это же делает
diag.bat на машине заказчика, но там падение — нативное) и
опциональный трей MainWindow (стадия 5: окно без трея).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

pytest.importorskip("PyQt6.QtWidgets")

from bellsplayer.window_ladder import (  # noqa: E402
    STAGES, parse_diag_args, run_stage,
)


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


# ------------------------------------------------------------ parse args
class TestParseDiagArgs:
    def test_no_flag_returns_none(self):
        assert parse_diag_args([]) is None
        assert parse_diag_args(["main.py"]) is None
        assert parse_diag_args(["--no-vlc"]) is None

    def test_flag_with_value(self):
        assert parse_diag_args(["--window-stage", "3"]) == (3, 3)
        assert parse_diag_args(["--window-stage", "5", "--no-vlc"]) == (5, 3)

    def test_flag_with_equals(self):
        assert parse_diag_args(["--window-stage=4"]) == (4, 3)

    def test_seconds(self):
        assert parse_diag_args(
            ["--window-stage", "2", "--diag-seconds", "1"]
        ) == (2, 1)
        assert parse_diag_args(
            ["--window-stage=2", "--diag-seconds=7"]
        ) == (2, 7)

    def test_seconds_clamped(self):
        # верхняя граница 60 с: защита от «забыл закрыть окно»
        assert parse_diag_args(
            ["--window-stage", "2", "--diag-seconds", "999"]
        ) == (2, 60)
        assert parse_diag_args(
            ["--window-stage", "2", "--diag-seconds", "-5"]
        ) == (2, 0)

    def test_bad_stage_rejected(self):
        with pytest.raises(SystemExit):
            parse_diag_args(["--window-stage", "0"])
        with pytest.raises(SystemExit):
            parse_diag_args(["--window-stage", str(len(STAGES) + 1)])
        with pytest.raises(SystemExit):
            parse_diag_args(["--window-stage", "abc"])
        # отсутствие значения после флага — тоже ошибка
        with pytest.raises(SystemExit):
            parse_diag_args(["--window-stage"])
        with pytest.raises(SystemExit):
            parse_diag_args(["--window-stage", "2", "--diag-seconds"])

    def test_stages_are_consecutive(self):
        assert [n for n, _ in STAGES] == list(range(1, len(STAGES) + 1))
        assert len(STAGES) == 15


# ---------------------------------------------------------------- stages
@pytest.mark.parametrize("stage", [n for n, _ in STAGES])
def test_stage_runs_offscreen(stage):
    """Стадия исполняется и возвращает 0 (offscreen; на Windows diag.bat
    ловит нативное падение по коду возврата процесса)."""
    rc = run_stage(stage, seconds=0.05)
    assert rc == 0


def test_stage_out_of_range():
    with pytest.raises(SystemExit):
        run_stage(0)
    with pytest.raises(SystemExit):
        run_stage(len(STAGES) + 1)


def test_stage14_sets_gdi_env(monkeypatch):
    """Стадия 14 обязана выставить QT_ENABLE_GDI_FONT_BACKEND=1 до
    построения окна (переменная читается при инициализации шрифтовой
    подсистемы Qt)."""
    monkeypatch.delenv("QT_ENABLE_GDI_FONT_BACKEND", raising=False)
    run_stage(14, seconds=0.05)
    import os

    assert os.environ.get("QT_ENABLE_GDI_FONT_BACKEND") == "1"


# --------------------------------------------------- subprocess: как diag
def test_main_window_stage_flag_subprocess(tmp_path):
    """Тот же вызов, что делает diag.bat: python src\\main.py
    --window-stage N. Полный путь входа (в т.ч. импорт bellsplayer
    из src/main.py и ветку --window-stage до single-instance)."""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    # Чистые данные: config/schedule создаются рядом с tmp, не в проекте
    env["PYTHONPATH"] = str(SRC)
    rc = subprocess.run(
        [
            sys.executable, str(SRC / "main.py"),
            "--window-stage", "5", "--diag-seconds", "0",
        ],
        capture_output=True, text=True, timeout=60, env=env, cwd=tmp_path,
    )
    assert rc.returncode == 0, (rc.stdout, rc.stderr)
    assert "стадия 5" in rc.stdout


# --------------------------------------------------------- tray-optional
def test_main_window_without_tray(qapp, config, schedule):
    """MainWindow(build_tray=False) жив: трей не строится, статус
    обновляется, уведомления не падают без трея."""
    from bellsplayer.audio.dummy_player import DummyPlayer
    from bellsplayer.ringer import RingerController
    from bellsplayer.ui.main_window import MainWindow

    ringer = RingerController(
        config=config, schedule=schedule, player=DummyPlayer(),
    )
    win = MainWindow(
        config=config, schedule=schedule, ringer=ringer,
        config_path=Path(config.music_dir) / "config.json",
        schedule_path=Path(config.music_dir) / "schedule.json",
        start_minimized=False, build_tray=False,
    )
    assert win.tray_icon is None
    assert win.act_mute is None
    win._update_status()      # не падает без act_mute/tray_icon
    win._notify("t", "m", False)
    win._toggle_mute(True)    # sender() не act_mute — прямой путь
    win._toggle_mute(False)
    win.close()


def test_main_window_with_tray(qapp, config, schedule):
    """Обычный путь (build_tray=True по умолчанию) не изменился."""
    from bellsplayer.audio.dummy_player import DummyPlayer
    from bellsplayer.ringer import RingerController
    from bellsplayer.ui.main_window import MainWindow

    ringer = RingerController(
        config=config, schedule=schedule, player=DummyPlayer(),
    )
    win = MainWindow(
        config=config, schedule=schedule, ringer=ringer,
        config_path=Path(config.music_dir) / "config.json",
        schedule_path=Path(config.music_dir) / "schedule.json",
    )
    assert win.tray_icon is not None
    assert win.act_mute is not None
    win.close()
