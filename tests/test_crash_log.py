# -*- coding: utf-8 -*-
"""Тесты crash-логгинга (faulthandler → logs/crash.log).

Проверяется защита от «тихой смерти»: трей появился — процесс исчез —
app.log пуст. Нативные падения (DLL) не оставляют питоновских записей,
поэтому пишем их отдельным механизмом до всех импортов программы.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


# Признаки того, что дочерний python не смог загрузиться вовсе
# (умер ДО выполнения кода). Именно так проявляется баг связки
# «venv-редиректор + -I» на некоторых установках Python 3.14 для
# Windows: «No module named 'encodings'».
# ВАЖНО: «Could not find platform independent libraries» сюда НЕ
# входит: на части машин это предупреждение печатается и при
# полностью рабочем питоне (оно мелькало и в успешно прошедших
# шагах 2/6 и 3/6). Маркер сбоя — только фатальные ошибки ниже.
_BOOT_FAIL_MARKERS = (
    "failed to import encodings",
    "no module named 'encodings'",
)

# [exe, флаги] первого удачного варианта запуска — чтобы каждый тест
# не перебирал кандидатов заново.
_working_launch = None


def _launch_candidates():
    """Порядок запуска дочернего python — от самого надёжного.

    1. sys._base_executable + -I: настоящий python.exe базовой
       установки. В venv на Windows sys.executable — редиректор
       .venv\\Scripts\\python.exe, который с -I на части машин не
       находит stdlib (см. _BOOT_FAIL_MARKERS).
    2. sys.executable + -I: работает на большинстве установок.
    3. sys.executable с -E -s -P: та же изоляция (без env-переменных,
       user-site и cwd в path), но без флага isolated.
    """
    base = getattr(sys, "_base_executable", None)
    if not (base and Path(base).is_file()):
        base = None
    cands = []
    if base and base != sys.executable:
        cands.append((base, ["-I"]))
    cands.append((sys.executable, ["-I"]))
    cands.append((sys.executable, ["-E", "-s", "-P"]))
    return cands


def _run_python(code):
    """Запустить код в подпроцессе; при сбое загрузки — другой вариант."""
    global _working_launch
    if _working_launch is not None:
        exe, flags = _working_launch
        return subprocess.run(
            [exe] + flags + ["-c", code],
            capture_output=True, text=True, timeout=60,
        )
    result = None
    for exe, flags in _launch_candidates():
        result = subprocess.run(
            [exe] + flags + ["-c", code],
            capture_output=True, text=True, timeout=60,
        )
        low = (result.stderr or "").lower()
        if not any(marker in low for marker in _BOOT_FAIL_MARKERS):
            _working_launch = [exe, flags]
            return result
    return result  # ни один вариант не загрузился — вернём последний


def _run_booted(td: Path, extra: str) -> subprocess.CompletedProcess:
    """Подпроцесс: main.py из td, «frozen» exe в td, bootstrap, затем extra."""
    shutil.copy(SRC / "main.py", td / "main.py")
    code = (
        "import sys, importlib.util\n"
        "sys.frozen = True\n"
        "sys.executable = %r\n"
        "spec = importlib.util.spec_from_file_location('bp_main', %r)\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"  # __name__ != '__main__' -> main() не зовётся
        "m._bootstrap_crash_logging()\n"
        + extra
    ) % (str(td / "BellsPlayer.exe"), str(td / "main.py"))
    return _run_python(code)


def test_bootstrap_creates_crash_log():
    """_bootstrap_crash_logging создаёт logs/crash.log рядом с exe."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        r = _run_booted(
            td,
            "import os\n"
            "p = m._crash_log_path()\n"
            "assert p == %r, p\n"
            "assert os.path.isfile(p), 'crash.log не создан'\n"
            "print('OK')\n" % str(td / "logs" / "crash.log"),
        )
        assert r.returncode == 0, r.stderr + r.stdout
        assert "OK" in r.stdout


def test_native_crash_written_to_file():
    """Настоящий SIGSEGV в подпроцессе должен оставить след в crash.log."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        r = _run_booted(td, "import ctypes; ctypes.string_at(0)\n")
        crash = td / "logs" / "crash.log"
        assert r.returncode != 0, "подпроцесс должен был упасть"
        assert crash.is_file(), (
            "crash.log не создан после нативного падения; "
            "stdout=%r stderr=%r" % (r.stdout[-300:], r.stderr[-300:])
        )
        content = crash.read_text(encoding="utf-8")
        # Формулировка зависит от платформы:
        #   Linux:   "Fatal Python error: Segmentation fault"
        #   Windows: "Windows fatal exception: access violation"
        low = content.lower()
        assert any(
            m in low
            for m in (
                "fatal python error",
                "windows fatal exception",
                "segmentation fault",
                "access violation",
            )
        ), "в crash.log нет записи о падении: %r" % content[:300]
