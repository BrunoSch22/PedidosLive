@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo No se pudo instalar. Revisa Internet y los mensajes anteriores.
) else (
  echo Conexion instalada. Abri Iniciar.bat.
)
pause
