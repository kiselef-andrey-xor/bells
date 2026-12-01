# -*- coding: utf-8 -*-
"""Тесты конфигурации и логирования."""
import logging

from bellsplayer.config import AppConfig
from bellsplayer.log_setup import setup_logging


def test_defaults():
    c = AppConfig()
    assert c.schedule_mode == "weekly"
    assert c.trim_before_next_sec == 60
    assert c.mute_auto_off_hours == 12.0
    assert c.musical_breaks_enabled is False


def test_load_missing_returns_defaults(tmp_path):
    c, warn = AppConfig.load(tmp_path / "none.json")
    assert warn is None
    assert c.schedule_mode == "weekly"


def test_load_broken(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("}{ broken", encoding="utf-8")
    c, warn = AppConfig.load(p)
    assert c.schedule_mode == "weekly"
    assert warn and "повреждён" in warn


def test_roundtrip(tmp_path):
    p = tmp_path / "config.json"
    c = AppConfig()
    c.schedule_mode = "two_weekly"
    c.trim_before_next_sec = 45
    c.muted = True
    c.mute_until_iso = "2026-11-30T20:00:00"
    c.music_dir = "D:/music"
    c.save(p)
    c2, warn = AppConfig.load(p)
    assert warn is None
    assert c2.schedule_mode == "two_weekly"
    assert c2.trim_before_next_sec == 45
    assert c2.muted is True
    assert c2.mute_until_iso == "2026-11-30T20:00:00"
    assert c2.music_dir == "D:/music"


def test_trim_clamped():
    c = AppConfig()
    c.__post_init__()
    c.trim_before_next_sec = 10
    c.__post_init__()
    assert c.trim_before_next_sec == 30
    c.trim_before_next_sec = 500
    c.__post_init__()
    assert c.trim_before_next_sec == 90


def test_unknown_fields_ignored(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"schedule_mode": "weekly", "hacker_field": 1}', encoding="utf-8")
    c, warn = AppConfig.load(p)
    assert warn is None
    assert not hasattr(c, "hacker_field")


# ---------------------------------------------------------------- логгер
def test_logging_writes_file(tmp_path, monkeypatch):
    from bellsplayer import paths

    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    # сброс хендлеров, чтобы файл записался в tmp
    root = logging.getLogger()
    handlers = list(root.handlers)
    for h in handlers:
        root.removeHandler(h)
    try:
        log_path = setup_logging()
        logging.getLogger("t").info("тестовая запись")
        for h in root.handlers:
            if hasattr(h, "flush"):
                h.flush()
        assert log_path.exists()
        content = log_path.read_text(encoding="utf-8")
        assert "тестовая запись" in content
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
        for h in handlers:
            root.addHandler(h)
