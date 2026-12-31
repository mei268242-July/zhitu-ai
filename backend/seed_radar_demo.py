"""一次性脚本：为课程 course_id=1 导入演示数据，丰富「知识领域掌握度图谱」(雷达图)。

目标：当前课程 1 只有 1 个章节(网络层)且 0 个节，雷达图只有 1 条轴线，无法呈现蜘蛛网状效果。
本脚本为课程 1 新增 6 个章节(含各 1 个节)，每节 3 个知识点节点，并为学生 user_id=2
写入 study_progress 与做题记录(submissions)，使雷达图呈现 7 条轴线、掌握率从低到高分布的多边形。

仅 INSERT，幂等：已存在则跳过。回滚：
  DELETE FROM study_progress WHERE user_id=2 AND course_id=1 AND node_id LIKE 'demo_radar_%';
  DELETE FROM question_kp_tags WHERE question_id IN (SELECT id FROM questions WHERE course_id=1 AND stem LIKE '【雷达演示】%');
  DELETE FROM submissions WHERE user_id=2 AND question_id IN (SELECT id FROM questions WHERE course_id=1 AND stem LIKE '【雷达演示】%');
  DELETE FROM questions WHERE course_id=1 AND stem LIKE '【雷达演示】%';
  DELETE FROM chapter_sections WHERE course_id=1 AND title LIKE '【雷达演示】%';
  (Neo4j) MATCH (n:KnowledgeNode {course_id:1}) WHERE n.node_id STARTS WITH 'demo_radar_' DELETE n;
"""
import sys, os, random
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mysql_client import get_connection
from neo4j_client import _get_driver

DB = dict(host='127.0.0.1', port=3306, user='root', password='123456',
          database='a10_knowledge_graph', charset='utf8mb4',
          cursorclass=__import__('pymysql').cursors.DictCursor)
UID = 2
COURSE = 1
random.seed(20260818)

# 新增章节与知识点：(章节名, [(知识点名, 标记状态, 正确率目标%)])
CHAPTERS = [
    ("物理层", [
        ("信道与带宽", "mastered", 80),
        ("调制与编码", "mastered", 80),
        ("传输介质", "mastered", 80),
    ]),
    ("数据链路层", [
        ("帧结构与封装", "mastered", 50),
        ("差错检测与控制", "mastered", 50),
        ("MAC 地址与 ARP", "mastered", 50),
    ]),
    ("传输层", [
        ("TCP 可靠传输", "learning", 70),
        ("拥塞控制", "learning", 70),
        ("UDP 与端口", "learning", 70),
    ]),
    ("会话层", [
        ("会话建立与释放", "learning", 30),
        ("会话同步管理", "learning", 30),
        ("会话令牌管理", "learning", 30),
    ]),
    ("表示层", [
        ("数据加密", "learning", 0),
        ("数据压缩", "learning", 0),
        ("格式转换", "learning", 0),
    ]),
    ("应用层", [
        ("HTTP 协议", "unfamiliar", 24),
        ("DNS 解析", "unfamiliar", 24),
        ("电子邮件协议", "unfamiliar", 24),
    ]),
]

MARK = {"mastered": 100, "learning": 50, "unfamiliar": 0}

def conn():
    return __import__('pymysql').connect(**DB)

def main():
    driver = _get_driver()
    # 幂等检查
    with driver.session() as s:
        r = s.run("MATCH (n:KnowledgeNode {course_id:$c, node_id:'demo_radar_phys_1'}) RETURN count(n) AS c", c=COURSE)
        if r.single()["c"] > 0:
            print("[seed_radar_demo] 演示数据已存在，跳过。")
            return

    c = conn(); cur = c.cursor()
    today = datetime.now()
    added_ch = added_nodes = added_sp = added_sub = 0

    for ch_title, kps in CHAPTERS:
        # 章
        cur.execute(
            "INSERT INTO chapter_sections (course_id, parent_id, title, order_num) VALUES (%s, NULL, %s, %s)",
            (COURSE, "【雷达演示】" + ch_title, added_ch + 10),
        )
        chapter_id = cur.lastrowid
        # 节
        cur.execute(
            "INSERT INTO chapter_sections (course_id, parent_id, title, order_num) VALUES (%s, %s, %s, %s)",
            (COURSE, chapter_id, "【雷达演示】" + ch_title + "·基础", 1),
        )
        section_id = cur.lastrowid
        added_ch += 1

        for idx, (kp_name, status, cr_target) in enumerate(kps, start=1):
            nid = f"demo_radar_{ch_title}_{idx}"
            # Neo4j 节点
            with driver.session() as s:
                s.run(
                    "MERGE (n:KnowledgeNode {course_id:$c, node_id:$nid}) "
                    "SET n.name=$name, n.type='概念', n.chapter_id=$chapter_id, "
                    "n.course_id=$c, n.description=$desc",
                    c=COURSE, nid=nid, name=kp_name, chapter_id=str(section_id),
                    desc=f"{kp_name}（演示知识点）",
                )
            added_nodes += 1

            # study_progress（幂等：唯一键忽略重复）
            days_ago = random.randint(1, 30)
            cur.execute(
                "INSERT IGNORE INTO study_progress (user_id, course_id, node_id, status, exam_scope, updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (UID, COURSE, nid, status, 1, today - timedelta(days=days_ago)),
            )
            added_sp += 1

            # 题目 + 知识点标签
            cur.execute(
                "INSERT INTO questions (course_id, type, stem, options, answer, analysis, difficulty, source, created_by) "
                "VALUES (%s,'choice',%s,%s,'A','演示解析','medium','import',%s)",
                (COURSE, "【雷达演示】" + kp_name + " 相关题目",
                 '["A.正确", "B.错误", "C.不确定", "D.以上都不对"]', UID),
            )
            qid = cur.lastrowid
            cur.execute(
                "INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s, %s)",
                (qid, nid),
            )

            # 做题记录：N 次，correct 比例按 cr_target
            N = 4
            n_correct = round(cr_target / 100.0 * N)
            for i in range(N):
                is_correct = i < n_correct
                sub_at = today - timedelta(days=random.randint(0, 35), hours=random.randint(0, 23))
                cur.execute(
                    "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, score, submitted_at) "
                    "VALUES (%s, NULL, %s, %s, %s, %s, %s)",
                    (UID, qid, 'A' if is_correct else 'B', 1 if is_correct else 0,
                     100.0 if is_correct else 0.0, sub_at),
                )
                added_sub += 1

    c.commit(); c.close()
    driver.close()
    print(f"[seed_radar_demo] 完成：新增章节 {added_ch} 个、知识点节点 {added_nodes} 个、study_progress {added_sp} 条、submissions {added_sub} 条。")

if __name__ == '__main__':
    main()


