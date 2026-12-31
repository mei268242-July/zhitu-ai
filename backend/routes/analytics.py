"""
学情分析路由（V2 增强版）

prefix: /api/analytics
对齐工作流⑦ 输入输出标准
"""
import traceback
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from routes.common import get_current_user, require_course_access, require_owned_course
from analytics_service import (
    get_student_report, get_teacher_analytics, get_node_analytics,
    get_student_dashboard_data,
    get_class_overview, get_knowledge_mastery_class, get_weak_points_top10,
    get_student_list, get_student_detail, get_node_teaching_suggestion,
    get_class_teaching_insights, get_class_trend,
    answer_teacher_analytics_question,
    export_decision_report, get_teaching_ledger, add_teaching_ledger_entry,
)


class TeacherAnalyticsQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=300)

async def require_analytics_access(
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """教师分析只允许教师访问，学生只能查看自己的分析；课程数据仅限本课程成员。"""
    path = request.url.path
    role = current_user.get("role")
    if "/teacher/" in path and role != "teacher":
        raise HTTPException(status_code=403, detail="需要教师权限")

    target_id = request.path_params.get("user_id") or request.path_params.get("student_id")
    if target_id is not None and role != "teacher":
        if int(target_id) != current_user.get("user_id"):
            raise HTTPException(status_code=403, detail="无权访问其他学生的学情数据")

    # 课程级数据三层校验：教师只能访问自己的课程，学生只能访问已加入的课程
    course_id = request.path_params.get("course_id")
    if course_id is None:
        course_id = request.query_params.get("course_id")
    if course_id is not None:
        require_course_access(int(course_id), current_user)
    return current_user


router = APIRouter(
    prefix="/api/analytics",
    tags=["学情分析"],
    dependencies=[Depends(require_analytics_access)],
)


@router.get("/student/{user_id}/{course_id}")
async def student_analytics(
    user_id: int,
    course_id: int,
    node_id: str = Query(None, description="可选：聚焦某个知识点"),
):
    """
    学生个人学情报告

    聚合做题数据 + 标记数据 + 对话记录 → 调 AI 生成分析报告
    对齐工作流⑦ student_report 输出格式

    可选参数 node_id：传入后 AI 聚焦该知识点分析
    """
    try:
        result = await asyncio.to_thread(get_student_report, user_id, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学情分析] 学生报告接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"学情分析失败: {str(e)}")

    # 如果指定了 node_id，追加聚焦信息
    if node_id:
        result["focused_node"] = node_id

    return result


@router.get("/teacher/{course_id}")
async def teacher_analytics(course_id: int, period: str = Query("semester", description="统计周期: week|month|semester")):
    """
    教师班级学情分析

    汇总全班学生数据 → 调 AI 生成班级分析报告
    对齐工作流⑦ teacher_analytics 输出格式
    period 作为报告语境标签传入（week|month|semester）
    """
    try:
        result = await asyncio.to_thread(get_teacher_analytics, course_id, period)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学情分析] 班级分析接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"班级学情分析失败: {str(e)}")
    return result


@router.get("/teacher/trend/{course_id}")
async def teacher_class_trend(course_id: int, period: str = Query("week", description="聚合周期: week|month|semester")):
    """
    【A档#43 新增】班级学业趋势：全班平均正确率随时间折线数据。
    period: week(按ISO周) | month(按自然月) | semester(完整学期，按周)。
    """
    try:
        result = await asyncio.to_thread(get_class_trend, course_id, period)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[班级趋势] 接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"班级学业趋势加载失败: {str(e)}")
    return result


@router.get("/student-dashboard/{user_id}/{course_id}")
async def student_dashboard(user_id: int, course_id: int):
    """
    学生端学习仪表盘全量数据接口（V3 新增）

    一次返回仪表盘所需全部数据：
    - 统计概览（掌握数、做题数、学习天数、掌握率）
    - 章节掌握度（雷达图用）
    - 知识点列表（含掌握状态、最后练习日期、错题数）
    - 薄弱知识点TOP5
    - AI学习建议
    """
    try:
        result = await asyncio.to_thread(get_student_dashboard_data, user_id, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[仪表盘] 数据聚合接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"仪表盘数据加载失败: {str(e)}")
    return result


@router.get("/node/{course_id}/{node_id}")
async def node_analytics(course_id: int, node_id: str):
    """
    单个知识点学情分析

    针对指定知识点的掌握情况 → 调 AI 生成教学建议
    对齐工作流⑦ teaching_suggestion 输出格式
    """
    try:
        result = await asyncio.to_thread(get_node_analytics, course_id, node_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学情分析] 知识点分析接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"知识点分析失败: {str(e)}")
    return result


# ================================================================
# 教师端学期概览（V4 新增 6 个端点）
# ================================================================

@router.get("/teacher/overview/{course_id}")
async def teacher_class_overview(course_id: int):
    """
    教师端班级概览 — 顶部信息栏

    返回课程名称、班级人数、平均掌握率、总做题数、薄弱知识点数
    """
    try:
        return await asyncio.to_thread(get_class_overview, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 班级概览接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"班级概览加载失败: {str(e)}")


@router.get("/teacher/knowledge/{course_id}")
async def teacher_knowledge_mastery(course_id: int):
    """
    教师端全班各知识点掌握率

    返回各知识点全班掌握率、所属章节、关联题目数等
    用于前端柱状图和底部知识点选择器
    """
    try:
        return await asyncio.to_thread(get_knowledge_mastery_class, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 知识点掌握率接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"知识点数据加载失败: {str(e)}")


@router.get("/teacher/weak/{course_id}")
async def teacher_weak_points(course_id: int):
    """
    教师端薄弱知识点 TOP10

    按全班掌握率升序，取前10个薄弱知识点
    """
    try:
        return await asyncio.to_thread(get_weak_points_top10, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 薄弱知识点接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"薄弱知识点加载失败: {str(e)}")


@router.get("/teacher/students/{course_id}")
async def teacher_student_list(course_id: int):
    """
    教师端学生列表

    返回所有学生：姓名、掌握率、做题数、正确率、活跃状态
    """
    try:
        return await asyncio.to_thread(get_student_list, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 学生列表接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"学生列表加载失败: {str(e)}")


@router.get("/teacher/student/{course_id}/{student_id}")
async def teacher_student_detail(course_id: int, student_id: int):
    """
    教师端单个学生详情

    返回学生信息、章节掌握度（雷达图）、周正确率趋势（折线图）、薄弱知识点
    """
    try:
        return await asyncio.to_thread(get_student_detail, course_id, student_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 学生详情接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"学生详情加载失败: {str(e)}")


@router.get("/teacher/suggestion/{course_id}/{node_id}")
async def teacher_node_suggestion(course_id: int, node_id: str):
    """
    教师端知识点 AI 教学建议

    返回知识点统计 + AI 生成的 key_issues / suggested_methods / suggested_materials
    """
    try:
        return await asyncio.to_thread(get_node_teaching_suggestion, course_id, node_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[学期概览] 教学建议接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"教学建议加载失败: {str(e)}")


@router.get("/teacher/teaching-insights/{course_id}")
async def teacher_teaching_insights(course_id: int):
    """
    【V8 新增】教师端班级教学洞察

    返回教学提示栏（个体薄弱/共性问题）+ AI班级教学建议
    """
    try:
        return await asyncio.to_thread(get_class_teaching_insights, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[教学洞察] 接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"教学洞察加载失败: {str(e)}")


class TeachingLogCreate(BaseModel):
    node_id: str
    action_type: str = "重讲"
    retest_score: float | None = None
    result: str | None = None
    notes: str = ""
    chapter_id: int | None = None
    section_id: int | None = None


class DecisionReportReq(BaseModel):
    scope: str | None = None
    format: str = "docx"   # docx | pptx | markdown


@router.get("/teacher/teaching-log/{course_id}")
async def teacher_teaching_log(course_id: int):
    """读取本课程教学干预台账 + 自动二次教学建议。"""
    try:
        return await asyncio.to_thread(get_teaching_ledger, course_id)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[教学台账] 读取失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"教学台账加载失败: {str(e)}")


@router.post("/teacher/teaching-log/{course_id}")
async def teacher_teaching_log_create(course_id: int, payload: TeachingLogCreate,
                                      current_user: dict = Depends(get_current_user)):
    """新增一条教学干预记录（重讲/检测/复测）。"""
    try:
        return {"id": await asyncio.to_thread(
            add_teaching_ledger_entry,
            current_user.get("user_id"), course_id, payload.node_id,
            payload.action_type, payload.retest_score, payload.result,
            payload.notes, payload.chapter_id, payload.section_id,
        )}
    except HTTPException:
        raise
    except Exception as e:
        print(f"[教学台账] 写入失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"教学台账写入失败: {str(e)}")


@router.post("/teacher/export-decision-report/{course_id}")
async def teacher_export_decision_report(course_id: int, payload: DecisionReportReq):
    """
    【V17 新增】导出教学决策报告（Word .docx / PPT .pptx / Markdown）。
    返回文件流，前端以 Blob 下载。
    """
    try:
        content, media_type, filename = export_decision_report(course_id, payload.scope, payload.format)
    except Exception as e:
        print(f"[导出报告] 生成失败: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"报告生成失败: {str(e)}")
    from fastapi.responses import Response
    from urllib.parse import quote
    ascii_name = "teaching_decision_report.docx" if filename.endswith(".docx") else (
        "teaching_decision_report.pptx" if filename.endswith(".pptx") else "teaching_decision_report.md")
    disposition = f"attachment; filename={ascii_name}; filename*=UTF-8''{quote(filename)}"
    return Response(content=content, media_type=media_type, headers={"Content-Disposition": disposition})


@router.post("/teacher/ask/{course_id}", dependencies=[Depends(require_owned_course)])
async def teacher_ask_analytics(course_id: int, payload: TeacherAnalyticsQuestion):
    """教师用自然语言查询当前课程学情，回答严格基于实时统计。"""
    try:
        return await asyncio.to_thread(
            answer_teacher_analytics_question, course_id, payload.question
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"[AI学情问答] 接口异常: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"学情问答失败: {str(e)}")


# V5 做题分析端点已删除（V6 重构：统一数据来源为 study_progress + wrong_book）
# 删除的端点：quiz-stats, correct-trend, knowledge-radar, quiz-weak


