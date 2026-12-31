# -*- coding: utf-8 -*-
"""错题诊断与补救接口（设计方案 8.2 节）。

纪律 D2：本模块只新增端点，不改动 `routes/quiz_ai.py`、`routes/quiz_mgmt.py`
中既有错题列表 / 重做接口的函数签名与返回结构。

端点清单：

- ``GET  /api/quiz/wrong-book/{wrong_id}/remediation``            读取补救包（不生成）
- ``POST /api/quiz/wrong-book/{wrong_id}/remediation/generate``   生成补救包
- ``POST /api/quiz/wrong-book/{wrong_id}/remediation/submit``     提交补救作答
- ``POST /api/quiz/wrong-book/{wrong_id}/retest``                 间隔复测（start / submit）
- ``POST /api/quiz/wrong-book/{wrong_id}/reverse-teaching``       错题级反向教学
- ``GET  /api/student/remediation/overview/{course_id}``          学生补救总览
- ``GET  /api/student/remediation/node-states/{course_id}``       图谱节点错题角标状态
"""

import asyncio
import json
import traceback

from fastapi import APIRouter, Depends, Form, HTTPException

from routes.common import get_current_user, require_course_access, require_self_or_teacher
from services import wrong_remediation_service as remediation
from services.reverse_teaching_service import reverse_teaching_turn

wrong_remediation_router = APIRouter(
    prefix="/api/quiz/wrong-book",
    tags=["错题诊断与补救"],
    dependencies=[Depends(get_current_user)],
)

student_remediation_router = APIRouter(
    prefix="/api/student/remediation",
    tags=["错题诊断与补救-总览"],
    dependencies=[Depends(get_current_user)],
)


def _authorised_wrong(wrong_id: int, current_user: dict) -> dict:
    """读取错题并校验归属（学生只能操作自己的错题，教师可查看）。"""
    wrong = remediation.get_wrong_context(wrong_id)
    if not wrong:
        raise HTTPException(status_code=404, detail="错题记录不存在")
    require_self_or_teacher(int(wrong["user_id"]), current_user)
    return wrong


# ================================================================
# 补救包读取 / 生成
# ================================================================

@wrong_remediation_router.get("/{wrong_id}/remediation")
async def get_remediation_route(
    wrong_id: int,
    current_user: dict = Depends(get_current_user),
):
    """读取错题补救包（错因诊断 + 分层讲解 + 举一反三 + 作答统计）。"""
    try:
        wrong = _authorised_wrong(wrong_id, current_user)
        require_course_access(int(wrong["course_id"]), current_user)
        bundle = await asyncio.to_thread(
            remediation.get_remediation_bundle, wrong_id, int(wrong["user_id"]),
        )
        return {"success": True, **bundle}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"读取补救包失败: {str(e)[:200]}")


@wrong_remediation_router.post("/{wrong_id}/remediation/generate")
async def generate_remediation_route(
    wrong_id: int,
    force: bool = Form(False),
    focus: str = Form(""),
    current_user: dict = Depends(get_current_user),
):
    """生成补救包：错因诊断 → 分层讲解 → 3 道举一反三题。

    ``focus=example`` / ``focus=compare`` 时只补生成「举例说明」/「易混对比」
    补充讲解（设计方案 5.3 的两个入口），不重算诊断与讲解。
    """
    focus = (focus or "").strip()
    if focus and focus not in remediation.FOCUS_META:
        raise HTTPException(status_code=400, detail="不支持的讲解焦点")
    try:
        wrong = _authorised_wrong(wrong_id, current_user)
        require_course_access(int(wrong["course_id"]), current_user)
        bundle = await asyncio.to_thread(
            remediation.generate_bundle, wrong_id, int(wrong["user_id"]), force, focus,
        )
        return {"success": True, **bundle}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"生成补救包失败: {str(e)[:200]}")


@wrong_remediation_router.post("/{wrong_id}/remediation/submit")
async def submit_remediation_route(
    wrong_id: int,
    question_id: int = Form(...),
    student_answer: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """提交一道举一反三练习 → 批改 → 推进补救状态 → 必要时重算学习路径。"""
    try:
        wrong = _authorised_wrong(wrong_id, current_user)
        require_course_access(int(wrong["course_id"]), current_user)
        result = await asyncio.to_thread(
            remediation.submit_remediation, wrong_id,
            int(wrong["user_id"]), question_id, student_answer,
        )
        return {"success": True, **result}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"提交补救作答失败: {str(e)[:200]}")


# ================================================================
# 间隔复测（设计方案 6.2 后半 + 7.1 状态机收尾）
# ================================================================

@wrong_remediation_router.post("/{wrong_id}/retest")
async def retest_route(
    wrong_id: int,
    action: str = Form("submit"),
    question_id: int = Form(None),
    student_answer: str = Form(""),
    current_user: dict = Depends(get_current_user),
):
    """间隔复测：``action=start`` 开始本轮复测（需已到期）；``action=submit``
    提交一道复测作答——答满 2 题全对记为稳定掌握，任何错误回流为待重新补救。
    """
    try:
        wrong = _authorised_wrong(wrong_id, current_user)
        require_course_access(int(wrong["course_id"]), current_user)
        if action == "start":
            retest = await asyncio.to_thread(
                remediation.start_retest, wrong_id, int(wrong["user_id"]),
            )
            return {"success": True, "retest": retest}
        if question_id is None:
            raise HTTPException(status_code=400, detail="缺少 question_id")
        result = await asyncio.to_thread(
            remediation.submit_retest, wrong_id, int(wrong["user_id"]),
            int(question_id), student_answer,
        )
        return {"success": True, **result}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"间隔复测失败: {str(e)[:200]}")


# ================================================================
# 错题级反向教学
# ================================================================

@wrong_remediation_router.post("/{wrong_id}/reverse-teaching")
async def wrong_reverse_teaching_route(
    wrong_id: int,
    answer: str = Form(""),
    history: str = Form("[]"),
    current_user: dict = Depends(get_current_user),
):
    """错题驱动的 AI 反向学习：AI 扮演学生围绕该错题知识点追问。

    ``reverse_teaching_goal`` 给出按错因类型推导的反向教学目标（设计方案 6.5 节）。
    """
    try:
        wrong = _authorised_wrong(wrong_id, current_user)
        require_course_access(int(wrong["course_id"]), current_user)
        node_ids = wrong.get("node_ids") or []
        if not node_ids:
            raise HTTPException(status_code=400, detail="该错题未关联知识点，无法进入反向教学")
        try:
            parsed = json.loads(history or "[]")
            if not isinstance(parsed, list):
                parsed = []
        except (TypeError, json.JSONDecodeError):
            parsed = []
        result = await asyncio.to_thread(
            reverse_teaching_turn, int(wrong["course_id"]), node_ids[0], answer, parsed,
        )
        diagnosis = remediation.get_cached_diagnosis(wrong_id) or {}
        error_type = diagnosis.get("error_type") or ""
        result["wrong_context"] = {
            "wrong_id": wrong_id,
            "question_id": wrong["question_id"],
            "node_id": node_ids[0],
            "error_type": error_type,
            "diagnosis": diagnosis.get("diagnosis") or "",
        }
        result["reverse_teaching_goal"] = remediation.build_reverse_teaching_goal(error_type)
        return {"success": True, **result}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"反向教学失败: {str(e)[:200]}")


# ================================================================
# 学生补救总览
# ================================================================

@student_remediation_router.get("/overview/{course_id}")
async def remediation_overview_route(
    course_id: int,
    user_id: int = None,
    current_user: dict = Depends(get_current_user),
):
    """学生补救总览：错题规模、重复错误知识点、错因分布、今日优先处理清单。"""
    try:
        target = int(user_id) if user_id else int(current_user["user_id"])
        require_self_or_teacher(target, current_user)
        require_course_access(course_id, current_user)
        overview = await asyncio.to_thread(
            remediation.get_remediation_overview, target, course_id,
        )
        return {"success": True, **overview}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"查询补救总览失败: {str(e)[:200]}")


@student_remediation_router.get("/node-states/{course_id}")
async def remediation_node_states_route(
    course_id: int,
    user_id: int = None,
    current_user: dict = Depends(get_current_user),
):
    """图谱节点错题角标状态（按知识点聚合，只读，不改变公共图谱节点数据）。"""
    try:
        target = int(user_id) if user_id else int(current_user["user_id"])
        require_self_or_teacher(target, current_user)
        require_course_access(course_id, current_user)
        states = await asyncio.to_thread(
            remediation.get_node_wrong_states, target, course_id,
        )
        return {"success": True, "states": states, "count": len(states)}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"查询图谱错题状态失败: {str(e)[:200]}")
