# -*- coding: utf-8 -*-
"""GUI-тесты в offscreen-режиме (без реального дисплея)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PyQt6.QtWidgets")


from datetime import datetime                                   # noqa: E402
from pathlib import Path                                        # noqa: E402

from bellsplayer.audio.dummy_player import DummyPlayer          # noqa: E402
from bellsplayer.config import AppConfig                        # noqa: E402
from bellsplayer.ringer import RingerController                 # noqa: E402
from bellsplayer.schedule_model import Schedule, ScheduleEntry  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def env(tmp_path, qapp):
    music = tmp_path / "music"
    music.mkdir()
    (music / "a.mp3").write_bytes(b"x")
    cfg = AppConfig()
    cfg.music_dir = str(music)
    cfg.music_breaks_dir = str(tmp_path / "music_breaks")
    sched = Schedule(entries=[
        ScheduleEntry(week=1, day=1, time="08:00"),
        ScheduleEntry(week=2, day=1, time="08:30", musical=True, type="перемена"),
    ])
    player = DummyPlayer()
    ringer = RingerController(
        config=cfg, schedule=sched, player=player,
        config_path=tmp_path / "config.json",
    )
    return {
        "cfg": cfg, "sched": sched, "player": player, "ringer": ringer,
        "tmp": tmp_path,
    }


def test_main_window_builds(env):
    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    assert win.tabs.count() == 3
    assert win.tabs.tabText(0) == "Расписание"
    assert win.tabs.tabText(1) == "Настройки"
    assert win.tabs.tabText(2) == "О программе"
    # В недельном режиме таблица содержит все строки
    assert win.model.rowCount() == 2
    win._quit()


def test_main_window_two_weekly_filter(env):
    from bellsplayer.ui.main_window import MainWindow

    env["cfg"].schedule_mode = "two_weekly"
    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    assert win.combo_week.isEnabled()
    assert win.model.rowCount() == 1  # только Неделя 1
    # Переключение на Неделю 2
    win.combo_week.setCurrentIndex(1)
    assert win.model.rowCount() == 1
    # Заголовок следующего звонка обновляется без исключений
    win._update_status()
    win._quit()


def test_add_remove_rows(env):
    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    n0 = win.model.rowCount()
    win._add_row()
    assert win.model.rowCount() == n0 + 1
    # Расписание автосохранено
    saved, _ = Schedule.load(env["tmp"] / "schedule.json")
    assert len(saved.entries) == n0 + 1
    # Удаление первой строки
    win.table.selectRow(0)
    # авто-ответ Yes на вопрос об удалении
    from PyQt6.QtWidgets import QMessageBox

    orig = QMessageBox.question
    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    try:
        win._remove_rows()
    finally:
        QMessageBox.question = orig
    assert win.model.rowCount() == n0
    win._quit()


def test_mute_button_updates_status(env):
    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    assert win.btn_mute.text() == "Mute"
    win._toggle_mute(True)
    assert env["ringer"].muted is True
    win._update_status()
    assert win.btn_mute.text() == "Снять Mute"
    assert win.act_mute.isChecked()
    win._toggle_mute(False)
    assert env["ringer"].muted is False
    win._quit()


def test_settings_reflect_config(env):
    from bellsplayer.ui.main_window import MainWindow

    env["cfg"].musical_breaks_enabled = True
    env["cfg"].trim_before_next_sec = 45
    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    assert win.chk_breaks.isChecked()
    assert win.spin_trim.value() == 45
    # Изменение настройки уходит в конфиг
    win.spin_trim.setValue(50)
    assert env["cfg"].trim_before_next_sec == 50
    win._quit()


def test_close_event_hides_to_tray(env):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QCloseEvent

    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    win.show()
    ev = QCloseEvent()
    win.closeEvent(ev)
    assert not win.isVisible()  # окно скрыто, программа работает в трее
    win._quit()


def test_attach_player_rebinds_end_callback(env):
    """attach_player: при замене плеера (запасной -> VLC) окно
    перепривязывает end_callback на новый объект."""
    from bellsplayer.ui.main_window import MainWindow

    new_player = DummyPlayer()
    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    try:
        old_cb = env["player"].end_callback
        win.attach_player(new_player)
        assert new_player.end_callback is not None
        assert new_player.end_callback is not old_cb
        # вызов колбэка не падает (перенос в GUI-поток через invokeMethod)
        new_player.end_callback("x.mp3")
    finally:
        win._quit()


def test_show_vlc_warning_no_crash(env):
    """show_vlc_warning вызывается после неудачной инициализации VLC;
    в offscreen-режиме окно предупреждения не должно ронять тест."""
    from PyQt6.QtWidgets import QMessageBox

    from bellsplayer.ui.main_window import MainWindow

    win = MainWindow(
        config=env["cfg"], schedule=env["sched"], ringer=env["ringer"],
        config_path=env["tmp"] / "config.json",
        schedule_path=env["tmp"] / "schedule.json",
    )
    orig = QMessageBox.warning
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    try:
        win.show_vlc_warning("тестовая причина")
    finally:
        QMessageBox.warning = orig
        win._quit()
