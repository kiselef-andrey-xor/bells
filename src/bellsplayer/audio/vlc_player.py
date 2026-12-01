# -*- coding: utf-8 -*-
"""VLC-бэкенд воспроизведения mp3.

Особенности реализации:
- Поиск libvlc: сначала portable (vlc/ рядом с exe), затем системные
  установки Windows; в Linux системная библиотека подхватывается сама.
- Плеер не знает про Qt: fade in/out (~2 с) продвигается методом
  tick(), который приложение вызывает по таймеру каждые 50 мс.
- end_callback вызывается из потока VLC — приложение обязано само
  перенаправить вызов в GUI-поток (см. RingerController).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable, Optional

from .base import FADE_SECONDS, FADE_STEPS, AudioPlayer, PlaybackError

log = logging.getLogger(__name__)


def find_vlc_dir() -> Optional[str]:
    """Найти каталог VLC: portable рядом с программой -> системный."""
    from .. import paths

    base = paths.app_dir()

    def has_libvlc(d: Path) -> bool:
        return (d / "libvlc.dll").exists() or any(d.glob("libvlc.so*"))

    # portable: vlc/ рядом с exe / корнем проекта
    for cand in (base / "vlc", base / "VLC", base.parent / "vlc"):
        if cand.is_dir() and has_libvlc(cand):
            return str(cand)
    # системные установки Windows
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        pf = os.environ.get(env)
        if pf:
            cand = Path(pf) / "VideoLAN" / "VLC"
            if cand.is_dir() and has_libvlc(cand):
                return str(cand)
    return None


class VlcPlayer(AudioPlayer):
    """Плеер на python-vlc; громкость 0..100, fade — через tick()."""

    def __init__(self) -> None:
        # ВАЖНО: пути к portable-VLC настраиваются ДО import vlc —
        # python-vlc ищет libvlc.dll в момент импорта.
        vlc_dir = find_vlc_dir()
        if vlc_dir:
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(vlc_dir)
            os.environ["PATH"] = vlc_dir + os.pathsep + os.environ.get("PATH", "")
            plugins = Path(vlc_dir) / "plugins"
            if plugins.is_dir():
                os.environ["VLC_PLUGIN_PATH"] = str(plugins)
        import vlc  # python-vlc (импорт ПОСЛЕ настройки путей)

        self._vlc = vlc
        self._instance = vlc.Instance()
        if not self._instance:
            raise PlaybackError("Не удалось инициализировать VLC")
        try:
            # ВАЖНО: у vlc.Instance нет метода get_version (раньше писалось
            # «?» в лог); версия libvlc читается модульной функцией.
            ver = vlc.libvlc_get_version()
            if isinstance(ver, bytes):
                ver = ver.decode("utf-8", "replace")
        except Exception:
            ver = "?"
        log.info("VLC инициализирован: %s (из %s)", ver, vlc_dir or "системный")
        self._player = self._instance.media_player_new()
        self._vol = 100
        self._file: Optional[str] = None
        self._target_vol = 100
        # Состояние fade: (текущая громкость, шаг, цель, stop_after)
        self._fade_cur: Optional[float] = None
        self._fade_step = 0.0
        self._fade_to = 0
        self._fade_stop_after = False
        # «Фазовый долг» fade: дробные остатки шагов между тиками
        self._fade_debt = 0.0
        self.end_callback: Optional[Callable[[str], None]] = None
        self._end_notified = False

        em = self._player.event_manager()
        em.event_attach(
            vlc.EventType.MediaPlayerEndReached, self._on_vlc_end
        )

    # ------------------------------------------------------------- basics
    def position(self) -> Optional[float]:
        if self._file is None:
            return None
        ms = self._player.get_time()
        if ms < 0:
            return None
        return ms / 1000.0

    def is_playing(self) -> bool:
        try:
            return bool(self._player.is_playing())
        except Exception:
            return False

    def current_file(self) -> Optional[str]:
        return self._file

    def volume(self) -> int:
        return self._player.audio_get_volume()

    def set_volume(self, percent: int) -> None:
        v = max(0, min(100, int(percent)))
        self._vol = v
        if self._fade_cur is None:  # не вмешиваемся во время fade
            self._player.audio_set_volume(v)

    # --------------------------------------------------------------- play
    def play(self, path: str, volume: int = 100, fade_in: bool = True) -> None:
        if self.is_playing() or self._file is not None:
            raise PlaybackError("Плеер занят: текущий трек ещё играет")
        media = self._instance.media_new(path)
        media.parse()
        if media.get_duration() <= 0:
            raise PlaybackError(
                "Файл повреждён или не воспроизводится: %s" % Path(path).name
            )
        self._end_notified = False
        self._file = path
        self._player.set_media(media)
        self._target_vol = max(0, min(100, int(volume)))
        if fade_in and self._target_vol > 0:
            self._player.audio_set_volume(0)
            self._begin_fade(to=self._target_vol, stop_after=False)
        else:
            self._player.audio_set_volume(self._target_vol)
        self._player.play()
        log.info(
            "Воспроизведение: %s (громкость %d%%, fade_in=%s)",
            Path(path).name, self._target_vol, fade_in,
        )

    # --------------------------------------------------------------- stop
    def stop(self, fade_out: bool = True) -> None:
        if self._file is None:
            return
        if fade_out and self.is_playing():
            log.info("Затухание (fade-out 2 с): %s", Path(self._file).name)
            self._begin_fade(to=0, stop_after=True)
        else:
            self._hard_stop("остановлено сразу (без fade)")

    def shutdown(self) -> None:
        self._hard_stop("выход из программы")

    # --------------------------------------------------------------- fade
    def _begin_fade(self, to: int, stop_after: bool) -> None:
        fromv = self._player.audio_get_volume()
        if fromv < 0:
            fromv = 0
        self._fade_cur = float(fromv)
        self._fade_to = int(to)
        self._fade_stop_after = stop_after
        self._fade_step = (to - fromv) / float(max(1, FADE_STEPS))

    def _hard_stop(self, reason: str) -> None:
        try:
            self._player.stop()
        except Exception:
            log.exception("Ошибка при остановке VLC")
        if self._file:
            log.info("Остановлено (%s): %s", reason, Path(self._file).name)
        self._file = None
        self._fade_cur = None

    def tick(self, dt: float = 0.05) -> None:
        """Продвинуть fade. Вызывается таймером каждые ~50 мс.

        dt — время с прошлого тика, сек. Шаги fade считаются от
        накопленного «фазового долга»: при джиттере таймера (dt меньше
        шага) шаг не пропадает, а переносится на следующий тик —
        длительность fade остаётся реальных FADE_SECONDS, а не
        уезжает вперёд из-за округления.
        """
        if self._fade_cur is None:
            self._fade_debt = 0.0
            return
        # сколько шагов «положено» на прошедшее время
        self._fade_debt += dt / (FADE_SECONDS / FADE_STEPS)
        steps = int(self._fade_debt)
        if steps < 1:
            return  # таймер торопится — шаг отложен в долг
        self._fade_debt -= steps
        for _ in range(steps):
            self._fade_cur += self._fade_step
            done = (
                (self._fade_step >= 0 and self._fade_cur >= self._fade_to)
                or (self._fade_step < 0 and self._fade_cur <= self._fade_to)
                or self._fade_step == 0
            )
            v = int(round(self._fade_cur))
            v = max(0, min(100, v))
            try:
                self._player.audio_set_volume(v)
            except Exception:
                pass
            if done:
                self._fade_cur = None
                if self._fade_stop_after:
                    self._hard_stop("конец fade-out")
                else:
                    try:
                        self._player.audio_set_volume(self._target_vol)
                    except Exception:
                        pass
                return

    # ----------------------------------------------------------- VLC event
    def _on_vlc_end(self, event) -> None:
        # Приходит из потока VLC! Перенаправление в GUI — задача приложения.
        #
        # ВАЖНО: состояние чистим ДО вызова колбэка. Внутри cb ringer
        # запускает следующий трек (player.play(B)), и если _file ещё
        # указывает на закончившийся A — play() поднимет «Плеер занят»
        # и второй трек музыкальной перемены никогда не заиграет
        # (баг найден ревью кода; DummyPlayer маскировал его, очищая
        # _file до колбэка). Ранний выход при _end_notified закрывает
        # гонку «позднего» EndReached, пришедшего уже для нового трека.
        fname = self._file
        self._file = None
        self._fade_cur = None
        if fname is None or self._end_notified:
            return
        self._end_notified = True
        cb = self.end_callback
        if cb is None:
            return
        try:
            cb(fname)
        except Exception:
            log.exception("Ошибка в обработчике окончания трека")
