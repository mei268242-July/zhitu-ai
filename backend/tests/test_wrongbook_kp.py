"""错题本知识点闭环针对性测试（阶段4收口）"""
import unittest
from unittest.mock import MagicMock, patch

from mysql_client import get_wrong_book
from routes.quiz_mgmt import _attach_kp_names


def _make_conn(rows):
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn


class WrongBookKpTest(unittest.TestCase):
    def test_get_wrong_book_returns_kp_node_ids(self):
        rows = [
            {"id": 1, "question_id": 10, "kp_node_ids": "n1,n2"},
            {"id": 2, "question_id": 11, "kp_node_ids": None},
        ]
        conn = _make_conn(rows)
        with patch("mysql_client.get_connection", return_value=conn):
            result = get_wrong_book(1, 9)
        self.assertEqual(result, rows)
        sql, params = conn.cursor.return_value.__enter__.return_value.execute.call_args[0]
        self.assertIn("GROUP_CONCAT(t.node_id)", sql)
        self.assertIn("question_kp_tags", sql)
        self.assertEqual(params, (1, 9))

    def test_get_wrong_book_supports_include_corrected(self):
        conn = _make_conn([])
        with patch("mysql_client.get_connection", return_value=conn):
            get_wrong_book(1, 9, include_corrected=True)
        sql, _ = conn.cursor.return_value.__enter__.return_value.execute.call_args[0]
        self.assertNotIn("is_redo_correct", sql)

    def test_attach_kp_names_maps_node_names(self):
        rows = [{"id": 1, "kp_node_ids": "n1,n2"}]
        graph = {
            "nodes": [
                {"id": "n1", "label": "牛顿定律"},
                {"id": "n2", "label": "受力分析"},
            ]
        }
        with patch("routes.quiz_mgmt.get_published_graph", return_value=graph):
            result = _attach_kp_names(rows, 9)
        self.assertEqual(result[0]["kp_nodes"], [
            {"id": "n1", "name": "牛顿定律"},
            {"id": "n2", "name": "受力分析"},
        ])

    def test_attach_kp_names_handles_empty_rows(self):
        with patch("routes.quiz_mgmt.get_published_graph", return_value=None):
            self.assertEqual(_attach_kp_names([], 9), [])


if __name__ == "__main__":
    unittest.main()
