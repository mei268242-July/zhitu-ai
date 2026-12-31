"""Lab parsing, direct-mode and conversation-memory regressions."""
import asyncio
import io
import sys
from pathlib import Path

from fastapi import UploadFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from routes import lab


def _topology():
    return {
        "devices": [{"name": "PC0", "type": "PC", "config": ""},
                    {"name": "Router0", "type": "Router", "config": ""}],
        "links": [{"from": "PC0", "to": "Router0", "type": "eCopper"}],
        "description": "【实测拓扑连线】\n1. PC0:FastEthernet0 ——铜线——> Router0:FastEthernet0/0\n【文件版本】Packet Tracer 6.2",
        "experiment": {"title": "测试", "purpose": ""},
        "parse_method": "pka_twofish",
        "confidence": "high",
    }


def test_file_only_returns_full_local_report_without_ai(monkeypatch, tmp_path):
    from utils import pt_export

    monkeypatch.setattr(lab, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(lab, "parse_lab_file", lambda _: _topology())
    monkeypatch.setattr(pt_export, "get_pt_status", lambda: {"installed": False, "version": None})
    monkeypatch.setattr(lab, "_call_lab_guidance", lambda **_: (_ for _ in ()).throw(AssertionError("AI should not summarize a parse-only request")))
    monkeypatch.setattr(lab, "_safe_save_chat", lambda *_, **__: 42)
    uploaded = UploadFile(filename="1(4).pkt", file=io.BytesIO(b"test"))
    result = asyncio.run(lab.upload_lab_file(
        file=uploaded, user_id=1, course_id=1, question="请分析此文件",
        chat_mode="direct", conversation_id=None, force_new=True,
    ))
    assert result["success"] is True
    assert result["guidance"]["guidance_type"] == "local_parse"
    assert "PC0:FastEthernet0" in result["guidance"]["answer"]
    assert "Packet Tracer 6.2" in result["guidance"]["answer"]


def test_only_current_conversation_contributes_last_50_turns(monkeypatch):
    rows = [{"question": f"问题{i}", "answer": f"答案{i}"} for i in range(60)]
    rows[5]["answer"] = "### 拓扑分析\n实测设备：PC0、Router0\n### 操作指导\n答案5"
    monkeypatch.setattr(lab, "get_conversation_messages",
                        lambda conv, user, course: {
                            "conversation": {"channel": "lab"}, "messages": rows})
    monkeypatch.setattr(lab, "get_chat_history",
                        lambda *_, **__: (_ for _ in ()).throw(AssertionError("other chats must not leak")))
    memory = lab._build_memory_context(1, 1, conversation_id=7)
    assert "问题9" not in memory
    assert "问题10" in memory and "问题59" in memory
    assert "实测设备：PC0" not in memory
    assert lab._build_memory_context(1, 1, conversation_id=None) == ""


def test_parse_keyword_reuses_saved_local_topology_without_ai(monkeypatch):
    rows = [{"question": "请分析此文件",
             "answer": "### 拓扑分析\n" + _topology()["description"]}]
    monkeypatch.setattr(lab, "get_conversation_messages",
                        lambda conv, user, course: {
                            "conversation": {"channel": "lab"}, "messages": rows})
    monkeypatch.setattr(lab, "_call_lab_guidance",
                        lambda **_: (_ for _ in ()).throw(AssertionError("AI should not run")))
    monkeypatch.setattr(lab, "_safe_save_chat", lambda *_, **__: 7)
    result = asyncio.run(lab.lab_chat(
        user_id=1, course_id=1, question="解析拓步文件", platform="pt",
        conversation_id=7, chat_mode="direct",
    ))
    assert "PC0:FastEthernet0" in result["answer"]
    assert result["guidance_type"] == "local_parse"

def test_direct_mode_prompt_uses_full_current_thread_and_direct_verdict(monkeypatch):
    rows = [{"question": f"问题{i}", "answer": f"回答{i}"} for i in range(60)]
    monkeypatch.setattr(lab, "get_conversation_messages",
                        lambda conv, user, course: {
                            "conversation": {"channel": "lab"}, "messages": rows})
    seen = {}

    def fake_model(**kwargs):
        seen.update(kwargs)
        return '{"answer":"目前不能判定是否做对，需要验证结果。","steps":[],"cisco_commands":[],"huawei_commands":[],"verification":"","corrections":[]}'

    monkeypatch.setattr(lab, "call_lab_deepseek", fake_model)
    result = lab._call_lab_guidance(
        topology_desc=_topology()["description"],
        question="这个实验做得对吗",
        platform="pt",
        chat_mode="direct",
        conversation_id=7,
        user_id=1,
        course_id=1,
    )
    prompt = seen["messages"][0]["content"]
    assert "问题10" in prompt and "问题59" in prompt
    assert "问题9" not in prompt
    assert "PC0:FastEthernet0" in prompt
    assert "普通模式硬规则" in prompt
    assert seen["timeout"] == 45
    assert "目前不能判定" in result["answer"]

def test_file_question_returns_full_parse_before_direct_answer(monkeypatch, tmp_path):
    from utils import pt_export

    topology = _topology()
    topology["description"] += "\n【题目说明】\n" + "本实验要求验证连通性。" * 140
    seen = {}

    def fake_guidance(**kwargs):
        seen.update(kwargs)
        return {
            "answer": "目前不能判定是否做对：文件没有测试结果。",
            "steps": [], "cisco_commands": [], "huawei_commands": [],
            "verification": "", "corrections": [],
            "guidance_type": "direct_answer",
        }

    monkeypatch.setattr(lab, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(lab, "parse_lab_file", lambda _: topology)
    monkeypatch.setattr(pt_export, "get_pt_status", lambda: {"installed": False, "version": None})
    monkeypatch.setattr(lab, "_call_lab_guidance", fake_guidance)
    monkeypatch.setattr(lab, "_safe_save_chat", lambda *_, **__: 42)
    result = asyncio.run(lab.upload_lab_file(
        file=UploadFile(filename="1(4).pkt", file=io.BytesIO(b"test")),
        user_id=1, course_id=1, question="这个实验做得对吗",
        chat_mode="direct", conversation_id=None, force_new=True,
    ))
    assert len(seen["topology_desc"]) > 1200
    assert "【实测拓扑连线】" in result["guidance"]["answer"]
    assert "目前不能判定是否做对" in result["guidance"]["answer"]