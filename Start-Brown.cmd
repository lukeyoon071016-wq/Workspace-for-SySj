@echo off
setlocal
cd /d "%~dp0"
if exist "Runtime\python.exe" (
  "Runtime\python.exe" -E -s -B launch.py %*
) else (
  if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv || goto :fail
  )
  ".venv\Scripts\python.exe" -m pip install -r product_v05\requirements.txt -r transfer_v06\requirements.txt || goto :fail
  ".venv\Scripts\python.exe" -E -s -B launch.py %*
)
if errorlevel 1 goto :fail
exit /b 0
:fail
echo Brown could not start. Check the error above.
pause
exit /b 1
