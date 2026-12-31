"""Public Q&A outline is evidence-based; private model reasoning is never an answer."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qwen_client import _parse_qwen_response
from services.qa_explanation import build_public_analysis_steps
from routes import student_ai


class FakeResponse:
    status_code = 200

    def __init__(self, message):
        self.message = message

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": self.message}]}


def test_reasoning_only_cannot_become_visible_answer():
    with pytest.raises(RuntimeError, match="正式回答为空"):
        _parse_qwen_response(FakeResponse({
            "content": None,
            "reasoning_content": "我猜这个节点 ID 可能对应 IPv6……",
        }))


def test_formal_content_wins_over_private_reasoning():
    result = _parse_qwen_response(FakeResponse({
        "content": "IPv6 地址长度为 128 位。",
        "reasoning_content": "内部分析不可展示",
    }))
    assert result == "IPv6 地址长度为 128 位。"


def test_public_outline_only_names_retrieved_nodes():
    steps = build_public_analysis_steps(
        "讲一下 IPv6", [{"name": "IPv6地址表示"}], "bm25+vector", direct=True
    )
    assert "《IPv6地址表示》" in " ".join(steps)
    assert "先给结论" in steps[-1]
    absent = build_public_analysis_steps("讲一下 IPv6", [], "none", direct=True)
    assert "未提供可引用节点" in absent[1]
    assert "《IPv6地址表示》" not in " ".join(absent)


def test_route_returns_and_saves_public_outline(monkeypatch):
    import asyncio

    captured = {}
    monkeypatch.setattr(student_ai, "_check_qa_rate_limit", lambda user_id: None)
    monkeypatch.setattr(student_ai, "resolve_conversation", lambda *args: (123, True, False))
    monkeypatch.setattr(student_ai, "get_chat_history", lambda *args: [])
    monkeypatch.setattr(student_ai, "chat_with_rag", lambda **kwargs: {
        "answer": "IPv6 地址有 128 位。",
        "references": [{"node_id": "real-node", "name": "IPv6地址表示", "description": "128 位地址"}],
        "guidance_type": "direct_answer", "retrieval_method": "bm25+vector",
    })

    def fake_record(*args):
        captured["record_args"] = args

    monkeypatch.setattr(student_ai, "record_message", fake_record)

    result = asyncio.run(student_ai.student_chat(
        user_id=1, course_id=1, question="讲一下 IPv6", skip_guidance=True,
        topic_tag=None, thread_topic_tag=None, conversation_id=None,
        force_new=True, current_user={"role": "student", "user_id": 1},
    ))
    assert "《IPv6地址表示》" in " ".join(result["analysis_steps"])
    assert "128 位地址" in " ".join(result["analysis_steps"])
    assert captured["record_args"][-1] == result["analysis_steps"]
    assert result["answer"] == "IPv6 地址有 128 位。"

def test_saved_outline_survives_conversation_reload(monkeypatch):
    import conversation_service

    statements = []
    row = {
        "question": "讲一下 IPv6", "answer": "IPv6 地址有 128 位。",
        "references": None, "related_questions": None,
        "analysis_steps": '["明确本轮问题", "核对课程依据"]',
    }

    class Cursor:
        lastrowid = 5
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params=None): statements.append((query, params))
        def fetchone(self): return {"id": 123, "channel": "chat"}
        def fetchall(self): return [row]

    class Connection:
        def cursor(self): return Cursor()
        def commit(self): pass
        def close(self): pass

    monkeypatch.setattr(conversation_service, "get_connection", lambda: Connection())
    steps = ["明确本轮问题", "核对课程依据"]
    conversation_service.record_message(
        123, 1, 1, "讲一下 IPv6", "IPv6 地址有 128 位。", analysis_steps=steps
    )
    insert_query, insert_args = statements[0]
    assert "`analysis_steps`" in insert_query
    # 16 个占位符：新增 offline 列后由 15 升为 16（与 insert_args 同长）
    assert insert_query.count("%s") == len(insert_args) == 16
    # 列序末尾为 analysis_steps, offline（offline 于 2026-09-21 追加在最后）
    assert insert_args[-2] == '["明确本轮问题", "核对课程依据"]'
    assert insert_args[-1] == 0

    statements.clear()
    detail = conversation_service.get_conversation_messages(123, 1, 1)
    assert detail["messages"][0]["analysis_steps"] == steps