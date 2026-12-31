"""一次性脚本：为已选课学生(user_id=2)补造真实可演示的学习行为数据。
仅 INSERT，不删除任何已有数据；如需回滚：
  DELETE FROM study_progress WHERE user_id=2;
  DELETE FROM submissions WHERE user_id=2;
  DELETE FROM wrong_book WHERE user_id=2;
"""
import sys, os, random, pymysql
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from neo4j_client import get_all_nodes  # 节点元数据（node_id）在 Neo4j

DB = dict(host='127.0.0.1', port=3306, user='root', password='123456',
          database='a10_knowledge_graph', charset='utf8mb4',
          cursorclass=pymysql.cursors.DictCursor)
UID = 2  # 已选课学生

random.seed(20260816)

def conn():
    return pymysql.connect(**DB)

def seed_course(course_id):
    nodes = get_all_nodes(course_id)
    node_ids = [n.get('id') for n in nodes if n.get('id')]
    if not node_ids:
        print(f"[course {course_id}] 无知识点，跳过"); return
    print(f"[course {course_id}] 知识点数={len(node_ids)}")

    c = conn(); cur = c.cursor()
    # 只在完全为空时补造，避免重复
    cur.execute("SELECT COUNT(*) c FROM study_progress WHERE user_id=%s AND course_id=%s", (UID, course_id))
    if cur.fetchone()['c'] > 0:
        print(f"[course {course_id}] study_progress 已存在，跳过"); c.close(); return

    today = datetime.now()
    # 1) study_progress：70% 精通 / 20% 学习中 / 10% 未掌握
    for i, nid in enumerate(node_ids):
        r = i % 10
        status = 'mastered' if r < 7 else ('learning' if r < 9 else 'unfamiliar')
        days_ago = random.randint(1, 30)
        cur.execute(
            "INSERT INTO study_progress (user_id, course_id, node_id, status, exam_scope, updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (UID, course_id, nid, status, 1, today - timedelta(days=days_ago))
        )
    c.commit()
    print(f"[course {course_id}] study_progress={len(node_ids)} 已写入")

    # 2) submissions：约 45 次作答，分布在近 6 周，正确率约 75%
    cur.execute("SELECT COUNT(*) c FROM submissions WHERE user_id=%s AND course_id=%s", (UID, course_id))
    have_sub = cur.fetchone()['c'] > 0
    cur.execute("SELECT id FROM questions WHERE course_id=%s", (course_id,))
    qids = [r['id'] for r in cur.fetchall()]
    cur.execute("SELECT id FROM exams LIMIT 1")
    er = cur.fetchone()
    exam_id = er['id'] if er else None
    if (not have_sub) and qids and exam_id:
        for k in range(45):
            qid = random.choice(qids)
            is_correct = 1 if random.random() < 0.75 else 0
            weeks_ago = random.randint(0, 5)
            days_ago = weeks_ago * 7 + random.randint(0, 6)
            sub_at = today - timedelta(days=days_ago, hours=random.randint(0, 23))
            cur.execute(
                "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, score, submitted_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (UID, exam_id, qid, 'A' if is_correct else 'B', is_correct, 100.0 if is_correct else 0.0, sub_at)
            )
        c.commit()
        print(f"[course {course_id}] submissions=45 已写入")
    else:
        print(f"[course {course_id}] 跳过 submissions（have={have_sub} qids={len(qids)} exam_id={exam_id}）")

    # 3) wrong_book：取 question_kp_tags 中属于本课程节点的题，造高频错题（按 question_id 去重，INSERT IGNORE 防重复）
    cur.execute("SELECT COUNT(*) c FROM wrong_book WHERE user_id=%s AND course_id=%s", (UID, course_id))
    if cur.fetchone()['c'] == 0:
        cur.execute("SELECT question_id, node_id FROM question_kp_tags")
        seen = set(); tagmap = []
        for r in cur.fetchall():
            if r['node_id'] in node_ids and r['question_id'] not in seen:
                seen.add(r['question_id']); tagmap.append((r['question_id'], r['node_id']))
        random.shuffle(tagmap)
        for qid, nid in tagmap[:4]:
            wc = random.randint(1, 3)
            lw = today - timedelta(days=random.randint(1, 20), hours=random.randint(0, 23))
            cur.execute(
                "INSERT IGNORE INTO wrong_book (user_id, course_id, question_id, wrong_count, last_wrong_at, is_redo_correct) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (UID, course_id, qid, wc, lw, 0)
            )
        c.commit()
        print(f"[course {course_id}] wrong_book={min(4, len(tagmap))} 已写入")
    else:
        print(f"[course {course_id}] 跳过 wrong_book（已存在）")
    c.close()

if __name__ == '__main__':
    for cid in (1, 2):
        try:
            seed_course(cid)
        except Exception as e:
            print(f"[course {cid}] 失败: {e}")
    print("DONE")


