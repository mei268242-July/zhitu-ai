"""Deterministic graph invariants shared by extraction and teacher editing.

PREREQUISITE means ``source must be learned before target`` and therefore must
always form a DAG.  These helpers are deliberately independent from Neo4j so
the same validation can run after model extraction, after multi-document
fusion, before persistence, and before a teacher edit is committed.
"""
from __future__ import annotations

from collections.abc import Iterable


def relation_type(edge: dict) -> str:
    return str(edge.get("relType") or edge.get("relation") or "").upper()


def would_create_prerequisite_cycle(
    edges: Iterable[dict], source: str, target: str,
) -> bool:
    """Return True when adding source -> target would close a prerequisite cycle."""
    source, target = str(source), str(target)
    if not source or not target or source == target:
        return True

    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        if relation_type(edge) != "PREREQUISITE":
            continue
        current_source = str(edge.get("source") or "")
        current_target = str(edge.get("target") or "")
        if current_source and current_target:
            adjacency.setdefault(current_source, set()).add(current_target)

    # Adding source -> target is invalid exactly when target can already reach source.
    pending = [target]
    visited = set()
    while pending:
        node_id = pending.pop()
        if node_id == source:
            return True
        if node_id in visited:
            continue
        visited.add(node_id)
        pending.extend(adjacency.get(node_id, ()))
    return False


def break_prerequisite_cycles(relations: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """Keep relations in stable order and remove only edges that would close a cycle.

    This incremental construction yields a DAG for every input, including self
    loops and graphs containing several overlapping cycles.  Non-prerequisite
    relations are never changed.
    """
    kept: list[dict] = []
    removed: list[dict] = []
    prerequisite_kept: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    for original in relations:
        edge = dict(original)
        rel_type = relation_type(edge)
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        key = (source, target, rel_type)
        if key in seen:
            continue
        seen.add(key)

        if rel_type == "PREREQUISITE" and would_create_prerequisite_cycle(
            prerequisite_kept, source, target,
        ):
            removed.append(edge)
            continue
        kept.append(edge)
        if rel_type == "PREREQUISITE":
            prerequisite_kept.append(edge)
    return kept, removed


def filter_new_relations_without_cycles(
    existing_relations: Iterable[dict], new_relations: Iterable[dict],
) -> tuple[list[dict], list[dict]]:
    """Filter newly generated relations against the current persisted draft."""
    accepted: list[dict] = []
    rejected: list[dict] = []
    working = list(existing_relations)
    for relation in new_relations:
        edge = dict(relation)
        if relation_type(edge) == "PREREQUISITE" and would_create_prerequisite_cycle(
            working, str(edge.get("source") or ""), str(edge.get("target") or ""),
        ):
            rejected.append(edge)
            continue
        accepted.append(edge)
        working.append(edge)
    return accepted, rejected
