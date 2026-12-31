"""Cleaned few-shot examples and terminology for relation extraction.

Examples are retrieved per document chunk/candidate context.  Whole-document
retrieval was intentionally avoided because it returned unrelated examples for
long course material and could make relation classification less accurate.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re


DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EXAMPLES_FILE = DATA_DIR / "relation_examples.txt"
TERMS_FILE = DATA_DIR / "network_terms.txt"


def _normalize(value: str) -> str:
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff+]", "", (value or "").lower())


def _tokens(value: str) -> set[str]:
    normalized = _normalize(value)
    tokens = {normalized[index:index + 2] for index in range(max(0, len(normalized) - 1))}
    tokens.update(re.findall(r"[a-zA-Z][a-zA-Z0-9/+.-]*", value.lower()))
    return {token for token in tokens if token}


@lru_cache(maxsize=1)
def load_term_aliases() -> dict[str, set[str]]:
    aliases: dict[str, set[str]] = {}
    if not TERMS_FILE.is_file():
        return aliases
    for raw_line in TERMS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        canonical, raw_aliases = [part.strip() for part in line.split("|", 1)]
        values = {canonical, *(item.strip() for item in raw_aliases.split(",") if item.strip())}
        normalized_values = {_normalize(item) for item in values if _normalize(item)}
        for value in normalized_values:
            aliases[value] = normalized_values
    return aliases


def aliases_for(name: str) -> set[str]:
    normalized = _normalize(name)
    return load_term_aliases().get(normalized, {normalized}) if normalized else set()


@lru_cache(maxsize=1)
def load_examples() -> tuple[dict, ...]:
    if not EXAMPLES_FILE.is_file():
        return ()
    content = EXAMPLES_FILE.read_text(encoding="utf-8")
    matches = list(re.finditer(r"(?m)^###\s+((?:范例|反例)\d+)[：:]\s*(.+)$", content))
    examples = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        block = content[match.start():end].strip()
        examples.append({
            "id": match.group(1),
            "title": match.group(2).strip(),
            "negative": match.group(1).startswith("反例"),
            "block": block,
            "tokens": _tokens(block),
        })
    return tuple(examples)


def retrieve_examples(context: str, top_k: int = 5) -> list[str]:
    """Return relevant positives plus at least one relevant negative example."""
    query_tokens = _tokens(context)
    normalized_context = _normalize(context)
    scored = []
    for example in load_examples():
        overlap = len(query_tokens & example["tokens"])
        keyword_bonus = sum(
            3 for alias in load_term_aliases()
            if len(alias) >= 2 and alias in normalized_context and alias in _normalize(example["block"])
        )
        score = overlap + keyword_bonus
        if score > 0:
            scored.append((score, example))
    scored.sort(key=lambda item: (-item[0], item[1]["id"]))

    positives = [example for _, example in scored if not example["negative"]]
    negatives = [example for _, example in scored if example["negative"]]
    selected = positives[:max(1, top_k - 1)]
    if negatives:
        selected.append(negatives[0])
    elif len(positives) > len(selected):
        selected.append(positives[len(selected)])
    return [example["block"] for example in selected[:top_k]]


def format_examples_for_prompt(context: str, top_k: int = 5) -> str:
    examples = retrieve_examples(context, top_k)
    if not examples:
        return "（没有足够相近的范例；只能依据原文明确证据抽取，不得猜测。）"
    return "\n\n".join(examples)
