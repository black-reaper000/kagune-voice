@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto install
if not exist "assets\hubert_base.pt" goto install
if not exist "assets\rmvpe.pt" goto install
if not exist "assets\f0G40k.pth" goto install
goto run
:install
call Setup.cmd
if errorlevel 1 exit /b 1
:run
start "" ".venv\Scripts\pythonw.exe" launch.pyw
