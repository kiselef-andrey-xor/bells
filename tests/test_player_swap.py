# -*- coding: utf-8 -*-
"""Тесты отложенной инициализации плеера (main.py, ringer.set_player).

Сценарий: контроллер стартует с запасным плеером (FallbackPlayer),
VLC поднимается позже и подменяется «на лету». Проверяем, что:
- звонки не теряются при замене (запасной -> настоящий);
- сессия не «зависает» на старом плеере;
- окно перепривязывает end_callback нового плеера (attach_player).
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

# утилиты из соседнего тест-модуля (Clock, poll_for)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ringer import Clock, poll_for  # noqa: E402

from bellsplayer.audio.dummy_player import DummyPlayer
from bellsplayer.config import AppConfig
from bellsplayer.ringer import RingerController
from bellsplayer.schedule_model import Schedule, ScheduleEntry


def _make(tmp_path, entries, *, start=None):
    clock = Clock(start or datetime(2026, 11, 30, 7, 59, 0))
    music = tmp_path / "music"
    music.mkdir(exist_ok=True)
    (music / "bell0.mp3").write_bytes(b"x")
    cfg = AppConfig()
    cfg.music_dir = str(music)
    cfg.music_breaks_dir = str(tmp_path / "music_breaks")
    fallback = DummyPlayer()  # играет роль FallbackPlayer (тот же интерфейс)
    r = RingerController(
        config=cfg, schedule=Schedule(entries=entries), player=fallback,
        now_fn=clock, config_path=tmp_path / "config.json",
    )
    return r, fallback, clock


def test_set_player_swaps_backend(tmp_path):
    """После замены плеера звонок играет уже на новом бэкенде."""
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, fallback, clock = _make(tmp_path, entries)
    real = DummyPlayer(durations={"*": 300})
    r.set_player(real)
    assert r.player is real
    # звонок в 08:00 — уже на новом плеере
    poll_for(r, real, clock, 60)
    plays = [e for e in real.events if e[0] == "play"]
    assert plays, "звонок не сыграл на новом плеере"
    assert not any(e[0] == "play" for e in fallback.events)


def test_set_player_stops_old(tmp_path):
    """Играющий трек старого плеера останавливается при замене."""
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, old, clock = _make(tmp_path, entries)
    poll_for(r, old, clock, 60)  # звонок заиграл на старом
    assert old.is_playing()
    new = DummyPlayer()
    r.set_player(new)
    assert not old.is_playing(), "старый плеер должен быть остановлен"
    assert r.player is new


def test_bell_fires_on_fallback_then_swap(tmp_path):
    """Звонок на запасном плеере (VLC ещё не готов) не ломает контроллер:
    после замены следующий звонок играет на новом плеере."""
    entries = [
        ScheduleEntry(week=2, day=1, time="08:00"),
        ScheduleEntry(week=2, day=1, time="09:00"),
    ]
    r, fallback, clock = _make(tmp_path, entries)
    poll_for(r, fallback, clock, 60)  # 08:00 сыграло на запасном
    assert any(e[0] == "play" for e in fallback.events)
    real = DummyPlayer()
    r.set_player(real)
    poll_for(r, real, clock, 3600)  # доигрываем до 09:00
    plays = [e for e in real.events if e[0] == "play"]
    assert plays, "звонок 09:00 не сыграл после замены плеера"


def test_end_callback_of_new_player_reaches_ringer(tmp_path):
    """end_callback нового плеера подключён к on_track_end: конец трека
    на новом плеере закрывает сессию звонка."""
    entries = [ScheduleEntry(week=2, day=1, time="08:00")]
    r, fallback, clock = _make(tmp_path, entries)
    real = DummyPlayer(durations={})
    r.set_player(real)
    poll_for(r, real, clock, 60)
    assert real.current_file() is not None, "звонок должен играть на новом плеере"
    assert r.session is not None
    # трек (300 с по умолчанию) заканчивается сам — конец должен дойти
    # до on_track_end и закрыть сессию
    poll_for(r, real, clock, 360)
    assert real.current_file() is None, "трек должен закончиться"
    assert r.session is None, "сессия должна закрыться после конца трека"
