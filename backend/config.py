"""
全局配置文件
所有敏感信息和环境相关配置集中在此，部署时通过环境变量覆盖默认值。
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 无论从项目根目录还是 backend 目录启动，都自动加载同一份配置。
# 系统环境变量优先，不会被 .env 覆盖。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

# ========== 出站代理自愈（2026-09-16 修复）==========
# 本机系统级设置了 HTTP_PROXY/HTTPS_PROXY=http://127.0.0.1:7890（Clash 等）。
# 代理软件一旦退出，requests 会抛 ProxyError，导致智能问答、向量检索、知识抽取
# 全线降级为「AI服务暂时不可用」。DeepSeek 与阿里云百炼均为国内直连域名，
# 因此这里做两件事：
#   ① 把这些域名写入 NO_PROXY 放行，请求不再经过代理；
#   ② 若代理端口探测不可达，直接清除代理环境变量，避免其它出站请求被拖垮。
_DIRECT_HOSTS = ("api.deepseek.com", "dashscope.aliyuncs.com")
_PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                   "http_proxy", "https_proxy", "all_proxy")


def _merge_no_proxy(hosts):
    """把直连域名并入 NO_PROXY，保留系统已有的 localhost 等条目。"""
    current = os.getenv("NO_PROXY") or os.getenv("no_proxy") or ""
    merged = [h.strip() for h in current.split(",") if h.strip()]
    for host in hosts:
        if host not in merged:
            merged.append(host)
    value = ",".join(merged)
    os.environ["NO_PROXY"] = value
    os.environ["no_proxy"] = value


def _proxy_reachable(proxy_url: str) -> bool:
    """探测代理端口是否真的在监听（0.4s 内快速失败）。"""
    import socket
    from urllib.parse import urlparse
    parsed = urlparse(proxy_url if "://" in proxy_url else f"http://{proxy_url}")
    if not parsed.hostname or not parsed.port:
        return False
    try:
        with socket.create_connection((parsed.hostname, parsed.port), timeout=0.4):
            return True
    except OSError:
        return False


_merge_no_proxy(_DIRECT_HOSTS)

for _proxy_key in _PROXY_ENV_KEYS:
    _proxy_value = os.environ.get(_proxy_key)
    if _proxy_value and not _proxy_reachable(_proxy_value):
        os.environ.pop(_proxy_key, None)
        print(f"[config] 代理 {_proxy_value} 不可达，已清除环境变量 {_proxy_key}"
              f"（否则 AI 调用会全部 ProxyError 降级）")

APP_ENV = os.getenv("APP_ENV", "development").lower()
QWEN_API_KEY = os.getenv(
    "LLM_API_KEY",
    os.getenv("DEEPSEEK_API_KEY", os.getenv("QWEN_API_KEY", os.getenv("DASHSCOPE_API_KEY", ""))),
)
QWEN_BASE_URL = os.getenv(
    "LLM_BASE_URL",
    os.getenv("QWEN_BASE_URL", "https://api.deepseek.com/chat/completions"),
)
QWEN_MODEL = os.getenv("LLM_MODEL", os.getenv("QWEN_MODEL", "deepseek-v4-pro"))

DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")

# ========== 视觉（多模态）模型独立配置 ==========
# V29 修复：文字模型走 LLM_*（当前为 DeepSeek），但 DeepSeek 不支持图片输入，
# 视觉请求由 VL_* 独立配置；完整请求地址、模型和密钥必须匹配同一服务。
# （错误信息：The supported API model names are deepseek-flash, deepseek-v4-pro,
#   but you passed qwen-vl-plus）。
VL_BASE_URL = os.getenv(
    "VL_BASE_URL",
    "https://api.deepseek.com/chat/completions",
)
VL_MODEL = os.getenv("VL_MODEL", os.getenv("QWEN_VL_MODEL", "deepseek-flash"))
VL_MODEL_FALLBACK = os.getenv("VL_MODEL_FALLBACK", "")
VL_API_KEY = (
    os.getenv("VL_API_KEY", "")
    or os.getenv("DASHSCOPE_API_KEY", "")
    or os.getenv("QWEN_API_KEY", "")
)

# ========== Dify 平台配置 ==========
DIFY_BASE_URL = os.getenv("DIFY_BASE_URL", "http://127.0.0.1/v1").rstrip("/")

# 教师上传知识抽取默认由后端直连模型；Dify 仅保留给其他可编排 AI 功能。
KNOWLEDGE_EXTRACT_ENGINE = os.getenv("KNOWLEDGE_EXTRACT_ENGINE", "deepseek").strip().lower()
DIFY_EXTRACT_FALLBACK = os.getenv("DIFY_EXTRACT_FALLBACK", "qwen").strip().lower()

# 四个工作流的 API Key（从 Dify 后台 "API 访问" 页面获取）
DIFY_WORKFLOW_KEYS = {
    "extract":       os.getenv("DIFY_EXTRACT_KEY",    "app-xxxxxxxxxxxxx"),   # 工作流1：知识点抽取
    "qa":            os.getenv("DIFY_QA_KEY",         "app-xxxxxxxxxxxxx"),   # 工作流2：RAG智能问答
    "learning_path": os.getenv("DIFY_PATH_KEY",       "app-xxxxxxxxxxxxx"),   # 工作流3：学习路径
    "lab_guide":     os.getenv("DIFY_LAB_KEY",        "app-xxxxxxxxxxxxx"),   # 工作流4：实验指导
}

# ========== Neo4j 配置 ==========
NEO4J_URI      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "12345678")

# ========== MySQL 配置 ==========
MYSQL_HOST     = os.getenv("MYSQL_HOST",     "localhost")
MYSQL_PORT     = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER     = os.getenv("MYSQL_USER",     "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "123456")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "a10_knowledge_graph")

# ========== JWT 鉴权配置 ==========
JWT_SECRET_KEY     = os.getenv("JWT_SECRET_KEY", "your-secret-key-change-in-production")
JWT_ALGORITHM      = "HS256"
JWT_EXPIRE_MINUTES = 60 * 24  # 24小时
TEACHER_REGISTRATION_CODE = os.getenv("TEACHER_REGISTRATION_CODE", "")

# 逗号分隔，例如：https://app.example.com,https://admin.example.com
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

if APP_ENV in {"production", "prod"}:
    unsafe_values = {
        "MYSQL_PASSWORD": (MYSQL_PASSWORD, "123456"),
        "NEO4J_PASSWORD": (NEO4J_PASSWORD, "12345678"),
        "JWT_SECRET_KEY": (JWT_SECRET_KEY, "your-secret-key-change-in-production"),
    }
    insecure = [name for name, (value, default) in unsafe_values.items() if value == default]
    if not TEACHER_REGISTRATION_CODE:
        insecure.append("TEACHER_REGISTRATION_CODE")
    if not QWEN_API_KEY:
        insecure.append("QWEN_API_KEY")
    if insecure:
        raise RuntimeError(f"生产环境必须设置安全配置：{', '.join(insecure)}")

# ========== 文件上传配置 ==========
UPLOAD_DIR    = os.getenv("UPLOAD_DIR", "./uploads")
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB

# ========== 语音转写配置（OpenAI Whisper）==========
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# ========== 赛题性能指标 ==========
EXTRACT_TOTAL_BUDGET = float(os.getenv("EXTRACT_TOTAL_BUDGET", "58"))
# 模型只是“解析 + 抽取”60秒总指标的一部分，为结构抽取、校验和写库预留时间。
EXTRACT_TIMEOUT = int(os.getenv("EXTRACT_MODEL_TIMEOUT", os.getenv("DIFY_EXTRACT_TIMEOUT", "50")))
DIFY_EXTRACT_MAX_CHARS = int(os.getenv("DIFY_EXTRACT_MAX_CHARS", "9000"))
EXTRACT_STAGE_TIMEOUT = int(os.getenv("EXTRACT_STAGE_TIMEOUT", "18"))
QA_TIMEOUT      = 15     # 问答超时（秒）—— 赛题要求智能问答 ≤15s
PATH_TIMEOUT    = 60     # 学习路径生成超时（秒，提示词更长，单独放宽）
MIN_ENTITIES    = 20     # 最少抽取实体数
MIN_RELATIONS   = 3      # 最少关系类型数
