"""
FastAPI 入口文件
注册路由、CORS、启动事件
启动命令：uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from routes import teacher_upload, teacher_manage
from routes import student_ai, student_data
from routes import quiz_ai, quiz_mgmt, wrong_remediation
from routes import lab, common, forum, analytics
from config import CORS_ORIGINS, UPLOAD_DIR
import asyncio
import os

app = FastAPI(
    title="A10 课程知识图谱系统 API",
    description="基于 AIGC 的课程知识图谱智能构建与学习导航系统后端接口",
    version="1.0.0"
)

# CORS 配置（允许前端跨域访问）
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
# ── 教师端 ──
app.include_router(teacher_upload.router)   # A：图谱生成与编辑
app.include_router(teacher_manage.router)   # B：课程/章节/教学管理
# ── 学生端 ──
app.include_router(student_ai.router)       # A：智能问答/学习路径/图谱浏览
app.include_router(student_data.router)     # B：标记/进度/聊天记录
# ── 做题模块 ──
app.include_router(quiz_ai.router)                # A：AI出题/批改（向后兼容）
app.include_router(quiz_ai.submission_router)     # A：提交记录查询 V2.0
app.include_router(quiz_ai.wrong_book_router)     # A：错题本查询 V2.0
app.include_router(wrong_remediation.wrong_remediation_router)    # 错题诊断与补救（独立接口）
app.include_router(wrong_remediation.student_remediation_router)  # 学生补救总览 / 图谱错题角标
app.include_router(quiz_mgmt.router)              # B：题库/试卷/错题本 CRUD
# ── 实验 & 学情 ──
app.include_router(lab.router)              # C：实验指导
app.include_router(analytics.router)        # C：学情分析
# ── 公共 & 论坛 ──
app.include_router(common.router)           # B：注册/登录/课程码加入
app.include_router(forum.router)            # B：论坛

# 挂载静态文件服务（允许前端访问上传的文件）
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.on_event("startup")
async def startup():
    """启动时初始化 Neo4j 约束"""
    from config import QWEN_API_KEY
    if lab.LAB_AI_ENGINE == "qwen" and (
        not QWEN_API_KEY or "xxxx" in QWEN_API_KEY.lower()
    ):
        print(
            "[WARN] AI实验指导未启用：请在项目根目录 .env 配置有效的 "
            "QWEN_API_KEY，然后重启后端"
        )
    from neo4j_client import init_neo4j_constraints
    # Docker 刚重启时端口可能已开放，但 Bolt 握手仍未就绪。短暂重试可以避免
    # 把启动竞态误报成 Neo4j 版本不兼容，同时不阻塞后端长期启动。
    neo4j_error = None
    for attempt in range(1, 4):
        try:
            result = init_neo4j_constraints()
            print(f"[OK] Neo4j 约束初始化完成（{result['schema_rules']} 项）")
            neo4j_error = None
            break
        except Exception as e:
            neo4j_error = e
            if attempt < 3:
                print(f"[WAIT] Neo4j Bolt 尚未就绪，1 秒后重试（{attempt}/3）")
                await asyncio.sleep(1)
    if neo4j_error is not None:
        print(f"[WARN] Neo4j 不可用，约束未初始化；后端继续启动: {neo4j_error}")
    try:
        from conversation_service import ensure_conversations_table
        ensure_conversations_table()
        print("[OK] 多轮会话表结构初始化完成")
    except Exception as e:
        print(f"[WARN] 多轮会话表结构初始化失败: {e}")
    try:
        from mysql_client import ensure_forum_extension_tables, ensure_team_feature_columns
        ensure_forum_extension_tables()
        print("[OK] 论坛收藏与附件表结构初始化完成")
        ensure_team_feature_columns()
        print("[OK] 学情、论坛与章节增量字段初始化完成")
    except Exception as e:
        print(f"[WARN] 论坛扩展表结构初始化失败: {e}")
    print(f"[OK] 上传目录: {UPLOAD_DIR}")


@app.get("/")
async def root():
    return {
        "service": "A10 课程知识图谱系统",
        "version": "1.0.0",
        "docs": "/docs",
        "status": "running"
    }
