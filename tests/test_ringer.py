# -*- coding: utf-8 -*-
"""Тесты контроллера звонков: срабатывания, обрезка, Mute, перемены."""
import datetime as dt
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bellsplayer.audio.dummy_player import DummyPlayer
from bellsplayer.config import AppConfig
from bellsplayer.ringer import RingerController
from bellsplayer.schedule_model import Schedule, ScheduleEntry


# --------------------------------------------------------------- helpers
class Clock:
    """Управляемые часы для тестов."""

    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def make_controller(tmp_path, entries, *, start=None, durations=None,
                    fail_files=None, config_overrides=None):
    clock = Clock(start or datetime(2026, 11, 30, 7, 59, 0))  # пн, ISO 49
    music = tmp_path / "music"
    breaks = tmp_path / "music_breaks"
    music.mkdir(exist_ok=True)
    breaks.mkdir(exist_ok=True)
    for i in range(3):
        (music / ("bell%d.mp3" % i)).write_bytes(b"x")
    for i in range(5):
        (breaks / ("brk%d.mp3" % i)).write_bytes(b"x")
    cfg = AppConfig()
    cfg.music_dir = str(music)
    cfg.music_breaks_dir = str(breaks)
    for k, v in (config_overrides or {}).items():
        setattr(cfg, k, v)
    player = DummyPlayer(
        durations=durations or {}, fail_files=fail_files or set()
    )
    sched = Schedule(entries=entries)
    notifs = []
    r = RingerController(
        config=cfg, schedule=sched, player=player,
        now_fn=clock, notify=lambda t, m, error=False: notifs.append((t, m, error)),
        config_path=tmp_path / "config.json",
    )
    return r, player, clock, notifs


def poll_for(ringer, player, clock, seconds: float, step: float = 0.5):
    """Прогнать виртуальное время по шагам, вызывая poll()."""
    elapsed = 0.0
    while elapsed < seconds:
        clock.advance(step)
        ringer.poll()
        elapsed += step


# ------------------------------------------------------------- срабатывания
def test_bell_fires_at_exact_minute(tmp_path):
    # 2026-11-30 — понедельник ISO 49 -> Неделя 2
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, notifs = make_controller(tmp_path, entries,
                                               start=datetime(2026, 11, 30, 7, 59, 30))
    poll_for(r, player, clock, 60)  # доигрываем до 08:00:30
    assert any(e[0] == "play" for e in player.events)
    plays = [e for e in player.events if e[0] == "play"]
    assert plays[0][2] == 100  # громкость
    assert plays[0][3] is True  # fade_in


def test_week_filter_two_weekly(tmp_path):
    # Неделя 2 (ISO 49): строка Недели 1 НЕ срабатывает
    entries = [ScheduleEntry(week=1, day=1, time="08:00")]
    r, player, clock, notifs = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"schedule_mode": "two_weekly"},
    )
    poll_for(r, player, clock, 120)
    assert not any(e[0] == "play" for e in player.events)


def test_week_filter_weekly_ignores_week(tmp_path):
    # Недельный режим: строка Недели 1 срабатывает даже в ISO-неделю 49
    entries = [ScheduleEntry(week=1, day=1, time="08:00")]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
    )
    poll_for(r, player, clock, 60)
    assert any(e[0] == "play" for e in player.events)


def test_invert_parity(tmp_path):
    # Инвертированная чётность: ISO 49 -> Неделя 1
    entries = [ScheduleEntry(week=1, day=1, time="08:00")]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"schedule_mode": "two_weekly", "invert_parity": True},
    )
    poll_for(r, player, clock, 60)
    assert any(e[0] == "play" for e in player.events)


def test_no_catchup_of_missed_bells(tmp_path):
    # ПК был «выключен» в момент звонка: после включения звонок не догоняется
    entries = [ScheduleEntry(week=1, day=1, time="08:00")]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 9, 30, 0),
    )
    r.poll()
    assert not any(e[0] == "play" for e in player.events)


def test_deduplication_within_minute(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 59, 50))
    # Много poll внутри одной минуты — звонок один
    for _ in range(20):
        clock.advance(1)
        r.poll()
    plays = [e for e in player.events if e[0] == "play"]
    assert len(plays) == 1


def test_disabled_entry_does_not_fire(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00", enabled=False)]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 59, 30))
    poll_for(r, player, clock, 90)
    assert not any(e[0] == "play" for e in player.events)


def test_next_bell_lookup(tmp_path):
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00"),
        ScheduleEntry(week=2, day=1, time="09:00"),
        ScheduleEntry(week=2, day=2, time="08:00"),
    ]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 8, 30))
    nxt = r.next_bell()
    assert nxt is not None
    assert nxt[0] == datetime(2026, 11, 30, 9, 0)
    assert nxt[1].time == "09:00"


# ---------------------------------------------------------------- обрезка
def test_trim_before_next_bell(tmp_path):
    # Мелодия 5 минут (300 с), следующий звонок через 3 мин.
    # Дедлайн = след. звонок − 60 с => обрезка через ~120 с
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00"),
        ScheduleEntry(week=2, day=1, time="08:03"),
    ]
    durations = {}  # по умолчанию 300 с
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        durations=durations,
    )
    poll_for(r, player, clock, 60)  # до 08:00:30 — звонок играет
    assert player.is_playing()
    poll_for(r, player, clock, 70)  # до ~08:01:40 — ещё играет
    assert player.is_playing()
    poll_for(r, player, clock, 40)  # до ~08:02:20
    # дедлайн 08:02:00 уже прошёл — fade-out запущен
    stops = [e for e in player.events if e[0] == "stop" and e[2] == "fade-out"]
    assert stops, "должен быть stop с fade-out (обрезка)"


def test_play_to_end_when_no_next(tmp_path):
    # Один звонок, трек короткий — доигрывает полностью, «end»
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        durations=None,
    )
    # назначим всем файлам длительность 5 с
    for f in RingerController.scan_music_dir(Path(r.config.music_path())):
        player.durations[f] = 5.0
    poll_for(r, player, clock, 60)  # старт в 08:00, трек 5 с
    assert any(e[0] == "play" for e in player.events)
    # Трек закончился сам (не обрезка — следующего звонка нет)
    assert any(e[0] == "end" for e in player.events)
    assert not any(e[0] == "stop" for e in player.events)
    assert r.session is None


# ------------------------------------------------------------------- Mute
def test_mute_blocks_and_fades(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 59, 30))
    poll_for(r, player, clock, 60)
    assert player.is_playing()
    r.set_muted(True)
    # Плавное затухание ~2 с, затем остановка
    poll_for(r, player, clock, 10)
    assert not player.is_playing()
    assert any(e[0] == "stop" and e[2] == "fade-out" for e in player.events)


def test_mute_prevents_new_bells(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 0, 0))
    r.set_muted(True)
    poll_for(r, player, clock, 3700)  # через час с небольшим
    assert not any(e[0] == "play" for e in player.events)


def test_mute_auto_off_after_12h(tmp_path):
    entries = []
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 0, 0))
    r.set_muted(True)
    assert r.mute_until is not None
    poll_for(r, player, clock, 12 * 3600)
    assert r.muted is False


def test_mute_no_auto_off(tmp_path):
    entries = []
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 0, 0),
        config_overrides={"mute_no_auto_off": True},
    )
    r.set_muted(True)
    assert r.mute_until is None
    poll_for(r, player, clock, 13 * 3600)
    assert r.muted is True


def test_mute_restore_after_restart(tmp_path):
    import json

    entries = []
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 0, 0))
    r.set_muted(True)
    # «Перезапуск»: новый контроллер с конфигом, сохранённым старым
    cfg2, _ = AppConfig.load(
        r.config_path
    )
    clock2 = Clock(datetime(2026, 11, 30, 10, 0, 0))  # +3 часа
    r2 = RingerController(
        config=cfg2, schedule=Schedule(), player=DummyPlayer(),
        now_fn=clock2, config_path=r.config_path,
    )
    r2.restore_mute_state()
    assert r2.muted is True
    assert r2.mute_until is not None
    # Осталось ~9 часов
    remaining = (r2.mute_until - clock2()).total_seconds()
    assert 8.5 * 3600 < remaining < 9.5 * 3600


def test_mute_restore_expired_during_downtime(tmp_path):
    from bellsplayer.config import AppConfig

    entries = []
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 0, 0))
    r.set_muted(True)
    cfg2, _ = AppConfig.load(r.config_path)
    # через 13 часов: таймер истёк, пока программа не работала
    clock2 = Clock(datetime(2026, 11, 30, 20, 0, 0))
    r2 = RingerController(
        config=cfg2, schedule=Schedule(), player=DummyPlayer(),
        now_fn=clock2, config_path=r.config_path,
    )
    r2.restore_mute_state()
    assert r2.muted is False


# ------------------------------------------------------- музыкальные перемены
def test_musical_break_plays_multiple_tracks(tmp_path):
    # Перемена 08:00 (музыкальная), урок 08:10; треки по 60 с
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00", type="перемена", musical=True),
        ScheduleEntry(week=2, day=1, time="08:10"),
    ]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"musical_breaks_enabled": True},
    )
    for f in RingerController.scan_music_dir(
        Path(r.config.music_breaks_path())
    ):
        player.durations[f] = 60.0
    poll_for(r, player, clock, 60)  # 08:00:30 старт
    first = player.current_file()
    assert first is not None
    poll_for(r, player, clock, 90)  # 60+ с: первый трек закончился, второй играет
    plays = [e for e in player.events if e[0] == "play"]
    assert len(plays) >= 2, "должны играться несколько треков подряд"
    assert plays[0][1] != plays[1][1], "без повтора одного трека подряд"


def test_musical_break_trim_before_lesson(tmp_path):
    # Перемена 08:00, урок 08:05, порог 60 с: трек обрежется в 08:04:00
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00", type="перемена", musical=True),
        ScheduleEntry(week=2, day=1, time="08:05"),
    ]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"musical_breaks_enabled": True},
    )
    poll_for(r, player, clock, 60)  # старт
    assert player.is_playing()
    poll_for(r, player, clock, 4 * 60)  # до 08:04:30 — уже обрезано
    stops = [e for e in player.events if e[0] == "stop" and e[2] == "fade-out"]
    assert stops, "последний трек обрезается за 60 с до звонка"
    # Следующий трек ПЕРЕМЕНЫ не запускается (звонок на урок — не в счёт)
    break_plays = [
        e for e in player.events
        if e[0] == "play" and "music_breaks" in e[1]
    ]
    poll_for(r, player, clock, 60)  # до 08:05:30 — звонок на урок играет
    break_plays_after = [
        e for e in player.events
        if e[0] == "play" and "music_breaks" in e[1]
    ]
    assert len(break_plays_after) == len(break_plays)


def test_musical_break_disabled_setting(tmp_path):
    # Перемены включены в строке, но выключены в настройках -> обычный звонок
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00", type="перемена", musical=True),
        ScheduleEntry(week=2, day=1, time="08:30"),
    ]
    r, player, clock, _ = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"musical_breaks_enabled": False},
    )
    poll_for(r, player, clock, 60)
    assert r.session is not None and r.session.kind == "bell"


def test_musical_break_empty_folder_notification(tmp_path):
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00", type="перемена", musical=True),
    ]
    r, player, clock, notifs = make_controller(
        tmp_path, entries, start=datetime(2026, 11, 30, 7, 59, 30),
        config_overrides={"musical_breaks_enabled": True},
    )
    # Очистим папку перемен
    import shutil

    shutil.rmtree(r.config.music_breaks_path())
    poll_for(r, player, clock, 60)
    assert not player.is_playing()
    assert notifs, "должно быть уведомление о пустой папке"
    # Программа продолжает работать
    r.poll()


# ------------------------------------------------------------- ошибки файлов
def test_broken_mp3_skips_to_next(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 59, 30))
    music_dir = Path(r.config.music_path())
    all_files = sorted(str(p) for p in music_dir.glob("*.mp3"))
    player.fail_files = {all_files[0]}
    poll_for(r, player, clock, 60)
    plays = [e for e in player.events if e[0] == "play"]
    assert len(plays) == 1
    assert plays[0][1] != all_files[0]  # битый файл пропущен


def test_all_broken_notifies(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, notifs = make_controller(tmp_path, entries,
                                               start=datetime(2026, 11, 30, 7, 59, 30))
    music_dir = Path(r.config.music_path())
    player.fail_files = {str(p) for p in music_dir.glob("*.mp3")}
    poll_for(r, player, clock, 60)
    assert not player.is_playing()
    assert notifs, "должно быть уведомление об ошибке"


def test_empty_music_folder_notification(tmp_path):
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, notifs = make_controller(tmp_path, entries,
                                               start=datetime(2026, 11, 30, 7, 59, 30))
    import shutil

    shutil.rmtree(r.config.music_path())
    poll_for(r, player, clock, 60)
    assert not player.is_playing()
    assert notifs and any("Нет mp3" in n[1] for n in notifs)


def test_busy_player_skips_bell(tmp_path):
    # Если в момент звонка уже играет мелодия (ручное воспроизведение
    # без обрезки) — новый звонок пропускается
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 7, 59, 50))
    r.test_sound()  # ручной запуск: трек 300 с, дедлайна нет
    assert player.is_playing()
    poll_for(r, player, clock, 65)  # миновали 08:00
    plays = [e for e in player.events if e[0] == "play"]
    assert len(plays) == 1, "звонок 08:00 пропущен (трек ещё играет)"
    assert r.session is not None and r.session.kind == "manual"


# ----------------------------------------------------------- ручное звучание
def test_test_sound(tmp_path):
    entries = []
    r, player, clock, _ = make_controller(tmp_path, entries,
                                          start=datetime(2026, 11, 30, 12, 0, 0))
    r.test_sound()
    assert any(e[0] == "play" for e in player.events)
    assert r.session is not None and r.session.kind == "manual"
