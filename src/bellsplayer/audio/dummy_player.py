# -*- coding: utf-8 -*-
"""Фиктивный плеер для автотестов: записывает события, не воспроизводит звук."""
from __future__ import annotations

import time
from typing import Callable, List, Optional

from .base import FADE_SECONDS, AudioPlayer, PlaybackError


class DummyPlayer(AudioPlayer):
    """Эмулирует плеер по «виртуальным часам».

    Время движется только через tick(). События записываются в .events
    для проверок в тестах:
      ("play", file, volume, fade_in)
      ("stop", file, reason)
      ("end", file)          — естественное окончание трека
      ("volume", value)
    """

    def __init__(self, durations: Optional[dict] = None,
                 fail_files: Optional[set] = None,
                 clear_before_callback: bool = True) -> None:
        # файл -> длительность, сек (по умолчанию 300)
        self.durations = dict(durations or {})
        self.fail_files = set(fail_files or ())  # «битые» файлы
        # Порядок окончания трека: чистить _file ДО end_callback (как
        # чиненый VlcPlayer) или ПОСЛЕ (как «плохой» бэкенд, из-за
        # которого второй трек музыкальной перемены получал
        # «Плеер занят»). По умолчанию — правильный порядок.
        self.clear_before_callback = clear_before_callback
        self.events: List[tuple] = []
        self._clock = 0.0
        self._file: Optional[str] = None
        self._started_at: Optional[float] = None
        self._vol = 100
        self._target_vol = 100
        self._fade_remaining = 0.0
        self._fade_stop_after = False
        self._playing = False
        self.end_callback: Optional[Callable[[str], None]] = None
        self._ended_fired = False

    # ------------------------------------------------------------- virtual
    def virtual_time(self) -> float:
        return self._clock

    def tick(self, dt: float = 0.05) -> None:
        """Сдвинуть виртуальные часы; продвинуть fade и конец трека."""
        self._clock += dt
        if self._fade_remaining > 0:
            self._fade_remaining -= dt
            if self._fade_remaining <= 0:
                self._vol = self._target_vol
                self.events.append(("volume", self._vol))
                if self._fade_stop_after:
                    f = self._file
                    self._playing = False
                    self._file = None
                    self.events.append(("stop", f, "fade-out"))
                    self._fade_stop_after = False
        if self._playing and self._file is not None:
            dur = self.durations.get(self._file, 300.0)
            played = self._clock - self._started_at
            if played >= dur and not self._ended_fired:
                self._ended_fired = True
                f = self._file
                self._playing = False
                if self.clear_before_callback:
                    self._file = None
                self.events.append(("end", f))
                if self.end_callback is not None:
                    self.end_callback(f)
                if not self.clear_before_callback:
                    # «плохой» бэкенд: чистил состояние только ПОСЛЕ колбэка
                    self._file = None

    # ------------------------------------------------------------- basics
    def position(self) -> Optional[float]:
        if self._file is None or not self._playing:
            return None
        return self._clock - (self._started_at or self._clock)

    def is_playing(self) -> bool:
        return self._playing

    def current_file(self) -> Optional[str]:
        return self._file

    def volume(self) -> int:
        return self._vol

    def set_volume(self, percent: int) -> None:
        self._vol = max(0, min(100, int(percent)))
        self.events.append(("volume", self._vol))

    # --------------------------------------------------------------- play
    def play(self, path: str, volume: int = 100, fade_in: bool = True) -> None:
        if self._playing or self._file is not None:
            raise PlaybackError("Плеер занят: текущий трек ещё играет")
        if path in self.fail_files:
            raise PlaybackError(
                "Файл повреждён или не воспроизводится: %s" % path
            )
        self._file = path
        self._target_vol = max(0, min(100, int(volume)))
        self._started_at = self._clock
        self._playing = True
        self._ended_fired = False
        if fade_in and self._target_vol > 0:
            self._vol = 0
            self._fade_remaining = FADE_SECONDS
        else:
            self._vol = self._target_vol
        self.events.append(("play", path, self._target_vol, fade_in))

    # --------------------------------------------------------------- stop
    def stop(self, fade_out: bool = True) -> None:
        if self._file is None:
            return
        if fade_out and self._playing:
            self._fade_remaining = FADE_SECONDS
            self._fade_stop_after = True
            self._target_vol = 0
        else:
            f = self._file
            self._playing = False
            self._file = None
            self.events.append(("stop", f, "сразу"))

    def shutdown(self) -> None:
        if self._file is not None:
            f = self._file
            self._playing = False
            self._file = None
            self.events.append(("stop", f, "shutdown"))
