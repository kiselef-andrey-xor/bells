# -*- coding: utf-8 -*-
"""Регрессионный тест: НИЧТО не импортирует vlc до показа окна.

История бага: _log_environment в main.py делал import vlc, чтобы
напечатать версию libvlc в лог окружения. Но python-vlc грузит
libvlc.dll через ctypes УЖЕ В МОМЕНТ ИМПОРТА — из-за этого libvlc
оказывалась в процессе до создания окна Qt, и access violation
в win.show() воспроизводился даже с флагом --no-vlc (флаг управлял
только VlcPlayer, а не логгером). Логи с машины пользователя это
доказали: libvlc 3.0.24 в строке окружения у запусков с --no-vlc.

Тест парсит исходники: import vlc допустим только внутри
vlc_player.py (VlcPlayer.__init__, вызывается после показа окна)
и в тестах. Проверять исполнением дорого и хрупко.
"""
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"

# Где import vlc разрешён (файл -> допустимо, комментарии не в счёт)
ALLOWED = {
    # сам плеер: импорт внутри __init__, вызывается отложенно
    "bellsplayer/audio/vlc_player.py",
}


def _code_lines(text: str):
    """Строки без докстрингов/комментариев (грубая, но достаточная
    очистка для поиска 'import vlc')."""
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


def test_no_vlc_import_before_window():
    """import vlc встречается только в vlc_player.py (отложенный путь)."""
    offenders = []
    for py in SRC.rglob("*.py"):
        rel = py.relative_to(SRC).as_posix()
        if rel in ALLOWED:
            continue
        for line in _code_lines(py.read_text(encoding="utf-8")):
            t = line.strip()
            if t == "import vlc" or t.startswith("import vlc ") or \
               t.startswith("from vlc ") or t.startswith("from vlc."):
                offenders.append("%s: %s" % (rel, t))
    assert not offenders, (
        "import vlc вне vlc_player.py грузит libvlc.dll в момент "
        "импорта — до создания окна Qt (причина AV в win.show()):\n"
        + "\n".join(offenders)
    )


def test_main_env_log_has_no_vlc():
    """_log_environment не содержит оператора import vlc (даже try-import)."""
    main_src = (SRC / "main.py").read_text(encoding="utf-8")
    # вырезаем функцию целиком
    start = main_src.index("def _log_environment")
    end = main_src.index("\ndef ", start + 1)
    body = main_src[start:end]
    # только реальные операторы, без докстрингов/комментариев
    for line in _code_lines(body):
        t = line.strip()
        assert not (t == "import vlc" or t.startswith("import vlc ") or
                    t.startswith("from vlc ") or t.startswith("from vlc.")), (
            "_log_environment не должен импортировать vlc: python-vlc "
            "грузит libvlc.dll в момент импорта — строка: %r" % t
        )


def test_vlc_player_imports_inside_init():
    """В vlc_player.py import vlc — только внутри методов (отложенный
    вызов), не на верхнем уровне модуля."""
    text = (SRC / "bellsplayer" / "audio" / "vlc_player.py").read_text(
        encoding="utf-8"
    )
    top_level = []
    for line in _code_lines(text):
        stripped = line.strip()
        indented = line.startswith((" ", "\t"))
        if not indented:
            if stripped == "import vlc" or stripped.startswith("import vlc "):
                top_level.append(stripped)
    assert not top_level, (
        "import vlc на верхнем уровне vlc_player.py грузит libvlc при "
        "импорте модуля: %r" % top_level
    )
