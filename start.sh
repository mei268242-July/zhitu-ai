#!/usr/bin/env bash
# ============================================================
# A10 课程知识图谱系统 - Linux/Mac 启动脚本
# 用法:
#   chmod +x start.sh
#   ./start.sh              # 本地开发
#   ./start.sh --docker     # Docker 一键启动全部服务
# ============================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

echo ""
echo -e "${CYAN}============================================================${NC}"
echo -e "${CYAN}  A10 课程知识图谱系统${NC}"
echo -e "${CYAN}============================================================${NC}"
echo ""

# ── Docker 模式 ──
if [ "$1" = "--docker" ]; then
    echo -e "${GREEN}[Docker] 启动全部服务（MySQL + Neo4j + Backend + Frontend）${NC}"
    cd "$SCRIPT_DIR"
    docker compose up -d
    echo ""
    echo -e "${GREEN}============================================================${NC}"
    echo -e "  服务已启动！"
    echo -e "  前端页面:  http://localhost:8080"
    echo -e "  API 文档:  http://localhost:8000/docs"
    echo -e "  Neo4j:     http://localhost:7474"
    echo -e "  MySQL:     localhost:3306"
    echo -e ""
    echo -e "  查看日志:  docker compose logs -f backend"
    echo -e "  停止服务:  docker compose down"
    echo -e "${GREEN}============================================================${NC}"
    exit 0
fi

# ── 本地开发模式 ──
echo -e "${YELLOW}[前置条件] 请确保以下服务已启动：${NC}"
echo "  1. MySQL   localhost:3306"
echo "  2. Neo4j   localhost:7687 (bolt)"
echo ""
echo "  如果没有，可以用 Docker 启动："
echo "  docker compose up -d mysql neo4j"
echo "  或一键启动全部："
echo "  ./start.sh --docker"
echo ""

# ── 检查 Python ──
if ! command -v python3 &> /dev/null && ! command -v python &> /dev/null; then
    echo -e "${RED}[错误] 未找到 Python，请安装 Python 3.11+${NC}"
    exit 1
fi

PYTHON=$(command -v python3 || command -v python)
echo -e "${GREEN}[OK] $($PYTHON --version)${NC}"

# ── 进入后端目录 ──
cd "$BACKEND_DIR"

# ── 创建虚拟环境 ──
if [ ! -d "venv" ]; then
    echo ""
    echo -e "${YELLOW}[首次运行] 创建虚拟环境...${NC}"
    $PYTHON -m venv venv
fi

# ── 激活虚拟环境 ──
source venv/bin/activate 2>/dev/null || source venv/Scripts/activate 2>/dev/null

# ── 安装依赖 ──
echo ""
echo -e "${YELLOW}[依赖] 安装/更新 Python 依赖...${NC}"
pip install -r requirements.txt -i https://pypi.org/simple -q

SPEECH_MODE=$(python -c "from dotenv import dotenv_values; print(dotenv_values('../.env').get('SPEECH_ENGINE', 'local').strip())")
if [ "$SPEECH_MODE" = "local" ]; then
    pip install -r requirements-speech.txt -i https://pypi.org/simple -q
fi
if ! command -v ffmpeg &> /dev/null; then
    echo "[提示] 语音输入需要 FFmpeg，请安装并加入 PATH。"
fi

# ── 确保上传目录存在 ──
mkdir -p uploads/lab uploads/voice

# ── 检查前端依赖并后台启动 Vue 开发服务器 ──
if ! command -v npm &> /dev/null; then
    echo -e "${RED}[错误] 未找到 npm，请安装 Node.js 20+${NC}"
    exit 1
fi
echo -e "${GREEN}[OK] npm $(npm --version)${NC}"

if [ ! -d "$SCRIPT_DIR/vue-frontend/node_modules" ]; then
    echo ""
    echo -e "${YELLOW}[前端] 首次运行，安装依赖（可能较慢）...${NC}"
    (cd "$SCRIPT_DIR/vue-frontend" && npm install)
fi

echo ""
echo -e "${GREEN}[启动] Vue 前端: http://localhost:5173${NC}"
(cd "$SCRIPT_DIR/vue-frontend" && nohup npm run dev > /tmp/a10-frontend.log 2>&1 &)

echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "  FastAPI 启动:  http://localhost:8000"
echo -e "  API 文档:      http://localhost:8000/docs"
echo -e "  前端页面:      http://localhost:5173"
echo -e "  按 Ctrl+C 停止（前端见 /tmp/a10-frontend.log）"
echo -e "${GREEN}============================================================${NC}"
echo ""

uvicorn main:app --host 0.0.0.0 --port 8000 --reload --env-file ../.env
