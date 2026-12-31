"""
MySQL 业务数据库操作
存储四类业务数据：用户、课程、学习进度（双写）、聊天记录
"""
import pymysql
import random
import string
import json
from config import (
    MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE
)


def get_connection():
    """获取 MySQL 连接"""
    return pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )


# ================================================================
# 用户
# ================================================================

def create_user(username: str, password_hash: str, role: str = "student") -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                (username, password_hash, role)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_user_by_username(username: str) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE username = %s", (username,))
            return cur.fetchone()
    finally:
        conn.close()


def get_user_by_id(user_id: int) -> dict:
    """根据 ID 查询用户（JWT 鉴权依赖用）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
            return cur.fetchone()
    finally:
        conn.close()


# ================================================================
# 课程
# ================================================================

def create_course(name: str, teacher_id: int, description: str = "",
                  dify_kb_id: str = "") -> int:
    """创建新课程，自动生成 6 位课程码"""
    code = ''.join(random.choices(string.digits, k=6))
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO courses (name, teacher_id, description, course_code, dify_kb_id)
                   VALUES (%s, %s, %s, %s, %s)""",
                (name, teacher_id, description, code, dify_kb_id)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_course_kb_id(course_id: int) -> str:
    """获取课程的 Dify 知识库 ID（调用问答工作流时必需）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT dify_kb_id FROM courses WHERE id = %s", (course_id,))
            row = cur.fetchone()
            return row["dify_kb_id"] if row else ""
    finally:
        conn.close()


def get_course_by_code(course_code: str) -> dict:
    """通过课程码查找课程"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM courses WHERE course_code = %s", (course_code,))
            return cur.fetchone()
    finally:
        conn.close()


def enroll_student(user_id: int, course_id: int) -> bool:
    """学生加入课程，记录选课关系"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT IGNORE INTO enrollments (user_id, course_id) VALUES (%s, %s)",
                (user_id, course_id)
            )
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def get_student_courses(user_id: int) -> list:
    """查询学生已加入的所有课程"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT c.id, c.name, c.description, c.course_code,
                          c.node_count, c.student_count, c.created_at,
                          COALESCE((
                              SELECT ROUND(
                                  SUM(sp.status = 'mastered') / NULLIF(c.node_count, 0) * 100,
                                  1
                              )
                              FROM study_progress sp
                              WHERE sp.user_id = e.user_id AND sp.course_id = c.id
                          ), 0) AS progress
                   FROM courses c
                   INNER JOIN enrollments e ON c.id = e.course_id
                   WHERE e.user_id = %s
                   ORDER BY e.enrolled_at DESC""",
                (user_id,)
            )
            courses = list(cur.fetchall())
        # Published graph IDs define the current curriculum. Old learning IDs
        # remain recoverable history, but must not inflate displayed progress.
        from neo4j_client import get_graph_with_progress
        for course in courses:
            nodes = get_graph_with_progress(user_id, course['id'])['nodes']
            course['node_count'] = len(nodes)
            course['progress'] = round(sum(n.get('mastery') == 'mastered' for n in nodes) / len(nodes) * 100, 1) if nodes else 0
            with conn.cursor() as cur:
                cur.execute('SELECT COUNT(*) AS count FROM enrollments WHERE course_id=%s', (course['id'],))
                course['student_count'] = cur.fetchone()['count']
        return courses
    finally:
        conn.close()


def update_course_node_count(course_id: int, node_count: int):
    """更新课程节点计数"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE courses SET node_count = %s WHERE id = %s",
                (node_count, course_id)
            )
            conn.commit()
    finally:
        conn.close()


# ================================================================
# 文件名解析（自动识别章节/节）
# ================================================================

import re
import os

# 中文数字映射
_CN_NUM_MAP = {
    '一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
    '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
    '十一': 11, '十二': 12, '十三': 13, '十四': 14, '十五': 15,
    '十六': 16, '十七': 17, '十八': 18, '十九': 19, '二十': 20,
}


def _parse_chinese_number(text: str) -> int:
    """将中文数字字符串转为整数，如 '一'→1, '十二'→12"""
    return _CN_NUM_MAP.get(text, None)


def _extract_number_for_sort(text: str) -> tuple:
    """
    从文本中提取排序用的数字元组。
    支持: 第一章→(1,), 第一节→(1,), 1.1→(1,1), ch1_sec2→(1,2)
    返回用于排序的比较键
    """
    # 尝试中文数字: 第X章 / 第X节
    m = re.match(r'第([一二三四五六七八九十]+)章', text)
    if m:
        num = _parse_chinese_number(m.group(1))
        if num is not None:
            return (num,)
    m = re.match(r'第([一二三四五六七八九十]+)节', text)
    if m:
        num = _parse_chinese_number(m.group(1))
        if num is not None:
            return (num,)

    # 尝试阿拉伯数字: 1.1 / 1-2 / ch1_sec2
    nums = re.findall(r'\d+', text)
    if nums:
        return tuple(int(n) for n in nums)

    # 无法解析则放到最后
    return (9999,)


def parse_filename(filename: str) -> dict:
    """
    从文件名中解析章节/节信息。
    返回: {"chapter_title": str|None, "section_title": str|None, "sort_key": tuple}

    支持格式：
    - "第一章 xxx.pdf" → chapter="第一章"
    - "第一章第一节 xxx.pdf" → chapter="第一章", section="第一节"
    - "第1章 xxx.pdf" → chapter="第1章"
    - "1.1 xxx.pdf" → chapter="1", section="1.1" (只有一段数字视作章)
    - "ch1_sec1 xxx.pdf" → chapter="ch1", section="sec1"
    - "第1章第1节 xxx.pdf" → chapter="第1章", section="第1节"
    """
    # 去掉扩展名
    name = os.path.splitext(filename)[0].strip()

    chapter_title = None
    section_title = None

    # 模式1: "第X章第Y节" 或 "第X章 第Y节"
    m = re.match(r'(第[一二三四五六七八九十\d]+章)\s*(第[一二三四五六七八九十\d]+节)', name)
    if m:
        chapter_title = m.group(1)
        section_title = m.group(2)
    else:
        # 模式2: "第X章" 开头
        m = re.match(r'(第[一二三四五六七八九十\d]+章)', name)
        if m:
            chapter_title = m.group(1)
            rest = name[m.end():].strip()
            # 剩余部分看是否包含 "第X节"
            sm = re.search(r'(第[一二三四五六七八九十\d]+节)', rest)
            if sm:
                section_title = sm.group(1)
            elif rest:
                # 文件名本身包含章节名称时保留完整标题，例如：
                # “第二章 物理层.pdf” -> “第二章 物理层”。
                chapter_title = f"{chapter_title} {rest}".strip()

    # 模式3: 数字点号格式 "1.1 xxx" 或 "1-1 xxx"
    if chapter_title is None:
        m = re.match(r'(\d+)[\.\-](\d+)', name)
        if m:
            chapter_title = f"第{m.group(1)}章"
            section_title = f"第{m.group(2)}节"

    # 模式4: "chX_secY" 或 "chX secY"
    if chapter_title is None:
        m = re.match(r'ch(\d+)[_\s]sec(\d+)', name, re.IGNORECASE)
        if m:
            chapter_title = f"第{m.group(1)}章"
            section_title = f"第{m.group(2)}节"

    # 模式5: 纯数字开头（如 "1 xxx"），视作章
    if chapter_title is None:
        m = re.match(r'(\d+)', name)
        if m:
            chapter_title = f"第{m.group(1)}章"

    sort_key = _extract_number_for_sort(chapter_title or name)

    return {
        "chapter_title": chapter_title,
        "section_title": section_title,
        "sort_key": sort_key,
    }


# ================================================================
# 文档记录
# ================================================================

def save_document_record(course_id: int, filename: str,
                          file_type: str, file_path: str,
                          quality_report: dict = None,
                          workflow_stats: dict = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO documents
                   (course_id, filename, file_type, file_path, quality_score,
                    needs_review, quality_report, workflow_stats)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    course_id, filename, file_type, file_path,
                    (quality_report or {}).get("score"),
                    not (quality_report or {}).get("pass", False),
                    json.dumps(quality_report or {}, ensure_ascii=False),
                    json.dumps(workflow_stats or {}, ensure_ascii=False),
                )
            )
            document_id = cur.lastrowid
            conn.commit()
            return document_id
    finally:
        conn.close()


def get_document_records(course_id: int) -> list:
    """查询课程所有上传文档记录"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, course_id, filename, file_type, file_path,
                          quality_score, needs_review, quality_report, workflow_stats,
                          uploaded_at
                   FROM documents
                   WHERE course_id = %s
                   ORDER BY uploaded_at DESC""",
                (course_id,)
            )
            return list(cur.fetchall())
    finally:
        conn.close()


def delete_document_record(doc_id: int) -> bool:
    """删除文档记录"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def clear_course_document_records(course_id: int) -> list[str]:
    """删除课程的全部上传记录，并返回需要从磁盘清理的文件路径。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT file_path FROM documents WHERE course_id = %s", (course_id,))
            file_paths = [row["file_path"] for row in cur.fetchall() if row.get("file_path")]
            cur.execute("DELETE FROM documents WHERE course_id = %s", (course_id,))
            conn.commit()
            return file_paths
    finally:
        conn.close()


def clear_course_chapters(course_id: int) -> int:
    """删除课程全部章/节及其教学日志，返回删除的目录条目数。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM chapter_sections WHERE course_id = %s", (course_id,))
            chapter_ids = [row["id"] for row in cur.fetchall()]
            if chapter_ids:
                placeholders = ",".join(["%s"] * len(chapter_ids))
                cur.execute(
                    f"DELETE FROM teaching_log WHERE chapter_id IN ({placeholders}) "
                    f"OR section_id IN ({placeholders})",
                    chapter_ids + chapter_ids,
                )
            # parent_id 外键为 SET NULL；显式先删子级可兼容旧数据库约束。
            cur.execute(
                "DELETE FROM chapter_sections WHERE course_id = %s AND parent_id IS NOT NULL",
                (course_id,),
            )
            deleted = cur.rowcount
            cur.execute(
                "DELETE FROM chapter_sections WHERE course_id = %s",
                (course_id,),
            )
            deleted += cur.rowcount
            conn.commit()
            return deleted
    finally:
        conn.close()


# ================================================================
# 学习进度（双写的 MySQL 侧）
# ================================================================

def save_study_progress(user_id: int, course_id: int,
                         node_id: str, status: str, exam_scope: bool):
    """
    保存学习进度（与 neo4j_client.mark_mastery 同步调用，保持双写一致）
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO study_progress
                   (user_id, course_id, node_id, status, exam_scope)
                   VALUES (%s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE
                   status = %s, exam_scope = %s, updated_at = NOW()""",
                (user_id, course_id, node_id, status, exam_scope,
                 status, exam_scope)
            )
            conn.commit()
    finally:
        conn.close()


def batch_save_progress(user_id: int, course_id: int,
                         markings: list) -> int:
    """批量保存标记 [{node_id, status, exam_scope}, ...]"""
    saved = 0
    for m in markings:
        save_study_progress(
            user_id, course_id,
            m["node_id"], m["status"], m.get("exam_scope", False)
        )
        saved += 1
    return saved


def _resolve_node_names(course_id: int, node_ids) -> dict:
    """node_id → 知识点名称，查不到时回退原 ID。

    学生画像（学习记录）必须给名称：模型拿到纯 node_id 会输出「****（未掌握）」
    并声明"只能看到内部标识"，学生完全看不懂。
    """
    ids = [str(n) for n in (node_ids or []) if n]
    if not ids:
        return {}
    try:
        # 延迟 import：neo4j_client 在模块级已 import 本模块，避免循环依赖
        from neo4j_client import get_node_names
        names = get_node_names(course_id, ids)
    except Exception:
        names = {}
    return {nid: (names.get(nid) or nid) for nid in ids}


def get_study_progress_summary(user_id: int, course_id: int) -> str:
    """获取学习进度摘要文本（给智能问答当学生画像用）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT node_id, status, exam_scope, updated_at
                   FROM study_progress
                   WHERE user_id = %s AND course_id = %s
                   ORDER BY updated_at DESC LIMIT 10""",
                (user_id, course_id)
            )
            rows = cur.fetchall()

        if not rows:
            return "暂无学习记录"

        status_cn = {
            "mastered": "完全掌握", "proficient": "熟练", "basic": "基本掌握",
            "aware": "了解", "learning": "基本掌握", "unfamiliar": "未学习",
        }
        # 用知识点名称而不是 node_id：模型要照着写回答，给 ID 只会得到「****（未掌握）」
        name_by_id = _resolve_node_names(course_id, [r["node_id"] for r in rows])
        parts = [
            f"{name_by_id.get(r['node_id'], r['node_id'])}({status_cn.get(r['status'], r['status'])})"
            for r in rows
        ]
        return "最近学习：" + "、".join(parts)
    finally:
        conn.close()


def get_user_memory(user_id: int, course_id: int) -> str:
    """
    获取用户完整学习记忆文本（发给 Dify 工作流3 用）

    包含：学习统计 + 最近学习记录
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 统计数据
            cur.execute(
                """SELECT
                    COUNT(*) AS total_marked,
                    SUM(CASE WHEN status = 'mastered' THEN 1 ELSE 0 END) AS mastered_count,
                    SUM(CASE WHEN status = 'unfamiliar' AND exam_scope = 1 THEN 1 ELSE 0 END) AS weak_count
                   FROM study_progress
                   WHERE user_id = %s AND course_id = %s""",
                (user_id, course_id)
            )
            stats = cur.fetchone()

            # 最近学习记录
            cur.execute(
                """SELECT node_id, status, updated_at
                   FROM study_progress
                   WHERE user_id = %s AND course_id = %s
                   ORDER BY updated_at DESC LIMIT 10""",
                (user_id, course_id)
            )
            recent = cur.fetchall()

        status_cn = {
            "mastered": "完全掌握", "proficient": "熟练", "basic": "基本掌握",
            "aware": "了解", "learning": "基本掌握", "unfamiliar": "未学习",
        }
        # 同上：学习记录一律用知识点名称，避免模型只能写「****（未掌握）」
        name_by_id = _resolve_node_names(course_id, [r["node_id"] for r in recent])
        recent_text = ", ".join(
            f"{name_by_id.get(r['node_id'], r['node_id'])}({status_cn.get(r['status'], r['status'])})"
            for r in recent
        )
        memory = (
            f"学习统计：已标记 {stats['total_marked']} 个知识点，"
            f"已掌握 {stats['mastered_count']} 个，"
            f"薄弱 {stats['weak_count']} 个。\n"
            f"最近学习：{recent_text}"
        )
        return memory
    finally:
        conn.close()


# ================================================================
# 聊天记录
# ================================================================

def save_chat(user_id: int, course_id: int, question: str,
              answer: str, mode: str = "normal", topic_tag: str = None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chat_history (user_id, course_id, question, answer, mode, topic_tag)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (user_id, course_id, question, answer, mode, topic_tag)
            )
            conn.commit()
    finally:
        conn.close()


def get_chat_history(user_id: int, course_id: int, limit: int = 50) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT question, answer, mode, topic_tag, created_at
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab'
                   ORDER BY created_at DESC LIMIT %s""",
                (user_id, course_id, limit)
            )
            return cur.fetchall()
    finally:
        conn.close()


def get_chat_by_topic(user_id: int, course_id: int):
    """按知识点分组获取对话历史"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT topic_tag, COUNT(*) AS count
                   FROM chat_history
                   WHERE user_id = %s AND course_id = %s AND mode <> 'lab' AND topic_tag IS NOT NULL
                   GROUP BY topic_tag
                   ORDER BY MAX(created_at) DESC""",
                (user_id, course_id)
            )
            groups = cur.fetchall()
            result = {}
            for g in groups:
                tag = g["topic_tag"]
                cur.execute(
                    """SELECT question, answer, mode, created_at
                       FROM chat_history
                       WHERE user_id = %s AND course_id = %s AND mode <> 'lab' AND topic_tag = %s
                       ORDER BY created_at DESC LIMIT 20""",
                    (user_id, course_id, tag)
                )
                result[tag] = cur.fetchall()
            return result
    finally:
        conn.close()


# ================================================================
# 章节管理（V2 新增）
# ================================================================

def create_chapter(course_id: int, title: str, parent_id: int = None,
                   order_num: int = 0) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chapter_sections (course_id, parent_id, title, order_num)
                   VALUES (%s, %s, %s, %s)""",
                (course_id, parent_id, title, order_num)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_chapter_record(chapter_id: int) -> dict | None:
    """返回章/节记录；供跨库同步前确认所属课程与删除范围。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, course_id, parent_id, title FROM chapter_sections WHERE id = %s",
                (chapter_id,),
            )
            return cur.fetchone()
    finally:
        conn.close()


def get_chapter_scope(chapter_id: int) -> dict | None:
    """返回待删除章/节及其直接子节 ID（当前章节树固定为两级）。"""
    chapter = get_chapter_record(chapter_id)
    if not chapter:
        return None
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, title FROM chapter_sections WHERE id = %s OR parent_id = %s",
                (chapter_id, chapter_id),
            )
            rows = list(cur.fetchall())
    finally:
        conn.close()
    return {
        "course_id": int(chapter["course_id"]),
        "chapter_ids": [int(row["id"]) for row in rows],
        "chapter_titles": [str(row["title"]) for row in rows],
    }


def rename_chapter(chapter_id: int, title: str) -> bool:
    """修改章或节名称。知识点按稳定 chapter_id 绑定，无需改写图谱节点。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE chapter_sections SET title = %s WHERE id = %s",
                (title, chapter_id),
            )
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def get_chapter_tree(course_id: int) -> list:
    """获取课程完整章节树（章→节 二级嵌套）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT * FROM chapter_sections
                   WHERE course_id = %s
                   ORDER BY order_num, id""",
                (course_id,)
            )
            rows = cur.fetchall()
        # 构建树形结构
        chapters = [r for r in rows if r["parent_id"] is None]
        for ch in chapters:
            ch["sections"] = [r for r in rows if r["parent_id"] == ch["id"]]
        return chapters
    finally:
        conn.close()


def find_or_create_chapter(course_id: int, title: str,
                           parent_id: int = None) -> int:
    """
    查找已有章节，不存在则自动创建。
    返回 chapter_id
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id FROM chapter_sections
                   WHERE course_id = %s AND title = %s
                   AND ((parent_id IS NULL AND %s IS NULL)
                        OR parent_id = %s)""",
                (course_id, title, parent_id, parent_id)
            )
            row = cur.fetchone()
            if row:
                return row["id"]
            # 不存在则创建
            order_num = 0
            if title:
                parsed = parse_filename(title)
                order_num = parsed["sort_key"][0] if parsed["sort_key"] else 0
            cur.execute(
                """INSERT INTO chapter_sections (course_id, parent_id, title, order_num)
                   VALUES (%s, %s, %s, %s)""",
                (course_id, parent_id, title, order_num)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def update_chapter_plan(chapter_id: int, **fields) -> bool:
    """更新章节教学计划；忽略白名单以外的字段。"""
    allowed = {
        "planned_date", "planned_hours", "actual_date",
        "actual_hours", "semester", "status",
    }
    assignments = []
    params = []
    for key, value in fields.items():
        if key in allowed:
            assignments.append(f"{key} = %s")
            params.append(value)
    if not assignments:
        return False
    params.append(chapter_id)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE chapter_sections SET {', '.join(assignments)} WHERE id = %s",
                params,
            )
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def delete_chapter(chapter_id: int) -> bool:
    """删除章或节，并同步清理它及直接子节的教学日志。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM chapter_sections WHERE id = %s OR parent_id = %s",
                (chapter_id, chapter_id),
            )
            ids = [row["id"] for row in cur.fetchall()]
            if not ids:
                return False
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(
                f"DELETE FROM teaching_log WHERE chapter_id IN ({placeholders}) "
                f"OR section_id IN ({placeholders})",
                ids + ids,
            )
            cur.execute("DELETE FROM chapter_sections WHERE parent_id = %s", (chapter_id,))
            cur.execute("DELETE FROM chapter_sections WHERE id = %s", (chapter_id,))
            deleted = cur.rowcount > 0
            conn.commit()
            return deleted
    finally:
        conn.close()


def get_chapter_progress(course_id: int) -> dict:
    """汇总章节排期、完成情况和实际/计划学时。"""
    import datetime

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, status, planned_date, planned_hours, actual_hours
                   FROM chapter_sections WHERE course_id = %s""",
                (course_id,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    today = datetime.date.today()
    total = len(rows)
    planned = sum(1 for row in rows if row["planned_date"] is not None)
    done = sum(1 for row in rows if row["status"] == 2)
    overdue = sum(
        1 for row in rows
        if row["planned_date"] is not None
        and row["status"] != 2
        and row["planned_date"] < today
    )
    return {
        "total": total,
        "planned": planned,
        "done": done,
        "overdue": overdue,
        "total_hours": sum((row["actual_hours"] or 0) for row in rows),
        "planned_hours": sum((row["planned_hours"] or 0) for row in rows),
        "done_hours": sum((row["actual_hours"] or 0) for row in rows),
        "completion_rate": round(done / total * 100, 1) if total else 0.0,
    }


def get_chapter_tree_with_nodes(course_id: int) -> list:
    """
    获取课程章节树，每个节下面附带其绑定的知识点节点列表。
    通过 Neo4j 中节点的 chapter_id 属性与 MySQL 章节关联。

    返回结构:
    [
      {
        "id": 1, "title": "第一章",
        "sections": [
          {
            "id": 2, "title": "第一节",
            "nodes": [
              {"id": "node_xxx", "label": "知识点名", "type": "概念"},
              ...
            ]
          },
          ...
        ],
        "nodes": [...]  # 直接绑定到章（无节）的节点
      },
      ...
    ]
    """
    from neo4j_client import _get_driver  # B 调 A

    # 1. 获取章节树
    tree = get_chapter_tree(course_id)

    # 2. 获取所有节点及其 chapter_id
    driver = _get_driver()
    nodes_by_chapter = {}  # chapter_id (str) → [node_dict]
    hierarchy_edges = []
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            RETURN n.node_id AS id, n.name AS label, n.type AS type,
                   COALESCE(n.chapter_id, '') AS chapter_id,
                   COALESCE(p['evidence_method'], '') AS evidence_method,
                   p['structure_level'] AS structure_level,
                   COALESCE(p['source_text'], '') AS source_text
            ORDER BY n.name
            """,
            course_id=course_id
        )
        for record in result:
            data = record.data()
            cid = str(data.pop("chapter_id", ""))
            if cid not in nodes_by_chapter:
                nodes_by_chapter[cid] = []
            nodes_by_chapter[cid].append(data)

        edge_result = session.run(
            """
            MATCH (a:KnowledgeNode {course_id: $course_id})-[r]->
                  (b:KnowledgeNode {course_id: $course_id})
            WHERE type(r) IN ['CONTAINS', 'SUB_CONCEPT']
            RETURN a.node_id AS source, b.node_id AS target
            ORDER BY a.node_id, b.node_id
            """,
            course_id=course_id,
        )
        hierarchy_edges = [record.data() for record in edge_result]

    # 兼容升级前只保存“物理层”这类裸章名的旧数据：接口展示时用原文恢复
    # “第二章 物理层”，无需用户删除旧课程后重新上传。
    structure_titles = {}
    for nodes in nodes_by_chapter.values():
        for node in nodes:
            if node.get("evidence_method") != "document_structure":
                continue
            raw = str(node.get("source_text") or "").strip()
            compact = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", raw)
            match = re.match(
                r"^第\s*([一二三四五六七八九十百0-9]+)\s*([章篇])\s*([^。！？；:：]{1,48})\s*$",
                compact,
            )
            if match and (node.get("structure_level") in (None, 0)):
                full_title = f"第{match.group(1)}{match.group(2)} {match.group(3).strip()}"
                structure_titles[str(node.get("label") or "").strip()] = full_title
                structure_titles[f"第{match.group(1)}{match.group(2)}"] = full_title

    for chapter in tree:
        upgraded = structure_titles.get(str(chapter.get("title") or "").strip())
        if upgraded:
            chapter["title"] = upgraded

    def build_node_tree(flat_nodes: list) -> list:
        """把同一章/节内的知识点按图谱层级嵌套，并保证每个节点只出现一次。"""
        by_id = {str(node["id"]): {**node, "children": []} for node in flat_nodes}
        parent_of = {}
        for edge in hierarchy_edges:
            source, target = str(edge["source"]), str(edge["target"])
            if source not in by_id or target not in by_id or source == target or target in parent_of:
                continue
            ancestor = source
            creates_cycle = False
            while ancestor in parent_of:
                ancestor = parent_of[ancestor]
                if ancestor == target:
                    creates_cycle = True
                    break
            if not creates_cycle:
                parent_of[target] = source
        for child_id, parent_id in parent_of.items():
            by_id[parent_id]["children"].append(by_id[child_id])
        roots = [node for node_id, node in by_id.items() if node_id not in parent_of]
        # 异常环或多父结构不能让目录变空；未挂上的节点退化为同级根。
        if not roots and by_id:
            return list(by_id.values())
        return roots

    # 3. 将节点挂载到对应章节/节
    for ch in tree:
        ch_id_str = str(ch["id"])
        # 直接绑定到章的节点
        chapter_nodes = [
            node for node in nodes_by_chapter.get(ch_id_str, [])
            if node.get("evidence_method") != "document_structure"
        ]
        ch["nodes"] = build_node_tree(chapter_nodes)
        for sec in ch.get("sections", []):
            sec_id_str = str(sec["id"])
            section_nodes = [
                node for node in nodes_by_chapter.get(sec_id_str, [])
                if node.get("evidence_method") != "document_structure"
            ]
            sec["nodes"] = build_node_tree(section_nodes)

    # 4. 未绑定到任何章节的节点收集到 "未分类"
    bound_ids = set()

    def collect_node_ids(nested_nodes: list) -> None:
        for node in nested_nodes:
            bound_ids.add(node["id"])
            collect_node_ids(node.get("children", []))

    for ch in tree:
        collect_node_ids(ch.get("nodes", []))
        for sec in ch.get("sections", []):
            collect_node_ids(sec.get("nodes", []))
    unbound = []
    for cid, nodes in nodes_by_chapter.items():
        if cid == "":
            # 章/节结构节点已经由 MySQL 章节树表示，不能再次作为“未分类知识点”出现。
            unbound.extend(n for n in nodes if n.get("evidence_method") != "document_structure")
        else:
            for n in nodes:
                if n["id"] not in bound_ids:
                    if n.get("evidence_method") != "document_structure":
                        unbound.append(n)
    if unbound:
        tree.append({
            "id": 0,
            "title": "未分类",
            "sections": [],
            "nodes": build_node_tree(unbound),
        })

    return tree


def auto_parse_and_bind_document(doc_id: int, course_id: int) -> dict:
    """
    根据文档文件名自动解析章节信息，创建章节并绑定该课程下最近创建的节点。

    返回: {"chapter_title": str|None, "section_title": str|None,
           "chapter_id": int|None, "section_id": int|None, "bound_count": int}
    """
    from neo4j_client import bind_node_to_chapter  # B 调 A

    # 1. 获取文档文件名
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT filename FROM documents WHERE id = %s", (doc_id,))
            row = cur.fetchone()
            if not row:
                return {"chapter_title": None, "section_title": None,
                        "chapter_id": None, "section_id": None, "bound_count": 0}
            filename = row["filename"]
    finally:
        conn.close()

    # 2. 解析文件名
    parsed = parse_filename(filename)
    chapter_title = parsed["chapter_title"]
    section_title = parsed["section_title"]

    if not chapter_title:
        return {"chapter_title": None, "section_title": None,
                "chapter_id": None, "section_id": None, "bound_count": 0}

    # 3. 创建/查找章
    chapter_id = find_or_create_chapter(course_id, chapter_title, None)

    # 4. 创建/查找节
    section_id = None
    if section_title:
        section_id = find_or_create_chapter(course_id, section_title, chapter_id)

    # 5. 获取最近上传后该课程的所有节点，绑定到对应节/章
    driver = _get_driver()
    target_chapter_id = section_id if section_id else chapter_id
    bound_count = 0
    with driver.session() as session:
        # 只绑定当前文档产生且尚未归类的节点，避免第二份资料误归类旧节点。
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            WHERE (n.chapter_id IS NULL OR n.chapter_id = '')
              AND $filename IN COALESCE(p['source_documents'], [p['source_document']])
            RETURN n.node_id AS node_id
            """,
            course_id=course_id, filename=filename,
        )
        for record in result:
            node_id = record["node_id"]
            bind_node_to_chapter(node_id, course_id, target_chapter_id)
            bound_count += 1

    return {
        "chapter_title": chapter_title,
        "section_title": section_title,
        "chapter_id": chapter_id,
        "section_id": section_id,
        "bound_count": bound_count,
    }


def bind_chapters_from_structure(course_id: int, nodes: list, relations: list) -> dict:
    """从抽取结果的章节结构识别章节并绑定知识点节点。

    章 = `document_structure` 且 `structure_level == 0` 的节点；
    节 = `document_structure` 且 `structure_level == 1` 的节点（父章通过层级关系确定）；
    知识点节点 = 非 document_structure 节点，沿 SUB_CONCEPT/CONTAINS 向上找最近的章节祖先绑定。

    返回: {"chapters": int, "sections": int, "bound_nodes": int}
    """
    from neo4j_client import bind_node_to_chapter  # B 调 A

    node_by_id = {str(n.get("id")): n for n in nodes if n.get("id")}

    # 层级父子映射（SUB_CONCEPT/CONTAINS）
    parent: dict[str, str] = {}
    for relation in relations:
        rel = relation.get("relType") or relation.get("relation")
        if rel in ("SUB_CONCEPT", "CONTAINS"):
            source, target = str(relation.get("source")), str(relation.get("target"))
            if source and target and target not in parent:
                parent[target] = source

    def node_name(node: dict) -> str:
        return str(node.get("name") or node.get("label") or "").strip()

    def chapter_display_name(node: dict) -> str:
        """优先使用原文中的“第X章 + 章名”，避免目录只剩被清洗后的章名。"""
        raw = str(node.get("raw_name") or node.get("source_text") or "").strip()
        compact = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", raw)
        match = re.match(
            r"^第\s*([一二三四五六七八九十百0-9]+)\s*([章篇])\s*([^。！？；:：]{1,48})\s*$",
            compact,
        )
        if match:
            return f"第{match.group(1)}{match.group(2)} {match.group(3).strip()}"
        return node_name(node)

    # 识别章（level 0）
    chapter_id_map: dict[str, int] = {}
    for node in nodes:
        if node.get("evidence_method") != "document_structure":
            continue
        if node.get("structure_level") != 0:
            continue
        name = chapter_display_name(node)
        if not name:
            continue
        chapter_id_map[str(node.get("id"))] = find_or_create_chapter(course_id, name, None)

    # 识别节（level 1），父章通过层级关系确定
    section_id_map: dict[str, int] = {}
    for node in nodes:
        if node.get("evidence_method") != "document_structure":
            continue
        if node.get("structure_level") != 1:
            continue
        name = node_name(node)
        if not name:
            continue
        parent_chapter = None
        pid = parent.get(str(node.get("id")))
        if pid and pid in chapter_id_map:
            parent_chapter = chapter_id_map[pid]
        section_id_map[str(node.get("id"))] = find_or_create_chapter(course_id, name, parent_chapter)

    if not chapter_id_map and not section_id_map:
        return {"chapters": 0, "sections": 0, "bound_nodes": 0}

    # 绑定知识点节点：沿层级父链向上找最近的章/节
    def resolve_chapter(node_id: str) -> int | None:
        current = node_id
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            if current in chapter_id_map:
                return chapter_id_map[current]
            if current in section_id_map:
                return section_id_map[current]
            current = parent.get(current)
        return None

    bound_nodes = 0
    for node in nodes:
        if node.get("evidence_method") == "document_structure":
            continue  # 章节节点本身就是章/节，不重复绑定
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        chapter_id = resolve_chapter(node_id)
        if chapter_id:
            bind_node_to_chapter(node_id, course_id, chapter_id)
            bound_nodes += 1

    print(f"[章节识别] 从文档结构识别 {len(chapter_id_map)} 章、"
          f"{len(section_id_map)} 节，绑定 {bound_nodes} 个知识点")
    return {"chapters": len(chapter_id_map), "sections": len(section_id_map), "bound_nodes": bound_nodes}


def bind_chapter_from_document(course_id: int, nodes: list, filename: str) -> dict:
    """一份文档 = 一个章节。

    以文件名（去扩展名）在课程下建立唯一顶级章节，文档抽取出的全部节点
    作为该章节下的分节点。与 bind_chapters_from_structure 的区别是：不再从
    正文结构里拆出多个章/节，保证「上传一个文件 → 左侧只出现一个章节条目」，
    点击该条目即可看到这份资料自己的完整子图。

    同名文件重复上传时复用既有章节（find_or_create_chapter），实现增量更新。

    返回: {"chapters": 1, "sections": 0, "bound_nodes": int,
           "chapter_id": int, "chapter_name": str}
    """
    from neo4j_client import bind_node_to_chapter  # B 调 A，避免循环导入

    chapter_name = (os.path.splitext(filename or "")[0] or "").strip() or "未命名资料"
    chapter_id = find_or_create_chapter(course_id, chapter_name, None)

    bound_nodes = 0
    for node in nodes or []:
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        bind_node_to_chapter(node_id, course_id, chapter_id)
        bound_nodes += 1

    print(f"[章节识别] 文档「{chapter_name}」建立 1 个章节，绑定 {bound_nodes} 个知识点")
    return {
        "mode": "one_file_one_chapter",
        "chapters": 1,
        "sections": 0,
        "bound_nodes": bound_nodes,
        "chapter_id": chapter_id,
        "chapter_name": chapter_name,
    }


# ================================================================
# 教学日志（V2 新增）
# ================================================================

def save_teaching_log(teacher_id: int, course_id: int, chapter_id: int = None,
                      section_id: int = None, node_id: str = None,
                      notes: str = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO teaching_log
                   (teacher_id, course_id, chapter_id, section_id, node_id, notes)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (teacher_id, course_id, chapter_id, section_id, node_id, notes)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_teaching_logs(course_id: int, limit: int = 50) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT tl.*, u.username AS teacher_name
                   FROM teaching_log tl
                   JOIN users u ON tl.teacher_id = u.id
                   WHERE tl.course_id = %s
                   ORDER BY tl.taught_at DESC LIMIT %s""",
                (course_id, limit)
            )
            return cur.fetchall()
    finally:
        conn.close()


# ================================================================
# 题库管理（V2 新增）
# ================================================================

def create_question(course_id: int, qtype: str, stem: str,
                    answer: str, options=None, analysis: str = "",
                    difficulty: str = "medium", source: str = "manual",
                    created_by: int = None, node_ids: list = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            import json as _json
            opts_json = _json.dumps(options, ensure_ascii=False) if options else None
            cur.execute(
                """INSERT INTO questions (course_id, type, stem, options, answer,
                   analysis, difficulty, source, created_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (course_id, qtype, stem, opts_json, answer,
                 analysis, difficulty, source, created_by)
            )
            qid = cur.lastrowid
            # 关联知识点标签
            if node_ids:
                for nid in node_ids:
                    cur.execute(
                        "INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s, %s)",
                        (qid, nid)
                    )
            conn.commit()
            return qid
    finally:
        conn.close()


def update_question(qid: int, **kwargs) -> bool:
    """更新题目，kwargs 支持 stem/answer/analysis/difficulty/options/node_ids"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            node_ids = kwargs.pop("node_ids", None)
            if kwargs:
                import json as _json
                if "options" in kwargs and kwargs["options"] is not None:
                    kwargs["options"] = _json.dumps(kwargs["options"], ensure_ascii=False)
                set_clause = ", ".join(f"{k} = %s" for k in kwargs)
                vals = list(kwargs.values()) + [qid]
                cur.execute(f"UPDATE questions SET {set_clause} WHERE id = %s", vals)
            if node_ids is not None:
                cur.execute("DELETE FROM question_kp_tags WHERE question_id = %s", (qid,))
                for nid in node_ids:
                    cur.execute(
                        "INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s, %s)",
                        (qid, nid)
                    )
            conn.commit()
            return True
    finally:
        conn.close()


def delete_question(qid: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM questions WHERE id = %s", (qid,))
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def list_questions(course_id: int, node_id: str = None,
                   node_ids: list = None,
                   qtype: str = None, difficulty: str = None,
                   keyword: str = None, page: int = 1,
                   page_size: int = 20) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            conditions = ["q.course_id = %s"]
            params = [course_id]

            if node_id:
                conditions.append("q.id IN (SELECT question_id FROM question_kp_tags WHERE node_id = %s)")
                params.append(node_id)
            if node_ids:
                placeholders = ",".join(["%s"] * len(node_ids))
                conditions.append(f"q.id IN (SELECT question_id FROM question_kp_tags WHERE node_id IN ({placeholders}))")
                params.extend(node_ids)
            if qtype:
                conditions.append("q.type = %s")
                params.append(qtype)
            if difficulty:
                conditions.append("q.difficulty = %s")
                params.append(difficulty)
            if keyword:
                conditions.append("q.stem LIKE %s")
                params.append(f"%{keyword}%")

            where = " AND ".join(conditions)
            cur.execute(f"SELECT COUNT(*) AS total FROM questions q WHERE {where}", params)
            total = cur.fetchone()["total"]

            offset = (page - 1) * page_size
            cur.execute(
                f"""SELECT q.*, u.username AS creator_name
                    FROM questions q
                    LEFT JOIN users u ON q.created_by = u.id
                    WHERE {where}
                    ORDER BY q.updated_at DESC
                    LIMIT %s OFFSET %s""",
                params + [page_size, offset]
            )
            rows = cur.fetchall()

            # 加载每题的知识点标签
            for row in rows:
                cur.execute(
                    "SELECT node_id FROM question_kp_tags WHERE question_id = %s",
                    (row["id"],)
                )
                row["tags"] = [t["node_id"] for t in cur.fetchall()]

            return {"total": total, "page": page, "page_size": page_size, "items": rows}
    finally:
        conn.close()


def batch_create_questions(questions_data: list) -> int:
    """批量导入题目 [{course_id, type, stem, answer, ...}, ...]"""
    count = 0
    for q in questions_data:
        create_question(
            course_id=q["course_id"], qtype=q["type"],
            stem=q["stem"], answer=q["answer"],
            options=q.get("options"), analysis=q.get("analysis", ""),
            difficulty=q.get("difficulty", "medium"),
            source=q.get("source", "import"),
            created_by=q.get("created_by"),
            node_ids=q.get("node_ids")
        )
        count += 1
    return count


def get_questions_kp_tags(question_ids: list) -> dict:
    """批量查询题目知识点标签，返回 ``{question_id: [node_id, ...]}``。"""
    if not question_ids:
        return {}
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(question_ids))
            cur.execute(
                f"SELECT question_id, node_id FROM question_kp_tags "
                f"WHERE question_id IN ({placeholders})",
                list(question_ids),
            )
            result = {}
            for row in cur.fetchall():
                result.setdefault(row["question_id"], []).append(row["node_id"])
            return result
    finally:
        conn.close()


def get_question_by_id(qid: int) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM questions WHERE id = %s", (qid,))
            row = cur.fetchone()
            if row:
                cur.execute(
                    "SELECT node_id FROM question_kp_tags WHERE question_id = %s",
                    (qid,)
                )
                row["tags"] = [t["node_id"] for t in cur.fetchall()]
            return row
    finally:
        conn.close()


# ================================================================
# 试卷管理（V2 新增）
# ================================================================

_EXAM_HAS_DESCRIPTION = None


def _exams_has_description(conn) -> bool:
    """exams 表是否存在 description 列（结果缓存，避免每次建卷都查）。

    线上库是迁移来的旧结构，exams 表没有 description 列；若按代码里的字段直接 INSERT
    会抛 1054 Unknown column，导致教师端「创建试卷」接口 500（整条出题链路不可用）。
    """
    global _EXAM_HAS_DESCRIPTION
    if _EXAM_HAS_DESCRIPTION is None:
        with conn.cursor() as cur:
            cur.execute("SHOW COLUMNS FROM exams LIKE 'description'")
            _EXAM_HAS_DESCRIPTION = cur.fetchone() is not None
    return _EXAM_HAS_DESCRIPTION


def create_exam(course_id: int, title: str, total_score: int = 100,
                created_by: int = None, status: str = "draft",
                description: str = "", exam_type: str = "exam",
                deadline=None, allow_redo: int = 0, redo_limit=None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cols = ["course_id", "title", "total_score", "created_by", "status",
                    "exam_type", "deadline", "allow_redo", "redo_limit"]
            vals = [course_id, title, total_score, created_by, status,
                    exam_type, deadline, allow_redo, redo_limit]
            # description 列可能不存在（见 _exams_has_description），有则写入、无则跳过
            if _exams_has_description(conn):
                cols.insert(2, "description")
                vals.insert(2, description)
            cur.execute(
                "INSERT INTO exams ({}) VALUES ({})".format(
                    ", ".join(cols), ", ".join(["%s"] * len(cols))),
                tuple(vals)
            )
            eid = cur.lastrowid
            conn.commit()
            return eid
    finally:
        conn.close()


def add_exam_questions(exam_id: int, questions: list):
    """questions: [{question_id, score, order_num}, ...]"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            for q in questions:
                cur.execute(
                    """INSERT INTO exam_questions (exam_id, question_id, score, order_num)
                       VALUES (%s, %s, %s, %s)""",
                    (exam_id, q["question_id"], q["score"], q.get("order_num", 0))
                )
            conn.commit()
    finally:
        conn.close()


def get_exam(exam_id: int) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM exams WHERE id = %s", (exam_id,))
            exam = cur.fetchone()
            if not exam:
                return None
            cur.execute(
                """SELECT q.*, eq.score, eq.order_num
                   FROM exam_questions eq
                   JOIN questions q ON eq.question_id = q.id
                   WHERE eq.exam_id = %s
                   ORDER BY eq.order_num""",
                (exam_id,)
            )
            exam["questions"] = cur.fetchall()
            return exam
    finally:
        conn.close()


def list_exams(course_id: int, exam_type: str = None) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if exam_type:
                cur.execute(
                    """SELECT e.*,
                       (SELECT COUNT(*) FROM exam_questions eq WHERE eq.exam_id = e.id) AS question_count
                       FROM exams e
                       WHERE e.course_id = %s AND e.exam_type = %s
                       ORDER BY e.created_at DESC""",
                    (course_id, exam_type)
                )
            else:
                cur.execute(
                    """SELECT e.*,
                       (SELECT COUNT(*) FROM exam_questions eq WHERE eq.exam_id = e.id) AS question_count
                       FROM exams e
                       WHERE e.course_id = %s
                       ORDER BY e.created_at DESC""",
                    (course_id,)
                )
            return cur.fetchall()
    finally:
        conn.close()


def update_exam_status(exam_id: int, status: str):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE exams SET status = %s WHERE id = %s", (status, exam_id))
            conn.commit()
    finally:
        conn.close()


def delete_exam(exam_id: int) -> bool:
    """删除尚无作答记录的试卷；绝不按共享题目 ID 删除历史数据。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM submissions WHERE exam_id = %s LIMIT 1", (exam_id,))
            if cur.fetchone():
                return False
            cur.execute("DELETE FROM exam_questions WHERE exam_id = %s", (exam_id,))
            cur.execute("DELETE FROM exams WHERE id = %s", (exam_id,))
            deleted = cur.rowcount > 0
            conn.commit()
            return deleted
    finally:
        conn.close()


def update_exam(exam_id: int, title: str = None, total_score: int = None,
                description: str = None) -> bool:
    """编辑试卷元信息（标题 / 总分）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            fields, params = [], []
            if title is not None:
                fields.append("title = %s"); params.append(title)
            if total_score is not None:
                fields.append("total_score = %s"); params.append(total_score)
            if description is not None and _exams_has_description(conn):
                fields.append("description = %s"); params.append(description)
            if not fields:
                return True
            params.append(exam_id)
            cur.execute(
                f"UPDATE exams SET {', '.join(fields)} WHERE id = %s",
                params
            )
            conn.commit()
            return cur.rowcount >= 0
    finally:
        conn.close()


def set_exam_questions(exam_id: int, questions: list):
    """整体替换试卷题目组成（先删后插）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM exam_questions WHERE exam_id = %s", (exam_id,))
            for q in questions:
                cur.execute(
                    """INSERT INTO exam_questions (exam_id, question_id, score, order_num)
                       VALUES (%s, %s, %s, %s)""",
                    (exam_id, q["question_id"], q["score"], q.get("order_num", 0))
                )
            conn.commit()
    finally:
        conn.close()


def add_exam_question(exam_id: int, question_id: int,
                      score: int = 0, order_num: int = 0) -> bool:
    """向已有试卷添加单题（重复添加返回 False）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM exam_questions WHERE exam_id = %s AND question_id = %s",
                (exam_id, question_id)
            )
            if cur.fetchone():
                return False
            cur.execute(
                """INSERT INTO exam_questions (exam_id, question_id, score, order_num)
                   VALUES (%s, %s, %s, %s)""",
                (exam_id, question_id, score, order_num)
            )
            conn.commit()
            return True
    finally:
        conn.close()


def remove_exam_question(exam_id: int, question_id: int) -> bool:
    """从试卷移除单题"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM exam_questions WHERE exam_id = %s AND question_id = %s",
                (exam_id, question_id)
            )
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def batch_delete_questions(qids: list) -> int:
    """批量删除题目（硬删除，question_kp_tags 因 ON DELETE CASCADE 清理）"""
    if not qids:
        return 0
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            placeholders = ",".join(["%s"] * len(qids))
            cur.execute(f"DELETE FROM questions WHERE id IN ({placeholders})", qids)
            conn.commit()
            return cur.rowcount
    finally:
        conn.close()


# ================================================================
# 作答记录（V2 新增）
# ================================================================

def save_submission(user_id: int, question_id: int, student_answer: str,
                    exam_id: int = None, is_correct: bool = None,
                    score: float = None, ai_feedback: str = None,
                    ai_corrections: str = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO submissions (user_id, exam_id, question_id,
                   student_answer, is_correct, score, ai_feedback, ai_corrections)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (user_id, exam_id, question_id, student_answer,
                 is_correct, score, ai_feedback, ai_corrections)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_submission(submission_id: int) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT s.*, q.stem, q.type, q.answer AS correct_answer,
                   q.options, q.analysis
                   FROM submissions s
                   JOIN questions q ON s.question_id = q.id
                   WHERE s.id = %s""",
                (submission_id,)
            )
            return cur.fetchone()
    finally:
        conn.close()


def list_submissions(user_id: int, course_id: int = None,
                     exam_id: int = None, limit: int = 50) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            conditions = ["s.user_id = %s"]
            params = [user_id]
            if course_id:
                conditions.append("q.course_id = %s")
                params.append(course_id)
            if exam_id:
                conditions.append("s.exam_id = %s")
                params.append(exam_id)
            where = " AND ".join(conditions)
            cur.execute(
                f"""SELECT s.*, q.stem, q.type
                    FROM submissions s
                    JOIN questions q ON s.question_id = q.id
                    WHERE {where}
                    ORDER BY s.submitted_at DESC LIMIT %s""",
                params + [limit]
            )
            return cur.fetchall()
    finally:
        conn.close()


def get_student_stats(user_id: int, course_id: int) -> dict:
    """学生在某课程的答题统计：总题量/正确率/题型分布/每日趋势"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN s.is_correct = 1 THEN 1 ELSE 0 END) AS correct,
                          COUNT(DISTINCT s.question_id) AS distinct_questions
                   FROM submissions s
                   JOIN questions q ON s.question_id = q.id
                   WHERE s.user_id = %s AND q.course_id = %s""",
                (user_id, course_id)
            )
            overall = cur.fetchone()

            cur.execute(
                """SELECT q.type,
                          COUNT(*) AS total,
                          SUM(CASE WHEN s.is_correct = 1 THEN 1 ELSE 0 END) AS correct
                   FROM submissions s
                   JOIN questions q ON s.question_id = q.id
                   WHERE s.user_id = %s AND q.course_id = %s
                   GROUP BY q.type""",
                (user_id, course_id)
            )
            by_type = []
            for r in cur.fetchall():
                t_total = int(r["total"] or 0)
                t_correct = int(r["correct"] or 0)
                by_type.append({
                    "type": r["type"],
                    "total": t_total,
                    "correct": t_correct,
                    "correct_rate": round(t_correct / t_total, 3) if t_total else 0.0,
                })

            cur.execute(
                """SELECT DATE(s.submitted_at) AS day,
                          COUNT(*) AS total,
                          SUM(CASE WHEN s.is_correct = 1 THEN 1 ELSE 0 END) AS correct
                   FROM submissions s
                   JOIN questions q ON s.question_id = q.id
                   WHERE s.user_id = %s AND q.course_id = %s
                   GROUP BY DATE(s.submitted_at)
                   ORDER BY day""",
                (user_id, course_id)
            )
            trend = []
            for r in cur.fetchall():
                t_total = int(r["total"] or 0)
                t_correct = int(r["correct"] or 0)
                trend.append({
                    "day": str(r["day"]),
                    "total": t_total,
                    "correct": t_correct,
                    "correct_rate": round(t_correct / t_total, 3) if t_total else 0.0,
                })

        total = int(overall["total"] or 0)
        correct = int(overall["correct"] or 0)
        return {
            "total_attempts": total,
            "correct_attempts": correct,
            "distinct_questions": int(overall["distinct_questions"] or 0),
            "correct_rate": round(correct / total, 3) if total else 0.0,
            "by_type": by_type,
            "trend": trend,
        }
    finally:
        conn.close()


def get_exam_submissions(exam_id: int) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT s.*, u.username
                   FROM submissions s
                   JOIN users u ON s.user_id = u.id
                   WHERE s.exam_id = %s
                   ORDER BY s.submitted_at DESC""",
                (exam_id,)
            )
            return cur.fetchall()
    finally:
        conn.close()


# ================================================================
# 错题本（V2 新增）
# ================================================================

def add_to_wrong_book(user_id: int, course_id: int, question_id: int):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO wrong_book (user_id, course_id, question_id, wrong_count)
                   VALUES (%s, %s, %s, 1)
                   ON DUPLICATE KEY UPDATE
                   wrong_count = wrong_count + 1,
                   last_wrong_at = NOW(),
                   is_redo_correct = FALSE""",
                (user_id, course_id, question_id)
            )
            conn.commit()
    finally:
        conn.close()


def clear_wrong_book(user_id: int, course_id: int, question_id: int) -> int:
    """学生在试卷/练习中重新作答正确后，把该题标记为已订正（移出错题本）。

    之前只有「在错题本内重做」才会调用 mark_redo_correct，
    导致同一道题在试卷里答对后仍长期挂在错题本上（表现为「做对了也说我错」）。
    返回受影响行数。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE wrong_book SET is_redo_correct = TRUE
                   WHERE user_id = %s AND course_id = %s AND question_id = %s
                     AND is_redo_correct = FALSE""",
                (user_id, course_id, question_id)
            )
            n = cur.rowcount
            conn.commit()
            return n
    finally:
        conn.close()


def get_wrong_book(user_id: int, course_id: int,
                   node_id: str = None,
                   include_corrected: bool = False) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            corrected_filter = "" if include_corrected else " AND wb.is_redo_correct = FALSE"
            kp_subquery = ("(SELECT GROUP_CONCAT(t.node_id) FROM question_kp_tags t "
                           "WHERE t.question_id = q.id) AS kp_node_ids")
            if node_id:
                cur.execute(
                    f"""SELECT wb.*, q.stem, q.type, q.answer, q.analysis, {kp_subquery}
                       FROM wrong_book wb
                       JOIN questions q ON wb.question_id = q.id
                       WHERE wb.user_id = %s AND wb.course_id = %s
                         AND EXISTS (SELECT 1 FROM question_kp_tags t
                                     WHERE t.question_id = q.id AND t.node_id = %s)
                         {corrected_filter}
                       ORDER BY wb.last_wrong_at DESC""",
                    (user_id, course_id, node_id)
                )
            else:
                cur.execute(
                    f"""SELECT wb.*, q.stem, q.type, q.answer, q.analysis, {kp_subquery}
                       FROM wrong_book wb
                       JOIN questions q ON wb.question_id = q.id
                       WHERE wb.user_id = %s AND wb.course_id = %s
                         {corrected_filter}
                       ORDER BY wb.last_wrong_at DESC""",
                    (user_id, course_id)
                )
            return cur.fetchall()
    finally:
        conn.close()


def mark_redo_correct(wrong_id: int):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE wrong_book SET is_redo_correct = TRUE WHERE id = %s",
                (wrong_id,)
            )
            conn.commit()
    finally:
        conn.close()


def get_wrong_book_by_id(wrong_id: int, user_id: int) -> dict:
    """按错题记录ID查询单条错题（含题目信息），用于错题重做"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT wb.*, q.id AS qid, q.type, q.stem, q.answer, q.options
                   FROM wrong_book wb
                   JOIN questions q ON wb.question_id = q.id
                   WHERE wb.id = %s AND wb.user_id = %s""",
                (wrong_id, user_id)
            )
            return cur.fetchone()
    finally:
        conn.close()


# ================================================================
# 论坛（V2 新增）
# ================================================================

def ensure_forum_extension_tables():
    """为既有数据库补齐 8.7 论坛分支新增的数据表。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """CREATE TABLE IF NOT EXISTS forum_favorites (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    user_id INT NOT NULL,
                    post_id INT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE,
                    UNIQUE KEY unique_favorite (user_id, post_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            )
            cur.execute(
                """CREATE TABLE IF NOT EXISTS forum_attachments (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    post_id INT NOT NULL,
                    filename VARCHAR(255) NOT NULL,
                    filepath VARCHAR(500) NOT NULL,
                    file_size INT DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            )
            conn.commit()
    finally:
        conn.close()


def ensure_team_feature_columns():
    """为既有数据库幂等补齐学情/论坛/章节分支所需字段。"""
    required = {
        "chapter_sections": {
            "planned_date": "DATE DEFAULT NULL COMMENT '计划上课日期'",
            "planned_hours": "INT DEFAULT NULL COMMENT '计划学时'",
            "actual_date": "DATE DEFAULT NULL COMMENT '实际上课日期'",
            "actual_hours": "INT DEFAULT NULL COMMENT '实际学时'",
            "semester": "VARCHAR(20) DEFAULT NULL COMMENT '学期/周次'",
            "status": "TINYINT DEFAULT 0 COMMENT '0未开始 1进行中 2已完成'",
        },
        "forum_posts": {
            "topic_tag": "VARCHAR(255) DEFAULT NULL COMMENT '关联知识点标签，逗号分隔'",
        },
    }
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            for table_name, columns in required.items():
                cur.execute(
                    """SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                       WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s""",
                    (table_name,),
                )
                existing = {row["COLUMN_NAME"] for row in cur.fetchall()}
                for column_name, ddl in columns.items():
                    if column_name not in existing:
                        cur.execute(
                            f"ALTER TABLE `{table_name}` ADD COLUMN `{column_name}` {ddl}"
                        )
            conn.commit()
    finally:
        conn.close()

def create_forum_section(course_id: int, name: str,
                         description: str = "", order_num: int = 0) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO forum_sections (course_id, name, description, order_num)
                   VALUES (%s, %s, %s, %s)""",
                (course_id, name, description, order_num)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_forum_sections(course_id: int) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT * FROM forum_sections
                   WHERE course_id = %s
                   ORDER BY order_num, id""",
                (course_id,)
            )
            return cur.fetchall()
    finally:
        conn.close()


def delete_forum_section(section_id: int) -> bool:
    """删除版块（级联清理版块下帖子的点赞，帖子删除后回复自动 CASCADE）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM forum_posts WHERE section_id = %s", (section_id,))
            post_ids = [r["id"] for r in cur.fetchall()]
            if post_ids:
                placeholders = ",".join(["%s"] * len(post_ids))
                cur.execute(
                    f"SELECT id FROM forum_replies WHERE post_id IN ({placeholders})",
                    post_ids
                )
                reply_ids = [r["id"] for r in cur.fetchall()]
                cur.execute(
                    f"DELETE FROM forum_likes WHERE target_type = 'post' AND target_id IN ({placeholders})",
                    post_ids
                )
                if reply_ids:
                    r_placeholders = ",".join(["%s"] * len(reply_ids))
                    cur.execute(
                        f"DELETE FROM forum_likes WHERE target_type = 'reply' AND target_id IN ({r_placeholders})",
                        reply_ids
                    )
                cur.execute(
                    f"DELETE FROM forum_posts WHERE id IN ({placeholders})",
                    post_ids
                )
            cur.execute("DELETE FROM forum_sections WHERE id = %s", (section_id,))
            conn.commit()
            return cur.rowcount > 0
    finally:
        conn.close()


def update_forum_section(section_id: int, name: str = None,
                         description: str = None, order_num: int = None):
    """更新版块信息"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            sets, params = [], []
            if name is not None:
                sets.append("name = %s")
                params.append(name)
            if description is not None:
                sets.append("description = %s")
                params.append(description)
            if order_num is not None:
                sets.append("order_num = %s")
                params.append(order_num)
            if sets:
                params.append(section_id)
                cur.execute(f"UPDATE forum_sections SET {', '.join(sets)} WHERE id = %s", params)
                conn.commit()
    finally:
        conn.close()


def reorder_forum_sections(ordered_ids: list) -> int:
    """批量重排版块顺序（P2-3）：按传入的版块 id 顺序依次设置 order_num。

    ordered_ids: 例如 [3, 1, 2]，表示 id=3 排第 0 位、id=1 排第 1 位、id=2 排第 2 位。
    版块数量很少，逐条 UPDATE 足够，且每条独立可定位失败位置。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            for idx, sid in enumerate(ordered_ids):
                cur.execute(
                    "UPDATE forum_sections SET order_num = %s WHERE id = %s",
                    (idx, sid)
                )
            conn.commit()
            return len(ordered_ids)
    finally:
        conn.close()


def create_post(section_id: int, user_id: int, title: str,
                content: str, topic_tag: str = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO forum_posts
                       (section_id, user_id, title, content, topic_tag)
                   VALUES (%s, %s, %s, %s, %s)""",
                (section_id, user_id, title, content, topic_tag)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def update_post(post_id: int, title: str = None, content: str = None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            sets = []
            params = []
            if title is not None:
                sets.append("title = %s")
                params.append(title)
            if content is not None:
                sets.append("content = %s")
                params.append(content)
            if sets:
                params.append(post_id)
                cur.execute(f"UPDATE forum_posts SET {', '.join(sets)} WHERE id = %s", params)
                conn.commit()
    finally:
        conn.close()


def delete_post(post_id: int):
    """删除帖子，并清理没有外键级联的点赞记录。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM forum_replies WHERE post_id = %s", (post_id,))
            reply_ids = [row["id"] for row in cur.fetchall()]
            cur.execute(
                "DELETE FROM forum_likes WHERE target_type = 'post' AND target_id = %s",
                (post_id,),
            )
            if reply_ids:
                placeholders = ",".join(["%s"] * len(reply_ids))
                cur.execute(
                    f"DELETE FROM forum_likes WHERE target_type = 'reply' AND target_id IN ({placeholders})",
                    reply_ids,
                )
            cur.execute("DELETE FROM forum_posts WHERE id = %s", (post_id,))
            conn.commit()
    finally:
        conn.close()


def save_attachment(post_id: int, filename: str, filepath: str, file_size: int = 0) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO forum_attachments (post_id, filename, filepath, file_size)
                   VALUES (%s, %s, %s, %s)""",
                (post_id, filename, filepath, file_size),
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_post_attachments(post_id: int) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, post_id, filename, filepath, file_size, created_at
                   FROM forum_attachments WHERE post_id = %s ORDER BY created_at""",
                (post_id,),
            )
            return cur.fetchall()
    finally:
        conn.close()


def get_attachment(attachment_id: int) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM forum_attachments WHERE id = %s", (attachment_id,))
            return cur.fetchone()
    finally:
        conn.close()


def get_post_attachment_paths(post_id: int) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT filepath FROM forum_attachments WHERE post_id = %s", (post_id,))
            return [row["filepath"] for row in cur.fetchall()]
    finally:
        conn.close()


def get_post(post_id: int, reply_sort: str = "likes") -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 增加浏览次数
            cur.execute(
                "UPDATE forum_posts SET view_count = view_count + 1 WHERE id = %s",
                (post_id,)
            )
            conn.commit()
            cur.execute(
                """SELECT p.*, u.username, fs.name AS section_name
                   FROM forum_posts p
                   JOIN users u ON p.user_id = u.id
                   JOIN forum_sections fs ON p.section_id = fs.id
                   WHERE p.id = %s""",
                (post_id,)
            )
            post = cur.fetchone()
            if post:
                order_clause = "r.like_count DESC, r.created_at DESC" if reply_sort == "likes" else "r.created_at DESC"
                cur.execute(
                    f"""SELECT r.*, u.username
                       FROM forum_replies r
                       JOIN users u ON r.user_id = u.id
                       WHERE r.post_id = %s
                       ORDER BY {order_clause}""",
                    (post_id,)
                )
                post["replies"] = cur.fetchall()
            return post
    finally:
        conn.close()


def list_posts(section_id: int, sort_by: str = "latest",
               page: int = 1, page_size: int = 20,
               user_id: int = None) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total FROM forum_posts WHERE section_id = %s",
                (section_id,)
            )
            total = cur.fetchone()["total"]

            order = "p.created_at DESC" if sort_by == "latest" else "p.reply_count DESC, p.created_at DESC"
            offset = (page - 1) * page_size
            if user_id:
                cur.execute(
                    f"""SELECT p.*, u.username,
                        EXISTS(SELECT 1 FROM forum_favorites f
                               WHERE f.user_id = %s AND f.post_id = p.id) AS is_favorited
                        FROM forum_posts p
                        JOIN users u ON p.user_id = u.id
                        WHERE p.section_id = %s
                        ORDER BY p.is_pinned DESC, p.is_essence DESC, {order}
                        LIMIT %s OFFSET %s""",
                    (user_id, section_id, page_size, offset),
                )
            else:
                cur.execute(
                    f"""SELECT p.*, u.username
                        FROM forum_posts p
                        JOIN users u ON p.user_id = u.id
                        WHERE p.section_id = %s
                        ORDER BY p.is_pinned DESC, p.is_essence DESC, {order}
                        LIMIT %s OFFSET %s""",
                    (section_id, page_size, offset),
                )
            return {"total": total, "page": page, "page_size": page_size,
                    "items": cur.fetchall()}
    finally:
        conn.close()


def create_reply(post_id: int, user_id: int, content: str,
                 parent_reply_id: int = None) -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO forum_replies (post_id, user_id, parent_reply_id, content)
                   VALUES (%s, %s, %s, %s)""",
                (post_id, user_id, parent_reply_id, content)
            )
            rid = cur.lastrowid
            cur.execute(
                "UPDATE forum_posts SET reply_count = reply_count + 1 WHERE id = %s",
                (post_id,)
            )
            conn.commit()
            return rid
    finally:
        conn.close()


def delete_reply(reply_id: int) -> int:
    """删除回复及其下级回复，返回对应帖子 ID。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT post_id FROM forum_replies WHERE id = %s", (reply_id,))
            reply = cur.fetchone()
            if not reply:
                return None
            post_id = reply["post_id"]
            collected = {reply_id}

            def collect_children(parent_id: int):
                cur.execute("SELECT id FROM forum_replies WHERE parent_reply_id = %s", (parent_id,))
                for child in cur.fetchall():
                    if child["id"] not in collected:
                        collected.add(child["id"])
                        collect_children(child["id"])

            collect_children(reply_id)
            placeholders = ",".join(["%s"] * len(collected))
            ids = list(collected)
            cur.execute(
                f"DELETE FROM forum_likes WHERE target_type = 'reply' AND target_id IN ({placeholders})",
                ids,
            )
            cur.execute(f"DELETE FROM forum_replies WHERE id IN ({placeholders})", ids)
            cur.execute(
                "UPDATE forum_posts SET reply_count = GREATEST(reply_count - %s, 0) WHERE id = %s",
                (len(ids), post_id),
            )
            conn.commit()
            return post_id
    finally:
        conn.close()


def toggle_like(user_id: int, target_type: str, target_id: int) -> bool:
    """点赞/取消点赞。返回 True=已点赞, False=已取消"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id FROM forum_likes
                   WHERE user_id = %s AND target_type = %s AND target_id = %s""",
                (user_id, target_type, target_id)
            )
            existing = cur.fetchone()
            if existing:
                cur.execute("DELETE FROM forum_likes WHERE id = %s", (existing["id"],))
                delta = -1
                liked = False
            else:
                cur.execute(
                    "INSERT INTO forum_likes (user_id, target_type, target_id) VALUES (%s, %s, %s)",
                    (user_id, target_type, target_id)
                )
                delta = 1
                liked = True
            # 更新对应的 like_count
            if target_type == "post":
                cur.execute(
                    "UPDATE forum_posts SET like_count = like_count + %s WHERE id = %s",
                    (delta, target_id)
                )
            elif target_type == "reply":
                cur.execute(
                    "UPDATE forum_replies SET like_count = like_count + %s WHERE id = %s",
                    (delta, target_id)
                )
            conn.commit()
            return liked
    finally:
        conn.close()


def toggle_pin(post_id: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT is_pinned FROM forum_posts WHERE id = %s", (post_id,))
            row = cur.fetchone()
            if row:
                new_val = not row["is_pinned"]
                cur.execute("UPDATE forum_posts SET is_pinned = %s WHERE id = %s", (new_val, post_id))
                conn.commit()
                return new_val
    finally:
        conn.close()
    return False


def toggle_essence(post_id: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT is_essence FROM forum_posts WHERE id = %s", (post_id,))
            row = cur.fetchone()
            if row:
                new_val = not row["is_essence"]
                cur.execute("UPDATE forum_posts SET is_essence = %s WHERE id = %s", (new_val, post_id))
                conn.commit()
                return new_val
    finally:
        conn.close()
    return False


def search_forum_posts(course_id: int, keyword: str,
                       page: int = 1, page_size: int = 20) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT COUNT(*) AS total FROM forum_posts p
                   JOIN forum_sections s ON p.section_id = s.id
                   WHERE s.course_id = %s AND (p.title LIKE %s OR p.content LIKE %s)""",
                (course_id, f"%{keyword}%", f"%{keyword}%")
            )
            total = cur.fetchone()["total"]
            offset = (page - 1) * page_size
            cur.execute(
                """SELECT p.*, u.username, s.name AS section_name
                   FROM forum_posts p
                   JOIN users u ON p.user_id = u.id
                   JOIN forum_sections s ON p.section_id = s.id
                   WHERE s.course_id = %s AND (p.title LIKE %s OR p.content LIKE %s)
                   ORDER BY p.created_at DESC
                   LIMIT %s OFFSET %s""",
                (course_id, f"%{keyword}%", f"%{keyword}%", page_size, offset)
            )
            return {"total": total, "page": page, "page_size": page_size,
                    "items": cur.fetchall()}
    finally:
        conn.close()


def toggle_favorite(user_id: int, post_id: int, action: str) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if action == "add":
                cur.execute(
                    "INSERT IGNORE INTO forum_favorites (user_id, post_id) VALUES (%s, %s)",
                    (user_id, post_id),
                )
                favorited = True
            else:
                cur.execute(
                    "DELETE FROM forum_favorites WHERE user_id = %s AND post_id = %s",
                    (user_id, post_id),
                )
                favorited = False
            conn.commit()
            return favorited
    finally:
        conn.close()


def is_post_favorited(user_id: int, post_id: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM forum_favorites WHERE user_id = %s AND post_id = %s",
                (user_id, post_id),
            )
            return cur.fetchone() is not None
    finally:
        conn.close()


def get_user_favorites(user_id: int) -> list:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT p.*, u.username, s.name AS section_name,
                          f.created_at AS favorited_at, TRUE AS is_favorited
                   FROM forum_favorites f
                   JOIN forum_posts p ON f.post_id = p.id
                   JOIN users u ON p.user_id = u.id
                   JOIN forum_sections s ON p.section_id = s.id
                   WHERE f.user_id = %s
                   ORDER BY f.created_at DESC""",
                (user_id,),
            )
            return cur.fetchall()
    finally:
        conn.close()


# ================================================================
# 通知（V2 论坛通知功能）
# ================================================================

def create_notification(user_id: int, ntype: str, from_user_id: int,
                        content: str, post_id: int = None,
                        reply_id: int = None) -> int:
    """创建通知。返回通知 ID"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO notifications (user_id, type, post_id, reply_id, from_user_id, content)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (user_id, ntype, post_id, reply_id, from_user_id, content)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_unread_notification_count(user_id: int) -> int:
    """获取未读通知数量"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = %s AND is_read = FALSE",
                (user_id,)
            )
            row = cur.fetchone()
            return row["cnt"] if row else 0
    finally:
        conn.close()


def list_notifications(user_id: int, page: int = 1, page_size: int = 20) -> dict:
    """分页查询用户通知列表"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total FROM notifications WHERE user_id = %s",
                (user_id,)
            )
            total = cur.fetchone()["total"]
            offset = (page - 1) * page_size
            cur.execute(
                """SELECT n.*, fu.username AS from_username
                   FROM notifications n
                   JOIN users fu ON n.from_user_id = fu.id
                   WHERE n.user_id = %s
                   ORDER BY n.created_at DESC
                   LIMIT %s OFFSET %s""",
                (user_id, page_size, offset)
            )
            return {"total": total, "page": page, "page_size": page_size,
                    "items": cur.fetchall()}
    finally:
        conn.close()


def mark_notification_read(notification_id: int) -> bool:
    """标记单条通知为已读。返回是否成功"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            affected = cur.execute(
                "UPDATE notifications SET is_read = TRUE WHERE id = %s",
                (notification_id,)
            )
            conn.commit()
            return affected > 0
    finally:
        conn.close()


def mark_all_notifications_read(user_id: int) -> int:
    """将用户所有通知标记为已读。返回影响行数"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            affected = cur.execute(
                "UPDATE notifications SET is_read = TRUE WHERE user_id = %s AND is_read = FALSE",
                (user_id,)
            )
            conn.commit()
            return affected
    finally:
        conn.close()


# ================================================================
# 学情分析辅助查询（V2 新增）
# ================================================================

def get_submission_stats(user_id: int, course_id: int) -> dict:
    """获取学生做题统计数据"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT
                    COUNT(*) AS total_submissions,
                    SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct_count,
                    AVG(s.score) AS avg_score
                   FROM submissions s
                   JOIN questions q ON s.question_id = q.id
                   WHERE s.user_id = %s AND q.course_id = %s""",
                (user_id, course_id)
            )
            stats = cur.fetchone()
            return stats or {"total_submissions": 0, "correct_count": 0, "avg_score": 0}
    finally:
        conn.close()


def get_class_stats(course_id: int) -> list:
    """获取班级学情统计，避免作答与学习进度联表造成笛卡尔积。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT u.id AS user_id, u.username,
                    COALESCE(sub.total_submissions, 0) AS total_submissions,
                    COALESCE(sub.correct_count, 0) AS correct_count,
                    COALESCE(sub.avg_score, 0) AS avg_score,
                    COALESCE(sp.marked_nodes, 0) AS marked_nodes,
                    COALESCE(sp.mastered_nodes, 0) AS mastered_nodes
                   FROM users u
                   JOIN enrollments e ON u.id = e.user_id AND e.course_id = %s
                   LEFT JOIN (
                       SELECT s.user_id,
                              COUNT(DISTINCT s.id) AS total_submissions,
                              SUM(CASE WHEN s.is_correct = TRUE THEN 1 ELSE 0 END) AS correct_count,
                              AVG(s.score) AS avg_score
                       FROM submissions s
                       WHERE s.question_id IN (
                           SELECT id FROM questions WHERE course_id = %s
                       )
                       GROUP BY s.user_id
                   ) sub ON sub.user_id = u.id
                   LEFT JOIN (
                       SELECT user_id,
                              COUNT(DISTINCT node_id) AS marked_nodes,
                              SUM(CASE WHEN status = 'mastered' THEN 1 ELSE 0 END) AS mastered_nodes
                       FROM study_progress
                       WHERE course_id = %s
                       GROUP BY user_id
                   ) sp ON sp.user_id = u.id
                   WHERE u.role = 'student'""",
                (course_id, course_id, course_id)
            )
            return cur.fetchall()
    finally:
        conn.close()
