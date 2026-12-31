"""
学生端 —— AI 智能功能接口
负责人：Person 3（AI交互与智能分析）

- 图谱浏览 + 进度染色
- 引导式智能问答（RAG）
- 个性化学习路径生成（P0 核心链路）
- 知识点详情
"""
import asyncio
import json
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Form, Query, HTTPException, Request
from fastapi.responses import JSONResponse
from routes.common import get_current_user, require_course_access, require_self_or_teacher

from mysql_client import save_chat, get_chat_history, get_connection
from services.chat_memory_retrieval import select_relevant_chat_memory
from services.qa_explanation import build_public_analysis_steps
from neo4j_client import get_graph_with_progress, get_student_node_detail
from qwen_client import chat_with_rag
from conversation_service import (
    resolve_conversation, record_message, extract_title_and_category,
    update_conversation_meta, list_conversations, get_conversation_messages,
    delete_conversation, finalize_conversation_category, close_conversation,
    clear_conversations,   # V27: 清空某课程全部会话
)
from services.learning_path_service import generate_personalized_path, complete_learning_task
from services.reverse_teaching_service import reverse_teaching_turn

# ================================================================
# V17: 智能问答轻量限流（内存滑动窗口，按 user_id）
# 防止脚本/异常客户端刷爆 LLM 配额；正常交互远达不到阈值。
# ================================================================
QA_RATE_LIMIT = 30        # 窗口内最多提问次数
QA_RATE_WINDOW = 60       # 窗口长度（秒）
QA_MAX_QUESTION_LEN = 2000  # 问题最大长度（字符）
_qa_request_log: dict = defaultdict(deque)


def _check_qa_rate_limit(user_id: int):
    """超出阈值时抛出 429。单机内存实现，重启即清零（演示场景足够）。"""
    now = time.monotonic()
    window = _qa_request_log[user_id]
    while window and now - window[0] > QA_RATE_WINDOW:
        window.popleft()
    if len(window) >= QA_RATE_LIMIT:
        raise HTTPException(
            status_code=429,
            detail=f"提问过于频繁（{QA_RATE_LIMIT}次/{QA_RATE_WINDOW}秒），请稍作休息再试。",
        )
    window.append(now)

async def require_student_resource_access(
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    user_id = request.path_params.get("user_id")
    if user_id is not None:
        require_self_or_teacher(int(user_id), current_user)
    course_id = request.path_params.get("course_id") or request.query_params.get("course_id")
    if course_id is None and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        content_type = request.headers.get("content-type", "")
        if "form" in content_type or "multipart" in content_type:
            course_id = (await request.form()).get("course_id")
    if course_id is not None:
        require_course_access(int(course_id), current_user)
    return current_user


router = APIRouter(
    prefix="/api/student",
    tags=["学生端-AI"],
    dependencies=[Depends(require_student_resource_access)],
)


# ── V14: 批量重新归类所有会话 ──
@router.post("/conversations/reclassify/{user_id}/{course_id}")
async def reclassify_conversations(user_id: int, course_id: int, force: bool = False):
    """
    V16: 对已有会话进行批量重新归类。
    - force=False: 仅对 category 为空的会话分类
    - force=True:  对所有会话重新分类并归并（修正旧的不美观类别）
    """
    from mysql_client import get_connection
    from conversation_service import normalize_category
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if force:
                # 所有会话都重新归类
                cur.execute(
                    """SELECT id FROM conversations
                       WHERE user_id = %s AND course_id = %s AND channel = 'chat'""",
                    (user_id, course_id)
                )
            else:
                cur.execute(
                    """SELECT id FROM conversations
                       WHERE user_id = %s AND course_id = %s
                       AND channel = 'chat'
                       AND (category IS NULL OR category = '')""",
                    (user_id, course_id)
                )
            rows = cur.fetchall()
    finally:
        conn.close()

    count = 0
    for r in rows:
        try:
            finalize_conversation_category(r["id"], course_id, force=force)
            count += 1
        except Exception:
            pass

    return {"reclassified": count, "total_checked": len(rows)}


# ================================================================
# 图谱浏览 + 进度染色
# ================================================================

@router.get("/graph-with-progress/{user_id}/{course_id}")
async def get_student_graph(user_id: int, course_id: int):
    """
    【P0 核心接口】获取带学生标记的图谱数据

    返回数据包含每个节点的染色信息：
    - 已掌握+考 = 绿色实线  #22C55E
    - 已掌握+不考 = 绿色虚线 #86EFAC
    - 学习中+考 = 黄色实线 #EAB308
    - 未掌握+考 = 红色实线 #EF4444
    - 未掌握+不考 = 灰色虚线 #9CA3AF
    - 未标记 = 浅灰 #D1D5DB
    """
    return get_graph_with_progress(user_id, course_id)


# ================================================================
# 引导式智能问答
# ================================================================

@router.post("/chat")
async def student_chat(
    user_id: int = Form(...),
    course_id: int = Form(...),
    question: str = Form(...),
    skip_guidance: bool = Form(False),
    topic_tag: str = Form(None),          # V2 新增：知识点标签
    thread_topic_tag: str = Form(None),   # V12 新增：历史对话线程标签（兼容旧前端）
    conversation_id: int = Form(None),    # V13 新增：继续已有会话
    force_new: bool = Form(False),        # V13 新增：强制开启新会话
    current_user: dict = Depends(get_current_user),
):
    """
    【P0 核心接口】引导式智能问答（调用 Dify 工作流2）

    V13 会话分组：
    - 后端按「完整会话」归组多轮问答，自动提取核心知识点作为类别/标题
    - 同一话题内的连续追问归入同一会话；偏离主题时自动关闭并新建会话
    - conversation_id 非空 → 继续该会话；force_new=True → 强制新建
    - 返回 conversation_id / conversation_title / conversation_category 供前端刷新侧边栏
    """
    require_self_or_teacher(user_id, current_user)
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]

    # V17: 输入校验 + 轻量限流（防脚本刷 LLM 配额）
    question = (question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题内容不能为空")
    if len(question) > QA_MAX_QUESTION_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"问题过长（{len(question)} 字符，上限 {QA_MAX_QUESTION_LEN}），请精简后再提问。",
        )
    _check_qa_rate_limit(user_id)

    # V13: 解析会话归属（同步 DB 调用放线程池，避免阻塞事件循环）
    try:
        if conversation_id and not force_new:
            conv_id = conversation_id
            is_new = False
            title_pending = False
        else:
            conv_id, is_new, title_pending = await asyncio.to_thread(
                resolve_conversation, user_id, course_id, question, force_new
            )
    except Exception as exc:
        print(f"[智能问答] 会话分组降级: {exc}")
        conv_id, is_new, title_pending = None, True, False

    # V13: 构建 AI 上下文（优先用会话内完整历史，保证多轮连贯）
    if conv_id and (conversation_id or (not is_new)):
        info = await asyncio.to_thread(
            get_conversation_messages, conv_id, user_id, course_id
        )
        meta = info.get("conversation")
        if not meta:
            raise HTTPException(status_code=404, detail="智能问答会话不存在")
        if meta.get("channel", "chat") != "chat":
            raise HTTPException(status_code=400, detail="不能在智能问答中继续实验指导会话")
        thread_rows = info.get("messages", [])
        conversation_history = []
        for r in thread_rows:
            conversation_history.append({"role": "user", "content": r["question"]})
            conversation_history.append({"role": "assistant", "content": r["answer"] or "", "guidance_step": r.get("guidance_step")})
    elif thread_topic_tag and not is_new:
        # 兼容 V12 旧 thread 机制
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT question, answer FROM chat_history
                       WHERE user_id = %s AND course_id = %s AND mode <> 'lab' AND topic_tag = %s
                       ORDER BY created_at ASC""",
                    (user_id, course_id, thread_topic_tag)
                )
                thread_rows = cur.fetchall()
        finally:
            conn.close()
        conversation_history = []
        for r in thread_rows:
            conversation_history.append({"role": "user", "content": r["question"]})
            conversation_history.append({"role": "assistant", "content": r["answer"] or "", "guidance_step": r.get("guidance_step")})
    else:
        # 新会话从空白上下文开始，不继承其他会话的引导进度或未完成问题。
        conversation_history = []

    # 旧会话只作为独立检索资料；没有明确主题时，不取旧记录。
    past_context = ""
    try:
        recent_qas = await asyncio.to_thread(get_chat_history, user_id, course_id, 50)
        past_context = select_relevant_chat_memory(question, recent_qas)
    except Exception as exc:
        print(f"[智能问答] 旧话题检索降级: {exc}")

    # 调 Dify 问答工作流（同步 requests + RAG 检索 → 线程池执行，不阻塞事件循环）
    try:
        result = await asyncio.to_thread(
            chat_with_rag,
            question=question,
            course_id=course_id,
            user_id=user_id,
            conversation_history=conversation_history,
            topic_tag=topic_tag,
            skip_guidance=skip_guidance,
            past_context=past_context,
            new_conversation=is_new,
        )
    except Exception as exc:
        print(f"[智能问答] AI 服务降级: {exc}")
        result = {
            "answer": "智能问答服务暂时不可用。你可以先查看该知识点详情或稍后重试。",
            "references": [],
            "guidance_type": "direct_answer",
            "degraded": True,
            "retrieval_method": "none",
            "related_questions": [],
            "guidance_step": None,
            "focus_node_id": "",
            "focus_node_name": "",
        }

    answer = result.get("answer", "")
    references = result.get("references", [])
    guidance_type = result.get("guidance_type", "direct_answer")
    retrieval_method = result.get("retrieval_method", "none")
    related_questions = result.get("related_questions", [])  # V18 新增：相关追问
    guidance_step = result.get("guidance_step")               # V22 新增：引导进度
    focus_node_id = result.get("focus_node_id") or ""         # V22 新增：精准图谱锚点
    focus_node_name = result.get("focus_node_name") or ""     # V22 新增：锚点名称
    analysis_steps = build_public_analysis_steps(
        question, references, retrieval_method,
        direct=guidance_type != "socratic_lead", recalled_history=bool(past_context),
    )

    # V13: 保存到会话（记录归属）。V28: 同时持久化富元数据，供会话重载还原推荐追问/图谱跳转
    if conv_id:
        try:
            await asyncio.to_thread(
                record_message, conv_id, user_id, course_id, question, answer,
                "normal", topic_tag,
                references, related_questions, guidance_type, guidance_step,
                focus_node_id, focus_node_name, retrieval_method, analysis_steps,
            )
        except Exception as exc:
            print(f"[智能问答] 消息保存失败但保留本次回答: {exc}")

    # V13: 首条消息后自动生成标题 / 类别（V14: 使用会话全部消息做 AI 分类）
    conv_title = None
    conv_category = None
    if title_pending and conv_id:
        try:
            # 取刚插入后的所有会话消息，用于 AI 分类
            info = await asyncio.to_thread(
                get_conversation_messages, conv_id, user_id, course_id
            )
            msgs = info.get("messages", [])
            all_qas = [(m["question"], m["answer"] or "") for m in msgs]
            conv_title, conv_category = await asyncio.to_thread(
                extract_title_and_category, question, answer, course_id, all_qas,
            )
            await asyncio.to_thread(
                update_conversation_meta, conv_id, conv_title, conv_category
            )
        except Exception as exc:
            print(f"[智能问答] 会话标题生成降级: {exc}")

    return {
        "question": question,
        "answer": answer,
        "analysis_steps": analysis_steps,
        "references": references,
        "guidance_type": guidance_type,
        "skip_guidance_used": skip_guidance,
        "conversation_id": conv_id,
        "conversation_title": conv_title,
        "conversation_category": conv_category,
        "is_new_conversation": is_new,
        "topic_tag": topic_tag,
        "degraded": bool(result.get("degraded", False) or conv_id is None),
        "degraded_reason": result.get("degraded_reason"),
        "retrieval_method": retrieval_method,
        "response_time_ms": result.get("response_time_ms"),
        "related_questions": related_questions,   # V18 新增：相关追问推荐
        "guidance_step": guidance_step,           # V22 新增：引导进度（引导模式多轮追踪）
        "focus_node_id": focus_node_id,           # V22 新增：跳过图谱的精准锚点 node_id
        "focus_node_name": focus_node_name,       # V22 新增：锚点名称
    }


# ================================================================
# V13 新增：会话列表 / 会话详情 / 会话删除
# ================================================================

@router.get("/conversations/{user_id}/{course_id}")
async def list_conversations_endpoint(
    user_id: int, course_id: int, limit: int = Query(50),
    channel: str = Query("chat", pattern="^(chat|lab)$"),
):
    """列出该用户在该课程下的全部会话（active 在前，按更新时间倒序）。"""
    return list_conversations(user_id, course_id, limit, channel=channel)


@router.get("/conversation/{conv_id}")
async def get_conversation_endpoint(
    conv_id: int,
    channel: str = Query("chat", pattern="^(chat|lab)$"),
    current_user: dict = Depends(get_current_user),
):
    """
    获取单个会话的全部问答（按时间升序）。
    归属校验：仅会话本人或教师可访问。
    返回 {conversation, messages[{role,content,created_at}], count}
    """
    data = get_conversation_messages(conv_id)
    if "error" in data:
        return JSONResponse(status_code=404, content=data)
    meta = data["conversation"]
    if meta.get("channel", "chat") != channel:
        return JSONResponse(status_code=404, content={"detail": "会话不存在"})
    # 归属校验：只能看自己的会话（教师可看任意）
    viewer = str(current_user["user_id"])
    if str(meta["user_id"]) != viewer and current_user.get("role") != "teacher":
        return JSONResponse(status_code=403, content={"detail": "无权访问该会话"})
    messages = []
    for m in data["messages"]:
        messages.append({
            "role": "user", "content": m["question"],
            "created_at": str(m["created_at"]),
        })
        messages.append({
            "role": "assistant", "content": m["answer"] or "",
            "created_at": str(m["created_at"]),
            # V28: 还原富元数据（推荐追问/图谱跳转链接/引导进度/检索方式）
            "references": m.get("references") or [],
            "related_questions": m.get("related_questions") or [],
            "guidance_type": m.get("guidance_type"),
            "guidance_step": m.get("guidance_step"),
            "focus_node_id": m.get("focus_node_id") or "",
            "focus_node_name": m.get("focus_node_name") or "",
            "retrieval_method": m.get("retrieval_method"),
            "analysis_steps": m.get("analysis_steps") or [],
            "offline": bool(m.get("offline")),  # 2026-09-21：还原离线知识库兜底标识
        })
    return {
        "conversation": meta,
        "messages": messages,
        "count": data["count"],
    }


@router.delete("/conversation/{conv_id}")
async def delete_conversation_endpoint(
    conv_id: int,
    channel: str = Query("chat", pattern="^(chat|lab)$"),
    current_user: dict = Depends(get_current_user),
):
    """删除会话及其全部问答记录（按会话归属校验后级联删除）。"""
    info = get_conversation_messages(conv_id)
    if "error" in info:
        return JSONResponse(status_code=404, content=info)
    meta = info["conversation"]
    if meta.get("channel", "chat") != channel:
        return JSONResponse(status_code=404, content={"detail": "会话不存在"})
    uid = int(meta["user_id"])
    cid = int(meta["course_id"])
    if str(uid) != str(current_user["user_id"]) and current_user.get("role") != "teacher":
        return JSONResponse(status_code=403, content={"detail": "无权删除该会话"})
    deleted = delete_conversation(conv_id, uid, cid)
    return {"deleted": deleted, "success": deleted > 0}


# ── V27: 清空某用户在该课程下的全部会话（按 channel 区分，实验指导=lab）──
@router.delete("/conversations/{user_id}/{course_id}")
async def clear_conversations_endpoint(
    user_id: int,
    course_id: int,
    channel: str = Query("lab", pattern="^(chat|lab)$"),
    current_user: dict = Depends(get_current_user),
):
    """清空指定用户在该课程下的全部会话及问答记录（实验指导默认清 lab 频道）。"""
    if str(user_id) != str(current_user["user_id"]) and current_user.get("role") != "teacher":
        return JSONResponse(status_code=403, content={"detail": "无权清空该用户会话"})
    deleted = clear_conversations(user_id, course_id, channel=channel)
    return {"deleted": deleted, "success": True, "channel": channel}


# ── V14: 手动关闭会话（标记为 closed + 归类）──
@router.post("/conversation/{conv_id}/close")
async def close_conversation_endpoint(
    conv_id: int,
    current_user: dict = Depends(get_current_user),
):
    """手动关闭指定会话：标记为 closed 并填充 category。"""
    info = get_conversation_messages(conv_id)
    if "error" in info:
        return JSONResponse(status_code=404, content=info)
    meta = info["conversation"]
    uid = int(meta["user_id"])
    cid = int(meta["course_id"])
    if str(uid) != str(current_user["user_id"]) and current_user.get("role") != "teacher":
        return JSONResponse(status_code=403, content={"detail": "无权操作该会话"})
    finalize_conversation_category(conv_id, cid)
    close_conversation(conv_id)
    return {"success": True, "message": "会话已关闭并归类"}


# ================================================================
# ── V20 新增：会话重命名 ──
@router.post("/conversation/{conv_id}/rename")
async def rename_conversation_endpoint(
    conv_id: int,
    title: str = Form(..., min_length=1, max_length=60),
    current_user: dict = Depends(get_current_user),
):
    """V20: 手动重命名会话标题。校验归属后写入 conversations.title。"""
    title = (title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    info = get_conversation_messages(conv_id)
    if "error" in info:
        return JSONResponse(status_code=404, content=info)
    meta = info["conversation"]
    uid = int(meta["user_id"])
    cid = int(meta["course_id"])
    if str(uid) != str(current_user["user_id"]) and current_user.get("role") != "teacher":
        return JSONResponse(status_code=403, content={"detail": "无权操作该会话"})
    update_conversation_meta(conv_id, title=title)
    return {"success": True, "title": title, "message": "会话已重命名"}


# ── V20 新增：AI 回答反馈（点赞 / 点踩 / 取消）──
# 建表（幂等）：
#   CREATE TABLE IF NOT EXISTS chat_feedback (
#     id INT AUTO_INCREMENT PRIMARY KEY,
#     user_id INT NOT NULL,
#     course_id INT NOT NULL,
#     conversation_id INT DEFAULT NULL,
#     question TEXT,
#     answer TEXT,
#     feedback ENUM('up','down') NOT NULL,
#     created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
#     UNIQUE KEY uk_user_conv_question (user_id, conversation_id, question(255))
#   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
@router.post("/chat/feedback")
async def chat_feedback(
    user_id: int = Form(...),
    course_id: int = Form(...),
    conversation_id: int = Form(None),
    question: str = Form(...),
    answer: str = Form(""),
    feedback: str = Form(..., pattern="^(up|down)$"),
    current_user: dict = Depends(get_current_user),
):
    """V20: 记录学生对某条 AI 回答的反馈；同一问题重复提交自动覆盖（upsert）。"""
    require_self_or_teacher(user_id, current_user)
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]
    question = (question or "").strip()[:2000]
    answer = (answer or "").strip()[:6000]
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """CREATE TABLE IF NOT EXISTS chat_feedback (
                     id INT AUTO_INCREMENT PRIMARY KEY,
                     user_id INT NOT NULL,
                     course_id INT NOT NULL,
                     conversation_id INT DEFAULT NULL,
                     question TEXT,
                     answer TEXT,
                     feedback ENUM('up','down') NOT NULL,
                     created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                     UNIQUE KEY uk_user_conv_question (user_id, conversation_id, question(255))
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            )
            cur.execute(
                """INSERT INTO chat_feedback (user_id, course_id, conversation_id, question, answer, feedback)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE feedback = VALUES(feedback), answer = VALUES(answer),
                       created_at = CURRENT_TIMESTAMP""",
                (user_id, course_id, conversation_id, question, answer, feedback),
            )
            conn.commit()
            return {"success": True, "feedback": feedback, "message": "感谢你的反馈！"}
    finally:
        conn.close()



# V10 新增：对话删除
# ================================================================

@router.delete("/chat/{user_id}/{course_id}")
async def delete_chat(
    user_id: int, course_id: int,
    question: str = Query(...),
    created_at: str = Query(...),
):
    """删除单条对话记录（question + created_at 定位）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """DELETE FROM chat_history
                   WHERE user_id = %s AND course_id = %s
                   AND mode <> 'lab' AND question = %s AND created_at = %s
                   LIMIT 1""",
                (user_id, course_id, question, created_at)
            )
            conn.commit()
            deleted = cur.rowcount
    finally:
        conn.close()
    return {"deleted": deleted, "success": deleted > 0}


@router.delete("/chat/by-topic/{user_id}/{course_id}")
async def delete_chat_by_topic(
    user_id: int, course_id: int,
    topic_tag: str = Query(...),
):
    """删除某个知识点分类下的所有对话"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """DELETE FROM chat_history
                   WHERE user_id = %s AND course_id = %s
                   AND mode <> 'lab' AND topic_tag = %s""",
                (user_id, course_id, topic_tag)
            )
            conn.commit()
            deleted = cur.rowcount
    finally:
        conn.close()
    return {"deleted": deleted, "success": True}


@router.delete("/chat/all/{user_id}/{course_id}")
async def delete_all_chats(user_id: int, course_id: int):
    """清空该课程的所有对话记录"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """DELETE FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab'""",
                (user_id, course_id)
            )
            conn.commit()
            deleted = cur.rowcount
    finally:
        conn.close()
    return {"deleted": deleted, "success": True}


# ================================================================
# V12 新增：获取对话线程全部消息（按 topic_tag 拉取完整对话）
# ================================================================

@router.get("/chat-thread/{user_id}/{course_id}")
async def get_chat_thread(
    user_id: int, course_id: int,
    topic_tag: str = Query(...),
):
    """
    V12: 获取某个对话线程的全部消息（按 topic_tag 分组）
    用于点击历史对话后加载完整上下文，支持继续对话。
    返回按时间升序排列的所有 Q&A 对。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab' AND topic_tag = %s
                   ORDER BY created_at ASC""",
                (user_id, course_id, topic_tag)
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    messages = [
        {
            "question": r["question"],
            "answer": r["answer"],
            "mode": r["mode"],
            "topic_tag": r["topic_tag"],
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]
    return {"topic_tag": topic_tag, "messages": messages, "count": len(messages)}


# ================================================================
# V11 新增：获取单条对话详情（用于历史查看）
# ================================================================

@router.get("/chat-detail/{user_id}/{course_id}")
async def get_chat_detail(
    user_id: int, course_id: int,
    question: str = Query(...),
    created_at: str = Query(...),
):
    """获取单条历史对话的完整内容（不触发 AI 重新回答）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s
                   AND mode <> 'lab' AND question = %s AND created_at = %s
                   LIMIT 1""",
                (user_id, course_id, question, created_at)
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return {"error": "对话记录不存在"}
    return {
        "question": row["question"],
        "answer": row["answer"],
        "mode": row["mode"],
        "topic_tag": row["topic_tag"],
        "created_at": str(row["created_at"]),
    }


# ================================================================
# V12.1 新增：获取带 id 的历史记录列表（前端左侧点击使用）
# ================================================================

@router.get("/chat-records/{user_id}/{course_id}")
async def get_chat_records(
    user_id: int, course_id: int,
    limit: int = Query(50),
):
    """
    返回包含主键 id 的历史记录列表。
    由于 /chat-history 不返回 id，前端无法精确定位某条记录，
    因此新增此接口供 ChatPage 使用。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab'
                   ORDER BY created_at DESC LIMIT %s""",
                (user_id, course_id, limit)
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    return [
        {
            "id": r["id"],
            "question": r["question"],
            "answer": r["answer"],
            "mode": r["mode"],
            "topic_tag": r["topic_tag"],
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


# ================================================================
# V12.1 新增：按 chat_id 获取完整对话线程（修复未归类对话无法加载）
# ================================================================

@router.get("/chat/{chat_id}")
async def get_chat_record(
    chat_id: int,
    user_id: int = Query(...),
    course_id: int = Query(...),
    current_user: dict = Depends(get_current_user),
):
    """
    根据记录 id 获取完整对话线程。
    - 如果该记录已有 topic_tag，返回同 topic_tag 下全部消息；
    - 如果 topic_tag 为空（未归类），则自动生成 `thread_{chat_id}` 标签并更新原记录，
      使该条未归类对话也能拥有独立线程，支持继续对话。
    返回格式符合用户预期：{id, topic_tag, created_at, messages[{role, content, created_at}], count}
    """
    require_self_or_teacher(user_id, current_user)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE id = %s AND user_id = %s AND course_id = %s AND mode <> 'lab'
                   LIMIT 1""",
                (chat_id, user_id, course_id)
            )
            row = cur.fetchone()
            if not row:
                return {"error": "对话记录不存在"}

            tag = row["topic_tag"]
            # 未归类记录：分配独立线程标签并持久化
            if tag is None:
                tag = f"thread_{chat_id}"
                cur.execute(
                    "UPDATE chat_history SET topic_tag = %s WHERE id = %s AND mode <> 'lab'",
                    (tag, chat_id)
                )
                conn.commit()

            # 拉取该线程全部消息
            cur.execute(
                """SELECT question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab' AND topic_tag = %s
                   ORDER BY created_at ASC""",
                (user_id, course_id, tag)
            )
            thread_rows = cur.fetchall()
    finally:
        conn.close()

    messages = []
    for r in thread_rows:
        messages.append({
            "role": "user",
            "content": r["question"],
            "created_at": str(r["created_at"]),
        })
        messages.append({
            "role": "assistant",
            "content": r["answer"] or "",
            "created_at": str(r["created_at"]),
        })

    return {
        "id": chat_id,
        "topic_tag": tag,
        "created_at": str(row["created_at"]),
        "messages": messages,
        "count": len(messages),
    }


# ================================================================
# 个性化学习路径生成（P0 核心链路）
# ================================================================

@router.post("/learning-path")
async def generate_learning_path(
    user_id: int = Form(...),
    course_id: int = Form(...),
    mode: str = Form("auto"),      # 前端统一一键生成；旧模式值仅作接口兼容
    learning_goal: str = Form("学习课程内容"),  # 工作流③新增：学习目标
    daily_minutes: int = Form(120),
    max_steps: int = Form(7),
    adjust_instruction: str = Form(None),
    current_path: str = Form(None),
    exam_date: str = Form(None),
    target_score: int = Form(None),
    plan_days: int = Form(1),
    current_user: dict = Depends(get_current_user),
):
    """
    基于知识图谱硬前置约束和学生多源证据生成可解释路径。

    核心排序由确定性规划器完成；自然语言调整仅改变模式、预算和权重，
    不允许绕过前置关系。响应同时保留旧字段与 camelCase 字段，兼容现有前端。
    """
    require_self_or_teacher(user_id, current_user)
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]
    if daily_minutes < 10 or daily_minutes > 480:
        raise HTTPException(status_code=400, detail="每日学习时间必须在10到480分钟之间")
    if max_steps < 1 or max_steps > 20:
        raise HTTPException(status_code=400, detail="路径步骤数必须在1到20之间")
    try:
        parsed_path = json.loads(current_path) if current_path else []
        if not isinstance(parsed_path, list):
            parsed_path = []
    except (TypeError, json.JSONDecodeError):
        parsed_path = [item.strip() for item in (current_path or "").split(",") if item.strip()]

    try:
        result = generate_personalized_path(
            user_id=user_id,
            course_id=course_id,
            mode=mode,
            learning_goal=learning_goal,
            budget_minutes=daily_minutes,
            max_steps=max_steps,
            current_path=parsed_path,
            adjustment_instruction=adjust_instruction,
            exam_date=exam_date,
            target_score=target_score,
            plan_days=plan_days,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"学习路径生成失败: {exc}") from exc

    path = result.get("path", [])
    estimates = result.get("estimated_time", {})
    highlights = result.get("highlight_nodes", [])
    response = {
        "pathId": result.get("path_id"),
        "mode": result.get("mode", mode),
        "learningGoal": learning_goal,
        "learningPath": path,
        "steps": result.get("steps", []),
        "reasons": result.get("reasons", {}),
        "estimatedMinutes": estimates,
        "highlightNodes": highlights,
        "summary": result.get("summary", "请根据推荐路径有序学习。"),
        "confidence": result.get("confidence", 0),
        "totalEstimatedMinutes": result.get("total_estimated_minutes", 0),
        "warnings": result.get("warnings", []),
        "changes": result.get("changes", []),
        "profileSummary": result.get("profile_summary", {}),
        "decisionMap": result.get("decision_map", {}),
        "studySchedule": result.get("study_schedule", []),
        "algorithmDetails": result.get("algorithm_details", {}),
        "validation": result.get("validation", {}),
        "intentInterpretation": result.get("intent_interpretation", {}),
        "comparison": result.get("comparison", {}),
        "examContext": result.get("exam_context", {}),
        # 向后兼容旧调用方
        "learning_goal": learning_goal,
        "learning_path": path,
        "estimated_minutes": estimates,
        "highlight_nodes": highlights,
    }
    return response


@router.post("/learning-path/task/complete")
async def complete_path_task(
    user_id: int = Form(...),
    course_id: int = Form(...),
    node_id: str = Form(...),
    task_type: str = Form(...),
    total_questions: int = Form(...),
    correct_count: int = Form(...),
    actual_minutes: int = Form(0),
    path_id: str = Form(None),
    mode: str = Form("normal"),
    learning_goal: str = Form("学习课程内容"),
    daily_minutes: int = Form(120),
    current_path: str = Form("[]"),
    exam_date: str = Form(None),
    target_score: int = Form(None),
    plan_days: int = Form(1),
    current_user: dict = Depends(get_current_user),
):
    """接收路径任务结果，服务端判定达标/补救并返回重新规划后的路径。"""
    require_self_or_teacher(user_id, current_user)
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]
    try:
        parsed_path = json.loads(current_path or "[]")
        if not isinstance(parsed_path, list):
            parsed_path = []
        outcome = complete_learning_task(
            user_id=user_id, course_id=course_id, node_id=node_id,
            task_type=task_type, total_questions=total_questions,
            correct_count=correct_count, actual_minutes=actual_minutes,
            path_id=path_id, mode=mode, learning_goal=learning_goal,
            budget_minutes=daily_minutes, current_path=parsed_path,
            exam_date=exam_date, target_score=target_score, plan_days=plan_days,
        )
        # 任务页完成后会把这份结果直接带回路径页。统一为前端使用的
        # camelCase 契约，避免再次请求时丢失刚刚产生的自适应调整。
        replanned = outcome.get("replanned") or {}
        outcome["replanned"] = {
            "pathId": replanned.get("path_id"),
            "mode": replanned.get("mode", mode),
            "learningGoal": learning_goal,
            "learningPath": replanned.get("path", []),
            "steps": replanned.get("steps", []),
            "reasons": replanned.get("reasons", {}),
            "estimatedMinutes": replanned.get("estimated_time", {}),
            "highlightNodes": replanned.get("highlight_nodes", []),
            "summary": replanned.get("summary", "已根据本次结果更新学习路径。"),
            "confidence": replanned.get("confidence", 0),
            "totalEstimatedMinutes": replanned.get("total_estimated_minutes", 0),
            "warnings": replanned.get("warnings", []),
            "changes": replanned.get("changes", []),
            "profileSummary": replanned.get("profile_summary", {}),
            "decisionMap": replanned.get("decision_map", {}),
            "studySchedule": replanned.get("study_schedule", []),
            "algorithmDetails": replanned.get("algorithm_details", {}),
            "examContext": replanned.get("exam_context", {}),
        }
        return outcome
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"学习任务完成回调失败: {exc}") from exc


@router.post("/learning-path/task/questions")
async def ensure_path_task_questions(
    course_id: int = Form(...),
    node_id: str = Form(...),
    node_name: str = Form(...),
    task_type: str = Form("diagnostic"),
    count: int = Form(5),
):
    """确保路径任务有足够题目：教师题库 → AIGC补题 → 本地安全模板。"""
    from mysql_client import list_questions, create_question
    from quiz_service import ai_generate_and_save

    count = max(3, min(int(count), 10))
    data = list_questions(course_id=course_id, node_id=node_id, page=1, page_size=count)
    items = data.get("items", []) if isinstance(data, dict) else data
    source = "question_bank"
    generation_error = None
    if len(items) < count:
        try:
            saved = ai_generate_and_save(
                course_id=course_id, knowledge_points=node_name,
                question_types="choice,true_false", difficulty="mixed",
                count=count - len(items), created_by=None, node_ids=[node_id],
            )
            source = "aigc" if saved else "fallback"
        except Exception as exc:
            generation_error = f"{type(exc).__name__}: {str(exc)[:180]}"
            print(f"[路径任务出题] AI补题失败 node={node_id}: {generation_error}")
            source = "fallback"
        data = list_questions(course_id=course_id, node_id=node_id, page=1, page_size=count)
        items = data.get("items", []) if isinstance(data, dict) else data

    fallback_templates = [
        (f"学习“{node_name}”时，结合概念解释和实际练习比只记结论更有助于掌握。", "正确",
         "理解、解释和练习共同构成可靠的学习证据。"),
        (f"如果对“{node_name}”连续答错，应先检查前置知识并降低练习难度。", "正确",
         "连续失败时应切换补救策略，而不是机械重复。"),
        (f"只要阅读过一次“{node_name}”，就可以永久认为已经稳定掌握。", "错误",
         "稳定掌握需要练习证据和间隔复习验证。"),
        (f"“{node_name}”的学习结果可以通过正确率、错题和独立完成情况共同评估。", "正确",
         "多源证据比单次自评更可靠。"),
        (f"复习“{node_name}”时不需要关注之前的错误原因。", "错误",
         "分析历史错误能够提升补救学习的针对性。"),
    ]
    while len(items) < count:
        stem, answer, analysis = fallback_templates[len(items) % len(fallback_templates)]
        create_question(
            course_id=course_id, qtype="true_false", stem=stem, answer=answer,
            options=["正确", "错误"], analysis=analysis, difficulty="easy",
            source="ai", node_ids=[node_id],
        )
        source = "fallback"
        data = list_questions(course_id=course_id, node_id=node_id, page=1, page_size=count)
        items = data.get("items", []) if isinstance(data, dict) else data
    public_items = []
    for item in items[:count]:
        safe_item = dict(item)
        # MySQL stores options as JSON text. Return a real array so Vue does
        # not iterate over its characters as separate answer choices.
        options = safe_item.get("options")
        if isinstance(options, str):
            try:
                options = json.loads(options)
            except (json.JSONDecodeError, TypeError):
                options = None
        if options is not None and not isinstance(options, list):
            options = None
        if safe_item.get("type") == "choice" and (
            not options or len(options) < 2 or
            any(not isinstance(option, str) or not option.strip() for option in options)
        ):
            raise HTTPException(status_code=502, detail="题目选项格式不正确，请教师复核后再练习。")
        safe_item["options"] = options
        safe_item.pop("answer", None)
        safe_item.pop("analysis", None)
        public_items.append(safe_item)
    return {
        "items": public_items,
        "count": len(public_items),
        "source": source,
        "aiAvailable": generation_error is None,
    }


@router.get("/learning-path/node-insight/{user_id}/{course_id}/{node_id}")
async def get_path_node_insight(user_id: int, course_id: int, node_id: str):
    """返回当前知识点的错因画像、代表错题和重复错误情况。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT wb.id,wb.wrong_count,wb.last_wrong_at,q.id AS question_id,
                          q.stem,q.type,q.difficulty,q.analysis,
                          (SELECT s.ai_feedback FROM submissions s
                           WHERE s.user_id=%s AND s.question_id=q.id AND s.is_correct=0
                           ORDER BY s.submitted_at DESC LIMIT 1) AS feedback
                   FROM wrong_book wb
                   JOIN questions q ON q.id=wb.question_id
                   JOIN question_kp_tags t ON t.question_id=q.id
                   WHERE wb.user_id=%s AND wb.course_id=%s AND t.node_id=%s
                   ORDER BY wb.wrong_count DESC,wb.last_wrong_at DESC LIMIT 5""",
                (user_id, user_id, course_id, node_id),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    type_names = {"choice": "概念辨析", "fill_blank": "关键记忆",
                  "true_false": "概念判断", "short_answer": "理解表达"}
    causes = []
    for row in rows:
        label = type_names.get(row.get("type"), "知识应用")
        if int(row.get("wrong_count") or 0) >= 2:
            label += "（重复错误）"
        if label not in causes:
            causes.append(label)
    return {
        "wrongCount": sum(int(row.get("wrong_count") or 0) for row in rows),
        "repeatedCount": sum(1 for row in rows if int(row.get("wrong_count") or 0) >= 2),
        "causeTags": causes[:4],
        "examples": [{"questionId": row["question_id"], "stem": row.get("stem"),
                      "wrongCount": row.get("wrong_count"), "feedback": row.get("feedback"),
                      "difficulty": row.get("difficulty")} for row in rows[:3]],
    }


# ================================================================
# V2 新增：知识点详情
# ================================================================

@router.get("/node-detail/{course_id}/{node_id}")
async def get_node_detail_route(course_id: int, node_id: str):
    """
    知识点详情（图谱悬浮框用）
    返回：基本信息 + 关联关系 + 掌握状态
    """
    detail = get_student_node_detail(course_id, node_id)
    if not detail:
        return {"error": "知识点不存在"}
    return detail


@router.post("/learning-path/reverse-teaching")
async def reverse_teaching(
    course_id: int = Form(...),
    node_id: str = Form(...),
    answer: str = Form(""),
    history: str = Form("[]"),
):
    """AI扮演学生围绕当前路径节点提问，并返回可跳转的薄弱关联知识点。"""
    try:
        parsed = json.loads(history or "[]")
        if not isinstance(parsed, list):
            parsed = []
    except (TypeError, json.JSONDecodeError):
        parsed = []
    try:
        return await __import__("asyncio").to_thread(
            reverse_teaching_turn, course_id, node_id, answer, parsed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
