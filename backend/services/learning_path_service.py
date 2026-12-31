"""个性化学习路径服务。

核心顺序由确定性图算法生成，保证前置关系、考试范围和时间预算可验证；
大模型不参与拓扑合法性决策。数据库不可用时仍可基于图谱和默认画像降级生成。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

VALID_MODES = {"auto", "normal", "exam", "weakness", "explore"}
MODE_WEIGHTS = {
    "auto": {"gap": .25, "goal": .22, "unlock": .15, "weak": .16,
             "review": .10, "exam": .07, "preference": .05,
             "cost": .10, "risk": .12},
    "normal": {"gap": .28, "goal": .22, "unlock": .16, "weak": .14,
               "review": .10, "exam": .06, "preference": .04,
               "cost": .10, "risk": .12},
    "exam": {"gap": .18, "goal": .18, "unlock": .08, "weak": .20,
             "review": .15, "exam": .25, "preference": .02,
             "cost": .12, "risk": .08},
    "weakness": {"gap": .30, "goal": .12, "unlock": .12, "weak": .28,
                 "review": .10, "exam": .06, "preference": .02,
                 "cost": .08, "risk": .10},
    "explore": {"gap": .18, "goal": .22, "unlock": .12, "weak": .08,
                "review": .06, "exam": .02, "preference": .24,
                "cost": .08, "risk": .08},
}

FEATURE_LABELS = {
    "gap": "掌握缺口", "goal": "目标相关", "unlock": "解锁价值",
    "weak": "薄弱程度", "review": "复习紧迫", "exam": "考试重要",
    "preference": "偏好匹配", "cost": "时间成本", "risk": "学习风险",
}


@dataclass
class NodeState:
    mastery: float = .35
    system_mastery: float = .35
    self_mastery: float = .35
    confidence: float = .15
    review_due: float = 0.0
    weak: float = 0.0
    frustration: float = 0.0
    exam_scope: bool = False
    status: str = "unknown"
    attempts: int = 0
    wrong_count: int = 0
    correct_rate: float | None = None
    provisional_pass: bool = False
    pass_count: int = 0
    failure_count: int = 0


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _sigmoid(value: float) -> float:
    return 1.0 / (1.0 + math.exp(-value))


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc)
    except (TypeError, ValueError):
        return None


def estimate_node_state(mark: dict | None, practice: dict | None,
                        wrong: dict | None, now: datetime | None = None) -> NodeState:
    """融合自评、作答和错题证据，得到可解释的V1掌握状态。"""
    mark = mark or {}
    practice = practice or {}
    wrong = wrong or {}
    now = now or datetime.now(timezone.utc)

    status_prior = {
        "mastered": 1.0, "proficient": .8, "basic": .6,
        "aware": .4, "learning": .45, "unfamiliar": .1,
    }
    prior = status_prior.get(mark.get("status"), .35)
    attempts = int(practice.get("attempts") or 0)
    correct = int(practice.get("correct_count") or 0)
    correct_rate = correct / attempts if attempts else None
    wrong_count = int(wrong.get("wrong_count") or 0)
    redo_correct = bool(wrong.get("is_redo_correct"))

    q = correct_rate if correct_rate is not None else .5
    recovery = 1.0 if redo_correct else 0.0
    self_report = prior
    recent_error = _clamp(wrong_count / 5.0)
    raw = -0.4 + 2.4 * q + 1.2 * recovery + .4 * self_report - 1.0 * recent_error
    evidence_mastery = _sigmoid(raw)
    # 有客观学习证据时使用固定、可答辩的融合公式：系统证据 75% + 学生自评 25%。
    # 没有作答/错题证据时不伪造系统判断，暂以自评作为冷启动值。
    has_system_evidence = attempts > 0 or wrong_count > 0
    mastery = .75 * evidence_mastery + .25 * prior if has_system_evidence else prior

    last_at = _parse_dt(practice.get("last_attempt_at") or mark.get("updated_at"))
    days = max(0.0, (now - last_at).total_seconds() / 86400) if last_at else 0.0
    review_due = _clamp((days - 14.0) / 21.0) if mastery >= .70 else 0.0
    mastery = _clamp(mastery - review_due * .12)
    confidence = _clamp(.12 + (.18 if mark else 0) + attempts * .13 + min(wrong_count, 3) * .04, 0, .95)
    weak = _clamp((1 - mastery) * .65 + recent_error * .35)
    failure_count = int(mark.get("task_failure_count") or 0)
    pass_count = int(mark.get("task_pass_count") or 0)
    provisional_pass = bool(mark.get("provisional_pass"))
    frustration = _clamp((recent_error * .65 + (1 - q) * .35 if attempts else recent_error * .5)
                         + min(failure_count, 3) * .10)

    if confidence < .25:
        state_status = "unknown"
    elif mastery >= .80 and confidence >= .60 and attempts >= 1:
        state_status = "mastered"
    elif review_due >= .65:
        state_status = "review_due"
    elif provisional_pass:
        state_status = "provisional"
    elif frustration >= .72:
        state_status = "blocked"
    else:
        state_status = "learning"
    return NodeState(
        mastery=round(mastery, 4), system_mastery=round(evidence_mastery, 4),
        self_mastery=round(prior, 4), confidence=round(confidence, 4),
        review_due=round(review_due, 4), weak=round(weak, 4),
        frustration=round(frustration, 4), exam_scope=bool(mark.get("exam_scope")),
        status=state_status, attempts=attempts, wrong_count=wrong_count,
        correct_rate=round(correct_rate, 4) if correct_rate is not None else None,
        provisional_pass=provisional_pass, pass_count=pass_count,
        failure_count=failure_count,
    )


def _load_evidence(user_id: int, course_id: int) -> tuple[dict, dict, dict, list[str]]:
    from mysql_client import get_connection

    marks, practice, wrong = {}, {}, {}
    warnings: list[str] = []
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT node_id, status, exam_scope, updated_at
                       FROM study_progress WHERE user_id=%s AND course_id=%s""",
                    (user_id, course_id),
                )
                marks = {row["node_id"]: row for row in cur.fetchall()}
                cur.execute(
                    """SELECT t.node_id, COUNT(*) AS attempts,
                              SUM(CASE WHEN s.is_correct=1 THEN 1 ELSE 0 END) AS correct_count,
                              MAX(s.submitted_at) AS last_attempt_at
                       FROM submissions s
                       JOIN questions q ON q.id=s.question_id
                       JOIN question_kp_tags t ON t.question_id=q.id
                       WHERE s.user_id=%s AND q.course_id=%s
                       GROUP BY t.node_id""",
                    (user_id, course_id),
                )
                practice = {row["node_id"]: row for row in cur.fetchall()}
                cur.execute(
                    """SELECT t.node_id, SUM(wb.wrong_count) AS wrong_count,
                              MIN(wb.is_redo_correct) AS is_redo_correct,
                              MAX(wb.last_wrong_at) AS last_wrong_at
                       FROM wrong_book wb
                       JOIN question_kp_tags t ON t.question_id=wb.question_id
                       WHERE wb.user_id=%s AND wb.course_id=%s
                       GROUP BY t.node_id""",
                    (user_id, course_id),
                )
                wrong = {row["node_id"]: row for row in cur.fetchall()}
                try:
                    cur.execute(
                        """SELECT JSON_UNQUOTE(JSON_EXTRACT(node_ids,'$[0]')) AS node_id,
                                  SUM(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(value_json,'$.passed'))='true' THEN 1 ELSE 0 END) AS pass_count,
                                  SUM(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(value_json,'$.passed'))='false' THEN 1 ELSE 0 END) AS failure_count,
                                  MAX(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(value_json,'$.passed'))='true' THEN occurred_at END) AS last_pass_at
                           FROM learning_events
                           WHERE user_id=%s AND course_id=%s AND event_type='path_task_completed'
                           GROUP BY JSON_UNQUOTE(JSON_EXTRACT(node_ids,'$[0]'))""",
                        (user_id, course_id),
                    )
                    for row in cur.fetchall():
                        node_id = row.get("node_id")
                        if not node_id:
                            continue
                        marks.setdefault(node_id, {})
                        marks[node_id]["task_pass_count"] = int(row.get("pass_count") or 0)
                        marks[node_id]["task_failure_count"] = int(row.get("failure_count") or 0)
                        last_pass = _parse_dt(row.get("last_pass_at"))
                        if last_pass and (datetime.now(timezone.utc) - last_pass).total_seconds() <= 7 * 86400:
                            marks[node_id]["provisional_pass"] = int(row.get("pass_count") or 0) > 0
                except Exception:
                    pass  # 旧库尚无事件表时保持向后兼容
        finally:
            conn.close()
    except Exception as exc:
        warnings.append(f"学习证据读取失败，已使用图谱和默认画像降级：{type(exc).__name__}")
    return marks, practice, wrong, warnings


def _normalise_graph(graph: dict) -> tuple[dict[str, dict], list[dict]]:
    nodes = {}
    for raw in graph.get("nodes", []):
        node_id = str(raw.get("id") or raw.get("node_id") or "").strip()
        if not node_id:
            continue
        node = dict(raw)
        node["id"] = node_id
        node["label"] = str(raw.get("label") or raw.get("name") or node_id)
        normalized_label = "".join(node["label"].lower().split())
        normalized_type = "".join(str(raw.get("type") or "").lower().split())
        normalized_id = node_id.lower().replace("_", "")
        # “课程首页/课程总览”是导航容器而非学习任务，不能出现在个性化路径中。
        if normalized_label in {"课程首页", "课程主页", "课程总览", "首页"} or normalized_type in {
            "课程", "课程根节点", "course", "course_root", "courseroot", "navigation", "导航",
        } or normalized_id == "courseroot":
            continue
        node["difficulty"] = str(raw.get("difficulty") or "medium").lower()
        node["estimated_minutes"] = int(raw.get("estimated_minutes") or raw.get("estimatedMinutes") or 20)
        nodes[node_id] = node
    edges = []
    for raw in graph.get("edges", []):
        source, target = str(raw.get("source") or ""), str(raw.get("target") or "")
        relation = str(raw.get("relation") or raw.get("relType") or "").upper()
        if source in nodes and target in nodes and source != target:
            edges.append({"source": source, "target": target, "relation": relation,
                          "enabled": raw.get("enabled", True),
                          "confidence": float(raw.get("confidence", 1.0) or 1.0)})
    return nodes, edges


def _safe_prerequisites(node_ids: set[str], edges: list[dict]) -> tuple[dict[str, set[str]], list[str]]:
    """构造可用于在线推荐的DAG；循环边被安全降级并明确告警。"""
    prereqs: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    for edge in edges:
        if edge["relation"] == "PREREQUISITE" and edge["enabled"] and edge["confidence"] >= .55:
            prereqs[edge["target"]].add(edge["source"])
    warnings = []
    while True:
        indegree = {n: len(ps) for n, ps in prereqs.items()}
        children: dict[str, set[str]] = defaultdict(set)
        for child, parents in prereqs.items():
            for parent in parents:
                children[parent].add(child)
        queue = sorted(n for n, degree in indegree.items() if degree == 0)
        visited = []
        while queue:
            node = queue.pop(0); visited.append(node)
            for child in sorted(children[node]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child); queue.sort()
        cyclic = sorted(node_ids - set(visited))
        if not cyclic:
            break
        victim = cyclic[0]
        parent = sorted(prereqs[victim] & set(cyclic))[0]
        prereqs[victim].remove(parent)
        warnings.append(f"检测到前置关系环，已将 {parent}→{victim} 临时降级为软约束，请教师复核。")
    return prereqs, warnings


def _goal_nodes(nodes: dict[str, dict], states: dict[str, NodeState], mode: str,
                learning_goal: str) -> set[str]:
    goal = (learning_goal or "").strip().lower()
    matches = {nid for nid, n in nodes.items()
               if goal and goal not in {"学习课程内容", "课程内容"}
               and (goal in n["label"].lower() or n["label"].lower() in goal)}
    if matches:
        return matches
    if mode == "exam":
        scoped = {nid for nid, state in states.items() if state.exam_scope}
        if scoped:
            return scoped
    if mode == "weakness":
        ranked = sorted(nodes, key=lambda nid: (states[nid].weak, states[nid].wrong_count), reverse=True)
        return set(ranked[:max(3, min(8, len(ranked)))])
    return {nid for nid in nodes if states[nid].status != "mastered"} or set(nodes)


def _adaptive_weights(states: dict[str, NodeState], exam_urgency: float = 0.0) -> tuple[dict[str, float], dict[str, float]]:
    """根据本人的学习证据连续调权，代替让学生手动选择四种策略。"""
    values = list(states.values()) or [NodeState()]
    weak_pressure = sum(state.weak for state in values) / len(values)
    wrong_pressure = sum(_clamp(state.wrong_count / 3) for state in values) / len(values)
    review_pressure = sum(state.review_due for state in values) / len(values)
    unknown_pressure = sum(1 for state in values if state.status == "unknown") / len(values)
    exam_coverage = sum(1 for state in values if state.exam_scope) / len(values)
    weights = dict(MODE_WEIGHTS["auto"])
    weights["weak"] += .16 * max(weak_pressure, wrong_pressure)
    weights["review"] += .14 * review_pressure
    weights["gap"] += .08 * unknown_pressure
    weights["exam"] += .10 * exam_coverage + .12 * _clamp(exam_urgency)
    weights["risk"] += .06 * wrong_pressure
    signals = {
        "weakPressure": round(weak_pressure, 3),
        "wrongPressure": round(wrong_pressure, 3),
        "reviewPressure": round(review_pressure, 3),
        "unknownPressure": round(unknown_pressure, 3),
        "examCoverage": round(exam_coverage, 3),
    }
    return weights, signals


def _closure(targets: set[str], prereqs: dict[str, set[str]]) -> set[str]:
    result, stack = set(targets), list(targets)
    while stack:
        child = stack.pop()
        for parent in prereqs.get(child, set()):
            if parent not in result:
                result.add(parent); stack.append(parent)
    return result


def _descendant_value(node_id: str, targets: set[str], prereqs: dict[str, set[str]]) -> float:
    children: dict[str, set[str]] = defaultdict(set)
    for child, parents in prereqs.items():
        for parent in parents:
            children[parent].add(child)
    seen, frontier, value, depth = {node_id}, [node_id], 0.0, 0
    while frontier and depth < 4:
        next_frontier = []
        for current in frontier:
            for child in children[current]:
                if child in seen:
                    continue
                seen.add(child); next_frontier.append(child)
                value += (1.0 if child in targets else .35) * (.65 ** depth)
        frontier = next_frontier; depth += 1
    return _clamp(value / 3.0)


def _estimate_minutes(node: dict, state: NodeState, speed_factor: float = 1.0) -> int:
    base = int(node.get("estimated_minutes") or 20)
    difficulty = {"easy": .8, "medium": 1.0, "hard": 1.3}.get(node.get("difficulty"), 1.0)
    if state.status == "review_due":
        difficulty *= .55
    if state.status == "unknown":
        difficulty *= .45
    return max(5, min(90, int(round(base * difficulty * speed_factor / 5) * 5)))


def _reason(node: dict, state: NodeState, features: dict[str, float],
            missing_prereqs: int) -> str:
    parts = []
    if missing_prereqs:
        parts.append("它是后续目标的必要前置")
    if state.wrong_count:
        parts.append(f"关联错题累计{state.wrong_count}次")
    if state.correct_rate is not None and state.correct_rate < .8:
        parts.append(f"近期正确率{round(state.correct_rate * 100)}%")
    if state.status == "review_due":
        parts.append("已到复习窗口")
    if features["exam"] >= .9:
        parts.append("属于考试范围")
    if state.status == "unknown":
        parts.append("当前证据不足，建议先诊断")
    return "；".join(parts[:3]) or f"对当前学习目标贡献较高，完成后可继续解锁后续知识点"


def parse_adjustment(instruction: str | None, mode: str, budget_minutes: int,
                     max_steps: int) -> tuple[str, int, int, list[str]]:
    text = (instruction or "").strip()
    changes = []
    if not text:
        return mode, budget_minutes, max_steps, changes
    if any(word in text for word in ("薄弱", "重点复习", "补弱")):
        mode = "weakness"; changes.append("已提高薄弱知识优先级")
    if any(word in text for word in ("考试", "冲刺", "考点")):
        mode = "exam"; changes.append("已聚焦考试范围")
    if any(word in text for word in ("探索", "兴趣", "拓展")):
        mode = "explore"; changes.append("已切换兴趣探索模式")
    if any(word in text for word in ("精简", "时间紧", "更快", "缩短")):
        budget_minutes = min(budget_minutes, 40); max_steps = min(max_steps, 4)
        changes.append("已压缩为核心短路径")
    if any(word in text for word in ("更稳", "补基础", "详细")):
        max_steps = max(max_steps, 7); changes.append("已增加基础与验证步骤")
    return mode, budget_minutes, max_steps, changes


def _validate_intent(raw: dict | None, nodes: dict[str, dict], budget_minutes: int,
                     max_steps: int) -> tuple[dict, list[str]]:
    """第一层校验：只接收白名单字段，并限制数值、知识点和指令长度。"""
    raw = raw if isinstance(raw, dict) else {}
    labels = {node["label"]: nid for nid, node in nodes.items()}
    allowed_ids = set(nodes)
    warnings = []
    intent = {
        "budgetMinutes": budget_minutes, "maxSteps": max_steps,
        "focusNodeIds": [], "skipNodeIds": [], "weightBoosts": {},
        "explanation": "",
    }
    try:
        intent["budgetMinutes"] = max(10, min(480, int(raw.get("budgetMinutes", budget_minutes))))
        intent["maxSteps"] = max(1, min(20, int(raw.get("maxSteps", max_steps))))
    except (TypeError, ValueError):
        warnings.append("大模型返回了无效的时间或步骤数，已使用原设置")
    for field in ("focusNodeIds", "skipNodeIds"):
        values = raw.get(field, []) if isinstance(raw.get(field, []), list) else []
        resolved = []
        for value in values[:12]:
            key = str(value).strip()
            node_id = key if key in allowed_ids else labels.get(key)
            if node_id and node_id not in resolved:
                resolved.append(node_id)
            elif key:
                warnings.append(f"已忽略图谱中不存在的知识点：{key[:30]}")
        intent[field] = resolved
    boosts = raw.get("weightBoosts", {}) if isinstance(raw.get("weightBoosts"), dict) else {}
    for key in ("gap", "goal", "unlock", "weak", "review", "exam", "preference"):
        try:
            if key in boosts:
                intent["weightBoosts"][key] = round(_clamp(float(boosts[key]), 0, .3), 3)
        except (TypeError, ValueError):
            warnings.append(f"已忽略无效权重：{key}")
    intent["explanation"] = str(raw.get("explanation") or "")[:240]
    return intent, warnings


def _parse_adjustment_locally(instruction: str | None, nodes: dict[str, dict],
                              budget_minutes: int, max_steps: int) -> tuple[dict, list[str], str]:
    """离线语义解析：无需大模型，识别调整动作、知识点近似名称和时间要求。"""
    text = (instruction or "").strip()
    intent, warnings = _validate_intent({}, nodes, budget_minutes, max_steps)
    if not text:
        return intent, warnings, "algorithm"

    _, local_budget, local_steps, changes = parse_adjustment(text, "auto", budget_minutes, max_steps)
    minute_match = re.search(r"(\d{1,3})\s*分钟", text)
    if minute_match:
        local_budget = max(10, min(480, int(minute_match.group(1))))
        changes.append(f"学习时间调整为{local_budget}分钟")
    step_match = re.search(r"(\d{1,2})\s*(?:步|个知识点|项)", text)
    if step_match:
        local_steps = max(1, min(20, int(step_match.group(1))))
        changes.append(f"路径调整为最多{local_steps}步")
    intent["budgetMinutes"], intent["maxSteps"] = local_budget, local_steps

    normalized = re.sub(r"[\s，。！？、,.!?]", "", text).lower()
    action_focus = any(word in text for word in ("重学", "重新学", "重点", "优先", "先学", "复习", "加强", "想看"))
    action_skip = any(word in text for word in ("跳过", "不学", "移除", "删除"))
    candidates = []
    for node_id, node in nodes.items():
        label = re.sub(r"[\s·（）()_-]", "", node["label"]).lower()
        if not label:
            continue
        direct = label in normalized or normalized.find(label) >= 0
        overlap = len(set(label) & set(normalized)) / max(1, min(len(set(label)), 5))
        common_pairs = sum(1 for index in range(max(0, len(label) - 1)) if label[index:index + 2] in normalized)
        score = (2.0 if direct else 0.0) + overlap + common_pairs * .45
        if score >= .75:
            candidates.append((score, node_id, node["label"]))
    candidates.sort(reverse=True)
    matched = [item[1] for item in candidates[:3]]
    if action_skip:
        intent["skipNodeIds"] = matched
    elif action_focus or matched:
        intent["focusNodeIds"] = matched
        if matched:
            intent["weightBoosts"] = {"goal": .3, "weak": .12}
    if matched:
        names = "、".join(nodes[node_id]["label"] for node_id in matched)
        action = "跳过" if action_skip else "优先学习"
        changes.append(f"已识别为{action}：{names}")
    elif action_focus or action_skip:
        warnings.append("没有在当前课程图谱中匹配到你提到的知识点，请使用图谱中的完整名称")
    intent["explanation"] = "；".join(dict.fromkeys(changes)) or "已保留原路径设置"
    return intent, warnings, "rules"


def _audit_planned_path(result: dict, nodes: dict[str, dict], prereqs: dict[str, set[str]],
                        budget_minutes: int) -> dict:
    """第二层校验：审计算法输出的节点、重复项、前置顺序和预算。"""
    path = list(result.get("path") or [])
    issues = []
    if len(path) != len(set(path)):
        issues.append("路径存在重复知识点")
    invalid = [nid for nid in path if nid not in nodes]
    if invalid:
        issues.append(f"路径包含 {len(invalid)} 个图谱外知识点")
    positions = {nid: index for index, nid in enumerate(path)}
    for child in path:
        for parent in prereqs.get(child, set()):
            if parent in positions and positions[parent] > positions[child]:
                issues.append(f"前置顺序错误：{nodes[parent]['label']} 应先于 {nodes[child]['label']}")
    total = int(result.get("total_estimated_minutes") or 0)
    if len(path) > 1 and total > budget_minutes:
        issues.append(f"预计用时 {total} 分钟超过预算 {budget_minutes} 分钟")
    return {"passed": not issues, "checks": {
        "nodesExist": not invalid, "noDuplicates": len(path) == len(set(path)),
        "prerequisitesValid": not any("前置顺序" in issue for issue in issues),
        "withinBudget": not any("超过预算" in issue for issue in issues),
    }, "issues": issues}


def plan_path(graph: dict, states: dict[str, NodeState], mode: str = "normal",
              learning_goal: str = "学习课程内容", budget_minutes: int = 120,
              max_steps: int = 7, current_path: list[str] | None = None,
              adjustment_instruction: str | None = None,
              exam_urgency: float = 0.0, target_mastery: float = .8,
              validated_intent: dict | None = None) -> dict:
    """纯函数规划入口，便于单元测试和离线回放。"""
    mode = mode if mode in VALID_MODES else "auto"
    mode, budget_minutes, max_steps, changes = parse_adjustment(
        adjustment_instruction, mode, max(10, budget_minutes), max(1, min(max_steps, 20))
    )
    nodes, edges = _normalise_graph(graph)
    if not nodes:
        return {"mode": mode, "path": [], "steps": [], "warnings": ["课程图谱暂无知识点。"],
                "confidence": 0.0, "summary": "请先由教师生成或发布课程知识图谱。"}
    states = {nid: states.get(nid, NodeState()) for nid in nodes}
    intent, intent_warnings = _validate_intent(validated_intent, nodes, budget_minutes, max_steps)
    budget_minutes, max_steps = intent["budgetMinutes"], intent["maxSteps"]
    prereqs, warnings = _safe_prerequisites(set(nodes), edges)
    warnings.extend(intent_warnings)
    goal_text = (learning_goal or "").strip().lower()
    goal_is_specific = bool(goal_text and goal_text not in {"学习课程内容", "课程内容"})
    explicit_matches = {
        nid for nid, node in nodes.items()
        if goal_is_specific and (goal_text in node["label"].lower() or node["label"].lower() in goal_text)
    }
    targets = _goal_nodes(nodes, states, mode, learning_goal)
    targets.update(intent["focusNodeIds"])
    if goal_is_specific and not explicit_matches:
        warnings.append(
            f"暂未在课程知识图谱中精确匹配“{learning_goal}”，已按当前策略规划未掌握内容。"
            "建议输入课程中的具体知识点名称以获得更聚焦的路径。"
        )
    needed = _closure(targets, prereqs)
    stable_mastered = {nid for nid, state in states.items()
                       if state.mastery >= .80 and state.confidence >= .60 and state.status == "mastered"}
    provisional_mastered = {nid for nid, state in states.items() if state.provisional_pass}
    effective_mastered = stable_mastered | provisional_mastered
    remaining = needed - effective_mastered
    if not remaining:
        return {"mode": mode, "path": [], "steps": [], "warnings": warnings,
                "confidence": .9, "summary": "当前目标已达到掌握标准，可进行短测或拓展学习。",
                "changes": changes, "goal_nodes": sorted(targets)}

    weights, adaptive_signals = (_adaptive_weights(states, exam_urgency)
                                 if mode == "auto" else (dict(MODE_WEIGHTS[mode]), {}))
    for key, boost in intent["weightBoosts"].items():
        weights[key] += boost
    exam_urgency = _clamp(exam_urgency)
    target_mastery = _clamp(target_mastery, .6, .95)
    if mode == "exam":
        # 临近考试时进一步提高考点/复习权重；仍由前置 DAG 保证顺序合法。
        weights["exam"] += .12 * exam_urgency
        weights["review"] += .08 * exam_urgency
    selected, selected_set, elapsed = [], set(), 0
    previous = set(current_path or [])
    while remaining and len(selected) < max_steps:
        completed = effective_mastered | selected_set
        available = [nid for nid in remaining if prereqs[nid] <= completed
                     and (nid not in intent["skipNodeIds"] or nid in targets)]
        if not available:
            warnings.append("存在无法满足的前置约束，已停止扩展路径。")
            break
        scored = []
        for nid in available:
            state, node = states[nid], nodes[nid]
            minutes = _estimate_minutes(node, state)
            features = {
                "gap": _clamp((target_mastery - state.mastery) / max(target_mastery, .01)),
                "goal": 1.0 if nid in targets else .65,
                "unlock": _descendant_value(nid, targets, prereqs),
                "weak": state.weak,
                "review": state.review_due,
                "exam": (.65 + .35 * exam_urgency) if state.exam_scope else 0.0,
                "preference": .8 if mode == "explore" and node.get("type") in {"应用实例", "实验", "案例"} else .25,
                "cost": _clamp(minutes / max(budget_minutes, 1)),
                "risk": state.frustration,
            }
            score = sum(weights[k] * features[k] for k in ("gap", "goal", "unlock", "weak", "review", "exam", "preference"))
            score -= weights["cost"] * features["cost"] + weights["risk"] * features["risk"]
            if nid in previous:
                score += .04  # 路径迟滞：新证据不强时尽量保持稳定
            scored.append((score, nid, minutes, features))
        scored.sort(key=lambda item: (-item[0], item[1]))
        feasible = [item for item in scored if elapsed + item[2] <= budget_minutes]
        choice = feasible[0] if feasible else (scored[0] if not selected else None)
        if choice is None:
            break
        score, nid, minutes, features = choice
        selected.append((nid, score, minutes, features)); selected_set.add(nid)
        remaining.remove(nid); elapsed += minutes

    children: dict[str, set[str]] = defaultdict(set)
    for child, parents in prereqs.items():
        for parent in parents:
            children[parent].add(child)
    hierarchy_children: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge["relation"] in {"CONTAINS", "SUB_CONCEPT"}:
            hierarchy_children[edge["source"]].append(edge["target"])

    steps, reasons, estimates = [], {}, {}
    for index, (nid, score, minutes, features) in enumerate(selected, 1):
        state, node = states[nid], nodes[nid]
        task_type = "diagnostic" if state.status == "unknown" else (
            "review" if state.status == "review_due" else (
                "deliberate_practice" if state.weak >= .65 else "concept_learning"))
        text = _reason(node, state, features, len(prereqs[nid] - effective_mastered))
        completion = {"minQuestions": 3,
                      "correctRate": .8, "withoutHint": task_type != "diagnostic"}
        score_breakdown = []
        for feature_name in ("gap", "goal", "unlock", "weak", "review", "exam", "preference", "cost", "risk"):
            direction = -1 if feature_name in {"cost", "risk"} else 1
            contribution = direction * weights[feature_name] * features[feature_name]
            score_breakdown.append({
                "key": feature_name,
                "label": FEATURE_LABELS[feature_name],
                "rawValue": round(features[feature_name], 4),
                "weight": round(weights[feature_name], 4),
                "contribution": round(contribution * 100, 1),
                "direction": "negative" if direction < 0 else "positive",
            })
        if nid in previous:
            score_breakdown.append({
                "key": "stability", "label": "路径稳定", "rawValue": 1,
                "weight": .04, "contribution": 4.0, "direction": "positive",
            })
        score_breakdown.sort(key=lambda item: abs(item["contribution"]), reverse=True)

        dependency_nodes = [{
            "nodeId": parent,
            "nodeName": nodes[parent]["label"],
            "status": states[parent].status,
            "mastery": states[parent].mastery,
            "satisfied": parent in stable_mastered or parent in selected_set,
            "inCurrentPath": parent in selected_set,
        } for parent in sorted(prereqs[nid])]
        unlock_nodes = [{
            "nodeId": child,
            "nodeName": nodes[child]["label"],
            "isGoal": child in targets,
            "inCurrentPath": child in selected_set,
        } for child in sorted(children[nid])[:6]]

        next_node_id = selected[index][0] if index < len(selected) else None
        next_node_name = nodes[next_node_id]["label"] if next_node_id else "完成本轮学习目标"
        threshold = round(completion["correctRate"] * 100)
        fail_task_type = "concept_learning" if task_type == "diagnostic" else "deliberate_practice"
        branch = {
            "conditionLabel": f"完成至少{completion['minQuestions']}题，正确率达到{threshold}%"
                              + ("且不使用提示" if completion["withoutHint"] else ""),
            "pass": {"label": "达标，进入下一步", "nextNodeId": next_node_id,
                     "nextNodeName": next_node_name},
            "fail": {"label": "未达标，进入补救任务", "taskType": fail_task_type,
                     "taskName": f"{node['label']}基础补救与针对练习",
                     "estimatedMinutes": max(10, min(25, round(minutes * .6 / 5) * 5)),
                     "thenReturnTo": nid},
        }
        intervention_level = min(3, state.failure_count)
        intervention = {
            "level": intervention_level,
            "label": ["常规学习", "降低难度", "补充前置知识", "建议教师协助"][intervention_level],
            "actions": (["按当前任务完成学习"] if intervention_level == 0 else
                        ["降低题目难度", "增加示例讲解"] if intervention_level == 1 else
                        ["回退到前置知识", "使用分步提示", "减少单次题量"] if intervention_level == 2 else
                        ["暂停重复刷题", "更换学习材料", "建议向教师或AI助教求助"]),
        }

        if task_type in {"diagnostic", "deliberate_practice"}:
            destination = {"type": "path_task", "label": "开始答题", "routeName": "PathTask"}
        elif task_type == "review":
            destination = {"type": "path_task", "label": "开始复习检测", "routeName": "PathTask"}
        else:
            destination = {"type": "knowledge_detail", "label": "进入知识点学习", "routeName": "StudentGraph"}

        step = {
            "stepId": f"step-{index}", "nodeId": nid, "nodeName": node["label"],
            "taskType": task_type, "estimatedMinutes": minutes,
            "score": round(score, 4), "reason": text,
            "recommendationScore": round(_clamp(score) * 100),
            "scoreBreakdown": score_breakdown,
            "evidence": {"mastery": state.mastery, "systemMastery": state.system_mastery,
                         "selfMastery": state.self_mastery, "confidence": state.confidence,
                         "correctRate": state.correct_rate, "wrongCount": state.wrong_count,
                         "examScope": state.exam_scope},
            "completionRule": completion,
            "dependencies": dependency_nodes,
            "unlocks": unlock_nodes,
            "branch": branch,
            "destination": destination,
            "intervention": intervention,
            "subKnowledge": [{
                "nodeId": child,
                "nodeName": nodes[child]["label"],
                "description": str(nodes[child].get("description") or nodes[child].get("definition") or "理解该子知识点的概念、作用与典型应用。"),
                "mastery": states[child].mastery,
            } for child in sorted(hierarchy_children.get(nid, []), key=lambda child: nodes[child]["label"])[:8]],
            "learningItems": [
                {"type": "concept", "title": "概念学习", "detail": str(node.get("description") or node.get("definition") or f"理解{node['label']}的核心概念和关键规则。"), "minutes": max(3, round(minutes * .4))},
                {"type": "example", "title": "示例理解", "detail": f"结合典型示例，明确{node['label']}在实际问题中的使用方法。", "minutes": max(3, round(minutes * .25))},
                {"type": "practice", "title": "练习检测", "detail": f"完成至少{completion['minQuestions']}题并达到{round(completion['correctRate'] * 100)}%正确率。", "minutes": max(4, minutes - max(3, round(minutes * .4)) - max(3, round(minutes * .25)))},
            ],
        }
        steps.append(step)
        reasons[nid] = reasons[node["label"]] = text
        estimates[nid] = estimates[node["label"]] = minutes

    confidences = [states[nid].confidence for nid, *_ in selected]
    confidence = round(sum(confidences) / len(confidences), 2) if confidences else 0.0
    summary = (f"已按“{learning_goal}”安排 {len(steps)} 个任务，预计 {elapsed} 分钟。"
               "系统优先补齐必要基础，再结合你的掌握情况、错题和可用时间排序。")
    if changes:
        summary += " " + "；".join(changes) + "。"
    main_edges = [{"source": steps[i]["nodeId"], "target": steps[i + 1]["nodeId"],
                   "type": "NEXT"} for i in range(max(0, len(steps) - 1))]
    dependency_edges = []
    selected_ids = {step["nodeId"] for step in steps}
    for child in selected_ids:
        for parent in prereqs[child]:
            dependency_edges.append({
                "source": parent, "target": child, "type": "PREREQUISITE",
                "sourceName": nodes[parent]["label"], "targetName": nodes[child]["label"],
                "inCurrentPath": parent in selected_ids,
            })
    result = {
        "mode": mode, "path": [s["nodeId"] for s in steps], "steps": steps,
        "reasons": reasons, "estimated_time": estimates,
        "highlight_nodes": [s["nodeId"] for s in steps[:3]],
        "summary": summary, "warnings": warnings, "confidence": confidence,
        "total_estimated_minutes": elapsed, "changes": changes,
        "goal_nodes": sorted(targets),
        "algorithm_details": {
            "masteryFormula": "有客观证据时：综合掌握度=系统判断×75%+学生自评×25%",
            "targetMastery": round(target_mastery, 2),
            "examUrgency": round(exam_urgency, 2),
            "constraint": "所有任务均满足知识图谱前置关系后才可进入路径",
            "adaptiveSignals": adaptive_signals,
            "strategy": "系统自动根据薄弱度、错题、遗忘、目标、考试范围和时间预算连续调权",
        },
        "decision_map": {
            "mainEdges": main_edges,
            "dependencyEdges": dependency_edges,
            "branchCount": len(steps),
            "goalNodeIds": sorted(targets),
        },
    }
    result["validation"] = _audit_planned_path(result, nodes, prereqs, budget_minutes)
    if not result["validation"]["passed"]:
        result["warnings"].extend(result["validation"]["issues"])
        result["rejected_path"] = list(result["path"])
        result["path"], result["steps"] = [], []
        result["total_estimated_minutes"] = 0
        result["summary"] = "路径安全校验未通过，系统已阻止发布本次结果，请重新生成或联系教师检查图谱。"
    return result


def _ensure_tables() -> None:
    from mysql_client import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS learning_events (
                event_id VARCHAR(40) PRIMARY KEY, user_id INT NOT NULL, course_id INT NOT NULL,
                node_ids JSON, event_type VARCHAR(40) NOT NULL, value_json JSON,
                quality DECIMAL(6,5) NOT NULL DEFAULT 1, source_version VARCHAR(60),
                occurred_at DATETIME(3) NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_learning_event_user_course_time(user_id, course_id, occurred_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cur.execute("""CREATE TABLE IF NOT EXISTS knowledge_state (
                user_id INT NOT NULL, course_id INT NOT NULL, node_id VARCHAR(100) NOT NULL,
                mastery DECIMAL(6,5) NOT NULL, confidence DECIMAL(6,5) NOT NULL,
                review_due DECIMAL(6,5) NOT NULL DEFAULT 0, weak_score DECIMAL(6,5) NOT NULL DEFAULT 0,
                frustration DECIMAL(6,5) NOT NULL DEFAULT 0, state VARCHAR(20) NOT NULL,
                evidence_json JSON, model_version VARCHAR(30) NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY(user_id, course_id, node_id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cur.execute("""CREATE TABLE IF NOT EXISTS learning_paths (
                id VARCHAR(40) PRIMARY KEY, user_id INT NOT NULL, course_id INT NOT NULL,
                mode VARCHAR(20) NOT NULL, learning_goal VARCHAR(500), status VARCHAR(20) DEFAULT 'active',
                graph_version VARCHAR(64), profile_version VARCHAR(64), algorithm_version VARCHAR(30),
                total_minutes INT DEFAULT 0, confidence DECIMAL(6,5) DEFAULT 0,
                request_json JSON, result_json JSON, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_learning_paths_user_course(user_id, course_id, created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cur.execute("""CREATE TABLE IF NOT EXISTS learning_path_steps (
                id BIGINT AUTO_INCREMENT PRIMARY KEY, path_id VARCHAR(40) NOT NULL, sequence_no INT NOT NULL,
                node_id VARCHAR(100) NOT NULL, task_type VARCHAR(30) NOT NULL, score DECIMAL(8,6),
                estimated_minutes INT, reason VARCHAR(1000), evidence_json JSON, completion_rule_json JSON,
                status VARCHAR(20) DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uk_path_sequence(path_id, sequence_no),
                FOREIGN KEY(path_id) REFERENCES learning_paths(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
            cur.execute("""CREATE TABLE IF NOT EXISTS teaching_rules (
                id BIGINT AUTO_INCREMENT PRIMARY KEY, course_id INT NOT NULL,
                rule_type VARCHAR(30) NOT NULL, target_node_id VARCHAR(100), rule_value JSON,
                priority INT NOT NULL DEFAULT 100, enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_teaching_rules_course(course_id, enabled, priority)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        conn.commit()
    finally:
        conn.close()


def _persist(user_id: int, course_id: int, learning_goal: str, request: dict,
             result: dict, states: dict[str, NodeState], graph: dict) -> tuple[str, list[str]]:
    from mysql_client import get_connection

    path_id = f"lp_{uuid.uuid4().hex[:20]}"
    warnings = []
    try:
        _ensure_tables()
        graph_digest = hashlib.sha256(json.dumps(graph, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
        profile_digest = hashlib.sha256(json.dumps({k: v.__dict__ for k, v in states.items()}, sort_keys=True).encode()).hexdigest()[:16]
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                for nid, state in states.items():
                    cur.execute("""INSERT INTO knowledge_state
                        (user_id,course_id,node_id,mastery,confidence,review_due,weak_score,frustration,state,evidence_json,model_version)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'mastery-v1')
                        ON DUPLICATE KEY UPDATE mastery=VALUES(mastery), confidence=VALUES(confidence),
                        review_due=VALUES(review_due), weak_score=VALUES(weak_score), frustration=VALUES(frustration),
                        state=VALUES(state), evidence_json=VALUES(evidence_json), model_version='mastery-v1'""",
                        (user_id,course_id,nid,state.mastery,state.confidence,state.review_due,state.weak,
                         state.frustration,state.status,json.dumps(state.__dict__, ensure_ascii=False)))
                cur.execute("""INSERT INTO learning_paths
                    (id,user_id,course_id,mode,learning_goal,graph_version,profile_version,algorithm_version,
                     total_minutes,confidence,request_json,result_json)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,'rule-score-v1',%s,%s,%s,%s)""",
                    (path_id,user_id,course_id,result["mode"],learning_goal,graph_digest,profile_digest,
                     result.get("total_estimated_minutes",0),result.get("confidence",0),
                     json.dumps(request,ensure_ascii=False),json.dumps(result,ensure_ascii=False)))
                for seq, step in enumerate(result.get("steps", []), 1):
                    cur.execute("""INSERT INTO learning_path_steps
                        (path_id,sequence_no,node_id,task_type,score,estimated_minutes,reason,evidence_json,completion_rule_json)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (path_id,seq,step["nodeId"],step["taskType"],step["score"],step["estimatedMinutes"],
                         step["reason"],json.dumps(step["evidence"],ensure_ascii=False),
                         json.dumps(step["completionRule"],ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        warnings.append(f"路径持久化失败，本次结果仍可使用：{type(exc).__name__}")
    return path_id, warnings


def generate_personalized_path(user_id: int, course_id: int, mode: str = "auto",
                               learning_goal: str = "学习课程内容", budget_minutes: int = 120,
                               max_steps: int = 7, current_path: list[str] | None = None,
                               adjustment_instruction: str | None = None,
                               exam_date: str | None = None, target_score: int | None = None,
                               plan_days: int = 1) -> dict:
    from neo4j_client import get_published_graph

    # 学生规划严格以教师已发布快照为准，未发布时禁止回退读取草稿。
    graph = get_published_graph(course_id)
    if not graph or not graph.get("nodes"):
        return {
            "published": False,
            "mode": mode,
            "steps": [],
            "path": [],
            "warnings": ["教师尚未发布图谱，暂无法生成学习路径。"],
            "message": "教师尚未发布图谱，暂无法生成学习路径。",
        }
    marks, practice, wrong, warnings = _load_evidence(user_id, course_id)
    node_map, _ = _normalise_graph(graph)
    states = {nid: estimate_node_state(marks.get(nid), practice.get(nid), wrong.get(nid)) for nid in node_map}
    # 考试范围属于教师课程配置，不能被学生个人标记覆盖。
    for nid, state in states.items():
        state.exam_scope = bool(node_map[nid].get("exam_scope", True))
    plan_days = max(1, min(int(plan_days or 1), 30))
    exam_urgency = 0.0
    if mode == "exam" and exam_date:
        parsed_exam = _parse_dt(exam_date)
        if parsed_exam:
            days_until_exam = max(1, int(math.ceil((parsed_exam - datetime.now(timezone.utc)).total_seconds() / 86400)))
            plan_days = min(plan_days, days_until_exam)
            exam_urgency = _clamp(1 - (days_until_exam - 1) / 30.0)
    target_mastery = _clamp((target_score or 80) / 100.0, .6, .95) if mode == "exam" else .8
    effective_budget = budget_minutes * plan_days
    effective_steps = max_steps if plan_days == 1 else max(max_steps, min(20, max_steps * plan_days))
    intent, intent_warnings, intent_source = _parse_adjustment_locally(
        adjustment_instruction, node_map, effective_budget, effective_steps,
    )
    result = plan_path(graph, states, mode, learning_goal, effective_budget, effective_steps,
                       current_path, None, exam_urgency, target_mastery, intent)
    result["warnings"] = warnings + intent_warnings + result.get("warnings", [])
    result["intent_interpretation"] = {
        "source": intent_source,
        "explanation": intent.get("explanation", ""),
        "validated": True,
        "applied": {
            "budgetMinutes": intent["budgetMinutes"], "maxSteps": intent["maxSteps"],
            "focusNodeIds": intent["focusNodeIds"], "skipNodeIds": intent["skipNodeIds"],
            "weightBoosts": intent["weightBoosts"],
        },
    }
    before = [node_id for node_id in (current_path or []) if node_id in node_map]
    after = list(result.get("path") or [])
    before_minutes = sum(_estimate_minutes(node_map[node_id], states[node_id]) for node_id in before)
    after_minutes = int(result.get("total_estimated_minutes") or 0)
    added = [node_id for node_id in after if node_id not in before]
    removed = [node_id for node_id in before if node_id not in after]
    moved = [node_id for node_id in after if node_id in before and after.index(node_id) != before.index(node_id)]
    changed = before != after or before_minutes != after_minutes
    result["comparison"] = {
        "changed": changed,
        "before": [{"nodeId": node_id, "nodeName": node_map[node_id]["label"]} for node_id in before],
        "after": [{"nodeId": node_id, "nodeName": node_map[node_id]["label"]} for node_id in after],
        "beforeMinutes": before_minutes,
        "afterMinutes": after_minutes,
        "added": [{"nodeId": node_id, "nodeName": node_map[node_id]["label"]} for node_id in added],
        "removed": [{"nodeId": node_id, "nodeName": node_map[node_id]["label"]} for node_id in removed],
        "moved": [{"nodeId": node_id, "nodeName": node_map[node_id]["label"]} for node_id in moved],
        "explanation": intent.get("explanation") or ("路径顺序和内容没有变化" if not changed else "已按要求重新计算路径"),
    }
    request = {"mode": mode, "learningGoal": learning_goal, "budgetMinutes": budget_minutes,
               "maxSteps": max_steps, "currentPath": current_path or [],
               "adjustmentInstruction": adjustment_instruction, "examDate": exam_date,
               "targetScore": target_score, "planDays": plan_days}
    path_id, persist_warnings = _persist(user_id, course_id, learning_goal, request, result, states, graph)
    result["path_id"] = path_id
    result["warnings"].extend(persist_warnings)
    result["profile_summary"] = {
        "knownNodes": sum(1 for s in states.values() if s.status == "mastered"),
        "weakNodes": sum(1 for s in states.values() if s.weak >= .65),
        "unknownNodes": sum(1 for s in states.values() if s.status == "unknown"),
        "evidenceCoverage": round(sum(1 for s in states.values() if s.confidence >= .25) / max(len(states), 1), 2),
    }
    schedule, day_steps, day_minutes, day_no = [], [], 0, 1
    for step in result.get("steps", []):
        if day_steps and day_minutes + step["estimatedMinutes"] > budget_minutes:
            schedule.append({"day": day_no, "estimatedMinutes": day_minutes, "steps": day_steps})
            day_no += 1; day_steps = []; day_minutes = 0
        day_steps.append({"nodeId": step["nodeId"], "nodeName": step["nodeName"],
                          "taskType": step["taskType"], "estimatedMinutes": step["estimatedMinutes"]})
        day_minutes += step["estimatedMinutes"]
    if day_steps:
        schedule.append({"day": day_no, "estimatedMinutes": day_minutes, "steps": day_steps})
    result["study_schedule"] = schedule
    result["exam_context"] = {"examDate": exam_date, "targetScore": target_score,
                              "planDays": plan_days, "dailyMinutes": budget_minutes}
    return result


def complete_learning_task(user_id: int, course_id: int, node_id: str,
                           task_type: str, total_questions: int, correct_count: int,
                           actual_minutes: int = 0, path_id: str | None = None,
                           mode: str = "normal", learning_goal: str = "学习课程内容",
                           budget_minutes: int = 120,
                           current_path: list[str] | None = None,
                           exam_date: str | None = None, target_score: int | None = None,
                           plan_days: int = 1) -> dict:
    """记录任务结果、更新知识状态并立即重规划后续路径。"""
    from mysql_client import get_connection

    total_questions = max(0, int(total_questions))
    correct_count = max(0, min(int(correct_count), total_questions))
    correct_rate = correct_count / total_questions if total_questions else 0.0
    min_questions, threshold = 3, .8
    passed = total_questions >= min_questions and correct_rate >= threshold
    event_id = f"evt-{uuid.uuid4().hex}"

    _ensure_tables()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT exam_scope FROM study_progress WHERE user_id=%s AND course_id=%s AND node_id=%s",
                (user_id, course_id, node_id),
            )
            row = cur.fetchone() or {}
            exam_scope = bool(row.get("exam_scope"))
            cur.execute(
                """SELECT
                     SUM(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(value_json,'$.passed'))='true' THEN 1 ELSE 0 END) AS pass_count,
                     SUM(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(value_json,'$.passed'))='false' THEN 1 ELSE 0 END) AS failure_count
                   FROM learning_events
                   WHERE user_id=%s AND course_id=%s AND event_type='path_task_completed'
                     AND JSON_UNQUOTE(JSON_EXTRACT(node_ids,'$[0]'))=%s""",
                (user_id, course_id, node_id),
            )
            history = cur.fetchone() or {}
            previous_passes = int(history.get("pass_count") or 0)
            previous_failures = int(history.get("failure_count") or 0)
            stable_mastery = passed and previous_passes >= 1
            status = "mastered" if stable_mastery else "learning"
            cur.execute(
                """INSERT INTO study_progress (user_id,course_id,node_id,status,exam_scope)
                   VALUES(%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE status=VALUES(status), updated_at=NOW()""",
                (user_id, course_id, node_id, status, exam_scope),
            )
            value = {
                "pathId": path_id, "taskType": task_type,
                "totalQuestions": total_questions, "correctCount": correct_count,
                "correctRate": round(correct_rate, 4), "actualMinutes": actual_minutes,
                "passed": passed,
            }
            cur.execute(
                """INSERT INTO learning_events
                   (event_id,user_id,course_id,node_ids,event_type,value_json,quality,source_version,occurred_at)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,NOW(3))""",
                (event_id, user_id, course_id, json.dumps([node_id]), "path_task_completed",
                 json.dumps(value, ensure_ascii=False), round(correct_rate, 5), "learning-path-v2"),
            )
            conn.commit()
    finally:
        conn.close()

    result = generate_personalized_path(
        user_id=user_id, course_id=course_id, mode=mode,
        learning_goal=learning_goal, budget_minutes=budget_minutes,
        max_steps=7, current_path=current_path or [],
        exam_date=exam_date, target_score=target_score, plan_days=plan_days,
    )
    old_path, new_path = current_path or [], result.get("path", [])
    added = [node for node in new_path if node not in old_path]
    removed = [node for node in old_path if node not in new_path]
    try:
        from neo4j_client import get_published_graph
        graph_nodes, _ = _normalise_graph(get_published_graph(course_id) or {})
        node_name = lambda node: graph_nodes.get(node, {}).get("label", node)
    except Exception:
        node_name = lambda node: node
    change_reason = (f"{node_name(node_id)}任务达标，当前节点已暂时通过并解锁后续内容。" if passed else
                     f"{node_name(node_id)}正确率{round(correct_rate * 100)}%，未达到80%，已保留并调整补救策略。")
    return {
        "eventId": event_id,
        "passed": passed,
        "masteryStage": ("stable" if stable_mastery else "provisional" if passed else "learning"),
        "correctRate": round(correct_rate, 4),
        "decision": "continue" if passed else "remediate",
        "message": ("任务达标，已解锁并重新规划后续路径。" if passed
                    else "任务暂未达标，已保留当前知识点并安排补救学习。"),
        "pathChanges": {
            "added": added, "removed": removed,
            "addedNames": [node_name(node) for node in added],
            "removedNames": [node_name(node) for node in removed],
            "before": [{"nodeId": node, "nodeName": node_name(node)} for node in old_path],
            "after": [{"nodeId": node, "nodeName": node_name(node)} for node in new_path],
            "reason": change_reason,
        },
        "interventionLevel": min(3, previous_failures + (0 if passed else 1)),
        "replanned": result,
    }
