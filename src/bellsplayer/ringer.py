# -*- coding: utf-8 -*-
"""Контроллер звонков: сердце BellsPlayer.

Связывает расписание, настройки и плеер. Не зависит от Qt —
управляется методом poll(), который приложение вызывает по таймеру
(~50 мс), что позволяет полностью тестировать логику без GUI.

Обязанности:
- срабатывание звонков по минуте (дедупликация, недогон пропущенных);
- обрезка трека за N секунд до следующего звонка (fade-out);
- музыкальные перемены: несколько треков до конца перемены;
- режим Mute с автоснятием через настраиваемое число часов;
- подбор случайного mp3, обработка пустой папки и битых файлов.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .config import AppConfig
from .schedule_model import Schedule, ScheduleEntry, TYPE_BREAK
from .week_parity import week_number

log = logging.getLogger(__name__)

# Минимальная длительность звучания звонка при плотном расписании, сек
MIN_BELL_SECONDS = 4.0
# Минимальный остаток времени для старта следующего трека перемены, сек
MIN_BREAK_TRACK_SECONDS = 10.0
# Сколько дней вперёд искать следующий звонок (2 недели + запас)
LOOKAHEAD_DAYS = 16


@dataclass
class PlaybackSession:
    kind: str                       # "bell" | "break" | "manual"
    entry: Optional[ScheduleEntry]  # строка расписания (для manual — None)
    deadline: Optional[datetime]    # когда обрезать (следующий звонок − N с)
    started_at: datetime
    last_file: Optional[str] = None
    stop_pending: bool = False      # остановка инициирована (fade идёт)


class RingerController:
    def __init__(
        self,
        config: AppConfig,
        schedule: Schedule,
        player,
        now_fn: Callable[[], datetime] = datetime.now,
        notify: Optional[Callable[[str, str, bool], None]] = None,
        on_state_changed: Optional[Callable[[], None]] = None,
        config_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.schedule = schedule
        self.player = player
        self.now_fn = now_fn
        self.notify = notify or (lambda title, msg, error: None)
        self.on_state_changed = on_state_changed or (lambda: None)
        self.config_path = config_path

        self.session: Optional[PlaybackSession] = None
        self.pending_manual = False
        self.muted = False
        self.mute_until: Optional[datetime] = None

        # Естественное окончание трека -> on_track_end (перенос в GUI-поток
        # делает обёртка, установленная приложением; в тестах — прямой вызов)
        player.end_callback = self._player_end_safe

        # Дедупликация срабатываний: дата -> множество ключей строк
        self._fired_day: Optional[datetime.date] = None
        self._fired_keys: set = set()
        self._last_poll: Optional[datetime] = None

    def _player_end_safe(self, file: str) -> None:
        """Обёртка end_callback: не даём исключению из VLC-потока уйти вон."""
        try:
            self.on_track_end(file)
        except Exception:
            log.exception("Ошибка при обработке окончания трека")

    # ======================================================= смена плеера
    def set_player(self, player) -> None:
        """Подменить плеер «на лету» (запасной -> настоящий VLC).

        Вызывается после отложенной инициализации VLC: контроллер и окно
        уже работают с запасным плеером без звука, и как только libvlc
        готова — переключаемся без перезапуска программы. Играющий
        (гипотетический) трек старого плеера останавливаем сразу.
        """
        try:
            if self.player.is_playing():
                self.player.stop(fade_out=False)
        except Exception:
            log.exception("Ошибка остановки старого плеера при замене")
        self.player = player
        player.end_callback = self._player_end_safe
        log.info(
            "Плеер заменён на %s", type(player).__name__,
        )

    # ================================================================ poll
    def poll(self) -> None:
        """Основной такт (вызывается из GUI каждые ~50 мс)."""
        now = self.now_fn()
        if self._last_poll is not None:
            dt = (now - self._last_poll).total_seconds()
        else:
            dt = 0.05
        self._last_poll = now
        dt = max(0.0, min(1.0, dt))

        try:
            self._tick_player(dt)
            self._check_auto_unmute(now)
            self._check_deadline(now)
            self._check_manual_pending()
            self._check_fire(now)
        except Exception:
            log.exception("Ошибка в такте планировщика")

    def _tick_player(self, dt: float) -> None:
        tick = getattr(self.player, "tick", None)
        if tick is not None:
            tick(dt)

    # ================================================================ mute
    def set_muted(self, value: bool, auto: bool = False) -> None:
        now = self.now_fn()
        if value == self.muted:
            return
        self.muted = value
        if value:
            if not self.config.mute_no_auto_off:
                self.mute_until = now + timedelta(
                    hours=self.config.mute_auto_off_hours
                )
            else:
                self.mute_until = None
            if self.player.is_playing():
                log.info("Mute включён: останавливаю воспроизведение с затуханием")
                self.player.stop(fade_out=True)
            if self.session:
                self.session.stop_pending = True
            log.info(
                "Mute включён%s",
                "" if self.mute_until is None
                else " (автоснятие %s)" % self.mute_until.strftime("%H:%M"),
            )
        else:
            self.mute_until = None
            log.info("Mute снят%s", " автоматически" if auto else "")
        self._persist_mute()
        self.on_state_changed()

    def _check_auto_unmute(self, now: datetime) -> None:
        if self.muted and self.mute_until is not None and now >= self.mute_until:
            self.set_muted(False, auto=True)

    def restore_mute_state(self) -> None:
        """Восстановить Mute после перезапуска (ТЗ 5.3, 5.6)."""
        now = self.now_fn()
        if not self.config.muted:
            self.muted = False
            self.mute_until = None
            return
        self.muted = True
        if self.config.mute_no_auto_off:
            self.mute_until = None
            log.info("Mute восстановлен (без автоснятия)")
            return
        iso = self.config.mute_until_iso
        if iso:
            try:
                until = datetime.fromisoformat(iso)
            except ValueError:
                until = None
            if until is not None:
                if now >= until:
                    # таймер истёк, пока программа не работала
                    self.muted = False
                    self.mute_until = None
                    log.info("Mute снят: таймер истёк, пока программа не работала")
                    self._persist_mute()
                    return
                self.mute_until = until
                log.info(
                    "Mute восстановлен, автоснятие в %s",
                    until.strftime("%H:%M"),
                )
                return
        # в конфиге нет таймера — начинаем отсчёт заново
        self.mute_until = now + timedelta(hours=self.config.mute_auto_off_hours)
        log.info("Mute восстановлен, автоснятие в %s",
                 self.mute_until.strftime("%H:%M"))

    def _persist_mute(self) -> None:
        self.config.muted = self.muted
        self.config.mute_until_iso = (
            self.mute_until.isoformat() if self.mute_until else None
        )
        if self.config_path is not None:
            try:
                self.config.save(self.config_path)
            except Exception:
                log.exception("Не удалось сохранить настройки (Mute)")

    # ============================================================ расписание
    def _fire_key(self, entry: ScheduleEntry) -> tuple:
        return (entry.week, entry.day, entry.time, entry.type)

    def _entries_for(self, d: datetime.date) -> List[ScheduleEntry]:
        """Включённые строки, действующие в указанную дату."""
        result = []
        for e in self.schedule.entries:
            if not e.enabled or e.day != d.isoweekday():
                continue
            if self.config.is_two_weekly:
                if e.week != week_number(d, self.config.invert_parity):
                    continue
            result.append(e)
        return result

    def _check_fire(self, now: datetime) -> None:
        if now.date() != self._fired_day:
            self._fired_day = now.date()
            self._fired_keys = set()
        hhmm = "%02d:%02d" % (now.hour, now.minute)
        for entry in self._entries_for(now.date()):
            if entry.time != hhmm:
                continue
            key = self._fire_key(entry)
            if key in self._fired_keys:
                continue
            self._fired_keys.add(key)
            self._fire_entry(entry, now)

    def next_bell(self, now: Optional[datetime] = None) -> Optional[Tuple[datetime, ScheduleEntry]]:
        """Следующий звонок строго после now: (datetime, entry) или None."""
        if now is None:
            now = self.now_fn()
        best: Optional[Tuple[datetime, ScheduleEntry]] = None
        for offset in range(LOOKAHEAD_DAYS):
            d = now.date() + timedelta(days=offset)
            for e in self._entries_for(d):
                h, m = e.time.split(":")
                dt = datetime(d.year, d.month, d.day, int(h), int(m))
                if dt <= now:
                    continue
                if best is None or dt < best[0] or (dt == best[0] and e.sort_key() < best[1].sort_key()):
                    best = (dt, e)
        return best

    # ============================================================== сессии
    def _deadline_for(self, now: datetime) -> Tuple[Optional[datetime], Optional[datetime]]:
        """(следующий звонок, дедлайн обрезки) для сессии, стартующей сейчас."""
        nxt = self.next_bell(now)
        if nxt is None:
            return None, None
        deadline = nxt[0] - timedelta(seconds=self.config.trim_before_next_sec)
        return nxt[0], deadline

    def _fire_entry(self, entry: ScheduleEntry, now: datetime) -> None:
        if self.muted:
            log.info(
                "Звонок %s %s (%s) пропущен: включён Mute",
                entry.day, entry.time, entry.type,
            )
            return
        if self.player.is_playing() or self.player.current_file() is not None:
            # is_playing() у VLC может ещё быть False в окне между play()
            # и реальным стартом — current_file() закрывает этот зазор
            log.info(
                "Звонок %s %s пропущен: уже играет мелодия (доигрываем текущую)",
                entry.day, entry.time,
            )
            return
        nxt_dt, deadline = self._deadline_for(now)
        if (
            entry.type == TYPE_BREAK
            and entry.musical
            and self.config.musical_breaks_enabled
        ):
            self._start_break(entry, now, deadline)
        else:
            self._start_bell(entry, now, deadline)

    def _start_bell(self, entry: ScheduleEntry, now: datetime,
                    deadline: Optional[datetime]) -> None:
        if deadline is not None and deadline < now + timedelta(seconds=MIN_BELL_SECONDS):
            # слишком плотное расписание: даём прозвучать хотя бы 4 с
            log.warning(
                "Плотное расписание: до следующего звонка %s меньше порога обрезки",
                deadline.strftime("%H:%M:%S"),
            )
            deadline = now + timedelta(seconds=MIN_BELL_SECONDS)
        played = self._play_random(
            self.config.music_path(),
            what="звонок %s %s" % (entry.day, entry.time),
        )
        if played is None:
            return
        self.session = PlaybackSession(
            kind="bell", entry=entry, deadline=deadline, started_at=now,
            last_file=played,
        )

    def _start_break(self, entry: ScheduleEntry, now: datetime,
                     deadline: Optional[datetime]) -> None:
        if deadline is not None and deadline <= now + timedelta(seconds=MIN_BREAK_TRACK_SECONDS):
            log.info(
                "Музыкальная перемена %s %s: слишком мало времени до следующего "
                "звонка, музыка не запускается",
                entry.day, entry.time,
            )
            return
        played = self._play_random(
            self.config.music_breaks_path(),
            what="музыкальная перемена %s %s" % (entry.day, entry.time),
            exclude=None,
        )
        if played is None:
            # музыка не началась, но перемена «проходит» без неё —
            # обычные звонки продолжают работать (ТЗ 5.4)
            return
        self.session = PlaybackSession(
            kind="break", entry=entry, deadline=deadline, started_at=now,
            last_file=played,
        )

    def _play_random(self, directory: Path, what: str,
                     exclude: Optional[str] = None) -> Optional[str]:
        """Случайный mp3 из папки. Возвращает путь или None (с уведомлением)."""
        files = self.scan_music_dir(directory)
        if not files:
            msg = "Нет mp3-файлов в папке «%s»" % directory
            log.warning("%s (%s)", msg, what)
            self.notify("BellsPlayer", msg + " — " + what, error=True)
            return None
        candidates = [f for f in files if f != exclude] or files
        random.shuffle(candidates)
        for f in candidates:
            try:
                self.player.play(f, volume=100, fade_in=True)
                return f
            except Exception as exc:
                log.warning("Не воспроизводится %s: %s", f, exc)
        msg = "Не удалось воспроизвести ни один файл из «%s»" % directory
        log.error("%s (%s)", msg, what)
        self.notify("BellsPlayer", msg, error=True)
        return None

    @staticmethod
    def scan_music_dir(directory: Path) -> List[str]:
        """Список mp3 в папке (сканируется перед каждым срабатыванием)."""
        try:
            d = Path(directory)
            if not d.is_dir():
                return []
            return sorted(
                str(p) for p in d.iterdir()
                if p.is_file() and p.suffix.lower() == ".mp3"
            )
        except Exception:
            log.exception("Ошибка сканирования папки %s", directory)
            return []

    # ====================================================== конец трека/обрезка
    def on_track_end(self, file: str) -> None:
        """Естественное окончание трека (вызывается плеером)."""
        session = self.session
        if session is None:
            return
        if session.kind == "break":
            now = self.now_fn()
            remaining = (
                (session.deadline - now).total_seconds()
                if session.deadline else 0.0
            )
            if session.deadline is None or remaining <= MIN_BREAK_TRACK_SECONDS:
                log.info("Музыкальная перемена завершена (конец времени)")
                self.session = None
                self.on_state_changed()
                return
            nxt = self._play_random(
                self.config.music_breaks_path(),
                what="музыкальная перемена: следующий трек",
                exclude=session.last_file,
            )
            if nxt is None:
                self.session = None
                self.on_state_changed()
                return
            session.last_file = nxt
            return
        # звонок / ручное воспроизведение прозвучало полностью
        log.info("Воспроизведение завершено полностью: %s", Path(file).name)
        self.session = None
        self.on_state_changed()

    def _check_deadline(self, now: datetime) -> None:
        s = self.session
        if s is None or s.deadline is None or s.stop_pending:
            return
        if now >= s.deadline and self.player.is_playing():
            log.info(
                "Обрезка: до следующего звонка осталось %d с — затухание",
                self.config.trim_before_next_sec,
            )
            s.stop_pending = True
            self.player.stop(fade_out=True)

    def _check_manual_pending(self) -> None:
        if not self.pending_manual:
            return
        if self.player.is_playing() or self.player.current_file() is not None:
            return
        self.pending_manual = False
        self._start_manual()

    # ====================================================== ручное звучание
    def _start_manual(self) -> None:
        now = self.now_fn()
        played = self._play_random(
            self.config.music_path(), what="проверка звука",
        )
        if played is None:
            return
        self.session = PlaybackSession(
            kind="manual", entry=None, deadline=None, started_at=now,
            last_file=played,
        )
        self.on_state_changed()

    def test_sound(self) -> None:
        """Кнопка «Проверить звук» / «Играть сейчас»: случайный файл из music/."""
        if self.player.is_playing() or self.player.current_file() is not None:
            # доигрываем с затуханием, затем сразу новый
            self.player.stop(fade_out=True)
            if self.session:
                self.session.stop_pending = True
            self.pending_manual = True
            return
        self._start_manual()

    def stop_playback(self) -> None:
        """Остановить текущее воспроизведение (если есть)."""
        if self.player.is_playing():
            self.player.stop(fade_out=True)
        if self.session:
            self.session.stop_pending = True
        self.pending_manual = False

    def shutdown(self) -> None:
        try:
            self.player.shutdown()
        finally:
            self.session = None
            log.info("Плеер остановлен (выход)")
