# -*- coding: utf-8 -*-
"""
admin（教师，uid=1）名下课程 1「计算机网络」学生学情全量造数。

背景：
  课程 1 的知识图谱已重建为 91 个 kg_* 节点（物理层，《计算机网络》谢希仁 第 5 版 48-74 页），
  但历史学情数据（study_progress / question_kp_tags）的 node_id 100% 失效；
  题库 82 道题中有 69 道是模板占位题（题干形如「【雷达演示】信道与带宽 相关题目」），
  却占据了 1188 条作答中的 972 条。因此本脚本做「重置 + 重建」，而非增量修补。

本脚本做六件事：
  1. 清空课程 1 的旧题库 / 旧试卷 / 11 名学生的旧学情（前置已备份到 db_backups/）
  2. 写入 78 道物理层真实题目（100% 覆盖 91 个知识点）并建立 question_kp_tags 关联
  3. 组 3 套试卷（随堂练习 / 章节测验 / 期末综合测评）
  4. 为 11 名学生按分层能力生成：考试作答 + 单题练习 + 复习二刷 + 错题订正
  5. 反推 study_progress 知识点标记（mastered / learning / unfamiliar / 从未接触）
     与作答记录互相印证，保证「掌握率 = 0.5×标记分 + 0.5×做题正确率」口径自洽
  6. 写入 knowledge_state（学习状态模型）与 learning_events（学习事件流）

回滚：执行 db_backups/before_admin_student_seed_<ts>.sql。

用法：python seed_admin_student_full.py [--dry-run]
"""
import json
import os
import random
import sys
import uuid
from collections import defaultdict
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymysql
from pymysql.cursors import DictCursor

try:
    from neo4j import GraphDatabase
except Exception:  # pragma: no cover
    GraphDatabase = None

from seed_course1_questions import QUESTIONS, FILL_BLANK_WRONG

COURSE_ID = 1
TEACHER_ID = 1          # admin
SEED = 20260920
random.seed(SEED)

NEO4J_URI, NEO4J_AUTH = "bolt://localhost:7687", ("neo4j", "12345678")
MYSQL_CFG = dict(host="localhost", port=3306, user="root", password="123456",
                 database="a10_knowledge_graph", charset="utf8mb4", cursorclass=DictCursor)

TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

# ================================================================
# 学生画像：能力系数 / 基准正确率 / 薄弱板块 / 人设
# ================================================================
STUDENTS = [
    ("林宇", 0.90, 0.78, ["数字传输"], "学优生｜概念体系完整，数字传输体制偶有失误"),
    ("彭睿", 0.84, 0.68, ["调制编码"], "上游生｜带通调制与编解码类题目易混淆"),
    ("吴瑶", 0.78, 0.60, ["信道复用"], "中上生｜频分/时分/统计时分复用辨析不牢"),
    ("郑泽", 0.74, 0.56, ["宽带接入"], "中上生｜xDSL 家族参数记混"),
    ("陈欣", 0.70, 0.52, ["传输媒体"], "中等生｜传输媒体特性对比模糊"),
    ("周航", 0.66, 0.48, ["数据通信基础"], "中等生｜物理层四特性与信道概念薄弱"),
    ("苏诺", 0.59, 0.42, ["信道复用", "宽带接入"], "中等偏下｜复用与接入网双弱"),
    ("王五", 0.54, 0.38, ["调制编码", "数字传输"], "中等偏下｜计算类与体制类题目失分集中"),
    ("江岚", 0.47, 0.32, ["宽带接入", "信道复用"], "薄弱生｜接入网题型错误率高"),
    ("赵奕", 0.41, 0.27, ["数据通信基础", "传输媒体"], "薄弱生｜基础概念缺环明显"),
    ("叶晴", 0.35, 0.22, ["数据通信基础", "信道复用", "宽带接入"], "学困生｜多板块系统性缺口"),
]

# 薄弱板块 → 知识点名称（严格对齐 Neo4j 中的 91 个节点名）
WEAK_GROUPS = {
    "数据通信基础": [
        "数据通信基础", "数据通信系统模型", "源点", "发送器", "接收器", "目的系统", "终点",
        "信道", "信道基本概念", "信道极限容量", "信噪比", "信道能够通过的频率范围", "码元",
        "物理层", "物理层基本概念", "物理层规程", "机械特性", "电气特性", "功能特性", "过程特性",
        "单向通信", "双向交替通信", "双向同时通信", "结点体系结构", "采样定理",
        "基带信号", "带通信号",
    ],
    "传输媒体": [
        "传输媒体", "导向传输媒体", "非导向传输媒体", "双绞线", "无屏蔽双绞线", "屏蔽双绞线",
        "同轴电缆", "光纤", "光纤的特点", "光纤主干", "光缆", "全反射", "微波接力通信的缺点",
    ],
    "信道复用": [
        "信道复用技术", "频分复用", "时分复用", "频分复用、时分复用与统计时分复用",
        "波分复用", "密集波分复用", "码分复用",
    ],
    "调制编码": [
        "调制", "基带调制", "带通调制", "调幅", "调频", "调相",
        "通信方式与信号调制", "DMT调制技术", "自适应调制技术",
    ],
    "数字传输": [
        "数字传输系统", "PCM体制", "标准话路PCM速率", "E1标准", "E1时分复用帧结构",
        "T1标准", "T1时分复用帧结构", "SDH", "SONET", "SONET与SDH", "SONET同步光纤网",
    ],
    "宽带接入": [
        "宽带接入技术", "xDSL技术", "ADSL", "ADSL2", "ADSL2+", "ATU", "DSLAM",
        "基于ADSL的接入网组成", "HDSL", "SDSL", "VDSL", "电话分离器", "用户接口盒",
        "线路质量评测与故障定位", "HFC网", "CATV网", "HFC宽带接入工程", "宽频谱与双向传输",
        "FTTx技术", "FTTH", "FTTB", "FTTx其他种类", "FTTH时分复用", "FTTH普及障碍",
    ],
}

DIFF_FACTOR = {"easy": 1.14, "medium": 1.00, "hard": 0.80}


# ================================================================
# 工具
# ================================================================
def load_nodes():
    drv = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    try:
        with drv.session() as s:
            return [
                {"node_id": r["node_id"], "name": r["name"], "type": r["type"]}
                for r in s.run(
                    "MATCH (n:KnowledgeNode {course_id:$cid}) "
                    "RETURN n.node_id AS node_id, n.name AS name, n.type AS type ORDER BY n.name",
                    cid=COURSE_ID)
            ]
    finally:
        drv.close()


def answer_for(qtype, correct_answer, ok):
    """构造学生答案：答对写正确项，答错写有区分度的典型错误项。"""
    if ok:
        return correct_answer
    if qtype == "true_false":
        return "F" if correct_answer in ("T", "1", "true", "True") else "T"
    if qtype == "choice":
        opts = ["A", "B", "C", "D"]
        wrong = [o for o in opts if o != correct_answer]
        return random.choice(wrong)
    if qtype == "fill_blank":
        return FILL_BLANK_WRONG.get(correct_answer, "（答案不完整）")
    return "（作答不完整）"


def feedback_for(is_correct, answer, analysis):
    """生成作答反馈文本（学生端做题记录展示用）。"""
    short = (analysis or "").strip().replace("\n", " ")
    if is_correct:
        head = short[:110] + ("…" if len(short) > 110 else "")
        return f"回答正确。{head}"
    head = short[:150] + ("…" if len(short) > 150 else "")
    return f"回答有误，正确答案为「{answer}」。{head}"


# ================================================================
# 一、清理
# ================================================================
def cleanup(cur, student_ids):
    st = {}
    fmt_u = ",".join(["%s"] * len(student_ids)) if student_ids else "0"

    # 课程 1 的旧试卷（含题目关联与作答）
    cur.execute("SELECT id FROM exams WHERE course_id=%s", (COURSE_ID,))
    eids = [r["id"] for r in cur.fetchall()]
    if eids:
        f = ",".join(["%s"] * len(eids))
        cur.execute(f"DELETE FROM submissions WHERE exam_id IN ({f})", eids)
        st["submissions_by_exam"] = cur.rowcount
        cur.execute(f"DELETE FROM exam_questions WHERE exam_id IN ({f})", eids)
        cur.execute(f"DELETE FROM exams WHERE id IN ({f})", eids)
    st["exams"] = len(eids)

    # 课程 1 的旧作答（单题练习）
    cur.execute("DELETE FROM submissions WHERE question_id IN "
                "(SELECT id FROM questions WHERE course_id=%s)", (COURSE_ID,))
    st["submissions_before"] = cur.rowcount

    # 课程 1 的旧题库
    cur.execute("SELECT id FROM questions WHERE course_id=%s", (COURSE_ID,))
    qids = [r["id"] for r in cur.fetchall()]
    if qids:
        f = ",".join(["%s"] * len(qids))
        cur.execute(f"DELETE FROM wrong_book WHERE question_id IN ({f})", qids)
        cur.execute(f"DELETE FROM question_kp_tags WHERE question_id IN ({f})", qids)
        cur.execute(f"DELETE FROM questions WHERE id IN ({f})", qids)
    st["questions"] = len(qids)

    # 学生在本课程的旧学情
    cur.execute(f"DELETE FROM wrong_book WHERE course_id=%s AND user_id IN ({fmt_u})",
                (COURSE_ID, *student_ids))
    st["wrong_book"] = cur.rowcount
    cur.execute(f"DELETE FROM study_progress WHERE course_id=%s AND user_id IN ({fmt_u})",
                (COURSE_ID, *student_ids))
    st["study_progress"] = cur.rowcount
    cur.execute(f"DELETE FROM knowledge_state WHERE course_id=%s AND user_id IN ({fmt_u})",
                (COURSE_ID, *student_ids))
    st["knowledge_state"] = cur.rowcount
    cur.execute(f"DELETE FROM learning_events WHERE course_id=%s AND user_id IN ({fmt_u})",
                (COURSE_ID, *student_ids))
    st["learning_events"] = cur.rowcount
    return st


# ================================================================
# 二、题库
# ================================================================
def insert_questions(cur, name2id):
    qmeta = {}
    missing = set()
    for stem, qtype, options, answer, analysis, difficulty, kp_names in QUESTIONS:
        cur.execute(
            "INSERT INTO questions (course_id, type, stem, options, answer, analysis, difficulty, "
            "source, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,'manual',%s)",
            (COURSE_ID, qtype, stem,
             json.dumps(options, ensure_ascii=False) if options else None,
             answer, analysis, difficulty, TEACHER_ID))
        qid = cur.lastrowid
        nids = []
        for nm in kp_names:
            nid = name2id.get(nm)
            if not nid:
                missing.add(nm)
                continue
            if nid in nids:
                continue
            cur.execute("INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s,%s)", (qid, nid))
            nids.append(nid)
        qmeta[qid] = {"type": qtype, "answer": answer, "analysis": analysis,
                      "difficulty": difficulty, "nodes": nids, "stem": stem}
    if missing:
        print("  ! 未匹配知识点名：", sorted(missing))
    return qmeta


def build_exams(cur, qmeta):
    """组 3 套卷：随堂练习(20×5) / 章节测验(25×4) / 期末综合测评(25×4)。"""
    by_diff = defaultdict(list)
    for qid, m in qmeta.items():
        by_diff[m["difficulty"]].append(qid)
    for k in by_diff:
        by_diff[k].sort()

    easy = by_diff["easy"][:]
    medium = by_diff["medium"][:]
    hard = by_diff["hard"][:]
    random.shuffle(easy); random.shuffle(medium); random.shuffle(hard)

    paper1 = easy[:20]
    paper2 = easy[20:] + medium[:12]                  # 剩余 easy + 12 道 medium
    paper3 = medium[12:12 + 22] + hard                # 22 道 medium + 全部 hard

    plan = [
        ("【物理层】随堂练习", "practice", paper1, 5, 45, 1, TODAY + timedelta(days=-5)),
        ("【物理层】章节测验", "exam", paper2, 4, 60, 0, TODAY + timedelta(days=7)),
        ("【物理层】期末综合测评", "exam", paper3, 4, 60, 0, TODAY + timedelta(days=12)),
    ]
    exams = []
    for title, etype, qids, per, tlimit, redo, deadline in plan:
        cur.execute(
            "INSERT INTO exams (course_id, title, total_score, time_limit, status, "
            "exam_type, deadline, allow_redo, redo_limit, created_by) "
            "VALUES (%s,%s,%s,%s,'published',%s,%s,%s,%s,%s)",
            (COURSE_ID, title, len(qids) * per, tlimit, etype, deadline,
             redo, 2 if redo else None, TEACHER_ID))
        eid = cur.lastrowid
        for i, qid in enumerate(qids):
            cur.execute("INSERT INTO exam_questions (exam_id, question_id, score, order_num) "
                        "VALUES (%s,%s,%s,%s)", (eid, qid, per, i + 1))
        exams.append({"id": eid, "title": title, "type": etype,
                      "qids": qids, "per": per, "total": len(qids) * per})
    return exams


# ================================================================
# 三、学情生成
# ================================================================
def seed_student(cur, uid, uname, ability, base_rate, weak_groups, persona, qmeta, exams):
    weak_names = set()
    for g in weak_groups:
        weak_names |= set(WEAK_GROUPS.get(g, []))

    node_stat = defaultdict(lambda: [0, 0])       # node_id -> [correct, total]
    correct_total = wrong_total = 0
    submitted = 0

    def do_question(qid, exam_id, at, boost=0.0, force_ok=None):
        """写入一条作答，返回是否正确。"""
        nonlocal correct_total, wrong_total, submitted
        m = qmeta[qid]
        is_weak = bool(set(m["nodes"]) & weak_names)
        p = base_rate * DIFF_FACTOR.get(m["difficulty"], 1.0)
        if is_weak:
            p *= 0.42
        p = p + (1 - p) * boost
        p = min(0.97, max(0.04, p))
        ok = (random.random() < p) if force_ok is None else force_ok
        ans = answer_for(m["type"], m["answer"], ok)
        fb = feedback_for(ok, m["answer"], m["analysis"])
        cur.execute(
            "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
            "score, ai_feedback, submitted_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (uid, exam_id, qid, ans, 1 if ok else 0,
             10.0 if ok else 0.0, fb, at))
        submitted += 1
        for nid in m["nodes"]:
            node_stat[nid][1] += 1
            node_stat[nid][0] += 1 if ok else 0
        if ok:
            correct_total += 1
        else:
            wrong_total += 1
            # 错题本：首次插入 / 重复累加
            cur.execute(
                "INSERT INTO wrong_book (user_id, course_id, question_id, wrong_count, "
                "last_wrong_at, is_redo_correct) VALUES (%s,%s,%s,1,%s,0) "
                "ON DUPLICATE KEY UPDATE wrong_count=wrong_count+1, last_wrong_at=VALUES(last_wrong_at)",
                (uid, COURSE_ID, qid, at))
        return ok

    # ── 1) 三套试卷作答（全班都参加，时间点固定，形成成绩趋势）──
    exam_days = {0: 12, 1: 7, 2: 2}     # 距今天数
    for idx, ex in enumerate(exams):
        d = TODAY - timedelta(days=exam_days[idx])
        for j, qid in enumerate(ex["qids"]):
            at = d + timedelta(minutes=10 * j + random.randint(0, 6))
            do_question(qid, ex["id"], at)

    # ── 2) 单题练习（近 30 天零散做题；能力越高覆盖越全）──
    attempt_prob = 0.40 + 0.42 * ability
    for qid in list(qmeta):
        if random.random() > attempt_prob:
            continue
        at = TODAY - timedelta(days=random.randint(1, 30), hours=random.randint(8, 22),
                               minutes=random.randint(0, 59))
        do_question(qid, None, at)

    # ── 3) 复习二刷（近 7 天，正确率提升幅度随能力递增）──
    review_prob = 0.25 + 0.45 * ability
    review_boost = 0.20 + 0.40 * ability
    for qid in list(qmeta):
        if random.random() > review_prob:
            continue
        at = TODAY - timedelta(days=random.randint(0, 7), hours=random.randint(8, 22))
        do_question(qid, None, at, boost=review_boost)

    # ── 4) 错题订正（订正率随能力提高，订正后作答正确）──
    cur.execute("SELECT id, question_id, last_wrong_at FROM wrong_book "
                "WHERE user_id=%s AND course_id=%s", (uid, COURSE_ID))
    redo_rate = 0.20 + 0.55 * ability
    for w in cur.fetchall():
        if random.random() >= redo_rate:
            continue
        cur.execute("UPDATE wrong_book SET is_redo_correct=1 WHERE id=%s", (w["id"],))
        at = (w["last_wrong_at"] or TODAY) + timedelta(days=random.randint(1, 4),
                                                       hours=random.randint(1, 10))
        if at > TODAY + timedelta(hours=23):
            at = TODAY + timedelta(hours=random.randint(8, 20))
        qid = w["question_id"]
        if qid in qmeta:
            m = qmeta[qid]
            cur.execute(
                "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
                "score, ai_feedback, submitted_at) VALUES (%s,NULL,%s,%s,1,10.0,%s,%s)",
                (uid, qid, m["answer"], feedback_for(True, m["answer"], m["analysis"]), at))
            submitted += 1
            correct_total += 1
            for nid in m["nodes"]:
                node_stat[nid][1] += 1
                node_stat[nid][0] += 1

    # ── 5) 知识点标记：基于作答证据 + 能力，且保证与做题结果自洽 ──
    touched = {}
    for nid, (cor, tot) in node_stat.items():
        touched[nid] = cor / tot if tot else 0.0

    scored = []
    for n in ALL_NODES:
        nid = n["node_id"]
        ev = touched.get(nid)
        if ev is None:
            continue                          # 未接触 → 不写标记
        s = 0.50 * ability + 0.50 * ev + random.uniform(-0.08, 0.08)
        if n["name"] in weak_names:
            s -= 0.20
        scored.append((s, nid))

    n_touch = len(scored)
    k_m = min(0.93, max(0.05, 0.90 * ability - 0.05))
    k_l = 0.10 + 0.15 * (1 - ability)
    n_m = int(n_touch * k_m)
    n_l = int(n_touch * k_l)
    n_u = n_touch - n_m - n_l
    scored.sort(key=lambda x: -x[0])

    mark_plan = {}
    for i, (_s, nid) in enumerate(scored):
        if i < n_m:
            mark_plan[nid] = "mastered"
        elif i < n_m + n_l:
            mark_plan[nid] = "learning"
        else:
            mark_plan[nid] = "unfamiliar"

    for nid, status in mark_plan.items():
        at = TODAY - timedelta(days=random.randint(0, 28), hours=random.randint(8, 22))
        cur.execute(
            "INSERT INTO study_progress (user_id, course_id, node_id, status, exam_scope, updated_at) "
            "VALUES (%s,%s,%s,%s,1,%s) ON DUPLICATE KEY UPDATE status=VALUES(status), "
            "exam_scope=VALUES(exam_scope), updated_at=VALUES(updated_at)",
            (uid, COURSE_ID, nid, status, at))

    # ── 6) knowledge_state（学习状态模型，供个性化学习路径使用）──
    now = datetime.now()
    for nid, status in mark_plan.items():
        ev = touched.get(nid, 0.0)
        tot = node_stat[nid][1]
        mastery = round(min(0.99, max(0.02, 0.55 * ev + 0.45 * ability)), 5)
        confidence = round(min(0.98, 0.20 + 0.80 * min(1.0, tot / 4.0)), 5)
        weak_score = round(1.0 - mastery, 5)
        frustration = round(min(0.9, max(0.0, (1.0 - ev) * 0.55 * (1 - confidence) + 0.05)), 5)
        review_due = round(min(1.0, max(0.0, 0.35 + 0.55 * weak_score)), 5)
        state = {"mastered": "mastered", "learning": "learning"}.get(status, "unknown")
        evidence = {"attempts": tot, "correctRate": round(ev, 4),
                    "wrongCount": tot - node_stat[nid][0], "source": "seed-rebuild"}
        cur.execute(
            "INSERT INTO knowledge_state (user_id,course_id,node_id,mastery,confidence,review_due,"
            "weak_score,frustration,state,evidence_json,model_version,updated_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'mastery-v1',%s) "
            "ON DUPLICATE KEY UPDATE mastery=VALUES(mastery), confidence=VALUES(confidence), "
            "review_due=VALUES(review_due), weak_score=VALUES(weak_score), "
            "frustration=VALUES(frustration), state=VALUES(state), "
            "evidence_json=VALUES(evidence_json), updated_at=VALUES(updated_at)",
            (uid, COURSE_ID, nid, mastery, confidence, review_due, weak_score, frustration,
             state, json.dumps(evidence, ensure_ascii=False), now))

    # ── 7) learning_events（学习事件流：考试交卷 / 单题练习批次）──
    for idx, ex in enumerate(exams):
        d = TODAY - timedelta(days=exam_days[idx])
        nq = len(ex["qids"])
        cur.execute(
            "INSERT INTO learning_events (event_id,user_id,course_id,node_ids,event_type,"
            "value_json,quality,source_version,occurred_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (f"ev_{uuid.uuid4().hex[:30]}", uid, COURSE_ID,
             json.dumps([n for q in ex["qids"] for n in qmeta[q]["nodes"]][:20], ensure_ascii=False),
             "exam_submitted",
             json.dumps({"examId": ex["id"], "title": ex["title"], "questionCount": nq},
                        ensure_ascii=False),
             round(random.uniform(0.3, 0.95), 5), "seed-v1",
             d + timedelta(hours=20, minutes=random.randint(0, 40))))
    for _ in range(random.randint(6, 14)):
        at = TODAY - timedelta(days=random.randint(1, 30), hours=random.randint(8, 22))
        qid = random.choice(list(qmeta))
        m = qmeta[qid]
        cur.execute(
            "INSERT INTO learning_events (event_id,user_id,course_id,node_ids,event_type,"
            "value_json,quality,source_version,occurred_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (f"ev_{uuid.uuid4().hex[:30]}", uid, COURSE_ID,
             json.dumps(m["nodes"], ensure_ascii=False), "practice_submitted",
             json.dumps({"questionId": qid, "difficulty": m["difficulty"]}, ensure_ascii=False),
             round(random.uniform(0.2, 1.0), 5), "seed-v1", at))

    # ── 汇总 ──
    m_cnt = sum(1 for v in mark_plan.values() if v == "mastered")
    l_cnt = sum(1 for v in mark_plan.values() if v == "learning")
    u_cnt = sum(1 for v in mark_plan.values() if v == "unfamiliar")
    scores = []
    for nid, status in mark_plan.items():
        tot = node_stat[nid][1]
        rate = node_stat[nid][0] / tot * 100 if tot else 0.0
        mark = {"mastered": 100, "learning": 50, "unfamiliar": 0}[status]
        scores.append(mark * 0.5 + rate * 0.5)
    fused = round(sum(scores) / max(len(scores), 1), 1)
    rate_all = round(correct_total / max(submitted, 1) * 100, 1)
    return {
        "username": uname, "ability": ability, "persona": persona,
        "mastered": m_cnt, "learning": l_cnt, "unfamiliar": u_cnt,
        "untouched": len(ALL_NODES) - len(mark_plan),
        "submissions": submitted, "correct_rate": rate_all, "fused_mastery": fused,
        "weak": "/".join(weak_groups),
    }


ALL_NODES = []


def main():
    global ALL_NODES
    dry = "--dry-run" in sys.argv
    nodes = load_nodes()
    if not nodes:
        print("Neo4j 中课程 1 无知识点节点，终止。")
        return
    ALL_NODES = nodes
    name2id = {n["name"]: n["node_id"] for n in nodes}
    print(f"知识图谱：课程 {COURSE_ID} 共 {len(nodes)} 个知识点节点")

    conn = pymysql.connect(**MYSQL_CFG)
    cur = conn.cursor()

    # 目标学生 = 已选课的学生，并与画像表匹配
    cur.execute("SELECT u.id, u.username FROM users u JOIN enrollments e ON u.id=e.user_id "
                "WHERE e.course_id=%s AND u.role='student' ORDER BY u.id", (COURSE_ID,))
    enrolled = cur.fetchall()
    prof = {s[0]: s for s in STUDENTS}
    targets = [dict(uid=r["id"], uname=r["username"], ability=prof[r["username"]][1],
                    rate=prof[r["username"]][2], weak=prof[r["username"]][3],
                    persona=prof[r["username"]][4])
               for r in enrolled if r["username"] in prof]
    unknown = [r["username"] for r in enrolled if r["username"] not in prof]
    print(f"目标学生 {len(targets)} 人：{[t['uname'] for t in targets]}")
    if unknown:
        print("  ! 未配置画像的选课学生：", unknown)

    ids = [t["uid"] for t in targets]
    st = cleanup(cur, ids)
    print("清理：", st)

    qmeta = insert_questions(cur, name2id)
    print(f"新增题目 {len(qmeta)} 道，覆盖知识点 {len({n for m in qmeta.values() for n in m['nodes']})} 个")

    exams = build_exams(cur, qmeta)
    print("组卷：", [(e["title"], len(e["qids"]), e["total"]) for e in exams])

    summary = []
    for t in targets:
        s = seed_student(cur, t["uid"], t["uname"], t["ability"], t["rate"],
                         t["weak"], t["persona"], qmeta, exams)
        summary.append(s)
        print(f"  ✓ {s['username']:<4} 掌握{s['mastered']:>2} 学习{s['learning']:>2} "
              f"薄弱{s['unfamiliar']:>2} 未学{s['untouched']:>2} "
              f"做题{s['submissions']:>3} 正确率{s['correct_rate']:>5}% 融合掌握率{s['fused_mastery']:>5}%")

    if dry:
        conn.rollback()
        print("\n[dry-run] 校验通过，已全部回滚，未改动数据库。")
        conn.close()
        return

    conn.commit()

    print("\n" + "=" * 104)
    print(f"{'学生':<6}{'能力':<7}{'已掌握':<8}{'学习中':<8}{'不熟悉':<8}{'未学习':<8}"
          f"{'做题数':<8}{'正确率':<9}{'掌握率':<9}薄弱板块 / 人设")
    print("-" * 104)
    for s in summary:
        print(f"{s['username']:<6}{s['ability']:<7}{s['mastered']:<8}{s['learning']:<8}"
              f"{s['unfamiliar']:<8}{s['untouched']:<8}{s['submissions']:<8}"
              f"{str(s['correct_rate']) + '%':<9}{str(s['fused_mastery']) + '%':<9}"
              f"{s['weak']}｜{s['persona']}")
    print("=" * 104)
    for label, sql, args in [
        ("题目总数", "SELECT COUNT(*) n FROM questions WHERE course_id=%s", (COURSE_ID,)),
        ("题目标签", "SELECT COUNT(*) n FROM question_kp_tags t JOIN questions q ON q.id=t.question_id "
                     "WHERE q.course_id=%s", (COURSE_ID,)),
        ("试卷数", "SELECT COUNT(*) n FROM exams WHERE course_id=%s", (COURSE_ID,)),
        ("试卷题目", "SELECT COUNT(*) n FROM exam_questions eq JOIN exams e ON e.id=eq.exam_id "
                     "WHERE e.course_id=%s", (COURSE_ID,)),
        ("作答记录", "SELECT COUNT(*) n FROM submissions s JOIN questions q ON q.id=s.question_id "
                     "WHERE q.course_id=%s", (COURSE_ID,)),
        ("错题本", "SELECT COUNT(*) n FROM wrong_book WHERE course_id=%s", (COURSE_ID,)),
        ("知识点标记", "SELECT COUNT(*) n FROM study_progress WHERE course_id=%s", (COURSE_ID,)),
        ("学习状态", "SELECT COUNT(*) n FROM knowledge_state WHERE course_id=%s", (COURSE_ID,)),
        ("学习事件", "SELECT COUNT(*) n FROM learning_events WHERE course_id=%s", (COURSE_ID,)),
    ]:
        cur.execute(sql, args)
        print(f"  {label:<10}{cur.fetchone()['n']}")
    conn.close()


if __name__ == "__main__":
    main()
