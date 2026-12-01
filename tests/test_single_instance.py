# -*- coding: utf-8 -*-
"""Тесты single-instance (файловый замок — Linux-режим)."""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bellsplayer.single_instance import SingleInstanceGuard


def test_first_instance_acquires():
    g = SingleInstanceGuard(enabled=True)
    assert g.acquire() is True
    try:
        assert g.enabled
    finally:
        g.release()


def test_second_instance_rejected():
    g1 = SingleInstanceGuard(enabled=True)
    assert g1.acquire() is True
    g2 = SingleInstanceGuard(enabled=True)
    assert g2.acquire() is False  # второй экземпляр не прошёл
    g1.release()


def test_disabled_guard_always_acquires():
    g1 = SingleInstanceGuard(enabled=True)
    assert g1.acquire() is True
    g2 = SingleInstanceGuard(enabled=False)  # «разрешить несколько»
    assert g2.acquire() is True
    g2.release()
    g1.release()


def test_release_allows_new_instance():
    g1 = SingleInstanceGuard(enabled=True)
    assert g1.acquire() is True
    g1.release()
    g2 = SingleInstanceGuard(enabled=True)
    assert g2.acquire() is True  # после выхода первого — можно снова
    g2.release()


def test_windows_already_exists_closes_handle(monkeypatch):
    """Регрессия бага сборки на Windows (шаг 4/6, pytest в одном процессе).

    CreateMutexW при ERROR_ALREADY_EXISTS возвращает ВАЛИДНЫЙ handle
    на чужой мьютекс. Если его не закрыть, именованный мьютекс живёт,
    пока живёт процесс-утечка: после release() первого экземпляра
    все последующие acquire() ложно получают «уже запущен»
    (падали test_disabled_guard_always_acquires и
    test_release_allows_new_instance).
    """
    import ctypes

    from bellsplayer import single_instance as si

    closed = []

    class FakeKernel32:
        def __init__(self):
            self._next_handle = 0x1234

        def CreateMutexW(self, sa, owner, name):
            self._last = self._next_handle
            return self._last

        def CloseHandle(self, handle):
            closed.append(handle)

    fake_k32 = FakeKernel32()

    # WinDLL на Linux не существует — подменяем на функцию-фабрику,
    # _acquire_windows зовёт ctypes.WinDLL("kernel32", use_last_error=True)
    monkeypatch.setattr(
        ctypes, "WinDLL",
        lambda name, use_last_error=False: fake_k32,
        raising=False,
    )
    monkeypatch.setattr(
        ctypes, "get_last_error", lambda: 183, raising=False,
    )  # ERROR_ALREADY_EXISTS
    monkeypatch.setattr(si, "_has_win", True)
    monkeypatch.setattr(
        SingleInstanceGuard, "_notify_existing_windows",
        lambda self: None,  # без реального PostMessageW
    )

    # Второй запуск: мьютекс «существует» — отказ, но handle закрыт
    g = SingleInstanceGuard(enabled=True)
    assert g.acquire() is False
    assert closed == [0x1234], (
        "handle от CreateMutexW при ALREADY_EXISTS обязан закрываться"
    )


# ------------------------------------------------------- маркер активации
def test_activate_marker_roundtrip():
    """request_activate -> poll_activate: маркер пишется и съедается."""
    from bellsplayer import single_instance as si

    si.poll_activate()  # очистка от чужих прогонов
    assert si.poll_activate() is False, "без маркера poll должен дать False"
    si.request_activate()
    assert si.poll_activate() is True, "свежий маркер должен съесться"
    assert si.poll_activate() is False, "маркер съедается ровно один раз"


def test_activate_marker_stale_ignored():
    """Протухший маркер (после перезагрузки) не активирует окно."""
    import os
    import time

    from bellsplayer import single_instance as si

    si.request_activate()
    # состариваем маркер на час назад
    old = time.time() - 3600
    os.utime(si.activate_marker_path(), (old, old))
    assert si.poll_activate() is False, "протухший маркер должен игнорироваться"


def test_notify_existing_writes_marker(monkeypatch):
    """_notify_existing_windows пишет маркер (не PostMessageW!)."""
    from bellsplayer import single_instance as si

    si.poll_activate()  # очистка
    g = SingleInstanceGuard(enabled=True)
    monkeypatch.setattr(si, "_has_win", True)
    g._notify_existing_windows()
    assert si.activate_marker_path().exists(), (
        "активация теперь через файл-маркер, а не PostMessageW/nativeEvent"
    )
    si.poll_activate()  # очистка
