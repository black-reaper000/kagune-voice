@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.11 -m venv .venv
if errorlevel 1 goto failed
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
"%PY%" -m pip install --no-cache-dir torch==2.9.1+cu128 --index-url https://download.pytorch.org/whl/cu128 --extra-index-url https://pypi.org/simple
if errorlevel 1 goto failed
"%PY%" download.py
if errorlevel 1 goto failed
"%PY%" -c "import audio_engine, torch; print('Kagune ready:', torch.cuda.get_device_name() if torch.cuda.is_available() else 'CPU mode')"
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup could not finish. Check Python 3.11, disk space and your connection.
pause
exit /b 1
