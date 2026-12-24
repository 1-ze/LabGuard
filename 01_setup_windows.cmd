@echo off
setlocal
cd /d "%~dp0"
if not defined LABGUARD_HANDOFF_PYTHON set "LABGUARD_HANDOFF_PYTHON=py -3.11"
if not defined LABGUARD_PIP_INDEX set "LABGUARD_PIP_INDEX=https://pypi.org/simple"
%LABGUARD_HANDOFF_PYTHON% -c "import struct,sys; assert sys.version_info[:2]==(3,11) and struct.calcsize('P')==8" || goto failed
if not exist ".venv\Scripts\python.exe" %LABGUARD_HANDOFF_PYTHON% -m venv ".venv"
if not exist ".venv\Scripts\python.exe" goto failed
".venv\Scripts\python.exe" -c "import struct,sys; assert sys.version_info[:2]==(3,11) and struct.calcsize('P')==8" || goto failed
if defined LABGUARD_WHEELHOUSE (
  ".venv\Scripts\python.exe" -m pip install --no-index --find-links "%LABGUARD_WHEELHOUSE%" -r "requirements-lock.txt" || goto failed
) else (
  ".venv\Scripts\python.exe" -m pip install --timeout 90 --retries 4 --index-url "%LABGUARD_PIP_INDEX%" -r "requirements-lock.txt" || goto failed
)
".venv\Scripts\python.exe" -m pip check || goto failed
echo Setup complete. Run 02_start_demo.cmd.
exit /b 0
:failed
echo Setup failed. Check 64-bit Python 3.11 and package download access.
if not defined LABGUARD_HANDOFF_NO_PAUSE pause
exit /b 1
