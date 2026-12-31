"""A fresh Q&A must not continue an old IPv6 teaching step implicitly."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from routes import student_ai
from services.chat_memory_retrieval import select_relevant_chat_memory
import qwen_client

_IPV6_ROWS = [
    {"question": "IPv6地址类型是什么？", "answer": "IPv6有单播、多播和任播地址。"},
    {"question": "IPv6和IPv4区别是什么？", "answer": "IPv6地址长度为128位。"},
]


def test_generic_new_direction_does_not_recall_ipv6():
    assert select_relevant_chat_memory("下一步做什么", _IPV6_ROWS) == ""
    assert select_relevant_chat_memory("推荐下一步学什么", _IPV6_ROWS) == ""


def test_named_old_topic_can_retrieve_relevant_history():
    context = select_relevant_chat_memory("之前讲的IPv6地址类型再深入解释一下", _IPV6_ROWS)
    assert "IPv6地址类型" in context
    assert "IPv6和IPv4区别" in context


def test_progress_is_not_inferred_from_reply_count():
    rows = [{"role": "assistant", "content": "提示一"}] * 10
    assert qwen_client._extract_prev_step(rows) is None
    assert qwen_client._extract_prev_step([
        {"role": "assistant", "content": "提示一", "guidance_step": 0},
        {"role": "assistant", "content": "提示二", "guidance_step": 1},
        {"role": "assistant", "content": "提示三", "guidance_step": 2},
    ]) == 2
    assert qwen_client._extract_prev_step([
        {"role": "assistant", "content": "当前进度：正在学《IPv6》的第 10 步", "guidance_step": 10},
    ]) == 0


@pytest.mark.asyncio
async def test_forced_new_chat_has_no_live_ipv6_history(monkeypatch):
    captured = {}
    monkeypatch.setattr(student_ai, "_check_qa_rate_limit", lambda user_id: None)
    monkeypatch.setattr(student_ai, "resolve_conversation", lambda *args: (77, True, False))
    monkeypatch.setattr(student_ai, "get_chat_history", lambda *args: _IPV6_ROWS)
    monkeypatch.setattr(student_ai, "record_message", lambda *args: None)

    def fake_rag(**kwargs):
        captured.update(kwargs)
        return {"answer": "可以从路由、DNS或传输层选择下一步。", "guidance_type": "socratic_lead", "guidance_step": 0}

    monkeypatch.setattr(student_ai, "chat_with_rag", fake_rag)
    result = await student_ai.student_chat(
        user_id=1, course_id=1, question="推荐下一步学什么",
        skip_guidance=False, topic_tag=None, thread_topic_tag=None,
        conversation_id=None, force_new=True,
        current_user={"role": "student", "user_id": 1},
    )
    assert captured["conversation_history"] == []
    assert captured["past_context"] == ""
    assert captured["new_conversation"] is True
    assert result["conversation_id"] == 77


@pytest.mark.asyncio
async def test_new_chat_can_look_up_named_old_ipv6_topic(monkeypatch):
    captured = {}
    monkeypatch.setattr(student_ai, "_check_qa_rate_limit", lambda user_id: None)
    monkeypatch.setattr(student_ai, "resolve_conversation", lambda *args: (78, True, False))
    monkeypatch.setattr(student_ai, "get_chat_history", lambda *args: _IPV6_ROWS)
    monkeypatch.setattr(student_ai, "record_message", lambda *args: None)

    def fake_rag(**kwargs):
        captured.update(kwargs)
        return {"answer": "IPv6地址类型可以继续深入。", "guidance_type": "socratic_lead", "guidance_step": 0}

    monkeypatch.setattr(student_ai, "chat_with_rag", fake_rag)
    await student_ai.student_chat(
        user_id=1, course_id=1, question="之前讲的IPv6地址类型再深入解释一下",
        skip_guidance=False, topic_tag=None, thread_topic_tag=None,
        conversation_id=None, force_new=True,
        current_user={"role": "student", "user_id": 1},
    )
    assert captured["conversation_history"] == []
    assert "IPv6地址类型" in captured["past_context"]

def test_model_cannot_jump_to_old_step_in_fresh_chat(monkeypatch):
    import mysql_client
    import rag_retrieval

    calls = []
    monkeypatch.setattr(mysql_client, "get_study_progress_summary", lambda *args: "暂无学习记录")
    monkeypatch.setattr(rag_retrieval, "hybrid_retrieve", lambda *args, **kwargs: [])
    monkeypatch.setattr(rag_retrieval, "get_retriever", lambda: type("Retriever", (), {"last_method": "bm25"})())
    monkeypatch.setattr(qwen_client, "_gen_related_questions", lambda *args: [])

    def fake_model(messages, **kwargs):
        calls.extend(messages)
        return '{"answer":"可以考虑学习路由基础。\\n当前进度：正在学《IPv6》的第 10 步", "guidance_type":"socratic_lead", "guidance_step":10}'

    monkeypatch.setattr(qwen_client, "_call_qwen", fake_model)
    result = qwen_client.chat_with_rag(
        "推荐下一步学什么", 1, 1,
        conversation_history=[], past_context="", new_conversation=True,
    )
    assert result["guidance_step"] == 0
    assert "第 10 步" not in result["answer"]
    assert "不要延续旧会话" in calls[0]["content"]