from unittest.mock import patch

from services.reverse_teaching_service import reverse_teaching_turn


NODE = {
    "id": "tcp", "name": "TCP", "source_text": "TCP提供可靠的面向连接传输。",
    "relations": [
        {"related_id": "udp", "related_name": "UDP", "relation": "CONTRASTS_WITH"},
    ],
}


def test_initial_question_is_grounded_in_current_node():
    with patch("services.reverse_teaching_service.get_student_node_detail", return_value=NODE), \
         patch("services.reverse_teaching_service._call_qwen", side_effect=RuntimeError("offline")):
        result = reverse_teaching_turn(5, "tcp")
    assert "TCP" in result["message"]
    assert result["relatedNodes"][0]["nodeId"] == "udp"


def test_model_cannot_return_unknown_weak_node():
    payload = '{"message":"老师，请继续解释。","stage":"follow_up","score":70,"feedback":"可靠性部分还不完整","mastered":false,"weakNodeId":"invented"}'
    with patch("services.reverse_teaching_service.get_student_node_detail", return_value=NODE), \
         patch("services.reverse_teaching_service._call_qwen", return_value=payload):
        result = reverse_teaching_turn(5, "tcp", "TCP会确认和重传")
    assert result["weakNode"] is None
    assert result["score"] == 70


def test_known_weak_node_returns_clickable_graph_identity():
    payload = '{"message":"UDP为什么不这样做？","stage":"follow_up","score":55,"feedback":"需要对比UDP","mastered":false,"weakNodeId":"udp"}'
    with patch("services.reverse_teaching_service.get_student_node_detail", return_value=NODE), \
         patch("services.reverse_teaching_service._call_qwen", return_value=payload):
        result = reverse_teaching_turn(5, "tcp", "我不清楚UDP")
    assert result["weakNode"] == {"nodeId": "udp", "nodeName": "UDP", "relation": "CONTRASTS_WITH"}
