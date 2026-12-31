"""
学生端 —— 数据管理接口
负责人：人员B（业务系统+数据管理）

- 课程列表
- 知识点标记（双写 Neo4j + MySQL）
- 学习进度仪表盘
- AI 记忆/聊天记录
- 按话题分组对话历史
"""
from fastapi import APIRouter, Depends, Form, HTTPException
from neo4j_client import mark_mastery
from mysql_client import (get_connection, save_study_progress,
                           get_student_courses, get_chat_history,
                           get_chat_by_topic, get_user_memory,
                           list_submissions, get_chapter_tree,
                           enroll_student, get_student_stats, get_course_by_code)
from routes.common import get_current_user, require_course_access, require_self_or_teacher
import json

router = APIRouter(prefix="/api/student", tags=["学生端-数据"])
MASTERY_STATUSES = {"unfamiliar", "aware", "basic", "proficient", "mastered", "learning"}


# ================================================================
# 学生课程列表
# ================================================================

@router.get("/courses/{user_id}")
async def list_student_courses(user_id: int, current_user: dict = Depends(get_current_user)):
    """查询学生已加入的所有课程"""
    require_self_or_teacher(user_id, current_user)
    return get_student_courses(user_id)


# ================================================================
# 知识点标记（双写 Neo4j + MySQL）
# ================================================================

@router.post("/mark")
async def mark_knowledge_node(
    user_id: int = Form(...),
    course_id: int = Form(...),
    node_id: str = Form(...),
    status: str = Form(...),          # "mastered" | "learning" | "unfamiliar"
    exam_scope: bool = Form(False),    # 兼容旧客户端；课程考试范围由教师节点属性决定
    current_user: dict = Depends(get_current_user),
):
    """
    学生标记单个知识点的掌握状态。

    MySQL 是权威数据源，Neo4j 的 MASTERY 关系仅作为可重建缓存。
    exam_scope 参数只为兼容旧客户端，不参与学生端考试范围决策。
    """
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    if status not in MASTERY_STATUSES:
        raise HTTPException(status_code=422, detail="掌握程度必须是五级量表中的有效值")
    neo4j_ok, mysql_ok = False, False

    try:
        # MySQL 是学习状态的权威数据源，先保证业务写入成功。
        save_study_progress(user_id, course_id, node_id, status, exam_scope)
        mysql_ok = True
    except Exception as e:
        print(f"[标记] MySQL 写入失败: {e}")

    if mysql_ok:
        try:
            mark_mastery(user_id, course_id, node_id, status)
            neo4j_ok = True
        except Exception as e:
            print(f"[标记] Neo4j 缓存同步失败: {e}")

    return {
        "success": mysql_ok,
        "neo4j_synced": neo4j_ok,
        "mysql_synced": mysql_ok
    }


@router.post("/batch-mark")
async def batch_mark_knowledge(
    user_id: int = Form(...),
    course_id: int = Form(...),
    markings_json: str = Form(...),    # JSON 字符串
    current_user: dict = Depends(get_current_user),
):
    """批量标记多个知识点"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    markings = json.loads(markings_json)
    invalid = [m.get("status") for m in markings if m.get("status") not in MASTERY_STATUSES]
    if invalid:
        raise HTTPException(status_code=422, detail="批量标记中包含无效掌握程度")
    results = []

    for m in markings:
        neo4j_ok, mysql_ok = False, False
        try:
            save_study_progress(user_id, course_id, m["node_id"],
                                m["status"], m.get("exam_scope", False))
            mysql_ok = True
        except Exception as e:
            print(f"[批量标记] MySQL 失败: {e}")
        if mysql_ok:
            try:
                mark_mastery(user_id, course_id, m["node_id"], m["status"])
                neo4j_ok = True
            except Exception as e:
                print(f"[批量标记] Neo4j 缓存同步失败: {e}")

        results.append({
            "node_id": m["node_id"],
            "success": mysql_ok,
            "neo4j_synced": neo4j_ok,
        })

    return {"total": len(markings), "results": results}


# ================================================================
# 学习仪表盘
# ================================================================

@router.get("/progress/{user_id}/{course_id}")
async def get_student_progress(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    """获取学生学习进度统计（仪表盘数据）"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    from neo4j_client import get_graph_with_progress
    nodes = get_graph_with_progress(user_id, course_id)['nodes']
    mastered = sum(n.get('mastery') == 'mastered' for n in nodes)
    return {
        'total_marked': sum(bool(n.get('mastery')) for n in nodes),
        'total_mastered': mastered,
        'total_learning': sum(n.get('mastery') in {'aware', 'basic', 'proficient', 'learning'} for n in nodes),
        'total_weak': sum(n.get('mastery') == 'unfamiliar' for n in nodes),
        'mastery_rate': round(mastered / len(nodes) * 100, 1) if nodes else 0,
    }


@router.get("/memory/{user_id}/{course_id}")
async def get_ai_memory(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    """查看 AI 记忆摘要（学生画像）"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    from mysql_client import get_user_memory
    return {"memory": get_user_memory(user_id, course_id)}


@router.get("/chat-history/{user_id}/{course_id}")
async def get_student_chat_history(user_id: int, course_id: int, limit: int = 20, current_user: dict = Depends(get_current_user)):
    """获取聊天历史"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    return get_chat_history(user_id, course_id, limit)


# ================================================================
# V2 新增：按话题分类对话
# ================================================================

@router.get("/chat-by-topic/{user_id}/{course_id}")
async def get_chat_grouped_by_topic(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    """
    按知识点标签分组对话历史
    V2: 用于左侧对话分类面板
    """
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    return get_chat_by_topic(user_id, course_id)


# ================================================================
# 学生做题数据（D-4 补充）
# ================================================================

@router.get("/submissions/{user_id}/{course_id}")
async def list_student_submissions(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    """查询学生在某课程的做题记录"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    subs = list_submissions(user_id=user_id, course_id=course_id, limit=10000)
    return {"success": True, "submissions": subs, "count": len(subs)}


@router.get("/stats/{user_id}/{course_id}")
async def get_student_stats_route(user_id: int, course_id: int, current_user: dict = Depends(get_current_user)):
    """学生在某课程的答题统计（正确率/题量/题型分布/趋势）"""
    require_self_or_teacher(user_id, current_user)
    require_course_access(course_id, current_user)
    return {"success": True, **get_student_stats(user_id, course_id)}


@router.get("/chapter-tree/{course_id}")
async def get_student_chapter_tree(course_id: int, current_user: dict = Depends(get_current_user)):
    """获取课程章节树（知识点图谱结构）"""
    require_course_access(course_id, current_user)
    return {"success": True, "tree": get_chapter_tree(course_id)}


@router.post("/join")
async def student_join_course(
    user_id: int = Form(...),
    course_code: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """
    学生选课（与 /api/course/join 等价，统一由 student 模块暴露）
    逻辑已在 common.py 实现，此处复用 enroll_student
    """
    require_self_or_teacher(user_id, current_user)
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]
    course = get_course_by_code(course_code)
    if not course:
        raise HTTPException(status_code=404, detail="课程码无效，未找到对应课程")
    enrolled = enroll_student(user_id, course["id"])
    if not enrolled:
        raise HTTPException(status_code=409, detail="你已加入该课程")
    return {"success": True, "course_id": course["id"], "course_name": course["name"]}
