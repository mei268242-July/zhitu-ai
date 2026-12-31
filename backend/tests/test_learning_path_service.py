import unittest
from datetime import datetime, timedelta, timezone

from services.learning_path_service import (
    NodeState, estimate_node_state, plan_path, _validate_intent, _audit_planned_path,
    _parse_adjustment_locally,
)


GRAPH = {
    "nodes": [
        {"id": "a", "label": "基础", "estimated_minutes": 10},
        {"id": "b", "label": "核心", "estimated_minutes": 20},
        {"id": "c", "label": "应用", "estimated_minutes": 20},
    ],
    "edges": [
        {"source": "a", "target": "b", "relation": "PREREQUISITE"},
        {"source": "b", "target": "c", "relation": "PREREQUISITE"},
    ],
}


class LearningPathServiceTest(unittest.TestCase):
    def test_prerequisites_are_never_violated(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning") for nid in "abc"}
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        self.assertEqual(result["path"], ["a", "b", "c"])

    def test_mastered_prerequisite_is_skipped(self):
        states = {
            "a": NodeState(mastery=.9, confidence=.8, status="mastered"),
            "b": NodeState(mastery=.4, confidence=.6, status="learning"),
            "c": NodeState(mastery=.3, confidence=.6, status="learning"),
        }
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        self.assertEqual(result["path"], ["b", "c"])

    def test_recent_provisional_pass_temporarily_unlocks_next_node(self):
        states = {
            "a": NodeState(mastery=.72, confidence=.55, status="provisional", provisional_pass=True, pass_count=1),
            "b": NodeState(mastery=.4, confidence=.6, status="learning"),
            "c": NodeState(mastery=.3, confidence=.6, status="learning"),
        }
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        self.assertEqual(result["path"], ["b", "c"])

    def test_budget_limits_path(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, status="learning") for nid in "abc"}
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=25)
        self.assertEqual(result["path"], ["a"])
        self.assertLessEqual(result["total_estimated_minutes"], 25)

    def test_cycle_is_degraded_with_warning(self):
        graph = {"nodes": GRAPH["nodes"], "edges": GRAPH["edges"] + [
            {"source": "c", "target": "a", "relation": "PREREQUISITE"}
        ]}
        states = {nid: NodeState(mastery=.2, confidence=.5, status="learning") for nid in "abc"}
        result = plan_path(graph, states, learning_goal="应用", budget_minutes=80)
        self.assertTrue(result["path"])
        self.assertTrue(any("关系环" in warning for warning in result["warnings"]))

    def test_adjustment_changes_mode_without_breaking_constraints(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning") for nid in "abc"}
        result = plan_path(
            GRAPH, states, learning_goal="应用", budget_minutes=120,
            adjustment_instruction="时间紧，请精简为考试冲刺路径",
        )
        self.assertEqual(result["mode"], "exam")
        self.assertEqual(result["path"], ["a", "b"])
        self.assertTrue(result["changes"])

    def test_steps_use_stable_node_ids_and_explanations(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning") for nid in "abc"}
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        self.assertEqual(result["steps"][0]["nodeId"], "a")
        self.assertIn("a", result["reasons"])
        self.assertIn("completionRule", result["steps"][0])

    def test_decision_map_exposes_scores_dependencies_and_remediation(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning") for nid in "abc"}
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        first, second = result["steps"][0], result["steps"][1]
        self.assertGreaterEqual(len(first["scoreBreakdown"]), 9)
        self.assertIn("recommendationScore", first)
        self.assertEqual(second["dependencies"][0]["nodeId"], "a")
        self.assertEqual(first["unlocks"][0]["nodeId"], "b")
        self.assertIn("pass", first["branch"])
        self.assertIn("fail", first["branch"])
        self.assertEqual(first["completionRule"]["minQuestions"], 3)
        self.assertEqual(first["destination"]["type"], "path_task")
        self.assertEqual(result["decision_map"]["mainEdges"][0], {
            "source": "a", "target": "b", "type": "NEXT",
        })

    def test_repeated_failure_escalates_intervention(self):
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning") for nid in "abc"}
        states["a"].failure_count = 3
        result = plan_path(GRAPH, states, learning_goal="应用", budget_minutes=60)
        self.assertEqual(result["steps"][0]["intervention"]["level"], 3)
        self.assertIn("教师", result["steps"][0]["intervention"]["label"])

    def test_strong_practice_overrides_self_report(self):
        state = estimate_node_state(
            {"status": "mastered", "exam_scope": 0, "updated_at": datetime.now(timezone.utc)},
            {"attempts": 5, "correct_count": 1, "last_attempt_at": datetime.now(timezone.utc)},
            {"wrong_count": 4, "is_redo_correct": 0},
        )
        self.assertLess(state.mastery, .8)
        self.assertNotEqual(state.status, "mastered")

    def test_old_mastery_becomes_review_due(self):
        state = estimate_node_state(
            {"status": "mastered", "exam_scope": 1,
             "updated_at": datetime.now(timezone.utc) - timedelta(days=60)},
            {"attempts": 6, "correct_count": 6,
             "last_attempt_at": datetime.now(timezone.utc) - timedelta(days=60)},
            {},
        )
        self.assertGreater(state.review_due, .65)

    def test_five_level_self_report_uses_explainable_fusion(self):
        state = estimate_node_state(
            {"status": "basic", "updated_at": datetime.now(timezone.utc)},
            {"attempts": 4, "correct_count": 4, "last_attempt_at": datetime.now(timezone.utc)},
            {},
        )
        self.assertEqual(state.self_mastery, .6)
        self.assertAlmostEqual(state.mastery, .75 * state.system_mastery + .25 * state.self_mastery, places=3)

    def test_navigation_root_is_not_a_learning_task(self):
        graph = {
            "nodes": [
                {"id": "root", "label": "课程首页"},
                {"id": "course_root", "label": "计算机网络", "type": "课程"},
            ] + GRAPH["nodes"],
            "edges": [{"source": "root", "target": "a", "relation": "CONTAINS"}] + GRAPH["edges"],
        }
        states = {nid: NodeState(mastery=.2, confidence=.5, status="learning") for nid in "abc"}
        result = plan_path(graph, states, learning_goal="应用", budget_minutes=60)
        self.assertNotIn("root", result["path"])
        self.assertNotIn("course_root", result["path"])

    def test_exam_target_changes_gap_and_exposes_basis(self):
        states = {nid: NodeState(mastery=.7, confidence=.7, status="learning", exam_scope=True) for nid in "abc"}
        result = plan_path(
            GRAPH, states, mode="exam", learning_goal="应用", budget_minutes=60,
            exam_urgency=.9, target_mastery=.9,
        )
        self.assertEqual(result["algorithm_details"]["targetMastery"], .9)
        self.assertEqual(result["algorithm_details"]["examUrgency"], .9)

    def test_auto_mode_adapts_weights_and_returns_learning_details(self):
        graph = {
            "nodes": GRAPH["nodes"] + [{"id": "a1", "label": "基础子概念", "description": "基础的组成部分"}],
            "edges": GRAPH["edges"] + [{"source": "a", "target": "a1", "relation": "SUB_CONCEPT"}],
        }
        states = {nid: NodeState(mastery=.2, confidence=.5, weak=.8, status="learning", wrong_count=2) for nid in "abc"}
        states["a1"] = NodeState(mastery=.4, confidence=.4, status="learning")
        result = plan_path(graph, states, mode="auto", learning_goal="应用", budget_minutes=80)
        self.assertEqual(result["mode"], "auto")
        self.assertTrue(result["algorithm_details"]["adaptiveSignals"])
        first = next(step for step in result["steps"] if step["nodeId"] == "a")
        self.assertEqual(first["subKnowledge"][0]["nodeId"], "a1")
        self.assertEqual([item["type"] for item in first["learningItems"]], ["concept", "example", "practice"])

    def test_llm_intent_is_whitelisted_and_clamped(self):
        nodes = {node["id"]: {**node, "label": node["label"]} for node in GRAPH["nodes"]}
        intent, warnings = _validate_intent({
            "budgetMinutes": 9999, "maxSteps": -3,
            "focusNodeIds": ["a", "不存在"],
            "weightBoosts": {"weak": 9, "hacker": 1},
            "unexpected": "ignored",
        }, nodes, 120, 7)
        self.assertEqual(intent["budgetMinutes"], 480)
        self.assertEqual(intent["maxSteps"], 1)
        self.assertEqual(intent["focusNodeIds"], ["a"])
        self.assertEqual(intent["weightBoosts"], {"weak": .3})
        self.assertNotIn("unexpected", intent)
        self.assertTrue(warnings)

    def test_output_audit_rejects_duplicate_and_invalid_order(self):
        nodes = {node["id"]: {**node, "label": node["label"]} for node in GRAPH["nodes"]}
        prereqs = {"a": set(), "b": {"a"}, "c": {"b"}}
        audit = _audit_planned_path({
            "path": ["b", "a", "a"], "total_estimated_minutes": 30,
        }, nodes, prereqs, 60)
        self.assertFalse(audit["passed"])
        self.assertFalse(audit["checks"]["noDuplicates"])
        self.assertFalse(audit["checks"]["prerequisitesValid"])

    def test_local_adjustment_understands_relearn_topic_without_llm(self):
        nodes = {
            "transport": {"id": "transport", "label": "传输方式"},
            "osi": {"id": "osi", "label": "OSI传输层"},
            "ietf": {"id": "ietf", "label": "IETF"},
        }
        intent, warnings, source = _parse_adjustment_locally(
            "我想重新学习传输方式", nodes, 120, 7,
        )
        self.assertEqual(source, "rules")
        self.assertIn("transport", intent["focusNodeIds"])
        self.assertIn("传输方式", intent["explanation"])
        self.assertFalse(warnings)

    def test_local_adjustment_understands_minutes_and_steps(self):
        nodes = {"a": {"id": "a", "label": "基础"}}
        intent, _warnings, _source = _parse_adjustment_locally(
            "每天40分钟，精简到4步", nodes, 120, 7,
        )
        self.assertEqual(intent["budgetMinutes"], 40)
        self.assertEqual(intent["maxSteps"], 4)


if __name__ == "__main__":
    unittest.main()
