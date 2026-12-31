"""
班级演示数据生成脚本（多学生 + 考试 + 小题作答，形成能力分层）。

用途：为「新房间」功能线提供数据地基——
  - 多学生分层 → 分层教学 / 班级对比 / 成长档案
  - 考试 + 小题作答 → 试卷分析（得分率/难度区分度）

数据设计：
  - 8 名演示学生（stu01~stu08），按能力分三档：高(2)/中(3)/低(3)
  - 2 场考试（期中/期末），每场 10 题，每题 10 分
  - 20 道题覆盖 7 个章节（网络层/物理层/数据链路层/传输层/会话层/表示层/应用层）
  - 每个学生对每题作答（is_correct 按能力×题目难度分布），并写入 study_progress + wrong_book

回滚：DELETE FROM users WHERE username LIKE 'stu0%';
      DELETE FROM exams WHERE title LIKE '【班级演示】%';
      （questions/submissions 按 course_id=1 且 created 本脚本的 question 前缀过滤）
"""
import random
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mysql_client import get_connection

random.seed(42)

COURSE_ID = 1
TEACHER_ID = 1  # admin

# 7 章 → 节点列表（node_id 与 Neo4j KnowledgeNode 一一对应）
CHAPTER_NODES = {
    "网络层": [
        "网络层核心功能", "网络层服务模型本质", "网络层协议边界与典型协议归属",
        "协议", "IPv4首部结构与标志位", "IPv6与网络层分片机制",
    ],
    "物理层": ["demo_radar_物理层_1", "demo_radar_物理层_2", "demo_radar_物理层_3"],
    "数据链路层": ["demo_radar_数据链路层_1", "demo_radar_数据链路层_2", "demo_radar_数据链路层_3"],
    "传输层": ["demo_radar_传输层_1", "demo_radar_传输层_2", "demo_radar_传输层_3"],
    "会话层": ["demo_radar_会话层_1", "demo_radar_会话层_2", "demo_radar_会话层_3"],
    "表示层": ["demo_radar_表示层_1", "demo_radar_表示层_2", "demo_radar_表示层_3"],
    "应用层": ["demo_radar_应用层_1", "demo_radar_应用层_2", "demo_radar_应用层_3"],
}
ALL_NODES = [n for nodes in CHAPTER_NODES.values() for n in nodes]

# 学生能力分档：(name_prefix, 数量, 掌握率区间, 考试正确率区间)
STUDENT_TIERS = [
    ("stu", 2, (0.82, 0.95), (0.78, 0.92)),   # 高分层
    ("stu", 3, (0.55, 0.75), (0.52, 0.76)),   # 中分层
    ("stu", 3, (0.25, 0.45), (0.24, 0.48)),   # 低分层
]

def main():
    conn = get_connection()
    cur = conn.cursor()

    # ── 1. 清理旧演示数据（幂等；精确匹配 stu+数字，避免误删 "student"）──
    DEMO_RE = "^stu[0-9]+$"
    cur.execute("DELETE FROM enrollments WHERE user_id IN (SELECT id FROM users WHERE username REGEXP %s)", (DEMO_RE,))
    cur.execute("DELETE FROM study_progress WHERE user_id IN (SELECT id FROM users WHERE username REGEXP %s)", (DEMO_RE,))
    cur.execute("DELETE FROM wrong_book WHERE user_id IN (SELECT id FROM users WHERE username REGEXP %s)", (DEMO_RE,))
    cur.execute("DELETE FROM submissions WHERE user_id IN (SELECT id FROM users WHERE username REGEXP %s)", (DEMO_RE,))
    cur.execute("DELETE FROM users WHERE username REGEXP %s", (DEMO_RE,))
    cur.execute("DELETE FROM exam_questions WHERE exam_id IN (SELECT id FROM exams WHERE title LIKE '【班级演示】%')")
    cur.execute("DELETE FROM submissions WHERE exam_id IN (SELECT id FROM exams WHERE title LIKE '【班级演示】%')")
    cur.execute("DELETE FROM exams WHERE title LIKE '【班级演示】%'")
    conn.commit()
    print("已清理旧演示数据")

    # ── 2. 造学生 + 选课 ──
    student_ids = []
    seq = 1
    for _prefix, cnt, mastery_rng, correct_rng in STUDENT_TIERS:
        for _ in range(cnt):
            uname = f"stu{seq:02d}"
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, 'student')",
                (uname, "123456"),
            )
            uid = cur.lastrowid
            cur.execute(
                "INSERT INTO enrollments (user_id, course_id) VALUES (%s, %s) "
                "ON DUPLICATE KEY UPDATE user_id=user_id",
                (uid, COURSE_ID),
            )
            student_ids.append((uid, uname, mastery_rng, correct_rng))
            seq += 1
    conn.commit()
    print(f"已创建 {len(student_ids)} 名学生")

    # ── 3. 造题目（20 道，覆盖 7 章，含难度）──
    # 每章出 2~3 题；题目按难度分布（easy/medium/hard），用于试卷分析
    question_templates = []
    q_seq = 1
    for chapter, nodes in CHAPTER_NODES.items():
        for i, node in enumerate(nodes):
            # 每章前 2 题入题库（覆盖更多知识点）；难度轮转
            if i >= 3:
                continue
            diff = ["easy", "medium", "hard"][q_seq % 3]
            stem = f"【{chapter}】关于「{node}」的典型题目（演示 #{q_seq}）"
            question_templates.append((chapter, node, diff, stem, q_seq))
            q_seq += 1

    question_ids = []  # (question_id, node_id, difficulty)
    for chapter, node, diff, stem, seqn in question_templates:
        cur.execute(
            "INSERT INTO questions (course_id, type, stem, options, answer, analysis, difficulty, source, created_by) "
            "VALUES (%s, 'choice', %s, %s, %s, %s, %s, 'manual', %s)",
            (COURSE_ID, stem, '["A. 正确","B. 错误","C. 不确定","D. 均不对"]', "A", "演示解析", diff, TEACHER_ID),
        )
        qid = cur.lastrowid
        cur.execute(
            "INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s, %s)",
            (qid, node),
        )
        question_ids.append((qid, node, diff))
    conn.commit()
    print(f"已创建 {len(question_ids)} 道题")

    # ── 4. 造 2 场考试 + 组卷 ──
    exam_ids = []
    for exam_name, q_slice in [("期中考试", question_ids[:10]), ("期末考试", question_ids[10:])]:
        title = f"【班级演示】{exam_name}"
        cur.execute(
            "INSERT INTO exams (course_id, title, total_score, status, created_by) "
            "VALUES (%s, %s, 100, 'published', %s)",
            (COURSE_ID, title, TEACHER_ID),
        )
        eid = cur.lastrowid
        exam_ids.append(eid)
        for order, (qid, _node, _diff) in enumerate(q_slice):
            cur.execute(
                "INSERT INTO exam_questions (exam_id, question_id, score, order_num) VALUES (%s, %s, 10, %s)",
                (eid, qid, order + 1),
            )
    conn.commit()
    print(f"已创建 2 场考试 (exam_id={exam_ids})")

    # ── 5. 造作答 + study_progress + wrong_book（按能力分层）──
    diff_factor = {"easy": 1.15, "medium": 1.0, "hard": 0.8}
    total_subs = 0
    for uid, uname, (m_lo, m_hi), (c_lo, c_hi) in student_ids:
        ability = random.uniform((m_lo + m_hi) / 2, m_hi)  # 该生能力系数（用于掌握率）
        # 5.1 study_progress：按能力决定每个节点的状态
        node_pool = ALL_NODES[:]
        random.shuffle(node_pool)
        n = len(node_pool)
        n_mastered = int(n * ability)
        n_learning = int(n * (1 - ability) * 0.6)
        n_unfamiliar = int(n * (1 - ability) * 0.4)
        status_map = {}
        for i, node in enumerate(node_pool):
            if i < n_mastered:
                status_map[node] = "mastered"
            elif i < n_mastered + n_learning:
                status_map[node] = "learning"
            elif i < n_mastered + n_learning + n_unfamiliar:
                status_map[node] = "unfamiliar"
            else:
                status_map[node] = None  # 从未接触，不写记录
        for node, status in status_map.items():
            if status:
                cur.execute(
                    "INSERT INTO study_progress (user_id, course_id, node_id, status) "
                    "VALUES (%s, %s, %s, %s) ON DUPLICATE KEY UPDATE status=VALUES(status)",
                    (uid, COURSE_ID, node, status),
                )
        # 5.2 考试作答
        correct_rate = random.uniform(c_lo, c_hi)
        for eid in exam_ids:
            cur.execute("SELECT question_id FROM exam_questions WHERE exam_id=%s ORDER BY order_num", (eid,))
            exam_qids = [r["question_id"] for r in cur.fetchall()]
            for qid in exam_qids:
                # 查该题难度
                diff = next((d for _q, _n, d in question_ids if _q == qid), "medium")
                p_correct = min(0.97, max(0.03, correct_rate * diff_factor[diff]))
                is_correct = random.random() < p_correct
                cur.execute(
                    "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, score) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (uid, eid, qid, "A", is_correct, 10.0 if is_correct else 0.0),
                )
                total_subs += 1
                if not is_correct:
                    # 错题本
                    node = next((_n for _q, _n, _d in question_ids if _q == qid), "")
                    cur.execute(
                        "INSERT INTO wrong_book (user_id, course_id, question_id, wrong_count, is_redo_correct) "
                        "VALUES (%s, %s, %s, 1, FALSE) "
                        "ON DUPLICATE KEY UPDATE wrong_count=wrong_count+1",
                        (uid, COURSE_ID, qid),
                    )
    conn.commit()
    print(f"已写入 {total_subs} 条作答记录（含错题本）")

    # ── 6. 汇总 ──
    cur.execute("SELECT COUNT(*) n FROM users WHERE username REGEXP '^stu[0-9]+$'")
    print("演示学生数:", cur.fetchone()['n'])
    cur.execute("SELECT COUNT(*) n FROM exams WHERE title LIKE '【班级演示】%'")
    print("演示考试数:", cur.fetchone()['n'])
    conn.close()
    print("=== 造数完成 ===")


if __name__ == "__main__":
    main()


