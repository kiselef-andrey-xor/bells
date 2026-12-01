# -*- coding: utf-8 -*-
"""Запасной плеер: когда VLC недоступен.

Программа остаётся работоспособной (расписание, настройки, трей),
но любая попытка воспроизведения даёт понятную ошибку — уведомление
в трее и запись в лог, без «тихих» отказов.
"""
from __future__ import annotations

from typing import Callable, Optional

from .base import AudioPlayer, PlaybackError


class FallbackPlayer(AudioPlayer):
    def __init__(self, reason: str = "") -> None:
        self.reason = reason or "VLC недоступен"
        self.end_callback: Optional[Callable[[str], None]] = None

    def _fail(self) -> None:
        raise PlaybackError(
            "Звук недоступен: медиаплеер VLC не инициализирован. "
            "Проверьте папку vlc/ рядом с программой."
        )

    def position(self) -> Optional[float]:
        return None

    def is_playing(self) -> bool:
        return False

    def current_file(self) -> Optional[str]:
        return None

    def volume(self) -> int:
        return 0

    def set_volume(self, percent: int) -> None:
        pass

    def play(self, path: str, volume: int = 100, fade_in: bool = True) -> None:
        self._fail()

    def stop(self, fade_out: bool = True) -> None:
        pass

    def shutdown(self) -> None:
        pass
