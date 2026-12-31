@echo off
chcp 65001 >nul
title A10 课程知识图谱系统 - 启动

echo ============================================================
echo   A10 课程知识图谱系统
echo   本地开发环境一键启动（后端 + 前端）
echo ============================================================
echo.

REM ── 检查 Python ──
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python，请先安装 Python 3.11+
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python --version 2^>^&1') do echo [OK] Python %%v

REM ── 检查 Node/npm ──
where npm >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 npm，请先安装 Node.js 20+
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('npm --version') do echo [OK] npm %%v

REM ── 前端依赖检查与安装（首次）──
if not exist "%~dp0vue-frontend\node_modules\" (
    echo.
    echo [前端] 首次运行，安装依赖（可能较慢）...
    pushd "%~dp0vue-frontend"
    call npm install
    popd
)

REM ── 并行启动 Vue 前端（新窗口）──
echo.
echo [启动] Vue 前端 http://localhost:5173
start "A10 前端" cmd /k "cd /d "%~dp0vue-frontend" && npm run dev"

REM ── 进入后端目录 ──
cd /d "%~dp0backend"

REM ── 创建虚拟环境（首次）──
if not exist "venv\" (
    echo.
    echo [首次运行] 创建虚拟环境...
    python -m venv venv
)

REM ── 激活虚拟环境 ──
call venv\Scripts\activate.bat

REM ── 安装/更新依赖 ──
echo.
echo [依赖] 检查并安装依赖...
pip install -r requirements.txt -i https://pypi.org/simple -q

set "A10_SPEECH_MODE=local"
for /f "tokens=1,* delims==" %%a in ('findstr /b /c:"SPEECH_ENGINE=" "..\.env"') do set "A10_SPEECH_MODE=%%b"
if /i "%A10_SPEECH_MODE%"=="local" pip install -r requirements-speech.txt -i https://pypi.org/simple -q
where ffmpeg >nul 2>&1
if %errorlevel% neq 0 echo [提示] 语音输入需要 FFmpeg，请安装并加入 PATH。

REM ── 确保上传目录存在 ──
if not exist "uploads\" mkdir uploads
if not exist "uploads\lab\" mkdir uploads\lab
if not exist "uploads\voice\" mkdir uploads\voice

echo.
echo ============================================================
echo   前置条件（请确保以下服务已启动）：
echo   1. MySQL   localhost:3306
echo   2. Neo4j   localhost:7687 (bolt)
echo.
echo   如果没有，可以用 Docker 一键启动：
echo   docker compose up -d mysql neo4j
echo ============================================================
echo.
echo [启动] FastAPI 服务 http://localhost:8000
echo [文档] Swagger: http://localhost:8000/docs
echo [前端] http://localhost:5173
echo ============================================================

uvicorn main:app --host 0.0.0.0 --port 8000 --reload --env-file ..\.env

pause
