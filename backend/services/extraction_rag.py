"""面向知识抽取的只读本地 RAG：Markdown 知识库 BM25 检索。"""
from __future__ import annotations

import os
import re
import threading
from collections import Counter
from math import log
from pathlib import Path

import jieba


class ExtractionKnowledgeBase:
    def __init__(self, root: str | None = None):
        default_root = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"
        self.root = Path(root or os.getenv("EXTRACTION_KB_DIR") or default_root)
        self._lock = threading.Lock()
        self._signature = None
        self._passages: list[dict] = []
        self._df: Counter = Counter()
        self._avgdl = 1.0

    @staticmethod
    def _tokens(text: str) -> list[str]:
        normalized = (text or "").lower()
        words = [w.strip() for w in jieba.lcut(normalized)]
        tokens = [w for w in words if len(w) > 1 and not w.isspace()]
        # 连续中文查询常被分成一个长词，加入二元词片提高教材术语召回率。
        for sequence in re.findall(r"[\u4e00-\u9fff]{2,}", normalized):
            tokens.extend(sequence[i:i + 2] for i in range(len(sequence) - 1))
        tokens.extend(re.findall(r"[a-z][a-z0-9+./-]{1,}", normalized))
        return tokens

    def _current_signature(self):
        if not self.root.exists():
            return ()
        return tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(self.root.glob("*.md")))

    def _ensure_index(self):
        signature = self._current_signature()
        if signature == self._signature:
            return
        with self._lock:
            if signature == self._signature:
                return
            passages = []
            for path in sorted(self.root.glob("*.md")):
                text = path.read_text(encoding="utf-8", errors="ignore")
                heading = path.stem
                for part in re.split(r"\n\s*\n|(?<=[。！？])", text):
                    part = re.sub(r"\s+", " ", part).strip()
                    if part.startswith("#"):
                        heading = part.lstrip("# ") or heading
                    if 12 <= len(part) <= 900:
                        tokens = self._tokens(f"{heading} {part}")
                        passages.append({"source": path.name, "heading": heading, "text": part, "tokens": tokens})
            df = Counter()
            for passage in passages:
                df.update(set(passage["tokens"]))
            self._passages = passages
            self._df = df
            self._avgdl = sum(len(p["tokens"]) for p in passages) / max(len(passages), 1)
            self._signature = signature

    def retrieve(self, query: str, top_k: int = 5, max_chars: int = 2400) -> list[dict]:
        self._ensure_index()
        q = set(self._tokens(query))
        n = len(self._passages)
        if not q or not n:
            return []
        scored = []
        for passage in self._passages:
            tf = Counter(passage["tokens"])
            dl = max(len(passage["tokens"]), 1)
            score = 0.0
            for term in q:
                freq = tf.get(term, 0)
                if not freq:
                    continue
                idf = log((n - self._df.get(term, 0) + 0.5) / (self._df.get(term, 0) + 0.5) + 1)
                score += idf * freq * 2.5 / (freq + 1.5 * (0.25 + 0.75 * dl / self._avgdl))
            if score:
                scored.append((score, passage))
        results, used = [], 0
        for score, passage in sorted(scored, key=lambda item: item[0], reverse=True)[:top_k * 2]:
            if used + len(passage["text"]) > max_chars and results:
                continue
            results.append({**passage, "score": round(score, 4)})
            used += len(passage["text"])
            if len(results) >= top_k:
                break
        return results


_KB = ExtractionKnowledgeBase()


def retrieve_extraction_context(query: str, top_k: int = 5, max_chars: int = 2400) -> tuple[str, list[dict]]:
    hits = _KB.retrieve(query, top_k=top_k, max_chars=max_chars)
    context = "\n".join(f"[{hit['source']}｜{hit['heading']}] {hit['text']}" for hit in hits)
    return context, hits
