import unittest
from unittest.mock import patch

from routes.teacher_upload import _build_graph_quality_report
from conversation_service import list_conversations
from analytics_service import answer_teacher_analytics_question


class GraphQualityReportTest(unittest.TestCase):
    def test_ready_graph_reports_traceability(self):
        nodes = [
            {"id": f"n{i}", "label": f"知识点{i}", "description": f"说明{i}", "source_text": f"原文{i}"}
            for i in range(20)
        ]
        relations = ["CONTAINS", "PREREQUISITE", "RELATED"]
        edges = [
            {"source": f"n{i}", "target": f"n{i + 1}", "relation": "CONTAINS" if i < 2 else relations[i % 3]}
            for i in range(19)
        ]
        with patch("routes.teacher_upload.get_full_graph", return_value={"nodes": nodes, "edges": edges}):
            report = _build_graph_quality_report(1)
        self.assertTrue(report["ready"])
        self.assertEqual(report["citation_rate"], 1.0)
        self.assertFalse(report["has_prerequisite_cycle"])

    def test_incomplete_nodes_and_dangling_edges_block_publish(self):
        nodes = [{"id": f"n{i}", "label": f"知识点{i}", "description": "说明"} for i in range(20)]
        nodes[0]["description"] = ""
        edges = [
            {"source": "n0", "target": "n1", "relation": "CONTAINS"},
            {"source": "n1", "target": "n2", "relation": "PREREQUISITE"},
            {"source": "n2", "target": "missing", "relation": "RELATED"},
        ]
        with patch("routes.teacher_upload.get_full_graph", return_value={"nodes": nodes, "edges": edges}):
            report = _build_graph_quality_report(1)
        self.assertFalse(report["ready"])
        self.assertEqual(report["missing_description_nodes"], ["n0"])
        self.assertEqual(len(report["dangling_edges"]), 1)

    def test_prerequisite_cycle_blocks_publish(self):
        nodes = [{"id": f"n{i}", "label": f"知识点{i}"} for i in range(20)]
        edges = [
            {"source": "n0", "target": "n1", "relation": "PREREQUISITE"},
            {"source": "n1", "target": "n0", "relation": "PREREQUISITE"},
            {"source": "n2", "target": "n3", "relation": "CONTAINS"},
            {"source": "n3", "target": "n4", "relation": "RELATED"},
        ]
        with patch("routes.teacher_upload.get_full_graph", return_value={"nodes": nodes, "edges": edges}):
            report = _build_graph_quality_report(1)
        self.assertFalse(report["ready"])
        self.assertTrue(report["has_prerequisite_cycle"])


class _Cursor:
    def __init__(self):
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, _sql, _params):
        self.calls += 1

    def fetchall(self):
        return [{"id": 1, "preview": "x" * 60, "status": "active"}]


class _Connection:
    def __init__(self):
        self.cursor_instance = _Cursor()

    def cursor(self):
        return self.cursor_instance

    def close(self):
        pass


class ConversationQueryTest(unittest.TestCase):
    def test_sidebar_uses_one_query_and_limits_preview(self):
        conn = _Connection()
        with patch("conversation_service.get_connection", return_value=conn):
            rows = list_conversations(1, 2, 500)
        self.assertEqual(conn.cursor_instance.calls, 1)
        self.assertEqual(len(rows[0]["preview"]), 40)


class TeacherAnalyticsQuestionTest(unittest.TestCase):
    @patch("qwen_client._call_qwen", side_effect=RuntimeError("model offline"))
    @patch("analytics_service.get_weak_points_top10")
    @patch("analytics_service.get_knowledge_mastery_class")
    @patch("analytics_service.get_class_overview")
    def test_specific_node_question_has_grounded_fallback(
        self, overview, mastery, weak, _qwen
    ):
        overview.return_value = {
            "total_students": 20, "avg_mastery_rate": 62,
            "data_coverage_rate": 80, "total_submissions": 100,
        }
        mastery.return_value = {"knowledge_points": [{
            "node_id": "n1", "label": "子网划分", "mastery_rate": 45,
            "mastered_count": 9, "total_students": 20,
            "question_count": 8, "question_correct_rate": 52,
        }]}
        weak.return_value = {"weak_points": []}

        result = answer_teacher_analytics_question(2, "目前学生对子网划分掌握程度如何？")

        self.assertTrue(result["_fallback"])
        self.assertEqual(result["matched_node_id"], "n1")
        self.assertIn("45%", result["answer"])
        self.assertIn("9/20人", result["answer"])
        self.assertIn("建议", result["answer"])


if __name__ == "__main__":
    unittest.main()
