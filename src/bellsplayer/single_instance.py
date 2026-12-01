# -*- coding: utf-8 -*-
"""Однократный запуск (single-instance).

Windows: именованный мьютекс + ФАЙЛОВЫЙ маркер активации.
Linux (тесты): файловый замок + тот же маркер.

История редизайна: активация первого экземпляра раньше шла через
PostMessageW(HWND_BROADCAST) и перехват nativeEvent в MainWindow.
Этот механизм был заменён на файл-маркер в ходе поиска причины
access violation при показе окна (итог поиска: колёса PyQt6 до
6.12.1, собранные против заголовков Python < 3.12, ломают
интерпретатор на Python 3.14+ — см. tests/test_pyqt_wheel.py).
Нативные сообщения не трогаем и после: механизм маркера проще,
полностью портабелен и тестируем в Linux.
"""
from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path

log = logging.getLogger(__name__)

MUTEX_NAME = "BellsPlayer_SingleInstance"
ACTIVATE_MSG = "BellsPlayer::Activate"

# --------------------------------------------------------------- Windows
try:
    import ctypes
    from ctypes import wintypes

    _has_win = os.name == "nt"
except ImportError:  # не Windows
    _has_win = False


def activate_marker_path() -> Path:
    """Путь файла-маркера «подними окно первого экземпляра»."""
    return Path(tempfile.gettempdir()) / "bellsplayer.activate"


def request_activate() -> None:
    """Попросить первый экземпляр поднять окно (запись маркера).

    Безопасно при любом исходе: маркер — просто файл в TEMP.
    """
    try:
        p = activate_marker_path()
        p.write_text(str(time.time()), encoding="ascii")
    except OSError as exc:
        log.warning("Не удалось записать маркер активации: %s", exc)


def poll_activate() -> bool:
    """True, если другой экземпляр просил активации (съедает маркер)."""
    try:
        p = activate_marker_path()
        if not p.exists():
            return False
        age = time.time() - p.stat().st_mtime
        p.unlink(missing_ok=True)
        # протухший маркер (например, после перезагрузки) игнорируем
        return age < 30.0
    except OSError:
        return False


class SingleInstanceGuard:
    """Мьютекс/лок. Держится всё время работы программы."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._mutex = None      # Windows: handle мьютекса
        self._lock_file = None  # Linux/тесты: файловый замок
        self._first = True

    def acquire(self) -> bool:
        """True, если мы первый экземпляр (или guard выключен)."""
        if not self.enabled:
            return True
        if _has_win:
            return self._acquire_windows()
        return self._acquire_file()

    def _acquire_windows(self) -> bool:
        import ctypes

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        # use_last_error=True — единственно надёжный способ прочитать
        # GetLastError: промежуточные вызовы ctypes могут затереть код.
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        sa = SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
        sa.bInheritHandle = 0
        ERROR_ALREADY_EXISTS = 183
        handle = k32.CreateMutexW(sa, False, MUTEX_NAME)
        if not handle:
            log.warning("CreateMutex не удалось — продолжаем без проверки")
            return True
        err = ctypes.get_last_error()
        if err == ERROR_ALREADY_EXISTS:
            # ВАЖНО (баг сборки на Windows): CreateMutexW и при
            # ERROR_ALREADY_EXISTS возвращает ВАЛИДНЫЙ handle на существующий
            # мьютекс. Если его не закрыть, утёкший handle удерживает
            # именованный мьютекс до конца процесса — и все последующие
            # acquire() ложно получают «уже запущен» (падали тесты 3 и 4
            # в одном процессе pytest: second_rejected утекал handle,
            # после release() мьютекс не умирал).
            try:
                log.info("Обнаружен уже запущенный экземпляр — активирую его")
                self._notify_existing_windows()
            finally:
                k32.CloseHandle(handle)
            return False
        self._mutex = handle
        return True

    def _notify_existing_windows(self) -> None:
        """Сообщить первому экземпляру, что его просят показать окно.

        БЕЗ PostMessageW/nativeEvent (см. историю в докстринге модуля):
        просто маркер-файл, который первый экземпляр опрашивает
        по таймеру. Не трогаем нативные сообщения Windows вовсе.
        """
        request_activate()

    def _acquire_file(self) -> bool:
        import fcntl

        p = Path(tempfile.gettempdir()) / "bellsplayer.lock"
        self._lock_file = open(p, "w")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log.info("Обнаружен уже запущенный экземпляр (файл-замок занят)")
            return False
        self._lock_file.write(str(os.getpid()))
        self._lock_file.flush()
        return True

    def release(self) -> None:
        try:
            if self._mutex is not None:
                import ctypes

                # Мьютекс создаётся с bInitialOwner=False и мы никогда не
                # ждём владения (WaitForSingleObject), поэтому ReleaseMutex
                # здесь не нужен (и вернул бы ERROR_NOT_OWNER). Достаточно
                # закрыть handle — счёт ссылок именованного объекта упадёт
                # до нуля и мьютекс будет уничтожен ядром.
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CloseHandle(self._mutex)
                self._mutex = None
            if self._lock_file is not None:
                import fcntl

                fcntl.flock(self._lock_file, fcntl.LOCK_UN)
                self._lock_file.close()
                self._lock_file = None
        except Exception:
            log.exception("Ошибка при освобождении single-instance замка")
