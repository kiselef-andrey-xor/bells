# -*- coding: utf-8 -*-
"""Абстрактный аудио-плеер: интерфейс, который использует приложение.

Реализации:
- VlcPlayer — рабочий бэкенд на python-vlc (portable-VLC приоритет);
- DummyPlayer — для автотестов без звука (записывает события).
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Callable, Optional

log = logging.getLogger(__name__)

# Длительность fade in/out, сек (ТЗ: фиксированные 2 с)
FADE_SECONDS = 2.0
# Шаг изменения громкости при fade (частота тиков ~50 мс)
FADE_STEPS = 40


class PlaybackError(Exception):
    """Ошибка воспроизведения (нет файлов, битый mp3 и т.п.)."""


class AudioPlayer(ABC):
    """Интерфейс плеера. Громкость 0..100 (проценты)."""

    # Позиция в секундах или None, если не играет
    @abstractmethod
    def position(self) -> Optional[float]:
        ...

    @abstractmethod
    def is_playing(self) -> bool:
        ...

    @abstractmethod
    def current_file(self) -> Optional[str]:
        ...

    @abstractmethod
    def volume(self) -> int:
        ...

    @abstractmethod
    def set_volume(self, percent: int) -> None:
        ...

    @abstractmethod
    def play(self, path: str, volume: int = 100, fade_in: bool = True) -> None:
        """Запустить файл. Fade-in ~2 с, если fade_in=True (и volume>0)."""

    @abstractmethod
    def stop(self, fade_out: bool = True) -> None:
        """Остановить воспроизведение. Fade-out ~2 с, если fade_out=True."""

    @abstractmethod
    def shutdown(self) -> None:
        """Полная остановка (при выходе из программы) — без fade, сразу."""

    # Уведомление о естественном окончании трека (для музыкальных перемен)
    end_callback: Optional[Callable[[str], None]] = None
