"""
做题模块 —— AI 出题与批改接口
负责人：人员A（AI引擎+图谱核心）

按照设计文档4.5/4.6/6.5/10.2/10.4节规范
- AI 生成题目并自动入库
- 提交答案 → AI 批改
- 错题重做（含 AI 批改）
- 提交记录查询
- 错题本查询
"""
import traceback
from fastapi import APIRouter, Depends, Form, HTTPException, Query
from routes.common import get_current_user, require_course_access, require_self_or_teacher, require_teacher
from quiz_service import (
    ai_generate_and_save,
    submit_and_grade,
    submit_answer,
    redo_wrong_question,
    redo_wrong,
    get_wrong_questions,
    get_question_stats,
    get_exam_list,
    get_exam_detail,
    submit_exam,
    redo_exam,
    get_chapter_analytics,
    ai_generate_exam,
    publish_quiz_set,
    get_exam_analytics,
    get_teacher_exam_list,
)

# ── 原有路由（保持向后兼容）──
router = APIRouter(
    prefix="/api/quiz",
    tags=["做题模块-AI"],
    dependencies=[Depends(get_current_user)],
)

# ── 设计文档规范路由 ──
submission_router = APIRouter(
    prefix="/api/submission",
    tags=["做题模块-提交记录"],
    dependencies=[Depends(get_current_user)],
)
wrong_book_router = APIRouter(
    prefix="/api/wrong-book",
    tags=["做题模块-错题本"],
    dependencies=[Depends(get_current_user)],
)


# ================================================================
# AI 出题
# ================================================================

@router.post("/generate")
async def generate_questions(
    course_id: int = Form(...),
    knowledge_points: str = Form(...),
    question_types: str = Form("choice"),
    difficulty: str = Form("mixed"),
    count: int = Form(5),
    created_by: int = Form(None),
    chapter_id: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """AI生成题目并自动入库"""
    try:
        require_course_access(course_id, current_user)
        created_by = current_user["user_id"]
        saved = ai_generate_and_save(
            course_id=course_id,
            knowledge_points=knowledge_points,
            question_types=question_types,
            difficulty=difficulty,
            count=count,
            created_by=created_by,
            chapter_id=chapter_id,
        )
        return {"success": True, "questions": saved, "count": len(saved)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"AI出题失败，请检查AI服务是否可用: {str(e)[:200]}")


# ================================================================
# 作答与 AI 批改
# ================================================================

@router.post("/submission/submit")
async def submit_answer_route(
    user_id: int = Form(...),
    question_id: int = Form(...),
    student_answer: str = Form(...),
    course_id: int = Form(None),
    exam_id: int = Form(None),
    current_user: dict = Depends(get_current_user),
):
    """提交答案 → AI批改 → 结果入库（向后兼容旧路由）"""
    try:
        require_self_or_teacher(user_id, current_user)
        if current_user.get("role") != "teacher":
            user_id = current_user["user_id"]
        result = submit_and_grade(
            user_id=user_id, question_id=question_id,
            student_answer=student_answer, course_id=course_id,
            exam_id=exam_id,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"AI批改服务暂时不可用，请稍后重试: {str(e)[:200]}")

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"success": True, **result}


# ================================================================
# 题目管理（V2.1 新增 — 删除 / 答题统计）
# ================================================================

@router.get("/{qid}/stats")
async def get_question_stats_route(qid: int):
    """
    获取题目答题统计
    返回: {success, total_attempts, correct_count, correct_rate}
    """
    try:
        stats = get_question_stats(qid)
        return {"success": True, **stats}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="获取答题统计失败，请稍后重试")


# ================================================================
# 设计文档规范接口 V2.0
# ================================================================

# ── POST /api/submission/submit ──
@submission_router.post("/submit")
async def submit_api(
    user_id: int = Form(...),
    question_id: int = Form(...),
    student_answer: str = Form(...),
    course_id: int = Form(None),
    exam_id: int = Form(None),
    current_user: dict = Depends(get_current_user),
):
    """
    学生提交答案 → AI批改 → 记录入库
    按照设计文档4.6/6.5节规范
    """
    try:
        require_self_or_teacher(user_id, current_user)
        if current_user.get("role") != "teacher":
            user_id = current_user["user_id"]
        result = submit_answer(
            user_id=user_id, question_id=question_id,
            student_answer=student_answer, course_id=course_id,
            exam_id=exam_id,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=503,
            detail="AI批改服务暂时不可用，请稍后重试"
        )

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"success": True, **result}


# ── GET /api/submission/user/{uid}/{cid} ──
@submission_router.get("/user/{uid}/{cid}")
async def get_user_submissions(
    uid: int,
    cid: int,
    current_user: dict = Depends(get_current_user),
):
    """
    获取学生提交记录
    按照设计文档6.5节规范
    """
    try:
        require_self_or_teacher(uid, current_user)
        from mysql_client import list_submissions
        submissions = list_submissions(user_id=uid, course_id=cid)
        return {"success": True, "submissions": submissions, "count": len(submissions)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"查询提交记录失败: {str(e)[:200]}")


# ── POST /api/quiz/wrong-book/redo/{wrong_id}（向后兼容）──
@router.post("/wrong-book/redo/{wrong_id}")
async def redo_wrong_route_v1(
    wrong_id: int,
    user_id: int = Form(...),
    student_answer: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """重做错题（向后兼容旧路由）"""
    try:
        require_self_or_teacher(user_id, current_user)
        if current_user.get("role") != "teacher":
            user_id = current_user["user_id"]
        result = redo_wrong_question(user_id, wrong_id, student_answer)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"AI批改服务暂时不可用，请稍后重试: {str(e)[:200]}")

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"success": True, **result}


# ── GET /api/wrong-book/{uid}/{cid} ──
@wrong_book_router.get("/{uid}/{cid}")
async def get_wrong_book_route(
    uid: int,
    cid: int,
    current_user: dict = Depends(get_current_user),
):
    """
    获取错题本
    按照设计文档10.2节规范
    """
    try:
        require_self_or_teacher(uid, current_user)
        wrong_list = get_wrong_questions(user_id=uid, course_id=cid)
        return {"success": True, "wrong_book": wrong_list, "count": len(wrong_list)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"查询错题本失败: {str(e)[:200]}")


# ── POST /api/wrong-book/redo/{wid} ──
@wrong_book_router.post("/redo/{wid}")
async def redo_wrong_api(
    wid: int,
    user_id: int = Form(...),
    student_answer: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """
    错题重做 → AI批改
    按照设计文档10.4节规范
    """
    try:
        require_self_or_teacher(user_id, current_user)
        if current_user.get("role") != "teacher":
            user_id = current_user["user_id"]
        result = redo_wrong(
            user_id=user_id, wrong_id=wid,
            student_answer=student_answer,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=503,
            detail="AI批改服务暂时不可用，请稍后重试"
        )

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"success": True, **result}


# ================================================================
# AI 自动组卷（V2.3 新增 —— 分工文档 ExamCreator.vue：手动/AI自动组卷）
# ================================================================

@router.post("/exam/generate")
async def generate_exam_route(
    course_id: int = Form(...),
    knowledge_nodes: str = Form(..., description='知识点范围及权重，JSON格式'),
    question_type_config: str = Form(..., description='题型分布，JSON格式如 {"choice":10,"fill_blank":5}'),
    total_score: int = Form(100),
    difficulty_config: str = Form('{"easy":0.3,"medium":0.5,"hard":0.2}'),
    exam_title: str = Form("综合测试"),
    generate_new: bool = Form(True),
    created_by: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """
    AI 自动组卷 —— 根据知识点范围+题型分布+总分自动生成试卷
    生成后自动入库（题目+试卷+关联），状态为 draft，教师确认后可发布
    """
    # 创建人只能来自 JWT，不能信任客户端传入的 created_by。
    created_by = current_user["user_id"]
    require_course_access(course_id, current_user)
    try:
        result = ai_generate_exam(
            course_id=course_id,
            knowledge_nodes=knowledge_nodes,
            question_type_config=question_type_config,
            total_score=total_score,
            difficulty_config=difficulty_config,
            exam_title=exam_title,
            generate_new=generate_new,
            created_by=created_by,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"AI组卷失败，请检查AI服务是否可用: {str(e)[:200]}")

    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "AI组卷失败"))
    return result


# ================================================================
# 学生端做题练习板块（V2.2 新增 —— 设计文档10.4节）
# ================================================================

@router.get("/exam/list/{course_id}")
async def get_exam_list_route(
    course_id: int,
    student_id: int = Query(None, description="学生ID，不传时返回原始列表"),
    exam_type: str = Query(None, description="练习/考试过滤(practice/exam)"),
    current_user: dict = Depends(get_current_user),
):
    """
    获取习题集列表（含学生作答状态）
    无 student_id 时返回所有已发布试卷（兼容B组）
    """
    require_course_access(course_id, current_user)
    try:
        if current_user.get("role") != "teacher":
            student_id = current_user["user_id"]
        if student_id:
            exam_list = get_exam_list(course_id, student_id)
            if exam_type:
                exam_list = [e for e in exam_list if e.get("exam_type") == exam_type]
            return {"success": True, "exams": exam_list, "count": len(exam_list)}
        else:
            # 无 student_id → 兼容模式：返回原始试卷列表
            from mysql_client import list_exams
            exams = list_exams(course_id, exam_type=exam_type)
            return {"success": True, "exams": exams, "count": len(exams)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取习题集列表失败: {str(e)[:200]}")


@router.get("/exam/detail/{exam_id}")
async def get_exam_detail_route(
    exam_id: int,
    student_id: int = Query(None, description="学生ID，不传时返回原始试卷详情"),
    current_user: dict = Depends(get_current_user),
):
    """
    获取习题集详情（含学生作答情况）
    无 student_id 时返回原始试卷详情（兼容B组 getExam）
    """
    from mysql_client import get_exam as _get_exam
    _exam = _get_exam(exam_id)
    if not _exam:
        raise HTTPException(status_code=404, detail="试卷不存在")
    require_course_access(_exam["course_id"], current_user)
    try:
        # 学生始终只能以自己的身份获取脱敏后的试卷；教师可查看原始详情。
        if current_user.get("role") != "teacher":
            student_id = current_user["user_id"]
        elif student_id is not None:
            require_self_or_teacher(student_id, current_user)

        if student_id:
            detail = get_exam_detail(exam_id, student_id)
            if not detail:
                raise HTTPException(status_code=404, detail="试卷不存在")
            return {"success": True, **detail}
        else:
            # 无 student_id → 兼容模式：返回原始试卷详情
            from mysql_client import get_exam
            exam = get_exam(exam_id)
            if not exam:
                raise HTTPException(status_code=404, detail="试卷不存在")
            # 解析 each question 的 options
            for q in exam.get("questions", []):
                opts = q.get("options")
                if isinstance(opts, str):
                    try: q["options"] = json.loads(opts)
                    except (json.JSONDecodeError, TypeError): q["options"] = None
            return {"success": True, **exam}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取习题集详情失败: {str(e)[:200]}")


@router.post("/exam/submit")
async def submit_exam_route(
    exam_id: int = Form(...),
    student_id: int = Form(...),
    answers_json: str = Form(..., description='JSON格式: {"question_id": "student_answer"}'),
    current_user: dict = Depends(get_current_user),
):
    """
    提交整份试卷 → AI批改 → 结果入库
    AI批改失败时自动降级为规则批改
    """
    import json
    from mysql_client import get_exam as _get_exam
    _exam = _get_exam(exam_id)
    if not _exam:
        raise HTTPException(status_code=404, detail="试卷不存在")
    require_self_or_teacher(student_id, current_user)
    require_course_access(_exam["course_id"], current_user)
    if current_user.get("role") != "teacher":
        student_id = current_user["user_id"]
    # 截止时间校验：若试卷设置了 deadline 且已过期，拒绝提交
    if _exam.get("deadline"):
        try:
            from datetime import datetime
            dl = datetime.strptime(str(_exam["deadline"]), "%Y-%m-%d %H:%M:%S")
            if datetime.now() > dl:
                raise HTTPException(status_code=403, detail="试卷已到截止时间，无法提交")
        except HTTPException:
            raise
        except Exception:
            pass
    try:
        answers = json.loads(answers_json)
    except Exception:
        raise HTTPException(status_code=400, detail="answers_json 格式错误，需为合法JSON")

    try:
        result = submit_exam(exam_id, student_id, answers)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "提交失败"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"提交批改失败: {str(e)[:200]}")


@router.post("/exam/redo/{exam_id}")
async def redo_exam_route(
    exam_id: int,
    student_id: int = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """
    重做试卷 —— 返回打乱顺序后的题目列表
    """
    from mysql_client import get_exam as _get_exam
    _exam = _get_exam(exam_id)
    if not _exam:
        raise HTTPException(status_code=404, detail="试卷不存在")
    require_self_or_teacher(student_id, current_user)
    require_course_access(_exam["course_id"], current_user)
    if current_user.get("role") != "teacher":
        student_id = current_user["user_id"]
    try:
        result = redo_exam(exam_id, student_id)
        if not result:
            raise HTTPException(status_code=404, detail="试卷不存在")
        return {"success": True, **result}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取重做试卷失败: {str(e)[:200]}")


@router.get("/chapter-analytics/{course_id}")
async def get_chapter_analytics_route(
    course_id: int,
    student_id: int = Query(..., description="学生ID"),
    current_user: dict = Depends(get_current_user),
):
    """
    获取章节学情分析
    Neo4j不可用时降级为按题目类型聚合
    """
    require_self_or_teacher(student_id, current_user)
    require_course_access(course_id, current_user)
    if current_user.get("role") != "teacher":
        student_id = current_user["user_id"]
    try:
        analytics = get_chapter_analytics(course_id, student_id)
        return {"success": True, "chapters": analytics, "count": len(analytics)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取章节学情失败: {str(e)[:200]}")


# ================================================================
# 习题集模式（V9 新增 —— 教师端出题系统改造）
# ================================================================

@router.post("/exam/publish")
async def publish_quiz_set_route(
    course_id: int = Form(...),
    title: str = Form(""),
    teacher_id: int = Form(...),
    questions_json: str = Form(..., description='题目列表JSON: [{type, stem, answer, options, analysis, score, ...}, ...]'),
    time_limit: int = Form(None, description="时间限制(分钟)，不填为无限制"),
    total_score: int = Form(100),
    exam_type: str = Form("exam", description="练习/考试(practice/exam)"),
    deadline: str = Form(None, description="截止时间，格式 YYYY-MM-DD HH:MM:SS"),
    allow_redo: int = Form(0, description="是否允许重做(0/1)"),
    redo_limit: int = Form(None, description="重做次数上限，不填为不限"),
    current_user: dict = Depends(require_teacher),
):
    """
    发布习题集 —— AI出题或手动出题后，保存为试卷并推送给学生端
    """
    import json
    try:
        questions = json.loads(questions_json)
    except Exception:
        raise HTTPException(status_code=400, detail="questions_json 格式错误，需为合法JSON")

    if not questions or not isinstance(questions, list):
        raise HTTPException(status_code=400, detail="题目列表不能为空")
    require_course_access(course_id, current_user)

    try:
        teacher_id = current_user["user_id"]
        result = publish_quiz_set(
            course_id=course_id,
            title=title,
            teacher_id=teacher_id,
            questions=questions,
            time_limit=time_limit,
            total_score=total_score,
            exam_type=exam_type,
            deadline=deadline,
            allow_redo=allow_redo,
            redo_limit=redo_limit,
        )
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "发布失败"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"发布习题集失败: {str(e)[:200]}")


@router.get("/exam/analytics/{exam_id}")
async def get_exam_analytics_route(
    exam_id: int,
    current_user: dict = Depends(require_teacher),
):
    """
    获取习题集答题情况分析（教师端）
    返回正确率、每题正确率分布、答错学生名单等
    """
    from mysql_client import get_exam as _get_exam
    _exam = _get_exam(exam_id)
    if not _exam:
        raise HTTPException(status_code=404, detail="习题集不存在")
    require_course_access(_exam["course_id"], current_user)
    try:
        result = get_exam_analytics(exam_id)
        if not result:
            raise HTTPException(status_code=404, detail="习题集不存在")
        return {"success": True, **result}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取答题分析失败: {str(e)[:200]}")


@router.get("/teacher/exams/{course_id}")
async def get_teacher_exam_list_route(
    course_id: int,
    exam_type: str = None,
    current_user: dict = Depends(require_teacher),
):
    """
    获取教师端习题集列表（含答题统计概览）
    exam_type 可选 practice/exam，不传返回全部
    """
    require_course_access(course_id, current_user)
    try:
        exam_list = get_teacher_exam_list(course_id, exam_type=exam_type)
        return {"success": True, "exams": exam_list, "count": len(exam_list)}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"获取习题集列表失败: {str(e)[:200]}")

