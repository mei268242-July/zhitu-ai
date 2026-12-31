"""
题库管理端路由（B 角色，团队开发手册归属）

prefix: /api/quiz-mgmt
职责（团队开发手册原文）：题库 CRUD、试卷 CRUD、作答记录查询、错题本浏览

说明：本文件承接团队开发手册规划给 B 的 quiz_mgmt.py 职责。
      现有 quiz.py（A/C）中的对应端点待 A/C 迁移到本文件后，
      本文件可改回 /api/quiz prefix 并由 A/C 移除原文件重复端点。

不纳入端点（归 A，AI 相关）：
  - POST /generate             （AI 出题，手册第 166 行）
  - POST /submission/submit    （AI 批改，手册第 167 行）
  - POST /wrong-book/redo/{id} （含 AI 批改）
"""
from fastapi import APIRouter, Depends, Form, HTTPException
from mysql_client import (
    get_connection,
    list_questions, create_question,
    update_question, delete_question, batch_create_questions,
    create_exam, get_exam, add_exam_questions,
    update_exam_status, delete_exam, get_exam_submissions,
    list_submissions, get_submission, get_wrong_book,
    update_exam, set_exam_questions, add_exam_question,
    remove_exam_question, batch_delete_questions,
)
from routes.common import get_current_user, require_course_access, require_self_or_teacher, require_teacher
from neo4j_client import get_published_graph
import json
import traceback

router = APIRouter(prefix="/api/quiz", tags=["题库管理模块"])


def _require_course_owner(course_id: int, current_user: dict) -> None:
    """教师只能管理自己创建的课程资源。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT teacher_id FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
    finally:
        conn.close()
    if not course:
        raise HTTPException(status_code=404, detail="课程不存在")
    if course["teacher_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="无权管理其他教师的课程")


def _require_exam_owner(exam_id: int, current_user: dict) -> dict:
    exam = get_exam(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="试卷不存在")
    _require_course_owner(exam["course_id"], current_user)
    return exam


def _require_question_owner(question_id: int, current_user: dict) -> None:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT course_id FROM questions WHERE id = %s", (question_id,))
            question = cur.fetchone()
    finally:
        conn.close()
    if not question:
        raise HTTPException(status_code=404, detail="题目不存在")
    _require_course_owner(question["course_id"], current_user)


def _ensure_exam_has_no_submissions(exam_id: int) -> None:
    """已有作答记录的试卷必须保留题目组成和历史数据。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM submissions WHERE exam_id = %s LIMIT 1", (exam_id,))
            has_submission = cur.fetchone() is not None
    finally:
        conn.close()
    if has_submission:
        raise HTTPException(
            status_code=409,
            detail="该试卷已有作答记录，不能删除或修改题目；请关闭并归档试卷",
        )


# ================================================================
# 题库管理
# ================================================================

@router.post("/create")
async def create_question_route(
    course_id: int = Form(...),
    type: str = Form(...),
    stem: str = Form(...),
    answer: str = Form(...),
    options_json: str = Form(""),
    analysis: str = Form(""),
    difficulty: str = Form("medium"),
    node_ids_json: str = Form("[]"),
    created_by: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """手动创建题目"""
    _require_course_owner(course_id, current_user)
    created_by = current_user["user_id"]
    options = json.loads(options_json) if options_json else None
    node_ids = json.loads(node_ids_json) if node_ids_json else None
    qid = create_question(
        course_id=course_id, qtype=type, stem=stem,
        answer=answer, options=options, analysis=analysis,
        difficulty=difficulty, source="manual", created_by=created_by,
        node_ids=node_ids,
    )
    return {"success": True, "question_id": qid}


@router.put("/{qid}")
async def update_question_route(
    qid: int,
    stem: str = Form(None),
    answer: str = Form(None),
    analysis: str = Form(None),
    difficulty: str = Form(None),
    options_json: str = Form(None),
    node_ids_json: str = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """修改题目"""
    _require_question_owner(qid, current_user)
    kwargs = {}
    if stem is not None: kwargs["stem"] = stem
    if answer is not None: kwargs["answer"] = answer
    if analysis is not None: kwargs["analysis"] = analysis
    if difficulty is not None: kwargs["difficulty"] = difficulty
    if options_json is not None:
        kwargs["options"] = json.loads(options_json) if options_json else None
    if node_ids_json is not None:
        kwargs["node_ids"] = json.loads(node_ids_json) if node_ids_json else None

    if not kwargs:
        raise HTTPException(status_code=400, detail="没有提供要修改的字段")

    update_question(qid, **kwargs)
    return {"success": True}


@router.delete("/{qid}")
async def delete_question_route(
    qid: int,
    current_user: dict = Depends(require_teacher),
):
    """删除题目（question_kp_tags 因 ON DELETE CASCADE 自动清理）"""
    _require_question_owner(qid, current_user)
    deleted = delete_question(qid)
    if not deleted:
        raise HTTPException(status_code=404, detail="题目不存在")
    return {"success": True}


@router.get("/list/{course_id}")
async def list_questions_route(
    course_id: int,
    node_id: str = None,
    chapter_id: int = None,
    type: str = None,
    difficulty: str = None,
    keyword: str = None,
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(require_teacher),
):
    """按条件筛选题目。chapter_id 筛选某章节下所有知识点的题目"""
    _require_course_owner(course_id, current_user)
    node_ids = None
    if chapter_id:
        from neo4j_client import get_full_graph
        graph = get_full_graph(course_id)
        node_ids = [n["id"] for n in graph.get("nodes", [])
                    if str(n.get("chapter_id", "")) == str(chapter_id)]
    result = list_questions(
        course_id=course_id, node_id=node_id if not chapter_id else None,
        node_ids=node_ids,
        qtype=type, difficulty=difficulty, keyword=keyword,
        page=page, page_size=page_size,
    )
    # 解析 options JSON 字符串为数组
    for item in result.get("items", []):
        opts = item.get("options")
        if isinstance(opts, str):
            try:
                item["options"] = json.loads(opts)
            except (json.JSONDecodeError, TypeError):
                item["options"] = None
    return result


@router.post("/import")
async def import_questions(
    questions_json: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """批量导入题目"""
    questions_data = json.loads(questions_json)
    if not isinstance(questions_data, list):
        raise HTTPException(status_code=400, detail="questions_json 需为题目数组")
    for question in questions_data:
        course_id = question.get("course_id")
        if not course_id:
            raise HTTPException(status_code=400, detail="每道题必须包含 course_id")
        _require_course_owner(int(course_id), current_user)
    count = batch_create_questions(questions_data)
    return {"success": True, "imported": count}


@router.get("/export/{course_id}")
async def export_questions(course_id: int, current_user: dict = Depends(require_teacher)):
    """导出课程题库（全量 JSON，V2 新增）"""
    _require_course_owner(course_id, current_user)
    questions = list_questions(
        course_id=course_id, page=1, page_size=10000,
    )
    return {
        "course_id": course_id,
        "count": len(questions) if isinstance(questions, list) else 0,
        "questions": questions,
    }


# ================================================================
# 试卷管理
# ================================================================

@router.post("/exam/create")
async def create_exam_route(
    course_id: int = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    total_score: int = Form(100),
    created_by: int = Form(None),
    questions_json: str = Form("[]"),
    current_user: dict = Depends(require_teacher),
):
    """
    创建试卷（手动选题）
    questions_json: [{question_id, score, order_num}, ...]
    """
    _require_course_owner(course_id, current_user)
    created_by = current_user["user_id"]
    questions = json.loads(questions_json)
    for question in questions:
        qid = question.get("question_id")
        if qid is None or not str(qid).strip():
            raise HTTPException(status_code=400, detail="题目缺少有效的 question_id，请重新生成题目后再发布")
        _require_question_owner(int(qid), current_user)
    eid = create_exam(
        course_id=course_id, title=title,
        description=description, total_score=total_score, created_by=created_by,
    )
    if questions:
        add_exam_questions(eid, questions)
    return {"success": True, "exam_id": eid}


@router.get("/exam/{exam_id}")
async def get_exam_route(exam_id: int, current_user: dict = Depends(require_teacher)):
    exam = _require_exam_owner(exam_id, current_user)
    return exam


@router.put("/exam/{exam_id}/publish")
async def publish_exam_route(exam_id: int, current_user: dict = Depends(require_teacher)):
    """发布试卷"""
    _require_exam_owner(exam_id, current_user)
    update_exam_status(exam_id, "published")
    return {"success": True}


@router.put("/exam/{exam_id}/close")
async def close_exam_route(exam_id: int, current_user: dict = Depends(require_teacher)):
    """关闭考试"""
    _require_exam_owner(exam_id, current_user)
    update_exam_status(exam_id, "closed")
    return {"success": True}


@router.delete("/exam/{exam_id}")
async def delete_exam_route(exam_id: int, current_user: dict = Depends(require_teacher)):
    """删除试卷（exam_questions 因 ON DELETE CASCADE 自动清理）"""
    _require_exam_owner(exam_id, current_user)
    _ensure_exam_has_no_submissions(exam_id)
    deleted = delete_exam(exam_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="试卷不存在")
    return {"success": True}


@router.put("/exam/{exam_id}")
async def edit_exam_route(
    exam_id: int,
    title: str = Form(None),
    description: str = Form(None),
    total_score: int = Form(None),
    questions_json: str = Form(""),
    current_user: dict = Depends(require_teacher),
):
    """
    编辑试卷（D-2）
    - title / total_score：修改标题与总分
    - questions_json（可选）：整体替换题目组成 [{question_id, score, order_num}, ...]
    """
    _require_exam_owner(exam_id, current_user)
    update_exam(
        exam_id, title=title, description=description, total_score=total_score
    )
    if questions_json:
        _ensure_exam_has_no_submissions(exam_id)
        questions = json.loads(questions_json)
        for question in questions:
            _require_question_owner(int(question["question_id"]), current_user)
        set_exam_questions(exam_id, questions)
    return {"success": True}


@router.post("/exam/{exam_id}/questions")
async def add_exam_question_route(
    exam_id: int,
    question_id: int = Form(...),
    score: int = Form(0),
    order_num: int = Form(0),
    current_user: dict = Depends(require_teacher),
):
    """向已有试卷添加题目（D-2）"""
    _require_exam_owner(exam_id, current_user)
    _require_question_owner(question_id, current_user)
    _ensure_exam_has_no_submissions(exam_id)
    ok = add_exam_question(exam_id, question_id, score, order_num)
    if not ok:
        raise HTTPException(status_code=409, detail="该题已存在于试卷中")
    return {"success": True}


@router.delete("/exam/{exam_id}/questions/{question_id}")
async def remove_exam_question_route(
    exam_id: int, question_id: int,
    current_user: dict = Depends(require_teacher),
):
    """从试卷移除题目（D-2）"""
    _require_exam_owner(exam_id, current_user)
    _ensure_exam_has_no_submissions(exam_id)
    removed = remove_exam_question(exam_id, question_id)
    if not removed:
        raise HTTPException(status_code=404, detail="试卷中不存在该题")
    return {"success": True}


@router.post("/batch-delete")
async def batch_delete_questions_route(
    qids_json: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """批量删除题目（D-2）"""
    qids = json.loads(qids_json)
    if not isinstance(qids, list):
        raise HTTPException(status_code=400, detail="qids_json 需为题目ID数组")
    for qid in qids:
        _require_question_owner(int(qid), current_user)
    deleted = batch_delete_questions(qids)
    return {"success": True, "deleted": deleted}


# ================================================================
# 作答记录查询
# ================================================================

@router.get("/submission/{submission_id}")
async def get_submission_route(submission_id: int, current_user: dict = Depends(get_current_user)):
    sub = get_submission(submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="作答记录不存在")
    # 三层校验：作答记录归属本人/本课程教师，且当前用户可访问该课程
    require_self_or_teacher(sub["user_id"], current_user)
    course_id = _submission_course_id(sub["question_id"])
    if course_id is not None:
        require_course_access(course_id, current_user)
    return sub


def _submission_course_id(question_id: int):
    """作答记录表不含课程字段，通过题目反查课程归属。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT course_id FROM questions WHERE id = %s", (question_id,))
            row = cur.fetchone()
            return row["course_id"] if row else None
    finally:
        conn.close()


@router.get("/submission/user/{user_id}/{course_id}")
async def list_user_submissions(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    require_self_or_teacher(user_id, current_user)
    return list_submissions(user_id=user_id, course_id=course_id)


@router.get("/submission/exam/{exam_id}")
async def list_exam_submissions(exam_id: int, current_user: dict = Depends(require_teacher)):
    _require_exam_owner(exam_id, current_user)
    return get_exam_submissions(exam_id)


# ================================================================
# 错题本浏览
# ================================================================

def _attach_kp_names(rows: list, course_id: int) -> list:
    """为错题附加关联知识点名称（node_id → name，仅读取已发布图谱快照）。

    前端错题卡片据此渲染知识点标签，不再显示「未关联知识点」占位。
    """
    if not rows:
        return rows
    name_map = {}
    try:
        graph = get_published_graph(course_id) or {}
        name_map = {
            node["id"]: node.get("label") or node.get("name") or node["id"]
            for node in graph.get("nodes", [])
        }
    except Exception:
        name_map = {}
    result = []
    for row in rows:
        item = dict(row)
        kp_ids = [s for s in str(item.get("kp_node_ids") or "").split(",") if s]
        item["kp_nodes"] = [{"id": nid, "name": name_map.get(nid, nid)} for nid in kp_ids]
        result.append(item)
    return result


@router.get("/wrong-book/{user_id}/{course_id}")
async def get_wrong_book_route(
    user_id: int, course_id: int, node_id: str = None,
    current_user: dict = Depends(get_current_user),
):
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    rows = get_wrong_book(user_id, course_id, node_id)
    rows = _attach_kp_names(rows, course_id)
    # 补上「你的答案」：该生在这题上最近一次有实际内容的作答
    try:
        from services.wrong_remediation_service import attach_latest_answers
        attach_latest_answers(user_id, rows)
    except Exception:
        traceback.print_exc()
    return rows

