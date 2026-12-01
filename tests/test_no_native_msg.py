# -*- coding: utf-8 -*-
"""Регрессия: НИКАКОЙ ctypes-работы с нативными сообщениями Windows.

История: MainWindow.nativeEvent когда-то читал ctypes.wintypes.MSG.
from_address(int(message)) для каждого системного сообщения —
небезопасный по определению код в горячем пути каждого события.
В ходе поиска access violation при показе окна он был убран
(замена: файл-маркер + QTimer). Позже нашлась корневая причина
крашей — сломанные PyQt6-колёса до 6.12.1 на Python 3.14+
(tests/test_pyqt_wheel.py) — но правило остаётся: НЕ перехватывать
и не парсить нативные сообщения Windows. Тест парсит исходники.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def _code_lines(text: str):
    """Строки без докстрингов/комментариев."""
    out = []
    in_str = False
    triple = None
    for line in text.splitlines():
        s = line.strip()
        if not in_str and (s.startswith('"""') or s.startswith("'''")):
            triple = s[:3]
            if not (len(s) > 3 and s.endswith(triple)):
                in_str = True
            continue
        if in_str:
            if triple in s:
                in_str = False
            continue
        if s.startswith("#"):
            continue
        out.append(line)
    return out


def test_no_native_message_parsing():
    """Нигде в src/ нет чтения нативных сообщений/адресов.

    Исключение — сам def nativeEvent: метод-документация в
    MainWindow разрешён (без логики, только super — что отдельно
    проверяет test_native_event_not_overridden).
    """
    forbidden = [
        re.compile(r"MSG\s*\.\s*from_address"),
        re.compile(r"from_address\s*\("),
        re.compile(r"PostMessageW"),
        re.compile(r"SendMessageW"),
        re.compile(r"HWND_BROADCAST"),
    ]
    offenders = []
    for py in SRC.rglob("*.py"):
        rel = py.relative_to(SRC).as_posix()
        for line in _code_lines(py.read_text(encoding="utf-8")):
            t = line.strip()
            if t.startswith("def nativeEvent"):
                continue  # сигнатура метода-документации
            for rx in forbidden:
                if rx.search(t):
                    offenders.append("%s: %s" % (rel, t))
    assert not offenders, (
        "Нативные сообщения Windows нельзя парсить/перехватывать — это "
        "была причина access violation в win.show() на обеих машинах "
        "пользователей:\n" + "\n".join(offenders)
    )


def test_native_event_not_overridden():
    """MainWindow не переопределяет nativeEvent с логикой (только docstring
    и вызов super — оставлен как документация, чтобы не вернули)."""
    mw = (SRC / "bellsplayer" / "ui" / "main_window.py").read_text(
        encoding="utf-8"
    )
    m = re.search(r"def nativeEvent\(self.*?\n(.*?)\n    def ", mw, re.S)
    assert m, "метод-документация nativeEvent должен существовать"
    body = m.group(1)
    code = [l.strip() for l in body.splitlines()
            if l.strip() and not l.strip().startswith("#")]
    # единственная содержательная строка — return super().nativeEvent(...)
    returns = [l for l in code if l.startswith("return")]
    assert returns and all(
        "super().nativeEvent" in r for r in returns
    ), "nativeEvent может только звать super — без своей логики"


def test_activate_polling_exists():
    """MainWindow опрашивает маркер активации QTimer'ом."""
    mw = (SRC / "bellsplayer" / "ui" / "main_window.py").read_text(
        encoding="utf-8"
    )
    assert "_start_activate_polling" in mw, "нужен метод опроса маркера"
    assert "poll_activate" in mw, "опрос должен звать poll_activate"


def test_main_has_show_crash_ladder():
    """main.py содержит crash-лесенку показа окна (старт в трее после
    падения на show)."""
    main_src = (SRC / "main.py").read_text(encoding="utf-8")
    assert ".show-attempted" in main_src
    assert "prev_show_crashed" in main_src
    # при штатном выходе маркер снимается — лесенка не застревает
    assert "show_marker.unlink" in main_src
