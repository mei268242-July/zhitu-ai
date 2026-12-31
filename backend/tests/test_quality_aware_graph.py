from services.quality_aware_graph import (
    align_entities,
    score_entity_pair,
    score_relation_consensus,
)


def test_exact_entity_alignment_reuses_existing_id():
    existing = [{
        "id": "old-1", "name": "奈奎斯特定理", "type": "定理",
        "description": "理想低通信道的码元速率上限",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    incoming = [{
        "id": "k1", "name": "奈奎斯特 定理", "type": "定理",
        "description": "奈氏准则给出码元传输速率限制",
        "source_verified": True, "evidence_method": "term_matched_source",
    }]

    nodes, aliases, report = align_entities(2, incoming, existing)

    assert len(nodes) == 1
    assert nodes[0]["id"] == "old-1"
    assert aliases["k1"] == "old-1"
    assert report["exact_merged_nodes"] == 1


def test_quality_alignment_marks_ambiguous_match_for_review_instead_of_merging():
    existing = [{
        "id": "old-1", "name": "数据报服务", "type": "概念",
        "description": "分组独立选择路由，尽最大努力交付",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    incoming = [{
        "id": "k1", "name": "数据报", "type": "概念",
        "description": "发送分组前不需要建立连接，每个分组独立选择路由",
        "source_verified": False, "evidence_method": "ocr",
    }]

    nodes, aliases, report = align_entities(2, incoming, existing)

    assert aliases["k1"] != "old-1"
    assert nodes[0]["alignment_status"] == "needs_review"
    assert report["alignment_review_count"] == 1


def test_semantically_different_entities_are_not_merged():
    left = {
        "name": "数据报服务", "type": "概念",
        "description": "分组独立选择路由",
        "source_verified": True,
    }
    right = {
        "name": "虚电路服务", "type": "概念",
        "description": "连接建立后固定物理路径",
        "source_verified": True,
    }
    assert score_entity_pair(left, right)["score"] < 0.72


def test_versioned_standards_are_not_merged_with_identical_source_evidence():
    shared = {
        "type": "方法", "description": "第二代 ADSL 标准",
        "source_text": "ADSL2 和 ADSL2+ 是第二代 ADSL 标准。",
        "source_verified": True, "evidence_method": "term_matched_source",
    }
    incoming = [
        {"id": "adsl2", "name": "ADSL2", **shared},
        {"id": "adsl2-plus", "name": "ADSL2+", **shared},
    ]

    nodes, aliases, report = align_entities(2, incoming, [])

    assert len(nodes) == 2
    assert aliases["adsl2"] != aliases["adsl2-plus"]
    assert report["quality_auto_merged_nodes"] == 0
    assert score_entity_pair(incoming[0], incoming[1])["identity_conflict"] == 1.0


def test_directional_opposites_are_not_merged_with_similar_descriptions():
    shared = {
        "type": "概念", "description": "物理层使用的传输媒体分类",
        "source_text": "传输媒体分为导向传输媒体和非导向传输媒体。",
        "source_verified": True, "evidence_method": "term_matched_source",
        "structure_level": 2,
    }
    incoming = [
        {"id": "guided", "name": "导向传输媒体", **shared},
        {"id": "unguided", "name": "非导向传输媒体", **shared},
    ]

    nodes, aliases, report = align_entities(2, incoming, [])

    assert len(nodes) == 2
    assert aliases["guided"] != aliases["unguided"]
    assert report["quality_auto_merged_nodes"] == 0
    assert score_entity_pair(incoming[0], incoming[1])["identity_conflict"] == 1.0


def test_different_standard_abbreviations_are_identity_conflicts():
    shared = {
        "type": "方法", "description": "在同一信道上传输多路信号",
        "source_text": "频分复用 FDM 和时分复用 TDM 都属于复用技术。",
        "source_verified": True, "evidence_method": "term_matched_source",
    }
    fdm = {"id": "fdm", "name": "频分复用 FDM", **shared}
    tdm = {"id": "tdm", "name": "时分复用 TDM", **shared}

    nodes, aliases, report = align_entities(2, [fdm, tdm], [])

    assert len(nodes) == 2
    assert aliases["fdm"] != aliases["tdm"]
    assert report["quality_auto_merged_nodes"] == 0
    assert score_entity_pair(fdm, tdm)["identity_conflict"] == 1.0


def test_relation_consensus_promotes_evidence_and_rag_supported_edge():
    nodes = [
        {"id": "a", "name": "电路交换", "type": "概念", "structure_level": 1,
         "rag_sources": ["交换技术.md"]},
        {"id": "b", "name": "优点", "type": "概念", "structure_level": 2,
         "rag_sources": ["交换技术.md"]},
    ]
    relations = [{
        "source": "a", "target": "b", "relType": "SUB_CONCEPT",
        "evidence": "电路交换的特点包括以下优点", "evidence_verified": True,
        "review_status": "verified", "confidence": 0.82,
    }]

    accepted, rejected, report = score_relation_consensus(nodes, relations)

    assert not rejected
    assert accepted[0]["review_status"] == "consensus_verified"
    assert accepted[0]["consensus_score"] >= 0.78
    assert set(accepted[0]["validation_sources"]) >= {
        "document", "llm_extraction", "knowledge_base_rag",
    }
    assert report["accepted"] == 1


def test_relation_consensus_rejects_unsupported_wrong_direction_hierarchy():
    nodes = [
        {"id": "parent", "name": "物理层", "structure_level": 1},
        {"id": "child", "name": "传输介质", "structure_level": 3},
    ]
    relations = [{
        "source": "child", "target": "parent", "relType": "SUB_CONCEPT",
        "evidence_verified": False, "review_status": "unverified", "confidence": 0.2,
    }]

    accepted, rejected, report = score_relation_consensus(nodes, relations)

    assert not accepted
    assert rejected[0]["review_status"] == "rejected_by_consensus"
    assert report["rejected"] == 1


def test_structural_scope_relation_keeps_its_separate_review_class():
    nodes = [
        {"id": "topic", "name": "数据通信基础", "hierarchy_anchor": True},
        {"id": "child", "name": "码元", "source_verified": True},
    ]
    relations = [{
        "source": "topic", "target": "child", "relType": "SUB_CONCEPT",
        "evidence_verified": False, "review_status": "structural_inference",
        "inference_basis": "stage2_topic_scope", "confidence": 0.76,
    }]
    accepted, rejected, _ = score_relation_consensus(nodes, relations)
    assert not rejected
    assert accepted[0]["review_status"] == "structural_inference"


def test_current_structural_provenance_replaces_old_exercise_provenance():
    existing = [{
        "id": "old-fdm", "name": "频分复用", "type": "方法",
        "source_text": "2-14 试写出FDM、TDM、WDM的全文并解释。",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    incoming = [{
        "id": "new-fdm", "name": "频分复用", "type": "方法",
        "source_text": "2.4.1 频分复用、时分复用和统计时分复用",
        "source_verified": True, "evidence_method": "document_structure",
        "source_unit_index": 30, "structure_parent_name": "信道复用技术",
        "structure_parent_relation": "SUB_CONCEPT",
    }]
    nodes, aliases, _ = align_entities(2, incoming, existing)
    assert aliases["new-fdm"] == "old-fdm"
    assert nodes[0]["source_text"].startswith("2.4.1")
    assert nodes[0]["evidence_method"] == "document_structure"
    assert nodes[0]["structure_parent_name"] == "信道复用技术"


def test_synonym_alias_merge_reuses_existing_id():
    """同义词别名（network_terms.txt）应触发合并：传输控制协议 → TCP协议。"""
    existing = [{
        "id": "old-tcp", "name": "TCP协议", "type": "协议",
        "description": "面向连接的传输控制协议",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    incoming = [{
        "id": "new-tcp", "name": "传输控制协议", "type": "协议",
        "description": "面向连接的可靠传输协议",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    nodes, aliases, report = align_entities(2, incoming, existing)
    assert aliases["new-tcp"] == "old-tcp"
    assert len(nodes) == 1
    assert nodes[0]["id"] == "old-tcp"
    assert nodes[0]["alignment_status"] == "alias_merged"


def test_distinct_abbreviations_still_do_not_merge():
    """别名表里无等价关系的不同缩写仍应保持独立（如 FDM 与 TDM）。"""
    existing = [{
        "id": "old-fdm", "name": "频分复用", "type": "方法",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    incoming = [{
        "id": "new-tdm", "name": "时分复用", "type": "方法",
        "source_verified": True, "evidence_method": "model_exact_quote",
    }]
    nodes, aliases, _ = align_entities(2, incoming, existing)
    assert aliases["new-tdm"] != "old-fdm"
    # 时分复用被赋予新的稳定 ID（kg_ 前缀），未并入频分复用
    assert aliases["new-tdm"].startswith("kg_")
    assert nodes[0]["id"] == aliases["new-tdm"]
