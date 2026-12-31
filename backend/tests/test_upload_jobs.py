"""上传任务状态持久化针对性测试（阶段5收口）"""
import asyncio
import unittest
from unittest.mock import MagicMock, patch

from routes.teacher_upload import UPLOAD_JOBS, _set_upload_job, get_upload_status


def _await(coro):
    return asyncio.run(coro)


def _make_conn():
    cursor = MagicMock()
    cursor.fetchone.return_value = {
        "job_id": "job-1", "progress": 80, "stage": "fusing",
        "message": "抽取完成", "extra": '{"timeline":{"ok":1},"error":"boom"}',
        "updated_at": 12345.0,
    }
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn


class UploadJobsTest(unittest.TestCase):
    def setUp(self):
        UPLOAD_JOBS.clear()

    def tearDown(self):
        UPLOAD_JOBS.clear()

    def test_set_job_writes_memory_and_persists(self):
        conn = _make_conn()
        with patch("routes.teacher_upload._persist_upload_job") as persist:
            _set_upload_job("job-1", 40, "extracting", "AI抽取中", timeline={"t": 1})
        self.assertIn("job-1", UPLOAD_JOBS)
        self.assertEqual(UPLOAD_JOBS["job-1"]["progress"], 40)
        persist.assert_called_once()

    def test_get_status_restores_from_db_when_memory_miss(self):
        conn = _make_conn()
        with patch("mysql_client.get_connection", return_value=conn), \
             patch("routes.teacher_upload.UPLOAD_JOBS", {}):
            status = _await(get_upload_status("job-1"))
        self.assertEqual(status["progress"], 80)
        self.assertEqual(status["stage"], "fusing")
        # extra 中的 error/子字段被恢复
        self.assertEqual(status["error"], "boom")
        self.assertEqual(status["timeline"], {"ok": 1})

    def test_get_status_waiting_when_unknown(self):
        conn = _make_conn()
        conn.cursor.return_value.__enter__.return_value.fetchone.return_value = None
        with patch("mysql_client.get_connection", return_value=conn), \
             patch("routes.teacher_upload.UPLOAD_JOBS", {}):
            status = _await(get_upload_status("nope"))
        self.assertEqual(status["stage"], "waiting")

    def test_persist_failure_does_not_break_main_flow(self):
        with patch("mysql_client.get_connection", side_effect=RuntimeError("db down")):
            _set_upload_job("job-2", 50, "extracting", "x")  # 不应抛异常
        self.assertIn("job-2", UPLOAD_JOBS)


if __name__ == "__main__":
    unittest.main()
