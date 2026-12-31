"""Regression tests for the lab-only DeepSeek request path."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import qwen_client
import lab_model_client


class _FakeResponse:
    status_code = 200
    encoding = "utf-8"

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "OK"}}]}

    def iter_content(self, chunk_size=8192):
        yield b'{"choices":[{"message":{"content":"OK"}}]}'

    def close(self):
        pass


def test_lab_deepseek_disables_thinking_and_honors_timeout(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _FakeResponse()

    monkeypatch.setattr(lab_model_client.requests, "post", fake_post)
    monkeypatch.setattr(lab_model_client, "LAB_API_KEY", "test-key")
    monkeypatch.setattr(lab_model_client, "LAB_BASE_URL", "https://api.deepseek.com/chat/completions")
    monkeypatch.setattr(lab_model_client, "LAB_MODEL", "deepseek-v4-pro")

    result = lab_model_client.call_lab_deepseek(
        [{"role": "user", "content": "实验问题"}],
        timeout=45,
    )

    assert result == "OK"
    url, kwargs = calls[0]
    assert url == "https://api.deepseek.com/chat/completions"
    assert kwargs["json"]["model"] == "deepseek-v4-pro"
    assert kwargs["json"]["thinking"] == {"type": "disabled"}
    assert kwargs["timeout"][1] == 45

def test_smart_qa_uses_configured_deepseek(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _FakeResponse()

    monkeypatch.setattr(qwen_client.requests, "post", fake_post)
    monkeypatch.setattr(qwen_client, "QWEN_API_KEY", "deepseek-test-key")
    monkeypatch.setattr(qwen_client, "QWEN_BASE_URL", "https://api.deepseek.com/chat/completions")
    monkeypatch.setattr(qwen_client, "QWEN_MODEL", "deepseek-v4-pro")
    monkeypatch.setattr(qwen_client, "DASHSCOPE_API_KEY", "dashscope-test-key")

    result = qwen_client._call_qwen(
        [{"role": "user", "content": "智能问答"}],
        timeout=12,
        use_configured_model=True,
    )

    assert result == "OK"
    assert calls[0][0] == "https://api.deepseek.com/chat/completions"
    assert calls[0][1]["json"]["model"] == "deepseek-v4-pro"
    assert calls[0][1]["json"]["thinking"] == {"type": "disabled"}


def test_default_path_keeps_short_timeout(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _FakeResponse()

    monkeypatch.setattr(qwen_client.requests, "post", fake_post)
    monkeypatch.setattr(qwen_client, "QWEN_API_KEY", "test-key")
    monkeypatch.setattr(qwen_client, "DASHSCOPE_API_KEY", "dashscope-test-key")

    assert qwen_client._call_qwen([{"role": "user", "content": "普通问题"}], timeout=45) == "OK"
    assert calls[0][0].startswith("https://dashscope.aliyuncs.com/")
    assert calls[0][1]["timeout"][1] == 15
