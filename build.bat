@echo off
rem Builds dist\TavernCompanion.exe. Run from this folder in a normal Command Prompt.
rem Needs Python 3.11+ from python.org (tick "Add python.exe to PATH"; tkinter is included).
setlocal
if not exist .venv (
  py -3 -m venv .venv || goto :err
)
call .venv\Scripts\activate.bat || goto :err
python -m pip install --upgrade pip || goto :err
python -m pip install -r requirements-dev.txt || goto :err
python -m pytest -q tests || goto :err
pyinstaller --noconfirm --clean TavernCompanion.spec || goto :err
echo.
echo Built: %cd%\dist\TavernCompanion.exe
exit /b 0
:err
echo Build failed.
exit /b 1
