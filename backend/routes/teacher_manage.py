"""
教师管理端路由（B 角色，团队开发手册归属）

prefix: /api/teacher
职责（团队开发手册原文）：课程创建、章节树（章→节）、上课标记、教学日志

说明：本文件承接团队开发手册规划给 B 的 teacher_manage.py 职责。
      现有 teacher.py（A）中的对应端点待 A 迁移到本文件后，
      本文件可改回 /api/teacher prefix 并由 A 移除原文件重复端点。
"""
from fastapi import APIRouter, Depends, Form, HTTPException
from routes.common import require_owned_course, require_teacher
from config import UPLOAD_DIR
from mysql_client import (
    get_connection, create_course,
    get_chapter_tree, save_teaching_log, get_teaching_logs,
    get_document_records, delete_document_record,
    get_chapter_tree_with_nodes, auto_parse_and_bind_document,
    parse_filename, update_course_node_count, delete_chapter,
    create_chapter, get_chapter_scope, rename_chapter,
)
from neo4j_client import (mark_taught,
                          get_nodes_by_source_document,
                          get_all_nodes,
                          remove_document_from_graph,
                          delete_nodes_in_chapters,
                          rename_chapter_structure_nodes,
                          touch_draft)  # B 调 A（只调用不编辑）
import os

router = APIRouter(
    prefix="/api/teacher",
    tags=["教师管理模块"],
    dependencies=[Depends(require_owned_course)],
)


def _get_owned_document(doc_id: int, current_user: dict) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT d.* FROM documents d
                   JOIN courses c ON c.id = d.course_id
                   WHERE d.id = %s AND c.teacher_id = %s""",
                (doc_id, current_user["user_id"]),
            )
            document = cur.fetchone()
    finally:
        conn.close()
    if not document:
        raise HTTPException(status_code=404, detail="文档不存在或无权访问")
    return document


# ================================================================
# 课程管理
# ================================================================

@router.post("/course/create")
async def create_course_endpoint(
    name: str = Form(...),
    teacher_id: int = Form(...),
    description: str = Form(""),
    dify_kb_id: str = Form(""),
    current_user: dict = Depends(require_teacher),
):
    """创建新课程，自动生成 6 位课程码"""
    teacher_id = current_user["user_id"]
    course_id = create_course(name, teacher_id, description, dify_kb_id)
    return {"success": True, "course_id": course_id}


@router.get("/courses/{teacher_id}")
async def list_teacher_courses(
    teacher_id: int,
    current_user: dict = Depends(require_teacher),
):
    """查询教师名下的所有课程"""
    teacher_id = current_user["user_id"]
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, name, description, course_code, node_count,
                          (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = courses.id) AS student_count,
                          created_at
                   FROM courses
                   WHERE teacher_id = %s
                   ORDER BY created_at DESC""",
                (teacher_id,)
            )
            courses = list(cur.fetchall())
    finally:
        conn.close()
    # Cached extraction totals can outlive a cleared draft. Show current nodes.
    for course in courses:
        course['node_count'] = len(get_all_nodes(int(course['id'])))
    return courses


# ================================================================
# 章节树查询（章→节，供题库/组卷/学情复用，保留）
# ================================================================


@router.get("/chapter/{course_id}")
async def get_chapters(course_id: int):
    """获取课程章节树"""
    return get_chapter_tree(course_id)


def _ensure_owned_chapter(chapter_id: int, teacher_id: int) -> dict:
    """确保章节属于当前教师，防止仅凭 chapter_id 越权修改。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT cs.id, cs.course_id, cs.parent_id, cs.title FROM chapter_sections cs
                   JOIN courses c ON c.id = cs.course_id
                   WHERE cs.id = %s AND c.teacher_id = %s""",
                (chapter_id, teacher_id),
            )
            chapter = cur.fetchone()
            if not chapter:
                raise HTTPException(status_code=403, detail="无权操作该章节")
    finally:
        conn.close()
    return chapter


def _clean_chapter_title(title: str) -> str:
    cleaned = " ".join((title or "").strip().split())
    if not cleaned:
        raise HTTPException(status_code=400, detail="章节名称不能为空")
    if len(cleaned) > 200:
        raise HTTPException(status_code=400, detail="章节名称不能超过 200 个字符")
    return cleaned


def _ensure_unique_chapter_title(
    course_id: int,
    parent_id: int | None,
    title: str,
    exclude_id: int | None = None,
) -> None:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            sql = (
                "SELECT id FROM chapter_sections WHERE course_id = %s AND title = %s "
                "AND ((parent_id IS NULL AND %s IS NULL) OR parent_id = %s)"
            )
            params: list = [course_id, title, parent_id, parent_id]
            if exclude_id is not None:
                sql += " AND id <> %s"
                params.append(exclude_id)
            cur.execute(sql, params)
            if cur.fetchone():
                raise HTTPException(status_code=409, detail="同级目录下已存在同名章节")
    finally:
        conn.close()


@router.post("/chapter")
async def create_chapter_endpoint(
    course_id: int = Form(...),
    title: str = Form(...),
    parent_id: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """在图谱编辑器中新增章或节。"""
    cleaned_title = _clean_chapter_title(title)
    if parent_id is not None:
        parent = _ensure_owned_chapter(parent_id, current_user["user_id"])
        if int(parent["course_id"]) != course_id or parent.get("parent_id") is not None:
            raise HTTPException(status_code=400, detail="父章节不属于当前课程或不是章")
    _ensure_unique_chapter_title(course_id, parent_id, cleaned_title)
    chapter_id = create_chapter(course_id, cleaned_title, parent_id)
    return {"success": True, "chapter_id": chapter_id}


@router.put("/chapter/{chapter_id}")
async def rename_chapter_endpoint(
    chapter_id: int,
    course_id: int = Form(...),
    title: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """在图谱编辑器中修改章或节名称。"""
    chapter = _ensure_owned_chapter(chapter_id, current_user["user_id"])
    if int(chapter["course_id"]) != course_id:
        raise HTTPException(status_code=400, detail="章节不属于当前课程")
    cleaned_title = _clean_chapter_title(title)
    _ensure_unique_chapter_title(
        course_id, chapter.get("parent_id"), cleaned_title, exclude_id=chapter_id,
    )
    success = rename_chapter(chapter_id, cleaned_title)
    updated_graph_nodes = 0
    if success:
        updated_graph_nodes = rename_chapter_structure_nodes(
            course_id, str(chapter["title"]), cleaned_title,
        )
        touch_draft(course_id)
    return {
        "success": success,
        "chapter_id": chapter_id,
        "updated_graph_nodes": updated_graph_nodes,
    }


@router.delete("/chapter/{chapter_id}")
async def delete_chapter_endpoint(
    chapter_id: int,
    course_id: int = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """删除章或节，并同步删除其下知识点及图谱关系。"""
    chapter = _ensure_owned_chapter(chapter_id, current_user["user_id"])
    if int(chapter["course_id"]) != course_id:
        raise HTTPException(status_code=400, detail="章节不属于当前课程")
    scope = get_chapter_scope(chapter_id)
    if not scope:
        raise HTTPException(status_code=404, detail="章节不存在")
    deleted_nodes = delete_nodes_in_chapters(
        course_id, scope["chapter_ids"], scope["chapter_titles"],
    )
    success = delete_chapter(chapter_id)
    if success:
        remaining_nodes = len(get_all_nodes(course_id))
        update_course_node_count(course_id, remaining_nodes)
        touch_draft(course_id)
    return {
        "success": success,
        "deleted_id": chapter_id,
        "deleted_nodes": deleted_nodes,
        "remaining_nodes": remaining_nodes if success else None,
    }


# ================================================================
# 上课标记 / 教学日志
# ================================================================

@router.post("/teaching-log")
async def record_teaching(
    teacher_id: int = Form(...),
    course_id: int = Form(...),
    chapter_id: int = Form(None),
    section_id: int = Form(None),
    node_id: str = Form(None),
    notes: str = Form(None),
):
    """记录上课标记（同步写入 Neo4j TAUGHT 关系）"""
    log_id = save_teaching_log(
        teacher_id, course_id, chapter_id, section_id, node_id, notes
    )
    if node_id:
        mark_taught(teacher_id, node_id, course_id)
    return {"success": True, "log_id": log_id}


@router.get("/teaching-log/{course_id}")
async def list_teaching_logs(course_id: int):
    """查看上课记录"""
    return get_teaching_logs(course_id)


# ================================================================
# 文档记录
# ================================================================

@router.get("/documents/{course_id}")
async def list_documents(course_id: int):
    """查询课程上传文档记录（历史版本）"""
    return get_document_records(course_id)


@router.delete("/documents/{doc_id}")
async def remove_document(
    doc_id: int,
    current_user: dict = Depends(require_teacher),
):
    """删除文档记录"""
    document = _get_owned_document(doc_id, current_user)
    graph_result = remove_document_from_graph(document["course_id"], document["filename"])
    update_course_node_count(document["course_id"], graph_result["remaining_nodes"])
    file_path = os.path.abspath(document["file_path"])
    upload_root = os.path.abspath(UPLOAD_DIR)
    if os.path.commonpath([file_path, upload_root]) == upload_root and os.path.isfile(file_path):
        os.remove(file_path)
    ok = delete_document_record(doc_id)
    return {"success": ok, **graph_result}


@router.get("/documents/{doc_id}/quality")
async def get_document_quality(
    doc_id: int,
    current_user: dict = Depends(require_teacher),
):
    """返回自动质量报告、抽样节点和教师人工验证准确率。"""
    document = _get_owned_document(doc_id, current_user)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT COUNT(*) AS sample_size,
                          COALESCE(SUM(is_correct), 0) AS correct_count
                   FROM extraction_validations WHERE document_id = %s""",
                (doc_id,),
            )
            metrics = cur.fetchone()
            cur.execute(
                """SELECT node_id, is_correct, notes, validated_at
                   FROM extraction_validations WHERE document_id = %s""",
                (doc_id,),
            )
            validations = {row["node_id"]: row for row in cur.fetchall()}
    finally:
        conn.close()

    sample_size = metrics["sample_size"] or 0
    correct_count = int(metrics["correct_count"] or 0)
    accuracy = round(correct_count / sample_size * 100, 2) if sample_size else None
    nodes = get_nodes_by_source_document(document["course_id"], document["filename"])
    for node in nodes:
        node["validation"] = validations.get(node["node_id"])
    return {
        "document_id": doc_id,
        "filename": document["filename"],
        "quality_score": document.get("quality_score"),
        "needs_review": bool(document.get("needs_review")),
        "quality_report": document.get("quality_report"),
        "workflow_stats": document.get("workflow_stats"),
        "human_validation": {
            "sample_size": sample_size,
            "correct_count": correct_count,
            "accuracy": accuracy,
            "passes_70_percent": accuracy is not None and accuracy >= 70,
        },
        "nodes": nodes,
    }


@router.post("/documents/{doc_id}/validation")
async def validate_extracted_node(
    doc_id: int,
    node_id: str = Form(...),
    is_correct: bool = Form(...),
    notes: str = Form(""),
    current_user: dict = Depends(require_teacher),
):
    document = _get_owned_document(doc_id, current_user)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO extraction_validations
                   (document_id, course_id, node_id, reviewer_id, is_correct, notes)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE reviewer_id=VALUES(reviewer_id),
                     is_correct=VALUES(is_correct), notes=VALUES(notes)""",
                (doc_id, document["course_id"], node_id,
                 current_user["user_id"], is_correct, notes),
            )
            conn.commit()
    finally:
        conn.close()
    return {"success": True}


# ================================================================
# V2.1 新增：章节带节点查询 + 文件名智能解析
# ================================================================

@router.get("/chapter/{course_id}/with-nodes")
async def get_chapters_with_nodes(course_id: int):
    """
    获取课程章节树，每个节附带其绑定的知识点节点列表。
    用于左侧面板动态渲染章→节→实体树。
    """
    return get_chapter_tree_with_nodes(course_id)


@router.post("/documents/{doc_id}/parse-chapter")
async def parse_document_chapter(
    doc_id: int,
    course_id: int = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """
    根据文档文件名智能解析章节信息，自动创建章/节并绑定该课程下未分类节点。
    每次上传文件后调用此接口自动归类。
    """
    document = _get_owned_document(doc_id, current_user)
    if document["course_id"] != course_id:
        raise HTTPException(status_code=400, detail="文档不属于当前课程")
    result = auto_parse_and_bind_document(doc_id, course_id)
    return {"success": True, **result}


@router.get("/documents/{course_id}/parsed-list")
async def list_documents_with_parsing(course_id: int):
    """
    获取文档列表并附带文件名解析结果。
    返回: [{id, filename, file_type, uploaded_at, parsed: {chapter_title, section_title, sort_key}}]
    """
    docs = get_document_records(course_id)
    for doc in docs:
        doc["parsed"] = parse_filename(doc["filename"])
    # 按解析出的排序键排列
    docs.sort(key=lambda d: d["parsed"]["sort_key"])
    return docs


@router.get("/course/{course_id}/students")
async def list_enrolled_students(course_id: int):
    """
    获取选修该课程的学生列表（供教师端学情视图切换）。
    返回: [{user_id, username}]
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT u.id AS user_id, u.username
                   FROM users u
                   JOIN enrollments e ON e.user_id = u.id
                   WHERE e.course_id = %s
                   ORDER BY u.username""",
                (course_id,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [{"user_id": r["user_id"], "username": r["username"]} for r in rows]
