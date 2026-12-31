"""课程三层权限校验针对性测试（阶段3收口）

核心决策统一收敛在 routes.common.require_course_access：
- 教师只能访问自己的课程（courses.teacher_id）
- 学生只能访问已加入的课程（enrollments）
"""
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from routes.common import require_course_access


def _make_conn(allowed: bool):
    cursor = MagicMock()
    cursor.fetchone.return_value = {"1": 1} if allowed else None
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn


class CourseAccessTest(unittest.TestCase):
    def _execute_args(self, conn):
        return conn.cursor.return_value.__enter__.return_value.execute.call_args[0]

    def test_teacher_allowed_own_course(self):
        conn = _make_conn(True)
        with patch("routes.common.get_connection", return_value=conn):
            require_course_access(1, {"user_id": 10, "role": "teacher"})
        sql, params = self._execute_args(conn)
        self.assertIn("teacher_id", sql)
        self.assertEqual(params, (1, 10))

    def test_teacher_forbidden_other_course(self):
        conn = _make_conn(False)
        with patch("routes.common.get_connection", return_value=conn):
            with self.assertRaises(HTTPException) as ctx:
                require_course_access(1, {"user_id": 10, "role": "teacher"})
        self.assertEqual(ctx.exception.status_code, 403)

    def test_student_allowed_enrolled_course(self):
        conn = _make_conn(True)
        with patch("routes.common.get_connection", return_value=conn):
            require_course_access(1, {"user_id": 20, "role": "student"})
        sql, params = self._execute_args(conn)
        self.assertIn("enrollments", sql)
        self.assertEqual(params, (1, 20))

    def test_student_forbidden_not_enrolled(self):
        conn = _make_conn(False)
        with patch("routes.common.get_connection", return_value=conn):
            with self.assertRaises(HTTPException) as ctx:
                require_course_access(1, {"user_id": 20, "role": "student"})
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
