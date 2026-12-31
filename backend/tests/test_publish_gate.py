"""发布门禁与原子发布针对性测试（阶段2收口）"""
import unittest
from unittest.mock import patch

import neo4j_client
from services.learning_path_service import generate_personalized_path


class _FakeTx:
    """模拟 Neo4j 事务：记录所有 run 的语句，并支持单条查询返回计数"""

    def __init__(self, count=0):
        self.statements = []
        self._count = count

    def run(self, query, **params):
        self.statements.append(query)
        return _FakeResult(self._count)


class _FakeResult:
    def __init__(self, count=0):
        self._count = count

    def consume(self):
        return _FakeSummary()

    def single(self):
        return {"cnt": self._count}


class _FakeSummary:
    class Counters:
        relationships_created = 0

    counters = Counters()


class _FakeSession:
    def __init__(self, count=0):
        self.executed = []
        self._count = count

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute_write(self, fn):
        tx = _FakeTx(self._count)
        result = fn(tx)
        self.executed.append((tx, result))
        return result


class _FakeDriver:
    def __init__(self):
        self.session_obj = _FakeSession()

    def session(self):
        return self.session_obj


class PublishGateTest(unittest.TestCase):
    """未发布时学生端禁止读取草稿"""

    def test_graph_with_progress_returns_empty_when_unpublished(self):
        with patch.object(neo4j_client, "get_published_graph", return_value=None):
            data = neo4j_client.get_graph_with_progress(user_id=1, course_id=9)
        self.assertEqual(data["nodes"], [])
        self.assertEqual(data["edges"], [])
        self.assertFalse(data["publication"]["published"])
        self.assertIn("尚未发布", data["message"])

    def test_student_node_detail_does_not_leak_draft_when_unpublished(self):
        with patch.object(neo4j_client, "get_published_graph", return_value=None), \
             patch.object(neo4j_client, "get_node_detail") as mock_get_detail:
            mock_get_detail.return_value = {"name": "草稿节点"}
            detail = neo4j_client.get_student_node_detail(course_id=9, node_id="n1")
        self.assertTrue(detail.get("unpublished"))
        # 草稿详情函数不得被调用（禁止穿透）
        mock_get_detail.assert_not_called()

    def test_personalized_path_blocks_when_unpublished(self):
        with patch.object(neo4j_client, "get_published_graph", return_value=None):
            result = generate_personalized_path(user_id=1, course_id=9, mode="balanced")
        self.assertFalse(result["published"])
        self.assertEqual(result["steps"], [])
        self.assertIn("尚未发布", result["message"])


class PublishAtomicTest(unittest.TestCase):
    """发布过程必须使用单个写事务"""

    def test_publish_uses_single_write_transaction(self):
        draft = {
            "nodes": [
                {"id": "n1", "label": "节点1", "description": "说明1"},
                {"id": "n2", "label": "节点2", "description": "说明2"},
            ],
            "edges": [
                {"source": "n1", "target": "n2", "relation": "PREREQUISITE"},
            ],
        }
        fake_driver = _FakeDriver()
        fake_driver.session_obj._count = 2  # 校验计数与草稿节点数一致
        with patch.object(neo4j_client, "_get_driver", return_value=fake_driver), \
             patch.object(neo4j_client, "get_full_graph", return_value=draft):
            result = neo4j_client.publish_graph(course_id=9)

        tx, _ = fake_driver.session_obj.executed[0]
        joined = "\n".join(tx.statements)
        self.assertEqual(result["node_count"], 2)
        self.assertTrue(result["published"])
        # 单事务内必须包含：写入临时版本、校验、删除旧正式版、切换标签
        self.assertIn("PendingKnowledgeNode", joined)
        self.assertIn("count(n) AS cnt", joined)
        self.assertIn("DETACH DELETE n", joined)
        self.assertIn("REMOVE n:PendingKnowledgeNode", joined)
        self.assertIn("SET n:PublishedKnowledgeNode", joined)


if __name__ == "__main__":
    unittest.main()
