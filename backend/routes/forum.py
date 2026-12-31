"""
论坛模块路由（V2 新增）

prefix: /api/forum
"""
import json
import os
import uuid
from datetime import datetime, timezone
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from mysql_client import (
    get_connection,
    create_forum_section, get_forum_sections,
    delete_forum_section, update_forum_section, reorder_forum_sections,
    create_post, update_post, delete_post, get_post, list_posts,
    create_reply, delete_reply, toggle_like, toggle_pin, toggle_essence,
    search_forum_posts,
    list_notifications, mark_notification_read,
    mark_all_notifications_read, get_unread_notification_count,
    toggle_favorite, is_post_favorited, get_user_favorites,
    save_attachment, get_post_attachments, get_attachment, get_post_attachment_paths,
)
from neo4j_client import get_published_graph, create_knowledge_nodes, create_relations, touch_draft
from forum_service import init_course_forum, can_manage_post, notify_on_reply, notify_on_like
from routes.common import get_current_user, require_course_access, require_self_or_teacher, require_teacher

router = APIRouter(prefix="/api/forum", tags=["论坛模块"])


# ================================================================
# 版块管理
# ================================================================

@router.get("/sections/{course_id}")
async def get_sections(course_id: int, current_user: dict = Depends(get_current_user)):
    sections = get_forum_sections(course_id)
    if not sections:
        # 首次访问，自动初始化默认版块
        sections = init_course_forum(course_id)
    return sections


def _get_section_course_id(section_id: int) -> int | None:
    """版块 → 所属课程（用于课程成员三层校验）。"""
    from mysql_client import get_connection
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT course_id FROM forum_sections WHERE id = %s", (section_id,))
            row = cur.fetchone()
            return row["course_id"] if row else None
    finally:
        conn.close()


@router.post("/section")
async def create_section(
    course_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(""),
    order_num: int = Form(0),
    current_user: dict = Depends(require_teacher),
):
    require_course_access(course_id, current_user)
    sid = create_forum_section(course_id, name, description, order_num)
    return {"success": True, "section_id": sid}


@router.delete("/section/{section_id}")
async def delete_section(
    section_id: int,
    current_user: dict = Depends(require_teacher),
):
    """删除版块（级联清理版块下帖子/回复/点赞）"""
    section_course = _get_section_course_id(section_id)
    if section_course is None:
        raise HTTPException(status_code=404, detail="版块不存在")
    require_course_access(section_course, current_user)
    deleted = delete_forum_section(section_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="版块不存在")
    return {"success": True}


@router.put("/section/{section_id}")
async def update_section(
    section_id: int,
    name: str = Form(None),
    description: str = Form(None),
    order_num: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """编辑版块信息"""
    section_course = _get_section_course_id(section_id)
    if section_course is None:
        raise HTTPException(status_code=404, detail="版块不存在")
    require_course_access(section_course, current_user)
    update_forum_section(section_id, name, description, order_num)
    return {"success": True}


@router.put("/sections/reorder")
async def reorder_sections(
    ordered_ids_json: str = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """批量重排版块顺序（P2-3）：传入版块 id 的新顺序数组，如 [3,1,2]"""
    import json
    ordered_ids = json.loads(ordered_ids_json)
    if not isinstance(ordered_ids, list):
        raise HTTPException(status_code=400, detail="ordered_ids_json 需为版块ID数组")
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="版块ID数组不能为空")
    # 所有版块必须属于同一课程，且当前教师有权管理该课程
    course_of_first = _get_section_course_id(int(ordered_ids[0]))
    if course_of_first is None:
        raise HTTPException(status_code=404, detail="版块不存在")
    require_course_access(course_of_first, current_user)
    for sid in ordered_ids[1:]:
        if _get_section_course_id(int(sid)) != course_of_first:
            raise HTTPException(status_code=403, detail="不能跨课程重排版块")
    n = reorder_forum_sections(ordered_ids)
    return {"success": True, "reordered": n}


# ================================================================
# 帖子管理
# ================================================================

@router.get("/posts/{section_id}")
async def get_posts(
    section_id: int,
    sort_by: str = "latest",
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
):
    return list_posts(section_id, sort_by, page, page_size, current_user["user_id"])


@router.post("/post")
async def create_post_route(
    section_id: int = Form(...),
    user_id: int = Form(...),
    title: str = Form(...),
    content: str = Form(...),
    topic_tags: List[str] = Form([]),
    file: UploadFile = File(None),
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    # 权限校验：通知公告板块仅教师可发帖（即使前端被绕过也拦截）
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM forum_sections WHERE id = %s", (section_id,))
            sec = cur.fetchone()
    finally:
        conn.close()
    if sec and sec["name"] == "通知公告" and current_user["role"] != "teacher":
        raise HTTPException(status_code=403, detail="通知公告板块仅教师可发帖")
    # 关联知识点：去重、截断到 5 个，逗号拼接存储
    cleaned_tags = []
    for t in topic_tags or []:
        t = (t or "").strip()
        if t and t not in cleaned_tags:
            cleaned_tags.append(t)
    topic_tag = ",".join(cleaned_tags[:5]) if cleaned_tags else None
    contents = None
    original_filename = None
    if file and file.filename:
        original_filename = os.path.basename(file.filename.replace("\\", "/"))
        extension = os.path.splitext(original_filename)[1].lower()
        if extension not in {".json", ".cypher"}:
            raise HTTPException(status_code=400, detail="附件仅支持 .json 或 .cypher 格式")
        contents = await file.read()
        if len(contents) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="附件不能超过 10MB")
    pid = create_post(section_id, user_id, title, content, topic_tag)
    attachment = None
    if contents is not None and original_filename:
        from config import UPLOAD_DIR
        attachment_dir = os.path.join(UPLOAD_DIR, "attachments", str(pid))
        os.makedirs(attachment_dir, exist_ok=True)
        stored_filename = f"{uuid.uuid4().hex}_{original_filename}"
        filepath = os.path.join(attachment_dir, stored_filename)
        try:
            with open(filepath, "wb") as output:
                output.write(contents)
            attachment_id = save_attachment(pid, original_filename, filepath, len(contents))
            attachment = {
                "id": attachment_id,
                "filename": original_filename,
                "file_size": len(contents),
            }
        except Exception:
            if os.path.isfile(filepath):
                os.remove(filepath)
            delete_post(pid)
            raise HTTPException(status_code=500, detail="附件保存失败，帖子未发布")
    return {"success": True, "post_id": pid, "attachment": attachment}


@router.get("/post/{post_id}")
async def get_post_route(
    post_id: int,
    reply_sort: str = "likes",
    current_user: dict = Depends(get_current_user),
):
    if reply_sort not in {"likes", "time"}:
        raise HTTPException(status_code=400, detail="reply_sort 仅支持 likes 或 time")
    post = get_post(post_id, reply_sort)
    if not post:
        raise HTTPException(status_code=404, detail="帖子不存在")
    post["attachments"] = get_post_attachments(post_id)
    post["is_favorited"] = is_post_favorited(current_user["user_id"], post_id)
    return post


@router.put("/post/{post_id}")
async def update_post_route(
    post_id: int,
    title: str = Form(None),
    content: str = Form(None),
    current_user: dict = Depends(get_current_user),
):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="帖子不存在")
    # 权限检查：仅作者或教师可编辑（身份取自 JWT，防止伪造 user_role/user_id）
    if not can_manage_post(current_user["user_id"], post["user_id"], current_user["role"]):
        raise HTTPException(status_code=403, detail="无权编辑此帖子")
    update_post(post_id, title, content)
    return {"success": True}


@router.delete("/post/{post_id}")
async def delete_post_route(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="帖子不存在")
    # 权限检查：仅作者或教师可删除（身份取自 JWT，防止伪造 user_role/user_id）
    if not can_manage_post(current_user["user_id"], post["user_id"], current_user["role"]):
        raise HTTPException(status_code=403, detail="无权删除此帖子")
    attachment_paths = get_post_attachment_paths(post_id)
    delete_post(post_id)
    for filepath in attachment_paths:
        try:
            if os.path.isfile(filepath):
                os.remove(filepath)
        except OSError:
            pass
    return {"success": True, "message": "删除成功"}


@router.post("/reply")
async def create_reply_route(
    post_id: int = Form(...),
    user_id: int = Form(...),
    content: str = Form(...),
    parent_reply_id: int = Form(None),
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    rid = create_reply(post_id, user_id, content, parent_reply_id)
    # 触发通知：回复者 → 帖主 / 父回复作者（失败不影响主流程）
    try:
        notify_on_reply(post_id, user_id, parent_reply_id, content)
    except Exception:
        pass
    return {"success": True, "reply_id": rid}


@router.delete("/reply/{reply_id}")
async def delete_reply_route(
    reply_id: int,
    current_user: dict = Depends(get_current_user),
):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM forum_replies WHERE id = %s", (reply_id,))
            reply = cur.fetchone()
    finally:
        conn.close()
    if not reply:
        raise HTTPException(status_code=404, detail="回复不存在")
    if reply["user_id"] != current_user["user_id"] and current_user["role"] != "teacher":
        raise HTTPException(status_code=403, detail="仅回复作者或教师可删除")
    post_id = delete_reply(reply_id)
    if post_id is None:
        raise HTTPException(status_code=404, detail="回复不存在")
    return {"success": True, "message": "删除成功", "post_id": post_id}


@router.post("/like")
async def like_route(
    user_id: int = Form(...),
    target_type: str = Form(...),
    target_id: int = Form(...),
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    liked = toggle_like(user_id, target_type, target_id)
    # 仅点赞时触发通知（取消点赞不触发，失败不影响主流程）
    if liked:
        try:
            notify_on_like(target_type, target_id, user_id)
        except Exception:
            pass
    return {"success": True, "liked": liked}


@router.delete("/like")
async def unlike_route(
    user_id: int = Form(...),
    target_type: str = Form(...),
    target_id: int = Form(...),
    current_user: dict = Depends(get_current_user),
):
    # 复用 toggle_like（取消点赞）
    user_id = current_user["user_id"]
    liked = toggle_like(user_id, target_type, target_id)
    return {"success": True, "liked": liked}


@router.put("/post/{post_id}/pin")
async def pin_post(post_id: int, current_user: dict = Depends(require_teacher)):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="帖子不存在")
    section_course = _get_section_course_id(post["section_id"])
    if section_course is None:
        raise HTTPException(status_code=404, detail="版块不存在")
    require_course_access(section_course, current_user)
    result = toggle_pin(post_id)
    return {"success": True, "is_pinned": result}


@router.put("/post/{post_id}/essence")
async def essence_post(post_id: int, current_user: dict = Depends(require_teacher)):
    post = get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="帖子不存在")
    section_course = _get_section_course_id(post["section_id"])
    if section_course is None:
        raise HTTPException(status_code=404, detail="版块不存在")
    require_course_access(section_course, current_user)
    result = toggle_essence(post_id)
    return {"success": True, "is_essence": result}


@router.get("/search/{course_id}")
async def search_posts(
    course_id: int,
    keyword: str,
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
):
    require_course_access(course_id, current_user)
    return search_forum_posts(course_id, keyword, page, page_size)


# ================================================================
# 知识点搜索（发帖挂载知识点用）
# ================================================================

@router.get("/knowledge/search")
async def search_knowledge(
    course_id: int,
    q: str = "",
    current_user: dict = Depends(get_current_user),
):
    """从课程知识图谱（学生仅可见已发布快照）中按关键词匹配知识点，返回 {nodes:[{id,name,type}]}。"""
    require_course_access(course_id, current_user)
    try:
        graph = get_published_graph(course_id)
        nodes = (graph or {}).get("nodes", []) or []
    except Exception:
        return {"nodes": []}
    ql = (q or "").strip().lower()
    if ql:
        nodes = [
            n for n in nodes
            if ql in ((n.get("label") or "").lower()) or ql in ((n.get("name") or "").lower())
        ]
    nodes = nodes[:20]
    return {
        "nodes": [
            {"id": n.get("id"), "name": n.get("label") or n.get("name"), "type": n.get("type")}
            for n in nodes
        ]
    }


# ================================================================
# 帖子收藏
# ================================================================

@router.post("/favorite/{post_id}")
async def favorite_post(
    post_id: int,
    action: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    if action not in {"add", "remove"}:
        raise HTTPException(status_code=400, detail="action 仅支持 add 或 remove")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM forum_posts WHERE id = %s", (post_id,))
            post_exists = cur.fetchone() is not None
    finally:
        conn.close()
    if not post_exists:
        raise HTTPException(status_code=404, detail="帖子不存在")
    favorited = toggle_favorite(current_user["user_id"], post_id, action)
    return {"success": True, "is_favorited": favorited}


@router.get("/favorites")
async def get_favorites(current_user: dict = Depends(get_current_user)):
    return {"favorites": get_user_favorites(current_user["user_id"])}


# ================================================================
# 通知管理
# ================================================================

@router.get("/notifications/{user_id}")
async def get_notifications(
    user_id: int,
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
):
    """获取用户通知列表"""
    require_self_or_teacher(user_id, current_user)
    return list_notifications(user_id, page, page_size)


@router.get("/notifications/{user_id}/unread-count")
async def get_unread_count(
    user_id: int,
    current_user: dict = Depends(get_current_user),
):
    """获取未读通知数量"""
    require_self_or_teacher(user_id, current_user)
    count = get_unread_notification_count(user_id)
    return {"unread_count": count}


@router.put("/notification/{notification_id}/read")
async def mark_read(
    notification_id: int,
    current_user: dict = Depends(get_current_user),
):
    """标记单条通知为已读"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM notifications WHERE id = %s", (notification_id,))
            notification = cur.fetchone()
    finally:
        conn.close()
    if not notification:
        raise HTTPException(status_code=404, detail="通知不存在")
    require_self_or_teacher(notification["user_id"], current_user)
    success = mark_notification_read(notification_id)
    if not success:
        raise HTTPException(status_code=404, detail="通知不存在")
    return {"success": True}


@router.put("/notifications/{user_id}/read-all")
async def mark_all_read(
    user_id: int,
    current_user: dict = Depends(get_current_user),
):
    """标记所有通知为已读"""
    require_self_or_teacher(user_id, current_user)
    affected = mark_all_notifications_read(user_id)
    return {"success": True, "affected": affected}


# ================================================================
# 图谱分享：学生可导出和上传附件；只有课程教师可导入到公共草稿
# ================================================================

def _require_course_member(course_id: int, current_user: dict) -> dict:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name, teacher_id FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
            if not course:
                raise HTTPException(status_code=404, detail="课程不存在")
            if course["teacher_id"] != current_user["user_id"]:
                cur.execute(
                    "SELECT 1 FROM enrollments WHERE user_id = %s AND course_id = %s",
                    (current_user["user_id"], course_id),
                )
                if not cur.fetchone():
                    raise HTTPException(status_code=403, detail="你没有加入该课程")
            return course
    finally:
        conn.close()


@router.post("/export-graph")
async def export_graph(
    course_id: int = Form(...),
    current_user: dict = Depends(get_current_user),
):
    course = _require_course_member(course_id, current_user)
    try:
        graph = get_published_graph(course_id)
        if not graph:
            raise HTTPException(status_code=404, detail="教师尚未发布图谱，暂无内容可导出")
        payload = {
            "version": "1.0",
            "export_time": datetime.now(timezone.utc).isoformat(),
            "course_id": course_id,
            "course_name": course["name"],
            "nodes": [
                {
                    "id": node["id"],
                    "name": node["label"],
                    "type": node.get("type", "概念"),
                    "description": node.get("description", ""),
                    "definition": node.get("definition", ""),
                }
                for node in graph["nodes"]
            ],
            "relations": [
                {
                    "source": edge["source"],
                    "target": edge["target"],
                    "type": edge.get("relation", ""),
                }
                for edge in graph["edges"]
            ],
        }
        filename = f"{course['name']}_graph_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"图谱导出失败: {exc}") from exc


@router.post("/import-graph")
async def import_graph(
    course_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_teacher),
):
    course = _require_course_member(course_id, current_user)
    if course["teacher_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="只有课程创建教师可以导入公共图谱")

    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图谱文件不能超过 10MB")
    try:
        data = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="图谱文件不是有效的 UTF-8 JSON") from exc

    nodes = data.get("nodes")
    relations = data.get("relations")
    if not isinstance(nodes, list) or not isinstance(relations, list):
        raise HTTPException(status_code=400, detail="图谱文件必须包含 nodes 和 relations 数组")
    if len(nodes) > 2000 or len(relations) > 5000:
        raise HTTPException(status_code=400, detail="图谱规模过大，最多 2000 个节点和 5000 条关系")

    original_ids = set()
    for index, node in enumerate(nodes, start=1):
        node_id = node.get("id")
        name = node.get("name") or node.get("label")
        if not isinstance(node_id, str) or not node_id.strip() or not isinstance(name, str) or not name.strip():
            raise HTTPException(status_code=400, detail=f"第 {index} 个节点缺少有效 id 或 name")
        if node_id in original_ids:
            raise HTTPException(status_code=400, detail=f"节点 id 重复: {node_id}")
        original_ids.add(node_id)

    for index, relation in enumerate(relations, start=1):
        if relation.get("source") not in original_ids or relation.get("target") not in original_ids:
            raise HTTPException(status_code=400, detail=f"第 {index} 条关系引用了不存在的节点")

    prefix = f"import_{current_user['user_id']}_{uuid.uuid4().hex[:8]}_"
    id_mapping = {node["id"]: prefix + node["id"] for node in nodes}
    normalized_nodes = [
        {
            **node,
            "id": id_mapping[node["id"]],
            "name": node.get("name") or node.get("label"),
            "source_document": file.filename or "论坛导入图谱",
        }
        for node in nodes
    ]
    normalized_relations = [
        {
            "source": id_mapping[relation["source"]],
            "target": id_mapping[relation["target"]],
            "relType": relation.get("type") or relation.get("relType") or "RELATED",
        }
        for relation in relations
    ]
    node_count = create_knowledge_nodes(course_id, normalized_nodes)
    relation_count = create_relations(course_id, normalized_relations)
    touch_draft(course_id)
    return {
        "success": True,
        "node_count": node_count,
        "imported_nodes": len(normalized_nodes),
        "imported_relations": relation_count,
        "message": "图谱已导入教师草稿，请审核后重新发布给学生",
    }


@router.get("/attachment/{attachment_id}/download")
async def download_attachment(
    attachment_id: int,
    current_user: dict = Depends(get_current_user),
):
    attachment = get_attachment(attachment_id)
    if not attachment:
        raise HTTPException(status_code=404, detail="附件不存在或已删除")

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT s.course_id
                   FROM forum_attachments a
                   JOIN forum_posts p ON a.post_id = p.id
                   JOIN forum_sections s ON p.section_id = s.id
                   WHERE a.id = %s""",
                (attachment_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="附件所属帖子不存在")
    _require_course_member(row["course_id"], current_user)

    filepath = attachment["filepath"]
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="附件文件不存在")
    with open(filepath, "rb") as source:
        content = source.read()
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(attachment['filename'])}",
            "Content-Length": str(len(content)),
        },
    )


