@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "VENV=.venv\Scripts\python.exe"
if exist "%VENV%" goto deps
echo [1/2] 正在准备助手的独立运行环境，第一次需要稍等。
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
  "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv
  goto deps
)
py -3.12 -m venv .venv
if exist "%VENV%" goto deps
python -c "import sys;sys.exit(sys.version_info[:2]!=(3,12))" 2>nul
if not errorlevel 1 python -m venv .venv
:deps
if not exist "%VENV%" goto missing
"%VENV%" -B -c "import tkinter,uiautomation,websocket,comtypes" >nul 2>nul
if not errorlevel 1 goto app
echo [2/2] 首次启动需要联网安装依赖，使用当前文件夹的独立环境。
"%VENV%" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
:app
if /i "%~1"=="--prepare" exit /b 0
"%VENV%" -B launcher.py %*
if errorlevel 1 goto failed
exit /b 0
:missing
echo 没找到 Python 3.12。请按 使用说明.html 的第一步安装 Python 3.12 后重试。
pause
exit /b 1
:failed
echo 请查看上方提示，打开 使用说明.html 的故障排查章节。
pause
exit /b 1
