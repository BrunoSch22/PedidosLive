@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto check
python --version >nul 2>&1
if errorlevel 1 (
  echo Necesitas Python 3.10 o superior. Instalalo desde https://www.python.org/downloads/windows/
  echo Durante la instalacion marca Add Python to PATH.
  pause
  exit /b 1
)
python -m venv .venv
if errorlevel 1 goto fail
:check
".venv\Scripts\python.exe" -c "import importlib.metadata; import pystray; from PIL import Image; assert importlib.metadata.version('TikTokLive') == '7.0.1'; assert importlib.metadata.version('pystray') == '0.19.5'" >nul 2>&1
if not errorlevel 1 goto run
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
:run
start "" ".venv\Scripts\pythonw.exe" app.py --tray --open
exit /b 0
:fail
echo No se pudo iniciar. Revisa el mensaje anterior y tu conexion a Internet.
pause
exit /b 1
