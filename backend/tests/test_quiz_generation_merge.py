from unittest.mock import patch

import quiz_service


def test_dify_generation_preserves_explicit_path_node_ids():
    generated = {
        "questions": [{
            "type": "choice",
            "stem": "示例题",
            "answer": "A",
            "options": ["A", "B"],
            "knowledge_point": "展示名称",
            "nodeIds": ["dify-node"],
        }]
    }

    with patch("dify_client.generate_quiz_questions", return_value=generated) as dify, \
         patch.object(quiz_service, "_db_create_question", return_value=101) as create:
        result = quiz_service.ai_generate_and_save(
            course_id=7,
            knowledge_points="知识点",
            node_ids=["path-node"],
        )

    assert result[0]["question_id"] == 101
    assert create.call_args.kwargs["node_ids"] == ["path-node", "dify-node"]
    assert dify.call_args.kwargs["course_context"] == "课程 ID：7"


def test_qwen_fallback_uses_supported_course_context_contract():
    generated = {
        "questions": [{
            "type": "fill_blank",
            "stem": "示例填空",
            "answer": "答案",
            "knowledge_point": "回退知识点",
        }]
    }

    with patch("dify_client.generate_quiz_questions", side_effect=RuntimeError("offline")), \
         patch.object(quiz_service, "_qwen_generate_quiz", return_value=generated) as qwen, \
         patch.object(quiz_service, "_db_create_question", return_value=102) as create:
        result = quiz_service.ai_generate_and_save(
            course_id=8,
            knowledge_points="知识点",
        )

    assert result[0]["_engine"] == "qwen"
    assert create.call_args.kwargs["node_ids"] == ["回退知识点"]
    assert qwen.call_args.kwargs["course_context"] == "课程 ID：8"
