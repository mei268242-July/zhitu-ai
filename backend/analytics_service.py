"""
学情分析业务逻辑层（V2 增强版）

负责数据聚合 → 调 AI 生成分析报告 → 本地兜底计算
AI 引擎：默认千问直连，可通过 ANALYTICS_AI_ENGINE=dify 切换 Dify 工作流⑦

工作流⑦ 输入输出标准：
  输入：user_id, course_id, node_id(可选), submission_history(JSON), marking_status, query_type
  输出 student_report：mastery_level, weak_points, strengths, study_advice, summary
  输出 teacher_analytics：class_mastery, weak_topics, student_ranking, teaching_suggestion
  输出 teaching_suggestion：key_issues, suggested_methods, suggested_materials
"""
import os
import json
import time
import traceback
import functools
import concurrent.futures
from datetime import datetime, timezone
from fastapi import HTTPException
from qwen_client import analyze_learning
from mysql_client import (
    get_connection, get_submission_stats, get_class_stats, get_user_memory,
    get_chat_history, list_submissions,
)

# AI 引擎切换：qwen（千问直连） / dify（Dify 工作流⑦，后期配置）
ANALYTICS_AI_ENGINE = os.getenv("ANALYTICS_AI_ENGINE", "qwen").lower().strip()


# ================================================================
# 辅助函数
# ================================================================

# ── 轻量 TTL 缓存：用于纯只读、计算较重的聚合结果，避免重复重算/打满线程池 ──
def _ttl_cache(ttl: int = 120):
    def decorator(fn):
        store: dict = {}

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = (fn.__name__, args, tuple(sorted(kwargs.items())))
            now = time.time()
            item = store.get(key)
            if item is not None and now - item[1] < ttl:
                return item[0]
            val = fn(*args, **kwargs)
            store[key] = (val, now)
            return val
        wrapper.cache_clear = store.clear  # type: ignore[attr-defined]
        return wrapper
    return decorator


# ── 共享 AI 线程池 + 真正生效的非阻塞超时 ──
# 【性能关键修复】原实现为：
#     with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
#         ai_result = ex.submit(_ai_call).result(timeout=3.5)
# 该写法有致命缺陷：result(timeout=3.5) 抛 TimeoutError 后，with 语句退出会调用
# executor.shutdown(wait=True)，阻塞等待 AI 线程真正跑完才返回。于是「3.5 秒超时」
# 形同虚设——接口实际耗时被拉长到 AI 完整耗时（数十秒），前端 30s timeout 因此频繁触发。
# 现改为模块级共享线程池 + 超时后立即放弃等待（后台线程自然结束，结果丢弃）。
_AI_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=8, thread_name_prefix="analytics-ai"
)


def _run_ai_with_timeout(fn, timeout: float):
    """
    在共享线程池中执行 fn，最多等待 timeout 秒。

    超时抛 TimeoutError 且**立即返回**，不等待后台线程收尾，
    保证调用方（API 接口）耗时严格受 timeout 约束。
    """
    future = _AI_EXECUTOR.submit(fn)
    try:
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        future.cancel()  # 已在执行的任务无法取消，但不再等待其结果
        raise TimeoutError(f"AI 调用超过 {timeout}s，已放弃等待并使用规则兜底")


# ── 教师端 AI 分析结果缓存：避免同一参数反复等待 10-20s 的 AI 生成 ──
_teacher_report_ai_cache = {}     # (course_id, period) -> (timestamp, result)
_node_suggestion_ai_cache = {}    # (course_id, node_id) -> (timestamp, result)


# ── 图谱/章节树缓存：课程级只读元数据，被多个聚合函数反复拉取 ──
# get_all_nodes 走 Neo4j bolt，get_chapter_tree 走 MySQL 递归树，
# 单次请求链路里可能被调用 3—5 次，加 TTL 缓存后弹窗打开速度显著提升。
# 注意：所有调用方仅做只读遍历，不修改返回结构，故可安全共享同一对象。
@_ttl_cache(ttl=90)
def _cached_all_nodes(course_id: int) -> list:
    try:
        from neo4j_client import get_all_nodes
        return get_all_nodes(course_id)
    except Exception as e:
        print(f"[缓存] 获取图谱节点失败: {e}")
        return []


@_ttl_cache(ttl=90)
def _cached_chapter_tree(course_id: int) -> list:
    try:
        from mysql_client import get_chapter_tree
        return get_chapter_tree(course_id)
    except Exception as e:
        print(f"[缓存] 获取章节树失败: {e}")
        return []


# ================================================================
# 知识模块（图谱顶层结构）聚合
# ----------------------------------------------------------------
# 背景：章节口径读的是 MySQL `chapter_sections`，按「导入文档切片」建记录。
# 课程 1 只导入过一份文档（[谢希仁][计算机网络][5th Ed.]_48-74），91 个知识点
# 全部挂在这一条记录下 → 「各章节掌握度」只有一根柱子，且标题是原始文件名。
#
# 图谱本身其实是一棵干净的树：
#   物理层 ⊃ 数据通信基础 / 物理层基本概念 / 传输媒体 /
#             信道复用技术 / 数字传输系统 / 宽带接入技术
# 因此改按「根节点的直接子节点」聚合，得到 6 个语义清晰的知识模块，
# 与教材 2.1~2.6 节一一对应。图谱无层级时返回 []，调用方回退章节口径。
# ================================================================

# 图谱中缺少层级连接、但语义明确属于某模块的节点（按课程 1 实测补充）。
# 以「模块名」为值，运行时再解析成 node_id。
_MODULE_FALLBACK = {
    "CATV网": "宽带接入技术",
    "FTTH": "宽带接入技术",
    "HFC宽带接入工程": "宽带接入技术",
}

# 只有这些关系表达「从属/层级」，用于构建模块树。
# 必须排除 APPLICATION（横向应用）与 RELATED（弱关联）——
# 例如图谱中存在「物理层 --RELATED--> SONET」，若一并当作层级边，
# SONET 会被误判为顶层的第 7 个模块。
_HIERARCHY_RELS = {"SUB_CONCEPT", "CONTAINS", "PREREQUISITE"}


@_ttl_cache(ttl=300)
def _cached_knowledge_modules(course_id: int) -> list:
    """
    读取图谱结构，按顶层节点聚合知识模块。

    返回 [{id, title, node_ids:[...], total_nodes:int}]；
    若图谱没有明显层级（根节点子节点 <2 个）则返回 []。
    """
    from collections import defaultdict

    try:
        from neo4j_client import _get_driver
    except Exception:
        return []

    try:
        driver = _get_driver()
        with driver.session() as s:
            nodes = s.run(
                "MATCH (n:KnowledgeNode {course_id:$cid}) "
                "RETURN n.node_id AS id, n.name AS name", cid=course_id).data()
            edges = s.run(
                "MATCH (a:KnowledgeNode {course_id:$cid})-[r]->(b:KnowledgeNode {course_id:$cid}) "
                "RETURN a.node_id AS a, b.node_id AS b, type(r) AS t", cid=course_id).data()
    except Exception as e:
        print(f"[知识模块] 读取图谱失败: {e}")
        return []

    if not nodes:
        return []

    name_of = {n["id"]: n["name"] for n in nodes}
    children = defaultdict(list)
    parents = defaultdict(list)
    for e in edges:
        if e.get("t") not in _HIERARCHY_RELS:
            continue          # 跳过 APPLICATION / RELATED 等横向关联
        children[e["a"]].append(e["b"])
        parents[e["b"]].append(e["a"])

    # 根节点 = 无入边且出度最大者（课程 1 → 「物理层」）
    roots = [n["id"] for n in nodes if not parents.get(n["id"])]
    if not roots:
        return []
    root = max(roots, key=lambda r: len(children.get(r, [])))
    modules = [m for m in children.get(root, []) if m in name_of]
    if len(modules) < 2:
        return []      # 层级不明显 → 交回章节口径

    module_of = {m: m for m in modules}
    module_set = set(modules)     # 判定「是否为模块」必须用固定集合，
                                  # 不能用持续增长的 module_of，否则孙节点碰到
                                  # 已归类的中间节点（如 FTTx技术）就会提前终止。

    # 其余节点沿反向边 BFS，追溯到最近的模块祖先
    for n in nodes:
        nid = n["id"]
        if nid in module_of:
            continue
        seen, frontier, hit = {nid}, [nid], None
        while frontier and not hit:
            nxt = []
            for cur in frontier:
                for p in parents.get(cur, []):
                    if p in seen:
                        continue
                    seen.add(p)
                    if p in module_set:
                        hit = p
                        break
                    nxt.append(p)
                if hit:
                    break
            frontier = nxt
        if hit:
            module_of[nid] = hit
            continue
        # 兜底：语义明确的孤立节点
        fb_name = _MODULE_FALLBACK.get(n["name"])
        if fb_name:
            fb_id = next((m for m in modules if name_of.get(m) == fb_name), None)
            if fb_id:
                module_of[nid] = fb_id

    # 根节点（整章总纲，如「物理层」）并入其第一个子模块，
    # 避免它单独成组或落入「其他」。
    if root not in module_of and modules:
        module_of[root] = modules[0]

    groups = defaultdict(list)
    for nid, mid in module_of.items():
        groups[mid].append(nid)

    result = []
    for m in modules:
        ids = sorted(groups.get(m, []), key=lambda i: name_of.get(i, i))
        result.append({
            "id": m,
            "title": name_of.get(m, m),
            "node_ids": ids,
            "total_nodes": len(ids),
        })

    unassigned = [n["id"] for n in nodes if n["id"] not in module_of]
    if unassigned:
        result.append({
            "id": "__other__",
            "title": "其他知识点",
            "node_ids": sorted(unassigned, key=lambda i: name_of.get(i, i)),
            "total_nodes": len(unassigned),
        })
    return result


def _build_module_groups(course_id: int, nodes: list) -> list:
    """
    把 91 个知识点按知识模块分组，返回 [{id,title,node_ids,node_name_map}]。
    图谱无层级结构时返回 []（调用方回退 chapter_sections 口径）。
    """
    modules = _cached_knowledge_modules(course_id)
    if not modules:
        return []
    known = {n.get("id") for n in nodes}
    groups = []
    for m in modules:
        ids = [i for i in m["node_ids"] if i in known]
        if not ids:
            continue
        groups.append({"id": m["id"], "title": m["title"], "node_ids": ids})
    return groups


def _node_module_map(course_id: int) -> dict:
    """
    node_id → {id, title} 的知识模块归属映射（供节点级 chapter_title 使用）。
    图谱无层级结构时返回 {}，调用方回退 chapter_sections 口径。
    """
    m = {}
    for g in _cached_knowledge_modules(course_id):
        for nid in g["node_ids"]:
            m[nid] = {"id": g["id"], "title": g["title"]}
    return m



# ── V15 新增：统一掌握率计算公式（替代分散的三套口径）──
# 公式：图谱标记得分 x 0.5 + 做题正确率 x 0.5
# 返回 None 表示从未接触，区分于"不熟悉"(0分)
def compute_node_mastery(status, correct_rate=0.0, interacted=False):
    """
    统一掌握率计算（双维度加权融合）。

    status: 图谱标记状态 ("mastered"|"learning"|"unfamiliar"|None)
    correct_rate: 做题正确率 [0-100], 默认 0
    interacted: 该学生是否与该知识点产生过交互（做过题/错过题），
                即使全错也视为"已接触"，应判为"未掌握"而非"未学习"

    返回: [0-100]; 仅当 status=None 且 correct_rate=0 且从未交互 → None（从未接触/未学习）
    """
    if status is None and float(correct_rate or 0) == 0 and not interacted:
        return None
    # 五级掌握量表等距映射：完全掌握/熟练/基本掌握/了解/未学习 → 100/75/50/25/0
    # learning 是旧三值量表的遗留值，语义接近「基本掌握」，按 50 兼容（与旧口径一致）
    mark_map = {
        "mastered": 100, "proficient": 75, "basic": 50,
        "aware": 25, "learning": 50, "unfamiliar": 0,
    }
    mark = mark_map.get(status, 0)
    cr = float(correct_rate or 0)
    return round(mark * 0.5 + cr * 0.5, 1)


# ── V16 新增：5 级掌握度模型 ──
_MASTERY_LEVELS = [
    # (min_score, level_key,    label,   color,    el_tag)
    (85,        "mastered",     "精通",  "#16a34a", "success"),
    (70,        "proficient",   "熟练",  "#2563eb", ""),
    (40,        "learning",     "学习中", "#f59e0b", "warning"),
    (20,        "weak",         "薄弱",  "#f97316", "danger"),
    (0,         "unfamiliar",   "未掌握", "#ef4444", "danger"),
]

def mastery_level_info(score):
    """
    返回掌握等级信息。
    score: 综合掌握率 [0-100] 或 None（从未接触）
    返回: {level, label, color, el_tag}
    """
    if score is None:
        return {"level": "untouched", "label": "未学习", "color": "#9ca3af", "el_tag": "info"}
    for min_s, lvl, lbl, clr, tag in _MASTERY_LEVELS:
        if score >= min_s:
            return {"level": lvl, "label": lbl, "color": clr, "el_tag": tag}
    return _MASTERY_LEVELS[-1]  # fallback


def _build_analytics_memory(user_id: int, course_id: int) -> dict:
    """
    聚合多源数据，构建学情分析上下文。

    数据来源：
    1. get_user_memory()        → 图谱标记状态（已掌握/学习中/未掌握）
    2. get_chat_history()       → 最近对话记录
    3. list_submissions()       → 详细做题记录（含题目+答案）
    4. get_submission_stats()   → 汇总统计

    返回 dict，可直接序列化为 JSON 字符串传给 AI。
    任何子调用失败时只打印日志，不阻断主流程。
    """
    memory = {
        "marking_status": "暂无标记数据",
        "chat_summary": "暂无对话记录",
        "submissions": [],
        "stats": {"total_submissions": 0, "correct_count": 0, "avg_score": 0},
    }

    # 1. 图谱标记状态
    try:
        marking = get_user_memory(user_id, course_id)
        if marking:
            memory["marking_status"] = marking
    except Exception as e:
        print(f"[学情分析] 获取标记状态失败: {e}")

    # 2. 对话记录（最近 10 条）
    try:
        chats = get_chat_history(user_id, course_id, limit=10)
        if chats:
            lines = []
            for c in reversed(chats):  # 时间正序
                q = (c.get("question") or "")[:80]
                a = (c.get("answer") or "")[:120]
                lines.append(f"Q: {q}")
                lines.append(f"A: {a}")
            memory["chat_summary"] = "\n".join(lines)
    except Exception as e:
        print(f"[学情分析] 获取对话记录失败: {e}")

    # 3. 做题记录（最近 30 条）
    try:
        subs = list_submissions(user_id, course_id, limit=30)
        if subs:
            memory["submissions"] = [
                {
                    "question_stem": (s.get("stem") or "")[:100],
                    "question_type": s.get("type", ""),
                    "student_answer": s.get("student_answer", ""),
                    "is_correct": s.get("is_correct", False),
                    "score": s.get("score", 0),
                }
                for s in subs
            ]
    except Exception as e:
        print(f"[学情分析] 获取做题记录失败: {e}")

    # 4. 汇总统计
    try:
        stats = get_submission_stats(user_id, course_id)
        if stats:
            memory["stats"] = {
                "total_submissions": stats.get("total_submissions", 0) or 0,
                "correct_count": stats.get("correct_count", 0) or 0,
                "avg_score": float(stats.get("avg_score") or 0),
            }
    except Exception as e:
        print(f"[学情分析] 获取做题统计失败: {e}")

    return memory


def _calc_local_fallback(memory: dict) -> dict:
    """
    AI 调用失败时的本地兜底计算。

    基于 MySQL 原始数据计算 weak_points / strengths，
    不再返回 "AI分析暂时不可用" 这种无意义兜底。
    """
    stats = memory.get("stats", {})
    total = stats.get("total_submissions", 0) or 0
    correct = stats.get("correct_count", 0) or 0
    rate = round(correct / max(total, 1), 2)

    # 从做题记录中按题目类型聚合正确率
    subs = memory.get("submissions", [])
    type_stats = {}
    for s in subs:
        t = s.get("question_type", "未知")
        if t not in type_stats:
            type_stats[t] = {"total": 0, "correct": 0}
        type_stats[t]["total"] += 1
        if s.get("is_correct"):
            type_stats[t]["correct"] += 1

    weak_points = []
    strengths = []
    for t, v in type_stats.items():
        tr = round(v["correct"] / max(v["total"], 1), 2)
        item = {"node": f"{t}类题目", "correct_rate": tr}
        if tr < 0.6:
            weak_points.append(item)
        elif tr >= 0.8:
            strengths.append(item)

    advice = (
        f"当前共做题 {total} 道，正确率 {rate*100:.0f}%。"
        + (f" 薄弱环节：{', '.join(w['node'] for w in weak_points)}。" if weak_points else "")
        + (" 建议针对性练习薄弱题型。" if weak_points else " 继续保持！")
    )

    return {
        "mastery_level": rate,
        "weak_points": weak_points,
        "strengths": strengths,
        "study_advice": advice,
        "summary": f"基于 {total} 道做题记录的本机规则分析",
        "_fallback": True,
    }


def _call_analytics_ai(
    user_id: int = None,
    course_id: int = None,
    node_id: str = None,
    submission_history: str = "",
    marking_status: str = "",
    query_type: str = "student_report",
) -> dict:
    """
    统一 AI 调用入口，支持千问直连 / Dify 切换 + 重试降级。

    重试策略：最多 2 次（对齐 lab.py 模式），失败抛出异常由上层兜底。
    """
    last_error = None

    for attempt in range(2):
        try:
            # TODO: 后期切换 Dify 工作流⑦
            # if ANALYTICS_AI_ENGINE == "dify":
            #     return dify_client.call_analytics(...)

            result = analyze_learning(
                user_id=user_id,
                course_id=course_id,
                submission_history=submission_history,
                marking_status=marking_status,
                query_type=query_type,
            )
            return result
        except Exception as e:
            last_error = str(e)
            if attempt == 0:
                print(f"[学情分析] AI 第1次失败，重试中: {e}")
                continue
            print(f"[学情分析] AI 调用最终失败: {e}")
            traceback.print_exc()

    raise RuntimeError(f"AI 调用失败（2次重试后）: {last_error}")


def _build_submission_history_json(memory: dict) -> str:
    """将内存数据序列化为 JSON 字符串，作为 submission_history 传给 AI。"""
    payload = {
        "stats": memory.get("stats", {}),
        "recent_submissions": memory.get("submissions", []),
    }
    return json.dumps(payload, ensure_ascii=False, default=str)


# ================================================================
# 学生个人学情报告
# ================================================================

def get_student_report(user_id: int, course_id: int) -> dict:
    """
    学生个人学情报告（对齐工作流⑦ student_report）。

    流程：
    1. 聚合多源数据（标记+对话+做题）
    2. 构建 submission_history JSON
    3. 调 AI 生成分析报告
    4. AI 失败 → 本地兜底计算

    返回：
    {
        "mastery_level": 0.75,
        "weak_points": [{"node": "...", "correct_rate": 0.4}],
        "strengths": [{"node": "...", "correct_rate": 1.0}],
        "study_advice": "...",
        "summary": "...",
        "raw_stats": {...},
        "_fallback": true/false
    }
    """
    # 1. 聚合数据
    try:
        memory = _build_analytics_memory(user_id, course_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"数据聚合失败: {str(e)}")

    # 2. 构建 AI 输入
    submission_history_json = _build_submission_history_json(memory)
    marking_status = memory.get("marking_status", "暂无标记数据")

    # 3. 调 AI
    ai_result = None
    ai_error = None
    try:
        ai_result = _call_analytics_ai(
            user_id=user_id,
            course_id=course_id,
            submission_history=submission_history_json,
            marking_status=marking_status,
            query_type="student_report",
        )
    except Exception as e:
        ai_error = str(e)
        print(f"[学情分析] 学生报告 AI 失败，走本地兜底: {e}")

    # 4. 构建响应
    if ai_result and not ai_result.get("_fallback"):
        return {
            "mastery_level": ai_result.get("mastery_level", 0),
            "weak_points": ai_result.get("weak_points", []),
            "strengths": ai_result.get("strengths", []),
            "study_advice": ai_result.get("study_advice", ""),
            "summary": ai_result.get("summary", ""),
            "raw_stats": memory.get("stats", {}),
            "_fallback": False,
        }
    else:
        # 本地兜底
        fallback = _calc_local_fallback(memory)
        fallback["raw_stats"] = memory.get("stats", {})
        if ai_error:
            fallback["ai_error"] = ai_error
        return fallback


# ================================================================
# 教师班级学情分析
# ================================================================

def get_teacher_analytics(course_id: int, period: str = "semester") -> dict:
    """
    教师班级学情分析（对齐工作流⑦ teacher_analytics）。

    period: "week" | "month" | "semester" —— 仅作为报告语境标签传入 AI，
            班级掌握率/排名等均为累计口径（避免按周期重算带来的性能与一致性风险）。

    流程：
    1. 获取全班学生统计数据
    2. 构建学生排名 + 薄弱知识点汇总
    3. 调 AI 生成班级分析 + 教学建议
    4. AI 失败 → 返回基础统计

    返回：
    {
        "class_mastery": 0.65,
        "weak_topics": ["..."],
        "student_ranking": [{"user_id": 1, "username": "...", "mastery": 0.8}],
        "teaching_suggestion": "...",
        "raw_class_stats": [...],
        "_fallback": true/false
    }
    """
    # 1. 获取班级统计
    try:
        class_stats = get_class_stats(course_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取班级统计失败: {str(e)}")

    period_label = {"week": "近一周（按周统计）", "month": "近一月（按月统计）", "semester": "本学期（累计）"}.get(
        period, "本学期（累计）"
    )

    if not class_stats:
        return {
            "class_mastery": 0,
            "weak_topics": [],
            "student_ranking": [],
            "teaching_suggestion": "暂无学生数据",
            "raw_class_stats": [],
            "_fallback": False,
            "period": period,
            "period_label": period_label,
        }

    # 2. 构建学生排名 + 历史文本
    student_ranking = []
    summary_lines = []
    class_total_submissions = 0
    class_total_correct = 0

    for s in class_stats:
        total = s.get("total_submissions", 0) or 0
        correct = s.get("correct_count", 0) or 0
        rate = float(round(correct / max(total, 1) * 100, 1))
        mastered = s.get("mastered_nodes", 0) or 0
        marked = s.get("marked_nodes", 0) or 0

        student_ranking.append({
            "user_id": s["user_id"],
            "username": s["username"],
            "mastery": float(round(correct / max(total, 1), 2)),
            "total_submissions": total,
            "mastered_nodes": mastered,
            "marked_nodes": marked,
        })
        summary_lines.append(
            f"{s['username']}: 做题{total}道, 正确率{rate}%, "
            f"已掌握{mastered}/{max(marked, 1)}个知识点"
        )
        class_total_submissions += total
        class_total_correct += correct

    class_mastery = float(round(class_total_correct / max(class_total_submissions, 1), 2))
    history_text = f"[统计周期：{period_label}]\n" + "\n".join(summary_lines)

    # 按掌握率排序
    student_ranking.sort(key=lambda x: x["mastery"], reverse=True)

    # ── 真实数据口径（核心指标以真实计算为准，AI 不得覆盖/编造）──
    overall_rate = round(class_mastery * 100, 1)
    n_students = len(class_stats)
    below_students = [s for s in student_ranking if s["mastery"] < 0.6]
    weakest = sorted(student_ranking, key=lambda x: x["mastery"])[:3]
    # 真实共性薄弱知识点（来自班级薄弱 TOP10，绝不使用 AI 编造）
    real_weak_topics = []
    try:
        _wp = get_weak_points_top10(course_id).get("weak_points", []) or []
        real_weak_topics = [
            (w.get("label") or w.get("node_id"))
            for w in _wp[:5]
            if (w.get("label") or w.get("node_id"))
        ]
    except Exception:
        real_weak_topics = []
    weakest_names = "、".join(s["username"] for s in weakest)
    real_suggestion = (
        f"班级共 {n_students} 名学生，整体正确率 {overall_rate}%。"
        + (f"其中 {len(below_students)} 名学生正确率低于 60%（如 {weakest_names}），"
           if below_students else "整体掌握情况良好，")
        + (f"共性薄弱知识点：{('、'.join(real_weak_topics))}。" if real_weak_topics else "")
        + "建议针对共性薄弱点开展专项练习与讲评。"
    )

    # 3. 调 AI（结果缓存 10 分钟；首次约 10-20s，之后命中缓存秒出）
    ai_result = None
    ai_error = None
    _ck = (course_id, period)
    _cached = _teacher_report_ai_cache.get(_ck)
    if _cached and time.time() - _cached[0] < 600:
        ai_result = _cached[1]
    else:
        try:
            def _ai_call():
                return _call_analytics_ai(
                    course_id=course_id,
                    submission_history=history_text,
                    query_type="teacher_analytics",
                )

            ai_result = _run_ai_with_timeout(_ai_call, timeout=8)
            if ai_result and not ai_result.get("_fallback"):
                _teacher_report_ai_cache[_ck] = (time.time(), ai_result)
        except Exception as e:
            ai_error = str(e)
            print(f"[学情分析] 班级分析 AI 失败/超时，返回基础数据: {e}")

    # 4. 构建响应
    if ai_result and not ai_result.get("_fallback"):
        # AI 可能把 teaching_suggestion 返回成结构化对象（dict）而非字符串，
        # 直接 .strip() 会抛 AttributeError 使教师学情接口 500 —— 这里先做类型归一。
        _sug_raw = ai_result.get("teaching_suggestion") or ""
        if isinstance(_sug_raw, dict):
            _parts = []
            for _k in ("summary", "key_issues", "suggested_methods", "suggested_materials",
                       "text", "content", "suggestion"):
                _v = _sug_raw.get(_k)
                if isinstance(_v, list):
                    _parts.extend(str(x).strip() for x in _v if str(x).strip())
                elif _v:
                    _parts.append(str(_v).strip())
            _sug_raw = "；".join(_p for _p in _parts if _p)
        elif not isinstance(_sug_raw, str):
            _sug_raw = str(_sug_raw)
        ai_suggestion = _sug_raw.strip()
        # 防止 AI 输出"数据缺失/暂无"等不实结论；核心指标一律用真实计算值
        _ai_bad = any(k in ai_suggestion for k in (
            "缺失", "暂无", "无法生成", "无法分析",
            "建议教学方法", "建议教学材料", "需要重点关注的知识点"))
        final_suggestion = ai_suggestion if (ai_suggestion and not _ai_bad) else real_suggestion
        ai_weak = ai_result.get("weak_topics") or []
        final_weak_topics = real_weak_topics if real_weak_topics else ai_weak
        return {
            "class_mastery": class_mastery,   # 真实值，不被 AI 覆盖
            "weak_topics": final_weak_topics,
            "student_ranking": ai_result.get("student_ranking", student_ranking),
            "teaching_suggestion": final_suggestion,
            "raw_class_stats": class_stats,
            "_fallback": False,
            "period": period,
            "period_label": period_label,
        }
    else:
        return {
            "class_mastery": class_mastery,
            "weak_topics": real_weak_topics,
            "student_ranking": student_ranking,
            "teaching_suggestion": real_suggestion,
            "raw_class_stats": class_stats,
            "_fallback": True,
            "period": period,
            "period_label": period_label,
            "ai_error": ai_error if ai_error else None,
        }


# ================================================================
# 学生仪表盘数据聚合（V3 新增）
# ================================================================

def _query_submission_stats_by_user_node(user_id: int, course_id: int) -> dict:
    """
    查询某学生各知识点的做题正确率。
    返回 {node_id: {correct: int, total: int, rate: float}} 字典。
    V15 新增：用于双维度加权融合算法。
    V17 调整：统计该学生在本课程所有做题（考试 + 单题练习），
             与练习页写入同源，保证仪表盘/练习数据一致。
    """
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT qkt.node_id,
                              COUNT(s.id) AS total,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       JOIN question_kp_tags qkt ON q.id = qkt.question_id
                       WHERE s.user_id = %s
                       GROUP BY qkt.node_id""",
                    (course_id, user_id)
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        result = {}
        for r in rows:
            total = r["total"] or 0
            correct = r["correct"] or 0
            result[r["node_id"]] = {
                "total": total,
                "correct": correct,
                "rate": round(correct / total * 100, 1) if total > 0 else 0.0,
            }
        return result
    except Exception as e:
        print(f"[仪表盘] 获取做题统计失败: {e}")
        return {}


@_ttl_cache(ttl=120)
def get_student_dashboard_data(user_id: int, course_id: int) -> dict:
    """
    学生端学习仪表盘全量数据聚合接口（V6 重构版）。

    统一数据来源（不再使用 submissions 做题记录）：
    1. study_progress 表 → 知识点标记状态（mastered/learning/unfamiliar）+ 学习天数
    2. wrong_book 表 → 错题统计（错题总数、按知识点聚合）
    3. Neo4j → 节点元数据（名称、类型、章节归属，仅读取不修改）
    4. MySQL chapter_sections → 章节树
    5. AI 学情分析 → AI学习建议（千问直连，失败降级默认提示）

    返回结构：{
        "stats": {...},            // 顶部统计卡片
        "chapters": [...],         // 章节掌握度（雷达图用）
        "knowledge_points": [...], // 知识点列表（含错题数）
        "weak_points_top5": [...], // 薄弱知识点TOP5
        "ai_advice": "..."         // AI学习建议
    }
    """
    from neo4j_client import get_all_nodes, _get_driver
    from mysql_client import get_connection, get_chapter_tree
    from datetime import date, datetime

    # ── 1. 从 study_progress 表获取标记状态 ──
    progress_map = {}  # node_id → {status, exam_scope, updated_at}
    study_days = 0
    earliest_date = None
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT node_id, status, exam_scope, updated_at
                       FROM study_progress
                       WHERE user_id = %s AND course_id = %s""",
                    (user_id, course_id)
                )
                rows = cur.fetchall()
                for r in rows:
                    progress_map[r["node_id"]] = {
                        "status": r["status"],
                        "exam_scope": bool(r["exam_scope"]),
                        "updated_at": r["updated_at"],
                    }
                    # 计算学习天数（从第一次标记到现在）
                    ts = r.get("updated_at")
                    if ts:
                        if hasattr(ts, "date"):
                            d = ts.date()
                        else:
                            d_str = str(ts).split(" ")[0].split("T")[0]
                            try:
                                d = datetime.strptime(d_str, "%Y-%m-%d").date()
                            except ValueError:
                                d = None
                        if d and (earliest_date is None or d < earliest_date):
                            earliest_date = d
        finally:
            conn.close()

        if earliest_date:
            study_days = (date.today() - earliest_date).days + 1
    except Exception as e:
        print(f"[仪表盘] 获取标记状态失败: {e}")

    # ── 2. 从 Neo4j 获取节点元数据（名称、类型、章节映射）──
    nodes = []
    node_chapter_map = {}
    node_name_map = {}  # O(1) 查找：node_id → name
    try:
        nodes = _cached_all_nodes(course_id)

        # 从已获取的节点数据中提取章节映射（避免冗余 Cypher 查询）
        for n in nodes:
            nid = n.get("id", "")
            node_name_map[nid] = n.get("name", nid)
            chap_id = n.get("chapter_id", "")
            if chap_id:
                node_chapter_map[nid] = str(chap_id)
    except Exception as e:
        print(f"[仪表盘] 获取节点数据失败: {e}")

    total_knowledge_points = len(nodes)
    # V15 P0-2: 区分"从未接触"与"不熟悉"
    _touched = sum(1 for n in nodes if progress_map.get(n.get("id", "")))
    mastered_count = sum(1 for n in nodes if progress_map.get(n.get("id", ""), {}).get("status") == "mastered")
    learning_count = sum(1 for n in nodes if progress_map.get(n.get("id", ""), {}).get("status") == "learning")
    unfamiliar_count = sum(1 for n in nodes if progress_map.get(n.get("id", ""), {}).get("status") == "unfamiliar")
    untouched_count = total_knowledge_points - _touched
    mastery_rate = round(mastered_count / max(total_knowledge_points, 1) * 100, 1)

    # ── 3. 错题本统计（wrong_book 表）──
    wrong_total = 0
    wrong_count_by_node = {}  # node_id → 错题数
    wrong_review_kp_count = 0  # 有错题的知识点数量（待复习知识点）
    wrong_top_node = None      # 高频错题知识点
    wrong_mastery_rate = 0.0   # 错题掌握率
    wrong_distribution = []    # 错题知识点分布（柱状图数据）
    wrong_trend = []           # 错题趋势（折线图数据）
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # 错题总数（未重做正确的）
                cur.execute(
                    """SELECT COUNT(*) AS total
                       FROM wrong_book
                       WHERE user_id = %s AND course_id = %s AND is_redo_correct = FALSE""",
                    (user_id, course_id)
                )
                wrong_total = cur.fetchone()["total"] or 0

                # 按知识点聚合错题数（通过 question_kp_tags 关联）
                cur.execute(
                    """SELECT qkt.node_id, COUNT(*) AS cnt
                       FROM wrong_book wb
                       JOIN question_kp_tags qkt ON wb.question_id = qkt.question_id
                       WHERE wb.user_id = %s AND wb.course_id = %s AND wb.is_redo_correct = FALSE
                       GROUP BY qkt.node_id""",
                    (user_id, course_id)
                )
                wrong_rows = cur.fetchall()
                for r in wrong_rows:
                    wrong_count_by_node[r["node_id"]] = r["cnt"]

                # 待复习知识点：有错题的知识点数量（按 node_id 去重）
                wrong_review_kp_count = len(wrong_count_by_node)

                # 高频错题：错误次数最多的知识点
                if wrong_count_by_node:
                    top_node_id = max(wrong_count_by_node, key=wrong_count_by_node.get)
                    wrong_top_node = {
                        "node_id": top_node_id,
                        "label": node_name_map.get(top_node_id, top_node_id),
                        "wrong_count": wrong_count_by_node[top_node_id],
                    }

                # 错题掌握率：已掌握知识点中曾错过的比例
                # = (曾有过错题但已掌握的知识点数) / (已掌握知识点总数)
                mastered_with_wrong = sum(
                    1 for nid in progress_map
                    if progress_map[nid].get("status") == "mastered" and nid in wrong_count_by_node
                )
                if mastered_count > 0:
                    wrong_mastery_rate = round(mastered_with_wrong / mastered_count * 100, 1)

                # 错题知识点分布（柱状图数据）
                for nid, cnt in wrong_count_by_node.items():
                    wrong_distribution.append({
                        "node_id": nid,
                        "label": node_name_map.get(nid, nid),
                        "wrong_count": cnt,
                    })
                # 按错题数降序排序
                wrong_distribution.sort(key=lambda x: -x["wrong_count"])

                # 错题趋势（折线图数据）：按 last_wrong_at 日期聚合
                # 注意：wrong_book 表没有 created_at，只有 last_wrong_at
                cur.execute(
                    """SELECT DATE(wb.last_wrong_at) AS wrong_date, COUNT(*) AS cnt
                       FROM wrong_book wb
                       WHERE wb.user_id = %s AND wb.course_id = %s AND wb.is_redo_correct = FALSE
                         AND wb.last_wrong_at IS NOT NULL
                       GROUP BY DATE(wb.last_wrong_at)
                       ORDER BY wrong_date ASC""",
                    (user_id, course_id)
                )
                trend_rows = cur.fetchall()
                for r in trend_rows:
                    wrong_trend.append({
                        "date": str(r["wrong_date"]),
                        "count": r["cnt"] or 0,
                    })
        finally:
            conn.close()
    except Exception as e:
        print(f"[仪表盘] 获取错题统计失败: {e}")

    # ── 3.5. 做题正确率统计（双维度加权融合算法第二个维度）──
    sub_stats = _query_submission_stats_by_user_node(user_id, course_id)

    # ── 4. 双维度加权融合（V15 P0-2修复：从未接触→None，区分于"不熟悉"）──
    # 五级量表：完全掌握/熟练/基本掌握/了解/未学习 → 100/75/50/25/0（learning 兼容为 50）
    mark_score_map = {"mastered": 100, "proficient": 75, "basic": 50, "aware": 25, "learning": 50}
    def _calc_mastery(nid):
        prog = progress_map.get(nid)
        status = prog.get("status", "") if prog else None
        sub_r = sub_stats.get(nid, {}).get("rate", 0)
        sub_t = sub_stats.get(nid, {}).get("total", 0)
        wrong_c = wrong_count_by_node.get(nid, 0)
        # 标记过 / 做过题 / 错过题 → 视为已交互（即使全错也判"未掌握"而非"未学习"）
        interacted = bool(status) or sub_t > 0 or wrong_c > 0
        return compute_node_mastery(status, sub_r, interacted)

    # ── 4.1 知识模块掌握度（基于新 mastery_score 聚合）──
    # V20：优先按图谱顶层节点（物理层 ⊃ 6 个模块）聚合；图谱无层级时回退章节口径。
    def _group_entry(gid, title, g_node_ids):
        g_scores = [_calc_mastery(nid) for nid in g_node_ids]
        g_valid = [s for s in g_scores if s is not None]
        return {
            "id": gid,
            "title": title,
            "mastery_rate": round(sum(g_valid) / max(len(g_valid), 1), 1) if g_valid else 0,
            "total_nodes": len(g_node_ids),
            "mastered_nodes": sum(1 for s in g_scores if s is not None and s >= 85),
            "proficient_nodes": sum(1 for s in g_scores if s is not None and 70 <= s < 85),
            "learning_nodes": sum(1 for s in g_scores if s is not None and 40 <= s < 70),
            "weak_nodes": sum(1 for s in g_scores if s is not None and 20 <= s < 40),
            "unfamiliar_nodes": sum(1 for s in g_scores if s is not None and s < 20),
        }

    chapters_data = []
    try:
        for g in _build_module_groups(course_id, nodes):
            chapters_data.append(_group_entry(g["id"], g["title"], g["node_ids"]))
    except Exception as e:
        print(f"[仪表盘] 知识模块聚合失败: {e}")
        chapters_data = []

    if not chapters_data:
        # 回退：按 chapter_sections 章节聚合
        try:
            chapter_tree = _cached_chapter_tree(course_id)
            for ch in chapter_tree:
                ch_sections = ch.get("sections", [])
                all_section_ids = [str(s["id"]) for s in ch_sections] + [str(ch["id"])]
                ch_nodes = [n.get("id", "") for n in nodes
                            if node_chapter_map.get(n.get("id", ""), "") in all_section_ids]
                chapters_data.append(_group_entry(ch["id"], ch["title"], ch_nodes))
        except Exception as e:
            print(f"[仪表盘] 获取章节数据失败: {e}")

    # ── 5. 知识点列表（双维度加权融合）──
    knowledge_points = []
    for n in nodes:
        nid = n.get("id", "")
        prog = progress_map.get(nid, {})
        wrong_count = wrong_count_by_node.get(nid, 0)
        ms = _calc_mastery(nid)
        sub = sub_stats.get(nid, {"total": 0, "correct": 0, "rate": 0.0})
        mark_s = mark_score_map.get(prog.get("status", ""), 0)

        lvl = mastery_level_info(ms)
        entry = {
            "id": nid,
            "label": node_name_map.get(nid, nid),
            "type": n.get("type", ""),
            "mastery": ms,
            "mastery_score": ms if ms is not None else 0,
            "mark_score": mark_s,
            "correct_rate": sub["rate"],
            "sub_total": sub["total"],
            "sub_correct": sub["correct"],
            "exam": bool(n.get("exam_scope", True)),
            "wrong_count": wrong_count,
            # V16: 5 级掌握度
            "status": lvl["level"],
            "status_label": lvl["label"],
            "status_color": lvl["color"],
            "status_tag": lvl["el_tag"],
        }
        knowledge_points.append(entry)

    # V15 P0-2: None（从未接触）排末尾
    knowledge_points.sort(key=lambda k: (-(k.get("mastery") if k.get("mastery") is not None else -1), k["label"]))

    # V16: 5 级掌握度模型
    scored_points = [kp for kp in knowledge_points if kp["mastery"] is not None]
    all_scores = [kp["mastery"] for kp in scored_points]
    untouched_count = total_knowledge_points - len(scored_points)
    mastered_count = sum(1 for s in all_scores if s >= 85)
    proficient_count = sum(1 for s in all_scores if 70 <= s < 85)
    learning_count = sum(1 for s in all_scores if 40 <= s < 70)
    weak_count = sum(1 for s in all_scores if 20 <= s < 40)
    unfamiliar_count = sum(1 for s in all_scores if s < 20)
    mastery_rate = round(sum(all_scores) / max(len(all_scores), 1), 1)

    # ── 6. 薄弱知识点TOP5（V16: 5级模型 — mastery<40 或 有错题）──
    weak_candidates = []
    for kp in knowledge_points:
        ms = kp.get("mastery")
        if ms is None:
            continue
        wrong_cnt = kp.get("wrong_count", 0)
        if ms < 40 or wrong_cnt > 0:
            lvl = mastery_level_info(ms)
            cr = kp.get("correct_rate")
            weak_candidates.append({
                "id": kp["id"], "label": kp["label"],
                "wrong_count": wrong_cnt,
                "status": lvl["level"],
                "status_label": lvl["label"],
                "status_color": lvl["color"],
                "mastery_rate": ms,
                # 用于前端"薄弱知识点 TOP5"展示错题正确率（替代原"掌握状态"文案）
                "correct_rate": float(cr) if cr not in (None, "") else None,
            })

    weak_candidates.sort(key=lambda w: (w["mastery_rate"], -w["wrong_count"]))
    weak_points_top5 = weak_candidates[:5]

    # ── 6.5 整体做题统计 + 周正确率趋势 + 学生错题列表（V17 新增，供教师端复用保证同步）──
    total_submissions = 0
    correct_count = 0
    weekly_trend = []
    wrong_questions = []
    recent_sessions = []  # 预定义：try 块失败时仍可绑定到 return dict，避免 UnboundLocalError
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                # 整体做题统计（本课程题目，考试+练习都计入）
                cur.execute(
                    """SELECT COUNT(*) AS t,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS c
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       WHERE s.user_id = %s""",
                    (course_id, user_id)
                )
                r = cur.fetchone()
                total_submissions = int(r["t"] or 0)
                correct_count = int(r["c"] or 0)

                # 周正确率趋势
                cur.execute(
                    """SELECT DATE_FORMAT(s.submitted_at, '%%Y-W%%v') AS wk,
                              COUNT(*) AS total,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       WHERE s.user_id = %s AND s.submitted_at IS NOT NULL
                       GROUP BY wk ORDER BY wk ASC""",
                    (course_id, user_id)
                )
                for r in cur.fetchall():
                    t = int(r["total"] or 0)
                    c = int(r["correct"] or 0)
                    weekly_trend.append({
                        "week": r["wk"],
                        "correct_rate": round(c / max(t, 1) * 100, 1),
                        "total": t,
                    })

                # 近次练习趋势（按练习场次 exam_id / 练习日聚合，替代周趋势，更贴近"每次练习"）
                # label 改为：exam 场次取考试标题；纯日期场次取当天首次提交题目摘要作为"练习标题"
                # 注：MySQL only_full_group_by 要求 correlated subquery 中所有引用列都用 ANY_VALUE 包裹
                cur.execute(
                    """SELECT COALESCE(s.exam_id, DATE(s.submitted_at)) AS sess,
                              MAX(s.submitted_at) AS last_time,
                              COUNT(*) AS total,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct,
                              COALESCE(
                                  (SELECT e.title FROM exams e WHERE e.id = ANY_VALUE(s.exam_id) LIMIT 1),
                                  (SELECT q2.stem
                                     FROM submissions s2
                                     JOIN questions q2 ON s2.question_id = q2.id AND q2.course_id = %s
                                    WHERE s2.user_id = %s
                                      AND COALESCE(ANY_VALUE(s2.exam_id), DATE(ANY_VALUE(s2.submitted_at))) = COALESCE(ANY_VALUE(s.exam_id), DATE(ANY_VALUE(s.submitted_at)))
                                    ORDER BY ANY_VALUE(s2.submitted_at) ASC
                                    LIMIT 1)
                              ) AS session_title
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       WHERE s.user_id = %s AND s.submitted_at IS NOT NULL
                       GROUP BY sess
                       ORDER BY MAX(s.submitted_at) DESC
                       LIMIT 12""",
                    (course_id, user_id, course_id, user_id)
                )
                raw_sessions = cur.fetchall()
                for r in reversed(raw_sessions):
                    sess = r["sess"]
                    if sess is None:
                        continue
                    t = int(r["total"] or 0)
                    c = int(r["correct"] or 0)
                    # 练习标题：exam 标题 or 首题摘要（去空白截断）；兜底"练习场次#X"
                    title = (r.get("session_title") or "").strip().replace("\n", " ")
                    if not title:
                        title = f"练习场次#{sess}"
                    else:
                        if len(title) > 14:
                            title = title[:14].rstrip() + "…"
                    label = title
                    recent_sessions.append({
                        "session": str(sess),
                        "label": label,
                        "correct_rate": round(c / max(t, 1) * 100, 1),
                        "total": t,
                        "last_time": str(r["last_time"]) if r.get("last_time") else None,
                    })

                # 学生错题列表（含题目与关联知识点，供教师端查看高频错题）
                cur.execute(
                    """SELECT wb.question_id, wb.wrong_count, wb.is_redo_correct, wb.last_wrong_at,
                              q.stem, q.type, qkt.node_id
                       FROM wrong_book wb
                       JOIN questions q ON wb.question_id = q.id
                       LEFT JOIN question_kp_tags qkt ON wb.question_id = qkt.question_id
                       WHERE wb.user_id = %s AND wb.course_id = %s
                       ORDER BY wb.wrong_count DESC, wb.last_wrong_at DESC""",
                    (user_id, course_id)
                )
                for r in cur.fetchall():
                    nid = r["node_id"]
                    wrong_questions.append({
                        "question_id": r["question_id"],
                        "stem": (r["stem"] or "")[:200],
                        "type": r["type"],
                        "node_id": nid,
                        "node_label": node_name_map.get(nid, nid) if nid else "未归类知识点",
                        "wrong_count": int(r["wrong_count"] or 0),
                        "is_redo_correct": bool(r["is_redo_correct"]),
                        "last_wrong_at": str(r["last_wrong_at"]) if r["last_wrong_at"] else None,
                    })
        finally:
            conn.close()
    except Exception as e:
        print(f"[仪表盘] 获取整体做题/错题统计失败: {e}")
    correct_rate = round(correct_count / max(total_submissions, 1) * 100, 1)

    # ── 7. AI学习建议（基于 study_progress + wrong_book）──
    # 先生成规则兜底建议（保证任何情况下都有建议，且绝对不阻塞加载）；
    # 再尝试用 AI 润色，失败/超时不影响返回（超时从 3s 降到 2s，避免拖慢仪表盘/详情弹窗）。
    advice_parts = []
    # ① 总体概览
    overview = f"整体掌握率 {mastery_rate}%，已掌握 {mastered_count}/{total_knowledge_points} 个知识点"
    weak_unfam = weak_count + unfamiliar_count
    if weak_unfam:
        overview += f"，仍有 {weak_unfam} 个薄弱/未掌握点待加强"
    if wrong_total:
        overview += f"，累计 {wrong_total} 道错题"
    advice_parts.append(overview)

    # ② 针对性重点（去重、变化表述，最多 3 个）
    focus_items = []
    for wp in weak_points_top5:
        mr = wp.get("mastery_rate")
        wc = wp.get("wrong_count", 0)
        if wc > 0 or (mr is not None and mr < 40):
            bits = []
            if mr is not None:
                bits.append(f"掌握率 {mr}%")
            if wc > 0:
                bits.append(f"{wc} 道错题待巩固")
            focus_items.append(f"{wp['label']}（{'；'.join(bits)}）")
    if focus_items:
        advice_parts.append("建议优先巩固：" + "、".join(focus_items[:3]))
        advice_parts.append("可先重做错题本中的相关题目，再做针对性练习巩固薄弱概念")

    # ③ 鼓励 / 保持
    if weak_unfam == 0 and wrong_total == 0:
        advice_parts.append("目前掌握情况良好，保持每日练习节奏即可")
    elif mastered_count > 0:
        advice_parts.append(f"已掌握的 {mastered_count} 个知识点保持熟练，重点放在上方薄弱点")

    ai_advice = "。".join(advice_parts) + "。"

    # 可选 AI 润色（不阻塞：超时/异常一律保留规则兜底）
    try:
        from qwen_client import analyze_learning
        import json, concurrent.futures

        unfamiliar_list = [kp["label"] for kp in knowledge_points
                           if kp.get("mastery") is not None and kp["mastery"] < 40]
        marking_text = (
            f"学习进度：已标记 {len(progress_map)} 个知识点，"
            f"已掌握 {mastered_count} 个（≥80%），学习中 {learning_count} 个（40-79%），"
            f"未掌握 {unfamiliar_count} 个（<40%）。\n"
            f"未掌握知识点：{', '.join(unfamiliar_list[:10]) if unfamiliar_list else '无'}"
        )
        wrong_top = sorted(wrong_count_by_node.items(), key=lambda x: -x[1])[:5]
        wrong_top_named = [f"{node_name_map.get(nid, nid)}({cnt}道)" for nid, cnt in wrong_top]
        wrong_text = (
            f"错题本统计：共 {wrong_total} 道错题。\n"
            f"错题最多的知识点：{', '.join(wrong_top_named) if wrong_top_named else '无'}"
        )
        sub_history = json.dumps({
            "wrong_book_stats": {"total": wrong_total, "top_by_node": dict(wrong_top[:5])},
            "unfamiliar_points": unfamiliar_list[:10],
            "mastery_summary": {
                "total": total_knowledge_points,
                "mastered": mastered_count,
                "learning": learning_count,
                "unfamiliar": unfamiliar_count,
            },
        }, ensure_ascii=False, default=str)

        def _ai_call():
            return analyze_learning(
                user_id=user_id, course_id=course_id,
                submission_history=sub_history,
                marking_status=marking_text + "\n" + wrong_text,
                query_type="student_report",
            )

        try:
            ai_result = _run_ai_with_timeout(_ai_call, timeout=0.2)
            cand = ai_result.get("study_advice", "") or ai_result.get("summary", "")
            if cand:
                ai_advice = cand
        except Exception:
            pass  # 保持规则兜底，不打日志刷屏
    except Exception:
        pass  # AI 模块不可用，保持规则兜底

    # ── 组装返回 ──
    return {
        "stats": {
            "total_knowledge_points": total_knowledge_points,
            "mastered_count": mastered_count,
            "proficient_count": proficient_count,
            "learning_count": learning_count,
            "weak_count": weak_count,
            "unfamiliar_count": unfamiliar_count,
            # 薄弱知识点总数：与 weak_points_top5 列表同口径（掌握率<40 或有错题），
            # 供前端 KPI 与列表显示一致，避免「KPI=0、列表=4个」的口径割裂。
            "weak_points_total": len(weak_candidates),
            "untouched_count": untouched_count,
            "mastery_rate": mastery_rate,
            "wrong_total": wrong_total,
            "study_days": study_days,
            # ── 错题分析区域新增字段 ──
            "wrong_review_kp_count": wrong_review_kp_count,    # 待复习知识点数
            "wrong_top_node": wrong_top_node,                   # 高频错题知识点
            "wrong_mastery_rate": wrong_mastery_rate,            # 错题掌握率
        },
        "chapters": chapters_data,
        "knowledge_points": knowledge_points,
        "weak_points_top5": weak_points_top5,
        # 全部薄弱知识点（与 TOP5 同口径，供前端「展开全部薄弱点」使用，不截断）
        "weak_points_all": weak_candidates,
        "ai_advice": ai_advice,
        # ── 错题分析区域新增数据 ──
        "wrong_distribution": wrong_distribution,   # 错题知识点分布（柱状图）
        "wrong_trend": wrong_trend,                  # 错题趋势（折线图）
        # ── V17 新增：整体做题统计 / 周趋势 / 错题列表（教师端学生详情复用，保证两端同步）──
        "total_submissions": total_submissions,
        "correct_count": correct_count,
        "correct_rate": correct_rate,
        "weekly_trend": weekly_trend,
        "recent_sessions": recent_sessions,   # 近次练习正确率趋势（按场次/日）
        "wrong_questions": wrong_questions,
        # 班级对标基线（个人 vs 班级），供学生端"学习对标"模块使用
        "class_baseline": _compute_class_comparison(course_id, user_id),
        "data_sufficient": total_knowledge_points > 0 and len(scored_points) >= max(total_knowledge_points * 0.1, 1),  # V15 新增：冷启动空态判断
    }


# ================================================================
# 单个知识点学情分析
# ================================================================

def get_node_analytics(course_id: int, node_id: str) -> dict:
    """
    单个知识点学情分析（对齐工作流⑦ teaching_suggestion）。

    流程：
    1. 获取全班统计，提取该知识点相关信息
    2. 构建上下文 → 调 AI 生成教学建议
    3. AI 失败 → 返回基础信息

    返回：
    {
        "node_id": "...",
        "key_issues": ["..."],
        "suggested_methods": ["..."],
        "suggested_materials": ["..."],
        "_fallback": true/false
    }
    """
    # 1. 获取班级统计用于构建上下文
    try:
        class_stats = get_class_stats(course_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取班级统计失败: {str(e)}")

    # 构建知识点相关上下文
    total_students = len(class_stats) if class_stats else 0
    context_lines = [
        f"知识点ID：{node_id}",
        f"班级人数：{total_students}",
    ]

    if class_stats:
        mastered_count = sum(
            1 for s in class_stats
            if (s.get("mastered_nodes") or 0) > 0 and (s.get("marked_nodes") or 0) > 0
        )
        context_lines.append(
            f"有学习记录的学生数：{mastered_count}"
        )

    marking_context = "\n".join(context_lines) if context_lines else f"知识点: {node_id}"

    # 2. 调 AI（结果缓存 10 分钟；首次约 10-15s）
    ai_result = None
    ai_error = None
    _ck = (course_id, node_id)
    _cached = _node_suggestion_ai_cache.get(_ck)
    if _cached and time.time() - _cached[0] < 600:
        ai_result = _cached[1]
    else:
        try:
            def _ai_call():
                return _call_analytics_ai(
                    course_id=course_id,
                    marking_status=marking_context,
                    query_type="teaching_suggestion",
                )

            ai_result = _run_ai_with_timeout(_ai_call, timeout=8)
            if ai_result and not ai_result.get("_fallback"):
                _node_suggestion_ai_cache[_ck] = (time.time(), ai_result)
        except Exception as e:
            ai_error = str(e)
            print(f"[学情分析] 知识点分析 AI 失败: {e}")

    # 3. 构建响应
    if ai_result and not ai_result.get("_fallback"):
        return {
            "node_id": node_id,
            "key_issues": ai_result.get("key_issues", []),
            "suggested_methods": ai_result.get("suggested_methods", []),
            "suggested_materials": ai_result.get("suggested_materials", []),
            "_fallback": False,
        }
    else:
        return {
            "node_id": node_id,
            "key_issues": [f"知识点 {node_id} 需关注"],
            "suggested_methods": ["建议结合课堂反馈和做题数据进一步分析"],
            "suggested_materials": [],
            "_fallback": True,
            "ai_error": ai_error if ai_error else None,
        }


# ================================================================
# V8 薄弱知识点算法辅助函数
# ================================================================

def _calc_wrong_score(wrong_count: int) -> float:
    """错题维度得分（0-10分）：0→0, 1→2, 2→4, 3→6, 4→8, ≥5→10"""
    if wrong_count <= 0: return 0.0
    if wrong_count == 1: return 2.0
    if wrong_count == 2: return 4.0
    if wrong_count == 3: return 6.0
    if wrong_count == 4: return 8.0
    return 10.0

def _calc_status_score(status) -> float:
    """掌握状态维度得分（0-10分）：mastered→0, learning→5, unfamiliar→10, null→0"""
    if status == "mastered": return 0.0
    if status == "learning": return 5.0
    if status == "unfamiliar": return 10.0
    return 0.0  # null/未标记 → 0

def _calc_individual_weak_score(wrong_count: int, status) -> float | None:
    """计算个体薄弱分；无做题、无标记时返回 None，不把“未知”误判为“正常”。"""
    has_wrong_evidence = wrong_count > 0
    has_status_evidence = status in ("mastered", "learning", "unfamiliar")
    if not has_wrong_evidence and not has_status_evidence:
        return None
    if has_wrong_evidence and has_status_evidence:
        return round(_calc_wrong_score(wrong_count) * 0.6 + _calc_status_score(status) * 0.4, 2)
    if has_wrong_evidence:
        return _calc_wrong_score(wrong_count)
    return _calc_status_score(status)

def _get_weak_level(avg_score: float) -> tuple:
    """
    薄弱等级判断。
    返回 (等级名称, emoji, 颜色hex)
    """
    if avg_score >= 7.0: return ("严重薄弱", "🔴", "#EF4444")
    if avg_score >= 4.5: return ("中等薄弱", "🟡", "#EAB308")
    if avg_score >= 2.0: return ("轻微薄弱", "🟠", "#F97316")
    return ("正常", "🟢", "#22C55E")


# ================================================================
# 教师端学情分析 - 学期概览（V4 新增 6 个数据函数）
# ================================================================

@_ttl_cache(ttl=60)
def _query_study_progress_by_course(course_id: int):
    """
    查询全班学生的 study_progress 数据。
    返回 {student_id: {node_id: status}} 字典。

    加 60s TTL 缓存：该结果被知识点掌握、薄弱TOP10、班级对照、教学建议等多处
    重复调用，原先每个请求都全表扫一遍，是弹窗加载慢的主要来源之一。
    """
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT sp.user_id, sp.node_id, sp.status
                       FROM study_progress sp
                       JOIN enrollments e ON sp.user_id = e.user_id AND sp.course_id = e.course_id
                       WHERE sp.course_id = %s""",
                    (course_id,)
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        result = {}
        for r in rows:
            uid = r["user_id"]
            if uid not in result:
                result[uid] = {}
            result[uid][r["node_id"]] = r["status"]
        return result
    except Exception as e:
        print(f"[学期概览] 获取 study_progress 失败: {e}")
        return {}


@_ttl_cache(ttl=60)
def _query_submission_stats_by_course(course_id: int) -> dict:
    """
    V15 新增：批量查询全班学生各知识点的做题正确率（用于统一口径）。
    返回 {student_id: {node_id: {correct, total, rate}}} 字典。
    """
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT s.user_id, qkt.node_id,
                              COUNT(s.id) AS total,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       JOIN question_kp_tags qkt ON q.id = qkt.question_id
                       GROUP BY s.user_id, qkt.node_id""",
                    (course_id,)
                )
                rows = cur.fetchall()
        finally:
            conn.close()
        result = {}
        for r in rows:
            uid = r["user_id"]
            if uid not in result:
                result[uid] = {}
            total = r["total"] or 0
            correct = r["correct"] or 0
            result[uid][r["node_id"]] = {
                "total": total,
                "correct": correct,
                "rate": round(correct / total * 100, 1) if total > 0 else 0.0,
            }
        return result
    except Exception as e:
        print(f"[班级概览] 批量获取做题统计失败: {e}")
        return {}


@_ttl_cache(ttl=60)
def _query_enrolled_students(course_id: int) -> list:
    """查询课程已选课的学生列表（仅 student 角色）"""
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT u.id, u.username
                       FROM users u
                       JOIN enrollments e ON u.id = e.user_id
                       WHERE e.course_id = %s AND u.role = 'student'""",
                    (course_id,)
                )
                return cur.fetchall()
        finally:
            conn.close()
    except Exception as e:
        print(f"[学期概览] 获取学生列表失败: {e}")
        return []


def _query_wrong_book_by_course(course_id: int):
    """
    查询全班学生的 wrong_book 数据（按学生×知识点聚合）。
    返回 {student_id: {node_id: wrong_count}} 字典。
    """
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT wb.user_id, qkt.node_id, COUNT(*) AS cnt
                       FROM wrong_book wb
                       JOIN question_kp_tags qkt ON wb.question_id = qkt.question_id
                       WHERE wb.course_id = %s AND wb.is_redo_correct = FALSE
                       GROUP BY wb.user_id, qkt.node_id""",
                    (course_id,)
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        result = {}
        for r in rows:
            uid = r["user_id"]
            if uid not in result:
                result[uid] = {}
            result[uid][r["node_id"]] = r["cnt"]
        return result
    except Exception as e:
        print(f"[教学洞察] 获取错题本数据失败: {e}")
        return {}


def _query_course_info(course_id: int) -> dict:
    """查询课程基本信息"""
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT name FROM courses WHERE id = %s", (course_id,))
                row = cur.fetchone()
        finally:
            conn.close()
        return {"name": row["name"] if row else "未知课程"}
    except Exception as e:
        print(f"[学期概览] 获取课程信息失败: {e}")
        return {"name": "未知课程"}


@_ttl_cache(ttl=60)
def _query_node_submission_stats(course_id: int):
    """
    通过 question_kp_tags + submissions 查询各知识点的做题正确率。
    返回 {node_id: {correct: int, total: int}} 字典。
    """
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT qkt.node_id,
                               COUNT(s.id) AS total,
                               SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                       FROM question_kp_tags qkt
                       JOIN questions q ON qkt.question_id = q.id AND q.course_id = %s
                       JOIN submissions s ON q.id = s.question_id
                       GROUP BY qkt.node_id""",
                    (course_id,)
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        result = {}
        for r in rows:
            result[r["node_id"]] = {"correct": r["correct"] or 0, "total": r["total"] or 0}
        return result
    except Exception as e:
        print(f"[学期概览] 获取知识点做题统计失败: {e}")
        return {}


def get_class_overview(course_id: int) -> dict:
    """
    【V4 新增】教师端班级概览数据 —— 顶部信息栏。

    返回：
    {
        "course_name": "计算机网络",
        "total_students": 30,
        "avg_mastery_rate": 72.5,
        "total_submissions": 450,
        "weak_kp_count": 5
    }
    """
    try:
        course_info = _query_course_info(course_id)
        students = _query_enrolled_students(course_id)
        total_students = len(students)

        # 班级做题统计
        try:
            class_stats = get_class_stats(course_id)
        except Exception:
            class_stats = []

        total_submissions = sum(s.get("total_submissions", 0) or 0 for s in class_stats)

        # V15 P0-1: 统一掌握率计算 — 双维度加权融合
        # 对每个有标记或做题数据的学生，逐个节点计算 compute_node_mastery，再取平均
        progress = _query_study_progress_by_course(course_id)
        sub_stats_by_course = _query_submission_stats_by_course(course_id)
        mastery_sum = 0.0
        mastery_count = 0
        all_node_ids = set()
        for sid_dict in progress.values():
            all_node_ids.update(sid_dict.keys())
        for sd in sub_stats_by_course.values():
            all_node_ids.update(sd.keys())

        for sid in [s["id"] for s in students]:
            prog = progress.get(sid, {})
            subs = sub_stats_by_course.get(sid, {})
            student_scores = []
            for nid in all_node_ids:
                status = prog.get(nid)  # None=从未标记, "mastered"/"learning"/"unfamiliar"
                sub_r = subs.get(nid, {}).get("rate", 0.0)
                ms = compute_node_mastery(status, sub_r)
                if ms is not None:
                    student_scores.append(ms)
            if student_scores:
                mastery_sum += sum(student_scores) / len(student_scores)
                mastery_count += 1

        avg_mastery_rate = round(mastery_sum / max(mastery_count, 1), 1)
        data_coverage_rate = round(mastery_count / total_students * 100, 1) if total_students else 0

        # 薄弱知识点数：掌握率 < 60%
        all_node_ids = set()
        for nodes in progress.values():
            all_node_ids.update(nodes.keys())
        weak_count = 0
        for nid in all_node_ids:
            total_tagged = sum(1 for nodes in progress.values() if nid in nodes)
            mastered_tagged = sum(1 for nodes in progress.values() if nodes.get(nid) == "mastered")
            if total_tagged > 0:
                rate = mastered_tagged / total_tagged * 100
                if rate < 40:
                    weak_count += 1

        return {
            "course_name": course_info["name"],
            "total_students": total_students,
            "avg_mastery_rate": avg_mastery_rate,
            "total_submissions": total_submissions,
            "weak_kp_count": weak_count,
            "evidence_students": mastery_count,
            "data_coverage_rate": data_coverage_rate,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "metric_note": "V15统一口径：双维度加权融合(标记x0.5+做题正确率x0.5)；覆盖率反映结论代表性",
            "data_sufficient": data_coverage_rate >= 30 and mastery_count >= 3,
        }
    except Exception as e:
        print(f"[学期概览] 班级概览失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取班级概览失败: {str(e)}")


def get_class_trend(course_id: int, period: str = "week") -> dict:
    """
    【A档#43 新增】班级学业趋势：全班平均正确率随时间变化的折线数据。

    数据来源：submissions 表（与 get_student_dashboard_data 的 weekly_trend 同源，
    保证教师端/学生端口径一致）。按 period 聚合全班所有学生作答：
      - week:    按 ISO 周（%Y-W%v）
      - month:   按自然月（%Y-%m）
      - semester: 按 ISO 周（完整学期，不截断）

    返回：
    {
        "period": "week",
        "trend": [{"period": "2026-W31", "correct_rate": 72.5, "total": 120}, ...],
        "data_sufficient": bool
    }
    """
    try:
        if period not in ("week", "month", "semester"):
            period = "week"
        # 注意：DATE_FORMAT 的格式串必须作为 SQL 字面量内联（用 %% 转义），
        # 不能作为 %s 参数传入——参数传入时 %% 不会被还原为 %，会导致 MySQL 原样输出。
        fmt_literal = "'%%Y-%%m'" if period == "month" else "'%%Y-W%%v'"
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"""SELECT DATE_FORMAT(s.submitted_at, {fmt_literal}) AS bucket,
                              COUNT(*) AS total,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                       FROM submissions s
                       JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                       WHERE s.submitted_at IS NOT NULL
                       GROUP BY bucket ORDER BY bucket ASC""",
                    (course_id,)
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        trend = []
        for r in rows:
            t = int(r["total"] or 0)
            c = int(r["correct"] or 0)
            if t == 0:
                continue
            trend.append({
                "period": r["bucket"],
                "correct_rate": round(c / t * 100, 1),
                "total": t,
            })
        return {
            "period": period,
            "trend": trend,
            "data_sufficient": len(trend) >= 2,
        }
    except Exception as e:
        print(f"[班级趋势] 聚合失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"班级学业趋势聚合失败: {str(e)}")


@_ttl_cache(ttl=90)
def get_knowledge_mastery_class(course_id: int) -> dict:
    """
    【V4 新增】教师端全班各知识点掌握率数据。

    加 90s TTL 缓存：get_node_teaching_suggestion() 每次都会整份重算全班所有知识点
    掌握率（Neo4j 全节点 + 逐学生逐节点计算），而教师端「悬停预拉取」会并发触发多次，
    是「知识点详情/教学建议」30s 超时的直接原因。

    返回：
    {
        "knowledge_points": [
            {"node_id": "...", "label": "...", "mastery_rate": 75.0,
             "chapter_id": "...", "chapter_title": "...",
             "total_students": 30, "mastered_count": 22, "question_count": 15}
        ],
        "total_students": 30
    }
    """
    try:
        students = _query_enrolled_students(course_id)
        total_students = len(students)
        progress = _query_study_progress_by_course(course_id)
        sub_stats_by_course = _query_submission_stats_by_course(course_id)

        if total_students == 0:
            return {"knowledge_points": [], "total_students": 0}

        # 从 Neo4j 获取所有节点（走 TTL 缓存，避免每次点击知识点都重连 bolt）
        all_nodes = _cached_all_nodes(course_id)

        # get_all_nodes 已携带 chapter_id，避免为同一批节点再次访问 Neo4j。
        node_chapter_map = {
            str(node.get("id") or node.get("node_id")): str(node.get("chapter_id"))
            for node in all_nodes
            if (node.get("id") or node.get("node_id")) and node.get("chapter_id")
        }

        # 章节ID→标题映射
        chapter_title_map = {}
        try:
            tree = _cached_chapter_tree(course_id)
            for ch in tree:
                chapter_title_map[str(ch["id"])] = ch["title"]
                for sec in ch.get("sections", []):
                    chapter_title_map[str(sec["id"])] = sec["title"]
        except Exception:
            pass

        # V20：知识模块归属（图谱顶层，如「传输媒体」），优先于 chapter_sections 章节口径
        node_module_map = _node_module_map(course_id)

        # 题目统计
        node_sub_stats = _query_node_submission_stats(course_id)

        # 计算各知识点掌握率
        knowledge_points = []
        node_ids_seen = set()
        for node in all_nodes:
            nid = node.get("id") or node.get("node_id", "")
            if not nid or nid in node_ids_seen:
                continue
            node_ids_seen.add(nid)

            # V16: 5级双维度加权掌握率
            scores_for_node = []
            for sid in progress:
                status = progress.get(sid, {}).get(nid)
                sub_r = sub_stats_by_course.get(sid, {}).get(nid, {}).get("rate", 0.0)
                ms = compute_node_mastery(status, sub_r)
                if ms is not None:
                    scores_for_node.append(ms)
            mastered_count = sum(1 for s in scores_for_node if s >= 85)
            proficient_count = sum(1 for s in scores_for_node if 70 <= s < 85)
            learning_count = sum(1 for s in scores_for_node if 40 <= s < 70)
            # 掌握率 = 已掌握人数 / 全班人数 × 100%；与下方「mastered_count/total_students 人」口径完全一致，
            # 避免出现“进度条显示 71% 但文字显示 22/30 人(73%)”这类不一致。
            rate = round(mastered_count / max(total_students, 1) * 100, 1) if total_students else 0

            _mod = node_module_map.get(nid, {})
            chap_id = _mod.get("id") or node_chapter_map.get(nid, "")
            sub_stats = node_sub_stats.get(nid, {"correct": 0, "total": 0})

            lvl = mastery_level_info(rate)
            knowledge_points.append({
                "node_id": nid,
                "label": node.get("label", node.get("name", nid)),
                "mastery_rate": rate,
                "mastery_level": lvl["level"],
                "mastery_label": lvl["label"],
                "mastery_color": lvl["color"],
                "chapter_id": chap_id,
                "chapter_title": _mod.get("title") or chapter_title_map.get(chap_id, "未分类"),
                "total_students": total_students,
                "mastered_count": mastered_count,
                "proficient_count": proficient_count,
                "learning_count": learning_count,
                "question_count": sub_stats["total"],
                "question_correct_rate": round(
                    sub_stats["correct"] / max(sub_stats["total"], 1) * 100, 1
                ) if sub_stats["total"] > 0 else 0,
            })

        # 按章节分组排序
        knowledge_points.sort(key=lambda k: (k["chapter_title"], -k["mastery_rate"]))

        return {"knowledge_points": knowledge_points, "total_students": total_students, "metric_note": "掌握率=已掌握人数/全班人数×100%，与「X/Y人」一致；双维度加权(标记x0.5+做题正确率x0.5)用于内部掌握度评分"}
    except Exception as e:
        print(f"[学期概览] 知识点掌握率失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取知识点掌握率失败: {str(e)}")


def get_weak_points_top10(course_id: int) -> dict:
    """
    【V8 增强】薄弱知识点 TOP10（基于错题本 + 图谱标记状态）。

    新算法：
    - 两类证据均存在：个体薄弱分 = 错题得分 × 0.6 + 掌握状态得分 × 0.4
    - 仅有一类证据：使用该类得分；两类均无：记为未知，不进入均值
    - 错题得分：0→0, 1→2, 2→4, 3→6, 4→8, ≥5→10
    - 掌握状态得分：mastered→0, learning→5, unfamiliar→10
    - 班级平均薄弱分 = 有效证据学生个体薄弱分的算术平均值
    - 班级薄弱度标准差 = 全班个体薄弱分的标准差
    - 按班级平均薄弱分降序取 TOP10

    额外标记：
    - 标准差 > 3.0 → "⚠️ 两极分化严重"
    - 错题人数 > 全班人数 × 0.3 → "📈 共性问题"

    薄弱等级颜色：
    - ≥7.0 → 严重薄弱 🔴  #EF4444
    - 4.5-6.9 → 中等薄弱 🟡  #EAB308
    - 2.0-4.4 → 轻微薄弱 🟠  #F97316
    - <2.0 → 正常 🟢  #22C55E

    返回：
    {
        "weak_points": [...],       // TOP10 知识点列表
        "class_avg_weak_score": 5.6, // 班级整体平均薄弱分
        "class_weak_level": "中等薄弱",
        "class_weak_color": "🟡",
        "class_weak_color_hex": "#EAB308",
        "total_students": 30,
    }
    """
    import statistics

    # 1. 获取学生、标记状态、错题本数据
    students = _query_enrolled_students(course_id)
    total_students = len(students)
    if total_students == 0:
        return {
            "weak_points": [], "class_avg_weak_score": 0,
            "class_weak_level": "正常", "class_weak_color": "🟢",
            "class_weak_color_hex": "#22C55E", "total_students": 0,
        }

    progress = _query_study_progress_by_course(course_id)
    wrong_book = _query_wrong_book_by_course(course_id)
    sub_stats_by_course = _query_submission_stats_by_course(course_id)

    # 2. 从 Neo4j 获取所有节点 + 章节映射（TTL 缓存）
    all_nodes = _cached_all_nodes(course_id)

    # 章节信息随节点一次返回，避免第二次Neo4j往返拖慢学情概览。
    node_chapter_map = {
        str(node.get("id") or node.get("node_id")): str(node.get("chapter_id"))
        for node in all_nodes
        if (node.get("id") or node.get("node_id")) and node.get("chapter_id")
    }

    # 章节标题映射
    chapter_title_map = {}
    try:
        tree = _cached_chapter_tree(course_id)
        for ch in tree:
            chapter_title_map[str(ch["id"])] = ch["title"]
            for sec in ch.get("sections", []):
                chapter_title_map[str(sec["id"])] = sec["title"]
    except Exception:
        pass

    # V20：知识模块归属（图谱顶层），优先于 chapter_sections 章节口径
    node_module_map = _node_module_map(course_id)

    # 3. 为每个知识点计算班级级统计
    student_ids = [s["id"] for s in students]

    node_stats = []
    for node in all_nodes:
        nid = node.get("id") or node.get("node_id", "")
        if not nid:
            continue

        individual_scores = []
        wrong_student_count = 0
        wrong_count_total = 0

        for sid in student_ids:
            stu_wrong = wrong_book.get(sid, {}).get(nid, 0)
            stu_status = progress.get(sid, {}).get(nid)

            score = _calc_individual_weak_score(stu_wrong, stu_status)
            if score is not None:
                individual_scores.append(score)

            if stu_wrong > 0:
                wrong_student_count += 1
                wrong_count_total += stu_wrong

        avg_weak_score = statistics.mean(individual_scores) if individual_scores else 0
        std_dev = statistics.stdev(individual_scores) if len(individual_scores) > 1 else 0
        sample_size = len(individual_scores)
        coverage_rate = round(sample_size / total_students * 100, 1) if total_students else 0
        confidence = "高" if coverage_rate >= 70 and sample_size >= 10 else (
            "中" if coverage_rate >= 40 and sample_size >= 5 else "低"
        )

        # 标记
        tags = []
        if std_dev > 3.0:
            tags.append("⚠️ 两极分化严重")
        if wrong_student_count > total_students * 0.3:
            tags.append("📈 共性问题")

        level_info = _get_weak_level(avg_weak_score)

        # 班级确认掌握率（与左侧“各知识点确认掌握率”同源，便于对照）
        mastery_scores = []
        for sid in student_ids:
            stu_status = progress.get(sid, {}).get(nid)
            stu_sub = sub_stats_by_course.get(sid, {}).get(nid, {})
            stu_sub_r = stu_sub.get("rate", 0.0)
            stu_sub_t = stu_sub.get("total", 0)
            stu_interacted = bool(stu_status) or stu_sub_t > 0
            ms = compute_node_mastery(stu_status, stu_sub_r, stu_interacted)
            if ms is not None:
                mastery_scores.append(ms)
        mastered_count = sum(1 for s in mastery_scores if s >= 85)
        # 与「各知识点确认掌握率」同源：掌握率 = 已掌握人数 / 全班人数
        node_mastery = round(mastered_count / max(total_students, 1) * 100, 1) if total_students else 0

        node_stats.append({
            "node_id": nid,
            "label": node.get("label", node.get("name", nid)),
            "avg_weak_score": round(avg_weak_score, 1),
            "mastery_rate": node_mastery,
            "std_dev": round(std_dev, 1),
            "wrong_student_count": wrong_student_count,
            "total_students": total_students,
            "wrong_count_total": wrong_count_total,
            "sample_size": sample_size,
            "coverage_rate": coverage_rate,
            "confidence": confidence,
            "level": level_info[0],
            "emoji": level_info[1],
            "color_hex": level_info[2],
            "tags": tags,
            "chapter_title": node_module_map.get(nid, {}).get("title") or chapter_title_map.get(
                node_chapter_map.get(nid, ""), "未分类"
            ),
        })

    # 4. 按平均薄弱分降序排列，返回全部有证据的知识点（前端再按 TOP10 展示并提供“查看所有”）
    node_stats.sort(key=lambda x: -x["avg_weak_score"])
    # 未产生任何证据的知识点保持“未知”，不进入薄弱排行。
    weak_top10 = [item for item in node_stats if item["sample_size"] > 0][:30]

    # 班级整体薄弱度
    all_avg_scores = [item["avg_weak_score"] for item in node_stats if item["sample_size"] > 0]
    class_avg = round(statistics.mean(all_avg_scores) if all_avg_scores else 0, 1)
    class_level = _get_weak_level(class_avg)

    return {
        "weak_points": weak_top10,
        "class_avg_weak_score": class_avg,
        "class_weak_level": class_level[0],
        "class_weak_color": class_level[1],
        "class_weak_color_hex": class_level[2],
        "total_students": total_students,
    }


def get_student_list(course_id: int) -> dict:
    """
    【V4 新增】教师端学生列表（含掌握率、做题率、正确率）。
    V18 优化：掌握率改为与详情页/仪表盘同一套 compute_node_mastery 融合算法
              （标记×0.5 + 做题正确率×0.5），不再仅依赖图谱标记，避免全班恒为 0%。
    """
    try:
        students = _query_enrolled_students(course_id)
        progress = _query_study_progress_by_course(course_id)

        # 整体做题统计（按学生）+ 各学生各知识点正确率（用于融合掌握率）
        sub_stats = {}
        sub_by_user_node = {}
        try:
            from mysql_client import get_connection
            conn = get_connection()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """SELECT s.user_id,
                                  COUNT(*) AS total_submissions,
                                  SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct_count
                           FROM submissions s
                           JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                           GROUP BY s.user_id""",
                        (course_id,)
                    )
                    for r in cur.fetchall():
                        sub_stats[r["user_id"]] = {
                            "total_submissions": r["total_submissions"] or 0,
                            "correct_count": r["correct_count"] or 0,
                        }
                    # 各学生各知识点正确率（考试 + 练习，与详情页同源）
                    cur.execute(
                        """SELECT s.user_id, qkt.node_id,
                                  COUNT(*) AS total,
                                  SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct
                           FROM submissions s
                           JOIN questions q ON s.question_id = q.id AND q.course_id = %s
                           JOIN question_kp_tags qkt ON s.question_id = qkt.question_id
                           GROUP BY s.user_id, qkt.node_id""",
                        (course_id,)
                    )
                    for r in cur.fetchall():
                        uid = r["user_id"]
                        nid = r["node_id"]
                        tot = int(r["total"] or 0)
                        cor = int(r["correct"] or 0)
                        sub_by_user_node.setdefault(uid, {})[nid] = {
                            "total": tot,
                            "correct": cor,
                            "rate": round(cor / tot * 100, 1) if tot > 0 else 0.0,
                        }
            finally:
                conn.close()
        except Exception:
            pass

        # 课程所有知识点（用于与详情页一致的“全量平均”算法）
        node_ids = []
        try:
            node_ids = [n.get("id") or n.get("node_id") for n in _cached_all_nodes(course_id)
                        if (n.get("id") or n.get("node_id"))]
        except Exception:
            node_ids = []

        student_list = []
        for stu in students:
            sid = stu["id"]
            username = stu["username"]

            # 融合掌握率：与详情页/仪表盘同一套算法（标记×0.5 + 做题正确率×0.5）
            scores = []
            for nid in node_ids:
                status = progress.get(sid, {}).get(nid)
                sub = sub_by_user_node.get(sid, {}).get(nid, {"total": 0, "rate": 0.0})
                interacted = bool(status) or sub["total"] > 0
                ms = compute_node_mastery(status, sub["rate"], interacted)
                if ms is not None:
                    scores.append(ms)
            mastery_rate = round(sum(scores) / max(len(scores), 1), 1) if scores else 0.0

            # 做题统计
            cs = sub_stats.get(sid, {})
            total_sub = cs.get("total_submissions", 0)
            correct_cnt = cs.get("correct_count", 0)
            correct_rate = round(correct_cnt / max(total_sub, 1) * 100, 1)

            # 活跃判断：做题 > 10 且掌握率 > 50%
            is_active = total_sub > 10 and mastery_rate > 50

            student_list.append({
                "user_id": sid,
                "username": username,
                "mastery_rate": mastery_rate,
                "total_submissions": total_sub,
                "correct_rate": correct_rate,
                "is_active": is_active,
            })

        student_list.sort(key=lambda s: (-s["mastery_rate"], -s["total_submissions"]))
        return {"students": student_list}
    except Exception as e:
        print(f"[学期概览] 学生列表失败: {e}")
        traceback.print_exc()
        return {"students": []}


@_ttl_cache(ttl=120)
def _compute_class_comparison(course_id: int, user_id: int = None) -> dict:
    """
    【A档#44 新增】班级对照基线，供学生详情“个体 vs 班级”对比。

    返回：
    {
        "mastery_rate": 全班整体平均掌握率（逐学生逐节点双维度加权均值再平均，
                       与 get_student_dashboard_data 的 _calc_mastery 同口径），
        "correct_rate": 全班做题正确率（correct/total），
        "chapter_mastery": [{title, mastery_rate, total_nodes}]  各章节班级平均掌握率,
        "class_rank": 当前学生在班级中的掌握率排名（1 为最好，仅当 user_id 传入时）,
        "class_size": 参与排名的学生数,
        "my_mastery_rate": 当前学生整体掌握率（0-100，仅当 user_id 传入时）
    }
    失败返回安全默认值，绝不阻断学生详情主流程。
    """
    try:
        nodes = _cached_all_nodes(course_id)
        progress = _query_study_progress_by_course(course_id)
        subs = _query_submission_stats_by_course(course_id)
        students = _query_enrolled_students(course_id)
        student_ids = [s["id"] for s in students]

        # 全班做题正确率
        class_stats = get_class_stats(course_id)
        total_sub = sum(s.get("total_submissions", 0) or 0 for s in class_stats)
        total_correct = sum(s.get("correct_count", 0) or 0 for s in class_stats)
        correct_rate = float(round((float(total_correct) / float(max(total_sub, 1))) * 100, 1))

        # 节点→章节映射
        node_chapter_map = {}
        for n in nodes:
            cid = n.get("chapter_id", "")
            if cid:
                node_chapter_map[n.get("id", "")] = str(cid)
        chapter_tree = _cached_chapter_tree(course_id)

        all_node_ids = set()
        for d in progress.values():
            all_node_ids.update(d.keys())
        for d in subs.values():
            all_node_ids.update(d.keys())

        # 预计算每个学生的逐节点掌握率（含 interacted 判定，确保与仪表盘口径一致）
        per_student_node = {}
        student_overalls = []  # [(sid, overall_mastery)]
        for sid in student_ids:
            prog = progress.get(sid, {})
            subd = subs.get(sid, {})
            m = {}
            for n in nodes:
                nid = n.get("id", "")
                status = prog.get(nid)
                sr = subd.get(nid, {}).get("rate", 0.0)
                st = subd.get(nid, {}).get("total", 0) or 0
                interacted = bool(status) or st > 0
                m[nid] = compute_node_mastery(status, sr, interacted)
            per_student_node[sid] = m
            sc = [v for v in m.values() if v is not None]
            if sc:
                student_overalls.append((sid, sum(sc) / len(sc)))
        all_overalls = [o for _, o in student_overalls]
        mastery_rate = float(round(sum(all_overalls) / max(len(all_overalls), 1), 1))

        # 个人在班级中的排名（掌握率降序，1 为最好）
        class_size = len(student_overalls)
        class_rank = None
        my_mastery_rate = None
        if user_id is not None:
            ranked = sorted(student_overalls, key=lambda x: -x[1])
            for i, (sid, _o) in enumerate(ranked):
                if sid == user_id:
                    class_rank = i + 1
                    break
            for sid, o in student_overalls:
                if sid == user_id:
                    my_mastery_rate = float(round(o, 1))
                    break

        # 班级各知识模块平均掌握率（V20：优先图谱顶层模块，回退 chapter_sections）
        chapter_mastery = []
        groups = _build_module_groups(course_id, nodes)
        if not groups:
            for ch in chapter_tree:
                section_ids = [str(s["id"]) for s in ch.get("sections", [])] + [str(ch["id"])]
                groups.append({
                    "title": ch["title"],
                    "node_ids": [n.get("id", "") for n in nodes
                                 if node_chapter_map.get(n.get("id", ""), "") in section_ids],
                })
        for g in groups:
            gids = g["node_ids"]
            if not gids:
                continue
            sums = []
            for sid in student_ids:
                vals = [per_student_node[sid].get(nid) for nid in gids]
                vals = [v for v in vals if v is not None]
                if vals:
                    sums.append(sum(vals) / len(vals))
            chapter_mastery.append({
                "title": g["title"],
                "mastery_rate": float(round(sum(sums) / max(len(sums), 1), 1) if sums else 0),
                "total_nodes": len(gids),
            })

        return {
            "mastery_rate": mastery_rate,
            "correct_rate": correct_rate,
            "chapter_mastery": chapter_mastery,
            "class_rank": class_rank,
            "class_size": class_size,
            "my_mastery_rate": my_mastery_rate,
        }
    except Exception as e:
        print(f"[班级对照] 计算失败: {e}")
        traceback.print_exc()
        return {"mastery_rate": 0, "correct_rate": 0, "chapter_mastery": [],
                "class_rank": None, "class_size": 0, "my_mastery_rate": None}


@_ttl_cache(ttl=120)
def get_student_detail(course_id: int, student_id: int) -> dict:
    """
    【V17 重构】单个学生详情（雷达图+趋势图+薄弱点+错题列表）。

    直接与 get_student_dashboard_data 复用同一套 compute_node_mastery 计算，
    确保教师端看到的学生掌握率/章节/趋势/薄弱点 与 学生端仪表盘 100% 一致、真实。

    返回：
    {
        "student_info": {user_id, username, mastery_rate, total_submissions, correct_rate, wrong_total, study_days},
        "chapter_mastery": [{title, mastery_rate, total_nodes, mastered_nodes}],
        "weekly_trend": [{week, correct_rate, total}],
        "weak_points": [{node_id, label, mastery_rate, wrong_count, status, status_label}],
        "wrong_questions": [{question_id, stem, type, node_id, node_label, wrong_count, is_redo_correct, last_wrong_at}],
        "knowledge_points": [...],   # 与仪表盘完全一致的明细，前端可复用
        "data_sufficient": bool
    }
    """
    try:
        # 1. 复用学生端同一套计算（保证教师/学生数据同步、口径一致）
        data = get_student_dashboard_data(student_id, course_id)

        # 2. 取用户名
        username = f"学生{student_id}"
        try:
            from mysql_client import get_connection
            conn = get_connection()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT username FROM users WHERE id = %s", (student_id,))
                    rr = cur.fetchone()
                    if rr:
                        username = rr["username"]
            finally:
                conn.close()
        except Exception:
            pass

        stats = data.get("stats", {})
        student_info = {
            "user_id": student_id,
            "username": username,
            "mastery_rate": stats.get("mastery_rate", 0),
            "total_submissions": data.get("total_submissions", 0),
            "correct_rate": data.get("correct_rate", 0),
            "wrong_total": stats.get("wrong_total", 0),
            "study_days": stats.get("study_days", 0),
        }

        # 3. 章节掌握度（与仪表盘同一份 chapters，确保完全一致）
        chapter_mastery = [
            {
                "title": c["title"],
                "mastery_rate": c["mastery_rate"],
                "total_nodes": c.get("total_nodes", 0),
                "mastered_nodes": c.get("mastered_nodes", 0),
            }
            for c in data.get("chapters", [])
        ]

        weekly_trend = data.get("weekly_trend", [])

        # 4. 薄弱知识点：掌握率<60 或仍有错题（未学习的不算薄弱）
        weak_points = []
        for kp in data.get("knowledge_points", []):
            ms = kp.get("mastery")
            if ms is None:
                continue
            if ms < 60 or kp.get("wrong_count", 0) > 0:
                weak_points.append({
                    "node_id": kp["id"],
                    "label": kp["label"],
                    "mastery_rate": ms,
                    "wrong_count": kp.get("wrong_count", 0),
                    "status": kp.get("status"),
                    "status_label": kp.get("status_label"),
                })
        weak_points.sort(key=lambda w: w["mastery_rate"])

        # 5. 学生错题列表（教师端可直接查看高频错题）
        wrong_questions = data.get("wrong_questions", [])

        # 6. 班级对照（个体 vs 班级）—— 安全降级，失败不影响主流程
        try:
            class_comparison = _compute_class_comparison(course_id)
        except Exception as e:
            print(f"[学生详情] 班级对照计算异常(已降级): {e}")
            class_comparison = {"mastery_rate": 0, "correct_rate": 0, "chapter_mastery": []}

        return {
            "student_info": student_info,
            "chapter_mastery": chapter_mastery,
            "weekly_trend": weekly_trend,
            "weak_points": weak_points,
            "wrong_questions": wrong_questions,
            # 与仪表盘完全一致的明细，便于教师端复用渲染
            "knowledge_points": data.get("knowledge_points", []),
            # ── A档#44：个体 vs 班级 对照 ──
            "class_avg": {
                "mastery_rate": class_comparison.get("mastery_rate", 0),
                "correct_rate": class_comparison.get("correct_rate", 0),
            },
            "class_chapter_mastery": class_comparison.get("chapter_mastery", []),
            "data_sufficient": data.get("data_sufficient", False),
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学生详情] 获取失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取学生详情失败: {str(e)}")


def get_node_teaching_suggestion(course_id: int, node_id: str) -> dict:
    """
    【V4 新增】知识点维度 AI 教学建议（教师端底部面板）。

    复用 get_node_analytics() 生成 AI 建议，额外补充全班统计数据。

    返回：
    {
        "node_id": "...",
        "label": "...",
        "class_mastery_rate": 65.0,
        "question_correct_rate": 55.0,
        "mastered_count": 20,
        "total_students": 30,
        "key_issues": [...],
        "suggested_methods": [...],
        "suggested_materials": [...],
        "_fallback": false
    }
    """
    try:
        # 1. 统计数据
        all_kp_data = get_knowledge_mastery_class(course_id)
        kp_info = None
        for kp in all_kp_data.get("knowledge_points", []):
            if kp["node_id"] == node_id:
                kp_info = kp
                break

        if not kp_info:
            # 节点未知，退化为纯 AI 建议
            ai = get_node_analytics(course_id, node_id)
            return {
                "node_id": node_id,
                "label": node_id,
                "class_mastery_rate": 0,
                "question_correct_rate": 0,
                "mastered_count": 0,
                "total_students": all_kp_data.get("total_students", 0) or 0,
                "key_issues": ai.get("key_issues", []),
                "suggested_methods": ai.get("suggested_methods", []),
                "suggested_materials": ai.get("suggested_materials", []),
                "_fallback": ai.get("_fallback", False),
            }

        # 2. AI 教学建议
        evidence_issues = []
        evidence_methods = []
        evidence_materials = []
        mastery_rate = kp_info["mastery_rate"]
        correct_rate = kp_info["question_correct_rate"]
        question_count = kp_info["question_count"]
        if mastery_rate < 60:
            evidence_issues.append(
                f"全班确认掌握率为{mastery_rate}%（{kp_info['mastered_count']}/{kp_info['total_students']}人），低于60%预警线"
            )
            evidence_methods.append("先用概念检查题定位误区，再进行小步讲解与即时反馈")
        if question_count == 0:
            evidence_issues.append("暂无关联题目作答证据，当前不能判断实际答题表现")
            evidence_methods.append("先布置3—5题诊断性练习，收集基线数据后再调整教学")
        elif correct_rate < 60:
            evidence_issues.append(f"关联题目共作答{question_count}次，正确率{correct_rate}%，低于60%预警线")
            evidence_methods.append("选取高频错题进行错因分类讲评，并安排同构题复测")
        if mastery_rate >= 70 and question_count > 0 and correct_rate < 50:
            evidence_issues.append("自评掌握与实际作答差异较大，可能存在认知偏差")
            evidence_methods.append("开展无提示闭卷小测，帮助学生校准掌握判断")
        evidence_materials.extend(["典型错题及错因标签", "分层练习单", "3题出口测验"])

        ai_result = None
        ai_error = None
        _ck = (course_id, node_id)
        _cached = _node_suggestion_ai_cache.get(_ck)
        if _cached and time.time() - _cached[0] < 600:
            ai_result = _cached[1]
        else:
            try:
                def _ai_call():
                    return _call_analytics_ai(
                        course_id=course_id,
                        node_id=node_id,
                        marking_status=(
                            f"知识点：{kp_info['label']}\n"
                            f"全班掌握率：{kp_info['mastery_rate']}%（{kp_info['mastered_count']}"
                            f"/{kp_info['total_students']}人）\n"
                            f"关联题目：{kp_info['question_count']}道，正确率{kp_info['question_correct_rate']}%"
                        ),
                        query_type="teaching_suggestion",
                    )

                ai_result = _run_ai_with_timeout(_ai_call, timeout=15)
                if ai_result and not ai_result.get("_fallback"):
                    _node_suggestion_ai_cache[_ck] = (time.time(), ai_result)
            except Exception as e:
                ai_error = str(e)
                print(f"[学期概览] AI教学建议失败/超时: {e}")

        if ai_result and not ai_result.get("_fallback"):
            return {
                "node_id": node_id,
                "label": kp_info["label"],
                "class_mastery_rate": kp_info["mastery_rate"],
                "question_correct_rate": kp_info["question_correct_rate"],
                "mastered_count": kp_info["mastered_count"],
                "total_students": kp_info["total_students"],
                "key_issues": list(dict.fromkeys(evidence_issues + ai_result.get("key_issues", [])))[:5],
                "suggested_methods": list(dict.fromkeys(evidence_methods + ai_result.get("suggested_methods", [])))[:5],
                "suggested_materials": list(dict.fromkeys(evidence_materials + ai_result.get("suggested_materials", [])))[:5],
                "_fallback": False,
            }
        else:
            return {
                "node_id": node_id,
                "label": kp_info["label"],
                "class_mastery_rate": kp_info["mastery_rate"],
                "question_correct_rate": kp_info["question_correct_rate"],
                "mastered_count": kp_info["mastered_count"],
                "total_students": kp_info["total_students"],
                "key_issues": evidence_issues or ["当前指标未触发风险阈值，建议持续观察"],
                "suggested_methods": evidence_methods or ["保持常规教学，并用短测持续验证掌握情况"],
                "suggested_materials": evidence_materials,
                "_fallback": True,
                "ai_error": ai_error if ai_error else None,
            }
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 教学建议失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取教学建议失败: {str(e)}")


# ================================================================
# V8 新增：班级教学洞察（教学提示栏 + AI教学建议）
# ================================================================

def _teaching_insight_methodology() -> dict:
    """面向教师与评审公开的算法口径。"""
    return {
        "name": "双证据薄弱度模型 v2",
        "data_sources": ["学生掌握状态标记", "未订正错题及知识点标签"],
        "formula": "同时有两类证据时：错题得分×60% + 掌握状态得分×40%；仅有一类证据时使用该类得分",
        "wrong_score": "未订正错题0/1/2/3/4/≥5题，对应0/2/4/6/8/10分",
        "status_score": "已掌握/学习中/不熟悉，对应0/5/10分",
        "missing_rule": "无做题且无掌握标记记为未知，不参与薄弱均值，单独计入覆盖率",
        "thresholds": "薄弱分≥7严重，4.5—6.9中等，2—4.4轻微，<2正常；错题人数超过全班30%判为共性问题",
        "confidence_rule": "覆盖率≥70%且样本≥10为高；覆盖率≥40%且样本≥5为中；其余为低",
        "boundary": "结果用于教学预警和备课辅助，不替代考试评价或教师专业判断",
    }

def _infer_node_error_types(course_id: int, node_ids: list) -> dict:
    """
    错因推断（启发式，明确标注“推断”）。数据库无真实错因标注，故以下映射仅为启发式：
      - choice / true_false → 概念混淆
      - fill_blank         → 审题问题
      - short_answer       → 计算失误
      - 其余               → 综合
    若关联错题中“反复错（未订正且累计错题多）占比高”，前缀“反复错·”。
    返回 {node_id: 错因文本}
    """
    if not node_ids:
        return {}
    try:
        from mysql_client import get_connection
        conn = get_connection()
        cur = conn.cursor()
        fmt = ",".join(["%s"] * len(node_ids))
        cur.execute(f"""
            SELECT qkt.node_id AS node_id, q.type AS qtype,
                   SUM(wb.wrong_count) AS total_wrong,
                   SUM(CASE WHEN wb.is_redo_correct=0 THEN wb.wrong_count ELSE 0 END) AS redo_fail
            FROM wrong_book wb
            JOIN question_kp_tags qkt ON wb.question_id = qkt.question_id
            JOIN questions q ON q.id = wb.question_id
            WHERE wb.course_id=%s AND qkt.node_id IN ({fmt})
            GROUP BY qkt.node_id, q.type
        """, [course_id] + list(node_ids))
        rows = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        print(f"[错因推断] 查询失败: {e}")
        return {}
    TYPE_MAP = {
        "choice": "概念混淆", "true_false": "概念混淆",
        "fill_blank": "审题问题", "short_answer": "计算失误",
    }
    by_node = {}
    for r in rows:
        by_node.setdefault(r["node_id"], []).append(
            (TYPE_MAP.get(r["qtype"], "综合"), int(r["total_wrong"] or 0), int(r["redo_fail"] or 0))
        )
    result = {}
    for nid, items in by_node.items():
        total = sum(x[1] for x in items) or 1
        cat_w = {}
        for cat, w, rf in items:
            cat_w[cat] = cat_w.get(cat, 0) + w
        main_cat = max(cat_w, key=cat_w.get)
        repeat_w = sum(x[2] for x in items)
        prefix = "反复错·" if (repeat_w / total) >= 0.5 else ""
        result[nid] = f"{prefix}{main_cat}(推断)"
    return result


def _build_action_detail(
    label: str,
    error_type: str,
    avg: float,
    wrong_cnt: int,
    total_students: int,
    ratio: float,
    unfam: int,
    scope_tag: str,
    students: list,
    intensity: str,
    teach_duration: int,
    check_count: int,
    sample_size: int,
    coverage_rate: float,
) -> dict:
    """
    为教学行动生成可执行细节（规则生成，具体到讲解要点 / 典型错误 / 实施步骤 / 分层任务 / 检测方案 / 跟踪安排）。
    目的：让「行动详情」从一句概括变为可直接照做的教学方案。
    """
    # ── 1. 错因 → 讲解焦点、要点、典型错误 ──
    if "概念混淆" in error_type:
        focus = "概念辨析"
        key_points = [
            f"给出「{label}」的准确定义、适用场景与边界条件，用一句话概括核心特征；",
            "列出与之最易混淆的 2–3 个相近概念，用对比表逐项区分（定义 / 典型场景 / 常见误用）；",
            "结合一道典型错例，先让学生指出错在哪一步，再统一讲评；",
            "用「正例 + 反例」各一道，检验学生能否准确区分。",
        ]
        common_errors = [
            "把相近术语的定义张冠李戴；",
            "只记住结论，说不清适用条件；",
            "遇到变形题无法判断该用哪个概念。",
        ]
        practice_focus = "概念辨析题、正误判断与变式题"
    elif "审题问题" in error_type:
        focus = "审题训练"
        key_points = [
            f"示范读题：圈出题干中与「{label}」相关的限定词与关键条件；",
            "归纳该知识点的常见设问方式，给出「看到某条件就想到某方法」的判断口诀；",
            "要求学生先复述题目要求再作答，避免凭印象答题；",
            "配 2 道易错设问的变式题当堂练习。",
        ]
        common_errors = [
            "漏看或误读限定条件；",
            "把「不正确」看成「正确」；",
            "答题时答非所问、方向跑偏。",
        ]
        practice_focus = "审题训练题、条件限制型变式题"
    elif "计算失误" in error_type:
        focus = "过程规范"
        key_points = [
            f"拆解「{label}」相关计算的完整步骤，明确每一步的依据与中间结果；",
            "示范规范书写格式，强调单位换算与有效位处理；",
            "定位学生出错最集中的步骤，做针对性纠错；",
            "配 3 道同类型计算题限时完成。",
        ]
        common_errors = [
            "跳步导致中间结果出错；",
            "单位或编码换算错误；",
            "公式与题目条件不匹配仍强行套用。",
        ]
        practice_focus = "计算步骤题、数值换算题"
    else:
        focus = "综合讲解"
        key_points = [
            f"梳理「{label}」的知识框架，明确它在整个章节中的位置与前后联系；",
            "按「是什么—为什么—怎么用」三层递进讲解，每层配一个例子；",
            "对高频出错环节做重点拆解，讲清判断依据；",
            "设计 1–2 道综合应用题检验迁移能力。",
        ]
        common_errors = [
            "知识点孤立记忆，无法与前序知识串联；",
            "只会模仿例题，条件稍变就无从下手。",
        ]
        practice_focus = "综合应用题、跨知识点迁移题"

    # ── 2. 问题背景（说明为什么值得处理）──
    if scope_tag == "共性":
        background = (
            f"「{label}」是全班共性问题：{total_students} 人中有 {wrong_cnt} 人（{ratio}%）存在未订正错题，"
            f"平均薄弱分 {avg}/10，有效样本 {sample_size} 人（覆盖率 {coverage_rate}%）。"
            + (f"另有 {unfam} 人将该知识点标记为「未掌握」。" if unfam else "")
            + "该问题已超出个别学生范围，若不集中处理，会持续影响后续关联知识点的学习。"
        )
    else:
        names = "、".join(students[:5]) + ("等" if len(students) > 5 else "")
        background = (
            f"「{label}」属于个性问题，薄弱集中在个别学生：{names or '相关学生'}的薄弱分达 7 分以上"
            f"（全班平均 {avg}/10），需要单独干预。"
            f"班级层面该知识点错题人数 {wrong_cnt} 人（{ratio}%），尚未形成普遍性问题。"
        )

    # ── 3. 实施步骤（按教学强度差异化）──
    if intensity == "高强度":
        steps = [
            f"课前准备：梳理「{label}」的易错清单，准备 1 道典型错例与 2 道变式题；",
            f"课堂重讲（{teach_duration} 分钟）：按讲解要点逐条展开，边讲边提问确认理解；",
            "即时检测（5 分钟）：发放检测题，当堂完成并报答案，摸清残留问题；",
            "现场纠错（3 分钟）：针对检测中暴露的问题做二次点拨；",
            "课后巩固：布置专项练习，要求错题当天订正并写明错误原因。",
        ]
        layered_tasks = [
            "基础层（全员必做）：核心概念辨析 + 1 道标准题，确保掌握基本题型；",
            "提升层（选做）：2 道变式题，改变条件或设问方式，训练迁移能力；",
            "挑战层（学有余力）：1 道综合应用题，与前后知识点串联。",
        ]
    elif intensity == "中强度":
        steps = [
            f"课前准备：整理「{label}」的教学重点与典型错例；",
            f"小组回顾（{teach_duration} 分钟）：以中等难度例题为引，带领学生回顾关键步骤；",
            "分层练习（8 分钟）：按基础 / 提升两层布置，教师巡视做个别指导；",
            "集中讲评（4 分钟）：针对练习中的共性问题统一纠正；",
            "课后跟踪：下次课前用 5 分钟复测同类题。",
        ]
        layered_tasks = [
            "基础层（必做）：2 道标准题，巩固基本方法；",
            "提升层（选做）：1 道变式题，训练灵活应用。",
        ]
    else:
        steps = [
            f"课前准备：挑选 1–3 道针对「{label}」的基础练习题；",
            "任务推送：通过平台推送给相关学生，明确完成时限；",
            "自主完成：学生独立完成，允许查阅资料与讲义；",
            f"课前回顾（5 分钟）：下次课开始前用 {check_count} 道题快速回顾，确认掌握情况。",
        ]
        layered_tasks = [
            "基础层（必做）：1–3 道针对性基础练习；",
            "提升层（选做）：1 道稍有变化的题目。",
        ]

    # ── 4. 检测方案 ──
    diff_text = "难" if intensity == "高强度" else ("中" if intensity == "中强度" else "易")
    check_plan = (
        f"题量 {check_count} 题，以{practice_focus}为主，难度定位「{diff_text}」档；"
        "建议当堂完成、当堂反馈，重点关注原本出错的学生是否答对，并记录二次错误点。"
    )

    # ── 5. 验收标准（差异化，不再统一模板）──
    if intensity == "高强度":
        success_metric = (
            "复测正确率达到 70% 以上，且原本出错的学生中至少 2/3 能独立完成同类题；"
            "较本轮提升不低于 15 个百分点。"
        )
    elif intensity == "中强度":
        success_metric = (
            "复测正确率达到 70%，或较本轮提升不低于 10 个百分点；"
            "出错学生能说清解题依据。"
        )
    else:
        success_metric = (
            "相关学生能独立完成基础题，正确率不低于 80%；"
            "下轮检测中该知识点不再出现集中错误。"
        )

    follow_up = (
        f"1. 一周内安排复测（{check_count} 题同类型），与本轮数据对比；"
        "2. 复测仍不达标者，自动进入下一轮补救清单；"
        "3. 持续关注该知识点与后续关联知识点的联动表现。"
    )

    return {
        "focus": focus,
        "background": background,
        "key_points": key_points,
        "common_errors": common_errors,
        "steps": steps,
        "layered_tasks": layered_tasks,
        "check_plan": check_plan,
        "follow_up": follow_up,
        "success_metric": success_metric,
    }


def get_class_teaching_insights(course_id: int, scope: str = None) -> dict:
    """
    【V8 新增】班级教学洞察（教学提示栏 + AI教学建议）。

    数据来源：错题本 + 图谱标记状态（与薄弱TOP10同源）

    返回：
    {
        "teaching_tips": [
            {"type": "individual_weak", "content": "...", "severity": "high"},
            {"type": "common_problem", "content": "...", "severity": "medium"},
        ],
        "ai_teaching_advice": "...",
        "class_weak_level": "中等薄弱",
        "class_avg_weak_score": 5.6,
        "most_unmastered": "子网划分",
        "most_wrong": "IP分片",
        "_fallback": false,
    }
    """
    import statistics

    # 1. 获取数据（与薄弱TOP10同源）
    students = _query_enrolled_students(course_id)
    total_students = len(students)
    if total_students == 0:
        return {
            "teaching_tips": [], "ai_teaching_advice": "暂无学生数据",
            "class_weak_level": "正常", "class_avg_weak_score": 0,
            "most_unmastered": "", "most_wrong": "", "_fallback": False,
            "recommended_actions": [],
            "data_quality": {"evidence_students": 0, "total_students": 0,
                             "coverage_rate": 0, "confidence": "无数据",
                             "warning": "暂无学生，不能形成班级学情判断"},
            "methodology": _teaching_insight_methodology(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    progress = _query_study_progress_by_course(course_id)
    wrong_book = _query_wrong_book_by_course(course_id)
    student_username_map = {s["id"]: s["username"] for s in students}
    student_ids = [s["id"] for s in students]

    # 2. 从 Neo4j 获取节点（TTL 缓存）
    try:
        all_nodes = _cached_all_nodes(course_id)
    except Exception:
        all_nodes = []

    # 3. 计算每个知识点的班级统计
    node_scores = {}  # nid → {label, avg, score_by_student, wrong_stu, total_wrong}
    unfamiliar_count_per_node = {}

    for node in all_nodes:
        nid = node.get("id") or node.get("node_id", "")
        if not nid:
            continue

        score_by_student = {}
        total_wrong = 0
        wrong_stu_count = 0
        unfamiliar_count = 0

        for sid in student_ids:
            stu_wrong = wrong_book.get(sid, {}).get(nid, 0)
            stu_status = progress.get(sid, {}).get(nid)

            score = _calc_individual_weak_score(stu_wrong, stu_status)
            if score is not None:
                score_by_student[sid] = score

            if stu_wrong > 0:
                wrong_stu_count += 1
                total_wrong += stu_wrong

            if stu_status == "unfamiliar" or (stu_status is None and stu_wrong > 0):
                unfamiliar_count += 1

        scores = list(score_by_student.values())
        avg = statistics.mean(scores) if scores else 0
        coverage_rate = round(len(scores) / total_students * 100, 1) if total_students else 0

        node_scores[nid] = {
            "label": node.get("label", node.get("name", nid)),
            "avg_weak_score": round(avg, 1),
            "score_by_student": score_by_student,
            "sample_size": len(scores),
            "coverage_rate": coverage_rate,
            "wrong_stu_count": wrong_stu_count,
            "total_wrong": total_wrong,
        }
        unfamiliar_count_per_node[nid] = unfamiliar_count

    # 3b. 错因推断（启发式，明确标注“推断”）：依据关联错题的题型与订正情况
    node_error_types = _infer_node_error_types(course_id, list(node_scores.keys()))

    # 3c. 为每个知识点补充「共性/个性」标签与推断错因
    for nid, data in node_scores.items():
        data["scope_tag"] = "共性" if data["wrong_stu_count"] > total_students * 0.3 else "个性"
        data["error_type"] = node_error_types.get(nid, "综合(推断)")

    # 4. 生成教学提示
    tips = []

    # 4a. 个体薄弱分 ≥ 8.0 的提示
    for sid in student_ids:
        username = student_username_map.get(sid, f"学生{sid}")
        for nid, data in node_scores.items():
            individual_score = data["score_by_student"].get(sid)
            if individual_score is not None and individual_score >= 8.0:
                stu_wrong = wrong_book.get(sid, {}).get(nid, 0)
                stu_status = progress.get(sid, {}).get(nid)
                status_note = "，且该知识点被本人标记为「未掌握」" if stu_status == "unfamiliar" else ""
                wrong_note = f"累计错题 {stu_wrong} 道" if stu_wrong > 0 else "暂无未订正错题记录"
                tips.append({
                    "type": "individual_weak",
                    "node_id": nid,
                    "content": f"{username}在「{data['label']}」上存在严重薄弱，建议重点关注",
                    "student_name": username,
                    "knowledge_point": data["label"],
                    "severity": "high",
                    "phenomenon": (
                        f"{username}在该知识点的薄弱分为 {round(individual_score, 1)}/10（≥8 判定为严重薄弱），"
                        f"{wrong_note}{status_note}。"
                    ),
                    "reason": (
                        f"推断错因：{data['error_type']}。该生个人薄弱分（{round(individual_score, 1)}）"
                        f"明显高于全班平均水平（{data['avg_weak_score']}），说明缺口集中在个体而非普遍现象，"
                        f"通常与个人学习进度滞后、前置知识不牢或练习不足有关。"
                    ),
                    "suggestion": (
                        "建议课后单独辅导：先定位概念理解偏差并厘清定义，再配 3–5 道同类型变式题当堂巩固，"
                        "并在下一轮检测中复查该知识点的掌握变化。"
                    ),
                    "weak_score": round(individual_score, 1),
                    "wrong_count": stu_wrong,
                    "error_type": data["error_type"],
                    "class_avg_weak_score": data["avg_weak_score"],
                })

    # 4b. 共性问题提示（错题人数 > 30%）
    for nid, data in node_scores.items():
        if data["wrong_stu_count"] > total_students * 0.3:
            cnt = data["wrong_stu_count"]
            ratio = round(cnt / total_students * 100, 1) if total_students else 0
            unfam = unfamiliar_count_per_node.get(nid, 0)
            unfam_note = f"；另有 {unfam} 人将该知识点标记为「未掌握」" if unfam else ""
            tips.append({
                "type": "common_problem",
                "node_id": nid,
                "content": f"「{data['label']}」为共性问题（错题人数{cnt}人>30%），建议课堂集中讲解",
                "knowledge_point": data["label"],
                "severity": "medium",
                "phenomenon": (
                    f"全班 {total_students} 人中有 {cnt} 人（{ratio}%）在该知识点存在未订正错题，"
                    f"累计错题 {data['total_wrong']} 次{unfam_note}。"
                ),
                "reason": (
                    f"推断错因：{data['error_type']}。错题人数已超过全班 30%（{cnt} 人），"
                    f"说明该问题并非个别学生的偶发失误，多与课堂讲解深度不足、概念辨析不到位"
                    f"或配套练习量不够有关；知识点平均薄弱分 {data['avg_weak_score']}/10。"
                ),
                "suggestion": (
                    "建议课堂安排 15–20 分钟集中重讲：先辨析核心概念与易混点，再结合典型错例演示，"
                    "随后进行随堂检测，并布置专项练习作为课后巩固。"
                ),
                "wrong_stu_count": cnt,
                "wrong_ratio": ratio,
                "total_wrong": data["total_wrong"],
                "unfamiliar_count": unfam,
                "error_type": data["error_type"],
                "avg_weak_score": data["avg_weak_score"],
            })

    # 按严重程度排序：high > medium > low
    severity_order = {"high": 0, "medium": 1, "low": 2}
    tips.sort(key=lambda t: severity_order.get(t["severity"], 3))
    # 共性问题与个性问题各自截断后再合并，保证两类都有代表
    # （共性问题可能远多于 8 条，若统一截断会把个性问题全部挤掉）
    common_tips = [t for t in tips if t.get("type") == "common_problem"][:6]
    indiv_tips = [t for t in tips if t.get("type") != "common_problem"]

    # 个性问题必须来自真实个人证据。若严格 8 分阈值不足 4 条，则从每名学生的
    # 错题数、未掌握标记和相对班级差异中补齐代表项；同一学生同一知识点不重复。
    existing_pairs = {(t.get("student_name"), t.get("node_id")) for t in indiv_tips}
    fallback_candidates = []
    for sid in student_ids:
        username = student_username_map.get(sid, f"学生{sid}")
        for nid, data in node_scores.items():
            score = data["score_by_student"].get(sid)
            if score is None:
                continue
            stu_wrong = wrong_book.get(sid, {}).get(nid, 0)
            stu_status = progress.get(sid, {}).get(nid)
            relative_gap = round(score - data["avg_weak_score"], 1)
            has_personal_evidence = stu_wrong > 0 or stu_status == "unfamiliar"
            is_personally_distinct = score >= 7 and (relative_gap >= 0.8 or stu_wrong >= 2 or stu_status == "unfamiliar")
            if not has_personal_evidence or not is_personally_distinct or (username, nid) in existing_pairs:
                continue
            fallback_candidates.append((score, relative_gap, stu_wrong, sid, nid, data, stu_status))
    fallback_candidates.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3], x[4]))
    used_students = {t.get("student_name") for t in indiv_tips}
    for score, relative_gap, stu_wrong, sid, nid, data, stu_status in fallback_candidates:
        if len(indiv_tips) >= 4:
            break
        username = student_username_map.get(sid, f"学生{sid}")
        if username in used_students and any(t.get("student_name") != username for t in indiv_tips):
            continue
        status_note = "，本人已标记为未掌握" if stu_status == "unfamiliar" else ""
        indiv_tips.append({
            "type": "individual_weak", "node_id": nid,
            "content": f"{username}在「{data['label']}」上的个人薄弱程度高于班级平均，建议精准干预",
            "student_name": username, "knowledge_point": data["label"], "severity": "high" if score >= 8 else "medium",
            "phenomenon": f"个人薄弱分 {round(score,1)}/10，比全班平均高 {max(relative_gap,0):.1f} 分；累计错题 {stu_wrong} 道{status_note}。",
            "reason": f"推断错因：{data['error_type']}。该判断由个人错题、掌握标记及与班级平均的差异共同形成。",
            "suggestion": "建议安排小组或一对一干预：先核对概念理解，再完成同类题与变式题，并在一周内复测。",
            "weak_score": round(score,1), "wrong_count": stu_wrong, "error_type": data["error_type"],
            "class_avg_weak_score": data["avg_weak_score"], "relative_gap": relative_gap,
        })
        existing_pairs.add((username, nid)); used_students.add(username)
    indiv_tips = indiv_tips[:4]
    tips = common_tips + indiv_tips

    # 5. 找最未掌握和错题最多的知识点
    most_unmastered = ""
    max_unfamiliar = 0
    for nid, cnt in unfamiliar_count_per_node.items():
        if cnt > max_unfamiliar:
            max_unfamiliar = cnt
            most_unmastered = node_scores[nid]["label"]

    most_wrong = ""
    max_wrong_total = 0
    for nid, data in node_scores.items():
        if data["total_wrong"] > max_wrong_total:
            max_wrong_total = data["total_wrong"]
            most_wrong = data["label"]

    # 班级整体薄弱度
    all_avgs = [
        data["avg_weak_score"] for data in node_scores.values()
        if data["sample_size"] > 0
    ]
    class_avg = round(statistics.mean(all_avgs) if all_avgs else 0, 1)
    class_level = _get_weak_level(class_avg)

    # 数据质量：只要有掌握标记或未订正错题，就视为存在可分析证据。
    evidence_student_ids = {
        sid for sid in student_ids
        if progress.get(sid) or wrong_book.get(sid)
    }
    evidence_count = len(evidence_student_ids)
    coverage_rate = round(evidence_count / total_students * 100, 1) if total_students else 0
    confidence = "高" if coverage_rate >= 70 and evidence_count >= 10 else (
        "中" if coverage_rate >= 40 and evidence_count >= 5 else "低"
    )
    quality_warning = "" if confidence == "高" else (
        f"当前仅{evidence_count}/{total_students}名学生产生有效证据，结论仅供阶段性参考"
    )

    # 规则引擎先产出可审计、可执行、可验收的行动；AI仅负责补充语言化建议。
    recommended_actions = []
    ranked_nodes = sorted(
        ((nid, item) for nid, item in node_scores.items() if item["sample_size"] > 0),
        key=lambda kv: (-kv[1]["avg_weak_score"], -kv[1]["wrong_stu_count"]),
    )

    # 共性/个性分组：错题人数 > 全班 30% 判为共性，否则个性
    common_nodes = [kv for kv in ranked_nodes if kv[1]["wrong_stu_count"] > total_students * 0.3]
    individual_nodes = [kv for kv in ranked_nodes if kv[1]["wrong_stu_count"] <= total_students * 0.3]
    # 若非共性节点不足，则允许从共性知识点中抽取“个人显著更薄弱”的真实个体行动。
    # 这表示同一知识点既需要全班讲解，也需要对个别学生追加干预。
    individual_node_ids = {nid for nid, _ in individual_nodes}
    for tip in indiv_tips:
        nid = tip.get("node_id")
        if nid in node_scores and nid not in individual_node_ids:
            individual_nodes.append((nid, node_scores[nid])); individual_node_ids.add(nid)

    # 个性节点优先选「存在严重薄弱个体(薄弱分≥7)」的，确保个性行动有明确对象
    def _has_severe_individual(kv):
        return any(s >= 7 for s in kv[1]["score_by_student"].values())

    individual_nodes.sort(key=lambda kv: (
        -1 if _has_severe_individual(kv) else 0,
        -kv[1]["avg_weak_score"],
        -kv[1]["wrong_stu_count"],
    ))

    # 组装行动：共性优先（最多 2 条），个性补充（最多 2 条），确保两类都覆盖
    selected = [(nid, data, True) for nid, data in common_nodes[:2]]
    selected_common_ids = {nid for nid, _data, _scope in selected}
    preferred_individual = [kv for kv in individual_nodes if kv[0] not in selected_common_ids]
    if len(preferred_individual) < 2:
        preferred_individual += [kv for kv in individual_nodes if kv[0] in selected_common_ids]
    selected += [(nid, data, False) for nid, data in preferred_individual[:2]]

    for index, (nid, data, common_problem) in enumerate(selected):
        avg = data["avg_weak_score"]
        # 教学强度差异化（依据薄弱分值 + 未掌握人数）
        if avg >= 7 or (common_problem and data["wrong_stu_count"] >= max(3, int(total_students * 0.3))):
            intensity = "高强度"
            teach_duration = 15
            case_difficulty = "难"
            check_count = 5
            action = "安排10—15分钟集中重讲，使用一道典型难题示范，再进行5题即时检测"
        elif avg >= 4.5:
            intensity = "中强度"
            teach_duration = 10
            case_difficulty = "中"
            check_count = 3
            action = "建立重点学生小组，用中等难度例题回顾，布置分层补救练习并在下一课前复测"
        else:
            intensity = "基础"
            teach_duration = 5
            case_difficulty = "易"
            check_count = 1
            action = "推送1—3题针对性练习（易），并在下次课前进行5分钟回顾"
        scope_tag = "共性" if common_problem else "个性"
        student_list = []
        if scope_tag == "个性":
            student_list = [
                student_username_map[sid]
                for sid in student_ids
                if data["score_by_student"].get(sid) is not None and data["score_by_student"][sid] >= 7
            ][:20]
        ratio = round(data["wrong_stu_count"] / total_students * 100, 1) if total_students else 0
        unfam = unfamiliar_count_per_node.get(nid, 0)
        # 生成可执行细节（讲解要点 / 典型错误 / 实施步骤 / 分层任务 / 检测方案 / 跟踪安排）
        detail = _build_action_detail(
            label=data["label"],
            error_type=data.get("error_type", "综合(推断)"),
            avg=avg,
            wrong_cnt=data["wrong_stu_count"],
            total_students=total_students,
            ratio=ratio,
            unfam=unfam,
            scope_tag=scope_tag,
            students=student_list,
            intensity=intensity,
            teach_duration=teach_duration,
            check_count=check_count,
            sample_size=data["sample_size"],
            coverage_rate=data["coverage_rate"],
        )
        recommended_actions.append({
            "priority": index + 1,
            "knowledge_point": data["label"],
            "node_id": nid,
            "evidence": (
                f"薄弱分 {avg:.1f}/10；{data['wrong_stu_count']}/{total_students} 人（{ratio}%）存在未订正错题；"
                f"有效样本 {data['sample_size']} 人（覆盖率 {data['coverage_rate']}%）"
                + (f"；{unfam} 人标记为未掌握" if unfam else "")
            ),
            "action": action,
            "success_metric": detail["success_metric"],
            "confidence": "高" if data["coverage_rate"] >= 70 and data["sample_size"] >= 10 else (
                "中" if data["coverage_rate"] >= 40 and data["sample_size"] >= 5 else "低"
            ),
            "intensity": intensity,
            "teach_duration": teach_duration,
            "case_difficulty": case_difficulty,
            "check_question_count": check_count,
            "scope_tag": scope_tag,
            "error_type": data.get("error_type", "综合(推断)"),
            "student_list": student_list,
            # ── 详细方案（供行动详情弹窗展示）──
            "focus": detail["focus"],
            "background": detail["background"],
            "key_points": detail["key_points"],
            "common_errors": detail["common_errors"],
            "steps": detail["steps"],
            "layered_tasks": detail["layered_tasks"],
            "check_plan": detail["check_plan"],
            "follow_up": detail["follow_up"],
        })

    # 6. V16: 纯算法教学决策建议（不使用 AI 生成）
    algorithm_advice_parts = []
    priority_nodes = recommended_actions[:4]

    # ① 学情诊断
    diag = (
        f"【一、学情诊断】全班 {total_students} 人，其中 {evidence_count} 人产生有效证据"
        f"（覆盖率 {coverage_rate}%，数据可信度「{confidence}」）。"
        f"当前优先呈现 {len(common_tips)} 个班级共性问题（错题人数超过全班 30%）"
    )
    if common_nodes:
        _, top_cd = common_nodes[0]
        c_ratio = round(top_cd["wrong_stu_count"] / total_students * 100, 1) if total_students else 0
        diag += f"，其中最突出的是「{top_cd['label']}」（{top_cd['wrong_stu_count']} 人，占 {c_ratio}%）"
    diag += (
        f"；另识别出 {len(indiv_tips)} 项有明确个人证据的学生个性问题，需单独干预。"
        f"全班平均薄弱分 {class_avg}/10，整体处于「{class_level[0]}」水平。"
    )
    algorithm_advice_parts.append(diag)

    # ② 本轮优先教学重点（逐条带依据）
    if priority_nodes:
        lines = []
        for a in priority_nodes:
            lines.append(
                f"　　{a['priority']}. 「{a['knowledge_point']}」（{a['scope_tag']}）——"
                f"教学强度「{a['intensity']}」，建议投入 {a['teach_duration']} 分钟，"
                f"检测 {a['check_question_count']} 题，推断错因：{a['error_type']}。"
            )
        algorithm_advice_parts.append("【二、本轮优先教学重点】\n" + "\n".join(lines))

    # ③ 课堂实施建议（按 45 分钟课堂拆环节）
    if priority_nodes:
        a0 = priority_nodes[0]
        focus_text = a0.get("focus") or "重点讲解"
        algorithm_advice_parts.append(
            f"【三、课堂实施建议（以 45 分钟课堂为例）】"
            f"1. 导入（3–5 分钟）：用一道典型错例引入「{a0['knowledge_point']}」，先暴露认知冲突；"
            f"2. 重点讲解（{a0['teach_duration']} 分钟）：围绕「{focus_text}」展开，逐条落实讲解要点，边讲边提问确认理解；"
            f"3. 分层练习（10–12 分钟）：基础题全员必做，提升题选做，教师巡视做个别指导；"
            f"4. 随堂检测（5–8 分钟）：{a0['check_question_count']} 题即时检测，当堂反馈结果；"
            f"5. 小结与布置（3 分钟）：归纳易错点，明确课后巩固任务。"
        )

    # ④ 分层教学安排
    common_action = next((a for a in recommended_actions if a["scope_tag"] == "共性"), None)
    indiv_action = next((a for a in recommended_actions if a["scope_tag"] == "个性"), None)
    layered = "【四、分层教学安排】"
    if common_action:
        layered += (
            f"\n　　· 面向全班：围绕「{common_action['knowledge_point']}」统一讲解与检测，"
            f"基础薄弱学生完成基础层任务，基础较好学生完成提升层与挑战层任务。"
        )
    if indiv_action and indiv_action.get("student_list"):
        names = "、".join(indiv_action["student_list"][:5])
        layered += (
            f"\n　　· 面向个体：{names}（共 {len(indiv_action['student_list'])} 人）"
            f"在「{indiv_action['knowledge_point']}」上需单独辅导，建议课后一对一或小组形式，"
            "先定位概念偏差，再配变式练习，并于一周内复测。"
        )
    if not common_action and not indiv_action:
        layered += "暂无需要分层处理的重点，按常规教学节奏推进即可。"
    algorithm_advice_parts.append(layered)

    # ⑤ 典型易错点提示（汇总错因分布与对策）
    err_counter = {}
    for _nid, _data in node_scores.items():
        if _data["sample_size"] <= 0:
            continue
        _et = _data.get("error_type", "综合(推断)")
        err_counter[_et] = err_counter.get(_et, 0) + _data["wrong_stu_count"]
    positive_errs = [(k, v) for k, v in err_counter.items() if v > 0]
    if positive_errs:
        top_errs = sorted(positive_errs, key=lambda kv: -kv[1])[:3]
        err_text = "；".join(f"{k}（涉及 {v} 人次错题）" for k, v in top_errs)
        hint_map = {
            "概念混淆": "多用对比表与正反例区分易混概念",
            "审题问题": "增加审题示范与条件限制型变式题",
            "计算失误": "强调解题步骤规范与中间结果检查",
        }
        hint_list = []
        for k, _ in top_errs:
            for key, val in hint_map.items():
                if key in k:
                    hint_list.append(val)
                    break
        tail = ("对策：" + "；".join(dict.fromkeys(hint_list)) + "。") if hint_list else ""
        algorithm_advice_parts.append(f"【五、典型易错点提示】错因分布：{err_text}。{tail}")

    # ⑥ 下一步教学计划 + ⑦ 效果跟踪
    if priority_nodes:
        a0 = priority_nodes[0]
        plan_text = f"「{a0['knowledge_point']}」——{a0['action']}"
        if a0.get("layered_tasks"):
            plan_text += "。分层任务：" + "；".join(a0["layered_tasks"][:2])
        algorithm_advice_parts.append(f"【六、下一步教学计划】{plan_text}")
        algorithm_advice_parts.append(f"【七、效果跟踪】{a0['follow_up']}")

    # ⑧ 备课资源提示
    if most_wrong and most_unmastered:
        algorithm_advice_parts.append(
            f"【八、备课资源提示】错题最集中的是「{most_wrong}」，未掌握人数最多的是「{most_unmastered}」，"
            "建议优先准备这两部分的讲解课件、典型例题与分层练习材料。"
        )
    elif most_wrong:
        algorithm_advice_parts.append(
            f"【八、备课资源提示】错题集中在「{most_wrong}」，建议优先准备该知识点的讲解课件与典型例题。"
        )
    elif most_unmastered:
        algorithm_advice_parts.append(
            f"【八、备课资源提示】未掌握人数最多的是「{most_unmastered}」，建议优先准备分层练习材料。"
        )

    # ⑨ 整体评价
    if class_level[0] in ("严重薄弱", "中等薄弱"):
        algorithm_advice_parts.append(
            f"【九、整体评价】全班薄弱度{class_level[0]}（平均薄弱分 {class_avg}/10），"
            "建议系统性回顾薄弱章节的知识框架，先补前置知识再推进新内容。"
        )
    else:
        algorithm_advice_parts.append(
            f"【九、整体评价】全班薄弱度{class_level[0]}（平均薄弱分 {class_avg}/10），整体掌握良好，"
            "可按既定计划推进，同时持续关注个体薄弱学生的跟进情况。"
        )

    teaching_advice = "\n\n".join(algorithm_advice_parts)

    # 7. 可视化与下钻数据（供前端图表 / 导出报告）
    weak_distribution = []
    for nid, data in node_scores.items():
        if data["sample_size"] <= 0:
            continue
        weak_distribution.append({
            "label": data["label"],
            "node_id": nid,
            "avg_weak_score": data["avg_weak_score"],
            "sample_size": data["sample_size"],
            "coverage_rate": data["coverage_rate"],
            "wrong_stu_count": data["wrong_stu_count"],
            "wrong_ratio": round(data["wrong_stu_count"] / total_students * 100, 1) if total_students else 0,
            "error_type": data.get("error_type", "综合(推断)"),
            "scope_tag": data.get("scope_tag", "个性"),
        })
    weak_distribution.sort(key=lambda x: -x["avg_weak_score"])

    status_counter = {"mastered": 0, "learning": 0, "unfamiliar": 0}
    for sid in student_ids:
        for nid, st in (progress.get(sid) or {}).items():
            if st in status_counter:
                status_counter[st] += 1
    mastery_status_distribution = status_counter

    wrong_concentration = []
    for nid, data in node_scores.items():
        if data["total_wrong"] > 0:
            wrong_concentration.append({
                "label": data["label"],
                "total_wrong": data["total_wrong"],
                "wrong_stu_count": data["wrong_stu_count"],
                "error_type": data.get("error_type", "综合(推断)"),
            })
    wrong_concentration.sort(key=lambda x: -x["total_wrong"])
    wrong_concentration = wrong_concentration[:5]

    result = {
        "teaching_tips": tips,
        "teaching_advice": teaching_advice,           # V16: 纯算法教学建议（替代原AI生成）
        "class_weak_level": class_level[0],
        "class_avg_weak_score": class_avg,
        "most_unmastered": most_unmastered,
        "most_wrong": most_wrong,
        "recommended_actions": recommended_actions,   # 本轮优先 + 下一步 + 备课说明
        "weak_distribution": weak_distribution,         # 薄弱知识点分布（柱状图/排行表）
        "mastery_status_distribution": mastery_status_distribution,  # 掌握状态饼图
        "wrong_concentration": wrong_concentration,     # 错题集中度 Top5
        "data_quality": {
            "evidence_students": evidence_count,
            "total_students": total_students,
            "coverage_rate": coverage_rate,
            "warning": quality_warning,
        },
        "_debug": {                                   # V16: 调试字段，正式版隐藏
            "confidence": confidence,
            "node_scores": {k: {"avg": v["avg_weak_score"], "sample": v["sample_size"]} for k, v in list(node_scores.items())[:20]},
        },
        "methodology": _teaching_insight_methodology(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    result["lesson_plan"] = _compose_detailed_lesson_plan(result)
    return result


def answer_teacher_analytics_question(course_id: int, question: str) -> dict:
    """回答教师关于当前班级学情的问题，所有数字均来自实时统计结果。"""
    question = (question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="请输入要查询的学情问题")
    if len(question) > 300:
        raise HTTPException(status_code=400, detail="问题不能超过300个字符")

    overview = get_class_overview(course_id)
    knowledge = get_knowledge_mastery_class(course_id)
    weak = get_weak_points_top10(course_id)
    points = knowledge.get("knowledge_points", [])

    def normalize(value: str) -> str:
        return "".join(str(value).lower().split())

    normalized_question = normalize(question)
    matched = [item for item in points if normalize(item.get("label", "")) in normalized_question]
    matched_node = max(matched, key=lambda item: len(normalize(item.get("label", ""))), default=None)
    evidence = []

    if matched_node:
        label = matched_node["label"]
        rate = matched_node.get("mastery_rate", 0)
        mastered = matched_node.get("mastered_count", 0)
        total = matched_node.get("total_students", 0)
        correct_rate = matched_node.get("question_correct_rate", 0)
        question_count = matched_node.get("question_count", 0)
        level = "掌握良好" if rate >= 80 else ("基本掌握" if rate >= 60 else "掌握不足")
        action = (
            "建议保持当前教学节奏，并安排一道迁移应用题验证深层理解"
            if rate >= 80 else
            "建议用典型例题进行5—10分钟回顾，再安排分层练习并在下次课前复测"
            if rate >= 60 else
            "建议优先重新讲解核心概念和常见错因，随后安排3—5道递进练习进行即时检测"
        )
        fallback_answer = (
            f"根据当前班级数据，学生对「{label}」的确认掌握率为{rate}%（{mastered}/{total}人），"
            f"整体属于{level}。关联{question_count}道题的正确率为{correct_rate}%。{action}。"
        )
        evidence = [
            f"确认掌握率 {rate}%（{mastered}/{total}人）",
            f"关联题目 {question_count} 道，正确率 {correct_rate}%",
        ]
    else:
        weak_points = weak.get("weak_points", [])[:3]
        weak_text = "、".join(
            f"{item.get('label')}（薄弱分{item.get('avg_weak_score', 0)}）"
            for item in weak_points
        ) or "暂无明确薄弱知识点"
        avg_rate = overview.get("avg_mastery_rate", 0)
        coverage = overview.get("data_coverage_rate", 0)
        fallback_answer = (
            f"根据当前{overview.get('total_students', 0)}名学生的数据，班级平均确认掌握率为{avg_rate}%，"
            f"证据覆盖率为{coverage}%。当前优先关注：{weak_text}。"
            "建议您先处理排名最靠前的共性薄弱点，采用“重讲典型错因—分层练习—即时检测”的闭环。"
        )
        evidence = [
            f"班级平均确认掌握率 {avg_rate}%",
            f"数据证据覆盖率 {coverage}%",
            f"累计作答 {overview.get('total_submissions', 0)} 次",
        ]

    answer = fallback_answer
    ai_fallback = True
    try:
        from qwen_client import _call_qwen
        import json

        fact_payload = {
            "question": question,
            "overview": overview,
            "matched_knowledge_point": matched_node,
            "weak_points_top3": weak.get("weak_points", [])[:3],
            "deterministic_answer": fallback_answer,
        }
        prompt = (
            "你是教师学情分析助手。只能依据下方JSON事实回答，不得补充不存在的学生、分数或原因。"
            "先直接回答问题，再用‘建议您’给出一项可执行教学动作；若证据覆盖不足必须说明。"
            "使用中文，控制在180字以内。\n" + json.dumps(fact_payload, ensure_ascii=False, default=str)
        )
        generated = _call_qwen(
            messages=[{"role": "user", "content": prompt}],
            timeout=20,
            temperature=0.2,
        ).strip()
        if generated:
            answer = generated
            ai_fallback = False
    except Exception as exc:
        print(f"[AI学情问答] 模型不可用，使用数据规则回答: {exc}")

    labels = [item.get("label", "") for item in points[:3] if item.get("label")]
    suggested_questions = ["目前班级整体掌握情况如何？", "哪些知识点需要优先重讲？"]
    if labels:
        suggested_questions.insert(0, f"目前学生对{labels[0]}的掌握程度如何？")

    return {
        "question": question,
        "answer": answer,
        "evidence": evidence,
        "matched_node_id": matched_node.get("node_id") if matched_node else None,
        "matched_node_label": matched_node.get("label") if matched_node else None,
        "data_coverage_rate": overview.get("data_coverage_rate", 0),
        "_fallback": ai_fallback,
        "suggested_questions": suggested_questions,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ================================================================
# 教学干预台账（V17 新增）
# ================================================================
def _ensure_teaching_log_columns():
    """为 teaching_log 补齐 action_type / retest_score / result 列（幂等）。"""
    try:
        from mysql_client import get_connection
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SHOW COLUMNS FROM teaching_log")
        cols = {r["Field"] for r in cur.fetchall()}
        for col, ddl in [
            ("action_type", "VARCHAR(20) NOT NULL DEFAULT '重讲'"),
            ("retest_score", "FLOAT NULL"),
            ("result", "VARCHAR(20) NULL"),
        ]:
            if col not in cols:
                cur.execute(f"ALTER TABLE teaching_log ADD COLUMN {col} {ddl}")
        conn.commit()
        cur.close(); conn.close()
    except Exception as e:
        print(f"[教学台账] 扩列失败: {e}")


def get_teaching_ledger(course_id: int) -> dict:
    """读取本课程教学干预台账，并对未达标项自动生成二次教学建议。"""
    _ensure_teaching_log_columns()
    from mysql_client import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT tl.id, tl.teacher_id, tl.course_id, tl.node_id, tl.chapter_id, tl.section_id,
                   tl.notes, tl.action_type, tl.retest_score, tl.result, tl.taught_at,
                   u.username AS teacher_name
            FROM teaching_log tl
            LEFT JOIN users u ON tl.teacher_id = u.id
            WHERE tl.course_id=%s ORDER BY tl.taught_at DESC
        """, (course_id,))
        logs = cur.fetchall()
        cur.close()
    finally:
        conn.close()
    secondary = []
    for lg in logs:
        res = lg.get("result")
        rs = lg.get("retest_score")
        if res == "未达标" or (rs is not None and rs < 60):
            secondary.append({
                "node_id": lg.get("node_id"),
                "knowledge_point": lg.get("node_id"),
                "reason": f"「{lg.get('node_id')}」记录结果为{res or ('复测分'+str(rs))}，未达预期",
                "suggestion": "建议进行二次重讲，降低例题难度并增加1对1辅导，2周后再复测",
            })
    return {"logs": logs, "secondary_suggestions": secondary}


def add_teaching_ledger_entry(teacher_id: int, course_id: int, node_id: str,
                              action_type: str = "重讲", retest_score=None,
                              result: str = None, notes: str = "",
                              chapter_id=None, section_id=None) -> int:
    """新增一条教学干预记录。"""
    _ensure_teaching_log_columns()
    from mysql_client import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO teaching_log
              (teacher_id, course_id, chapter_id, section_id, node_id, notes, action_type, retest_score, result)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (teacher_id, course_id, chapter_id, section_id, node_id, notes, action_type, retest_score, result))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()



def _compose_detailed_lesson_plan(insights: dict) -> dict:
    """把真实学情和优先行动整理成页面、Word、PPT共用的详细教案结构。"""
    actions = [a for a in (insights.get("recommended_actions") or []) if isinstance(a, dict)]
    topics = [str(a.get("knowledge_point") or "").strip() for a in actions]
    topics = [x for x in topics if x]
    topic_text = "、".join(topics) or "班级薄弱知识点专题复习"
    tips = [t for t in (insights.get("teaching_tips") or []) if isinstance(t, dict)]
    common_tips = [t for t in tips if t.get("type") == "common_problem"]
    individual_tips = [t for t in tips if t.get("type") != "common_problem"]
    common_summary = [
        {"knowledge_point": t.get("knowledge_point"), "evidence": t.get("phenomenon") or t.get("content"), "suggestion": t.get("suggestion")}
        for t in common_tips[:6]
    ]
    individual_summary = [
        {"student_name": t.get("student_name"), "knowledge_point": t.get("knowledge_point"), "evidence": t.get("phenomenon") or t.get("content"), "suggestion": t.get("suggestion")}
        for t in individual_tips[:6]
    ]

    def _items(prefix):
        result = []
        for action in actions:
            label = str(action.get("knowledge_point") or "").strip()
            for item in action.get("layered_tasks") or []:
                item = str(item).strip()
                if item.startswith(prefix):
                    task = item.split("：", 1)[-1].split(":", 1)[-1].strip()
                    result.append(f"{label}：{task}" if label else task)
        return list(dict.fromkeys(result))

    focus_minutes = [max(6, min(int(a.get("teach_duration") or 8), 12)) for a in actions]
    flow = [
        {
            "phase": "情境导入",
            "minutes": 3,
            "teacher_activity": f"呈现近期在“{topics[0] if topics else '重点知识'}”中的典型错误，说明本课任务与达成标准。",
            "student_activity": "观察错误样例，判断问题所在并说出初步理由。",
            "assessment": "用口头提问记录学生的第一反应。",
        },
        {
            "phase": "学情诊断",
            "minutes": 5,
            "teacher_activity": "呈现班级共性与学生个性问题数据，使用一道诊断题确认真实卡点。",
            "student_activity": "独立作答并标记不确定的概念或步骤。",
            "assessment": "按正确、部分正确、需支持三类快速分组。",
        },
    ]
    for action, minutes in zip(actions, focus_minutes):
        flow.append({
            "phase": f"重点突破：{action.get('knowledge_point') or '薄弱知识点'}",
            "minutes": minutes,
            "teacher_activity": action.get("action") or "结合典型错误讲解核心方法并示范规范步骤。",
            "student_activity": "先解释错误原因，再复述方法并完成一道同类练习和一道变式题。",
            "assessment": action.get("check_plan") or action.get("success_metric") or "即时作答并说明依据。",
        })
    flow.extend([
        {
            "phase": "分层练习",
            "minutes": 8,
            "teacher_activity": "提供基础、提升、挑战三层任务，按诊断结果巡视并进行个别指导。",
            "student_activity": "完成对应层级任务，达标后尝试上一层任务。",
            "assessment": "统计各层正确率、完成度和主要错因。",
        },
        {
            "phase": "课堂检测",
            "minutes": 5,
            "teacher_activity": "组织独立限时检测，对照验收标准即时反馈。",
            "student_activity": "独立完成检测，订正错误并注明错误原因。",
            "assessment": "记录知识点达标率，形成下次复测名单。",
        },
        {
            "phase": "总结与作业",
            "minutes": 4,
            "teacher_activity": "回扣方法、易错点和复测安排，布置差异化作业。",
            "student_activity": "用自己的话总结方法并领取对应层级作业。",
            "assessment": "提交一句话方法总结和一个待解决问题。",
        },
    ])

    def _unique(values):
        return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip() and str(value).strip() != "None"))

    success = _unique(a.get("success_metric") for a in actions if a.get("success_metric"))
    key_points = _unique(f"{a.get('knowledge_point')}：{a.get('focus') or a.get('action')}" for a in actions)
    difficulties = []
    for action in actions:
        difficulties.extend(str(x) for x in (action.get("common_errors") or [])[:2])

    difficulties = _unique(difficulties)
    assessment = _unique(
        f"{a.get('knowledge_point')}：{a.get('check_plan') or a.get('success_metric')}" for a in actions
    )
    follow_up = _unique(
        f"{a.get('knowledge_point')}：{a.get('follow_up') or '在下次课前安排复测。'}" for a in actions
    )

    return {
        "title": "薄弱知识点专题复习课详细教案",
        "topic": topic_text,
        "duration": sum(int(row["minutes"]) for row in flow),
        "common_problem_summary": common_summary,
        "individual_problem_summary": individual_summary,
        "objectives": [
            {"label": "知识目标", "content": f"理解并掌握{topic_text}的核心概念、方法、适用条件与常见变式。"},
            {"label": "能力目标", "content": "能够识别典型错误，按规范步骤完成同类题与变式题，并清楚说明解题依据。"},
            {"label": "纠错目标", "content": "能够说明本人错误所属类型，完成订正，并形成可复用的自查步骤。"},
            {"label": "达成目标", "content": "；".join(success) if success else "课堂检测正确率达到70%以上，未达标学生进入课后复测。"},
        ],
        "key_points": key_points or ["围绕当前班级优先薄弱知识点完成概念重建和方法归纳。"],
        "difficult_points": difficulties[:8] or ["把概念理解转化为稳定、可迁移的解题步骤。"],
        "preparation": [
            "班级共性问题与学生个性问题清单",
            "每个优先知识点的一道诊断题、一道典型错题和一道变式题",
            "基础、提升、挑战三层学习任务单",
            "课堂检测单与课后复测记录表",
        ],
        "flow": flow,
        "differentiated_tasks": [
            {"level": "基础组", "goal": "补齐概念和基本步骤", "tasks": _items("基础") or ["完成核心概念辨析与基础例题，逐步写出依据。"]},
            {"level": "提升组", "goal": "稳定方法并迁移应用", "tasks": _items("提升") or ["完成同类变式题，比较条件变化对解法的影响。"]},
            {"level": "挑战组", "goal": "综合运用与解释反思", "tasks": _items("挑战") or ["完成综合题，并写出易错点、检查方法和可迁移结论。"]},
        ],
        "assessment": assessment or ["课堂检测正确率达到70%以上；订正时能说明错误原因。"],
        "board_design": [
            f"课题：{topic_text}",
            "左栏：核心概念与适用条件",
            "中栏：规范步骤与典型例题",
            "右栏：易错点、自查方法与达成标准",
        ],
        "follow_up": follow_up or ["下次课前完成复测，并根据结果调整分层名单。"],
    }


# ================================================================
# 教学决策报告导出（Word / PPT / Markdown）
# ================================================================
def export_decision_report(course_id: int, scope=None, fmt: str = "docx"):
    """导出教学决策报告，支持 docx / pptx / markdown。返回 (content_bytes, media_type, filename)。"""
    insights = get_class_teaching_insights(course_id, scope)
    ledger = get_teaching_ledger(course_id)
    fmt = (fmt or "docx").lower()
    if fmt == "pptx":
        return _build_decision_pptx(course_id, insights, ledger)
    if fmt == "markdown":
        return _build_decision_markdown(course_id, insights, ledger)
    return _build_decision_docx(course_id, insights, ledger)


def _build_decision_markdown(course_id, insights, ledger):
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    L = [f"# 教学决策报告（课程 {course_id}）", f"> 生成时间：{now}　数据范围：全班", ""]
    _sev_txt = {"high": "高风险", "medium": "中风险", "low": "低风险"}
    _tips = [t for t in (insights.get("teaching_tips") or []) if isinstance(t, dict)]
    _common = [t for t in _tips if t.get("type") == "common_problem"]
    _indiv = [t for t in _tips if t.get("type") != "common_problem"]

    L.append("## 一、班级问题分析")
    L.append("")
    if not _tips:
        L.append("（当前无预警问题）")
        L.append("")
    L.append(f"### （一）班级共性问题（{len(_common)} 项）")
    L.append("")
    if not _common:
        L.append("（暂无班级共性问题）")
        L.append("")
    for _i, t in enumerate(_common, 1):
        L.append(f"#### {_i}. {t.get('knowledge_point') or '—'}　[{_sev_txt.get(t.get('severity',''), t.get('severity',''))}]")
        L.append(
            f"- **关键指标**：错题人数 {t.get('wrong_stu_count', 0)} 人（占比 {t.get('wrong_ratio', 0)}%）；"
            f"累计错题 {t.get('total_wrong', 0)} 次；未掌握标记 {t.get('unfamiliar_count', 0)} 人；"
            f"班级平均薄弱分 {t.get('avg_weak_score', 0)}/10；推断错因 {t.get('error_type', '')}"
        )
        L.append(f"- **现象**：{t.get('phenomenon') or t.get('content') or '—'}")
        L.append(f"- **原因分析**：{t.get('reason') or '—'}")
        L.append(f"- **建议措施**：{t.get('suggestion') or '—'}")
        L.append("")
    L.append(f"### （二）学生个性问题（{len(_indiv)} 项）")
    L.append("")
    if not _indiv:
        L.append("（暂无学生个性问题）")
        L.append("")
    for _i, t in enumerate(_indiv, 1):
        L.append(
            f"#### {_i}. {t.get('student_name') or '—'} · {t.get('knowledge_point') or '—'}"
            f"　[{_sev_txt.get(t.get('severity',''), t.get('severity',''))}]"
        )
        L.append(
            f"- **关键指标**：个人薄弱分 {t.get('weak_score', 0)}/10（全班平均 {t.get('class_avg_weak_score', 0)}）；"
            f"未订正错题 {t.get('wrong_count', 0)} 道；推断错因 {t.get('error_type', '')}"
        )
        L.append(f"- **现象**：{t.get('phenomenon') or t.get('content') or '—'}")
        L.append(f"- **原因分析**：{t.get('reason') or '—'}")
        L.append(f"- **建议措施**：{t.get('suggestion') or '—'}")
        L.append("")
    L.append("## 二、薄弱知识点分布（按薄弱分排序）")
    L.append("| 知识点 | 薄弱分 | 班级错题占比% | 错因(推断) | 类型 |")
    L.append("|---|---|---|---|---|")
    for w in insights.get("weak_distribution", []):
        L.append(f"| {w['label']} | {w['avg_weak_score']} | {w['wrong_ratio']} | {w['error_type']} | {w['scope_tag']} |")
    L.append("")
    msd = insights.get("mastery_status_distribution", {})
    L.append("## 三、掌握状态分布")
    L.append(f"- 已掌握：{msd.get('mastered',0)}　学习中：{msd.get('learning',0)}　未掌握：{msd.get('unfamiliar',0)}")
    L.append("")
    L.append("## 四、优先教学行动清单（含可执行方案）")
    for a in insights.get("recommended_actions", []):
        L.append(f"### P{a['priority']} {a['knowledge_point']}（{a['scope_tag']}·{a['intensity']}）")
        L.append(f"- 教学依据：{a['evidence']}")
        L.append(f"- 行动方案：{a['action']}")
        L.append(f"- 教学参数：强度 {a['intensity']}　讲解时长 {a['teach_duration']} 分钟　案例难度 {a['case_difficulty']}　检测题量 {a['check_question_count']} 题　置信度：{a['confidence']}")
        if a.get("focus"):
            L.append(f"- 讲解焦点：{a['focus']}")
        if a.get("background"):
            L.append(f"- 问题背景：{a['background']}")
        if a.get("key_points"):
            L.append("- 讲解要点：")
            for kp in a["key_points"]:
                L.append(f"  - {kp}")
        if a.get("common_errors"):
            L.append("- 典型错误表现：")
            for ce in a["common_errors"]:
                L.append(f"  - {ce}")
        if a.get("steps"):
            L.append("- 实施步骤：")
            for si, st in enumerate(a["steps"], 1):
                L.append(f"  {si}. {st}")
        if a.get("layered_tasks"):
            L.append("- 分层任务：")
            for lt in a["layered_tasks"]:
                L.append(f"  - {lt}")
        if a.get("check_plan"):
            L.append(f"- 检测方案：{a['check_plan']}")
        L.append(f"- 验收标准：{a['success_metric']}")
        if a.get("follow_up"):
            L.append(f"- 效果跟踪：{a['follow_up']}")
        if a.get("student_list"):
            L.append(f"- 涉及学生：{'、'.join(a['student_list'])}")
        L.append("")
    L.append("")
    L.append("## 五、AI 备课建议")
    L.append("")
    _advice_text = insights.get("teaching_advice", "") or ""
    for _sec in [x.strip() for x in _advice_text.split("\n\n") if x.strip()]:
        L.append(_sec)
        L.append("")
    L.append("## 六、错题集中度 Top5")
    for c in insights.get("wrong_concentration", []):
        L.append(f"- {c['label']}：累计错题 {c['total_wrong']} 次，{c['wrong_stu_count']} 人，错因 {c['error_type']}")
    L.append("")
    L.append("## 七、教学干预台账")
    for lg in ledger.get("logs", []):
        L.append(f"- {lg.get('taught_at')} 〔{lg.get('action_type')}〕{lg.get('node_id')} 复测分：{lg.get('retest_score')} 结果：{lg.get('result')} 备注：{lg.get('notes')}")
    L.append("")
    L.append("## 八、二次教学建议")
    for s in ledger.get("secondary_suggestions", []):
        L.append(f"- {s['knowledge_point']}：{s['suggestion']}")
    L.append("")
    L.append("## 九、算法与数据边界")
    m = insights.get("methodology", {})
    if m:
        L.append(f"- 模型：{m.get('name','')}")
        L.append(f"- 公式：{m.get('formula','')}")
        L.append(f"- 阈值：{m.get('thresholds','')}")
        L.append("- 错因说明：数据库无真实错因标注，错因列为启发式推断，仅供教学参考。")
    return ("\n".join(L), "text/markdown; charset=utf-8", "教学决策报告.md")


def _build_decision_docx(course_id, insights, ledger):
    import io
    import re as _re
    from datetime import datetime
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    plan = insights.get("lesson_plan") or _compose_detailed_lesson_plan(insights)
    actions = insights.get("recommended_actions") or []
    tips = [t for t in (insights.get("teaching_tips") or []) if isinstance(t, dict)]
    common = [t for t in tips if t.get("type") == "common_problem"]
    individual = [t for t in tips if t.get("type") != "common_problem"]
    dq = insights.get("data_quality") or {}

    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(2.2); section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.4); section.right_margin = Cm(2.4)
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"; normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.45
    normal.paragraph_format.space_after = Pt(6)
    for name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        style = doc.styles[name]
        style.font.name = "微软雅黑"; style._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.font.color.rgb = RGBColor(0x1E, 0x3A, 0x8A)

    title = doc.add_heading(plan.get("title") or "薄弱知识点专题复习课详细教案", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle = doc.add_paragraph(plan.get("topic") or "班级薄弱知识点专题复习")
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].font.size = Pt(14); subtitle.runs[0].font.bold = True
    sub = doc.add_paragraph(f"课程编号：{course_id}　生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}　数据范围：全班")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.runs[0].font.size = Pt(9); sub.runs[0].font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    meta = doc.add_table(rows=3, cols=4); meta.style = "Table Grid"
    meta_data = [
        ("课型", "薄弱知识点专题复习课", "建议课时", f"{plan.get('duration', 45)} 分钟"),
        ("授课对象", f"当前班级（{dq.get('total_students', 0)} 人）", "有效证据", f"{dq.get('evidence_students', 0)} 人，覆盖率 {dq.get('coverage_rate', 0)}%"),
        ("重点知识", plan.get("topic") or "—", "班级薄弱度", f"{insights.get('class_weak_level', '—')}（{insights.get('class_avg_weak_score', 0)}/10）"),
    ]
    for row, values in zip(meta.rows, meta_data):
        for i, value in enumerate(values):
            row.cells[i].text = str(value)
            if i % 2 == 0:
                for run in row.cells[i].paragraphs[0].runs: run.bold = True

    def heading(text, level=1):
        return doc.add_heading(text, level=level)

    def kv(label, value):
        if value in (None, "", []):
            return
        p = doc.add_paragraph(); p.add_run(label).bold = True; p.add_run(str(value))

    def bullets(items):
        for item in items or []:
            if str(item).strip(): doc.add_paragraph(str(item).strip(), style="List Bullet")

    heading("一、学情诊断与备课依据")
    stats = doc.add_table(rows=2, cols=4); stats.style = "Light Shading Accent 1"
    labels = ["平均薄弱分", "证据覆盖率", "错题最集中", "未掌握最多"]
    values = [insights.get("class_avg_weak_score", 0), f"{dq.get('coverage_rate', 0)}%", insights.get("most_wrong") or "—", insights.get("most_unmastered") or "—"]
    for i, label in enumerate(labels):
        stats.rows[0].cells[i].text = label; stats.rows[1].cells[i].text = str(values[i])
        for run in stats.rows[1].cells[i].paragraphs[0].runs: run.bold = True
    if dq.get("warning"):
        p = doc.add_paragraph("数据提示：" + str(dq["warning"])); p.runs[0].font.color.rgb = RGBColor(0xB4, 0x53, 0x09)
    doc.add_paragraph("生成依据包括学习进度、知识点掌握状态、错题记录、薄弱分和证据覆盖率。课堂实施时应根据现场作答情况动态调整讲解时长。")

    heading("二、教学目标")
    for obj in plan.get("objectives") or []:
        kv(f"{obj.get('label', '目标')}：", obj.get("content"))

    heading("三、教学重点、难点与课前准备")
    doc.add_heading("（一）教学重点", level=2); bullets(plan.get("key_points"))
    doc.add_heading("（二）教学难点", level=2); bullets(plan.get("difficult_points"))
    doc.add_heading("（三）课前准备", level=2); bullets(plan.get("preparation"))

    heading("四、教学过程与时间安排")
    flow = plan.get("flow") or []
    table = doc.add_table(rows=1, cols=5); table.style = "Light Grid Accent 1"
    for i, text_value in enumerate(["教学环节", "时间", "教师活动", "学生活动", "检测与评价"]):
        table.rows[0].cells[i].text = text_value
    for item in flow:
        cells = table.add_row().cells
        values = [item.get("phase"), f"{item.get('minutes', 0)}分钟", item.get("teacher_activity"), item.get("student_activity"), item.get("assessment")]
        for i, value in enumerate(values): cells[i].text = str(value or "")

    heading("五、班级共性问题")
    if not common: doc.add_paragraph("（暂无班级共性问题）")
    for i, tip in enumerate(common, 1):
        doc.add_heading(f"{i}. {tip.get('knowledge_point') or '综合问题'}", level=2)
        kv("关键指标：", f"错题人数 {tip.get('wrong_stu_count',0)} 人（{tip.get('wrong_ratio',0)}%）；累计错题 {tip.get('total_wrong',0)} 次；未掌握 {tip.get('unfamiliar_count',0)} 人；平均薄弱分 {tip.get('avg_weak_score',0)}/10")
        kv("现象：", tip.get("phenomenon") or tip.get("content")); kv("原因分析：", tip.get("reason")); kv("建议措施：", tip.get("suggestion"))

    heading("六、学生个性问题")
    if not individual: doc.add_paragraph("（暂无学生个性问题）")
    for i, tip in enumerate(individual, 1):
        doc.add_heading(f"{i}. {tip.get('student_name') or '学生'} · {tip.get('knowledge_point') or '综合问题'}", level=2)
        kv("关键指标：", f"个人薄弱分 {tip.get('weak_score',0)}/10；全班平均 {tip.get('class_avg_weak_score',0)}；未订正错题 {tip.get('wrong_count',0)} 道；推断错因 {tip.get('error_type','')}")
        kv("现象：", tip.get("phenomenon") or tip.get("content")); kv("原因分析：", tip.get("reason")); kv("建议措施：", tip.get("suggestion"))

    heading("七、重点知识点讲解设计与优先行动")
    if not actions: doc.add_paragraph("（暂无优先行动）")
    for action in actions:
        doc.add_heading(f"P{action.get('priority')} {action.get('knowledge_point')}（{action.get('scope_tag')}·{action.get('intensity')}）", level=2)
        kv("教学依据：", action.get("evidence")); kv("问题背景：", action.get("background")); kv("行动方案：", action.get("action")); kv("讲解焦点：", action.get("focus"))
        doc.add_heading("讲解要点", level=3); bullets(action.get("key_points"))
        doc.add_heading("典型错误表现", level=3); bullets(action.get("common_errors"))
        doc.add_heading("实施步骤", level=3)
        for i, step in enumerate(action.get("steps") or [], 1): doc.add_paragraph(f"{i}. {step}")
        doc.add_heading("分层任务", level=3); bullets(action.get("layered_tasks"))
        kv("检测方案：", action.get("check_plan")); kv("验收标准：", action.get("success_metric")); kv("效果跟踪：", action.get("follow_up"))
        if action.get("student_list"): kv("涉及学生：", "、".join(action["student_list"]))

    heading("八、分层任务与课堂检测")
    for group in plan.get("differentiated_tasks") or []:
        doc.add_heading(f"{group.get('level')}：{group.get('goal')}", level=2); bullets(group.get("tasks"))
    doc.add_heading("课堂检测安排", level=2); bullets(plan.get("assessment"))

    heading("九、板书设计")
    bullets(plan.get("board_design"))

    heading("十、课后作业与跟踪")
    bullets(plan.get("follow_up"))

    heading("十一、AI 补充备课建议")
    advice = insights.get("teaching_advice") or ""
    for section_text in [x.strip() for x in advice.split("\n\n") if x.strip()]:
        match = _re.match(r"^【([^】]+)】([\s\S]*)$", section_text)
        if match:
            doc.add_heading(match.group(1), level=2)
            for line in match.group(2).strip().splitlines():
                if line.strip(): doc.add_paragraph(line.strip().lstrip("　"))
        else:
            doc.add_paragraph(section_text)

    heading("十二、附录：数据分布与教学跟踪")
    distribution = insights.get("weak_distribution") or []
    if distribution:
        tbl = doc.add_table(rows=1, cols=5); tbl.style = "Light Grid Accent 1"
        for i, value in enumerate(["知识点", "薄弱分", "错题占比", "推断错因", "类型"]): tbl.rows[0].cells[i].text = value
        for item in distribution:
            cells = tbl.add_row().cells
            for i, value in enumerate([item.get("label"), item.get("avg_weak_score"), f"{item.get('wrong_ratio',0)}%", item.get("error_type"), item.get("scope_tag")]): cells[i].text = str(value or "")
    doc.add_heading("教学干预台账", level=2)
    if ledger.get("logs"):
        for log in ledger["logs"]: doc.add_paragraph(f"{log.get('taught_at')} 〔{log.get('action_type')}〕{log.get('node_id')}　复测：{log.get('retest_score')}　结果：{log.get('result')}　备注：{log.get('notes')}", style="List Bullet")
    else:
        doc.add_paragraph("（暂无干预记录，建议授课后补充课堂结果与复测数据。）")
    doc.add_paragraph("数据边界：错因来自规则推断，仅供备课参考；学生评价与最终教学判断应由教师结合课堂证据复核。")

    bio = io.BytesIO(); doc.save(bio)
    return (bio.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "AI详细备课教案.docx")


def _top_wrong_questions(course_id, node_ids):
    """为每个知识点取一道典型错题（错得最多）。返回 {node_id: {stem, answer, analysis, wrong_count}}"""
    if not node_ids:
        return {}
    try:
        from mysql_client import get_connection
        conn = get_connection(); cur = conn.cursor()
        fmt = ",".join(["%s"] * len(node_ids))
        cur.execute(f"""
            SELECT qkt.node_id AS node_id, q.stem AS stem, q.answer AS answer,
                   q.analysis AS analysis, SUM(wb.wrong_count) AS wc
            FROM question_kp_tags qkt
            JOIN questions q ON q.id = qkt.question_id
            JOIN wrong_book wb ON wb.question_id = q.id AND wb.course_id = %s
            WHERE qkt.node_id IN ({fmt})
            GROUP BY qkt.node_id, q.id, q.stem, q.answer, q.analysis
            ORDER BY wc DESC
        """, [course_id] + list(node_ids))
        rows = cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        print(f"[典型错题] 查询失败: {e}")
        return {}
    result = {}
    for r in rows:
        if r["node_id"] not in result:
            result[r["node_id"]] = {
                "stem": r["stem"], "answer": r["answer"],
                "analysis": r["analysis"] or "", "wrong_count": int(r["wc"] or 0),
            }
    return result


def _teaching_strategy_for(error_type):
    """依据推断错因生成针对性讲解要点与授课备注脚本。"""
    et = error_type or ""
    if "反复错" in et:
        points = ["先检测前置知识，补齐缺口", "低起点、小步子递进练习", "每次纠错后立即变式再练"]
        script = "【导入】快速摸底前置知识，定位卡点。【讲解】针对缺口补讲，降低起点。【练习】递进练习，每练一题即时反馈，做对立即变式巩固。"
    elif "概念混淆" in et:
        points = ["回归定义，讲清概念内涵与外延", "正例/反例对比辨析，纠正误解", "让学生用自己的话复述概念并纠偏"]
        script = "【导入】抛出学生易混淆的例子，引出概念。【讲解】给出准确定义，板书关键词，用正反例辨析易混点。【练习】指名复述概念并纠错，再做1道辨析题。"
    elif "计算失误" in et:
        points = ["板书完整演算步骤，标注易错点", "示范规范书写与符号/单位处理", "学生独立重算并自查"]
        script = "【导入】呈现典型计算错误，让学生找错。【讲解】逐步演算示范，强调每一步易错点。【练习】学生独立重算同类题，同桌互查。"
    elif "审题问题" in et:
        points = ["圈画题干关键信息与已知条件", "拆解题意，先口述思路再动笔", "训练审题三问：求什么/给什么/用什么"]
        script = "【导入】展示因审题偏差导致的错误答案。【讲解】带学生圈画关键词，示范审题三问。【练习】学生先口述思路再落笔作答。"
    else:
        points = ["精讲核心要点 + 典型范例", "讲练结合，即时反馈", "分层递进，兼顾不同水平学生"]
        script = "【导入】回顾已学，引出本节重点。【讲解】精讲要点并示范例题。【练习】分层练习、即时反馈。【总结】归纳方法。"
    return points, script


def _knowledge_explain_for(label, error_type):
    """生成「知识点讲解」内容：核心讲解 + 讲解要点 + 易混辨析（按错因针对性生成）。"""
    et = error_type or ""
    core = f"「{label}」是本章核心知识点之一，本班在相关题目上正确率偏低，需要系统梳理其定义、关键特征与典型应用。"
    if "概念混淆" in et:
        points = ["回归定义，讲清概念内涵与外延", "与相近概念对比辨析，突出关键区别", "用生活化例子辅助理解，让学生复述"]
        confusion = f"注意区分「{label}」与相近概念，避免张冠李戴；判断依据要回到定义本身。"
    elif "计算失误" in et:
        points = ["梳理完整计算/推导步骤并板书", "标注每一步的易错点与符号/单位", "示范后再让学生独立重算并自查"]
        confusion = "强调规范书写与逐步演算，提醒常见符号、单位、进位等易错细节。"
    elif "审题问题" in et:
        points = ["训练审题：圈画关键词、明确求什么/给什么", "拆解题意，先口述思路再动笔", "给出标准解题框架与答题规范"]
        confusion = "提醒学生先审题再作答，避免因读题不清导致的低级失分。"
    elif "反复错" in et:
        points = ["先检测并补齐前置知识缺口", "低起点讲清基础，再逐步递进", "边讲边练，做对一题立即变式巩固"]
        confusion = "反复错多因前置知识缺失，需先补基础，避免直接拔高。"
    else:
        points = ["精讲核心概念与典型用法", "结合例题示范完整解题过程", "归纳方法要点，形成可复用的套路"]
        confusion = "强调举一反三，避免机械记忆。"
    return core, points, confusion


def _wrong_analysis_for(label, wq, error_type):
    """生成「错题分析」内容：错因定位 + 正确思路 + 易错提醒（按错因针对性生成）。"""
    et = error_type or ""
    cnt = wq.get("wrong_count", 0)
    cause = f"本班 {cnt} 人次在此题出错，错因（推断）为「{et}」。"
    if "概念混淆" in et:
        way = f"先明确考查「{label}」的哪个概念，再对照定义逐项排除，选出最贴切的一项。"
        tips = ["先判断题目在考哪个概念", "用定义排除干扰项", "避免凭印象/语感作答"]
    elif "计算失误" in et:
        way = f"按规范步骤逐步演算，每步核对符号与数值，最后代入验证。"
        tips = ["分步书写、不跳步", "关键步骤回头核对", "计算完成后代入检验"]
    elif "审题问题" in et:
        way = f"圈画题干关键条件，明确所求，再套用「{label}」的解题框架作答。"
        tips = ["先圈关键词再作答", "分清已知与所求", "答前用一句话复述题意"]
    elif "反复错" in et:
        way = f"先补「{label}」的前置基础，再按低起点小步子逐步练习，每步即时反馈。"
        tips = ["定位前置知识缺口", "降低起点、小步递进", "纠错后立即变式再练"]
    else:
        way = f"理解题意后按「{label}」的标准方法作答，注意细节与规范。"
        tips = ["审清题意", "套用标准方法", "完成后检查"]
    if not wq.get("stem"):
        cause = f"本班在「{label}」上存在薄弱（错因推断为「{et}」）。"
    return cause, way, tips


def _rule_steps(error_type):
    """AI 不可用时的通用解题步骤（按错因略有侧重）。"""
    et = error_type or ""
    if "计算失误" in et:
        return ["审清题意，明确已知条件与所求", "分步书写演算过程，不跳步", "关键步骤回头核对符号与数值", "代入检验，确认结果合理"]
    if "审题问题" in et:
        return ["圈画题干关键信息，分清已知与所求", "用一句话复述题意，确认理解无误", "套用该知识点的解题框架作答", "检查是否答非所问"]
    return ["审清题意，明确已知条件与所求", "定位本题考查的核心知识点", "套用该知识点的标准方法作答", "检查结果，重点核对易错点"]


def _rule_practice(label, error_type):
    """AI 不可用时的通用巩固练习题。"""
    et = error_type or ""
    if "概念混淆" in et:
        stem = f"判断题：关于「{label}」下列说法是否正确？请结合定义说明理由。"
    elif "计算失误" in et:
        stem = f"完成一道与「{label}」相关的计算题，并分步书写完整演算过程。"
    elif "审题问题" in et:
        stem = f"阅读一道「{label}」应用题，先圈出关键词并复述题意，再作答。"
    else:
        stem = f"独立完成一道「{label}」的巩固练习，并说明解题思路。"
    return [{"stem": stem, "answer": "（课堂核对）"}]


LECTURE_PROMPT = """你是资深学科教师，正在为一节"薄弱知识点专题复习课"制作**老师上课可直接使用**的教学课件。请基于班级学情，为每个薄弱知识点生成一套**完整、内容充实**的微课教案。

【薄弱知识点及典型错题信息】
{context}

【对每个知识点，请输出以下内容（内容要丰富、具体、可展开讲解，禁止一句话带过、禁止空话套话）】
1. intro：课堂导入（1-2句，联系前置知识或生活场景，引出本知识点）
2. concept：核心概念讲解（2-3句，讲清定义、本质、原理/机制，具体到该知识点）
3. points：3-4个核心讲解要点（每点是一段展开说明，讲清关键机制/步骤/特征/易混点，不是短句）
4. example：一道典型例题精讲，含 stem(题干)、answer(答案)、steps(解题步骤2-4步)、idea(思路点拨1句)
5. mistakes：2-3个常见易错点（每点说明"错在哪、为什么错、怎么避免"）
6. practice：1-2道巩固练习题，含 stem(题干)、answer(答案)
7. summary：方法小结（1-2句，归纳本知识点解题思路）

要求：内容必须针对该知识点本身；例题与练习要能直接用于课堂讲授。

严格只输出一个 JSON（不要 markdown 标记、不要解释文字）：
{{"items":[{{"node_id":"知识点名","intro":"...","concept":"...","points":["...","...","..."],"example":{{"stem":"...","answer":"...","steps":["...","..."],"idea":"..."}},"mistakes":["...","..."],"practice":[{{"stem":"...","answer":"..."}}],"summary":"..."}}]}}
"""


def _norm_key(s):
    """归一化知识点名：去除所有空白，避免 AI 把 'DNS 解析' 写成 'DNS解析' 导致匹配失败。"""
    return "".join(str(s).split())


_lecture_cache = {}  # cache_key -> (timestamp, {label: 内容})


def _generate_ai_lecture(actions, wrong_qs):
    """调用千问生成完整复习课微课教案；失败/超时返回 None（由规则模板兜底）。"""
    if not actions:
        return None
    import time
    cache_key = "|".join(a["knowledge_point"] for a in actions)
    hit = _lecture_cache.get(cache_key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    try:
        from qwen_client import _call_qwen
    except ImportError:
        return None
    lines = []
    for a in actions:
        label = a["knowledge_point"]
        et = a.get("error_type", "")
        wq = wrong_qs.get(a.get("node_id"), {})
        qline = f"典型错题：{wq.get('stem')}；参考答案：{wq.get('answer')}" if wq.get("stem") else "（暂无典型错题）"
        lines.append(f"- {label}：薄弱/错因={et}；{qline}")
    prompt = LECTURE_PROMPT.format(context="\n".join(lines))
    try:
        raw = _call_qwen([{"role": "user", "content": prompt}], timeout=150, temperature=0.4, max_tokens=6000)
        from utils.json_cleaner import clean_json
        data = clean_json(raw)
        items = data.get("items") or []
        by_label = {}
        for it in items:
            if it.get("node_id") and (it.get("concept") or it.get("explain")):
                by_label[_norm_key(it["node_id"])] = it
        if by_label:
            _lecture_cache[cache_key] = (time.time(), by_label)
            return by_label
        return None
    except Exception as e:
        print(f"[课件AI] 生成失败，回退规则模板: {str(e)[:120]}")
        return None


def _build_decision_pptx(course_id, insights, ledger):
    import io
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.enum.shapes import MSO_SHAPE
    from datetime import datetime

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    FONT = "微软雅黑"
    now = datetime.now().strftime("%Y-%m-%d")
    actions = insights.get("recommended_actions") or []
    wd = insights.get("weak_distribution") or []
    dq = insights.get("data_quality") or {}
    msd = insights.get("mastery_status_distribution") or {}

    node_ids = [a.get("node_id") for a in actions if a.get("node_id")]
    wrong_qs = _top_wrong_questions(course_id, node_ids)
    ai_map = _generate_ai_lecture(actions, wrong_qs) or {}

    def _set_notes(slide, text):
        slide.notes_slide.notes_text_frame.text = text

    def _fit_size(lines):
        total = sum(len(l) for l in lines)
        if total <= 120:
            return 20
        if total <= 200:
            return 18
        if total <= 300:
            return 16
        if total <= 420:
            return 14
        if total <= 620:
            return 12
        return 10.5

    def _set_hanging(p, indent_in=0.26):
        """悬挂缩进：换行后的文字与首行正文左边界对齐，避免折行跑到「·」下面。"""
        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(int(Inches(indent_in))))
        pPr.set("indent", str(int(-Inches(indent_in))))

    def _para(tf, first, text, size, color, bold=False, accent=None, label=None,
              align=PP_ALIGN.LEFT, hanging=False):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        # 统一左对齐（封面另用 _cover 单独居中），避免形状默认居中导致版面混乱
        p.alignment = align
        p.space_after = Pt(5)
        p.line_spacing = 1.12
        if hanging:
            _set_hanging(p, 0.30)
        if label is not None:
            r = p.add_run(); r.text = label
            r.font.size = Pt(size); r.font.bold = True; r.font.name = FONT
            r.font.color.rgb = RGBColor.from_string(accent)
            r2 = p.add_run(); r2.text = text
            r2.font.size = Pt(size); r2.font.bold = bold; r2.font.name = FONT
            r2.font.color.rgb = color
        else:
            r = p.add_run(); r.text = text
            r.font.size = Pt(size); r.font.bold = bold; r.font.name = FONT
            r.font.color.rgb = color
        return False

    def _content_slide(title, body, notes, accent):
        """左对齐信息卡版式。按语义标题分组，双栏自上而下排版，避免整页居中和大面积空白。"""
        import math
        s = prs.slides.add_slide(blank)
        top_rule = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.12))
        top_rule.fill.solid(); top_rule.fill.fore_color.rgb = RGBColor.from_string(accent); top_rule.line.fill.background()
        tb = s.shapes.add_textbox(Inches(0.68), Inches(0.28), Inches(12.0), Inches(0.62))
        tf = tb.text_frame; tf.word_wrap = True; tf.margin_left = 0; tf.margin_right = 0
        p = tf.paragraphs[0]; p.alignment = PP_ALIGN.LEFT
        r = p.add_run(); r.text = title
        r.font.size = Pt(25); r.font.bold = True; r.font.name = FONT; r.font.color.rgb = RGBColor(0x17, 0x25, 0x54)
        sub = s.shapes.add_textbox(Inches(0.7), Inches(0.88), Inches(11.9), Inches(0.36))
        stf = sub.text_frame; stf.margin_left = 0
        sp = stf.paragraphs[0]; sr = sp.add_run(); sr.text = "基于当前班级真实作答证据 · 课堂可直接使用"
        sr.font.size = Pt(10); sr.font.name = FONT; sr.font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)

        groups = []
        current = None
        for raw in body:
            line = str(raw or "").strip()
            if not line:
                continue
            if line.startswith("【") and "】" in line:
                label, rest = line.split("】", 1)
                current = {"label": label + "】", "lines": []}
                if rest.strip(): current["lines"].append(rest.strip())
                groups.append(current)
            else:
                if current is None:
                    current = {"label": "课堂要点", "lines": []}; groups.append(current)
                current["lines"].append(line.lstrip("· "))
        if not groups:
            groups = [{"label": "课堂要点", "lines": ["暂无内容"]}]

        cols = 2 if len(groups) >= 4 else 1
        col_groups = [[] for _ in range(cols)]
        col_units = [0.0 for _ in range(cols)]
        for group in groups:
            chars = sum(len(x) for x in group["lines"])
            units = 1.0 + len(group["lines"]) * .72 + chars / 60
            idx = min(range(cols), key=lambda i: col_units[i])
            col_groups[idx].append((group, units)); col_units[idx] += units

        lefts = [0.68, 6.77] if cols == 2 else [0.68]
        widths = [5.88, 5.88] if cols == 2 else [11.97]
        for ci, items in enumerate(col_groups):
            y = 1.35
            available = 5.55 - max(0, len(items) - 1) * .14
            total_units = sum(u for _g, u in items) or 1
            for gi, (group, units) in enumerate(items):
                h = max(.78, available * units / total_units)
                card = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(lefts[ci]), Inches(y), Inches(widths[ci]), Inches(h))
                card.fill.solid(); card.fill.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
                card.line.color.rgb = RGBColor(0xE2, 0xE8, 0xF0); card.line.width = Pt(.9)
                accent_bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(lefts[ci]), Inches(y), Inches(.08), Inches(h))
                accent_bar.fill.solid(); accent_bar.fill.fore_color.rgb = RGBColor.from_string(accent); accent_bar.line.fill.background()
                ctf = card.text_frame; ctf.word_wrap = True; ctf.vertical_anchor = MSO_ANCHOR.TOP
                ctf.margin_left = Inches(.23); ctf.margin_right = Inches(.18); ctf.margin_top = Inches(.14); ctf.margin_bottom = Inches(.10)
                first = True
                first = _para(ctf, first, "", 13, RGBColor(0x1E,0x3A,0x8A), bold=True, accent=accent, label=group["label"])
                text_size = 12.5 if h >= 1.15 else 11.5
                for line in group["lines"]:
                    first = _para(ctf, first, "· " + line, text_size, RGBColor(0x47,0x55,0x69), hanging=True)
                y += h + .14
        foot = s.shapes.add_textbox(Inches(10.85), Inches(7.12), Inches(1.75), Inches(.22))
        ftf = foot.text_frame; fp = ftf.paragraphs[0]; fp.alignment = PP_ALIGN.RIGHT
        fr = fp.add_run(); fr.text = "TEACHING PLAN"; fr.font.size = Pt(8); fr.font.bold = True; fr.font.name = FONT; fr.font.color.rgb = RGBColor(0x94,0xA3,0xB8)
        _set_notes(s, notes)
        return s

    def _cover(title, subtitle, notes, accent="4F46E5"):
        s = prs.slides.add_slide(blank)
        band = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(2.4))
        band.fill.solid(); band.fill.fore_color.rgb = RGBColor.from_string(accent); band.line.fill.background()
        tb = s.shapes.add_textbox(Inches(1.0), Inches(0.6), Inches(11.3), Inches(1.3))
        tf = tb.text_frame; tf.word_wrap = True
        p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
        r = p.add_run(); r.text = title
        r.font.size = Pt(36); r.font.bold = True; r.font.name = FONT; r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        sub_tb = s.shapes.add_textbox(Inches(1.2), Inches(3.15), Inches(10.9), Inches(2.8))
        tf2 = sub_tb.text_frame; tf2.word_wrap = True
        for i, line in enumerate(subtitle.split("\n")):
            p2 = tf2.paragraphs[0] if i == 0 else tf2.add_paragraph()
            p2.alignment = PP_ALIGN.CENTER; p2.space_after = Pt(8)
            r2 = p2.add_run(); r2.text = line
            r2.font.size = Pt(17); r2.font.name = FONT; r2.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
        _set_notes(s, notes)
        return s

    # 统一生成信息密度更高的授课课件，避免“一小段文字占一整页”。
    accents = ["4F46E5", "0EA5E9", "F59E0B"]
    plan = insights.get("lesson_plan") or _compose_detailed_lesson_plan(insights)
    topic = plan.get("topic") or "班级薄弱知识点专题复习"

    _cover(
        "薄弱知识点专题复习课",
        f"本课重点：{topic}\n基于班级掌握状态、错题记录与薄弱分生成 · {now}",
        "开场说明本课依据近期真实学习数据生成，明确学习目标、课堂流程和达成标准。",
        "4F46E5",
    )

    _content_slide("一、学情诊断：为什么要上这节课", [
        f"【班级概况】平均薄弱分 {insights.get('class_avg_weak_score', 0)}/10；证据覆盖率 {dq.get('coverage_rate', 0)}%（{dq.get('evidence_students', 0)}/{dq.get('total_students', 0)} 人）",
        f"【错题最集中】{insights.get('most_wrong') or '暂无'}",
        f"【未掌握最多】{insights.get('most_unmastered') or '暂无'}",
        "【本课策略】先诊断真实卡点，再完成概念重建、例题示范、分层练习和即时检测",
    ], "不要直接公布结论后进入讲解。先让学生观察一条典型错误并判断原因，再对照班级数据说明本课安排。", "DC2626")

    objective_lines = []
    for obj in plan.get("objectives") or []:
        objective_lines.append(f"【{obj.get('label')}】{obj.get('content')}")
    objective_lines.append("【教学重点】" + "；".join((plan.get("key_points") or [])[:3]))
    objective_lines.append("【教学难点】" + "；".join((plan.get("difficult_points") or [])[:4]))
    _content_slide("二、教学目标与重难点", objective_lines, "逐项说明本课达成标准，让学生清楚学什么、练什么、怎样算掌握。", "059669")

    flow_lines = []
    for item in plan.get("flow") or []:
        flow_lines.append(f"【{item.get('phase')} · {item.get('minutes')}分钟】教师：{item.get('teacher_activity')} 学生：{item.get('student_activity')}")
    _content_slide("三、课堂流程与时间安排", flow_lines, "按时间推进，每个环节都保留学生输出和即时评价，避免连续讲授。", "2563EB")

    for idx, action in enumerate(actions):
        accent = accents[idx % len(accents)]
        label = action.get("knowledge_point") or "薄弱知识点"
        key_points = [str(x) for x in (action.get("key_points") or [])]
        mistakes = [str(x) for x in (action.get("common_errors") or [])]
        _content_slide(f"四-{idx + 1}、{label}：讲解设计", [
            f"【教学依据】{action.get('evidence') or '—'}",
            f"【问题背景】{action.get('background') or action.get('action') or '—'}",
            f"【讲解焦点】{action.get('focus') or action.get('action') or '—'}",
            "【核心要点】",
        ] + [f"· {x}" for x in key_points[:4]] + ["【典型错误】"] + [f"· {x}" for x in mistakes[:3]],
        f"先让学生说明错误原因，再逐条讲解核心要点。讲解后要求学生用自己的话复述方法。", accent)

        steps = [str(x) for x in (action.get("steps") or [])]
        tasks = [str(x) for x in (action.get("layered_tasks") or [])]
        _content_slide(f"四-{idx + 1}、{label}：练习与检测", [
            "【实施步骤】",
        ] + [f"· {i + 1}. {x}" for i, x in enumerate(steps[:4])] + [
            "【分层任务】",
        ] + [f"· {x}" for x in tasks[:3]] + [
            f"【即时检测】{action.get('check_plan') or '完成同类题与变式题'}",
            f"【验收标准】{action.get('success_metric') or '正确率达到70%以上'}",
            f"【课后跟踪】{action.get('follow_up') or '下次课前复测'}",
        ], "练习时按诊断结果分层，检测必须独立完成。记录未达标学生，进入课后跟踪。", accent)

    task_lines = []
    for group in plan.get("differentiated_tasks") or []:
        task_lines.append(f"【{group.get('level')} · {group.get('goal')}】")
        task_lines.extend(f"· {x}" for x in (group.get("tasks") or [])[:3])
    _content_slide("五、分层任务单", task_lines, "学生先完成匹配层级，达标后再尝试上一层；教师重点巡视需支持组。", "7C3AED")

    _content_slide("六、课堂检测与课后跟踪", [
        "【课堂检测】",
    ] + [f"· {x}" for x in (plan.get("assessment") or [])[:1]] + [
        "【板书结构】",
    ] + [f"· {x}" for x in (plan.get("board_design") or [])[:4]] + [
        "【课后跟踪】",
    ] + [f"· {x}" for x in (plan.get("follow_up") or [])[:1]],
    "下课前完成独立检测并公布复测安排。将课堂结果回填教学干预台账，形成闭环。", "0F766E")

    _content_slide("七、课堂小结", [
        f"【本课主题】{topic}",
        "【学生应能做到】说清核心概念、按规范步骤解题、识别典型错误、完成自查",
        "【教师课后记录】各知识点达标率、未达标学生、主要错因、下次复测时间",
        "【后续安排】根据复测结果调整分层名单和下一轮教学行动",
    ], "请学生用自己的话总结一个方法、一个易错点和一个检查步骤，再结束本课。", "4F46E5")

    bio = io.BytesIO()
    prs.save(bio)
    return (bio.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation", "教学课件.pptx")


# V5 做题分析模块已删除（V6 重构：统一数据来源为 study_progress + wrong_book）
# 删除的函数：get_quiz_stats, get_correct_rate_trend, get_knowledge_radar, get_quiz_weak_points
# 这些函数基于 submissions 做题记录，不再作为仪表盘数据来源
