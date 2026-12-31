from workflow_v4 import (
    assess_quality,
    analyze_document_structure,
    apply_source_coverage_gate,
    attach_disconnected_components_by_document_structure,
    attach_grounded_isolated_nodes,
    attach_major_topics_to_document_root,
    build_dify_model_input,
    chunk_document,
    extract_structural_fallback,
    ensure_stage2_topic_links,
    find_relevant_chunks,
    fuse_extraction_result,
    infer_extraction_subject,
    infer_concept_hierarchy,
    merge_extraction_candidates,
    merge_feature_fragments,
    merge_document_subject_aliases,
    preprocess_document_for_extraction,
    prune_unverified_isolated_nodes,
    repair_stage1_uncovered_topics,
    restore_document_hierarchy_relations,
    resolve_concept_chunks,
    validate_extraction_result,
    canonicalize_entity_name,
    complete_stage1_chunk_map,
)
from services.relation_validation import ground_nodes
from services.relation_validation import remove_course_container_nodes, validate_relation_evidence


def test_same_document_heading_produces_stable_subject_across_courses():
    text = "第二章 计算机网络体系结构\n001\n网络协议是通信规则。"
    assert infer_extraction_subject(text, "课程A") == "计算机网络体系结构"
    assert infer_extraction_subject(text, "课程B") == "计算机网络体系结构"


def test_long_enumeration_labels_are_shortened_without_losing_source_text():
    assert canonicalize_entity_name("HFC 网的主干线路采用光纤") == "主干线路"
    assert canonicalize_entity_name("每个家庭要安装一个用户接口盒") == "用户接口盒"
    assert canonicalize_entity_name("PCM高次群") == "PCM体制"
    assert canonicalize_entity_name("DSL(ISDN)") == "IDSL"
    assert canonicalize_entity_name("数据通信基础知识") == "数据通信基础"
    assert canonicalize_entity_name("这种通信方式") == "通信方式"
    assert canonicalize_entity_name(
        "在电信政策方面也有一些需要协调解决的问题(主要是和电信网的关系)"
    ) == "电信政策协调"


def test_real_chapter_root_is_not_removed_as_course_container():
    nodes = [
        {
            "id": "root", "name": "物理层", "type": "概念",
            "source_verified": True, "evidence_method": "document_structure",
        },
        {"id": "nav", "name": "计算机网络", "type": "课程"},
        {"id": "child", "name": "传输媒体", "type": "概念"},
    ]
    relations = [
        {"source": "root", "target": "child", "relType": "SUB_CONCEPT"},
        {"source": "nav", "target": "root", "relType": "CONTAINS"},
    ]
    clean_nodes, clean_relations, removed = remove_course_container_nodes(nodes, relations, "物理层")
    assert removed == 1
    assert {node["id"] for node in clean_nodes} == {"root", "child"}
    assert clean_relations == [{"source": "root", "target": "child", "relType": "SUB_CONCEPT"}]


def test_document_structure_relations_survive_canonical_name_grounding():
    text = "第2章 物理层\n\n2.1 物理层的基本概念\n\n2.2 数据通信的基础知识"
    structural = extract_structural_fallback(text)
    nodes, warnings = ground_nodes(structural["nodes"], text)
    accepted, rejected, relation_warnings = validate_relation_evidence(nodes, structural["relations"], text)
    assert not rejected
    assert not relation_warnings
    assert len(accepted) == 2
    assert all(relation["review_status"] == "structured_verified" for relation in accepted)


def test_chunk_document_covers_document_tail():
    text = "\n\n".join(f"第{i}段：" + "知识内容" * 180 for i in range(18))
    chunks = chunk_document(text, chunk_size=800, overlap=100)
    assert len(chunks) > 2
    assert "第0段" in chunks[0]["text"]
    assert "第17段" in chunks[-1]["text"]


def test_chunk_document_starts_new_chunk_at_headings_and_tracks_section_path():
    text = """第2章 物理层

本章说明物理层。

2.4 信道复用技术

复用是通信技术的基本概念。

2.4.1 频分复用、时分复用和统计时分复用

频分复用按频带划分信道。
"""
    chunks = chunk_document(text, chunk_size=2000, overlap=0)
    assert len(chunks) == 3
    assert chunks[0]["section_path"] == ["物理层"]
    assert chunks[1]["section_path"] == ["物理层", "信道复用技术"]
    assert chunks[2]["section_path"] == [
        "物理层", "信道复用技术", "频分复用、时分复用与统计时分复用",
    ]


def test_preprocess_removes_exercises_before_chunking_and_model_extraction():
    text = """第2章 物理层

2.6 宽带接入技术

2.6.3 FTTx技术

FTTx表示光纤接入网。

习题

2-14 试写出FDM、TDM、WDM、CDMA的全文。

2-15 CDMA为什么可以抗干扰？
"""
    cleaned, stats = preprocess_document_for_extraction(text)
    assert "FTTx表示光纤接入网" in cleaned
    assert "习题" not in cleaned
    assert "2-14" not in cleaned
    assert "CDMA为什么" not in cleaned
    assert stats["removed_assessment_blocks"] == 3
    assert stats["assessment_boundaries"][0]["heading"] == "习题"


def test_preprocess_resumes_when_a_new_chapter_follows_exercises():
    text = """第1章 绪论

正文知识。

习题

1-01 什么是网络？

第2章 物理层

2.1 物理层基本概念
"""
    cleaned, _ = preprocess_document_for_extraction(text)
    assert "1-01" not in cleaned
    assert "第2章 物理层" in cleaned
    assert "2.1 物理层基本概念" in cleaned


def test_preprocess_strips_inline_export_sequence_markers_but_keeps_real_headings():
    text = "第二章 网络体系结构\n\n001\n计算机网络有三种交换方式。\n\n2.1 协议分层"
    cleaned, stats = preprocess_document_for_extraction(text)
    assert "001" not in cleaned
    assert "计算机网络有三种交换方式" in cleaned
    assert "2.1 协议分层" in cleaned
    assert stats["removed_sequence_markers"] == 1


def test_unstructured_notes_use_micro_chunks_for_full_document_coverage():
    records = [f"{index:03d}\n主题{index}是第{index}组教学知识。" + "解释内容" * 15 for index in range(1, 80)]
    cleaned, _ = preprocess_document_for_extraction("第二章 连续讲义\n\n" + "\n\n".join(records))
    assert analyze_document_structure(cleaned)["mode"] == "unstructured_notes"
    chunks = chunk_document(cleaned)
    assert len(chunks) >= 5
    assert max(len(chunk["text"]) for chunk in chunks) <= 900
    assert all(chunk["structure_mode"] == "unstructured_notes" for chunk in chunks)


def test_candidate_merge_canonicalizes_aliases_before_deduplication():
    result = merge_extraction_candidates({
        "nodes": [
            {"id": "a", "name": "时分复用"},
            {"id": "b", "name": "时分多路复用"},
        ],
        "relations": [],
    })
    assert [node["name"] for node in result["nodes"]] == ["时分复用"]


def test_merge_keeps_first_registered_node_id_when_structure_matches():
    # 同名节点（模型短 id 与结构抽取长 id）合并后，节点 id 必须保持先登记的
    # 那个；否则关系端点会指向已不存在的旧 id，导致章节层级关系被整体拒绝。
    model = {
        "nodes": [{"id": "a1", "name": "物理层", "type": "概念"}],
        "relations": [],
    }
    structural = {
        "nodes": [{
            "id": "struct_611545023d3c", "name": "物理层", "type": "概念",
            "evidence_method": "document_structure", "source_verified": True,
            "source_text": "第2章 物理层", "hierarchy_anchor": True, "structure_level": 0,
        }],
        "relations": [],
    }
    merged = merge_extraction_candidates(model, structural)
    node = merged["nodes"][0]
    assert node["id"] == "a1"
    # 结构证据仍应覆盖模型字段
    assert node["evidence_method"] == "document_structure"
    assert node["source_text"] == "第2章 物理层"


def test_chapter_hierarchy_relations_survive_merge_and_evidence_validation():
    text = "第2章 物理层\n\n2.1 物理层的基本概念\n\n物理层解决如何在连接各种计算机的传输媒体上传输数据比特流。"
    structural = extract_structural_fallback(text)
    model = {
        "nodes": [{
            "id": "a1", "name": "物理层", "type": "概念",
            "source_text": "第2章 物理层", "source_verified": True,
            "evidence_method": "model_exact_quote",
        }],
        "relations": [],
    }
    merged = merge_extraction_candidates(model, structural)
    grounded, _ = ground_nodes(merged["nodes"], text)
    accepted, rejected, _ = validate_relation_evidence(grounded, merged["relations"], text)
    assert not rejected, [r.get("rejection_reason") for r in rejected]
    assert len(accepted) == 1
    assert accepted[0]["relType"] == "SUB_CONCEPT"


def test_document_subject_suffix_alias_is_merged_into_structural_root():
    nodes = [
        {"id": "root", "name": "计算机网络体系结构", "evidence_method": "document_structure", "structure_level": 0},
        {"id": "alias", "name": "网络体系结构", "description": "层和协议的集合"},
        {"id": "child", "name": "协议分层"},
    ]
    relations = [{"source": "alias", "target": "child", "relType": "SUB_CONCEPT"}]
    merged_nodes, merged_relations, warnings = merge_document_subject_aliases(
        nodes, relations, "计算机网络体系结构",
    )
    assert {node["id"] for node in merged_nodes} == {"root", "child"}
    assert merged_relations[0]["source"] == "root"
    assert warnings


def test_single_document_root_does_not_flatten_unstructured_notes():
    nodes = [
        {"id": "root", "name": "课程主题", "evidence_method": "document_structure", "hierarchy_anchor": True, "structure_level": 0, "source_unit_index": 0},
        {"id": "feature", "name": "集中控制", "source_verified": True, "source_unit_index": 5},
    ]
    relations, warnings = attach_grounded_isolated_nodes(nodes, [])
    assert relations == []
    assert warnings == []


def test_source_coverage_gate_detects_missing_middle_and_tail_topics():
    chunks = [
        {"index": 0, "text": "交换方式包括电路交换。"},
        {"index": 1, "text": "OSI参考模型包含七层。"},
        {"index": 2, "text": "软件定义网络使用控制器。"},
    ]
    nodes = [{"id": "n", "source_text": "交换方式包括电路交换。", "source_verified": True}]
    report = apply_source_coverage_gate({"score": 90, "pass": True, "issues": []}, chunks, nodes)
    assert report["source_chunk_coverage"] == 0.3333
    assert report["pass"] is False
    assert report["uncovered_chunks"] == [1, 2]


def test_validation_rejects_entities_whose_only_source_is_an_exercise():
    result = validate_extraction_result([
        {
            "id": "bad", "name": "CDMA优点", "type": "概念",
            "source_text": "2-15 CDMA为什么可以抗干扰？这种复用方法有何优缺点？",
        },
        {
            "id": "good", "name": "码分复用", "type": "概念",
            "source_text": "2.4.3 码分复用",
        },
    ], [{"source": "good", "target": "bad", "relType": "SUB_CONCEPT"}])
    assert [node["id"] for node in result["nodes"]] == ["good"]
    assert result["relations"] == []


def test_structural_parent_hint_restores_chapter_hierarchy_after_fusion():
    nodes = [
        {
            "id": "root", "name": "物理层", "source_text": "第2章 物理层",
            "source_verified": True,
        },
        {
            "id": "media", "name": "传输媒体", "source_text": "2.3 传输媒体",
            "source_verified": True, "structure_parent_name": "物理层",
        },
    ]
    relations, warnings = restore_document_hierarchy_relations(nodes, [])
    assert relations[0]["source"] == "root"
    assert relations[0]["target"] == "media"
    assert relations[0]["inference_basis"] == "document_structure_parent"
    assert warnings == ["恢复教材明确层级：物理层 → 传输媒体"]


def test_dify_model_input_limits_size_and_covers_entire_document():
    units = [f"第{i}部分，知识内容{i}。" + ("说明" * 20) for i in range(120)]
    text = "\n".join(units)
    compact = build_dify_model_input(text, max_chars=1200)
    assert len(compact) <= 1200
    assert "第0部分" in compact
    assert "第119部分" in compact
    # 不能退化为截取开头，文档中后段必须被覆盖。
    assert any(f"第{i}部分" in compact for i in range(70, 110))


def test_dify_model_input_keeps_short_document_unchanged():
    text = "第1章 网络基础\n网络协议规定通信双方共同遵循的规则。"
    assert build_dify_model_input(text, max_chars=9000) == text


def test_relevant_chunk_search_uses_full_term_not_single_character_frequency():
    chunks = [
        {"index": 0, "text": "传输媒体分为导向传输媒体和非导向传输媒体。"},
        {"index": 1, "text": "信息传输需要考虑媒体内容、体育传播和数据处理。" * 8},
        {"index": 2, "text": "奈氏准则与香农公式讨论信道极限容量。"},
    ]
    assert find_relevant_chunks("传输媒体", chunks, top_k=1)[0]["index"] == 0


def test_relevant_chunk_search_uses_description_and_rare_terms_for_late_modules():
    chunks = [
        {"index": 0, "text": "网络交换和网络分层是基础内容。"},
        {"index": 1, "text": "网络层负责网络中的路由选择。"},
        {"index": 2, "text": "IEEE制定802标准，IETF通过RFC推动互联网标准。"},
        {"index": 3, "text": "终端厂商、设备厂商和网络运营商构成产业生态。"},
    ]
    standards = find_relevant_chunks(
        "网络标准化组织", chunks, top_k=2,
        query_context="IEEE、IETF、RFC及标准组织",
    )
    ecosystem = find_relevant_chunks(
        "网络产业生态", chunks, top_k=2,
        query_context="终端厂商、设备厂商和运营商",
    )
    assert 2 in {chunk["index"] for chunk in standards}
    assert 3 in {chunk["index"] for chunk in ecosystem}


def test_major_topic_trees_attach_to_document_subject_root():
    nodes = [
        {"id": "root", "name": "计算机网络体系结构", "evidence_method": "document_structure", "structure_level": 0},
        {"id": "topic", "name": "网络标准化组织", "hierarchy_anchor": True},
        {"id": "ieee", "name": "IEEE", "source_verified": True, "source_text": "IEEE制定802局域网标准。"},
    ]
    relations = [{
        "source": "topic", "target": "ieee", "relType": "SUB_CONCEPT",
        "evidence_verified": True,
    }]
    connected, warnings = attach_major_topics_to_document_root(
        nodes, relations, "计算机网络体系结构",
        [{"name": "网络标准化组织"}],
    )
    assert any(
        relation["source"] == "root" and relation["target"] == "topic"
        and relation["inference_basis"] == "document_semantic_outline"
        for relation in connected
    )
    assert warnings


def test_stage1_declared_chunk_mapping_has_priority_over_ambiguous_keyword_recall():
    chunks = [
        {"index": 0, "text": "网络交换与网络分层。"},
        {"index": 1, "text": "网络层与传输层。"},
        {"index": 7, "text": "IEEE与IETF负责标准化工作。"},
        {"index": 8, "text": "IETF通过RFC标准流程形成标准。"},
    ]
    resolved = resolve_concept_chunks({
        "name": "网络标准化组织",
        "description": "负责网络标准制定",
        "source_chunks": [7, 8],
    }, chunks, top_k=3)
    assert [chunk["index"] for chunk in resolved[:2]] == [7, 8]


def test_stage1_chunk_map_fallback_assigns_every_chunk_without_inventing_topics():
    concepts = [
        {"name": "交换技术"},
        {"name": "分层模型"},
        {"name": "标准化组织"},
    ]
    chunks = [{"index": index, "text": f"正文块{index}"} for index in range(9)]
    mapped = complete_stage1_chunk_map(concepts, chunks)
    assigned = {
        index for concept in mapped for index in concept.get("source_chunks", [])
    }
    assert assigned == set(range(9))
    assert [concept["name"] for concept in mapped] == ["交换技术", "分层模型", "标准化组织"]


def test_stage1_replaces_redundant_front_topic_when_model_misses_document_tail():
    chunks = [
        {"index": index, "text": f"正文块{index}"} for index in range(6)
    ] + [
        {"index": 6, "text": "SDN不是具体技术而是一种理念。SDN核心是控制与转发分离。"},
        {"index": 7, "text": "IEEE和IETF是网络标准化组织，发布多项标准。"},
        {"index": 8, "text": "IETF通过工作组和RFC流程制定互联网标准。"},
    ]
    concepts = [
        {"name": "交换技术", "source_chunks": [0, 1], "model_source_chunks": [0, 1]},
        {"name": "协议栈", "source_chunks": [2], "model_source_chunks": [2]},
        {"name": "端到端检测", "source_chunks": [2, 3], "model_source_chunks": [2, 3]},
        {"name": "传输层定位", "source_chunks": [3], "model_source_chunks": [3]},
        {"name": "OSI传输层", "source_chunks": [3], "model_source_chunks": [3]},
        {"name": "OSI会话层", "source_chunks": [4], "model_source_chunks": [4]},
        {"name": "OSI应用层", "source_chunks": [4], "model_source_chunks": [4]},
        {"name": "TCP/IP参考模型", "source_chunks": [4, 5], "model_source_chunks": [4, 5]},
    ]
    repaired = repair_stage1_uncovered_topics(concepts, chunks)
    assert len(repaired) == 8
    assert any(concept["name"] == "软件定义网络" for concept in repaired)
    assert any("标准" in concept["name"] for concept in repaired)
    explicit = {
        index for concept in repaired for index in concept.get("model_source_chunks", [])
    }
    assert explicit == set(range(9))


def test_validation_filters_table_rows_and_corrects_dsl_type():
    result = validate_extraction_result([
        {"id": "row", "name": "| 10 Gb/s | OC-192/STS-192 | STM-64 |", "source_text": "9953.280 | 10 Gb/s | OC-192/STS-192 | STM-64 | 155520"},
        {"id": "adsl", "name": "ADSL", "type": "协议", "source_text": "ADSL是非对称数字用户线"},
    ], [{"source": "adsl", "target": "row", "relType": "SUB_CONCEPT"}])
    assert [node["id"] for node in result["nodes"]] == ["adsl"]
    assert result["nodes"][0]["type"] == "方法"
    assert result["relations"] == []


def test_validation_merges_layout_variants_of_the_same_entity():
    result = validate_extraction_result([
        {"id": "a", "name": "传输媒体", "source_text": "2.3 物理层下面的传输媒体"},
        {"id": "b", "name": "物理层下面的传输媒体", "source_text": "2.3 物理层下面的传输媒体"},
        {"id": "c", "name": "光缆", "source_text": "3. 光缆"},
    ], [{"source": "b", "target": "c", "relType": "CONTAINS"}])
    assert {node["name"] for node in result["nodes"]} == {"传输媒体", "光缆"}
    assert result["relations"][0]["source"] == "a"


def test_validation_rejects_unverified_topic_scope_edge():
    result = validate_extraction_result([
        {"id": "topic", "name": "传输媒体"},
        {"id": "noise", "name": "香农公式"},
    ], [{
        "source": "topic", "target": "noise", "relType": "SUB_CONCEPT",
        "review_status": "structural_inference", "evidence_verified": False,
        "inference_basis": "stage2_topic_scope",
    }])
    assert result["relations"] == []


def test_structural_fallback_splits_inline_first_media_item():
    result = extract_structural_fallback(
        "第 2 章 物理层\n2.3 物理层下面的传输媒体\n2.3.1 导向传输媒体 1. 双绞线\n2. 同轴电缆\n3. 光缆"
    )
    names = {node["name"] for node in result["nodes"]}
    assert {"传输媒体", "导向传输媒体", "双绞线", "同轴电缆", "光缆"} <= names


def test_structural_fallback_recovers_unstructured_numbered_hierarchy():
    text = """第2章 物理层
2.1 物理层的基本概念
2.1.1 接口特性
(1) 机械特性    指明连接器的形状和尺寸。
(2) 电气特性    指明接口电缆的电压范围。
2.2 数据通信的基础知识
"""
    result = extract_structural_fallback(text)
    names = {node["name"] for node in result["nodes"]}
    assert {"物理层", "物理层基本概念", "接口特性", "机械特性", "电气特性"} <= names
    assert {relation["relType"] for relation in result["relations"]} == {"SUB_CONCEPT", "CONTAINS"}
    assert all(relation["evidence_verified"] is True for relation in result["relations"])


def test_structural_fallback_builds_mindmap_groups_from_study_notes():
    text = """第二章 物理层
奈氏准则得到的结论
1）在任何信道中，码元传输的速率是有上限的。
2）信道的频带越宽，就可用更高的速率进行码元传输。
电路交换的特点
优点
1）通信时延小
2）有序传输
缺点
1）建立连接时间长
2）线路独占
虚电路
阶段
1）虚电路建立
2）数据传输
3）虚电路释放
物理接口的特性
1）机械特性。规定连接器规格、引脚数量和排列。
2）电气特性。规定电压、阻抗、速率和距离限制。
"""
    result = extract_structural_fallback(text)
    names = {node["name"] for node in result["nodes"]}
    assert {"物理层", "奈氏准则得到的结论", "电路交换的特点", "优点", "缺点", "虚电路", "阶段", "物理接口的特性"} <= names
    ids = {node["name"]: node["id"] for node in result["nodes"]}
    edges = {(rel["source"], rel["target"]) for rel in result["relations"]}
    assert (ids["电路交换的特点"], ids["优点"]) in edges
    assert (ids["电路交换的特点"], ids["缺点"]) in edges
    assert (ids["虚电路"], ids["阶段"]) in edges
    assert len(result["nodes"]) >= 15
    assert len(result["relations"]) >= 14
    assert max(node.get("structure_level", 0) for node in result["nodes"]) >= 3


def test_model_and_structural_results_are_deduplicated_by_name():
    model = {"nodes": [{"id": "m1", "name": "物理层", "description": "模型描述"}], "relations": []}
    structural = {
        "nodes": [
            {"id": "s1", "name": "物 理 层", "source_text": "第2章 物理层"},
            {"id": "s2", "name": "接口特性", "source_text": "2.1 接口特性"},
        ],
        "relations": [{"source": "s1", "target": "s2", "relType": "SUB_CONCEPT"}],
    }
    merged = merge_extraction_candidates(model, structural)
    assert len(merged["nodes"]) == 2
    assert merged["relations"][0]["source"] == "m1"


def test_structural_heading_evidence_overrides_longer_exercise_source_on_merge():
    model = {
        "nodes": [{
            "id": "m1", "name": "频分复用", "type": "方法",
            "source_text": "2-14 试写出FDM、TDM、WDM、CDMA的全文，并进行解释。",
            "evidence_method": "model_exact_quote", "source_verified": True,
        }],
        "relations": [],
    }
    structural = {
        "nodes": [{
            "id": "s1", "name": "频分复用", "type": "方法",
            "source_text": "2.4.1 频分复用、时分复用和统计时分复用",
            "evidence_method": "document_structure", "source_verified": True,
            "source_unit_index": 20, "structure_parent_name": "信道复用技术",
            "structure_parent_relation": "SUB_CONCEPT",
        }],
        "relations": [],
    }
    merged = merge_extraction_candidates(model, structural)
    node = merged["nodes"][0]
    assert node["source_text"].startswith("2.4.1")
    assert node["evidence_method"] == "document_structure"
    assert node["structure_parent_name"] == "信道复用技术"


def test_grounded_isolated_node_attaches_to_nearest_preceding_heading():
    nodes = [
        {
            "id": "heading", "name": "数据通信", "hierarchy_anchor": True,
            "evidence_method": "document_structure", "source_verified": True,
            "source_unit_index": 10, "source_text": "2.2 数据通信",
        },
        {
            "id": "concept", "name": "信噪比", "source_verified": True,
            "source_unit_index": 13, "source_text": "信噪比是信号功率与噪声功率之比。",
        },
    ]
    relations, warnings = attach_grounded_isolated_nodes(nodes, [])
    assert relations == [{
        "source": "heading", "target": "concept", "relType": "SUB_CONCEPT",
        "evidence": "[教材结构位置] 2.2 数据通信 || 信噪比是信号功率与噪声功率之比。",
        "evidence_verified": True, "confidence": 0.86,
        "review_status": "structural_inference",
        "inference_basis": "document_structure_position",
    }]
    assert warnings


def test_unverified_isolated_node_is_not_force_connected():
    nodes = [
        {
            "id": "heading", "name": "数据通信", "hierarchy_anchor": True,
            "evidence_method": "document_structure", "source_verified": True,
            "source_unit_index": 10,
        },
        {"id": "hallucination", "name": "臆造知识", "source_verified": False, "source_unit_index": 11},
    ]
    relations, warnings = attach_grounded_isolated_nodes(nodes, [])
    assert relations == []
    assert warnings == []


def test_disconnected_grounded_topic_tree_attaches_to_preceding_heading():
    nodes = [
        {
            "id": "heading", "name": "宽带接入技术", "source_verified": True,
            "evidence_method": "document_structure", "hierarchy_anchor": True,
            "source_unit_index": 10, "source_text": "3.4 宽带接入技术",
        },
        {
            "id": "topic", "name": "xDSL技术", "source_verified": True,
            "source_unit_index": 12, "source_text": "xDSL技术利用现有电话用户线。",
        },
        {
            "id": "child", "name": "ADSL", "source_verified": True,
            "source_unit_index": 13, "source_text": "ADSL属于xDSL技术。",
        },
    ]
    relations = [{
        "source": "topic", "target": "child", "relType": "SUB_CONCEPT",
        "evidence_verified": True, "review_status": "verified",
    }]
    repaired, warnings = attach_disconnected_components_by_document_structure(nodes, relations)
    assert any(
        relation["source"] == "heading" and relation["target"] == "topic"
        and relation["review_status"] == "structural_inference"
        for relation in repaired
    )
    assert warnings


def test_quality_allows_well_grounded_multitopic_forest_with_review_flag():
    nodes = [
        {"id": f"n{i}", "name": f"知识点{i}", "source_text": f"原文{i}", "source_verified": True}
        for i in range(48)
    ]
    # 13 separate trees: 35 edges = 48 nodes - 13 components.
    relations = []
    for index in range(13, 48):
        relations.append({
            "source": f"n{index - 13}", "target": f"n{index}",
            "relType": "SUB_CONCEPT", "evidence_verified": True,
            "review_status": "verified",
        })
    report = assess_quality(nodes, relations)
    assert report["score"] == 75
    assert report["pass"] is True
    assert report["component_count"] == 13
    assert report["component_review_required"] is True


def test_truncated_stage2_nodes_are_attached_to_their_topic_scope():
    nodes = [
        {"id": f"c1_k{i}", "name": f"数据通信知识点{i}", "source_verified": True}
        for i in range(16)
    ]
    relations, added = ensure_stage2_topic_links(
        "数据通信基础", nodes, [], partial=True,
    )
    assert added == 16
    assert len(relations) == 16
    assert all(relation["source"] == "数据通信基础" for relation in relations)
    assert all(relation["review_status"] == "structural_inference" for relation in relations)
    assert all(relation["inference_basis"] == "stage2_topic_scope" for relation in relations)


def test_semantic_topic_edge_does_not_suppress_required_hierarchy_link():
    nodes = [{"id": "k1", "name": "集中控制", "source_verified": True}]
    existing = [{
        "source": "软件定义网络", "target": "k1",
        "relType": "HAS_FEATURE", "evidence_verified": True,
    }]
    relations, added = ensure_stage2_topic_links("软件定义网络", nodes, existing)
    assert added == 1
    assert {relation["relType"] for relation in relations} == {"HAS_FEATURE", "SUB_CONCEPT"}


def test_only_unverified_model_orphans_are_pruned():
    nodes = [
        {"id": "connected", "name": "已连接模型节点", "source_verified": False},
        {"id": "child", "name": "子节点", "source_verified": True},
        {"id": "grounded", "name": "有原文孤立节点", "source_verified": True},
        {"id": "noise", "name": "模型噪声节点", "source_verified": False, "evidence_method": "unverified"},
        {"id": "heading", "name": "结构标题", "source_verified": False, "evidence_method": "document_structure"},
    ]
    relations = [{"source": "connected", "target": "child", "relType": "RELATED_TO"}]
    kept_nodes, kept_relations, audit = prune_unverified_isolated_nodes(nodes, relations)
    assert {node["id"] for node in kept_nodes} == {"connected", "child", "grounded", "heading"}
    assert kept_relations == relations
    assert audit == [{
        "id": "noise", "name": "模型噪声节点", "type": None,
        "evidence_method": "unverified",
        "reason": "未找到可核验原文且没有通过校验的关系",
    }]


def test_quality_report_lists_isolated_node_audit_details():
    report = assess_quality(
        [{"id": "n1", "name": "孤立码元", "type": "概念", "source_verified": True}],
        [],
    )
    assert report["isolated_nodes"] == [{
        "id": "n1", "name": "孤立码元", "type": "概念",
        "source_verified": True, "evidence_method": "", "source_unit_index": None,
    }]
    assert any("孤立码元" in issue for issue in report["issues"])


def test_grounding_preserves_document_structure_anchor_identity():
    text = "2.2 数据通信\n信噪比是信号功率与噪声功率之比。"
    nodes = [{
        "id": "heading", "name": "数据通信", "source_text": "2.2 数据通信",
        "source_verified": True, "evidence_method": "document_structure",
        "hierarchy_anchor": True,
    }]
    grounded, warnings = ground_nodes(nodes, text)
    assert warnings == []
    assert grounded[0]["source_verified"] is True
    assert grounded[0]["evidence_method"] == "document_structure"
    assert isinstance(grounded[0]["source_unit_index"], int)


def test_grounding_preserves_auditable_semantic_outline_topic_without_exact_label():
    text = "IEEE制定802标准，IETF通过RFC推动互联网标准。"
    nodes = [{
        "id": "topic", "name": "网络标准化组织", "source_text": text,
        "evidence_method": "document_semantic_outline", "hierarchy_anchor": True,
    }]
    grounded, warnings = ground_nodes(nodes, text)
    assert warnings == []
    assert grounded[0]["source_verified"] is True
    assert grounded[0]["evidence_method"] == "document_semantic_outline"
    assert isinstance(grounded[0]["source_unit_index"], int)


def test_cross_document_fusion_reuses_existing_node_id():
    existing = [{"id": "kg_existing", "name": "TCP 三次握手"}]
    nodes = [
        {"id": "k1", "name": "TCP三次握手", "description": "较完整描述"},
        {"id": "k2", "name": "确认应答"},
    ]
    relations = [{"source": "k1", "target": "k2", "relType": "PREREQUISITE"}]
    fused_nodes, fused_relations, stats = fuse_extraction_result(1, nodes, relations, existing)
    ids = {node["name"]: node["id"] for node in fused_nodes}
    assert ids["TCP三次握手"] == "kg_existing"
    assert fused_relations[0]["source"] == "kg_existing"
    assert stats["reused_existing_nodes"] == 1


def test_quality_requires_three_relation_types_and_citations():
    nodes = [
        {"id": f"n{i}", "name": f"知识点{i}", "source_text": f"原文{i}"}
        for i in range(20)
    ]
    relations = []
    relation_types = ["CONTAINS", "PREREQUISITE", "RELATED"]
    for i in range(19):
            relations.append({
                "source": f"n{i}",
                "target": f"n{i + 1}",
                "relType": "CONTAINS" if i < 2 else relation_types[i % 3],
            })
    report = assess_quality(nodes, relations)
    assert report["pass"] is True
    assert report["relation_type_count"] == 3
    assert report["citation_rate"] == 1.0


def test_quality_flags_missing_competition_metrics():
    report = assess_quality(
        [{"id": "n1", "name": "孤立知识点"}],
        [],
    )
    assert report["pass"] is False
    assert report["relation_type_count"] == 0
    assert any("节点数不足" in issue for issue in report["issues"])
    assert any("关系类型不足" in issue for issue in report["issues"])


def test_feature_node_is_not_used_as_hierarchy_parent():
    """HAS_FEATURE 的目标（特征/属性）不能作 SUB_CONCEPT 父节点。"""
    nodes = [
        {"id": "hfc", "name": "HFC网"},
        {"id": "policy", "name": "电信政策协调"},
        {"id": "pro", "name": "HFC网优点"},
    ]
    relations = [
        {"source": "hfc", "target": "policy", "relType": "HAS_FEATURE"},
        {"source": "policy", "target": "pro", "relType": "SUB_CONCEPT"},
    ]
    fixed = infer_concept_hierarchy(nodes, relations)
    rel_types = {(r["source"], r["target"]): r["relType"] for r in fixed}
    assert ("hfc", "policy") in rel_types
    assert ("policy", "pro") not in rel_types


def test_extends_from_source_inherits_hierarchy_parent():
    """EXTENDS_FROM 源节点（ADSL2）应继承目标（ADSL）的层级父（xDSL技术）。"""
    nodes = [
        {"id": "xdsl", "name": "xDSL技术"},
        {"id": "adsl", "name": "ADSL"},
        {"id": "adsl2", "name": "ADSL2"},
    ]
    relations = [
        {"source": "xdsl", "target": "adsl", "relType": "SUB_CONCEPT"},
        {"source": "adsl2", "target": "adsl", "relType": "EXTENDS_FROM"},
    ]
    fixed = infer_concept_hierarchy(nodes, relations)
    rel_types = {(r["source"], r["target"]): r["relType"] for r in fixed}
    assert ("xdsl", "adsl2") in rel_types
    assert rel_types[("xdsl", "adsl2")] == "SUB_CONCEPT"


def test_attribute_node_attaches_to_subject_via_has_feature():
    """属性节点（X 的优点/需求）应挂回主体 X（HAS_FEATURE）。"""
    nodes = [
        {"id": "hfc", "name": "HFC网"},
        {"id": "pro", "name": "HFC网优点", "source_text": "HFC 网的最大优点是频带宽"},
    ]
    fixed = infer_concept_hierarchy(nodes, [])
    rel_types = {(r["source"], r["target"]): r["relType"] for r in fixed}
    assert ("hfc", "pro") in rel_types
    assert rel_types[("hfc", "pro")] == "HAS_FEATURE"


def test_type_correction_for_modulation_and_standard_nodes():
    """误标为「协议」的调制体制/传输标准应被修正类型。"""
    nodes = [
        {"id": "n1", "name": "PCM体制", "type": "协议", "source_text": "脉码调制PCM体制"},
        {"id": "n2", "name": "E1标准", "type": "协议", "source_text": "E1标准"},
        {"id": "n3", "name": "TCP协议", "type": "协议", "source_text": "传输控制协议"},
    ]
    result = validate_extraction_result(nodes, [])
    types = {node["name"]: node["type"] for node in result["nodes"]}
    assert types["PCM体制"] == "方法"
    assert types["E1标准"] == "概念"
    assert types["TCP协议"] == "协议"


def test_structural_heading_description_uses_clean_name_not_raw_heading():
    """标题节点的 description 应为干净节点名，而非含编号的标题行原文。"""
    structural = extract_structural_fallback("第2章 物理层\n\n2.1 物理层的基本概念\n\n物理层传输比特流。")
    by_name = {node["name"]: node for node in structural["nodes"]}
    assert by_name["物理层"]["description"] == "物理层"
    assert "2.1" not in by_name["物理层基本概念"]["description"]


def test_isolated_fragment_node_attaches_to_mentioned_subject():
    """完全孤立的碎片节点，若 description/source_text 提及某章节主体，应挂 HAS_FEATURE。"""
    nodes = [
        {"id": "hfc", "name": "HFC网", "evidence_method": "document_structure", "hierarchy_anchor": True},
        {"id": "frag", "name": "用户服务区互连", "description": "将所有的用户服务区互连起来，避免形成HFC网孤岛。",
         "source_text": "还要将所有的用户服务区互连起来而不是一个个 HFC网的孤岛"},
    ]
    fixed = infer_concept_hierarchy(nodes, [])
    rel_types = {(r["source"], r["target"]): r["relType"] for r in fixed}
    assert ("hfc", "frag") in rel_types
    assert rel_types[("hfc", "frag")] == "HAS_FEATURE"


def test_feature_fragment_merges_into_subject_description():
    """属性碎片（HAS_FEATURE 目标、无层级边无出边）应合并进主体 description 并删除。"""
    nodes = [
        {"id": "hfc", "name": "HFC网", "description": "HFC网"},
        {"id": "frag1", "name": "HFC网频带宽", "description": "HFC网具有很宽的频带"},
        {"id": "frag2", "name": "电信政策协调", "description": "电信政策方面需要协调解决的问题"},
    ]
    relations = [
        {"source": "hfc", "target": "frag1", "relType": "HAS_FEATURE"},
        {"source": "hfc", "target": "frag2", "relType": "HAS_FEATURE"},
    ]
    new_nodes, new_relations, warnings = merge_feature_fragments(nodes, relations)
    ids = {n["id"] for n in new_nodes}
    assert "frag1" not in ids and "frag2" not in ids
    hfc = next(n for n in new_nodes if n["id"] == "hfc")
    assert "HFC网频带宽" in hfc["description"]
    assert "电信政策协调" in hfc["description"]
    assert new_relations == []


def test_bind_chapters_from_structure_recognizes_and_binds(monkeypatch):
    """从 document_structure 节点识别章/节，并沿层级父链绑定知识点节点。"""
    import mysql_client
    import neo4j_client

    created = []
    monkeypatch.setattr(
        mysql_client, "find_or_create_chapter",
        lambda course_id, title, parent_id=None: created.append((title, parent_id)) or len(created),
    )
    bound = []
    monkeypatch.setattr(
        neo4j_client, "bind_node_to_chapter",
        lambda node_id, course_id, chapter_id: bound.append((node_id, chapter_id)),
    )

    nodes = [
        {
            "id": "c1", "name": "物理层", "raw_name": "第二章 物理层",
            "evidence_method": "document_structure", "structure_level": 0,
        },
        {"id": "s1", "name": "物理层基本概念", "evidence_method": "document_structure", "structure_level": 1},
        {"id": "k1", "name": "传输媒体", "evidence_method": "model_exact_quote"},
    ]
    relations = [
        {"source": "c1", "target": "s1", "relType": "SUB_CONCEPT"},
        {"source": "s1", "target": "k1", "relType": "SUB_CONCEPT"},
    ]
    result = mysql_client.bind_chapters_from_structure(2, nodes, relations)
    assert result["chapters"] == 1
    assert result["sections"] == 1
    assert result["bound_nodes"] == 1
    assert created[0] == ("第二章 物理层", None)
    assert created[1] == ("物理层基本概念", 1)
    assert bound == [("k1", 2)]


def test_parse_filename_keeps_chapter_number_and_name():
    import mysql_client

    parsed = mysql_client.parse_filename("第二章 物理层.pdf")
    assert parsed["chapter_title"] == "第二章 物理层"
    assert parsed["section_title"] is None


def test_short_labels_remain_searchable_in_original_evidence():
    examples = [
        "有关信道的几个基本概念",
        "HFC 网的主干线路采用光纤",
        "HFC 网具有比CATV 网更宽的频谱，且具有双向传输功能",
        "当然，微波接力通信也存在如下的一些缺点",
        "这种通信方式",
    ]
    for evidence in examples:
        normalized_evidence = "".join(evidence.split())
        assert "".join(canonicalize_entity_name(evidence).split()) in normalized_evidence
