@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto missing
if /i "%LABGUARD_VISION_BACKEND%"=="yolo" if not exist "models\yolov10n_onnx\yolov10n.onnx" goto missing
if not defined LABGUARD_DEMO_PORT set "LABGUARD_DEMO_PORT=8020"
if not defined LABGUARD_DB_PATH set "LABGUARD_DB_PATH=%CD%\data\reference-pilot-demo.sqlite3"
set "PYTHONUTF8=1"
echo Open http://127.0.0.1:%LABGUARD_DEMO_PORT%/
".venv\Scripts\python.exe" -m uvicorn labguard.api:app --app-dir src --host 127.0.0.1 --port %LABGUARD_DEMO_PORT%
set "LABGUARD_EXIT=%ERRORLEVEL%"
if not "%LABGUARD_EXIT%"=="0" if not defined LABGUARD_HANDOFF_NO_PAUSE pause
exit /b %LABGUARD_EXIT%
:missing
echo Missing environment or model. Run 01_setup_windows.cmd.
if not defined LABGUARD_HANDOFF_NO_PAUSE pause
exit /b 1
