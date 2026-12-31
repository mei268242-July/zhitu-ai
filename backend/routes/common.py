"""
公共接口
- 用户注册/登录
- 课程码加入
- JWT 鉴权中间件
"""
from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request
from mysql_client import (get_connection, create_user, get_user_by_username,
                           get_course_by_code, enroll_student)
from passlib.hash import bcrypt
from jose import jwt, JWTError
from datetime import datetime, timedelta
from config import (
    APP_ENV, JWT_SECRET_KEY, JWT_ALGORITHM, JWT_EXPIRE_MINUTES,
    TEACHER_REGISTRATION_CODE,
)
import re

router = APIRouter(prefix="/api", tags=["公共"])


# ================================================================
# JWT 鉴权依赖
# ================================================================

async def get_current_user(authorization: str = Header(None)):
    """
    JWT Token 验证依赖（FastAPI Depends 注入）

    用法：
        @router.get("/xxx")
        async def my_endpoint(current_user: dict = Depends(get_current_user)):
            user_id = current_user["user_id"]
            role = current_user["role"]
            ...

    返回：{"user_id": int, "username": str, "role": str}
    抛出：401（缺少令牌 / 令牌无效 / 已过期）
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="缺少认证令牌")

    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="认证格式错误，需 Bearer Token")

    token = authorization[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("sub")
        username = payload.get("username")
        role = payload.get("role")
        if not user_id:
            raise HTTPException(status_code=401, detail="无效的认证令牌")
        return {"user_id": int(user_id), "username": username, "role": role}
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="认证令牌无效或已过期")


async def require_teacher(current_user: dict = Depends(get_current_user)) -> dict:
    """角色授权依赖：仅允许教师(role=="teacher")访问管理类接口，否则 403"""
    if current_user.get("role") != "teacher":
        raise HTTPException(status_code=403, detail="需要教师权限")
    return current_user


def require_self_or_teacher(user_id: int, current_user: dict) -> None:
    """阻止普通用户通过篡改 user_id 访问其他学生的数据。"""
    if current_user.get("role") != "teacher" and current_user.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="无权访问其他用户的数据")


def require_course_access(course_id: int, current_user: dict) -> None:
    """教师只能访问自己的课程，学生只能访问已加入的课程。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if current_user.get("role") == "teacher":
                cur.execute(
                    "SELECT 1 FROM courses WHERE id=%s AND teacher_id=%s",
                    (course_id, current_user["user_id"]),
                )
            else:
                cur.execute(
                    "SELECT 1 FROM enrollments WHERE course_id=%s AND user_id=%s",
                    (course_id, current_user["user_id"]),
                )
            allowed = cur.fetchone()
    finally:
        conn.close()
    if not allowed:
        raise HTTPException(status_code=403, detail="未加入该课程或无权访问")


async def require_owned_course(
    request: Request,
    current_user: dict = Depends(require_teacher),
) -> dict:
    """从路径、查询或表单中提取 course_id，并校验课程所有权。"""
    course_id = request.path_params.get("course_id") or request.query_params.get("course_id")
    if course_id is None and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        content_type = request.headers.get("content-type", "")
        if "form" in content_type or "multipart" in content_type:
            form = await request.form()
            course_id = form.get("course_id")
    if course_id is None:
        return current_user

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            try:
                normalized_course_id = int(course_id)
            except (ValueError, TypeError):
                raise HTTPException(status_code=404, detail="课程不存在")
            cur.execute(
                "SELECT teacher_id FROM courses WHERE id = %s",
                (normalized_course_id,),
            )
            course = cur.fetchone()
    finally:
        conn.close()
    if not course:
        raise HTTPException(status_code=404, detail="课程不存在")
    if course["teacher_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="无权管理其他教师的课程")
    return current_user


# ================================================================
# 注册
# ================================================================

@router.post("/register")
async def register(
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form("student"),     # "teacher" | "student"
    teacher_registration_code: str = Form(""),
):
    """用户注册"""
    if role not in {"student", "teacher"}:
        raise HTTPException(status_code=400, detail="用户角色不合法")
    if role == "teacher" and APP_ENV in {"production", "prod"}:
        if teacher_registration_code != TEACHER_REGISTRATION_CODE:
            raise HTTPException(status_code=403, detail="教师注册码无效")

    # 验证用户名格式
    if not re.match(r'^[a-zA-Z0-9_]{3,20}$', username):
        raise HTTPException(status_code=400, detail="用户名需为3-20位字母、数字或下划线")

    if len(password) < 6:
        raise HTTPException(status_code=400, detail="密码至少6位")

    # 检查是否已存在
    existing = get_user_by_username(username)
    if existing:
        raise HTTPException(status_code=400, detail="用户名已存在")

    # 哈希密码并创建用户
    password_hash = bcrypt.hash(password)
    user_id = create_user(username, password_hash, role)

    return {
        "success": True,
        "user_id": user_id,
        "username": username,
        "role": role
    }


# ================================================================
# 登录
# ================================================================

@router.post("/login")
async def login(
    username: str = Form(...),
    password: str = Form(...)
):
    """用户登录，返回 JWT Token"""
    user = get_user_by_username(username)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    if not bcrypt.verify(password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    # 生成 JWT Token
    expire = datetime.utcnow() + timedelta(minutes=JWT_EXPIRE_MINUTES)
    payload = {
        "sub": str(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "exp": expire
    }
    token = jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    return {
        "success": True,
        "token": token,
        "user_id": user["id"],
        "username": user["username"],
        "role": user["role"]
    }


@router.put("/account/password")
async def change_password(
    current_password: str = Form(...),
    new_password: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """修改当前登录用户的密码，并校验原密码。"""
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="新密码至少需要 6 位")
    if current_password == new_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE id = %s", (current_user["user_id"],))
            user = cur.fetchone()
            if not user or not bcrypt.verify(current_password, user["password_hash"]):
                raise HTTPException(status_code=400, detail="当前密码不正确")
            cur.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s",
                (bcrypt.hash(new_password), current_user["user_id"]),
            )
            conn.commit()
    finally:
        conn.close()
    return {"success": True, "message": "密码修改成功"}


# ================================================================
# 课程码加入
# ================================================================

@router.post("/course/join")
async def join_course(
    user_id: int = Form(...),
    course_code: str = Form(...),
    current_user: dict = Depends(get_current_user),
):
    """
    学生通过 6 位课程码加入课程

    验证课程码 → 确认存在 → 记录加入关系
    """
    require_self_or_teacher(user_id, current_user)
    # 普通学生只能以自己的 JWT 身份加入课程，避免伪造 user_id。
    if current_user.get("role") != "teacher":
        user_id = current_user["user_id"]

    course = get_course_by_code(course_code)
    if not course:
        raise HTTPException(status_code=404, detail="课程码无效，未找到对应课程")

    # 记录选课关系（enrollments 表）
    enrolled = enroll_student(user_id, course["id"])
    if not enrolled:
        raise HTTPException(status_code=409, detail="你已加入该课程")

    # 更新课程学生计数
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE courses SET student_count = student_count + 1 WHERE id = %s",
                (course["id"],)
            )
            conn.commit()
    finally:
        conn.close()

    return {
        "success": True,
        "course_id": course["id"],
        "course_name": course["name"],
        "teacher_id": course["teacher_id"]
    }
