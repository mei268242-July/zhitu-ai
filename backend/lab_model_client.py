"""DeepSeek text client used only by the experiment guidance route.

The course knowledge Q&A keeps its original qwen_client implementation.
"""
import requests

from config import QWEN_API_KEY as LAB_API_KEY
from config import QWEN_BASE_URL as LAB_BASE_URL
from config import QWEN_MODEL as LAB_MODEL


def call_lab_deepseek(messages: list, timeout: int = 45,
                      temperature: float = 0.3, max_tokens: int = 4096) -> str:
    if not LAB_API_KEY or "xxxx" in LAB_API_KEY.lower():
        raise RuntimeError("LAB_MODEL_CONFIG_ERROR：未配置有效的 DeepSeek API Key。")
    if "api.deepseek.com" not in LAB_BASE_URL:
        raise RuntimeError("LAB_MODEL_CONFIG_ERROR：实验文字指导必须配置 DeepSeek API 地址。")

    response = requests.post(
        LAB_BASE_URL,
        json={
            "model": LAB_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "thinking": {"type": "disabled"},
            "stream": False,
        },
        headers={
            "Authorization": f"Bearer {LAB_API_KEY}",
            "Content-Type": "application/json",
        },
        timeout=(3.05, max(10, timeout)),
    )
    if response.status_code == 401:
        raise RuntimeError("LAB_MODEL_AUTH_ERROR：DeepSeek 拒绝了当前 API Key（401）。")
    response.raise_for_status()
    data = response.json()
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("LAB_MODEL_API_ERROR：DeepSeek 响应缺少消息内容。") from exc
    content = message.get("content") or message.get("reasoning_content") or ""
    if not str(content).strip():
        raise RuntimeError("LAB_MODEL_API_ERROR：DeepSeek 返回了空答案。")
    return str(content)