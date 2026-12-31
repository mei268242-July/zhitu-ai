"""
论坛模块业务逻辑层（V2 新增）

负责权限校验、版块初始化、通知触发等
"""
from mysql_client import (
    create_forum_section, get_forum_sections, get_connection,
    create_notification
)


# 默认版块配置
DEFAULT_SECTIONS = [
    {"name": "课程问答", "description": "学生提问、老师解答", "order_num": 0},
    {"name": "学习交流", "description": "学习心得、资源分享", "order_num": 1},
    {"name": "实验讨论", "description": "实验问题求助与经验交流", "order_num": 2},
    {"name": "通知公告", "description": "课程通知、考试安排（仅教师可发帖）", "order_num": 3},
]


def init_course_forum(course_id: int) -> list:
    """
    初始化课程的默认论坛版块（幂等：已有版块则跳过）
    返回版块列表
    """
    existing = get_forum_sections(course_id)
    if existing:
        return existing

    sections = []
    for cfg in DEFAULT_SECTIONS:
        sid = create_forum_section(
            course_id=course_id,
            name=cfg["name"],
            description=cfg["description"],
            order_num=cfg["order_num"],
        )
        cfg["id"] = sid
        cfg["course_id"] = course_id
        cfg["created_at"] = None
        sections.append(cfg)
    return sections


def can_post_in_section(section_name: str, user_role: str) -> bool:
    """检查用户是否可在某版块发帖"""
    if section_name == "通知公告" and user_role != "teacher":
        return False
    return True


def can_manage_post(user_id: int, post_user_id: int,
                    user_role: str) -> bool:
    """检查用户是否可管理帖子（删除/编辑/置顶/加精）"""
    if user_role == "teacher":
        return True
    if user_id == post_user_id:
        return True
    return False


def notify_on_reply(post_id: int, reply_user_id: int,
                    parent_reply_id: int = None, content: str = ""):
    """回复时通知帖主（及楼中楼的被回复者）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 1. 查询帖主
            cur.execute(
                "SELECT user_id, title FROM forum_posts WHERE id = %s",
                (post_id,)
            )
            post = cur.fetchone()
            if not post:
                return
            notified = set()

            # 通知帖主（非回复自己）
            if post["user_id"] != reply_user_id and post["user_id"] not in notified:
                snippet = content[:50] + ("..." if len(content) > 50 else "")
                create_notification(
                    user_id=post["user_id"],
                    ntype="reply",
                    from_user_id=reply_user_id,
                    content=f"回复了你的帖子：{snippet}",
                    post_id=post_id,
                    reply_id=None,
                )
                notified.add(post["user_id"])

            # 2. 楼中楼：通知被回复的父回复作者
            if parent_reply_id:
                cur.execute(
                    "SELECT user_id FROM forum_replies WHERE id = %s",
                    (parent_reply_id,)
                )
                parent = cur.fetchone()
                if parent and parent["user_id"] != reply_user_id and parent["user_id"] not in notified:
                    snippet = content[:50] + ("..." if len(content) > 50 else "")
                    create_notification(
                        user_id=parent["user_id"],
                        ntype="reply",
                        from_user_id=reply_user_id,
                        content=f"回复了你：{snippet}",
                        post_id=post_id,
                        reply_id=parent_reply_id,
                    )
                    notified.add(parent["user_id"])
    finally:
        conn.close()


def notify_on_like(target_type: str, target_id: int, like_user_id: int):
    """点赞时通知帖子/回复作者"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if target_type == "post":
                cur.execute(
                    "SELECT user_id, title FROM forum_posts WHERE id = %s",
                    (target_id,)
                )
                target = cur.fetchone()
                if target and target["user_id"] != like_user_id:
                    create_notification(
                        user_id=target["user_id"],
                        ntype="like",
                        from_user_id=like_user_id,
                        content="赞了你的帖子",
                        post_id=target_id,
                    )
            elif target_type == "reply":
                cur.execute(
                    """SELECT r.user_id, r.post_id FROM forum_replies r
                       WHERE r.id = %s""",
                    (target_id,)
                )
                target = cur.fetchone()
                if target and target["user_id"] != like_user_id:
                    create_notification(
                        user_id=target["user_id"],
                        ntype="like",
                        from_user_id=like_user_id,
                        content="赞了你的回复",
                        post_id=target["post_id"],
                        reply_id=target_id,
                    )
    finally:
        conn.close()
