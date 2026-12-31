"""
Dify 平台统一调用封装
封装所有对 Dify 的 HTTP 调用（8个工作流），统一 Bearer 鉴权。
前端无任何直接访问 Dify 的权限，所有密钥仅在后端持有。

工作流清单（对齐团队分工文档 Table 8）：
  ① extract       — 知识点抽取
  ② qa            — RAG 智能问答
  ③ learning_path — 学习路径生成
  ④ lab_guide     — 实验指导
  ⑤ quiz_gen      — 题目生成
  ⑥ grade         — AI 批改
  ⑦ analytics     — 学情分析
  ⑧ exam_gen      — 试卷生成

注意：工作流 5-8 的 API Key 从环境变量读取，config.py 中暂未定义。
      部署 Dify 工作流后设置对应环境变量即可启用。
"""
import os
import json
import requests
from config import DIFY_BASE_URL, DIFY_WORKFLOW_KEYS, EXTRACT_TIMEOUT, QA_TIMEOUT, PATH_TIMEOUT


# 工作流 5-8 的 API Key 补充配置（config.py 中暂未定义，从环境变量读取）
_SUPPLEMENTARY_KEYS = {
    "quiz_gen":  os.getenv("DIFY_QUIZ_GEN_KEY",  "app-xxxxxxxxxxxxx"),   # 工作流5：题目生成
    "grade":     os.getenv("DIFY_GRADE_KEY",     "app-xxxxxxxxxxxxx"),   # 工作流6：AI批改
    "analytics": os.getenv("DIFY_ANALYTICS_KEY", "app-xxxxxxxxxxxxx"),   # 工作流7：学情分析
    "exam_gen":  os.getenv("DIFY_EXAM_GEN_KEY",  "app-xxxxxxxxxxxxx"),   # 工作流8：试卷生成
}


def _get_api_key(workflow_name: str) -> str:
    """获取工作流 API Key，优先从 config.DIFY_WORKFLOW_KEYS，其次从补充配置"""
    key = DIFY_WORKFLOW_KEYS.get(workflow_name, "")
    if key and not key.startswith("app-xxx"):
        return key
    return _SUPPLEMENTARY_KEYS.get(workflow_name, "app-xxxxxxxxxxxxx")


# ============================================================
# 通用请求函数
# ============================================================

def _call_dify_workflow(workflow_name: str, inputs: dict,
                         timeout: int = 60, files: list = None) -> dict:
    """
    Dify 工作流通用调用函数

    Args:
        workflow_name: "extract" | "qa" | "learning_path" | "lab_guide" | "quiz_gen" | "grade" | "analytics" | "exam_gen"
        inputs: 工作流入参
        timeout: 超时秒数
        files: 可选，文件列表（用于多模态）

    Returns:
        Dify 返回的 outputs 字典
    """
    api_key = _get_api_key(workflow_name)
    if not api_key or api_key.startswith("app-xxx"):
        raise ValueError(f"未找到工作流 '{workflow_name}' 的有效 API Key，请在环境变量中配置")

    url = f"{DIFY_BASE_URL.rstrip('/')}/workflows/run"
    headers = {
        "Authorization": f"Bearer {api_key}",
    }

    # 有文件用 multipart，无文件用 JSON
    if files:
        response = requests.post(
            url,
            data={"inputs": str(inputs)},
            files=files,
            headers={"Authorization": headers["Authorization"]},
            timeout=timeout
        )
    else:
        headers["Content-Type"] = "application/json"
        payload = {
            "inputs": inputs,
            "response_mode": "blocking",
            "user": "a10-backend-server"
        }
        response = requests.post(url, json=payload, headers=headers, timeout=timeout)

    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        detail = response.text[:500] if response.text else str(exc)
        raise RuntimeError(
            f"Dify 工作流 {workflow_name!r} 调用失败 "
            f"(HTTP {response.status_code}): {detail}"
        ) from exc

    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Dify 工作流 {workflow_name!r} 返回了非 JSON 响应: {response.text[:300]}"
        ) from exc

    if result.get("data", {}).get("status") == "failed":
        raise RuntimeError(
            f"Dify 工作流 {workflow_name!r} 执行失败: "
            f"{result['data'].get('error') or '未提供错误信息'}"
        )

    # Dify 返回结构: {"data": {"outputs": {...}}}
    if result.get("data") and result["data"].get("outputs"):
        return result["data"]["outputs"]
    return result


# ============================================================
# 工作流1：知识点抽取（整个系统的起点）
# ============================================================

def extract_knowledge(document_text: str, course_name: str, timeout: int | None = None) -> dict:
    """
    调用 Dify 工作流1 —— 知识点抽取（V4增强版）

    输入：文档纯文本 + 课程名称
    输出：{"nodes": [...], "relations": [...]}

    后端拿到结果后的处理链：
    1. 从 Dify outputs 的 result_true / result_false / final_result 中提取 JSON
    2. json_cleaner 清洗（去多余文字、修 JSON 格式）
    3. 交给后端证据校验器核验实体和关系
    4. 写入 Neo4j
    """
    from utils.json_cleaner import clean_json

    inputs = {
        "document_text": document_text,
        "course_name": course_name
    }

    raw_output = _call_dify_workflow("extract", inputs, timeout=timeout or EXTRACT_TIMEOUT)

    # ---------- V4 工作流输出格式适配 ----------
    # 新工作流输出结构：
    #   成功: {"result_true": "{\"status\":\"success\",\"nodes\":[...],\"relations\":[...]}", "result_false": null}
    #   失败: {"result_true": null, "result_false": "{\"status\":\"error\",\"nodes\":[],\"relations\":[]}"}
    # result_true / result_false 均为 JSON 字符串，需二次解析
    def _parse_workflow_output(raw: dict) -> str:
        """从新工作流输出中提取内层 JSON 文本，优先取成功路径"""
        # 优先取 result_true（成功路径）
        for key in ("result_true", "result_false", "final_result"):
            val = raw.get(key)
            if val and isinstance(val, str):
                try:
                    inner = json.loads(val)
                    # 内层也可能是 JSON 字符串（双重编码）
                    if isinstance(inner, str):
                        inner = json.loads(inner)
                    if isinstance(inner, dict) and "nodes" in inner:
                        if inner.get("status") == "error":
                            raise RuntimeError(
                                f"知识点抽取质量不足: {inner.get('error', '未知错误')}"
                            )
                        return json.dumps(inner, ensure_ascii=False)
                except (json.JSONDecodeError, TypeError):
                    return val
                except RuntimeError:
                    raise  # 重新抛出质量错误
        return ""

    # 优先按新格式解析，失败则走旧兼容逻辑
    raw_text = _parse_workflow_output(raw_output)

    if not raw_text:
        # 旧版兼容：Dify 输出通常在 outputs.text 或 outputs.result 中
        if isinstance(raw_output.get("nodes"), list):
            raw_text = json.dumps(raw_output, ensure_ascii=False)
        else:
            raw_text = (
                raw_output.get("text")
                or raw_output.get("result")
                or raw_output.get("output")
                or raw_output.get("final_result")
                or json.dumps(raw_output, ensure_ascii=False)
            )
            if not isinstance(raw_text, str):
                raw_text = json.dumps(raw_text, ensure_ascii=False)

    # 清洗 JSON
    result = clean_json(raw_text)

    # 验证最低要求
    nodes = result.get("nodes", [])
    relations = result.get("relations", [])
    if not isinstance(nodes, list) or not isinstance(relations, list):
        raise ValueError("Dify 知识抽取结果必须包含数组字段 nodes 和 relations")
    if len(nodes) < 20:
        print(f"[WARN] 抽取实体数量 {len(nodes)} < 20")
    # 不再要求至少三种关系；强行追求类型多样性会诱发无证据关系。

    return result


# ============================================================
# 工作流2：RAG 智能问答（含引导式对话）
# ============================================================

def chat_with_rag(question: str, course_id: int,
                   user_id: int, conversation_history: list = None) -> dict:
    """
    调用 Dify 工作流2 —— RAG智能问答（引导式）

    输入：学生问题 + 课程ID + 知识库ID + 对话历史
    输出：{"answer": "...", "references": [...], "guidance_type": "..."}

    guidance_type 取值：
    - "socratic_lead"   : 反问引导
    - "experiment_hint" : 实验提示
    - "direct_answer"   : 直接给答案（带引用）
    """
    from mysql_client import get_course_kb_id, get_study_progress_summary

    kb_id = get_course_kb_id(course_id)
    student_context = get_study_progress_summary(user_id, course_id)

    inputs = {
        "question": question,
        "course_id": str(course_id),
        "knowledge_base_id": kb_id,
        "conversation_history": conversation_history or [],
        "student_context": student_context
    }

    return _call_dify_workflow("qa", inputs, timeout=QA_TIMEOUT)


# ============================================================
# 工作流3：学习路径生成
# ============================================================

def generate_learning_path(graph_text: str, user_memory: str,
                           learning_goal: str = "学习课程内容",
                           mode: str = "normal") -> dict:
    """
    调用 Dify 工作流③ —— 个性化学习路径生成

    这是 "标记 → AI记忆 → 路径" 链路的终点。

    入参由调用方（routes/student_ai.py）构建：
    1. graph_text: 从 Neo4j 查全部知识点+关系文本
    2. user_memory: 从 Neo4j 标注 + MySQL 记忆拼成的学生学习状态
    3. learning_goal: 学习目标，如 "备考期末考试" / "学习课程内容"
    4. mode: "normal" / "exam" / "weakness" / "explore"

    返回（5 字段）：{"path", "reasons", "estimated_time", "highlight_nodes", "summary"}
    """
    inputs = {
        "graph_text": graph_text,
        "user_memory": user_memory,
        "learning_goal": learning_goal,
        "mode": mode,
    }

    try:
        raw = _call_dify_workflow("learning_path", inputs, timeout=PATH_TIMEOUT)
    except Exception as e:
        print(f"[Dify 学习路径] 调用失败: {e}")
        return {
            "path": [], "reasons": {},
            "estimated_time": {}, "highlight_nodes": [],
            "summary": f"学习路径生成失败: {str(e)[:100]}"
        }

    # 标准化输出：确保 5 个字段齐全
    return {
        "path": raw.get("path") or [],
        "reasons": raw.get("reasons") or {},
        "estimated_time": raw.get("estimated_time") or {},
        "highlight_nodes": raw.get("highlight_nodes") or [],
        "summary": raw.get("summary") or "请根据推荐路径有序学习，遇到困难可随时提问。",
    }


# ============================================================
# 工作流4：实验指导（含双命令对照）
# ============================================================

def get_lab_guidance(topology_desc: str, question: str,
                      platform: str, image_base64: str = None) -> dict:
    """
    调用 Dify 工作流4 —— 实验指导（含 Cisco/华为 双命令对照）

    Args:
        topology_desc: 拓扑描述文本（由 lab_parser 生成）
        question: 学生问题
        platform: "pt"（Cisco Packet Tracer）或 "ensp"（华为 eNSP）
        image_base64: 可选，截图 base64（多模态输入）

    Returns:
        {"steps": [...], "cisco_commands": [...], "huawei_commands": [...],
         "verification": "ping 192.168.1.2", "corrections": [...]}
    """
    inputs = {
        "topology_description": topology_desc,
        "question": question,
        "platform": platform,
    }

    files = None
    if image_base64:
        files = [("image", ("screenshot.png", image_base64, "image/png"))]

    return _call_dify_workflow("lab_guide", inputs, timeout=QA_TIMEOUT, files=files)


# ============================================================
# 工作流5：题目生成（与 qwen_client.generate_quiz_questions 签名对齐）
# ============================================================

def generate_quiz_questions(knowledge_points: str, question_types: str = "choice",
                             difficulty: str = "mixed", count: int = 5,
                             course_context: str = "") -> dict:
    """
    调用 Dify 工作流5 —— AI 出题

    输入：知识点信息 + 题型 + 难度 + 数量
    输出：{"questions": [{"type", "stem", "options", "answer", "analysis", ...}]}
    """
    from utils.json_cleaner import clean_json

    inputs = {
        "knowledge_points": knowledge_points,
        "question_types": question_types,
        "difficulty": difficulty,
        "count": str(count),
        "course_context": course_context or "无特定背景",
    }

    raw_output = _call_dify_workflow("quiz_gen", inputs, timeout=QA_TIMEOUT)
    raw_text = raw_output.get("text") or raw_output.get("result") or str(raw_output)

    try:
        result = clean_json(raw_text)
        return {"questions": result.get("questions", [])}
    except Exception:
        return {"questions": [], "raw": raw_text}


def generate_questions(knowledge_points: str, question_types: list,
                        difficulty: str = "mixed", count: int = 5,
                        course_context: str = "") -> dict:
    """
    AI 生成题目 —— 符合设计文档 4.5 节签名（与 qwen_client.generate_questions 一致）
    输入 question_types 为 list[str]，内部转为逗号分隔字符串
    """
    return generate_quiz_questions(
        knowledge_points=knowledge_points,
        question_types=",".join(question_types),
        difficulty=difficulty,
        count=count,
        course_context=course_context,
    )


# ============================================================
# 工作流6：AI 批改（与 qwen_client.grade_answer 签名对齐）
# ============================================================

def grade_answer(question: str, student_answer: str,
                  grading_rules: str = "") -> dict:
    """
    调用 Dify 工作流6 —— AI 批改

    输入：
      - question: 题目 JSON 字符串（含 type/stem/answer）
      - student_answer: 学生提交的答案文本
      - grading_rules: 评分规则（可选）
    输出：{"is_correct": bool, "score": int, "feedback": str, "suggestion": str}
    """
    import json
    from utils.json_cleaner import clean_json

    try:
        q = json.loads(question)
    except (json.JSONDecodeError, TypeError):
        return {
            "is_correct": False, "score": 0,
            "feedback": "题目数据解析失败，请检查题目格式", "suggestion": "",
        }

    inputs = {
        "question_type": q.get("type", "") or q.get("question_type", ""),
        "stem": q.get("stem", "") or q.get("question", "") or q.get("content", ""),
        "answer": q.get("answer", "") or q.get("correct_answer", ""),
        "student_answer": student_answer,
        "grading_rules": grading_rules or "按标准答案判断",
    }

    raw_output = _call_dify_workflow("grade", inputs, timeout=QA_TIMEOUT)
    raw_text = raw_output.get("text") or raw_output.get("result") or str(raw_output)

    try:
        result = clean_json(raw_text)
        return {
            "is_correct": result.get("is_correct", False),
            "score": result.get("score", 0),
            "feedback": result.get("feedback", ""),
            "suggestion": result.get("suggestion", ""),
        }
    except Exception:
        return {"is_correct": False, "score": 0, "feedback": raw_text, "suggestion": ""}


# ============================================================
# 工作流7：学情分析（与 qwen_client.analyze_learning 签名对齐）
# ============================================================

def analyze_learning(user_id: int = None, course_id: int = None,
                      submission_history: str = "", marking_status: str = "",
                      query_type: str = "student_report") -> dict:
    """
    调用 Dify 工作流7 —— 学情分析

    输入：学生做题记录 + 标记状态 + 查询类型
    输出格式（按 query_type 不同）：
      - student_report: {mastery_level, weak_points, strengths, study_advice, summary}
      - teacher_analytics: {class_mastery, weak_topics, student_ranking, teaching_suggestion}
      - teaching_suggestion: {key_issues, suggested_methods, suggested_materials}
    """
    from utils.json_cleaner import clean_json

    inputs = {
        "user_id": str(user_id) if user_id else "N/A",
        "course_id": str(course_id) if course_id else "N/A",
        "submission_history": submission_history or "暂无做题记录",
        "marking_status": marking_status or "暂无标记数据",
        "query_type": query_type,
    }

    raw_output = _call_dify_workflow("analytics", inputs, timeout=QA_TIMEOUT)
    raw_text = raw_output.get("text") or raw_output.get("result") or str(raw_output)

    try:
        return clean_json(raw_text)
    except Exception:
        return {"summary": raw_text}


# ============================================================
# 工作流8：试卷生成（与 qwen_client.generate_exam 签名对齐）
# ============================================================

def generate_exam(knowledge_nodes: str, question_type_config: str,
                   total_score: int = 100, difficulty_config: str = "",
                   exam_title: str = "综合测试", generate_new: bool = True) -> dict:
    """
    调用 Dify 工作流8 —— AI 组卷

    输入：知识点范围 + 题型配置 + 总分 + 难度分布
    输出：{exam_title, total_score, questions: [...], score_summary: {...}}
    """
    from utils.json_cleaner import clean_json

    inputs = {
        "exam_title": exam_title,
        "knowledge_nodes": knowledge_nodes,
        "question_type_config": question_type_config,
        "total_score": str(total_score),
        "difficulty_config": difficulty_config or '{"easy":0.3,"medium":0.5,"hard":0.2}',
        "generate_new": str(generate_new).lower(),
    }

    raw_output = _call_dify_workflow("exam_gen", inputs, timeout=PATH_TIMEOUT)
    raw_text = raw_output.get("text") or raw_output.get("result") or str(raw_output)

    try:
        return clean_json(raw_text)
    except Exception:
        return {
            "exam_title": exam_title, "total_score": total_score,
            "questions": [], "score_summary": {}, "raw": raw_text,
        }
