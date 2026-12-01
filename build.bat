@echo off
rem ============================================================
rem  BellsPlayer - release build script (Windows 10/11 x64)
rem  Double-click build.bat - it does everything.
rem  Fully self-contained: internet is the only requirement.
rem  Python itself (portable 3.14.10, official PSF nuget package),
rem  dependencies and VLC are downloaded automatically; nothing
rem  is installed into the system (no admin rights, no PATH changes).
rem
rem  FILE RULES (do not break them):
rem   - ASCII only. No cyrillic comments: the console runs an
rem     ANSI codepage and non-ASCII bytes can break cmd parsing.
rem   - CRLF line endings. LF-only files make cmd misread
rem     multi-line blocks (window closes instantly, no pause).
rem   - No pipes inside this script.
rem ============================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title BellsPlayer build

echo.
echo == 1/6 Python (self-contained) ===============================
rem The build does NOT depend on what is installed on the laptop.
rem Primary: our own portable Python 3.14.10, downloaded from the
rem official nuget feed published by the Python Software Foundation
rem (a plain zip - no admin rights, no PATH/registry changes; kept
rem in build\python, reused on next runs). Same Python on every
rem laptop = identical builds everywhere.
rem Fallback: a system Python 3.11-3.15 if the download failed.
set "PY="
if exist build\python\python.exe (
    set "PY=build\python\python.exe"
    echo Using portable Python from build\python
    goto py_chosen
)
echo Portable Python not found yet - downloading ^(one time, 15 MB^)...
powershell -NoProfile -ExecutionPolicy Bypass -File build\get_python.ps1
if not errorlevel 1 if exist build\python\python.exe (
    set "PY=build\python\python.exe"
    echo Using portable Python from build\python
    goto py_chosen
)
echo Download failed - trying a system Python 3.11-3.15...
py -3 --version >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,15) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PY=py -3"
        echo Using system Python ^(3.11-3.15^)
        goto py_chosen
    )
)
goto no_python
:py_chosen
%PY% --version
%PY% -c "import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,15) else 1)"
if errorlevel 1 goto bad_python

echo.
echo == 2/6 Virtual environment ===================================
rem Recreate .venv when it carries a broken PyQt6 build. This is the
rem guard against an old .venv made before the version pin:
rem pip would silently keep a stale wheel and the exe would crash
rem with an access violation when the window is first shown.
rem The same guard catches a .venv built by a DIFFERENT Python
rem (e.g. an old system one) - the home dir path differs.
if not exist .venv\Scripts\python.exe goto venv_fresh
.venv\Scripts\python.exe -c "from PyQt6.QtCore import PYQT_VERSION_STR as v; import sys; sys.exit(0 if v=='6.12.1' else 1)" >nul 2>&1
if errorlevel 1 goto venv_stale
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,15) else 1)" >nul 2>&1
if errorlevel 1 goto venv_stale
echo .venv: PyQt6 version check passed
goto venv_fresh
:venv_stale
echo .venv contains a wrong PyQt6 version - recreating it.
rmdir /s /q .venv
:venv_fresh
if not exist .venv (
    %PY% -m venv .venv
    if errorlevel 1 goto venv_fail
)
call .venv\Scripts\activate.bat

echo.
echo == 3/6 Dependencies (pinned PyQt6 6.12.1 / Qt 6.12.0) ========
rem PyQt6 abi3 wheels BEFORE 6.12.1 were compiled against pre-3.12
rem headers. On Python 3.14+ (the user machines) such wheels corrupt
rem interpreter state (drifting the refcount of None - confirmed by
rem the PyQt maintainer, Nov 2026) and crash with an access
rem violation when the first window is shown. 6.12.1 (2026-11-14)
rem is the first release built against Python 3.14 headers; it is
rem verified on 3.12/3.14/3.15 (drift=0 everywhere).
pip install -q "PyQt6==6.12.1" python-vlc pyinstaller
if errorlevel 1 goto deps_fail
python -c "from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR; print('PyQt6 ' + PYQT_VERSION_STR + ' | Qt ' + QT_VERSION_STR)"
python -c "import sys; from PyQt6.QtCore import PYQT_VERSION_STR; sys.exit(0 if PYQT_VERSION_STR=='6.12.1' else 1)"
if errorlevel 1 goto qt_wrong

rem ---- gate: refuse to build with a broken wheel ---------------
rem Runs the None-refcount probe: on a healthy wheel the refcount
rem does not move; on a pre-3.12-headers wheel every call leaks +1
rem (works on any Python, catches the crash before it ships).
rem NOTE: no percent signs below - inside python -c "..." in a .bat
rem cmd eats a lone percent sign and breaks the Python string.
python -c "import sys; from PyQt6.QtWidgets import QApplication, QWidget; app=QApplication([]); w=QWidget(); b=sys.getrefcount(None); [w.setWindowTitle('x') for _ in range(2000)]; d=sys.getrefcount(None)-b; sys.stderr.write('refcount drift: ' + str(d)); sys.exit(1 if d else 0)"
if errorlevel 1 goto wheel_broken

echo.
echo == 4/6 Tests ==================================================
pip install -q pytest
if errorlevel 1 goto deps_fail
set "QT_QPA_PLATFORM=offscreen"
python -m pytest tests -q
if errorlevel 1 goto tests_fail
set "QT_QPA_PLATFORM="

echo.
echo == 5/6 PyInstaller ============================================
pyinstaller --noconfirm --clean BellsPlayer.spec
if errorlevel 1 goto pyi_fail

echo.
echo == 6/6 Portable VLC + packaging ==============================
powershell -NoProfile -ExecutionPolicy Bypass -File build\assemble.ps1
if errorlevel 1 goto vlc_fail

rem --- bundle runtime files ---
if not exist dist\BellsPlayer\music mkdir dist\BellsPlayer\music
if not exist dist\BellsPlayer\music_breaks mkdir dist\BellsPlayer\music_breaks
copy /y music\*.mp3 dist\BellsPlayer\music\ >nul
copy /y music_breaks\*.mp3 dist\BellsPlayer\music_breaks\ >nul
copy /y schedule.json dist\BellsPlayer\schedule.json >nul
copy /y README.md dist\BellsPlayer\README.md >nul
rem --- marker: this exe supports --window-stage diagnostics (diag.bat
rem --- checks it; an exe built from older sources silently ignores
rem --- the flag and diag.bat would report a false result) ---
>"dist\BellsPlayer\.diag-ladder" echo v1
rem --- any PDF in project root is the user manual (Cyrillic name safe) ---
for %%F in (*.pdf) do copy /y "%%F" "dist\BellsPlayer\%%F" >nul
rem --- drop the 77 MB download cache ---
if exist build\vlc_tmp rmdir /s /q build\vlc_tmp

echo.
echo ================================================================
echo  DONE: dist\BellsPlayer\
echo  Launch dist\BellsPlayer\BellsPlayer.exe to verify.
echo  Expected next to exe: vlc\, music\, music_breaks\, README.md
echo ================================================================
pause
exit /b 0

rem ------------------------------------------------ error paths ---
:no_python
echo Failed to get Python for the build.
echo The script tried to download a portable Python 3.14.10 from
echo the official nuget feed ^(Python Software Foundation^).
echo Check the internet connection and run build.bat again,
echo or install Python 3.11-3.15 from https://python.org
echo ^(check "Add python.exe to PATH" during install^).
pause
exit /b 1

:bad_python
echo ERROR: Python 3.11-3.15 required ^(found a different one^).
echo Delete the build\python folder and run build.bat again.
pause
exit /b 1

:venv_fail
echo Failed to create .venv
pause
exit /b 1

:deps_fail
echo Dependency install failed.
pause
exit /b 1

:qt_wrong
echo ERROR: pinned PyQt6 6.12.1 was not installed.
echo Delete the .venv folder and run build.bat again.
pause
exit /b 1

:wheel_broken
echo ERROR: this PyQt6 wheel is broken on this Python version
echo ^(pre-3.12 headers, refcount of None drifts^).
echo The exe would crash when the window is shown.
echo Fix: delete the .venv folder and run build.bat again.
pause
exit /b 1

:tests_fail
set "QT_QPA_PLATFORM="
echo TESTS FAILED - build stopped.
pause
exit /b 1

:pyi_fail
echo PyInstaller failed.
pause
exit /b 1

:vlc_fail
echo VLC assembly failed.
pause
exit /b 1
