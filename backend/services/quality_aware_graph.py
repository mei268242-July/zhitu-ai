"""Lightweight quality-aware entity alignment and relation consensus scoring.

The implementation borrows the *ideas* of quality-aware multi-view alignment and
knowledge-graph-guided consensus, but deliberately avoids trainable models and
additional LLM calls so document extraction can still satisfy the 60-second budget.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

import jieba


AUTO_MERGE_THRESHOLD = 0.86
REVIEW_THRESHOLD = 0.72
RELATION_ACCEPT_THRESHOLD = 0.62
RELATION_CONSENSUS_THRESHOLD = 0.78


def normalize_name(value: str) -> str:
    # ADSL2 与 ADSL2+ 是不同标准，实体对齐键必须保留“+”。
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff+]", "", (value or "").lower())


def _standard_abbreviations(value: str) -> set[str]:
    """Return identity-bearing standard abbreviations from an entity label.

    Acronyms such as FDM/TDM and versioned names such as ADSL2/ADSL2+ are not
    interchangeable merely because their descriptions occur in the same source
    paragraph.  Mixed-case product words are deliberately excluded unless they
    are short or contain a version marker, which keeps this guard conservative.
    """
    result = set()
    for token in re.findall(r"[A-Za-z][A-Za-z0-9+/-]{1,15}", value or ""):
        if token.isupper() or len(token) <= 5 or any(char.isdigit() or char == "+" for char in token):
            result.add(token.upper())
    return result


def _standard_family_version(value: str) -> tuple[str, str] | None:
    """Split a compact standard name into its family and version suffix."""
    compact = normalize_name(value)
    match = re.fullmatch(r"([a-z]{2,})(\d*(?:\.\d+)*\+?)", compact)
    if not match:
        return None
    return match.group(1), match.group(2)


def _identity_conflict(left: str, right: str) -> bool:
    """Whether two similar labels are explicitly different entity identities."""
    left_normalized, right_normalized = normalize_name(left), normalize_name(right)
    if not left_normalized or not right_normalized or left_normalized == right_normalized:
        return False

    # Version suffixes are semantic: ADSL, ADSL2 and ADSL2+ are distinct standards.
    left_version = _standard_family_version(left)
    right_version = _standard_family_version(right)
    if (
        left_version and right_version
        and left_version[0] == right_version[0]
        and left_version[1] != right_version[1]
    ):
        return True

    # Negation/direction markers distinguish sibling or opposite concepts.
    # In particular, “导向传输媒体” must never absorb “非导向传输媒体”.
    for marker in ("非", "无", "有", "异", "同"):
        if left_normalized == marker + right_normalized or right_normalized == marker + left_normalized:
            return True

    # Different explicit standard acronyms identify different technologies even
    # when a shared paragraph gives them nearly identical descriptions.
    left_abbreviations = _standard_abbreviations(left)
    right_abbreviations = _standard_abbreviations(right)
    if left_abbreviations and right_abbreviations and left_abbreviations.isdisjoint(right_abbreviations):
        return True
    return False


def _tokens(value: str) -> set[str]:
    text = (value or "").lower()
    result = {
        token.strip() for token in jieba.lcut(text)
        if len(token.strip()) > 1
    }
    result.update(re.findall(r"[a-z][a-z0-9+./-]{1,}", text))
    for sequence in re.findall(r"[\u4e00-\u9fff]{3,}", text):
        result.update(sequence[index:index + 2] for index in range(len(sequence) - 1))
    return result


def _jaccard(left: set[str], right: set[str], neutral: float = 0.0) -> float:
    if not left or not right:
        return neutral
    return len(left & right) / max(len(left | right), 1)


def _name_similarity(left: str, right: str) -> float:
    a, b = normalize_name(left), normalize_name(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    sequence = SequenceMatcher(None, a, b).ratio()
    token_score = _jaccard(_tokens(left), _tokens(right))
    containment = min(len(a), len(b)) / max(len(a), len(b)) if a in b or b in a else 0.0
    return max(sequence, token_score, containment * 0.92)


def _text_similarity(left: str, right: str) -> float:
    left_tokens, right_tokens = _tokens(left), _tokens(right)
    token_score = _jaccard(left_tokens, right_tokens)
    if not left or not right:
        return 0.5
    sequence = SequenceMatcher(None, left[:240], right[:240]).ratio()
    return min(1.0, 0.75 * token_score + 0.25 * sequence)


def _type_compatibility(left: dict, right: dict) -> float:
    left_type, right_type = str(left.get("type") or ""), str(right.get("type") or "")
    if not left_type or not right_type:
        return 0.65
    if left_type == right_type:
        return 1.0
    broad = {"概念", "定义", "方法", "模型"}
    return 0.55 if left_type in broad and right_type in broad else 0.1


def _evidence_reliability(node: dict) -> float:
    if node.get("source_verified") is not True:
        return 0.35
    method = str(node.get("evidence_method") or "")
    if method in {"document_structure", "model_exact_quote", "curated_exact_source", "term_matched_source"}:
        return 1.0
    if "ocr" in method.lower():
        return 0.62
    return 0.82


def _source_consistency(left: dict, right: dict) -> float:
    left_rag = set(left.get("rag_sources") or [])
    right_rag = set(right.get("rag_sources") or [])
    if left_rag and right_rag:
        return 1.0 if left_rag & right_rag else 0.15
    left_doc = str(left.get("source_document") or "")
    right_doc = str(right.get("source_document") or "")
    if left_doc and right_doc:
        return 0.9 if left_doc == right_doc else 0.45
    return 0.55


def score_entity_pair(node: dict, candidate: dict) -> dict[str, float]:
    identity_conflict = _identity_conflict(
        str(node.get("name") or ""), str(candidate.get("name") or ""),
    )
    name = _name_similarity(str(node.get("name") or ""), str(candidate.get("name") or ""))
    description = _text_similarity(
        " ".join(str(node.get(key) or "") for key in ("description", "definition", "source_text")),
        " ".join(str(candidate.get(key) or "") for key in ("description", "definition", "source_text")),
    )
    node_level, candidate_level = node.get("structure_level"), candidate.get("structure_level")
    if isinstance(node_level, int) and isinstance(candidate_level, int):
        structure = max(0.0, 1.0 - abs(node_level - candidate_level) * 0.35)
    else:
        structure = 0.6
    dimensions = {
        "name": name,
        "description": description,
        "type": _type_compatibility(node, candidate),
        "evidence": (_evidence_reliability(node) + _evidence_reliability(candidate)) / 2,
        "source": _source_consistency(node, candidate),
        "structure": structure,
    }
    low_quality = _evidence_reliability(node) < 0.65
    weights = (
        {"name": 0.42, "description": 0.23, "type": 0.10, "evidence": 0.08, "source": 0.12, "structure": 0.05}
        if low_quality else
        {"name": 0.52, "description": 0.20, "type": 0.10, "evidence": 0.06, "source": 0.07, "structure": 0.05}
    )
    dimensions["identity_conflict"] = float(identity_conflict)
    dimensions["score"] = (
        0.0 if identity_conflict
        else sum(dimensions[key] * weight for key, weight in weights.items())
    )
    return {key: round(value, 4) for key, value in dimensions.items()}


def _merge_node_fields(base: dict, incoming: dict) -> dict:
    merged = dict(base)
    merged.setdefault("id", incoming.get("id"))
    merged.setdefault("name", incoming.get("name"))
    list_fields = {"examples", "resources", "source_documents", "rag_sources"}
    fields = (
        "name", "type", "description", "definition", "examples", "resources",
        "source_text", "source_document", "source_documents", "source_verified",
        "evidence_method", "hierarchy_anchor", "source_unit_index", "structure_level",
        "structure_parent_name", "structure_parent_relation", "raw_name",
        "rag_sources", "topic_scope", "topic_scope_evidence",
        "alignment_status", "alignment_confidence",
        "alignment_candidate_id", "alignment_candidate_name",
    )
    incoming_is_structure = incoming.get("evidence_method") == "document_structure"
    structural_provenance_fields = {
        "source_text", "source_verified", "evidence_method", "hierarchy_anchor",
        "source_unit_index", "structure_level", "structure_parent_name",
        "structure_parent_relation", "raw_name",
    }
    for field in fields:
        value = incoming.get(field)
        if value in (None, "", [], False):
            continue
        if field in list_fields:
            old = merged.get(field) if isinstance(merged.get(field), list) else []
            new = value if isinstance(value, list) else [value]
            merged[field] = list(dict.fromkeys([*old, *new]))
        elif field == "name":
            # Stable ID follows the old graph; display terminology follows the
            # current, source-grounded document extraction.
            merged[field] = value
        elif field == "source_verified":
            merged[field] = bool(merged.get(field) or value)
        elif incoming_is_structure and field in structural_provenance_fields:
            # 本轮文档标题和章节位置优先于旧图谱中更长但可能来自习题的证据。
            merged[field] = value
        elif field.startswith("alignment_"):
            merged[field] = value
        elif not merged.get(field) or len(str(value)) > len(str(merged.get(field))):
            merged[field] = value
    return merged


def align_entities(course_id: int, nodes: list[dict], existing_nodes: list[dict]) -> tuple[list[dict], dict[str, str], dict]:
    """Align extracted entities against existing and in-batch entities.

    Exact/high-confidence matches are merged. Ambiguous candidates stay separate and
    carry review metadata, which prevents destructive false-positive merging.
    """
    alias_to_id: dict[str, str] = {}
    for existing in existing_nodes:
        node_id = str(existing.get("id") or "")
        if node_id:
            alias_to_id[node_id] = node_id
            alias_to_id[str(existing.get("name") or "")] = node_id

    merged: dict[str, dict] = {}
    exact_index = {
        normalize_name(node.get("name", "")): node
        for node in existing_nodes if normalize_name(node.get("name", ""))
    }
    # 同义词别名索引：规范化别名 → 已有节点（来自 data/network_terms.txt 术语表）。
    # 使「TCP」↔「传输控制协议」这类语义等价但字符完全不同的节点能够合并，
    # 而不是各自独立成点导致图谱虚胖。
    from services.relation_examples import aliases_for
    alias_index: dict[str, dict] = {}
    for existing in existing_nodes:
        if not str(existing.get("id") or ""):
            continue
        for alias in aliases_for(str(existing.get("name") or "")):
            alias_index.setdefault(alias, existing)
    review_candidates: list[dict] = []
    auto_merged = exact_merged = 0

    for raw in nodes:
        node = dict(raw)
        old_id = str(node.get("id") or "")
        name = str(node.get("name") or "").strip()
        normalized = normalize_name(name)
        if not normalized:
            continue

        candidate = exact_index.get(normalized)
        alias_candidate = alias_index.get(normalized) if candidate is None else None
        alignment: dict[str, Any] | None = None
        if candidate:
            alignment = {"candidate": candidate, "score": 1.0, "dimensions": {"score": 1.0}, "exact": True}
        elif alias_candidate is not None and str(alias_candidate.get("id") or "") != old_id:
            alignment = {"candidate": alias_candidate, "score": 1.0, "dimensions": {"name": 1.0}, "exact": False, "alias": True}
        else:
            pool = [*existing_nodes, *merged.values()]
            shortlist = sorted(
                ((score_entity_pair(node, item), item) for item in pool if item.get("id")),
                key=lambda pair: pair[0]["name"], reverse=True,
            )[:5]
            if shortlist:
                dimensions, best = max(shortlist, key=lambda pair: pair[0]["score"])
                alignment = {"candidate": best, "score": dimensions["score"], "dimensions": dimensions, "exact": False}

        stable_id = ""
        if alignment:
            candidate = alignment["candidate"]
            score = float(alignment["score"])
            short_name = min(len(normalized), len(normalize_name(candidate.get("name", "")))) <= 2
            threshold = 0.93 if short_name else AUTO_MERGE_THRESHOLD
            if alignment["exact"] or score >= threshold:
                stable_id = str(candidate["id"])
                exact_merged += int(alignment["exact"])
                auto_merged += int(not alignment["exact"] and not alignment.get("alias"))
                node.update({
                    "alignment_status": (
                        "alias_merged" if alignment.get("alias")
                        else "exact_merged" if alignment["exact"] else "auto_merged"
                    ),
                    "alignment_confidence": round(score, 4),
                    "alignment_candidate_id": stable_id,
                    "alignment_candidate_name": candidate.get("name", ""),
                })
            elif score >= REVIEW_THRESHOLD or (
                alignment["dimensions"].get("name", 0) >= REVIEW_THRESHOLD and score >= 0.60
            ):
                node.update({
                    "alignment_status": "needs_review",
                    "alignment_confidence": round(score, 4),
                    "alignment_candidate_id": str(candidate.get("id") or ""),
                    "alignment_candidate_name": candidate.get("name", ""),
                })
                review_candidates.append({
                    "node_name": name,
                    "candidate_id": candidate.get("id"),
                    "candidate_name": candidate.get("name"),
                    "score": round(score, 4),
                    "dimensions": alignment["dimensions"],
                })

        if not stable_id:
            digest = hashlib.sha1(f"{course_id}:{normalized}".encode("utf-8")).hexdigest()[:16]
            stable_id = f"kg_{digest}"
            node.setdefault("alignment_status", "needs_review" if node.get("alignment_candidate_id") else "unique")
            node.setdefault("alignment_confidence", 1.0 if node["alignment_status"] == "unique" else 0.0)

        alias_to_id[old_id] = stable_id
        alias_to_id[name] = stable_id
        node["id"] = stable_id
        base = merged.get(stable_id)
        if base is None and alignment and str(alignment["candidate"].get("id")) == stable_id:
            base = alignment["candidate"]
        merged[stable_id] = _merge_node_fields(base or {"id": stable_id, "name": name}, node)
        exact_index[normalized] = merged[stable_id]
        # 把本批已合并节点也登记进别名索引，使同一批内的同义词（如同时抽到
        # 「TCP」和「传输控制协议」）也能合并，而不是只做跨文档合并。
        for alias in aliases_for(name):
            alias_index.setdefault(alias, merged[stable_id])

    return list(merged.values()), alias_to_id, {
        "exact_merged_nodes": exact_merged,
        "quality_auto_merged_nodes": auto_merged,
        "alignment_review_count": len(review_candidates),
        "alignment_review_candidates": review_candidates[:20],
        "alignment_thresholds": {"auto_merge": AUTO_MERGE_THRESHOLD, "needs_review": REVIEW_THRESHOLD},
    }


def _schema_compatibility(relation: dict, source: dict, target: dict) -> float:
    rel_type = str(relation.get("relType") or relation.get("relation") or "")
    source_level, target_level = source.get("structure_level"), target.get("structure_level")
    if rel_type in {"SUB_CONCEPT", "CONTAINS"}:
        if isinstance(source_level, int) and isinstance(target_level, int):
            return 1.0 if source_level < target_level else 0.55 if source_level == target_level else 0.1
        return 0.92 if source.get("hierarchy_anchor") else 0.76
    if rel_type == "PREREQUISITE":
        return 1.0 if relation.get("evidence_verified") else 0.2
    if rel_type == "CONTRASTS_WITH":
        return 0.95 if _type_compatibility(source, target) >= 0.5 else 0.65
    return 0.85


def score_relation_consensus(nodes: list[dict], relations: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """Score relations from evidence, schema, RAG and graph continuity views."""
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id")}
    degree = Counter()
    for relation in relations:
        degree[str(relation.get("source") or "")] += 1
        degree[str(relation.get("target") or "")] += 1

    accepted, rejected = [], []
    dimension_totals = Counter()
    status_counts = Counter()
    for raw in relations:
        relation = dict(raw)
        source = node_by_id.get(str(relation.get("source") or ""))
        target = node_by_id.get(str(relation.get("target") or ""))
        if not source or not target:
            relation["rejection_reason"] = "共识评分时关系端点不存在"
            rejected.append(relation)
            continue

        status = str(relation.get("review_status") or "")
        structural = status in {"structural_inference", "structured_verified"}
        curated = status == "curated_verified"
        evidence_score = 1.0 if relation.get("evidence_verified") else 0.88 if structural else 0.2
        schema_score = _schema_compatibility(relation, source, target)
        source_rag, target_rag = set(source.get("rag_sources") or []), set(target.get("rag_sources") or [])
        if source_rag and target_rag:
            rag_score = 0.95 if source_rag & target_rag else 0.2
        else:
            rag_score = 0.55
        continuity = min(1.0, (degree[str(source.get("id"))] + degree[str(target.get("id"))]) / 4)
        score = 0.42 * evidence_score + 0.25 * schema_score + 0.18 * rag_score + 0.15 * continuity

        sources = []
        if relation.get("evidence_verified"):
            sources.append("document")
        if structural:
            sources.append("document_structure")
        elif curated:
            sources.append("curated_rule")
        else:
            sources.append("llm_extraction")
        if rag_score >= 0.9:
            sources.append("knowledge_base_rag")
        sources = list(dict.fromkeys(sources))

        relation.update({
            "confidence": round(max(float(relation.get("confidence") or 0), score), 4),
            "validation_sources": sources,
            "evidence_score": round(evidence_score, 4),
            "schema_score": round(schema_score, 4),
            "rag_consistency": round(rag_score, 4),
            "graph_consistency": round(continuity, 4),
            "consensus_score": round(score, 4),
        })
        for key, value in {
            "evidence": evidence_score, "schema": schema_score,
            "rag": rag_score, "graph": continuity,
        }.items():
            dimension_totals[key] += value

        if score < RELATION_ACCEPT_THRESHOLD and not curated and not structural:
            relation["review_status"] = "rejected_by_consensus"
            relation["rejection_reason"] = f"多维关系得分 {score:.2f} 低于 {RELATION_ACCEPT_THRESHOLD:.2f}"
            rejected.append(relation)
            status_counts["rejected"] += 1
            continue
        if curated:
            relation["review_status"] = "curated_verified"
        elif structural:
            # Structural hierarchy is a separate, explicitly auditable evidence
            # class. Do not relabel it as an unverified semantic relation merely
            # because it has no verbatim sentence naming both endpoints.
            relation["review_status"] = "structural_inference"
        elif len(sources) >= 2 and score >= RELATION_CONSENSUS_THRESHOLD:
            relation["review_status"] = "consensus_verified"
            relation["confidence"] = max(relation["confidence"], 0.9 if len(sources) == 2 else 0.94)
        elif score < RELATION_CONSENSUS_THRESHOLD:
            relation["review_status"] = "needs_review"
        status_counts[relation["review_status"]] += 1
        accepted.append(relation)

    total = max(len(relations), 1)
    return accepted, rejected, {
        "accepted": len(accepted),
        "rejected": len(rejected),
        "status_counts": dict(status_counts),
        "average_dimensions": {key: round(value / total, 4) for key, value in dimension_totals.items()},
        "thresholds": {"accept": RELATION_ACCEPT_THRESHOLD, "consensus": RELATION_CONSENSUS_THRESHOLD},
    }
