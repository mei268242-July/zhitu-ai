# 知途AI 源码与部署说明

此包保留前后端源码、测试、数据库初始化与迁移文件、参考知识库，以及当前系统使用说明。
源码包不包含 .env 和真实 API 密钥，仅提供 .env.example 配置示例。
部署前先复制 .env.example 为 .env，并填写自己的文字与视觉 API 密钥；接口地址、模型和密钥必须匹配。Windows 可执行 Copy-Item .env.example .env，macOS/Linux 可执行 cp .env.example .env。修改配置后需重建后端容器。

## Docker 部署

安装 Docker Engine 20.10+ 和 Compose v2，或 Docker Desktop。在本文件所在目录执行：

    docker compose config --quiet
    docker compose up -d --build

前端 http://localhost:8080，后端 http://localhost:8000/docs。
后端以 env_file 读取 .env，数据库内部连接分别为 mysql:3306 和 neo4j:7687。
首次需要联网下载镜像、依赖和语音模型。默认镜像安装 FFmpeg 与 Whisper；云端语音可在 backend.build.args 设置 INSTALL_LOCAL_WHISPER: "0"。

## 本地部署

需要 Python 3.11+、Node.js 20+ 和 FFmpeg（加入 PATH）。先在根目录执行：

    docker compose up -d mysql neo4j

Windows 运行 start.bat；macOS/Linux 执行 chmod +x start.sh 后运行 ./start.sh。
两个脚本均启动前后端。本地前端 http://localhost:5173，后端默认 8000。
手动启动前端时进入 vue-frontend，执行 npm ci 和 npm run dev；更改后端端口需要同步设置前端终端 VITE_BACKEND_PORT。

## 配置与数据

文字通道 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL；视觉通道 VL_API_KEY / VL_BASE_URL / VL_MODEL。
各通道接口、模型和密钥必须匹配。说明书不展示真实密钥值。
参考知识库位于 backend/data/knowledge_base，后端配置 EXTRACTION_KB_DIR=./data/knowledge_base。
初始化 SQL 使用 a10_knowledge_graph 数据库名，首次空卷自动建立 28 张业务表；已有卷不会自动重建。
数据库历史备份与运行上传记录不随包交付，系统未预置账号；首次需注册并新建课程。
默认语音为 local，首次下载 Whisper base 模型；aliyun/openai 需各自有效密钥。
仅启用 Packet Tracer 截图回退时需要 Windows 桌面、pyautogui 与 Packet Tracer，可用 PACKET_TRACER_EXE 指定程序路径。

完整步骤见 docs/系统使用说明.docx 与 docs/系统使用说明.pdf。

## Git 提交约定

只提交源码和无密钥的 .env.example。实际 .env、环境变体、缓存、依赖目录、上传文件与运行日志由 .gitignore 排除；请在自己的机器上配置密钥。
