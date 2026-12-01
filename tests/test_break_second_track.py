# -*- coding: utf-8 -*-
"""Регрессия: конец трека НЕ должен блокировать следующий.

История бага (ревью кода): VlcPlayer._on_vlc_end обнулял _file в
finally ПОСЛЕ вызова end_callback. Внутри колбэка ringer запускает
следующий трек музыкальной перемены (player.play(B)), а play()
проверяет «if self.is_playing() or self._file is not None: Плеер
занят» — _file ещё указывал на закончившийся A. Итог: второй трек
перемены никогда не заиграет, сессия закрывается с уведомлением.

DummyPlayer этот баг маскировал (чистил _file ДО колбэка). Теперь у
него есть флаг clear_before_callback=False — «плохой» бэкенд, как
старый VlcPlayer. Проверяем оба варианта + порядок в исходнике
VlcPlayer (очистка до cb, без исполнения VLC).
"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ringer import Clock, poll_for  # noqa: E402

from bellsplayer.audio.dummy_player import DummyPlayer  # noqa: E402
from bellsplayer.config import AppConfig  # noqa: E402
from bellsplayer.ringer import RingerController  # noqa: E402
from bellsplayer.schedule_model import Schedule, ScheduleEntry  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "src"


def _make(tmp_path, player, start=None):
    clock = Clock(start or datetime(2026, 11, 30, 7, 59, 30))
    music = tmp_path / "music"
    music.mkdir(exist_ok=True)
    (music / "bell0.mp3").write_bytes(b"x")
    breaks = tmp_path / "music_breaks"
    breaks.mkdir(exist_ok=True)
    for i in range(3):
        (breaks / ("b%d.mp3" % i)).write_bytes(b"x")
    cfg = AppConfig()
    cfg.music_dir = str(music)
    cfg.music_breaks_dir = str(breaks)
    cfg.musical_breaks_enabled = True
    r = RingerController(
        config=cfg,
        schedule=Schedule(entries=[
            ScheduleEntry(week=2, day=1, time="08:00", type="перемена",
                          musical=True),
            ScheduleEntry(week=2, day=1, time="08:10"),
        ]),
        player=player,
        now_fn=clock,
        config_path=tmp_path / "config.json",
    )
    return r, clock


# (clear_before_callback, должен заиграть второй трек)
# True  — поведение чиненого VlcPlayer: состояние чистится до колбэка
# False — «плохой» бэкенд (как СТАРЫЙ VlcPlayer): негативный контроль,
#         второй трек получить нельзя — тест обязан это показать
_CASES = [(True, True), (False, False)]


@pytest.mark.parametrize("clear_before_callback, second_expected", _CASES)
def test_second_break_track_after_natural_end(
    tmp_path, clear_before_callback, second_expected
):
    """После естественного конца первого трека перемены поведение
    зависит от порядка очистки состояния бэкенда — и фиксация бага
    (очистка ДО колбэка) должна давать второй трек."""
    player = DummyPlayer(
        durations={},
        clear_before_callback=clear_before_callback,
    )
    r, clock = _make(tmp_path, player)
    for f in RingerController.scan_music_dir(Path(r.config.music_breaks_path())):
        player.durations[f] = 60.0
    poll_for(r, player, clock, 60)  # старт в 08:00:30
    first = player.current_file()
    assert first is not None, "первый трек перемены должен заиграть"
    poll_for(r, player, clock, 90)  # 60 с: трек закончился сам
    plays = [e for e in player.events if e[0] == "play"]
    if second_expected:
        assert len(plays) >= 2, (
            "после конца первого трека должен заиграть второй "
            "(clear_before_callback=%s): события %r"
            % (clear_before_callback, player.events)
        )
        assert plays[0][1] != plays[1][1], "треки не должны повторяться подряд"
    else:
        # негативный контроль: «плохой» порядок воспроизводит баг
        assert len(plays) == 1, (
            "негативный контроль сломался: «плохой» бэкенд неожиданно "
            "смог запустить второй трек"
        )


def test_vlc_player_clears_state_before_callback():
    """Исходник VlcPlayer._on_vlc_end: очистка _file/_fade_cur стоит
    ДО вызова end_callback (именно это чинит «Плеер занят»)."""
    text = (SRC / "bellsplayer" / "audio" / "vlc_player.py").read_text(
        encoding="utf-8"
    )
    start = text.index("def _on_vlc_end")
    nxt = text.find("\n    def ", start + 1)
    end = nxt if nxt != -1 else len(text)  # метод может быть последним
    body = text[start:end]
    clear_pos = body.index("self._file = None")
    cb_pos = body.index("cb(fname)")
    assert clear_pos < cb_pos, (
        "в _on_vlc_end состояние должно чиститься ДО cb(fname), иначе "
        "play() следующего трека получает «Плеер занят»"
    )
