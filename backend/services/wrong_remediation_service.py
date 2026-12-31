# -*- coding: utf-8 -*-
"""错题诊断与补救服务（WrongAnswerRemediationService）。

设计依据：《错题驱动学习闭环设计方案》V1.0（2026-09-10）8.1 节。

三条纪律：

- **D1 单一数据源**：诊断结果、补救状态只由本服务写入，其余模块只读。
  ``knowledge_state`` 仍由学习路径服务按统一证据聚合写入，本服务不直接写该表，
  避免出现两个写入方。
- **D2 接口隔离**：不改动既有错题列表 / 重做接口的函数签名与返回结构。
- **D3 状态可分级**：原题重做正确只算「已订正」；必须 ≥3 道变式题且正确率 ≥80%
  才升为「临时通过」；临时通过 24h 后开放间隔复测，复测全对才记为「稳定掌握」，
  复测出错回流为「待重新补救」并提高补救等级。

所有 AI 能力都必须可降级：AI 不可用时回落到规则结果或题库/模板题，不向调用方抛错。
"""

from __future__ import annotations

import json
import traceback
import uuid
from datetime import datetime, timedelta
from typing import Any, Iterable

MODEL_VERSION = "wrong-remediation-v1"

# ---- D3 达标判定：与 learning_path_service.complete_learning_task 保持同一口径 ----
MIN_REMEDIATION_QUESTIONS = 3
REMEDIATION_PASS_RATE = 0.8
#: 低于该置信度时前端提示「AI 推断，仅供参考」
LOW_CONFIDENCE = 0.6

# ---- 间隔复测（设计方案 6.2 后半 + 7.1 状态机收尾）----
#: 临时通过后间隔多久开放复测
RETEST_DELAY_HOURS = 24
#: 复测至少完成的题数（从补救包已有题目中重新作答）
RETEST_MIN_QUESTIONS = 2

#: 8 类错因（设计方案 4.2 节）
ERROR_TYPES = (
    "概念不清",
    "相近概念混淆",
    "前置知识缺失",
    "条件遗漏",
    "公式或计算错误",
    "审题错误",
    "重复性错误",
    "暂时无法判断",
)

#: 规则层可判定的错因（语义类错因交由 AI 层判定）
RULE_ERROR_TYPE_BY_QUESTION_TYPE = {
    "choice": "相近概念混淆",
    "fill_blank": "条件遗漏",
    "true_false": "概念不清",
    "short_answer": "暂时无法判断",
}

RULE_DIAGNOSIS_TEMPLATE = {
    "相近概念混淆": "选择题作答错误，通常源于把相近概念混为一谈，建议对比易混知识点。",
    "条件遗漏": "填空题作答错误，通常源于遗漏题干中的限制条件或关键词。",
    "概念不清": "判断题作答错误，通常源于对概念本身的理解不清晰。",
    "暂时无法判断": "该题为简答题，仅凭答案比对难以定位根本原因，建议由 AI 进一步诊断。",
    "重复性错误": "该题已累计多次答错，属于重复性错误，需优先排查前置知识与易混概念。",
}

#: 举一反三题型计划（同构 → 变式 → 迁移）
VARIANT_PLAN = (
    ("isomorphic", "同构题", "考查相同知识点、相似情境"),
    ("variant", "变式题", "改变条件或问法，仍考查同一知识点"),
    ("transfer", "迁移题", "与相邻知识点结合，考查迁移能力"),
)
VARIANT_TYPE_LABELS = {key: label for key, label, _ in VARIANT_PLAN}
VARIANT_MARK = "【错题变式"

#: 补救状态机（设计方案 7.1 节）。stable 由间隔复测推进（本版本实现）。
REMEDIATION_STATES = (
    "pending",  # 待诊断
    "diagnosed",  # 已诊断
    "remediating",  # 补救中
    "corrected",  # 原题已订正
    "provisional_passed",  # 变式题临时通过（等待间隔复测）
    "stable",  # 稳定掌握（间隔复测通过）
    "failed",  # 补救未达标
)
REMEDIATION_STATE_LABELS = {
    "pending": "待诊断",
    "diagnosed": "已诊断",
    "remediating": "补救中",
    "corrected": "原题已订正",
    "provisional_passed": "已临时通过",
    "stable": "已稳定掌握",
    "failed": "待重新补救",
}

#: 错因 → 反向教学目标（设计方案 6.5 节映射表）
REVERSE_TEACHING_GOAL = {
    "概念不清": "让学生用自己的话重新解释该概念，并指出定义中的关键限定词。",
    "相近概念混淆": "让学生比较两个相近知识点的相同点与不同点，并各举一例。",
    "前置知识缺失": "先追问前置知识点，确认学生能否独立说明前置概念。",
    "条件遗漏": "让学生复述题目条件，并指出每条条件在解题中的作用。",
    "公式或计算错误": "让学生逐步复现计算过程，定位出错的具体步骤。",
    "审题错误": "让学生重新读题并用一句话概括题目要求。",
    "重复性错误": "让学生说明上次出错原因，并给出避免再次出错的自查方法。",
    "暂时无法判断": "让学生讲解自己的解题思路，从思路中定位薄弱环节。",
}

_TABLE_DDL = (
    """CREATE TABLE IF NOT EXISTS wrong_diagnoses (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        wrong_id INT NOT NULL,
        user_id INT NOT NULL,
        course_id INT NOT NULL,
        question_id INT NOT NULL,
        error_type VARCHAR(40) NOT NULL,
        confidence DECIMAL(6,5) NOT NULL DEFAULT 0,
        diagnosis VARCHAR(1000) NOT NULL DEFAULT '',
        missing_node_ids JSON DEFAULT NULL,
        evidence_json JSON DEFAULT NULL,
        remediation_level INT NOT NULL DEFAULT 1,
        source VARCHAR(20) NOT NULL DEFAULT 'rule',
        model_version VARCHAR(30) DEFAULT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uk_wrong_diagnosis (wrong_id),
        INDEX idx_wrong_diagnosis_user (user_id, course_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS remediation_packages (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        wrong_id INT NOT NULL,
        user_id INT NOT NULL,
        course_id INT NOT NULL,
        question_id INT NOT NULL,
        remediation_state VARCHAR(20) NOT NULL DEFAULT 'pending',
        cause_summary VARCHAR(500) DEFAULT NULL,
        brief_explanation TEXT,
        full_explanation TEXT,
        evidence TEXT,
        focus_notes JSON DEFAULT NULL COMMENT '补充讲解：举例 example / 易混对比 compare（设计方案 5.3）',
        generation_basis JSON DEFAULT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'ready',
        model_version VARCHAR(30) DEFAULT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uk_wrong_package (wrong_id),
        INDEX idx_remediation_package_state (user_id, course_id, remediation_state)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS remediation_questions (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        wrong_id INT NOT NULL,
        package_id BIGINT DEFAULT NULL,
        question_id INT NOT NULL,
        variant_type VARCHAR(20) NOT NULL,
        order_num INT NOT NULL DEFAULT 1,
        node_id VARCHAR(100) DEFAULT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uk_remediation_order (wrong_id, order_num),
        INDEX idx_remediation_questions_q (question_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS remediation_attempts (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        wrong_id INT NOT NULL,
        user_id INT NOT NULL,
        question_id INT NOT NULL,
        student_answer TEXT,
        is_correct BOOLEAN DEFAULT NULL,
        score DECIMAL(5,1) DEFAULT NULL,
        feedback TEXT,
        submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_remediation_attempt_wrong (wrong_id, submitted_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
)

#: 本地安全模板（与 learning_path 任务题目不足时的兜底模板同源口径）
FALLBACK_TEMPLATES = (
    (
        "在学习「{name}」时，结合概念解释与实际练习比只记结论更有利于真正掌握。",
        "正确",
        "理解、解释、练习三者共同构成可靠的学习证据。",
    ),
    (
        "掌握「{name}」的标志之一是能够用自己的话解释它并正确举例。",
        "正确",
        "能否自主解释与举例是判断是否真正掌握的关键依据。",
    ),
    (
        "只要背下「{name}」的结论，就一定能正确解决相关变式题。",
        "错误",
        "仅记忆结论无法应对条件变化，需要通过变式练习检验理解程度。",
    ),
)


# ================================================================
# 基础工具
# ================================================================

def _conn():
    from mysql_client import get_connection

    return get_connection()


#: 建表后追加的列变更（老库已存在表时用 ALTER 补齐；列已存在则静默跳过）
_COLUMN_DDL = (
    "ALTER TABLE remediation_packages ADD COLUMN focus_notes JSON DEFAULT NULL "
    "COMMENT '补充讲解：举例 example / 易混对比 compare（设计方案 5.3）'",
)


def _ensure_tables() -> None:
    """确保补救关联表存在（与 ``migrations/20260916_wrong_remediation.sql`` 一致）。

    任一句失败只打印堆栈，不阻断主流程——表已由迁移脚本创建。
    """
    try:
        conn = _conn()
    except Exception:
        traceback.print_exc()
        return
    try:
        with conn.cursor() as cur:
            for ddl in _TABLE_DDL:
                try:
                    cur.execute(ddl)
                except Exception:
                    traceback.print_exc()
            for ddl in _COLUMN_DDL:
                try:
                    cur.execute(ddl)
                except Exception:
                    # 列已存在（Duplicate column name）属预期，静默跳过
                    pass
            conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _parse_json(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "ignore")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return default
    return default


def _node_ids_for_question(question_id: int) -> list:
    try:
        from mysql_client import get_questions_kp_tags

        return list(get_questions_kp_tags([question_id]).get(question_id) or [])
    except Exception:
        traceback.print_exc()
        return []


def _node_detail(course_id: int, node_id: str) -> dict:
    """读取已发布图谱中的节点详情（含相邻节点），失败返回空字典。"""
    try:
        from neo4j_client import get_student_node_detail

        return get_student_node_detail(course_id, node_id) or {}
    except Exception:
        traceback.print_exc()
        return {}


def node_whitelist(course_id: int, node_ids: Iterable[str]) -> dict:
    """防幻觉白名单：``{node_id: name}``，仅含当前节点及其已发布图谱相邻节点。

    AI 只能在该白名单内挑选「缺失的前置知识」，避免虚构知识点。
    """
    allowed: dict = {}
    for node_id in node_ids or []:
        node_id = str(node_id or "").strip()
        if not node_id or node_id in allowed:
            continue
        detail = _node_detail(course_id, node_id)
        if not detail:
            continue
        allowed[node_id] = detail.get("name") or ""
        for rel in detail.get("relations") or []:
            rid = str(rel.get("related_id") or "").strip()
            if rid and rid not in allowed:
                allowed[rid] = rel.get("related_name") or ""
    return allowed


def _missing_node_details(course_id: int, node_ids: list) -> list:
    """把「可能缺失的前置知识」节点 ID 补全为 ``[{id, name}]``，供前端跳转图谱。"""
    result = []
    for node_id in node_ids or []:
        node_id = str(node_id or "").strip()
        if not node_id:
            continue
        detail = _node_detail(course_id, node_id)
        result.append({"id": node_id, "name": detail.get("name") or node_id})
    return result


def build_reverse_teaching_goal(error_type: str) -> str:
    """错因 → 反向教学目标（设计方案 6.5 节）。"""
    return REVERSE_TEACHING_GOAL.get(error_type or "", REVERSE_TEACHING_GOAL["暂时无法判断"])


# ================================================================
# 上下文读取
# ================================================================

def _load_wrong_context(wrong_id: int, user_id: int = None) -> dict:
    """读取错题 + 题目 + 知识点标签。返回 ``None`` 表示不存在或不属于该学生。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            sql = (
                "SELECT wb.id, wb.user_id, wb.course_id, wb.question_id, wb.wrong_count, "
                "wb.last_wrong_at, wb.is_redo_correct, "
                "q.type, q.stem, q.options, q.answer, q.analysis, q.difficulty "
                "FROM wrong_book wb JOIN questions q ON wb.question_id = q.id WHERE wb.id = %s"
            )
            params: list = [int(wrong_id)]
            if user_id is not None:
                sql += " AND wb.user_id = %s"
                params.append(int(user_id))
            cur.execute(sql, tuple(params))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None
    row = dict(row)
    row["options"] = _parse_json(row.get("options"), []) or []
    row["is_redo_correct"] = bool(row.get("is_redo_correct"))
    row["node_ids"] = _node_ids_for_question(row["question_id"])
    return row


def _load_question(question_id: int) -> dict:
    try:
        from mysql_client import get_question_by_id

        return get_question_by_id(question_id) or {}
    except Exception:
        traceback.print_exc()
        return {}


def _latest_wrong_answer(user_id: int, question_id: int) -> dict:
    """取学生在该题上最近一次答错的作答（复用 submissions 表，不新增表）。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT student_answer, ai_feedback, score, submitted_at FROM submissions "
                "WHERE user_id = %s AND question_id = %s AND (is_correct = 0 OR is_correct IS NULL) "
                "ORDER BY submitted_at DESC LIMIT 1",
                (int(user_id), int(question_id)),
            )
            row = cur.fetchone()
    except Exception:
        traceback.print_exc()
        return {}
    finally:
        conn.close()
    return dict(row) if row else {}


def _latest_meaningful_answer(user_id: int, question_id: int) -> dict:
    """取学生在该题上最近一次**有实际内容**的作答。

    与 ``_latest_wrong_answer``（取最近一次答错，供 AI 分析错因）不同，
    这个函数用于给错题本卡片展示「你的答案」。整卷交卷时没作答的题会被写成
    ``"(未作答)"``，那不是学生真正填过的内容，直接跳过，避免卡片上出现
    「你的答案：(未作答)」这种看起来像"系统说我没写过"的显示。
    """
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT student_answer, is_correct, score, submitted_at FROM submissions "
                "WHERE user_id = %s AND question_id = %s "
                "  AND student_answer IS NOT NULL AND student_answer <> '' "
                "  AND student_answer <> '(未作答)' "
                "ORDER BY submitted_at DESC LIMIT 1",
                (int(user_id), int(question_id)),
            )
            row = cur.fetchone()
    except Exception:
        traceback.print_exc()
        return {}
    finally:
        conn.close()
    return dict(row) if row else {}


def attach_latest_answers(user_id: int, rows: list) -> list:
    """给错题本列表**批量**补上「你的答案」（= 该生在这题上最近一次有实际内容的作答）。

    原先前端卡片只显示 ``redoHistory``（本页面内刚重做的答案），
    没重做过就恒显示「（暂无记录，重做后展示）」，学生看到会以为「系统说我没作答」。
    """
    if not rows:
        return rows
    qids = [int(r["question_id"]) for r in rows if r.get("question_id")]
    if not qids:
        return rows
    placeholders = ",".join(["%s"] * len(qids))
    latest: dict = {}
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT question_id, student_answer, submitted_at FROM submissions "
                f"WHERE user_id = %s AND question_id IN ({placeholders}) "
                f"  AND student_answer IS NOT NULL AND student_answer <> '' "
                f"  AND student_answer <> '(未作答)' "
                f"ORDER BY submitted_at DESC",
                tuple([int(user_id)] + qids),
            )
            # 已按 submitted_at DESC 排序 → 每个 question_id 首次出现即最新
            for r in cur.fetchall():
                latest.setdefault(r["question_id"], r)
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()
    for r in rows:
        hit = latest.get(r.get("question_id")) or {}
        r["student_answer"] = hit.get("student_answer") or ""
        r["student_answer_at"] = hit.get("submitted_at")
    return rows


def _recent_node_wrongs(user_id: int, course_id: int, node_ids: list,
                        exclude_question_id: int, limit: int = 5) -> list:
    node_ids = [n for n in (node_ids or []) if n]
    if not node_ids:
        return []
    placeholders = ",".join(["%s"] * len(node_ids))
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT q.id, q.type, q.stem, wb.wrong_count FROM wrong_book wb "
                f"JOIN questions q ON wb.question_id = q.id "
                f"WHERE wb.user_id = %s AND wb.course_id = %s AND wb.question_id <> %s "
                f"AND wb.question_id IN "
                f"(SELECT question_id FROM question_kp_tags WHERE node_id IN ({placeholders})) "
                f"ORDER BY wb.last_wrong_at DESC LIMIT %s",
                tuple([int(user_id), int(course_id), int(exclude_question_id)]
                      + node_ids + [int(limit)]),
            )
            return [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []
    finally:
        conn.close()


def _question_header(wrong: dict) -> str:
    lines = [f"题型：{wrong.get('type') or ''}", f"题干：{wrong.get('stem') or ''}"]
    options = wrong.get("options") or []
    if options:
        lines.append("选项：" + " / ".join(str(o) for o in options))
    lines.append(f"正确答案：{wrong.get('answer') or ''}")
    lines.append(f"标准解析：{wrong.get('analysis') or '（无）'}")
    return "\n".join(lines)


def _nodes_brief(course_id: int, node_ids: list) -> tuple:
    """返回 ``(node_name, node_definition, source_text, related_text, allowed)``。"""
    allowed = node_whitelist(course_id, node_ids)
    first_id = next(iter(allowed), None)
    detail = _node_detail(course_id, first_id) if first_id else {}
    node_name = detail.get("name") or (first_id or "（未关联知识点）")
    node_definition = detail.get("definition") or detail.get("description") or "（暂无定义）"
    source_text = detail.get("source_text") or "（暂无教材原文）"
    related_lines = [
        f"- {rid}：{name or '（无名称）'}"
        for rid, name in allowed.items()
        if rid != first_id
    ]
    related_text = "\n".join(related_lines) if related_lines else "（该节点暂无相邻知识点）"
    return node_name, node_definition, source_text, related_text, allowed


def _call_ai(prompt: str, timeout: int = 15, temperature: float = 0.1,
             max_tokens: int = 2048) -> dict:
    """调用通义千问并解析 JSON；失败抛异常，由调用方决定降级策略。"""
    from qwen_client import _call_qwen
    from utils.json_cleaner import clean_json

    raw = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=timeout,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    data = clean_json(raw or "")
    if not isinstance(data, dict):
        raise ValueError("AI 返回内容无法解析为 JSON 对象")
    return data


# ================================================================
# 1. 记录学习证据
# ================================================================

def collect_evidence(user_id: int, course_id: int, question_id: int,
                     student_answer: str = "", correct_answer: str = "",
                     question_type: str = "", exam_id: int = None,
                     node_ids: list = None) -> str:
    """答错时写入一条 ``question_answered_wrong`` 学习事件。

    **容错要求**：错题写入失败不得影响交卷，故本函数吞掉所有异常，失败返回 ``""``。
    """
    try:
        if not user_id or not course_id or not question_id:
            return ""
        if node_ids is None:
            node_ids = _node_ids_for_question(question_id)
        event_id = f"evt-{uuid.uuid4().hex}"
        value = {
            "questionId": int(question_id),
            "examId": exam_id,
            "studentAnswer": (student_answer or "")[:2000],
            "correctAnswer": (correct_answer or "")[:500],
            "questionType": question_type or "",
        }
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO learning_events
                       (event_id,user_id,course_id,node_ids,event_type,value_json,quality,source_version,occurred_at)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,NOW(3))""",
                    (event_id, int(user_id), int(course_id), json.dumps(list(node_ids)),
                     "question_answered_wrong", json.dumps(value, ensure_ascii=False),
                     0, MODEL_VERSION),
                )
            conn.commit()
        finally:
            conn.close()
        return event_id
    except Exception:
        traceback.print_exc()
        return ""


def _record_remediation_event(user_id: int, course_id: int, node_ids: list,
                              value: dict, quality: float) -> str:
    """写入 ``remediation_completed`` 学习事件（补救结果的唯一证据来源）。"""
    try:
        event_id = f"evt-{uuid.uuid4().hex}"
        conn = _conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO learning_events
                       (event_id,user_id,course_id,node_ids,event_type,value_json,quality,source_version,occurred_at)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,NOW(3))""",
                    (event_id, int(user_id), int(course_id),
                     json.dumps([n for n in (node_ids or []) if n]),
                     "remediation_completed", json.dumps(value, ensure_ascii=False),
                     round(float(quality or 0), 5), MODEL_VERSION),
                )
            conn.commit()
        finally:
            conn.close()
        return event_id
    except Exception:
        traceback.print_exc()
        return ""


# ================================================================
# 2. 错因诊断
# ================================================================

def _rule_diagnosis(wrong: dict) -> dict:
    """规则层诊断：只判定题型可推断的错因，语义类错因留给 AI 层。"""
    wrong_count = int(wrong.get("wrong_count") or 1)
    if wrong_count >= 3:
        error_type = "重复性错误"
    else:
        error_type = RULE_ERROR_TYPE_BY_QUESTION_TYPE.get(
            (wrong.get("type") or "choice"), "暂时无法判断")
    return {
        "error_type": error_type,
        "confidence": 0.5,
        "diagnosis": RULE_DIAGNOSIS_TEMPLATE.get(error_type, "暂无法从作答记录判断具体错因。"),
        "missing_node_ids": [],
        "evidence": [],
        "remediation_level": 2 if wrong_count >= 3 else 1,
        "source": "rule",
    }


DIAGNOSIS_PROMPT = """你是错题诊断专家。请基于给定的作答材料，诊断学生的错误原因。

【原题】
{question_header}
【学生实际作答】{student_answer}
【该题历史错误次数】{wrong_count}

【当前知识点】{node_name}
【知识点定义】{node_definition}
【教材证据】{source_text}

【允许引用的相邻知识点（缺失前置知识只能从这里选，禁止虚构）】
{related_text}

【学生同知识点的其他错题】
{recent_wrong}

请严格只输出如下 JSON，不要输出任何解释文字：
{{"error_type":"八类错因之一","confidence":0.0,"diagnosis":"一句话错因说明","missing_node_ids":[],"evidence":["证据"],"remediation_level":1}}

约束：
1. error_type 只能取：概念不清、相近概念混淆、前置知识缺失、条件遗漏、公式或计算错误、审题错误、重复性错误、暂时无法判断
2. missing_node_ids 只能从上方「允许引用的相邻知识点」中选取节点 ID，无法判断时给空数组
3. confidence 为 0-1 之间的小数；remediation_level 取 1/2/3，越高代表需要越强的补救力度
4. diagnosis 用一句中文说明，不得复述题干"""


def _normalise_ai_diagnosis(raw: dict, rule: dict, allowed: dict) -> dict:
    """把 AI 输出规整为可信结果：非法错因回落规则层，节点 ID 必须过白名单。"""
    error_type = str(raw.get("error_type") or "").strip()
    if error_type not in ERROR_TYPES:
        error_type = rule["error_type"]
    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))
    diagnosis = str(raw.get("diagnosis") or "").strip()[:1000] or rule["diagnosis"]
    missing = [str(item) for item in (raw.get("missing_node_ids") or [])
               if str(item) in allowed]
    evidence = [str(item)[:300] for item in (raw.get("evidence") or []) if str(item).strip()][:5]
    try:
        level = int(raw.get("remediation_level"))
    except (TypeError, ValueError):
        level = rule["remediation_level"]
    return {
        "error_type": error_type,
        "confidence": round(confidence, 5),
        "diagnosis": diagnosis,
        "missing_node_ids": missing,
        "evidence": evidence,
        "remediation_level": max(1, min(3, level)),
        "source": "ai",
    }


def _get_cached_diagnosis(wrong_id: int) -> dict:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT error_type, confidence, diagnosis, missing_node_ids, evidence_json, "
                "remediation_level, source, model_version, created_at "
                "FROM wrong_diagnoses WHERE wrong_id = %s",
                (int(wrong_id),),
            )
            row = cur.fetchone()
    except Exception:
        traceback.print_exc()
        return None
    finally:
        conn.close()
    if not row:
        return None
    row = dict(row)
    row["missing_node_ids"] = _parse_json(row.get("missing_node_ids"), []) or []
    row["evidence"] = _parse_json(row.get("evidence_json"), []) or []
    row.pop("evidence_json", None)
    row["confidence"] = float(row.get("confidence") or 0)
    row["low_confidence"] = row["confidence"] < LOW_CONFIDENCE
    return row


def _save_diagnosis(wrong: dict, result: dict) -> None:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO wrong_diagnoses
                   (wrong_id,user_id,course_id,question_id,error_type,confidence,diagnosis,
                    missing_node_ids,evidence_json,remediation_level,source,model_version)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     error_type=VALUES(error_type), confidence=VALUES(confidence),
                     diagnosis=VALUES(diagnosis), missing_node_ids=VALUES(missing_node_ids),
                     evidence_json=VALUES(evidence_json),
                     remediation_level=VALUES(remediation_level),
                     source=VALUES(source), model_version=VALUES(model_version)""",
                (int(wrong["id"]), int(wrong["user_id"]), int(wrong["course_id"]),
                 int(wrong["question_id"]), result["error_type"], result["confidence"],
                 result["diagnosis"], json.dumps(result["missing_node_ids"]),
                 json.dumps(result["evidence"], ensure_ascii=False),
                 int(result["remediation_level"]), result["source"], MODEL_VERSION),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


def diagnose_error(wrong_id: int, user_id: int, force: bool = False) -> dict:
    """规则层 + AI 层错因诊断。命中缓存则直接返回（force=True 强制重算）。"""
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    if not force:
        cached = _get_cached_diagnosis(wrong_id)
        if cached:
            return cached

    rule = _rule_diagnosis(wrong)
    result = dict(rule)
    node_name, node_definition, source_text, related_text, allowed = _nodes_brief(
        wrong["course_id"], wrong["node_ids"])
    if allowed:
        try:
            submission = _latest_wrong_answer(wrong["user_id"], wrong["question_id"])
            recent = _recent_node_wrongs(wrong["user_id"], wrong["course_id"],
                                         list(allowed.keys()), wrong["question_id"])
            recent_text = "\n".join(
                f"- ({r.get('type')}) {str(r.get('stem') or '')[:80]}" for r in recent
            ) or "（暂无）"
            raw = _call_ai(DIAGNOSIS_PROMPT.format(
                question_header=_question_header(wrong),
                student_answer=(submission.get("student_answer") or "（未记录）")[:1000],
                wrong_count=int(wrong.get("wrong_count") or 1),
                node_name=node_name,
                node_definition=node_definition,
                source_text=source_text,
                related_text=related_text,
                recent_wrong=recent_text,
            ), timeout=15, temperature=0.1, max_tokens=1024)
            result = _normalise_ai_diagnosis(raw, rule, allowed)
        except Exception:
            traceback.print_exc()
            print("[补救降级] AI 错因诊断不可用，使用规则层诊断结果")

    result["wrong_id"] = int(wrong_id)
    result["question_id"] = int(wrong["question_id"])
    result["node_ids"] = list(wrong["node_ids"])
    result["low_confidence"] = result["confidence"] < LOW_CONFIDENCE
    _save_diagnosis(wrong, result)
    return result


# ================================================================
# 3. 生成分层讲解（补救包）
# ================================================================

EXPLANATION_PROMPT = """你是耐心的学科辅导老师。学生做错了一道题，已完成错因诊断，请给出分层讲解。

【原题】
{question_header}
【学生实际作答】{student_answer}
【错因诊断】{error_type}：{diagnosis}

【当前知识点】{node_name}
【知识点定义】{node_definition}
【教材证据】{source_text}

请严格只输出如下 JSON：
{{"cause_summary":"一句话说明错在哪里","brief_explanation":"30秒能读完的快速理解","full_explanation":"完整的概念讲解与本题解题思路","evidence":"教材原文与该知识点在图谱中的关系说明"}}

要求：
1. 面向学生，语气平实，不使用「同学你好」等客套
2. brief_explanation 控制在 120 字以内
3. 不得编造教材中不存在的内容；教材证据不足时写成「教材未给出该结论的直接表述」
4. 只输出 JSON"""


#: 补充讲解焦点（设计方案 5.3 的「给我举例」「对比易混知识」两个入口）
FOCUS_META = {
    "example": {
        "label": "举例说明",
        "requirement": "结合一个具体、贴近本课程内容的例子说明该知识点，把抽象概念落到具体场景",
    },
    "compare": {
        "label": "易混对比",
        "requirement": "对比该知识点与最容易混淆的相邻知识点，说清两者的区别与各自的判断依据",
    },
}

FOCUS_PROMPT = """你是课程助教，请就学生的这道错题补充一段「{focus_label}」。

【原题】
{question_header}
【学生实际作答】{student_answer}
【错因诊断】{error_type}：{diagnosis}

【当前知识点】{node_name}
【知识点定义】{node_definition}
【教材证据】{source_text}

要求：
1. {focus_requirement}
2. 面向学生，语气平实，不使用「同学你好」等客套
3. 不得编造教材中不存在的内容
4. 200 字以内，只输出正文，不要标题、不要 JSON、不要 Markdown 语法"""


def _fallback_explanation(wrong: dict, diagnosis: dict) -> dict:
    node_name, node_definition, source_text, _, _ = _nodes_brief(
        wrong["course_id"], wrong["node_ids"])
    answer = wrong.get("answer") or ""
    analysis = wrong.get("analysis") or ""
    brief = f"本题正确答案是「{answer}」。{diagnosis.get('diagnosis') or ''}".strip()
    if analysis:
        brief = f"{brief} {analysis}"[:400]
    full = (
        f"【知识点】{node_name}\n"
        f"【定义】{node_definition}\n"
        f"【本题解题要点】{analysis or '请对照标准答案逐步复现解题过程。'}"
    )
    return {
        "cause_summary": (diagnosis.get("diagnosis") or "")[:200] or "需要结合错因诊断进一步分析。",
        "brief_explanation": brief,
        "full_explanation": full,
        "evidence": source_text,
        "generation_basis": {"source": "fallback", "nodeId": (wrong["node_ids"] or [None])[0]},
    }


def _load_package(wrong_id: int) -> dict:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, wrong_id, remediation_state, cause_summary, brief_explanation, "
                "full_explanation, evidence, focus_notes, generation_basis, status, "
                "model_version, created_at "
                "FROM remediation_packages WHERE wrong_id = %s",
                (int(wrong_id),),
            )
            row = cur.fetchone()
    except Exception:
        traceback.print_exc()
        return None
    finally:
        conn.close()
    if not row:
        return None
    row = dict(row)
    row["focus_notes"] = _parse_json(row.get("focus_notes"), {}) or {}
    row["generation_basis"] = _parse_json(row.get("generation_basis"), {}) or {}
    row["remediation_state_label"] = REMEDIATION_STATE_LABELS.get(
        row.get("remediation_state"), row.get("remediation_state"))
    return row


def build_explanation(wrong_id: int, user_id: int, diagnosis: dict = None,
                      force: bool = False) -> dict:
    """生成（或读取缓存）分层讲解补救包。AI 失败时降级为静态讲解。"""
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    if not force:
        cached = _load_package(wrong_id)
        if cached and cached.get("full_explanation"):
            return cached

    diagnosis = diagnosis or diagnose_error(wrong_id, user_id)
    node_name, node_definition, source_text, _, _ = _nodes_brief(
        wrong["course_id"], wrong["node_ids"])
    payload = None
    try:
        submission = _latest_wrong_answer(wrong["user_id"], wrong["question_id"])
        raw = _call_ai(EXPLANATION_PROMPT.format(
            question_header=_question_header(wrong),
            student_answer=(submission.get("student_answer") or "（未记录）")[:1000],
            error_type=diagnosis.get("error_type") or "",
            diagnosis=diagnosis.get("diagnosis") or "",
            node_name=node_name,
            node_definition=node_definition,
            source_text=source_text,
        ), timeout=20, temperature=0.3, max_tokens=2048)
        payload = {
            "cause_summary": str(raw.get("cause_summary") or "")[:500],
            "brief_explanation": str(raw.get("brief_explanation") or ""),
            "full_explanation": str(raw.get("full_explanation") or ""),
            "evidence": str(raw.get("evidence") or ""),
            "generation_basis": {"source": "ai", "modelVersion": MODEL_VERSION,
                                 "nodeId": (wrong["node_ids"] or [None])[0],
                                 "errorType": diagnosis.get("error_type")},
        }
        if not payload["brief_explanation"] or not payload["full_explanation"]:
            raise ValueError("AI 讲解内容不完整")
    except Exception:
        traceback.print_exc()
        print("[补救降级] AI 讲解生成失败，使用静态讲解")
        payload = _fallback_explanation(wrong, diagnosis)

    _save_package(wrong, payload, state=None)
    return _load_package(wrong_id) or payload


def _save_package(wrong: dict, payload: dict, state: str = None) -> None:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO remediation_packages
                   (wrong_id,user_id,course_id,question_id,remediation_state,
                    cause_summary,brief_explanation,full_explanation,evidence,
                    generation_basis,status,model_version)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     cause_summary=VALUES(cause_summary),
                     brief_explanation=VALUES(brief_explanation),
                     full_explanation=VALUES(full_explanation),
                     evidence=VALUES(evidence),
                     generation_basis=VALUES(generation_basis),
                     status=VALUES(status),
                     model_version=VALUES(model_version),
                     remediation_state=IF(%s IS NULL, remediation_state, %s)""",
                (int(wrong["id"]), int(wrong["user_id"]), int(wrong["course_id"]),
                 int(wrong["question_id"]), state or "pending",
                 payload.get("cause_summary"), payload.get("brief_explanation"),
                 payload.get("full_explanation"), payload.get("evidence"),
                 json.dumps(payload.get("generation_basis") or {}, ensure_ascii=False),
                 "ready", MODEL_VERSION, state, state),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


# ---------------- 补充讲解：举例 / 易混对比（设计方案 5.3 的两个入口） ----------------

def _call_ai_text(prompt: str, timeout: int = 20, temperature: float = 0.4,
                  max_tokens: int = 1024) -> str:
    """调用通义千问并要求返回纯文本正文（非 JSON）；失败抛异常由调用方降级。"""
    from qwen_client import _call_qwen

    raw = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=timeout,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    text = (raw or "").strip()
    if not text:
        raise ValueError("AI 未返回正文内容")
    return text


def _fallback_focus_note(wrong: dict, diagnosis: dict, focus: str,
                         node_name: str) -> str:
    """AI 不可用时的静态补充说明：只重组已有题干 / 答案 / 解析，不编造内容。"""
    answer = wrong.get("answer") or "（未记录）"
    analysis = wrong.get("analysis") or ""
    if focus == "compare":
        tip = (f"对照本题先确认题干问的是「{node_name}」还是它的相邻概念："
               f"正确答案为「{answer}」，可据此判断本题考的是哪一个概念。")
    else:
        tip = (f"以本题为例理解「{node_name}」：题干给出的情境就是该知识点的一个具体应用场景，"
               f"正确答案为「{answer}」。")
    return (tip + (f" 参考解析：{analysis}" if analysis else "")).strip()


def _update_focus_notes(wrong_id: int, focus: str, content: str) -> None:
    """把某一焦点的补充讲解写入 ``remediation_packages.focus_notes``（两个键互不覆盖）。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE remediation_packages "
                "SET focus_notes = JSON_SET(COALESCE(focus_notes, JSON_OBJECT()), %s, %s) "
                "WHERE wrong_id = %s",
                (f"$.{focus}", content, int(wrong_id)),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


def build_focus_note(wrong_id: int, user_id: int, focus: str,
                     diagnosis: dict = None, force: bool = False) -> dict:
    """生成「举例说明」/「易混对比」补充讲解（设计方案 5.3：「给我举例」「对比易混知识」）。

    与主打解分开存储（``focus_notes`` JSON 的 example / compare 两个键），互不覆盖；
    未加 ``force`` 时命中缓存直接返回；AI 失败降级为静态说明。
    """
    meta = FOCUS_META.get(focus or "")
    if not meta:
        raise ValueError("不支持的讲解焦点")
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    package = _load_package(wrong_id)
    if not package:
        raise ValueError("请先生成补救包")
    cached = (package.get("focus_notes") or {}).get(focus)
    if cached and not force:
        return {"focus": focus, "label": meta["label"], "content": cached,
                "cached": True, "degraded": False}

    diagnosis = diagnosis or _get_cached_diagnosis(wrong_id) or {}
    node_name, node_definition, source_text, _, _ = _nodes_brief(
        wrong["course_id"], wrong["node_ids"])
    degraded = False
    try:
        submission = _latest_wrong_answer(wrong["user_id"], wrong["question_id"])
        content = _call_ai_text(FOCUS_PROMPT.format(
            focus_label=meta["label"],
            focus_requirement=meta["requirement"],
            question_header=_question_header(wrong),
            student_answer=(submission.get("student_answer") or "（未记录）")[:1000],
            error_type=diagnosis.get("error_type") or "",
            diagnosis=diagnosis.get("diagnosis") or "",
            node_name=node_name,
            node_definition=node_definition,
            source_text=source_text,
        ))[:800]
    except Exception:
        traceback.print_exc()
        print("[补救降级] 补充讲解生成失败，使用静态说明")
        degraded = True
        content = _fallback_focus_note(wrong, diagnosis, focus, node_name)
    _update_focus_notes(wrong_id, focus, content)
    return {"focus": focus, "label": meta["label"], "content": content,
            "cached": False, "degraded": degraded}


# ================================================================
# 4. 生成举一反三变式题
# ================================================================

VARIANT_PROMPT = """你是命题老师。学生刚做错一道题，请基于该题生成 3 道补救练习，难度不超过原题。

【原题】
{question_header}

【当前知识点】{node_name}
【知识点定义】{node_definition}
【允许使用的相邻知识点（禁止虚构）】
{related_text}

请严格只输出如下 JSON：
{{"questions":[{{"variant_type":"isomorphic","type":"choice","stem":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"B","analysis":"解析","difficulty":"medium"}}]}}

要求：
1. 必须输出 3 道题，variant_type 依次为 isomorphic（考查相同知识的同构题）、variant（改变条件或问法的变式题）、transfer（结合相邻知识的迁移题）
2. type 取 choice / fill_blank / true_false 之一，优先 choice
3. choice 题必须给出 4 个选项，格式为「A. 内容」；answer 为选项字母
4. 不得与原题重复或仅改动数字
5. 不得使用上面未列出的知识点
6. 只输出 JSON"""


def _load_variant_links(wrong_id: int) -> list:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT rq.question_id, rq.variant_type, rq.order_num, rq.node_id, "
                "q.type, q.stem, q.options, q.answer, q.analysis, q.difficulty "
                "FROM remediation_questions rq JOIN questions q ON rq.question_id = q.id "
                "WHERE rq.wrong_id = %s ORDER BY rq.order_num",
                (int(wrong_id),),
            )
            rows = [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []
    finally:
        conn.close()
    for row in rows:
        row["options"] = _parse_json(row.get("options"), []) or []
    return rows


def _bank_candidates(course_id: int, node_id: str, exclude_ids: set, limit: int) -> list:
    """降级方案一：从教师题库取同知识点的其他题目。"""
    if not node_id:
        return []
    try:
        from mysql_client import list_questions

        data = list_questions(course_id=course_id, node_id=node_id,
                              page=1, page_size=max(limit * 3, 12),
                              exclude_remediation=True)
    except Exception:
        traceback.print_exc()
        return []
    items = data.get("items") if isinstance(data, dict) else data
    picked = []
    for item in items or []:
        try:
            if int(item.get("id")) in exclude_ids:
                continue
        except (TypeError, ValueError):
            continue
        picked.append(item)
        if len(picked) >= limit:
            break
    return picked


def _local_template_questions(course_id: int, node_id: str, node_name: str,
                              start_order: int) -> list:
    """降级方案二：本地安全模板（不编造学科内容，仅作补救练习用途）。"""
    created = []
    for offset, (stem_tpl, answer, analysis) in enumerate(FALLBACK_TEMPLATES):
        order_num = start_order + offset
        if order_num > len(VARIANT_PLAN):
            break
        variant_type = VARIANT_PLAN[order_num - 1][0]
        try:
            from quiz_service import create_question

            qid = create_question(
                course_id=course_id, qtype="true_false",
                stem=f"{VARIANT_MARK}·{VARIANT_TYPE_LABELS[variant_type]}】"
                     f"{stem_tpl.format(name=node_name or '该知识点')}",
                answer=answer, options=["正确", "错误"],
                analysis=analysis,
                difficulty="easy", source="ai",
                node_ids=[node_id] if node_id else None,
            )
        except Exception:
            traceback.print_exc()
            continue
        created.append({"question_id": qid, "variant_type": variant_type,
                        "order_num": order_num, "node_id": node_id})
    return created


def _link_variants(wrong: dict, items: list) -> None:
    """把题目写入 ``remediation_questions`` 关联表（幂等：先删后插）。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM remediation_packages WHERE wrong_id = %s", (wrong["id"],))
            row = cur.fetchone()
            package_id = row["id"] if row else None
            cur.execute("DELETE FROM remediation_questions WHERE wrong_id = %s", (wrong["id"],))
            for item in items:
                cur.execute(
                    """INSERT INTO remediation_questions
                       (wrong_id,package_id,question_id,variant_type,order_num,node_id)
                       VALUES(%s,%s,%s,%s,%s,%s)""",
                    (int(wrong["id"]), package_id, int(item["question_id"]),
                     item["variant_type"], int(item["order_num"]), item.get("node_id")),
                )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


def generate_variant_questions(wrong_id: int, user_id: int, count: int = 3,
                               force: bool = False) -> list:
    """生成 3 道举一反三补救题（同构 / 变式 / 迁移）并入库关联。

    三级降级：AI 出题 → 教师题库同知识点取题 → 本地安全模板。
    """
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    existing = _load_variant_links(wrong_id)
    if existing and not force:
        return existing

    diagnosis = _get_cached_diagnosis(wrong_id) or _rule_diagnosis(wrong)
    node_name, node_definition, _, related_text, allowed = _nodes_brief(
        wrong["course_id"], wrong["node_ids"])
    node_id = next(iter(allowed), None)

    created: list = []
    try:
        raw = _call_ai(VARIANT_PROMPT.format(
            question_header=_question_header(wrong),
            node_name=node_name,
            node_definition=node_definition,
            related_text=related_text,
        ), timeout=30, temperature=0.6, max_tokens=3000)
        plans = raw.get("questions") or []
        from quiz_service import create_question

        for offset, (variant_type, label, _desc) in enumerate(VARIANT_PLAN):
            if offset >= len(plans):
                break
            item = plans[offset] or {}
            stem = str(item.get("stem") or "").strip()
            answer = str(item.get("answer") or "").strip()
            if not stem or not answer:
                continue
            qtype = str(item.get("type") or "choice").strip()
            if qtype not in ("choice", "fill_blank", "true_false"):
                qtype = "choice"
            options = item.get("options") or []
            if qtype == "choice" and len(options) < 2:
                qtype = "fill_blank"
                options = None
            analysis = str(item.get("analysis") or "").strip()
            qid = create_question(
                course_id=wrong["course_id"], qtype=qtype,
                stem=f"{VARIANT_MARK}·{label}】{stem}",
                answer=answer, options=options,
                analysis=analysis,
                difficulty=str(item.get("difficulty") or "medium"),
                source="ai", node_ids=[node_id] if node_id else None,
            )
            created.append({"question_id": qid, "variant_type": variant_type,
                            "order_num": offset + 1, "node_id": node_id})
    except Exception:
        traceback.print_exc()
        print("[补救降级] AI 变式题生成失败")

    if len(created) < count:
        exclude = {int(wrong["question_id"])} | {i["question_id"] for i in created}
        for item in _bank_candidates(wrong["course_id"], node_id, exclude, count - len(created)):
            order_num = len(created) + 1
            created.append({
                "question_id": int(item.get("id")),
                "variant_type": VARIANT_PLAN[order_num - 1][0],
                "order_num": order_num,
                "node_id": node_id,
            })
    if len(created) < count:
        print("[补救降级] 题库题目不足，使用本地安全模板补足")
        created.extend(_local_template_questions(wrong["course_id"], node_id, node_name,
                                                 len(created) + 1))
    created = created[:count]

    if created:
        _link_variants(wrong, created)
    elif not existing:
        raise RuntimeError(f"无法为错题 {wrong_id} 生成补救题目")
    return _load_variant_links(wrong_id)


# ================================================================
# 5. 判定补救结果
# ================================================================

def _list_attempts(wrong_id: int) -> list:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT ra.id, ra.question_id, ra.student_answer, ra.is_correct, ra.score, "
                "ra.feedback, ra.submitted_at, q.type FROM remediation_attempts ra "
                "JOIN questions q ON ra.question_id = q.id "
                "WHERE ra.wrong_id = %s ORDER BY ra.submitted_at, ra.id",
                (int(wrong_id),),
            )
            rows = [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []
    finally:
        conn.close()
    for row in rows:
        row["is_correct"] = bool(row.get("is_correct"))
    return rows


def evaluate_remediation(wrong_id: int, user_id: int = None) -> dict:
    """判定本轮补救：≥3 题且正确率 ≥80% 视为达标（临时通过）。"""
    attempts = _list_attempts(wrong_id)
    total = len(attempts)
    correct = sum(1 for a in attempts if a.get("is_correct"))
    correct_rate = round(correct / total, 4) if total else 0.0
    passed = total >= MIN_REMEDIATION_QUESTIONS and correct_rate >= REMEDIATION_PASS_RATE
    streak = 0
    for attempt in reversed(attempts):
        if attempt.get("is_correct"):
            streak += 1
        else:
            break
    type_stats: dict = {}
    for attempt in attempts:
        qtype = attempt.get("type") or "choice"
        stat = type_stats.setdefault(qtype, {"total": 0, "correct": 0})
        stat["total"] += 1
        if attempt.get("is_correct"):
            stat["correct"] += 1
    weak_types = [
        {"type": qtype, "correct_rate": round(stat["correct"] / stat["total"], 4)}
        for qtype, stat in type_stats.items() if stat["correct"] < stat["total"]
    ]
    return {
        "wrong_id": int(wrong_id),
        "total": total,
        "correct": correct,
        "correct_rate": correct_rate,
        "streak": streak,
        "min_questions": MIN_REMEDIATION_QUESTIONS,
        "threshold": REMEDIATION_PASS_RATE,
        "passed": passed,
        "weak_types": weak_types,
        "answered_question_ids": [a["question_id"] for a in attempts],
        "attempts": attempts,
    }


# ================================================================
# 6. 提交补救作答
# ================================================================

def _grade_variant(question: dict, student_answer: str) -> dict:
    """客观题走规则批改；简答题优先 AI，失败降级规则批改。"""
    from quiz_service import _rule_based_grade

    question_dict = {
        "type": question.get("type") or "choice",
        "stem": question.get("stem") or "",
        "answer": question.get("answer") or "",
        # 必需：客观题在此**直接走规则批改**（不经过 AI），没有 options 就无法把
        # 「B. 2倍」这类完整选项文本规约成选项字母，会导致一律判错。
        "options": question.get("options"),
    }
    if question_dict["type"] != "short_answer":
        result = _rule_based_grade(question_dict, student_answer)
        result["degraded"] = False
        return result
    try:
        from qwen_client import grade_answer

        result = grade_answer(question=json.dumps(question_dict, ensure_ascii=False),
                              student_answer=student_answer)
        if result and "is_correct" in result:
            result["degraded"] = False
            return result
    except Exception:
        traceback.print_exc()
    result = _rule_based_grade(question_dict, student_answer)
    result["degraded"] = True
    return result


def submit_remediation(wrong_id: int, user_id: int, question_id: int,
                       student_answer: str) -> dict:
    """提交一道补救练习 → 批改 → 记录作答 → 推进状态 → 必要时重算路径。"""
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    links = {int(item["question_id"]): item for item in _load_variant_links(wrong_id)}
    if int(question_id) not in links:
        raise ValueError("该题目不属于此错题的补救包")

    question = _load_question(question_id)
    if not question:
        raise ValueError("题目不存在")

    grade = _grade_variant(question, student_answer)
    _save_attempt(wrong, question_id, student_answer, grade)
    sync = update_knowledge_state(wrong_id, user_id)
    return {
        "wrong_id": int(wrong_id),
        "question_id": int(question_id),
        "variant_type": links[int(question_id)]["variant_type"],
        "grade": {
            "is_correct": bool(grade.get("is_correct")),
            "score": grade.get("score", 0),
            "feedback": grade.get("feedback", ""),
            "suggestion": grade.get("suggestion", ""),
            "degraded": bool(grade.get("degraded")),
        },
        "evaluation": sync["evaluation"],
        "remediation_state": sync["remediation_state"],
        "remediation_state_label": sync["remediation_state_label"],
    }


def _save_attempt(wrong: dict, question_id: int, student_answer: str, grade: dict) -> None:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO remediation_attempts
                   (wrong_id,user_id,question_id,student_answer,is_correct,score,feedback)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (int(wrong["id"]), int(wrong["user_id"]), int(question_id),
                 student_answer, 1 if grade.get("is_correct") else 0,
                 grade.get("score", 0), grade.get("feedback", "")),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


# ================================================================
# 7. 更新补救状态 / 掌握状态
# ================================================================

def _bump_remediation_level(wrong_id: int) -> None:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE wrong_diagnoses SET remediation_level = LEAST(3, remediation_level + 1) "
                "WHERE wrong_id = %s",
                (int(wrong_id),),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


def _set_package_state(wrong_id: int, user_id: int, course_id: int, question_id: int,
                       state: str) -> None:
    """推进补救状态（记录不存在时补建一条最小记录）。"""
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO remediation_packages
                   (wrong_id,user_id,course_id,question_id,remediation_state,status,model_version)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE remediation_state=VALUES(remediation_state)""",
                (int(wrong_id), int(user_id), int(course_id), int(question_id),
                 state, "ready", MODEL_VERSION),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()


def _read_knowledge_state(user_id: int, course_id: int, node_ids: list) -> list:
    node_ids = [n for n in (node_ids or []) if n]
    if not node_ids:
        return []
    placeholders = ",".join(["%s"] * len(node_ids))
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT node_id, mastery, confidence, review_due, weak_score, state "
                f"FROM knowledge_state WHERE user_id = %s AND course_id = %s "
                f"AND node_id IN ({placeholders})",
                tuple([int(user_id), int(course_id)] + node_ids),
            )
            return [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []
    finally:
        conn.close()


def update_knowledge_state(wrong_id: int, user_id: int, question_id: int = None,
                           replan: bool = True) -> dict:
    """按 D3 分级推进补救状态，并写入 `remediation_completed` 学习事件。

    ``knowledge_state`` 表仍由学习路径服务按统一证据聚合写入（D1 单一数据源），
    本方法只负责补救状态与学习事件，随后触发一次路径重算。
    """
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    evaluation = evaluate_remediation(wrong_id)
    previous_state = ((_load_package(wrong_id) or {}).get("remediation_state"))
    if evaluation["passed"]:
        state = "provisional_passed"
    elif evaluation["total"] >= MIN_REMEDIATION_QUESTIONS:
        state = "failed"
        _bump_remediation_level(wrong_id)
    elif evaluation["total"] > 0:
        state = "remediating"
    elif wrong["is_redo_correct"]:
        state = "corrected"
    elif _get_cached_diagnosis(wrong_id):
        state = "diagnosed"
    else:
        state = "pending"
    _set_package_state(wrong_id, wrong["user_id"], wrong["course_id"],
                       question_id or wrong["question_id"], state)
    # 间隔复测调度（设计方案 6.2/7.1）：首次临时通过 → 24h 后开放复测；
    # 回流失败 → 清除复测调度，重新补救。
    if state == "provisional_passed" and previous_state != "provisional_passed":
        due_at = (datetime.now() + timedelta(hours=RETEST_DELAY_HOURS)) \
            .strftime("%Y-%m-%d %H:%M:%S")
        _update_retest_schedule(wrong_id, retestDueAt=due_at)
    elif state == "failed":
        _update_retest_schedule(wrong_id, retestDueAt=None, retestStartedAt=None)
    _record_remediation_event(
        wrong["user_id"], wrong["course_id"], wrong["node_ids"],
        {
            "wrongId": int(wrong_id),
            "questionId": int(question_id or wrong["question_id"]),
            "passed": evaluation["passed"],
            "totalQuestions": evaluation["total"],
            "correctCount": evaluation["correct"],
            "correctRate": evaluation["correct_rate"],
            "remediationState": state,
            "originalRedoCorrect": bool(wrong["is_redo_correct"]),
        },
        evaluation["correct_rate"],
    )
    knowledge = []
    warnings = []
    if replan:
        replanned = trigger_path_replan(wrong["user_id"], wrong["course_id"])
        if not replanned:
            warnings.append("学习路径重算失败，状态已保存，可稍后手动刷新路径")
        knowledge = _read_knowledge_state(wrong["user_id"], wrong["course_id"], wrong["node_ids"])
    return {
        "wrong_id": int(wrong_id),
        "remediation_state": state,
        "remediation_state_label": REMEDIATION_STATE_LABELS.get(state, state),
        "evaluation": evaluation,
        "knowledge_state": knowledge,
        "warnings": warnings,
    }


def sync_redo_result(wrong_id: int, user_id: int, is_correct: bool) -> dict:
    """原题重做结果同步：做对只置「已订正」，不直接判定稳定掌握（D3）。"""
    try:
        wrong = _load_wrong_context(wrong_id, user_id)
        if not wrong:
            return {}
        if not is_correct:
            _set_package_state(wrong["id"], wrong["user_id"], wrong["course_id"],
                               wrong["question_id"], "remediating")
            return {"remediation_state": "remediating"}
        return update_knowledge_state(wrong_id, user_id)
    except Exception:
        traceback.print_exc()
        return {}


# ================================================================
# 7.5 间隔复测（设计方案 6.2 后半 + 7.1 状态机收尾）
#
# 复用现有 remediation_packages / remediation_attempts 表：
# - 复测调度存于 remediation_packages.generation_basis JSON（retestDueAt /
#   retestStartedAt / retestRound），不新增数据表；
# - 复测作答复用 remediation_attempts，以 retestStartedAt 时间为轮次分界。
# ================================================================

def _update_retest_schedule(wrong_id: int, **updates) -> dict:
    """合并更新 generation_basis 中的复测调度字段；传 None 表示删除该字段。"""
    basis = dict((_load_package(wrong_id) or {}).get("generation_basis") or {})
    for key, value in updates.items():
        if value is None:
            basis.pop(key, None)
        else:
            basis[key] = value
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE remediation_packages SET generation_basis = %s WHERE wrong_id = %s",
                (json.dumps(basis, ensure_ascii=False), int(wrong_id)),
            )
        conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        conn.close()
    return basis


def get_retest_state(wrong_id: int) -> dict:
    """间隔复测调度视图：waiting（未到期）/ ready（已到期）/ started（复测中）。"""
    package = _load_package(wrong_id)
    if not package or package.get("remediation_state") != "provisional_passed":
        return {"active": False}
    basis = package.get("generation_basis") or {}
    due_raw = basis.get("retestDueAt")
    due = False
    if due_raw:
        try:
            due = datetime.now() >= datetime.fromisoformat(str(due_raw))
        except ValueError:
            due = False
    started = bool(basis.get("retestStartedAt"))
    return {
        "active": True,
        "state": "started" if started else ("ready" if due else "waiting"),
        "due_at": due_raw,
        "round": int(basis.get("retestRound") or 1),
        "min_questions": RETEST_MIN_QUESTIONS,
        "pass_rate": REMEDIATION_PASS_RATE,
    }


def start_retest(wrong_id: int, user_id: int) -> dict:
    """开始本轮间隔复测：校验临时通过且已到期，记录复测轮起点。"""
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    package = _load_package(wrong_id)
    if (package or {}).get("remediation_state") != "provisional_passed":
        raise ValueError("当前状态不可开始间隔复测")
    retest = get_retest_state(wrong_id)
    if retest.get("state") != "ready":
        raise ValueError("间隔复测尚未到期，请按计划时间再来巩固")
    basis = package.get("generation_basis") or {}
    round_no = int(basis.get("retestRound") or 1)
    _update_retest_schedule(
        wrong_id,
        retestStartedAt=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        retestRound=round_no,
    )
    return {
        "active": True,
        "state": "started",
        "due_at": basis.get("retestDueAt"),
        "round": round_no,
        "min_questions": RETEST_MIN_QUESTIONS,
        "pass_rate": REMEDIATION_PASS_RATE,
    }


def _parse_attempt_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _retest_round_attempts(wrong_id: int, started_at: str) -> list:
    """本轮复测的作答：submitted_at ≥ 复测轮起点。"""
    try:
        start = datetime.fromisoformat(str(started_at))
    except (TypeError, ValueError):
        return []
    attempts = _list_attempts(wrong_id)
    result = []
    for attempt in attempts:
        ts = _parse_attempt_time(attempt.get("submitted_at"))
        if ts is not None and ts >= start:
            result.append(attempt)
    return result


def submit_retest(wrong_id: int, user_id: int, question_id: int,
                  student_answer: str) -> dict:
    """提交一道间隔复测作答：答满 RETEST_MIN_QUESTIONS 题后判定——

    正确率 ≥ 80%（``REMEDIATION_PASS_RATE``，设计方案 7.2）→ ``stable``（稳定掌握）；
    低于该线 → ``failed`` 回流（提高补救等级并清除复测调度，重新进入补救，设计方案 7.1）。
    """
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    package = _load_package(wrong_id)
    if (package or {}).get("remediation_state") != "provisional_passed":
        raise ValueError("当前状态不可进行间隔复测")
    started_at = (package.get("generation_basis") or {}).get("retestStartedAt")
    if not started_at:
        raise ValueError("尚未开始间隔复测")
    links = {int(item["question_id"]): item for item in _load_variant_links(wrong_id)}
    if int(question_id) not in links:
        raise ValueError("该题目不属于此错题的补救包")
    question = _load_question(question_id)
    if not question:
        raise ValueError("题目不存在")

    grade = _grade_variant(question, student_answer)
    _save_attempt(wrong, question_id, student_answer, grade)

    round_attempts = _retest_round_attempts(wrong_id, started_at)
    total = len(round_attempts)
    correct = sum(1 for a in round_attempts if a.get("is_correct"))
    if total >= RETEST_MIN_QUESTIONS:
        # 口径按设计方案 7.2：复测仍达到 80% 即记为「稳定掌握」，低于该线回流重补救
        new_state = "stable" if (correct / total) >= REMEDIATION_PASS_RATE else "failed"
    else:
        new_state = "provisional_passed"
    if new_state in ("stable", "failed"):
        _set_package_state(wrong_id, wrong["user_id"], wrong["course_id"],
                           wrong["question_id"], new_state)
        _update_retest_schedule(wrong_id, retestDueAt=None, retestStartedAt=None)
        if new_state == "failed":
            _bump_remediation_level(wrong_id)
            trigger_path_replan(wrong["user_id"], wrong["course_id"])
    return {
        "wrong_id": int(wrong_id),
        "question_id": int(question_id),
        "variant_type": links[int(question_id)]["variant_type"],
        "grade": {
            "is_correct": bool(grade.get("is_correct")),
            "score": grade.get("score", 0),
            "feedback": grade.get("feedback", ""),
            "suggestion": grade.get("suggestion", ""),
            "degraded": bool(grade.get("degraded")),
        },
        "retest": {
            "total": total,
            "correct": correct,
            "correct_rate": round(correct / total, 4) if total else 0.0,
            "min_questions": RETEST_MIN_QUESTIONS,
            "pass_rate": REMEDIATION_PASS_RATE,
            "finished": new_state in ("stable", "failed"),
            "passed": new_state == "stable",
        },
        "remediation_state": new_state,
        "remediation_state_label": REMEDIATION_STATE_LABELS.get(new_state, new_state),
        "evaluation": evaluate_remediation(wrong_id),
    }


def trigger_path_replan(user_id: int, course_id: int, mode: str = "weakness") -> bool:
    """触发学习路径重算（复用既有服务，失败不影响补救主流程）。"""
    try:
        from services.learning_path_service import generate_personalized_path

        generate_personalized_path(user_id=int(user_id), course_id=int(course_id), mode=mode)
        return True
    except Exception:
        traceback.print_exc()
        print("[补救降级] 学习路径重算失败，不影响补救结果保存")
        return False


# ================================================================
# 聚合读取（供接口层使用）
# ================================================================

def _public_questions(rows: list) -> list:
    """对学生隐藏答案与解析（判分由后端完成）。"""
    result = []
    for row in rows:
        result.append({
            "question_id": row["question_id"],
            "variant_type": row["variant_type"],
            "variant_label": VARIANT_TYPE_LABELS.get(row["variant_type"], row["variant_type"]),
            "order_num": row["order_num"],
            "type": row.get("type"),
            "stem": row.get("stem"),
            "options": row.get("options") or [],
            "difficulty": row.get("difficulty"),
        })
    return result


def get_wrong_context(wrong_id: int, user_id: int = None) -> dict:
    """公开的错题上下文读取（接口层用于鉴权与展示）。"""
    return _load_wrong_context(wrong_id, user_id)


def get_cached_diagnosis(wrong_id: int) -> dict:
    """公开的缓存诊断读取（不触发 AI 调用）。"""
    return _get_cached_diagnosis(wrong_id)


def get_remediation_bundle(wrong_id: int, user_id: int) -> dict:
    """读取补救包全量视图（不触发生成）。"""
    wrong = _load_wrong_context(wrong_id, user_id)
    if not wrong:
        raise ValueError("错题记录不存在")
    diagnosis = _get_cached_diagnosis(wrong_id)
    package = _load_package(wrong_id)
    questions = _load_variant_links(wrong_id)
    evaluation = evaluate_remediation(wrong_id)
    if package:
        state = package.get("remediation_state")
    elif wrong["is_redo_correct"]:
        state = "corrected"
    elif diagnosis:
        state = "diagnosed"
    else:
        state = "pending"
    goal_source = (diagnosis or {}).get("error_type") or ""
    if diagnosis is not None:
        diagnosis.setdefault("missing_nodes", [])
        diagnosis["missing_nodes"] = _missing_node_details(
            wrong["course_id"], diagnosis.get("missing_node_ids") or [])

    # 卡片「你的答案」：取该生在这道题上最近一次有实际内容的作答
    _ans_row = _latest_meaningful_answer(wrong["user_id"], wrong["question_id"])

    return {
        "wrong": {
            "wrong_id": wrong["id"],
            "question_id": wrong["question_id"],
            "type": wrong["type"],
            "stem": wrong["stem"],
            "options": wrong["options"],
            "answer": wrong["answer"],
            "analysis": wrong["analysis"],
            "wrong_count": wrong["wrong_count"],
            "last_wrong_at": wrong["last_wrong_at"],
            "is_redo_correct": wrong["is_redo_correct"],
            "node_ids": wrong["node_ids"],
            "student_answer": (_ans_row.get("student_answer") or ""),
            "student_answer_at": _ans_row.get("submitted_at"),
        },
        "generated": bool(package or questions),
        "diagnosis": diagnosis,
        "package": package,
        "questions": _public_questions(questions),
        "evaluation": evaluation,
        "retest": get_retest_state(wrong_id),
        "remediation_state": state,
        "remediation_state_label": REMEDIATION_STATE_LABELS.get(state, state),
        "reverse_teaching_goal": build_reverse_teaching_goal(goal_source) if goal_source else "",
    }


def generate_bundle(wrong_id: int, user_id: int, force: bool = False,
                    focus: str = "") -> dict:
    """诊断 → 讲解 → 3 道变式题，一次生成完整补救包。

    ``force=True`` 只重算诊断与讲解；变式题始终复用已有关联，
    避免反复生成造成题库污染（出题成本与重复题目）。

    ``focus`` 取 ``example`` / ``compare`` 时只补生成对应的补充讲解
    （设计方案 5.3 的「给我举例」「对比易混知识」入口），不重算诊断与讲解，
    也不动变式题与状态机。
    """
    if focus:
        if not _load_package(wrong_id):
            diagnose_error(wrong_id, user_id, force=force)
            build_explanation(wrong_id, user_id, force=force)
        build_focus_note(wrong_id, user_id, focus, force=force)
        return get_remediation_bundle(wrong_id, user_id)
    diagnose_error(wrong_id, user_id, force=force)
    build_explanation(wrong_id, user_id, force=force)
    generate_variant_questions(wrong_id, user_id, force=False)
    update_knowledge_state(wrong_id, user_id, replan=False)
    return get_remediation_bundle(wrong_id, user_id)


def get_remediation_overview(user_id: int, course_id: int, limit: int = 3) -> dict:
    """学生补救总览：错题规模、重复错误知识点、按错因分布、今日优先处理清单。"""
    conn = _conn()
    week_new = repeat_nodes = 0
    corrected_unconsolidated = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(wb.last_wrong_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)) AS week_new, "
                "SUM(wb.wrong_count >= 2) AS repeat_total, "
                "SUM(wb.is_redo_correct = 1) AS corrected_total "
                "FROM wrong_book wb WHERE wb.user_id = %s AND wb.course_id = %s",
                (int(user_id), int(course_id)),
            )
            stat = dict(cur.fetchone() or {})
            week_new = int(stat.get("week_new") or 0)
            corrected_unconsolidated = int(stat.get("corrected_total") or 0)
            cur.execute(
                "SELECT qk.node_id AS node_id, COUNT(*) AS wrong_count "
                "FROM wrong_book wb JOIN question_kp_tags qk ON wb.question_id = qk.question_id "
                "WHERE wb.user_id = %s AND wb.course_id = %s AND wb.wrong_count >= 2 "
                "GROUP BY qk.node_id ORDER BY wrong_count DESC LIMIT 5",
                (int(user_id), int(course_id)),
            )
            repeat_rows = [dict(r) for r in cur.fetchall()]
            repeat_nodes = len(repeat_rows)
            cur.execute(
                "SELECT d.error_type, COUNT(*) AS cnt FROM wrong_diagnoses d "
                "WHERE d.user_id = %s AND d.course_id = %s GROUP BY d.error_type "
                "ORDER BY cnt DESC",
                (int(user_id), int(course_id)),
            )
            error_rows = [dict(r) for r in cur.fetchall()]
            cur.execute(
                "SELECT wb.id AS wrong_id, wb.question_id, wb.wrong_count, wb.is_redo_correct, "
                "q.stem, q.type, qk.node_id AS node_id "
                "FROM wrong_book wb JOIN questions q ON wb.question_id = q.id "
                "LEFT JOIN question_kp_tags qk ON qk.question_id = wb.question_id "
                "WHERE wb.user_id = %s AND wb.course_id = %s AND wb.is_redo_correct = 0 "
                "ORDER BY wb.wrong_count DESC, wb.last_wrong_at DESC LIMIT %s",
                (int(user_id), int(course_id), int(limit)),
            )
            priority_rows = [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        repeat_rows, error_rows, priority_rows = [], [], []
    finally:
        conn.close()

    node_ids = [r.get("node_id") for r in repeat_rows if r.get("node_id")]
    node_names = {}
    if node_ids:
        for node_id in node_ids:
            detail = _node_detail(course_id, node_id)
            node_names[node_id] = detail.get("name") or node_id
    for row in repeat_rows:
        row["node_name"] = node_names.get(row.get("node_id"), row.get("node_id"))

    diagnoses = []
    if priority_rows:
        placeholders = ",".join(["%s"] * len(priority_rows))
        conn2 = _conn()
        try:
            with conn2.cursor() as cur:
                cur.execute(
                    f"SELECT wrong_id, error_type, confidence, diagnosis FROM wrong_diagnoses "
                    f"WHERE wrong_id IN ({placeholders})",
                    tuple([r["wrong_id"] for r in priority_rows]),
                )
                diagnoses = [dict(r) for r in cur.fetchall()]
        except Exception:
            traceback.print_exc()
        finally:
            conn2.close()
    diag_map = {d["wrong_id"]: d for d in diagnoses}

    priority = []
    for row in priority_rows:
        diag = diag_map.get(row["wrong_id"], {})
        node_id = row.get("node_id")
        priority.append({
            "wrong_id": row["wrong_id"],
            "question_id": row["question_id"],
            "stem": (row.get("stem") or "")[:80],
            "type": row.get("type"),
            "wrong_count": row.get("wrong_count"),
            "node_id": node_id,
            "node_name": node_names.get(node_id) or node_id,
            "error_type": diag.get("error_type"),
            "confidence": float(diag["confidence"]) if diag.get("confidence") is not None else None,
            "diagnosis": diag.get("diagnosis"),
            "actions": [
                {"key": "remediation", "label": "开始针对性补救"},
                {"key": "reverse_teaching", "label": "进入反向教学"},
            ],
        })

    total_wrong = 0
    consolidated = 0
    package_total = passed_total = retest_stable = retest_failed = 0
    conn3 = _conn()
    try:
        with conn3.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total FROM wrong_book WHERE user_id = %s AND course_id = %s",
                (int(user_id), int(course_id)),
            )
            total_wrong = int((cur.fetchone() or {}).get("total") or 0)
            # 补救包聚合（设计方案 6.3 的「补救完成率」「间隔复测通过率」）
            cur.execute(
                "SELECT "
                "COUNT(*) AS package_total, "
                "SUM(remediation_state IN ('provisional_passed','stable')) AS passed_total, "
                "SUM(remediation_state = 'stable') AS retest_stable, "
                "SUM(remediation_state = 'failed') AS retest_failed "
                "FROM remediation_packages WHERE user_id = %s AND course_id = %s",
                (int(user_id), int(course_id)),
            )
            agg = dict(cur.fetchone() or {})
            package_total = int(agg.get("package_total") or 0)
            passed_total = int(agg.get("passed_total") or 0)
            retest_stable = int(agg.get("retest_stable") or 0)
            retest_failed = int(agg.get("retest_failed") or 0)
            # 既有口径不变：已巩固 = 临时通过 + 稳定掌握
            consolidated = passed_total
            # 「已订正未巩固」：已订正错题，且补救状态不属于「临时通过 / 稳定掌握」。
            # 旧口径直接取 is_redo_correct=1 的总数，会把已巩固的也算进来（口径偏大）。
            cur.execute(
                "SELECT COUNT(*) AS total FROM wrong_book wb "
                "LEFT JOIN remediation_packages rp ON rp.wrong_id = wb.id "
                "WHERE wb.user_id = %s AND wb.course_id = %s "
                "AND wb.is_redo_correct = 1 "
                "AND (rp.remediation_state IS NULL "
                "OR rp.remediation_state NOT IN ('provisional_passed','stable'))",
                (int(user_id), int(course_id)),
            )
            corrected_unconsolidated = int((cur.fetchone() or {}).get("total") or 0)
    except Exception:
        traceback.print_exc()
        package_total = passed_total = retest_stable = retest_failed = consolidated = 0
    finally:
        conn3.close()

    retest_finished = retest_stable + retest_failed
    return {
        "user_id": int(user_id),
        "course_id": int(course_id),
        "total_wrong": total_wrong,
        "week_new_wrong": week_new,
        "repeat_node_count": repeat_nodes,
        "repeat_nodes": repeat_rows,
        "corrected_unconsolidated": corrected_unconsolidated,
        "consolidated_count": consolidated,
        "consolidation_rate": round(consolidated / total_wrong, 4) if total_wrong else 0.0,
        "error_type_distribution": error_rows,
        "priority_items": priority,
        # ---- 以下为设计方案 6.3 新增指标（只增不改，既有字段语义保持不变）----
        "remediation_total": package_total,
        "remediation_passed": passed_total,
        "remediation_completion_rate": (
            round(passed_total / package_total, 4) if package_total else 0.0),
        "retest_finished": retest_finished,
        "retest_passed": retest_stable,
        "retest_failed": retest_failed,
        "retest_pass_rate": (
            round(retest_stable / retest_finished, 4) if retest_finished else 0.0),
    }


# ================================================================
# 图谱角标聚合（设计方案 4.3 节）
# ================================================================
#
# 图谱本体是教师发布的公共数据，这里只按当前学生汇总「个人错题状态」，
# 由前端叠加成角标 / 光圈，不回写任何节点字段（纪律 D1）。

#: 角标层级，按「待处理强度」从高到低
NODE_STATE_LEVELS = ("unresolved", "retest", "consolidated")
NODE_STATE_LABELS = {
    "unresolved": "未订正",
    "retest": "待复测",
    "consolidated": "已巩固",
}
_NODE_STATE_RANK = {"unresolved": 3, "retest": 2, "consolidated": 1}


def _node_state_level(remediation_state: Any, is_redo_correct: bool) -> str:
    """单条错题 → 角标层级：未订正 / 待复测 / 已巩固（D3 状态可分级）。

    临时通过表示「等待间隔复测」，按设计方案 4.3 归为黄色「待复测」；
    仅间隔复测通过（stable）才记为绿色「已巩固」。
    """
    if remediation_state == "stable":
        return "consolidated"
    if remediation_state == "provisional_passed" \
            or remediation_state == "corrected" or is_redo_correct:
        return "retest"
    return "unresolved"


def get_node_wrong_states(user_id: int, course_id: int) -> dict:
    """按知识点汇总当前学生的错题补救状态（图谱角标数据源）。

    只读聚合：一条 SQL 关联 ``wrong_book`` / ``question_kp_tags`` /
    ``remediation_packages``，不写入任何表，失败返回空字典（不阻断图谱浏览）。
    返回 ``{node_id: {level, label, wrong_questions, wrong_count, open_count,
    repeated, halo}}``。
    """
    try:
        conn = _conn()
    except Exception:
        traceback.print_exc()
        return {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT qk.node_id AS node_id, wb.wrong_count AS wrong_count, "
                "wb.is_redo_correct AS is_redo_correct, p.remediation_state AS remediation_state "
                "FROM wrong_book wb "
                "JOIN question_kp_tags qk ON qk.question_id = wb.question_id "
                "LEFT JOIN remediation_packages p ON p.wrong_id = wb.id "
                "WHERE wb.user_id = %s AND wb.course_id = %s",
                (int(user_id), int(course_id)),
            )
            rows = [dict(r) for r in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return {}
    finally:
        try:
            conn.close()
        except Exception:
            pass

    states: dict = {}
    for row in rows:
        node_id = str(row.get("node_id") or "").strip()
        if not node_id:
            continue
        level = _node_state_level(row.get("remediation_state"), bool(row.get("is_redo_correct")))
        wrong_count = int(row.get("wrong_count") or 0)
        item = states.get(node_id)
        if item is None:
            item = {
                "node_id": node_id,
                "level": level,
                "label": NODE_STATE_LABELS[level],
                "wrong_questions": 0,
                "wrong_count": 0,
                "open_count": 0,
                "repeated": False,
                "halo": False,
            }
            states[node_id] = item
        elif _NODE_STATE_RANK[level] > _NODE_STATE_RANK[item["level"]]:
            item["level"] = level
            item["label"] = NODE_STATE_LABELS[level]
        item["wrong_questions"] += 1
        item["wrong_count"] += wrong_count
        item["repeated"] = item["repeated"] or wrong_count >= 2
        if level == "unresolved":
            item["open_count"] += 1

    # 橙色光圈 = 重复错且尚未巩固；已巩固的节点不再提示「重复错」，避免干扰。
    for item in states.values():
        item["halo"] = bool(item["repeated"] and item["level"] != "consolidated")
    return states
