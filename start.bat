@echo off
setlocal
cd /d "%~dp0"
title Carrot bot
echo Carrot Exchange bot launcher

rem 1. Python 3.10+
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(sys.version_info < (3,10))" 2>nul || goto nopython

rem 2. Private Python environment + libraries (first run only)
if not exist ".venv\Scripts\python.exe" (
  echo First run: installing what the bot needs, about a minute...
  %PY% -m venv .venv || goto fail
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto fail
)

rem 3. Settings
if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo Opening your settings in Notepad. Paste in the bot token and the three IDs,
  echo save with Ctrl+S, close Notepad, then double-click start.bat again.
  start "" notepad ".env"
  pause
  exit /b
)
findstr /c:"paste-bot-token-here" /c:"=000000000000000000" ".env" >nul && (
  echo Your settings still have placeholders. Fill them in, save, and run start.bat again.
  start "" notepad ".env"
  pause
  exit /b
)

rem 4. Check, then run
".venv\Scripts\python.exe" test_parsers.py || goto fail
echo Starting the bot. Leave this window open - closing it or sleeping the laptop stops the bot.
".venv\Scripts\python.exe" bot.py
echo Bot stopped.
pause
exit /b

:nopython
echo You need Python 3.10 or newer. Opening the download page.
echo IMPORTANT: on the first install screen, tick "Add python.exe to PATH".
echo Then double-click start.bat again.
start "" https://www.python.org/downloads/windows/
pause
exit /b

:fail
echo Something went wrong - see the message above.
pause
