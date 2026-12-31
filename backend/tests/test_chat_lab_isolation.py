"""Intelligent Q&A and experiment guidance must keep separate model clients."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lab_model_client
import qwen_client
from routes import lab, student_ai


def test_two_answer_routes_have_distinct_model_clients():
    assert student_ai.chat_with_rag is qwen_client.chat_with_rag
    assert lab.call_lab_deepseek is lab_model_client.call_lab_deepseek
    assert lab.call_lab_deepseek is not qwen_client._call_qwen
    assert not hasattr(lab, "_call_qwen")
import pytest
from fastapi import HTTPException
import mysql_client


@pytest.mark.asyncio
async def test_qa_rejects_lab_conversation(monkeypatch):
    monkeypatch.setattr(student_ai, "_check_qa_rate_limit", lambda user_id: None)
    monkeypatch.setattr(student_ai, "get_conversation_messages", lambda *args: {
        "conversation": {"channel": "lab"}, "messages": [{"question": "lab", "answer": "lab"}]
    })
    with pytest.raises(HTTPException) as exc:
        await student_ai.student_chat(
            user_id=1, course_id=1, question="这是什么知识点？",
            skip_guidance=False, topic_tag=None, thread_topic_tag=None,
            conversation_id=9, force_new=False,
            current_user={"role": "student", "user_id": 1},
        )
    assert exc.value.status_code == 400


def test_qa_history_query_excludes_lab(monkeypatch):
    statements = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, query, params): statements.append((query, params))
        def fetchall(self): return []

    class Connection:
        def cursor(self): return Cursor()
        def close(self): pass

    monkeypatch.setattr(mysql_client, "get_connection", lambda: Connection())
    assert mysql_client.get_chat_history(1, 2, 10) == []
    assert "mode <> 'lab'" in statements[0][0]
    assert statements[0][1] == (1, 2, 10)