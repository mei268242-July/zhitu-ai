# -*- coding: utf-8 -*-
"""落库 / 回显文本清洗。

背景（2026-09-21 排查）：
.pkt / .pka 解密后，作者写进实验文件的「题目说明」（INSTRUCTIONS > PAGE）
经常是直接从 Word 粘贴的 HTML —— 一个 <html> 里带 <style>、mso-* 属性、
条件注释内嵌 <o:...> XML，实测可达 6 万字符。这段原文被整段拼进
「拓扑分析 → 题目说明」后：
  1. 前端出于安全把标签按纯文本渲染，看起来就是一大坨乱码；
  2. 整段内容还会进模型提示词、并随回答落库，形成长期污染；
  3. `<meta http-equiv=...>`、`xmlns="http://..."` 里的 "http" 会被协议识别
     误判成「本实验涉及 HTTP」，产生协议幻觉。
所以这里提供统一清洗：HTML/XML → 纯文本 + 可选长度上限。
"""

import html
import re

# 命中即认为需要清洗（纯文本走原样返回，避免无谓正则开销与误伤）
_HTML_HINT_RE = re.compile(
    r"<\s*(html|body|head|style|script|title|div|p|span|table|tr|td|meta|link|br|o:|w:|m:|v:|!)",
    re.I,
)

# 整块丢弃：<style>/<script>/<head>/<xml>/<title>
_BLOCK_RE = re.compile(r"(?is)<(script|style|head|xml|title)\b[^>]*>.*?</\1\s*>")
# Office 条件注释块（<!--[if gte mso 9]><xml>…</xml><![endif]-->）
_COND_COMMENT_RE = re.compile(r"(?is)<!--\[if.*?<!\[endif\]\s*-->")
# 普通注释
_COMMENT_RE = re.compile(r"(?s)<!--.*?-->")
# 其余标签（含 <o:p>、<![if !supportLists]>、<![endif]--> 之类）
_TAG_RE = re.compile(r"(?s)<[^>]*>")
# 空白归一
_INLINE_WS_RE = re.compile(r"[ \t\u00a0\u3000]+")
_BLANK_RUN_RE = re.compile(r"\n{3,}")

TRUNCATE_MARK = "\n…（内容过长，已截断）"


def looks_like_html(text) -> bool:
    """粗判是否含 HTML/XML 标记。"""
    if not text:
        return False
    return bool(_HTML_HINT_RE.search(str(text)))


def html_to_text(text, max_len: int = None) -> str:
    """HTML/XML → 纯文本。纯文本原样返回（仅按 max_len 截断）。

    - 丢掉 <style>/<script>/<head>/<xml> 与注释、条件注释；
    - 其余标签替换为空格，避免 "<b>甲</b>乙" 粘成 "甲乙"；
    - 反转义实体（&nbsp; &sup2; &#45; …）；
    - 折叠连续空白与空行；
    - max_len 为纯文本长度上限，超出追加「已截断」标记。
    """
    if not text:
        return ""
    s = str(text)
    if not looks_like_html(s):
        return s[:max_len].rstrip() + TRUNCATE_MARK if max_len and len(s) > max_len else s

    s = _BLOCK_RE.sub(" ", s)
    s = _COND_COMMENT_RE.sub(" ", s)
    s = _COMMENT_RE.sub(" ", s)
    s = _TAG_RE.sub(" ", s)
    s = html.unescape(s)
    s = _INLINE_WS_RE.sub(" ", s)
    s = "\n".join(line.strip() for line in s.splitlines())
    s = _BLANK_RUN_RE.sub("\n\n", s).strip()

    if max_len and len(s) > max_len:
        s = s[:max_len].rstrip() + TRUNCATE_MARK
    return s


def clean_db_text(text, max_len: int = None) -> str:
    """落库 / 回显文本的兜底清洗（对历史旧记录同样生效）。"""
    return html_to_text(text, max_len=max_len)
