@echo off
chcp 65001 >nul
setlocal EnableExtensions
title BellsPlayer - диагностика (лесенка)
cd /d "%~dp0"

rem ============================================================
rem  Диагностика показа окна: 15 стадий. Окна появляются и
rem  закрываются САМИ, по 1 секунде. Руками ничего делать не надо.
rem  Коды падения: -1073741819 = 0xC0000005 access violation,
rem                -1073740771 = 0xC000041D сбой в Windows-колбэке.
rem ============================================================
echo ============================================================
echo   ДИАГНОСТИКА BellsPlayer v3 - лесенка из 15 стадий
echo   Окна будут появляться и закрываться сами. Жди отчёт.
echo ============================================================

set "PY=.venv\Scripts\python.exe"
set "APP=src\main.py"
set "EXE=dist\BellsPlayer\BellsPlayer.exe"
set "SRC_FIRST_FAIL=0"
set "EXE_FIRST_FAIL=0"

echo --- Часть 1 из 3: лесенка ИЗ ИСХОДНИКОВ - 15 стадий ---
if not exist "%PY%" (
  echo   ПРОПУЩЕНО: нет .venv - сначала один раз запусти build.bat
  set "SRC_FIRST_FAIL=-1"
) else (
  if not exist "%APP%" (
    echo   ПРОПУЩЕНО: нет src\main.py - положи diag.bat в корень проекта
    set "SRC_FIRST_FAIL=-1"
  ) else (
    for /L %S in (1,1,15) do call :stage_py %S
  )
)

echo.
echo --- Часть 2 из 3: лесенка СОБРАННОГО EXE - 15 стадий ---
if not exist "%EXE%" (
  echo   ПРОПУЩЕНО: exe не найден - запусти build.bat и повтори
  set "EXE_FIRST_FAIL=-1"
) else if not exist "dist\BellsPlayer\.diag-ladder" (
  echo   ПРОПУЩЕНО: exe собран из СТАРЫХ исходников - нет диаг.режима
  echo   Пересобери: build.bat, затем diag.bat снова
  set "EXE_FIRST_FAIL=-1"
) else (
  for /L %S in (1,1,15) do call :stage_exe %S
)

echo.
echo --- Часть 3 из 3: ключевые файлы в собранном exe ---
if not exist "%EXE%" (
  echo   ПРОПУЩЕНО: exe не найден
) else (
  call :chk "%EXE%"
  call :chk "dist\BellsPlayer\Qt6Core.dll"
  call :chk "dist\BellsPlayer\Qt6Gui.dll"
  call :chk "dist\BellsPlayer\Qt6Widgets.dll"
  call :chk "dist\BellsPlayer\platforms\qwindows.dll"
)

:report
echo.
echo ============================================================
echo   ИТОГ
echo ============================================================
if "%SRC_FIRST_FAIL%"=="0" (
echo   ИСХОДНИКИ: все 15 стадий прошли
) else if "%SRC_FIRST_FAIL%"=="-1" (
echo   ИСХОДНИКИ: пропущено - нет окружения
) else (
echo   ИСХОДНИКИ: первая упавшая стадия = %SRC_FIRST_FAIL%
)
if "%EXE_FIRST_FAIL%"=="0" (
echo   EXE: все 15 стадий прошли
) else if "%EXE_FIRST_FAIL%"=="-1" (
echo   EXE: пропущен - не собран или из старых исходников
) else (
echo   EXE: первая упавшая стадия = %EXE_FIRST_FAIL%
)
echo.
echo   Расшифровка стадий:
echo     1-4   Qt, DPI, иконка, трей - уже проверено, живы
echo     5-7   полное главное окно - на этой машине падало
echo     8-10  шрифт: измерение текста англ, рус, цифры
echo     11-13 виджет с русским текстом: QLabel, вкладки, таблица
echo     14    ФИКС-КАНДИДАТ: GDI-шрифтовой бэкенд + полное окно
echo     15    ФИКС-КАНДИДАТ: шрифт Arial + полное окно
echo   Если 8-13 найдут падение, а 14 или 15 пройдёт - обход
echo   найден, и я включу его в основную программу.
echo.
echo   Пришли мне ВЕСЬ текст этого окна одним сообщением.
echo ============================================================
echo Нажми Enter, чтобы закрыть окно...
pause >nul
exit /b 0

:stage_py
"%PY%" "%APP%" --window-stage %~1 --diag-seconds 1
set RC=%errorlevel%
if "%RC%"=="0" (
  echo   стадия %~1 [исходники]: OK
) else (
  echo   стадия %~1 [исходники]: ПАДЕНИЕ, код возврата %RC%
  if "%SRC_FIRST_FAIL%"=="0" set "SRC_FIRST_FAIL=%~1"
)
exit /b 0

:stage_exe
"%EXE%" --window-stage %~1 --diag-seconds 1
set RC=%errorlevel%
if "%RC%"=="0" (
  echo   стадия %~1 [exe]: OK
) else (
  echo   стадия %~1 [exe]: ПАДЕНИЕ, код возврата %RC%
  if "%EXE_FIRST_FAIL%"=="0" set "EXE_FIRST_FAIL=%~1"
)
exit /b 0

:chk
if exist %1 echo OK     %~1
if not exist %1 echo НЕТ    %~1
exit /b 0
