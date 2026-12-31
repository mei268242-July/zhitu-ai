"""赛题核心关系审计与修复服务。"""
from __future__ import annotations

import os
from pathlib import Path

from mysql_client import get_document_records
from neo4j_client import get_full_graph, replace_course_relations
from services.document_parser import parse_document
from services.graph_validation import break_prerequisite_cycles
from services.relation_validation import (
    LEGACY_TO_COMPETITION_TYPE,
    govern_competition_relations,
    infer_explicit_semantic_relations,
    normalize_relation_type,
    relation_balance_report,
)


def _load_course_text(course_id: int) -> tuple[str, list[dict], list[str]]:
    documents, parts, warnings = get_document_records(course_id), [], []
    used = []
    for record in documents:
        stored_path = str(record.get("file_path") or "")
        path = Path(stored_path)
        if stored_path and not path.is_absolute():
            candidates = [Path.cwd() / path, Path(__file__).resolve().parents[1] / path]
            path = next((candidate for candidate in candidates if candidate.is_file()), path)
        if not stored_path or not path.is_file():
            warnings.append(f"课程资料不存在，已跳过：{record.get('filename') or path}")
            continue
        try:
            parsed = parse_document(str(path), record.get("file_type"))
        except Exception as exc:
            warnings.append(f"课程资料解析失败：{record.get('filename')}（{type(exc).__name__}）")
            continue
        parts.append(parsed["text"])
        used.append({
            "id": record.get("id"), "filename": record.get("filename"),
            "characters": parsed.get("characters", len(parsed["text"])),
            "parser": parsed.get("parser"),
        })
        warnings.extend(parsed.get("warnings") or [])
    return "\n\n".join(parts), used, warnings


def _edge_key(relation: dict) -> tuple[str, str, str]:
    raw = normalize_relation_type(relation.get("relType") or relation.get("relation"))
    rel_type = LEGACY_TO_COMPETITION_TYPE.get(raw, raw)
    source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
    if rel_type == "RELATED_TO" and source > target:
        source, target = target, source
    return source, target, rel_type


def audit_and_repair_course_relations(course_id: int, *, apply: bool = False) -> dict:
    """补全显式核心语义边、治理重复冲突，并可选择写回教师草稿。"""
    graph = get_full_graph(course_id)
    nodes = [
        {**node, "name": node.get("name") or node.get("label"), "id": str(node.get("id"))}
        for node in graph.get("nodes", [])
    ]
    existing = [
        {**edge, "relType": edge.get("relType") or edge.get("relation")}
        for edge in graph.get("edges", [])
    ]
    document_text, documents, warnings = _load_course_text(course_id)
    inferred, inference_warnings = infer_explicit_semantic_relations(nodes, [], document_text)
    governed, governance, governance_warnings = govern_competition_relations(
        nodes, [*existing, *inferred],
    )
    governed, cycle_edges = break_prerequisite_cycles(governed)

    node_names = {str(node["id"]): str(node.get("name") or node["id"]) for node in nodes}
    old_by_key = {_edge_key(edge): edge for edge in existing}
    new_by_key = {_edge_key(edge): edge for edge in governed}
    added_keys = sorted(new_by_key.keys() - old_by_key.keys())
    removed_keys = sorted(old_by_key.keys() - new_by_key.keys())
    added = [{"source": s, "source_name": node_names.get(s, s),
              "target": t, "target_name": node_names.get(t, t), "relation": r,
              "evidence": str(new_by_key[(s, t, r)].get("evidence") or "")[:240]}
             for s, t, r in added_keys]
    removed = [{"source": s, "source_name": node_names.get(s, s),
                "target": t, "target_name": node_names.get(t, t), "relation": r,
                "reason": "duplicate_conflict_or_outside_competition_scope"}
               for s, t, r in removed_keys]
    before = relation_balance_report(nodes, existing, document_text)
    after = relation_balance_report(nodes, governed, document_text)
    persistence = None
    if apply and nodes:
        persistence = replace_course_relations(course_id, governed)
    return {
        "course_id": course_id,
        "applied": bool(apply and nodes),
        "documents": documents,
        "document_characters": len(document_text),
        "before": before,
        "after": after,
        "inferred_candidate_count": len(inferred),
        "added_count": len(added),
        "removed_count": len(removed),
        "added": added,
        "removed": removed,
        "cycle_edges_removed": [
            {"source": edge.get("source"), "target": edge.get("target"),
             "relation": "PREREQUISITE"}
            for edge in cycle_edges
        ],
        "governance": governance,
        "persistence": persistence,
        "warnings": list(dict.fromkeys([*warnings, *inference_warnings, *governance_warnings])),
    }
