"""Select earlier Q&A only when the new question names a concrete old topic.

Selected snippets are facts for retrieval, never live conversation or guidance state.
"""
import re

_IGNORED = (
    "之前", "以前", "上次", "刚才", "前面", "讲过", "聊过", "提过", "那个",
    "关于", "请", "帮我", "一下", "推荐", "下一步", "做什么", "学什么",
    "是什么", "有什么", "怎么样", "怎么", "如何", "讲讲", "说说", "解释",
    "详细", "深入", "继续", "能不能", "可以", "知识点", "问题", "内容",
    "别的角度", "其他方向", "新的", "不同的", "我们", "你们", "我要",
)
_STOP_ENGLISH = {"what", "why", "how", "about", "please", "next", "learn", "the", "and"}


def _terms(question: str) -> list[str]:
    text = (question or "").lower()
    latin = [word for word in re.findall(r"[a-z][a-z0-9+._/-]*", text)
             if len(word) >= 2 and word not in _STOP_ENGLISH]
    for phrase in _IGNORED:
        text = text.replace(phrase, " ")
    chinese = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    terms = latin + chinese
    return list(dict.fromkeys(terms))


def select_relevant_chat_memory(question: str, rows: list[dict], limit: int = 3) -> str:
    """Search up to 50 earlier course Q&As without continuing their teaching thread."""
    terms = _terms(question)
    if not terms:
        return ""
    matches = []
    for index, row in enumerate((rows or [])[:50]):
        previous_question = str(row.get("question") or "").lower()
        previous_answer = str(row.get("answer") or "").lower()
        score = 0
        for term in terms:
            if term in previous_question:
                score += 3
            elif term in previous_answer:
                score += 1
        if score:
            matches.append((score, -index, row))
    matches.sort(reverse=True)
    snippets = []
    for _, _, row in matches[:limit]:
        previous_question = str(row.get("question") or "").strip()[:160]
        previous_answer = str(row.get("answer") or "").strip()[:350]
        if previous_question:
            snippets.append(f"旧问题：{previous_question}\n旧回答摘要：{previous_answer}")
    return "\n\n".join(snippets)