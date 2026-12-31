"""AI reverse-teaching practice grounded in the published knowledge graph."""
from __future__ import annotations

import json

from neo4j_client import get_student_node_detail
from qwen_client import _call_qwen
from utils.json_cleaner import clean_json


def _context(course_id: int, node_id: str) -> tuple[dict, list[dict]]:
    node = get_student_node_detail(course_id, node_id)
    if not node:
        raise ValueError("知识点不存在或尚未发布")
    related = [
        {
            "nodeId": str(item.get("related_id") or ""),
            "nodeName": str(item.get("related_name") or ""),
            "relation": str(item.get("relation") or "RELATED"),
        }
        for item in node.get("relations", [])
        if item.get("related_id") and item.get("related_name")
    ]
    return node, related


def _fallback_question(node: dict, related: list[dict]) -> dict:
    bridge = f"，以及它和“{related[0]['nodeName']}”的联系" if related else ""
    return {
        "message": f"老师，我正在学习“{node['name']}”。你能先用自己的话解释它解决什么问题{bridge}吗？",
        "stage": "explain",
        "score": None,
        "feedback": "",
        "mastered": False,
        "weakNode": None,
        "relatedNodes": related[:5],
    }


def _safe_result(raw: dict, node: dict, related: list[dict], *, initial: bool) -> dict:
    allowed = {item["nodeId"]: item for item in related}
    weak_id = str(raw.get("weakNodeId") or "")
    weak = allowed.get(weak_id)
    message = str(raw.get("message") or raw.get("question") or "").strip()
    if not message:
        return _fallback_question(node, related)
    try:
        score = None if initial else max(0, min(100, int(raw.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    return {
        "message": message,
        "stage": str(raw.get("stage") or ("explain" if initial else "follow_up")),
        "score": score,
        "feedback": str(raw.get("feedback") or ""),
        "mastered": bool(raw.get("mastered", False)) if not initial else False,
        "weakNode": weak,
        "relatedNodes": related[:8],
    }


def reverse_teaching_turn(
    course_id: int, node_id: str, answer: str = "", history: list[dict] | None = None,
) -> dict:
    node, related = _context(course_id, node_id)
    history = [item for item in (history or []) if isinstance(item, dict)][-8:]
    related_text = "\n".join(
        f"- {item['nodeId']} | {item['nodeName']} | {item['relation']}" for item in related
    ) or "- 无直接关联知识点"
    source = str(node.get("source_text") or node.get("definition") or node.get("description") or "")
    if not answer.strip():
        instruction = "首次开场。以学生身份提出一个需要老师解释的问题，不要给答案。"
        initial = True
    else:
        instruction = (
            "老师刚刚给出了回答。先评价回答的准确性和遗漏，再以学生身份提出一个递进追问。"
            "若回答暴露出某个关联知识点不会，只能从关联知识点列表选择 weakNodeId；否则为空。"
        )
        initial = False
    prompt = f"""你是“AI学生”，用户是老师，正在通过费曼反向教学巩固知识。
当前核心知识点：{node.get('name')}
核心定义与教材证据：{source}
允许连接的相邻知识点（只能使用这些ID）：
{related_text}

最近对话：{json.dumps(history, ensure_ascii=False)}
老师本轮回答：{answer or '（尚未回答）'}
任务：{instruction}

要求：问题必须围绕当前知识点，可联系相邻知识；不得虚构图谱外知识；一次只问一个问题。
只输出JSON：
{{"message":"AI学生说的话/追问","stage":"explain|follow_up|apply|complete","score":0,"feedback":"对老师回答的具体反馈","mastered":false,"weakNodeId":"相邻节点ID或空字符串"}}
首次开场的 score 填 0、feedback 为空。回答充分时可将 mastered 设为 true，但仍给出简短总结。"""
    try:
        raw = _call_qwen(
            [{"role": "user", "content": prompt}], timeout=45, temperature=0.2, max_tokens=900,
        )
        return _safe_result(clean_json(raw), node, related, initial=initial)
    except Exception:
        if initial:
            return _fallback_question(node, related)
        bridge = related[0] if related else None
        return {
            "message": (
                f"老师，我大致明白了。那“{node['name']}”与“{bridge['nodeName']}”之间是什么关系？"
                if bridge else f"老师，你能再举一个“{node['name']}”的具体例子吗？"
            ),
            "stage": "follow_up", "score": 60,
            "feedback": "AI评估暂时不可用，已继续使用基于图谱的追问。",
            "mastered": False, "weakNode": None, "relatedNodes": related[:8],
        }
