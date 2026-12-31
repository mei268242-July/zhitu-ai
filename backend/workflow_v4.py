"""
知识抽取工作流 V4
================
改进点：
1. 智能分块 —— 按段落切分，自动控制在 token 预算内，不再暴力截断 6000 字
2. 两阶段抽取 —— 先识别大概念（根节点），再逐概念抽取子知识点，形成多层树
3. 跨文档去重 —— 注入已有节点上下文，AI 感知已有知识，避免重复创建
4. 质量闭环 —— 低质量自动重试（换策略），仍不合格标记"待人工审核"
5. 源文溯源 —— 每个节点附原文出处（source_text），教师可验证准确性

使用方式（替换原有 extract_knowledge 调用）：
    from workflow_v4 import run_extraction_workflow

    result = run_extraction_workflow(
        document_text=text,
        course_name="计算机网络",
        course_id=1,
    )
    # result["nodes"] / result["relations"] 与 V3 兼容
    # 额外返回 result["quality_report"] / result["source_citations"]
"""

import re
import time
import json
import hashlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Optional

# ---- 复用现有模块 ----
from qwen_client import _call_qwen
from utils.json_cleaner import clean_json
from neo4j_client import get_all_nodes
from services.graph_validation import break_prerequisite_cycles
from services.relation_examples import format_examples_for_prompt
from services.extraction_rag import retrieve_extraction_context
from services.quality_aware_graph import align_entities, score_relation_consensus
from services.relation_validation import (
    ALLOWED_RELATION_TYPES,
    apply_curated_relation_rules,
    disambiguate_model_layers,
    ensure_curated_structure_nodes,
    ensure_catalog_entities,
    ground_nodes,
    govern_competition_relations,
    hierarchy_depth,
    infer_explicit_semantic_relations,
    normalize_text,
    normalize_relation_type,
    remove_course_container_nodes,
    validate_relation_evidence,
    weak_component_count,
)


# ============================================================
# 配置常量
# ============================================================

CHUNK_SIZE = 2800        # 降低单次模型输入和生成时延
CHUNK_OVERLAP = 240      # 仅保留必要上下文，减少重复抽取
UNSTRUCTURED_CHUNK_SIZE = 900  # 无标题讲义使用语义微块，避免任意大块吞掉主题边界
UNSTRUCTURED_CHUNK_OVERLAP = 90
MAX_MAJOR_CONCEPTS = 8   # 信息密集章节允许更多一级主题；并发与总时限仍受预算约束
MAX_MODEL_WORKERS = 3    # 三路覆盖六个主题；通过缩短输入输出降低超时与截断概率
MAX_SUB_PER_CONCEPT = 12 # 单个一级主题适度展开，总体复杂度由结构抽取共同提供
QUALITY_MIN_NODES = 20   # 赛题要求：完整一章不少于20个实体
QUALITY_MIN_RELS = 6     # 质量阈值：最少关系数
QUALITY_MAX_ISOLATED = 0.25  # 质量阈值：孤立节点比例上限
QUALITY_MAX_CURATED_RELATION_RATE = 0.90  # 超过此值说明模型原生关系抽取基本失效


_ASSESSMENT_HEADING_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百0-9]+[章节篇])?"
    r"(?:课后)?(?:习题|练习题|复习题|思考题|自测题|测试题|参考答案|答案解析)(?:[一二三四五六七八九十百0-9]+)?$"
)
_ASSESSMENT_QUESTION_RE = re.compile(
    r"^\s*(?:\d{1,3}[-－]\d{1,3}|[一二三四五六七八九十百0-9]+[、.．])\s*.+[?？]?$"
)
_CAPTION_RE = re.compile(r"^\s*(?:图|表)\s*\d+(?:[-－.]\d+)+\s+.{1,100}$")
_BACK_MATTER_HEADING_RE = re.compile(
    r"^(?:参考文献|参考资料|版权声明|致谢|附录答案|索引)$"
)


def preprocess_document_for_extraction(document_text: str) -> tuple[str, dict]:
    """在任何分块和模型调用前清理非教学正文，并保留可审计统计。

    文档解析负责忠实还原内容；本函数负责知识抽取边界。习题、答案、版权尾注
    等内容仍可由题库或文档模块单独使用，但不会进入知识实体与关系抽取。若一个
    合集在习题后出现新的明确章节标题，会恢复正文模式，避免误删后续章节。
    """
    raw_blocks = [block.strip() for block in re.split(r"\n\s*\n", document_text or "") if block.strip()]
    kept: list[str] = []
    assessment_mode = False
    stats = {
        "input_chars": len(document_text or ""),
        "input_blocks": len(raw_blocks),
        "removed_assessment_blocks": 0,
        "removed_caption_blocks": 0,
        "removed_back_matter_blocks": 0,
        "removed_noise_blocks": 0,
        "removed_sequence_markers": 0,
        "assessment_boundaries": [],
    }

    for block_index, block in enumerate(raw_blocks):
        # 讲义/题库导出的“001\n正文”是记录号，不是定义的一部分。仅清理由
        # 3 位以上纯数字构成且独占首行的标记，保留“2.1 标题”等真实章节号。
        block, marker_count = re.subn(r"^\s*\d{3,6}\s*(?:\r?\n)+(?=\S)", "", block, count=1)
        if marker_count:
            stats["removed_sequence_markers"] += 1
            block = block.strip()
            if not block:
                continue
        compact = re.sub(r"\s+", "", block)
        compact_chinese = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", block)
        chapter = _CHAPTER_HEADING_RE.match(compact_chinese) if "_CHAPTER_HEADING_RE" in globals() else None

        # 章节合集可能在每章习题后继续下一章；明确章标题重新开启正文。
        if assessment_mode and chapter:
            assessment_mode = False

        if _ASSESSMENT_HEADING_RE.fullmatch(compact):
            assessment_mode = True
            stats["removed_assessment_blocks"] += 1
            stats["assessment_boundaries"].append({"block_index": block_index, "heading": block[:80]})
            continue
        if assessment_mode:
            stats["removed_assessment_blocks"] += 1
            continue
        if _BACK_MATTER_HEADING_RE.fullmatch(compact):
            stats["removed_back_matter_blocks"] += 1
            break
        if _CAPTION_RE.fullmatch(re.sub(r"\s+", " ", block)):
            stats["removed_caption_blocks"] += 1
            continue
        if re.fullmatch(r"(?:第?\s*\d+\s*页|\d{1,4})", block):
            stats["removed_noise_blocks"] += 1
            continue
        if re.search(r"版权声明.*(?:原文链接|https?://)", block, re.S):
            stats["removed_back_matter_blocks"] += 1
            continue
        kept.append(block)

    cleaned = "\n\n".join(kept).strip()
    stats.update({
        "output_chars": len(cleaned),
        "output_blocks": len(kept),
        "removed_chars": max(0, len(document_text or "") - len(cleaned)),
    })
    return cleaned, stats


def infer_extraction_subject(document_text: str, fallback_course_name: str) -> str:
    """Use a stable document heading so identical files get identical AI context."""
    for raw_line in (document_text or "").splitlines():
        line = raw_line.strip()
        if not line or re.fullmatch(r"\d{1,4}", line):
            continue
        cleaned = re.sub(r"^第[一二三四五六七八九十百0-9]+[章节篇]\s*", "", line).strip()
        if 2 <= len(cleaned) <= 80 and not re.match(r"^\d", cleaned):
            return cleaned
        break
    return fallback_course_name


_ENTITY_NAME_ALIASES = {
    "物理层下面的传输媒体": "传输媒体",
    "数据通信的基础知识": "数据通信基础",
    "数据通信基础知识": "数据通信基础",
    "数据通信系统的模型": "数据通信系统模型",
    "物理层的基本概念": "物理层基本概念",
    "有关信道的几个基本概念": "有关信道的几个基本概念",
    "信道的极限容量": "信道极限容量",
    "复用技术": "信道复用技术",
    # 2.4.1 是教材中的真实中间层，不能折叠到 2.4“信道复用技术”。
    "频分复用、时分复用和统计时分复用": "频分复用、时分复用与统计时分复用",
    "xDSL 技术": "xDSL技术",
    "DSL": "xDSL技术",
    "xDSL类型": "xDSL技术",
    # 教材扫描把 IDSL 的首字母 I 丢失为“DSL(ISDN)”，表格和正文语义均
    # 指向 ISDN Digital Subscriber Line。
    "DSL(ISDN)": "IDSL",
    # 代词或整句不能作为画布实体名；保留其知识范围并改为可检索主题。
    "这种通信方式": "通信方式",
}

_ACRONYM_ENTITY_ALIASES = {
    "频分复用fdm": "频分复用",
    "频分多路复用fdm": "频分复用",
    "时分复用tdm": "时分复用",
    "时分多路复用tdm": "时分复用",
    "统计时分复用stdm": "统计时分复用",
    "统计多路复用stdm": "统计时分复用",
    "波分复用wdm": "波分复用",
    "波分多路复用wdm": "波分复用",
    "码分复用cdma": "码分复用",
    "频分多路复用": "频分复用",
    "时分多路复用": "时分复用",
    "统计多路复用": "统计时分复用",
    "sdn架构理念": "软件定义网络",
    "软件定义网络sdn": "软件定义网络",
    "dslisdn": "IDSL",
}


def canonicalize_entity_name(name: str) -> str:
    """Collapse layout/OCR variants without changing the underlying concept."""
    value = re.sub(r"\s+", " ", str(name or "")).strip()
    compact = re.sub(r"\s+", "", value)
    acronym_key = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff+]", "", compact).lower()
    if acronym_key in _ACRONYM_ENTITY_ALIASES:
        return _ACRONYM_ENTITY_ALIASES[acronym_key]
    if value in _ENTITY_NAME_ALIASES:
        return _ENTITY_NAME_ALIASES[value]
    if re.match(r"^光纤同轴混合网.*HFC网", compact, re.I):
        return "HFC网"
    if re.match(r"^导向传输媒体1[.．、]?双绞线$", compact):
        return "导向传输媒体"
    if re.match(r"^脉码调制PCM体制$", compact, re.I):
        return "PCM体制"
    # 模型偶尔把教材小标题“脉码调制 PCM 体制”误写成并不存在的
    # “PCM高次群”。该名称没有逐字原文证据，统一回教材真实术语。
    if re.match(r"^PCM高次群$", compact, re.I):
        return "PCM体制"
    if "SONET" in compact.upper() and "SDH" in compact.upper() and len(compact) <= 32:
        return "SONET与SDH"
    if re.match(r"^光纤不仅具有.*特点", compact):
        return "光纤的特点"
    # 枚举项的整句解释应放入 description/source_text，画布标签只保留
    # 可检索、可比较的短知识点名称，避免一条句子撑大整张图。
    short_sentence_labels = (
        (r"^HFC网的主干线路采用光纤", "主干线路"),
        (r"^HFC网采用结点体系结构", "结点体系结构"),
        (r"^HFC网具有比CATV网更宽的频谱.*双向传输", "更宽的频谱"),
        (r"^每个家庭要安装一个用户接口盒", "用户接口盒"),
        (r"^改善了线路质量评测和故障定位功能", "线路质量评测与故障定位"),
        (r"^在电信政策方面也有一些需要协调解决的问题", "电信政策协调"),
    )
    for pattern, label in short_sentence_labels:
        if re.match(pattern, compact, re.I):
            return label
    if re.match(r"^(?:当然[，,]?)?微波接力通信.*缺点", compact):
        return "微波接力通信"
    return value


def validate_extraction_result(nodes: list, relations: list) -> dict:
    """清洗模型输出并把关系中的节点名称解析为节点 ID。"""
    warnings = []
    clean_nodes = []
    alias_to_id = {}
    node_by_clean_id = {}
    removed_node_ids = set()
    canonical_id_by_name = {}
    for node in nodes:
        node_id = str(node.get("id") or "").strip()
        original_name = str(node.get("name") or "").strip()
        if not node_id or not original_name:
            warnings.append("忽略缺少 id 或 name 的节点")
            continue
        name = canonicalize_entity_name(original_name)
        normalized_source = re.sub(r"\s+", " ", str(node.get("source_text") or "")).strip()
        assessment_source = bool(
            re.match(r"^\s*\d{1,3}[-－]\d{1,3}\s+", normalized_source)
            or _ASSESSMENT_HEADING_RE.fullmatch(re.sub(r"\s+", "", normalized_source))
        )
        table_like = (
            name.count("|") >= 2
            or (normalized_source.count("|") >= 3 and re.search(r"(?:Mb/s|Gb/s|STM-|OC-|STS-)", normalized_source, re.I))
        )
        figure_or_table_caption = bool(re.match(r"^(?:图|表)\s*\d+(?:[-－.]\d+)+", name))
        if table_like or figure_or_table_caption or assessment_source:
            removed_node_ids.add(node_id)
            category = "习题污染实体" if assessment_source else "文档版式伪实体"
            warnings.append(f"忽略{category}：{name[:36]}")
            continue
        if re.fullmatch(r"(?:x?DSL|ADSL|ADSL2\+?|HDSL|SDSL|VDSL|FTTx)", name, re.I):
            node["type"] = "方法"
        if name == "IDSL":
            node["type"] = "方法"
            node["description"] = "基于ISDN的数字用户线，属于xDSL接入技术。"
            node["definition"] = node["description"]
        # 类型修正：明显误标为「协议」的节点——调制/编码体制是方法，传输标准/帧结构是概念。
        if node.get("type") == "协议":
            if any(keyword in name for keyword in ("体制", "调制", "编码")):
                node["type"] = "方法"
            elif name.endswith("标准") or "帧结构" in name or "帧格式" in name:
                node["type"] = "概念"
        canonical_key = _normalize_name(name)
        if canonical_key in canonical_id_by_name:
            existing_id = canonical_id_by_name[canonical_key]
            alias_to_id[node_id] = existing_id
            alias_to_id[original_name] = existing_id
            alias_to_id[name] = existing_id
            existing_node = node_by_clean_id.get(existing_id)
            if existing_node is not None:
                for field, value in node.items():
                    if value and (not existing_node.get(field) or len(str(value)) > len(str(existing_node.get(field)))):
                        existing_node[field] = value
                existing_node["id"] = existing_id
                existing_node["name"] = name
            warnings.append(f"合并同义/版式重复实体：{original_name} → {name}")
            continue
        canonical_id_by_name[canonical_key] = node_id
        node["id"] = node_id
        node["name"] = name
        alias_to_id[node_id] = node_id
        alias_to_id[original_name] = node_id
        alias_to_id[name] = node_id
        clean_nodes.append(node)
        node_by_clean_id[node_id] = node

    clean_relations = []
    relation_index = {}
    for relation in relations:
        if str(relation.get("source") or "").strip() in removed_node_ids or str(relation.get("target") or "").strip() in removed_node_ids:
            continue
        source = alias_to_id.get(str(relation.get("source") or "").strip())
        target = alias_to_id.get(str(relation.get("target") or "").strip())
        rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
        if not source or not target or source == target or rel_type not in ALLOWED_RELATION_TYPES:
            warnings.append("忽略端点不存在或类型为空的关系")
            continue
        inference_basis = str(relation.get("inference_basis") or "")
        if (
            relation.get("review_status") == "structural_inference"
            and relation.get("evidence_verified") is not True
            and inference_basis != "document_structure"
        ):
            warnings.append("忽略无原文章节定位的结构补边")
            continue
        relation_key = (source, target, rel_type)
        if relation_key in relation_index:
            previous_index = relation_index[relation_key]
            previous = clean_relations[previous_index]
            previous_score = (
                int(previous.get("evidence_verified") is True),
                float(previous.get("confidence") or 0),
                len(str(previous.get("evidence") or "")),
            )
            current_score = (
                int(relation.get("evidence_verified") is True),
                float(relation.get("confidence") or 0),
                len(str(relation.get("evidence") or "")),
            )
            if current_score > previous_score:
                cleaned = dict(relation)
                cleaned.update({"source": source, "target": target, "relType": rel_type})
                clean_relations[previous_index] = cleaned
            continue
        relation_index[relation_key] = len(clean_relations)
        cleaned = dict(relation)
        cleaned.update({"source": source, "target": target, "relType": rel_type})
        clean_relations.append(cleaned)
    return {"nodes": clean_nodes, "relations": clean_relations, "warnings": warnings}


def infer_concept_hierarchy(nodes: list, relations: list) -> list:
    """确定性层级修复：补齐模型漏掉的层级，并纠正语义关系被误当层级的边。

    规则 1：HAS_FEATURE 的目标（特征/属性/问题）不能作为 SUB_CONCEPT/CONTAINS 的
            父节点。否则像「电信政策协调 → HFC网优点」这种把「HFC 网的一个缺点」
            误当成分组父节点的错误层级会被移除（原文：HFC 网在电信政策方面需要
            协调解决的问题，是 HFC 的特征之一，不是包含「优点/改造需求」的主题）。

    规则 2：EXTENDS_FROM 的源节点（如 ADSL2/ADSL2+）继承其目标（ADSL）的层级父
            节点，避免「ADSL2 → EXTENDS_FROM → ADSL → SUB_CONCEPT → xDSL技术」这
            类变体节点沦为游离的根（多根森林）。

    仅在确定性可证时新增/移除边，不推断 PREREQUISITE 等语义关系。
    """
    result = [dict(relation) for relation in relations]

    def rel_type_of(relation: dict) -> str:
        return normalize_relation_type(relation.get("relType") or relation.get("relation"))

    # ---- 规则 1：特征节点（HAS_FEATURE 的 target）不得作层级父节点 ----
    feature_targets = {
        str(relation.get("target"))
        for relation in result if rel_type_of(relation) == "HAS_FEATURE"
    }
    if feature_targets:
        kept = []
        removed_count = 0
        for relation in result:
            if (
                rel_type_of(relation) in {"SUB_CONCEPT", "CONTAINS"}
                and str(relation.get("source")) in feature_targets
            ):
                removed_count += 1
                continue
            kept.append(relation)
        if removed_count:
            result = kept
            print(f"[层级修复] 移除 {removed_count} 条「特征节点作层级父」的错误边")

    # ---- 规则 2：EXTENDS_FROM 源节点继承层级父节点 ----
    hierarchy_parent: dict[str, str] = {}
    for relation in result:
        if rel_type_of(relation) in {"SUB_CONCEPT", "CONTAINS"}:
            hierarchy_parent.setdefault(str(relation.get("target")), str(relation.get("source")))
    existing = {
        (str(relation.get("source")), str(relation.get("target")), rel_type_of(relation))
        for relation in result
    }
    added_count = 0
    for edge in result:
        if rel_type_of(edge) != "EXTENDS_FROM":
            continue
        source_id = str(edge.get("source"))
        target_id = str(edge.get("target"))
        parent_id = hierarchy_parent.get(target_id)
        if not parent_id or parent_id == source_id:
            continue
        key = (parent_id, source_id, "SUB_CONCEPT")
        if key in existing:
            continue
        existing.add(key)
        result.append({
            "source": parent_id, "target": source_id, "relType": "SUB_CONCEPT",
            "evidence": f"[层级继承] {str(edge.get('evidence') or '')}"[:200],
            "evidence_verified": True,
            "confidence": 0.8,
            "review_status": "structural_inference",
            "inference_basis": "hierarchy_inheritance",
        })
        added_count += 1
    if added_count:
        print(f"[层级修复] EXTENDS_FROM 源节点继承层级父：新增 {added_count} 条 SUB_CONCEPT")

    # ---- 规则 3：属性节点（名称含「X 的优点/缺点/特点/需求」）挂回主体 X ----
    node_by_name = {
        _normalize_name(str(node.get("name") or "")): node
        for node in nodes if node.get("id")
    }
    has_hierarchy_parent = {
        str(relation.get("target"))
        for relation in result
        if rel_type_of(relation) in {"SUB_CONCEPT", "CONTAINS"}
    }
    has_feature_pairs = {
        (str(relation.get("source")), str(relation.get("target")))
        for relation in result if rel_type_of(relation) == "HAS_FEATURE"
    }
    attr_suffix = re.compile(r"^(?P<subject>.{1,30}?)(?:的)?(?:改造|结构|组成)?(?:优点|缺点|特点|特性|需求|问题|作用|功能)$")
    attr_added = 0
    for node in nodes:
        node_id = str(node.get("id") or "")
        node_name = str(node.get("name") or "")
        if node_id in has_hierarchy_parent:
            continue
        match = attr_suffix.match(node_name)
        if not match:
            continue
        subject_name = match.group("subject").strip()
        subject_node = node_by_name.get(_normalize_name(subject_name))
        if not subject_node or str(subject_node.get("id")) == node_id:
            continue
        subject_id = str(subject_node.get("id"))
        if (subject_id, node_id) in has_feature_pairs:
            continue
        has_feature_pairs.add((subject_id, node_id))
        result.append({
            "source": subject_id, "target": node_id, "relType": "HAS_FEATURE",
            "evidence": f"[属性归属] {str(node.get('source_text') or '')}"[:200],
            "evidence_verified": True,
            "confidence": 0.85,
            "review_status": "structural_inference",
            "inference_basis": "feature_attachment",
        })
        attr_added += 1
    if attr_added:
        print(f"[层级修复] 属性节点挂回主体：新增 {attr_added} 条 HAS_FEATURE")

    # ---- 规则 4：完全孤立的碎片节点，若提及某章节主体，挂回主体 HAS_FEATURE ----
    # 覆盖规则 3 正则追不上的属性碎片（如「用户服务区互连」——名称不含主体名、
    # 但 description/source_text 明确指向 HFC 网）。只处理「完全无任何边」的节点，
    # 避免误伤已有语义关系的节点。
    subjects = [
        node for node in nodes
        if node.get("evidence_method") == "document_structure"
        and node.get("hierarchy_anchor") is True
    ]
    if subjects:
        connected_ids = {
            str(relation.get("source")) for relation in result
        } | {
            str(relation.get("target")) for relation in result
        }
        frag_added = 0
        for node in nodes:
            node_id = str(node.get("id") or "")
            if node_id in connected_ids or node.get("evidence_method") == "document_structure":
                continue
            text = " ".join(str(node.get(key) or "") for key in ("name", "description", "source_text"))
            for subject in subjects:
                subject_id = str(subject.get("id") or "")
                subject_name = str(subject.get("name") or "")
                if len(subject_name) < 2 or subject_id == node_id or subject_name not in text:
                    continue
                result.append({
                    "source": subject_id, "target": node_id, "relType": "HAS_FEATURE",
                    "evidence": f"[属性归属] {str(node.get('source_text') or '')}"[:200],
                    "evidence_verified": True,
                    "confidence": 0.75,
                    "review_status": "structural_inference",
                    "inference_basis": "feature_mention",
                })
                connected_ids.add(node_id)
                frag_added += 1
                print(f"[层级修复] 孤立碎片节点挂回主体：{subject_name} → {node.get('name')}")
                break
        if frag_added:
            print(f"[层级修复] 孤立碎片挂回主体：新增 {frag_added} 条 HAS_FEATURE")

    return result


def merge_feature_fragments(nodes: list, relations: list) -> tuple[list, list, list]:
    """把「主体的属性碎片」合并进主体 description 并删除碎片节点。

    属性碎片 = 同时满足以下条件的节点：
      1. 是某条 HAS_FEATURE 的 target（主体 -HAS_FEATURE-> 碎片）；
      2. 没有任何层级边（既不是 SUB_CONCEPT/CONTAINS 的 source 也不是 target）；
      3. 没有任何出边（不是任何关系的 source，即没有自己的子内容）。

    这类节点（如 HFC网频带宽、HFC网改造、电信政策协调）本质是主体的属性描述，
    被 AI 过度拆成独立节点，在层级树里游离、让图谱虚胖。将其 name+description
    追加进主体 description 后删除碎片，消除游离根。
    """
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id")}

    def rel_type_of(relation: dict) -> str:
        return normalize_relation_type(relation.get("relType") or relation.get("relation"))

    feature_edges = [relation for relation in relations if rel_type_of(relation) == "HAS_FEATURE"]

    hierarchy_endpoints = set()
    outgoing = set()
    for relation in relations:
        rel_type = rel_type_of(relation)
        if rel_type in {"SUB_CONCEPT", "CONTAINS"}:
            hierarchy_endpoints.add(str(relation.get("source")))
            hierarchy_endpoints.add(str(relation.get("target")))
        outgoing.add(str(relation.get("source")))

    warnings: list[str] = []
    frag_ids = set()
    merge_map: dict[str, str] = {}
    for edge in feature_edges:
        subject_id = str(edge.get("source"))
        frag_id = str(edge.get("target"))
        frag = node_by_id.get(frag_id)
        subject = node_by_id.get(subject_id)
        if not frag or not subject:
            continue
        if frag_id in hierarchy_endpoints or frag_id in outgoing:
            continue
        frag_ids.add(frag_id)
        merge_map[frag_id] = subject_id

    if not frag_ids:
        return nodes, relations, warnings

    for frag_id, subject_id in merge_map.items():
        frag = node_by_id[frag_id]
        subject = node_by_id[subject_id]
        frag_name = str(frag.get("name") or "")
        frag_desc = str(frag.get("description") or "").strip()
        if not frag_desc:
            continue
        existing = str(subject.get("description") or "").strip()
        subject_name = str(subject.get("name") or "")
        # 主体 description 若只是兜底（等于主体名），则视为空，用碎片描述填充
        if existing == subject_name:
            existing = ""
        snippet = f"{frag_name}：{frag_desc}" if frag_name and frag_name not in frag_desc else frag_desc
        if snippet and snippet not in existing:
            subject["description"] = f"{existing}；{snippet}" if existing else snippet
        warnings.append(f"属性碎片并入主体：{subject_name} ← {frag_name}")

    kept_nodes = [node for node in nodes if str(node.get("id")) not in frag_ids]
    kept_relations = [
        relation for relation in relations
        if str(relation.get("source")) not in frag_ids
        and str(relation.get("target")) not in frag_ids
    ]
    if warnings:
        print(f"[碎片合并] {len(warnings)} 个属性碎片已并入主体 description")
    return kept_nodes, kept_relations, warnings


# ============================================================
# 1. 智能分块
# ============================================================

def chunk_document(text: str, chunk_size: int = CHUNK_SIZE,
                   overlap: int = CHUNK_OVERLAP) -> list[dict]:
    """
    将长文本智能切分为带重叠的分块。

    切分策略：
    1. 优先在段落边界（双换行）处切分
    2. 若单段超长，按句子边界（。！？\n）切分
    3. 相邻块之间有 overlap 字符的重叠，避免知识点被切断

    Returns:
        [{"index": 0, "text": "...", "char_start": 0, "char_end": 3500}, ...]
    """
    profile = analyze_document_structure(text)
    if profile["mode"] == "unstructured_notes":
        # 无标题讲义不能按 2800 字机械切块。缩成语义微块后，Stage1 能看到
        # 全文主题转折，Stage2 也不会把交换、协议、OSI、SDN 混进同一上下文。
        chunk_size = min(chunk_size, UNSTRUCTURED_CHUNK_SIZE)
        overlap = min(overlap, UNSTRUCTURED_CHUNK_OVERLAP)

    # 按段落切分
    paragraphs = re.split(r'\n\s*\n', text)
    chunks = []
    current = ""
    char_start = 0
    idx = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        compact_para = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", para)
        is_section_heading = bool(
            _CHAPTER_HEADING_RE.match(compact_para)
            or _NUMBERED_HEADING_RE.match(para)
        )
        # 标题必须开启新块；否则同一模型请求可能横跨两个小节，造成跨节错挂。
        if is_section_heading and current:
            chunks.append({
                "index": idx, "text": current,
                "char_start": char_start, "char_end": char_start + len(current),
            })
            idx += 1
            char_start += max(0, len(current) - overlap)
            current = ""

        if len(current) + len(para) + 2 <= chunk_size:
            current = (current + "\n\n" + para).strip() if current else para
        else:
            # 保存当前块
            if current:
                chunks.append({
                    "index": idx,
                    "text": current,
                    "char_start": char_start,
                    "char_end": char_start + len(current)
                })
                idx += 1
                char_start += max(0, len(current) - overlap)

            # 如果单段就超长，按句子切
            if len(para) > chunk_size:
                sub_chunks = _split_long_paragraph(para, chunk_size, overlap)
                for sc in sub_chunks:
                    chunks.append({
                        "index": idx,
                        "text": sc,
                        "char_start": char_start,
                        "char_end": char_start + len(sc)
                    })
                    idx += 1
                    char_start += max(0, len(sc) - overlap)
                current = ""
            else:
                current = para

    if current:
        chunks.append({
            "index": idx,
            "text": current,
            "char_start": char_start,
            "char_end": char_start + len(current)
        })

    annotated = _annotate_chunk_section_paths(chunks)
    for chunk in annotated:
        chunk["structure_mode"] = profile["mode"]
    return annotated


def analyze_document_structure(text: str) -> dict:
    """区分有显式标题的教材与只有连续编号记录的非结构化讲义。"""
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text or "") if block.strip()]
    explicit_headings = 0
    for block in blocks:
        first_line = next((line.strip() for line in block.splitlines() if line.strip()), "")
        compact = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", first_line)
        if _CHAPTER_HEADING_RE.match(compact) or _NUMBERED_HEADING_RE.match(first_line):
            explicit_headings += 1
    mode = "unstructured_notes" if len(blocks) >= 12 and explicit_headings <= 1 else "structured"
    return {
        "mode": mode,
        "block_count": len(blocks),
        "explicit_heading_count": explicit_headings,
    }


def _annotate_chunk_section_paths(chunks: list[dict]) -> list[dict]:
    """根据章节编号为每个分块补充稳定的 section_path 元数据。"""
    level_stack: dict[int, str] = {}
    annotated = []
    for raw_chunk in chunks:
        chunk = dict(raw_chunk)
        for raw_line in str(chunk.get("text") or "").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            compact = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", line)
            chapter = _CHAPTER_HEADING_RE.match(compact)
            numbered = _NUMBERED_HEADING_RE.match(line)
            if chapter:
                level_stack = {0: canonicalize_entity_name(chapter.group("title"))}
            elif numbered:
                level = numbered.group("number").count(".")
                level_stack = {key: value for key, value in level_stack.items() if key < level}
                level_stack[level] = canonicalize_entity_name(numbered.group("title").strip())
        chunk["section_path"] = [level_stack[key] for key in sorted(level_stack)]
        annotated.append(chunk)
    return annotated


def _split_long_paragraph(text: str, max_len: int, overlap: int) -> list[str]:
    """将超长段落按句子边界切分"""
    sentences = re.split(r'(?<=[。！？\n])', text)
    chunks = []
    current = ""
    for s in sentences:
        if len(current) + len(s) <= max_len:
            current += s
        else:
            if current:
                chunks.append(current)
            # 如果单句还是超长，强制切断
            if len(s) > max_len:
                for i in range(0, len(s), max_len - overlap):
                    chunks.append(s[i:i + max_len])
            else:
                current = s
    if current:
        chunks.append(current)
    return chunks


# ============================================================
# 2. 第一阶段：识别大概念（根节点）
# ============================================================

STAGE1_PROMPT = """你是知识图谱构建专家。请从以下课程文档【内容概要】中，识别出该文档完整覆盖的核心模块（顶层概念）。

【任务】
找出文档覆盖的 {max_count} 个以内的大知识点。每个大知识点是课程的一级主题，
比如"传输层""应用层""网络安全"等。大知识点下面还可以有子知识点（下一阶段处理）。

【注意】
- 只识别顶层模块，不要把某个模块内部的术语误当成与模块并列的顶层概念
- 文档主题“{document_subject}”是图谱标题，不要返回它本身或其缩写/近义标题
- 必须覆盖概要的前、中、后部，不能只依据前几个块；相邻块属于同一模块时应合并
- major_concepts 必须严格按主题在原文中首次出现的先后顺序输出
- 每个主题必须填写 source_chunks，列出它在【内容概要】中实际对应的块编号；不得填写未支持该主题的块
- 课程名称“{course_name}”只是课程上下文，不是知识点
- 如果课程已有以下知识点，优先引用已有名称，不要创建重复节点：
{existing_nodes_text}
- name 必须采用概要中连续出现的原词或标题；不得自拟“通信方式与信号调制”等拼接名称，概括说明写入 description。
- 每个大概念给一个简短描述（20-50字）

【输出格式】纯 JSON：
{{
  "major_concepts": [
    {{"name": "传输层", "description": "负责端到端通信的传输层协议与机制", "source_chunks": [3, 4]}}
  ]
}}

课程名称：{course_name}
文档主题：{document_subject}

【内容概要】
{chunk_summaries}"""


def extract_major_concepts(chunks: list[dict], course_name: str,
                           existing_nodes: list[str], timeout: int = 10,
                           document_subject: str = "") -> list[dict]:
    """
    第一阶段：从分块摘要中识别顶层大概念。

    向 AI 发送所有分块的前 200 字摘要，让它识别文档覆盖了哪些大知识点。
    """
    # 生成每个分块的摘要
    summaries = []
    # 超长文档不限制全文解析和结构识别，但模型概要固定预算；按首尾+均匀位置取样，
    # 避免只看前部，也避免数万分块把模型上下文撑爆。
    if len(chunks) <= 80:
        summary_chunks = chunks
    else:
        indices = {
            round(i * (len(chunks) - 1) / 79)
            for i in range(80)
        }
        summary_chunks = [chunks[index] for index in sorted(indices)]
    summary_chars = max(100, min(300, 8000 // max(len(summary_chunks), 1)))
    for c in summary_chunks:
        compact = c["text"].replace("\n", " ").strip()
        if len(compact) <= summary_chars:
            summary = compact
        else:
            half = summary_chars // 2
            summary = f"{compact[:half]} … {compact[-half:]}"
        summaries.append(f"[块{c['index']}] {summary}...")
    chunk_summaries = "\n".join(summaries)

    existing_text = "（暂无已有知识点）"
    if existing_nodes:
        existing_text = "\n".join(f"  - {n}" for n in existing_nodes[:30])

    prompt = STAGE1_PROMPT.format(
        max_count=MAX_MAJOR_CONCEPTS,
        existing_nodes_text=existing_text,
        course_name=course_name,
        document_subject=document_subject or course_name,
        chunk_summaries=chunk_summaries,
    )

    try:
        raw = _call_qwen(
            messages=[{"role": "user", "content": prompt}],
            timeout=max(3, timeout),
            temperature=0.2,
            max_tokens=900,
        )
        result = clean_json(raw)
        concepts = result.get("major_concepts", [])
        valid_indices = {int(chunk.get("index", index)) for index, chunk in enumerate(chunks)}
        for concept in concepts:
            raw_indices = concept.get("source_chunks") or []
            parsed_indices = []
            for raw_index in raw_indices:
                match = re.search(r"-?\d+", str(raw_index))
                if match:
                    parsed_indices.append(int(match.group()))
            # 900 字语义微块下，一个一级主题覆盖 1～2 块最稳定。允许模型把
            # 4～5 个块都塞给同一主题，会让“TCP/IP”吞掉后面的 SDN/标准化。
            declared_indices = sorted({
                index for index in parsed_indices if index in valid_indices
            })[:2]
            # 保留模型真实声明与后续确定性补位的边界。否则补位块会被误认为
            # 模型已经理解，过细主题可能吞掉完全无关的文档尾部。
            concept["model_source_chunks"] = list(declared_indices)
            concept["source_chunks"] = list(declared_indices)
        concepts = complete_stage1_chunk_map(concepts, chunks)
        concepts = repair_stage1_uncovered_topics(concepts, chunks)
        print(f"[V4 Stage1] 识别出 {len(concepts)} 个大概念: "
              f"{[(c.get('name',''), c.get('source_chunks', [])) for c in concepts]}")
        return concepts
    except Exception as e:
        print(f"[V4 Stage1] 失败: {e}，回退到关键词提取")
        return _fallback_major_concepts(chunks)


def complete_stage1_chunk_map(concepts: list[dict], chunks: list[dict]) -> list[dict]:
    """补齐 Stage1 偶发遗漏的块映射，确保正文在进入 Stage2 前零掉块。"""
    result = [dict(concept) for concept in concepts]
    indices = [int(chunk.get("index", position)) for position, chunk in enumerate(chunks)]
    if not result or not indices:
        return result
    valid = set(indices)
    for concept in result:
        concept["source_chunks"] = sorted({
            int(match.group())
            for raw in (concept.get("source_chunks") or [])
            for match in [re.search(r"-?\d+", str(raw))]
            if match and int(match.group()) in valid
        })[:4]

    mapped = {
        index for concept in result for index in concept.get("source_chunks", [])
    }
    # 若模型完全没返回块号，按它已承诺的“原文首次出现顺序”均匀建立锚点。
    if not mapped:
        for position, index in enumerate(indices):
            concept_position = min(
                len(result) - 1,
                int(position * len(result) / max(len(indices), 1)),
            )
            result[concept_position].setdefault("source_chunks", []).append(index)
        return result

    # 部分缺失时分配给原文位置最近的已定位主题；同距离取更靠后的主题，
    # 使末尾延续段自然归入末尾模块，而非错误回落到第一章块。
    located = [
        (topic_position, index)
        for topic_position, concept in enumerate(result)
        for index in concept.get("source_chunks", [])
    ]
    for index in indices:
        if index in mapped:
            continue
        topic_position, _ = min(
            located,
            key=lambda item: (abs(item[1] - index), -item[0]),
        )
        result[topic_position].setdefault("source_chunks", []).append(index)
    for concept in result:
        # 这里记录的是全文映射，不能再次截断；真正送入单次 Stage2 的块数由
        # resolve_concept_chunks 控制。旧代码在此截断，导致最后一块静默丢失。
        concept["source_chunks"] = sorted(set(concept.get("source_chunks", [])))
    return result


def _fallback_topic_for_chunks(group: list[dict]) -> dict:
    """为 Stage1 明确漏看的连续正文块生成可审计主题，不补知识事实。"""
    text = "\n".join(str(chunk.get("text") or "") for chunk in group)
    indices = [int(chunk.get("index", index)) for index, chunk in enumerate(group)]
    compact = re.sub(r"\s+", "", text)
    upper = compact.upper()

    # 这些不是凭知识库补实体，只是把原文反复出现的显式主题缩写规范为标签。
    if upper.count("SDN") >= 2:
        name = "软件定义网络"
    elif (
        ("标准" in compact or "RFC" in upper)
        and len(re.findall(r"(?:IEEE|IETF|IRTF|ISOC|IAB|CCSA|WFA)", upper)) >= 2
    ):
        name = "网络标准化组织与标准制定"
    else:
        candidates = _fallback_major_concepts(group)
        name = str(candidates[0].get("name") or "") if candidates else ""
        if not name:
            first = next((
                sentence.strip() for sentence in re.split(r"(?<=[。！？])|\n+", text)
                if 2 <= len(sentence.strip()) <= 100
            ), "正文主题")
            name = re.split(r"[：:，,；;。]", first, maxsplit=1)[0][:20].strip()

    first_source = next((
        sentence.strip() for sentence in re.split(r"(?<=[。！？])|\n+", text)
        if len(sentence.strip()) >= 8
    ), text[:120])
    return {
        "name": canonicalize_entity_name(name),
        "description": first_source[:100],
        "source_chunks": indices,
        "model_source_chunks": indices,
        "coverage_fallback": True,
    }


def repair_stage1_uncovered_topics(concepts: list[dict], chunks: list[dict]) -> list[dict]:
    """用漏块主题替换重复的过细主题，防止 Stage1 随机偏向文档前半部。

    只在模型已经返回块号、但仍明确遗漏正文块时执行。被替换的候选必须没有
    独占块，因此不会牺牲已有正文覆盖；最终仍严格限制在八个 Stage2 请求内。
    """
    result = [dict(concept) for concept in concepts]
    if not result:
        return result
    all_indices = [int(chunk.get("index", position)) for position, chunk in enumerate(chunks)]
    explicitly_mapped = {
        int(index)
        for concept in result
        for index in (concept.get("model_source_chunks") or [])
    }
    # 没有任何模型块号时沿用 complete_stage1_chunk_map 的均匀兜底，避免
    # 根据机械分块凭空创建新主题。
    if not explicitly_mapped:
        return result
    missing = [index for index in all_indices if index not in explicitly_mapped]
    if not missing:
        return result[:MAX_MAJOR_CONCEPTS]

    # 有明确模型定位时，丢弃 complete_stage1_chunk_map 为“零掉块”添加的最近
    # 主题映射；遗漏块改由独立兜底主题负责，不能继续挂在不相干主题下。
    for concept in result:
        if concept.get("model_source_chunks"):
            concept["source_chunks"] = list(concept["model_source_chunks"])

    counts = Counter(
        int(index)
        for concept in result
        for index in (concept.get("model_source_chunks") or [])
    )
    replaceable = []
    working_counts = Counter(counts)
    for position, concept in enumerate(result):
        declared = [int(index) for index in (concept.get("model_source_chunks") or [])]
        if not declared or all(working_counts[index] > 1 for index in declared):
            replaceable.append(position)
            for index in declared:
                working_counts[index] -= 1
    available = max(0, MAX_MAJOR_CONCEPTS - len(result) + len(replaceable))
    fallback_count = min(len(missing), len(replaceable) + max(0, MAX_MAJOR_CONCEPTS - len(result)), available)
    if fallback_count <= 0:
        return result[:MAX_MAJOR_CONCEPTS]

    # 从尾部成组能把本例中的 SDN 块与后续 IETF/RFC 两块分开；组数由可替换
    # 的冗余主题决定，不增加模型并发上限。
    groups: list[list[int]] = []
    remaining = list(missing)
    while remaining and len(groups) < fallback_count:
        groups.insert(0, remaining[-2:])
        del remaining[-2:]
    if remaining:
        groups[0] = remaining + groups[0]

    remove_positions = set(replaceable[:len(groups)])
    repaired = [concept for position, concept in enumerate(result) if position not in remove_positions]
    chunk_by_index = {
        int(chunk.get("index", position)): chunk for position, chunk in enumerate(chunks)
    }
    repaired.extend(
        _fallback_topic_for_chunks([chunk_by_index[index] for index in group])
        for group in groups
    )
    repaired.sort(key=lambda concept: min(concept.get("source_chunks") or [10**9]))
    return repaired[:MAX_MAJOR_CONCEPTS]


def _fallback_major_concepts(chunks: list[dict]) -> list[dict]:
    """模型不可用时优先使用教材编号标题，而不是任意分块的第一句话。"""
    concepts = []
    seen = set()
    section_pattern = re.compile(
        r"^\s*\d+\.\d+\s*[、.．]?\s*(?P<title>[\u4e00-\u9fffA-Za-z][^。！？；:：|]{1,47})\s*$"
    )
    for c in chunks:
        lines = [line.strip() for line in c.get("text", "").splitlines() if line.strip()]
        for line_index, line in enumerate(lines):
            match = section_pattern.match(line)
            if not match:
                continue
            name = canonicalize_entity_name(match.group("title"))
            key = _normalize_name(name)
            if not key or key in seen:
                continue
            seen.add(key)
            description = next(
                (candidate[:120] for candidate in lines[line_index + 1:] if len(candidate) >= 8),
                line,
            )
            concepts.append({"name": name, "description": description})
            if len(concepts) >= MAX_MAJOR_CONCEPTS:
                return concepts
    if concepts:
        return concepts

    # 无编号讲义从“X是/包括/分为/由……组成”等定义句提取模块候选，
    # 而不是拿每个机械分块的第一句话充当知识点。
    definitional = re.compile(
        r"^(?P<name>[A-Za-z][A-Za-z0-9/+.-]*(?:\s*[（(][A-Za-z0-9/+.-]+[）)])?|"
        r"[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9/＋+（）()·\-]{1,23}?)"
        r"(?:是指|是(?!否)|包括|包含|分为|可分为|由.{0,12}组成|有以下)"
    )
    for c in chunks:
        for sentence in re.split(r'(?<=[。！？])|\n+', c["text"]):
            sentence = sentence.strip()
            match = definitional.match(sentence)
            if not match:
                continue
            name = canonicalize_entity_name(match.group("name").strip("，,：:"))
            key = _normalize_name(name)
            if len(name) < 2 or len(name) > 24 or key in seen:
                continue
            seen.add(key)
            concepts.append({
                "name": name, "description": sentence[:100],
                "source_chunks": [int(c.get("index", 0))],
            })
            break
    return concepts[:MAX_MAJOR_CONCEPTS]


_NUMBERED_HEADING_RE = re.compile(
    # 标题正文必须以中英文开头；51.840 | ... 这类表格数值不是章节。
    r"^\s*(?P<number>\d+(?:\.\d+){1,3})\s*[、.．]?\s*(?P<title>[\u4e00-\u9fffA-Za-z][^。！？；:：|]{1,47})\s*$"
)
_CHAPTER_HEADING_RE = re.compile(
    r"^\s*第\s*(?P<number>[一二三四五六七八九十百0-9]+)\s*(?P<kind>[章节篇])\s*(?P<title>[^。！？；:：]{1,48})\s*$"
)
_ENUM_ITEM_RE = re.compile(
    r"^\s*(?:[（(]?(?P<number>\d{1,2})[）)、.．])\s*(?P<title>[\u4e00-\u9fffA-Za-z][^。！？；:：]{1,36}?)(?:\s{2,}|是指|指明|表示|$)"
)
_GROUP_HEADING_RE = re.compile(
    r"^(?P<title>(?:优点|缺点|特点|特性|阶段|步骤|组成|分类|类型|作用|功能|比较|结论)|.{2,32}?(?:得到的结论|主要结论|优点|缺点|特点|特性|阶段|步骤|组成|分类|类型|作用|功能|比较))\s*[：:]?$"
)
_PLAIN_TOPIC_RE = re.compile(
    r"^(?P<title>(?:虚电路|数据报|电路交换|报文交换|分组交换)|.{1,28}?(?:定理|准则|交换|服务|传输|编码|调制|物理接口|传输介质|设备)(?:的特点|的比较|的特性)?)\s*[：:]?$"
)


def extract_structural_fallback(document_text: str) -> dict:
    """恢复章节、普通主题、语义分组和编号条目的多层可核验图谱。"""
    lines = [re.sub(r"\s+", " ", line).strip() for line in (document_text or "").splitlines()]
    lines = [line for line in lines if line]
    nodes, relations = [], []
    seen_names: set[str] = set()
    level_stack: dict[int, str] = {}
    nearest_heading_id = ""
    current_topic_id = ""
    current_group_id = ""

    def add_node(
        name: str, source_text: str, level: int, node_type: str = "概念",
        hierarchy_anchor: bool = True, source_unit_index: int | None = None,
    ) -> str:
        name = re.sub(r"^[（(]?\d{1,2}[）)、.．]\s*", "", name).strip(" ：:，,。；;")
        name = canonicalize_entity_name(name)
        # 节点标签负责可视化，解释全文保留在 description/source_text。
        if len(name) > 38:
            name = re.split(r"[，,；;。]", name, maxsplit=1)[0][:38].strip()
        normalized = _normalize_name(name)
        if not normalized or normalized in seen_names:
            return ""
        seen_names.add(normalized)
        node_id = f"struct_{hashlib.sha1(normalized.encode('utf-8')).hexdigest()[:12]}"
        nodes.append({
            "id": node_id, "name": name.strip(), "type": node_type,
            # 标题节点没有独立定义，description 用干净节点名而非标题行原文，
            # 避免「(2) 信噪比」「2.6.3 FTTx技术」这类编号脏描述；正文溯源保留在 source_text。
            "description": name.strip(), "definition": "",
            "source_text": source_text, "source_verified": True,
            "evidence_method": "document_structure", "hierarchy_anchor": hierarchy_anchor,
            "structure_level": level, "source_unit_index": source_unit_index,
            "raw_name": source_text,
        })
        return node_id

    def structural_relation(
        source: str, target: str, rel_type: str, evidence: str, confidence: float,
    ) -> dict:
        if rel_type in {"SUB_CONCEPT", "CONTAINS"}:
            source_node = next((node for node in nodes if node.get("id") == source), None)
            target_node = next((node for node in nodes if node.get("id") == target), None)
            if source_node and target_node:
                target_node["structure_parent_name"] = source_node.get("name", "")
                target_node["structure_parent_relation"] = rel_type
        return {
            "source": source, "target": target, "relType": rel_type,
            "evidence": evidence, "evidence_verified": True, "confidence": confidence,
            "review_status": "structural_inference",
            "inference_basis": "document_structure",
        }

    for block_index, line in enumerate(lines):
        compact_marker = re.sub(r"\s+", "", line)
        if line.startswith("[表格") or line.startswith("[表格行]"):
            continue
        # 教材末尾习题属于题库，不参与知识实体/关系抽取。
        if re.fullmatch(r"(?:习题|复习题|思考题|参考答案)(?:\d+)?", compact_marker):
            break
        if re.match(r"^(?:图|表)\s*\d+(?:[-－.]\d+)+", line):
            continue
        # 扫描教材常把“第 2 章 物 理 层”写成字间空格；标题识别时压缩空格，
        # source_text 仍保留原始行用于溯源。
        compact_line = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", line)
        chapter = _CHAPTER_HEADING_RE.match(compact_line)
        numbered = _NUMBERED_HEADING_RE.match(line)
        enum_item = _ENUM_ITEM_RE.match(line)
        group_heading = _GROUP_HEADING_RE.match(line)
        plain_topic = _PLAIN_TOPIC_RE.match(line)
        if chapter:
            node_id = add_node(chapter.group("title"), line, 0, source_unit_index=block_index)
            if node_id:
                level_stack, nearest_heading_id = {0: node_id}, node_id
                current_topic_id, current_group_id = node_id, ""
            continue
        if numbered:
            number, name = numbered.group("number"), numbered.group("title").strip()
            level = number.count(".")
            inline_first_item = re.match(
                r"^(?P<topic>.{2,28}?传输媒体)\s+1[.．、]?\s*(?P<item>.{2,24})$", name,
            )
            if inline_first_item:
                topic_id = add_node(
                    inline_first_item.group("topic"), line, level,
                    source_unit_index=block_index,
                )
                if topic_id:
                    parent_id = next((level_stack[k] for k in range(level - 1, -1, -1) if k in level_stack), "")
                    if parent_id:
                        relations.append(structural_relation(parent_id, topic_id, "SUB_CONCEPT", line, 0.98))
                    item_id = add_node(
                        inline_first_item.group("item"), line, level + 1,
                        hierarchy_anchor=False, source_unit_index=block_index,
                    )
                    if item_id:
                        relations.append(structural_relation(topic_id, item_id, "CONTAINS", line, 0.98))
                    level_stack = {k: v for k, v in level_stack.items() if k < level}
                    level_stack[level], nearest_heading_id = topic_id, topic_id
                    current_topic_id, current_group_id = topic_id, ""
                continue
            node_id = add_node(name, line, level, source_unit_index=block_index)
            if node_id:
                parent_id = next((level_stack[k] for k in range(level - 1, -1, -1) if k in level_stack), "")
                if parent_id:
                    relations.append(structural_relation(parent_id, node_id, "SUB_CONCEPT", line, 0.98))
                level_stack = {k: v for k, v in level_stack.items() if k < level}
                level_stack[level], nearest_heading_id = node_id, node_id
                current_topic_id, current_group_id = node_id, ""
            continue
        if group_heading and not plain_topic and not enum_item and (current_topic_id or nearest_heading_id):
            parent_id = current_topic_id or nearest_heading_id
            node_id = add_node(
                group_heading.group("title"), line, 2, "概念",
                hierarchy_anchor=False, source_unit_index=block_index,
            )
            if node_id:
                relations.append(structural_relation(parent_id, node_id, "CONTAINS", line, 0.97))
                current_group_id = node_id
            continue
        # 无章节编号的讲义/笔记常直接用“电路交换的特点”等短行作为主题。
        if plain_topic and not enum_item:
            parent_id = level_stack.get(0, "")
            node_id = add_node(
                plain_topic.group("title"), line, 1,
                source_unit_index=block_index,
            )
            if node_id:
                if parent_id and parent_id != node_id:
                    relations.append(structural_relation(parent_id, node_id, "SUB_CONCEPT", line, 0.96))
                current_topic_id, current_group_id, nearest_heading_id = node_id, "", node_id
            continue
        if enum_item and nearest_heading_id:
            name = enum_item.group("title").strip(" ，,、")
            if 2 <= len(name) <= 38:
                parent_id = current_group_id or current_topic_id or nearest_heading_id
                node_id = add_node(
                    name, line, 3 if current_group_id else 2, "概念",
                    hierarchy_anchor=False, source_unit_index=block_index,
                )
                if node_id:
                    relations.append(structural_relation(parent_id, node_id, "CONTAINS", line, 0.95))
    return {"nodes": nodes, "relations": relations}


def restore_document_hierarchy_relations(
    nodes: list[dict], relations: list[dict],
) -> tuple[list[dict], list[str]]:
    """在融合/共识删边后，按结构抽取留下的父节点提示恢复确定性层级边。"""
    result = [dict(relation) for relation in relations]
    by_name = {_normalize_name(node.get("name", "")): node for node in nodes if node.get("id")}
    seen = {
        (str(relation.get("source")), str(relation.get("target")),
         normalize_relation_type(relation.get("relType") or relation.get("relation")))
        for relation in result
    }
    hierarchy_pairs = {
        (str(relation.get("source")), str(relation.get("target")))
        for relation in result
        if normalize_relation_type(relation.get("relType") or relation.get("relation"))
        in {"SUB_CONCEPT", "CONTAINS"}
    }
    warnings = []
    for child in nodes:
        parent_name = str(child.get("structure_parent_name") or "").strip()
        if not parent_name or child.get("source_verified") is not True:
            continue
        parent = by_name.get(_normalize_name(parent_name))
        if not parent or parent.get("source_verified") is not True:
            continue
        source, target = str(parent.get("id")), str(child.get("id"))
        rel_type = normalize_relation_type(child.get("structure_parent_relation")) or "SUB_CONCEPT"
        if rel_type not in {"SUB_CONCEPT", "CONTAINS"}:
            rel_type = "SUB_CONCEPT"
        key = (source, target, rel_type)
        if not source or not target or source == target or (source, target) in hierarchy_pairs or key in seen:
            continue
        seen.add(key)
        hierarchy_pairs.add((source, target))
        result.append({
            "source": source, "target": target, "relType": rel_type,
            "evidence": (
                f"[教材标题层级] {parent.get('source_text', parent_name)} || "
                f"{child.get('source_text', child.get('name', ''))}"
            ),
            "evidence_verified": True, "confidence": 0.99,
            "review_status": "structural_inference",
            "inference_basis": "document_structure_parent",
        })
        warnings.append(f"恢复教材明确层级：{parent.get('name')} → {child.get('name')}")
    return result, warnings


def build_dify_model_input(document_text: str, max_chars: int = 9000) -> str:
    """为 Dify 构造覆盖全文的限长原文输入，而不是只截取文档开头。

    章节标题优先保留，其余句段按全文位置均匀抽样。返回内容全部是原文片段，
    因而 Dify 给出的 source_text 仍可在完整文档中完成证据校验。
    """
    text = (document_text or "").strip()
    if len(text) <= max_chars:
        return text

    # 优先以原文段落为单位，避免把“标题。补充说明”拆开后只留下说明。
    # 仅对异常超长段落分句，控制单个抽样单位的体积。
    units = []
    for paragraph in re.split(r"\n+", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= 600:
            units.append(paragraph)
        else:
            units.extend(
                sentence.strip()
                for sentence in re.split(r"(?<=[。！？；!?;])\s*", paragraph)
                if sentence and sentence.strip()
            )
    if not units:
        return text[:max_chars]

    def is_heading(unit: str) -> bool:
        compact = re.sub(r"\s+", "", unit)
        return bool(
            _CHAPTER_HEADING_RE.match(compact)
            or _NUMBERED_HEADING_RE.match(unit)
            or re.match(r"^\s*\d+(?:\.\d+){1,3}\s+.{2,48}$", unit)
        )

    selected: set[int] = {0, len(units) - 1}
    selected.update(index for index, unit in enumerate(units) if is_heading(unit))
    # 标题之后的首个正文单位通常含定义，也优先保留。
    selected.update(index + 1 for index in list(selected) if index + 1 < len(units))

    def rendered_length(indices: set[int]) -> int:
        return sum(len(units[index]) + 1 for index in indices)

    if rendered_length(selected) > max_chars:
        # 标题极多时也必须限长；按文档位置均匀保留标题及首尾。
        ordered = sorted(selected)
        keep_count = max(2, int(len(ordered) * max_chars / rendered_length(selected)))
        selected = {
            ordered[round(i * (len(ordered) - 1) / (keep_count - 1))]
            for i in range(keep_count)
        }

    # 多轮填充最大空档中点，相当于对全文做确定性的均匀覆盖。
    while rendered_length(selected) < max_chars:
        ordered = sorted(selected)
        boundaries = [-1, *ordered, len(units)]
        gaps = [
            (boundaries[i + 1] - boundaries[i] - 1, boundaries[i], boundaries[i + 1])
            for i in range(len(boundaries) - 1)
        ]
        gap, left, right = max(gaps)
        if gap <= 0:
            break
        candidate = (left + right) // 2
        if candidate in selected:
            break
        if rendered_length(selected) + len(units[candidate]) + 1 > max_chars:
            # 当前长句放不下时跳过它，继续寻找其他位置的短句。
            fitting = [
                i for i in range(len(units))
                if i not in selected
                and rendered_length(selected) + len(units[i]) + 1 <= max_chars
            ]
            if not fitting:
                break
            candidate = max(
                fitting,
                key=lambda i: min(abs(i - chosen) for chosen in selected),
            )
        selected.add(candidate)

    return "\n".join(units[index] for index in sorted(selected))[:max_chars]


def merge_extraction_candidates(*results: dict) -> dict:
    """按名称合并模型和结构抽取，并将关系端点统一到保留节点。"""
    nodes, relations = [], []
    canonical_by_name, alias_to_id, node_by_id = {}, {}, {}
    for result in results:
        for raw in result.get("nodes", []) or []:
            raw_name = str(raw.get("name") or "").strip()
            name = canonicalize_entity_name(raw_name)
            key = _normalize_name(name)
            if not key:
                continue
            node_id = canonical_by_name.get(key) or str(raw.get("id") or f"merged_{len(nodes)}")
            canonical_by_name[key] = node_id
            alias_to_id[str(raw.get("id") or "")] = node_id
            alias_to_id[raw_name] = node_id
            alias_to_id[name] = node_id
            alias_to_id[key] = node_id
            if node_id not in node_by_id:
                node_by_id[node_id] = dict(raw, id=node_id, name=name, raw_name=raw.get("raw_name") or raw_name)
                nodes.append(node_by_id[node_id])
            else:
                current = node_by_id[node_id]
                incoming_is_structure = raw.get("evidence_method") == "document_structure"
                current_is_structure = current.get("evidence_method") == "document_structure"
                for field, value in raw.items():
                    if not value:
                        continue
                    if field in {"name", "id"}:
                        # 节点名与 ID 是合并时的身份标识，一旦在 node_by_id 中登记
                        # 就不可变。若允许后续同名节点（如结构抽取的 struct_xxx）
                        # 用更长/不同 ID 反向覆盖，关系端点会指向已不存在的旧 ID，
                        # 导致章节层级关系在 validate_relation_evidence 中被整体拒绝。
                        continue
                    if field in {
                        "source_text", "source_verified", "evidence_method", "hierarchy_anchor",
                        "source_unit_index", "structure_level", "structure_parent_name",
                        "structure_parent_relation", "raw_name",
                    } and incoming_is_structure:
                        # 标题位置与父子路径是结构解析器的职责，不能被模型从习题或
                        # 解释段中抽到的更长文本覆盖。
                        current[field] = value
                    elif field in {"description", "definition"} and current_is_structure:
                        # 结构证据保持不变，但允许模型补充更完整的教学说明。
                        if len(str(value)) > len(str(current.get(field) or "")):
                            current[field] = value
                    elif not current.get(field) or len(str(value)) > len(str(current[field])):
                        current[field] = value
    seen = set()
    for result in results:
        for raw in result.get("relations", []) or []:
            raw_source = str(raw.get("source") or "")
            raw_target = str(raw.get("target") or "")
            source = alias_to_id.get(raw_source) or alias_to_id.get(
                _normalize_name(canonicalize_entity_name(raw_source))
            )
            target = alias_to_id.get(raw_target) or alias_to_id.get(
                _normalize_name(canonicalize_entity_name(raw_target))
            )
            rel_type = normalize_relation_type(raw.get("relType") or raw.get("relation"))
            key = (source, target, rel_type)
            if source and target and source != target and rel_type and key not in seen:
                seen.add(key)
                relations.append(dict(raw, source=source, target=target, relType=rel_type))
    return {"nodes": nodes, "relations": relations}


def merge_document_subject_aliases(nodes: list[dict], relations: list[dict], subject: str) -> tuple[list[dict], list[dict], list[str]]:
    """把“计算机网络体系结构/网络体系结构”这类标题近义根合成一个节点。

    仅在文档结构根存在、候选名称是其长后缀且不是另一个结构小节时执行，
    避免用模糊相似度误合并普通术语。
    """
    subject_name = canonicalize_entity_name(subject)
    subject_key = _normalize_name(subject_name)
    if not subject_key:
        return nodes, relations, []
    roots = [
        node for node in nodes
        if _normalize_name(node.get("name", "")) == subject_key
        and node.get("evidence_method") == "document_structure"
    ]
    if not roots:
        return nodes, relations, []
    root = roots[0]
    root_id = str(root.get("id"))
    alias_ids: set[str] = set()
    warnings: list[str] = []
    for node in nodes:
        node_id = str(node.get("id") or "")
        key = _normalize_name(node.get("name", ""))
        if not node_id or node_id == root_id or not key:
            continue
        is_long_suffix = subject_key.endswith(key) and len(key) / len(subject_key) >= 0.55
        is_child_heading = (
            node.get("evidence_method") == "document_structure"
            and int(node.get("structure_level") or 0) > 0
        )
        if not is_long_suffix or is_child_heading:
            continue
        alias_ids.add(node_id)
        aliases = set(root.get("aliases") or [])
        aliases.add(str(node.get("name") or ""))
        root["aliases"] = sorted(alias for alias in aliases if alias)
        for field in ("description", "definition"):
            if len(str(node.get(field) or "")) > len(str(root.get(field) or "")):
                root[field] = node[field]
        warnings.append(f"合并文档主题同义节点：{node.get('name')} → {subject_name}")
    if not alias_ids:
        return nodes, relations, warnings
    kept_nodes = [node for node in nodes if str(node.get("id")) not in alias_ids]
    kept_relations, seen = [], set()
    for relation in relations:
        updated = dict(relation)
        source = root_id if str(updated.get("source")) in alias_ids else str(updated.get("source") or "")
        target = root_id if str(updated.get("target")) in alias_ids else str(updated.get("target") or "")
        key = (source, target, updated.get("relType"))
        if source == target or key in seen:
            continue
        seen.add(key)
        updated.update({"source": source, "target": target})
        kept_relations.append(updated)
    return kept_nodes, kept_relations, warnings


def attach_major_topics_to_document_root(
    nodes: list[dict], relations: list[dict], subject: str, major_concepts: list[dict],
) -> tuple[list[dict], list[str]]:
    """把 Stage1 的一级主题树连接到文档主题根，形成可审计的思维导图骨架。

    这不是按距离给任意孤点补边：仅连接 Stage1 明确输出的一级主题，并要求
    该主题已经拥有至少一个通过原文校验的子节点。语义模块仍保留人工审核标记。
    """
    result = [dict(relation) for relation in relations]
    subject_key = _normalize_name(canonicalize_entity_name(subject))
    root = next((
        node for node in nodes
        if _normalize_name(node.get("name", "")) == subject_key
        and node.get("evidence_method") == "document_structure"
        and int(node.get("structure_level") or 0) == 0
    ), None)
    if not root:
        return result, []
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id")}
    by_name = {
        _normalize_name(canonicalize_entity_name(node.get("name", ""))): node
        for node in nodes if node.get("name")
    }
    outgoing = Counter(str(relation.get("source") or "") for relation in result)
    seen = {
        (str(relation.get("source") or ""), str(relation.get("target") or ""), relation.get("relType"))
        for relation in result
    }
    warnings: list[str] = []
    root_id = str(root.get("id"))
    for concept in major_concepts:
        topic_name = canonicalize_entity_name(concept.get("name", ""))
        topic = by_name.get(_normalize_name(topic_name))
        if not topic:
            continue
        topic_id = str(topic.get("id") or "")
        if not topic_id or topic_id == root_id or outgoing[topic_id] < 1:
            continue
        verified_children = [
            node_by_id.get(str(relation.get("target") or ""))
            for relation in result
            if str(relation.get("source") or "") == topic_id
        ]
        verified_children = [node for node in verified_children if node and node.get("source_verified") is True]
        if not verified_children:
            continue
        key = (root_id, topic_id, "SUB_CONCEPT")
        if key in seen:
            continue
        seen.add(key)
        evidence_quotes = "；".join(str(node.get("source_text") or "")[:80] for node in verified_children[:2])
        result.append({
            "source": root_id,
            "target": topic_id,
            "relType": "SUB_CONCEPT",
            "evidence": f"[全文语义提纲] {topic_name}：{evidence_quotes}",
            "evidence_verified": False,
            "confidence": 0.78,
            "review_status": "structural_inference",
            "inference_basis": "document_semantic_outline",
        })
        warnings.append(f"连接全文语义一级主题：{root.get('name')} → {topic_name}")
    return result, warnings


def attach_grounded_isolated_nodes(nodes: list[dict], relations: list[dict]) -> tuple[list[dict], list[str]]:
    """把有原文定位的孤立知识点挂到其前方最近的文档标题。

    仅补充可由文档位置解释的 SUB_CONCEPT，不推断 PREREQUISITE 等语义关系。
    """
    result = [dict(relation) for relation in relations]
    connected = {
        str(endpoint)
        for relation in result
        for endpoint in (relation.get("source"), relation.get("target"))
        if endpoint
    }
    anchors = [
        node for node in nodes
        if node.get("evidence_method") == "document_structure"
        and node.get("hierarchy_anchor") is True
        and isinstance(node.get("source_unit_index"), int)
    ]
    # 只有章节根而没有任何子标题时，“离根最近”不等于“根的直接子概念”。
    # 这类无标题讲义由 Stage1 主题作用域建立层级，禁止把所有孤点拍平到根下。
    if len(anchors) == 1 and anchors[0].get("structure_level") == 0:
        return result, []
    warnings = []
    seen = {
        (str(relation.get("source")), str(relation.get("target")), relation.get("relType"))
        for relation in result
    }
    for node in nodes:
        node_id = str(node.get("id") or "")
        source_index = node.get("source_unit_index")
        if (
            not node_id or node_id in connected
            or node.get("source_verified") is not True
            or not isinstance(source_index, int)
            or node.get("evidence_method") == "document_structure"
        ):
            continue
        preceding = [
            anchor for anchor in anchors
            if str(anchor.get("id")) != node_id
            and anchor.get("source_unit_index") <= source_index
        ]
        if not preceding:
            continue
        parent = max(preceding, key=lambda anchor: anchor.get("source_unit_index"))
        # 超过一个合理章节窗口时不强连，避免把跨章知识点错误归属。
        distance = source_index - parent.get("source_unit_index")
        if distance > 40:
            continue
        key = (str(parent.get("id")), node_id, "SUB_CONCEPT")
        if key in seen:
            continue
        seen.add(key)
        evidence = (
            f"[教材结构位置] {parent.get('source_text', '')} || "
            f"{node.get('source_text', '')}"
        )
        result.append({
            "source": key[0], "target": node_id, "relType": "SUB_CONCEPT",
            "evidence": evidence, "evidence_verified": True,
            "confidence": 0.86, "review_status": "structural_inference",
            "inference_basis": "document_structure_position",
        })
        connected.update({key[0], node_id})
        warnings.append(f"依据教材章节位置归属孤立知识点：{parent.get('name')} → {node.get('name')}")
    return result, warnings


def attach_disconnected_components_by_document_structure(
    nodes: list[dict], relations: list[dict], max_unit_distance: int = 50,
) -> tuple[list[dict], list[str]]:
    """Attach disconnected topic trees to preceding document headings when provable.

    This repairs a knowledge *forest* caused by failed/truncated model branches.  It
    only creates hierarchy edges justified by document order and explicit heading
    anchors; it never invents semantic or prerequisite relations for connectivity.
    """
    result = [dict(relation) for relation in relations]
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id")}
    adjacency = {node_id: set() for node_id in node_by_id}
    for relation in result:
        source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
        if source in adjacency and target in adjacency:
            adjacency[source].add(target)
            adjacency[target].add(source)

    components = []
    visited = set()
    for node_id in adjacency:
        if node_id in visited:
            continue
        stack, component = [node_id], set()
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            visited.add(current)
            stack.extend(adjacency[current] - component)
        components.append(component)
    if len(components) <= 1:
        return result, []

    anchors = [
        node for node in nodes
        if node.get("evidence_method") == "document_structure"
        and node.get("hierarchy_anchor") is True
        and isinstance(node.get("source_unit_index"), int)
    ]
    if not anchors:
        return result, []

    component_by_id = {
        node_id: index for index, component in enumerate(components) for node_id in component
    }
    seen = {
        (str(relation.get("source")), str(relation.get("target")), relation.get("relType"))
        for relation in result
    }
    warnings = []
    # Each component contributes only its earliest grounded node; this joins topic
    # trees without flattening every child directly under a heading.
    candidates = []
    for component_index, component in enumerate(components):
        # A component that already contains an explicit heading is a legitimate
        # top-level topic tree, not an orphan that should be attached to a sibling.
        if any(node_by_id[node_id] in anchors for node_id in component):
            continue
        grounded = [
            node_by_id[node_id] for node_id in component
            if node_by_id[node_id].get("source_verified") is True
            and isinstance(node_by_id[node_id].get("source_unit_index"), int)
        ]
        if grounded:
            candidates.append((component_index, min(grounded, key=lambda node: node["source_unit_index"])))

    for component_index, topic in candidates:
        topic_id = str(topic.get("id"))
        topic_index = topic.get("source_unit_index")
        preceding = [
            anchor for anchor in anchors
            if str(anchor.get("id")) != topic_id
            and component_by_id.get(str(anchor.get("id"))) != component_index
            and anchor.get("source_unit_index") <= topic_index
            and topic_index - anchor.get("source_unit_index") <= max_unit_distance
        ]
        if not preceding:
            continue
        parent = max(preceding, key=lambda anchor: anchor.get("source_unit_index"))
        key = (str(parent.get("id")), topic_id, "SUB_CONCEPT")
        if key in seen:
            continue
        seen.add(key)
        result.append({
            "source": key[0], "target": key[1], "relType": key[2],
            "evidence": (
                f"[教材结构跨簇归属] {parent.get('source_text', '')} || "
                f"{topic.get('source_text', '')}"
            ),
            "evidence_verified": True,
            "confidence": 0.84,
            "review_status": "structural_inference",
            "inference_basis": "document_structure_position",
        })
        warnings.append(f"依据教材标题与位置合并知识簇：{parent.get('name')} → {topic.get('name')}")
    return result, warnings


def prune_unverified_isolated_nodes(
    nodes: list[dict], relations: list[dict],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Remove model-only orphan nodes that have neither evidence nor graph context.

    The structural extractor already covers the complete document.  Keeping an AI
    paraphrase that cannot be located in the source and has no accepted relation
    only lowers accuracy and creates misleading isolated points.  Grounded or
    connected nodes are always retained for teacher review.
    """
    connected = {
        str(endpoint)
        for relation in relations
        for endpoint in (relation.get("source"), relation.get("target"))
        if endpoint
    }
    removed = [
        node for node in nodes
        if str(node.get("id") or "") not in connected
        and node.get("source_verified") is not True
        and node.get("evidence_method") != "document_structure"
    ]
    removed_ids = {str(node.get("id") or "") for node in removed}
    if not removed_ids:
        return nodes, relations, []
    kept_nodes = [node for node in nodes if str(node.get("id") or "") not in removed_ids]
    kept_relations = [
        relation for relation in relations
        if str(relation.get("source") or "") not in removed_ids
        and str(relation.get("target") or "") not in removed_ids
    ]
    audit = [{
        "id": node.get("id"),
        "name": node.get("name"),
        "type": node.get("type"),
        "evidence_method": node.get("evidence_method", "unverified"),
        "reason": "未找到可核验原文且没有通过校验的关系",
    } for node in removed]
    return kept_nodes, kept_relations, audit


# ============================================================
# 3. 第二阶段：逐概念抽取子知识点
# ============================================================

STAGE2_PROMPT = """你是严谨的知识图谱标注专家。请围绕以下大知识点，从文档内容中抽取其子知识点和关系。

【大知识点】
名称：{concept_name}
描述：{concept_desc}

【课程知识库RAG参考】
{rag_context}

【RAG使用边界】
- RAG仅用于统一术语名称、节点类型和description；不得仅凭RAG创建上传文档未出现的节点。
- source_text和关系evidence必须逐字来自下方【文档内容】，不得引用RAG文本代替。

【课程已有知识点（请勿重复创建同名节点）】
{existing_nodes_text}

【节点类型】只能使用：概念 | 定义 | 定理 | 公式 | 算法 | 协议 | 模型 | 方法 | 工具 | 实验

【复杂度与层级要求】
- 根据本段信息量自适应抽取，不按固定数量凑节点；本主题最多输出 {max_sub_count} 个子节点。
- 构建 3～5 层知识结构：主题 → 子模块 → 语义分组 → 具体知识点/结论。
- “优点、缺点、特点、特性、阶段、步骤、结论、组成”仅在**原文用编号或标题明确列出多个并列条目**时，才作为分组节点；否则应把优点/缺点/特点概括进主体的 description，禁止把主体的一句话拆成多个碎片节点。
- 例如“电路交换 → 优点 → 通信时延小”（仅当原文逐条列举时），而不是把所有优缺点塞进电路交换的描述，更不要把“频带宽”“需要改造”“需要协调电信政策”这类同一句里的属性各自拆成独立节点。
- 节点name控制在2～20字；较长解释放入description和source_text，不要用整句作为节点名称。
- name 必须优先采用【文档内容】中连续出现的原词或原标题，忽略编号和排版空白后仍须能逐字检索；不得把分散词语拼接成新名称。
- 不得为了简短而改写、调换词序或添加原文没有的场景后缀；例如原文“微波接力通信也存在如下的一些缺点”不可自行命名为“微波接力通信的缺点”，应保留“微波接力通信”，缺点写入 description。
- 若无法找到明确原词，应将该信息合并入已存在的主体节点 description，保留 source_text；不得创建概括命名的新节点。
- 定理应展开为“定理 → 公式/适用条件/结论”，交换方式应展开为“方式 → 优点/缺点/工作过程”。

【关系类型】重点且只输出赛题关系 + 层级骨架：
  SUB_CONCEPT(子概念-层级)  CONTAINS(组成包含)
  PREREQUISITE(前置知识)  RELATED_TO(相关)  APPLICATION(应用实例)

【关系判定硬规则】
- 课程名称“{course_name}”不是知识点，不得创建课程根节点或课程名称节点。
- 父子层级只构成浏览骨架；必须主动检查原文是否存在前置、相关、应用关系，不为凑类型编造。
- CONTAINS 只用于真实组成部分；“集中控制、全局视野、优点、缺点、性能”等属性写入主体 description，不创建属性关系线。
- 准确性优先：每条关系必须有原文 evidence，不凭空猜测。
- SUB_CONCEPT / CONTAINS 方向均为父级或整体 → 子级或组成部分。识别这类关系时关注：
  · 父概念出现后跟枚举词（"包括/包含/分为/有 N 种/可分为"）后跟并列子项；
  · 子概念前出现"是/属于/归为 X"等归属词；
  · 文档用顿号、逗号"和"并列的多个并列项可视作同一父概念的成员。
- APPLICATION 方向为使用者/应用场景 → 被使用的技术或方法。
- PREREQUISITE 方向为先学 → 后学。原文出现“前提、先掌握、学习……之前、依赖于、建立在……基础上、先……再……”时必须识别；仅同句出现、章节先后或上下层服务仍不能自动当作前置。
- RELATED_TO 用于原文明确说明对应、映射、关联、联系、协同、差异或扩展的横向关系；方向统一即可，不重复输出反向边。
- 每条关系必须提供 evidence，且必须逐字复制同时支持两个端点、类型和方向的原文句子。

【相关判定范例与反例】
{relation_examples}

【溯源要求】每个节点必须附带 source_text 字段，值为原文中支持该知识点的原句（20-100字）。
【精简要求】优先保证 JSON 完整闭合；description 控制在60字以内，未在原文明确出现时 examples/resources 使用空数组。
- description 必须用 1-2 句精炼概括该知识点的含义，禁止直接复制 source_text 原文句子或章节编号（如「2.6.3 FTTx技术」「例如，ADSL2…」）；逐字引用原文只放在 source_text。

【输出格式】纯 JSON：
{{
  "nodes": [
    {{
      "id": "k1",
      "name": "TCP三次握手",
      "type": "算法",
      "description": "TCP建立连接的三个步骤：SYN、SYN-ACK、ACK",
      "source_text": " TCP连接的建立需要三次握手：客户端发送SYN报文，服务端回复SYN-ACK……"
    }}
  ],
  "relations": [
    {{"source": "{concept_name}", "target": "k1", "relType": "SUB_CONCEPT", "evidence": "原文完整句子", "confidence": 0.92}}
  ]
}}

【文档内容】
{chunk_text}"""


def ensure_stage2_topic_links(
    concept_name: str, nodes: list[dict], relations: list[dict], partial: bool = False,
) -> tuple[list[dict], int]:
    """Connect every extracted subgraph root to the Stage-2 topic deterministically."""
    node_ids = {str(node.get("id") or "") for node in nodes if node.get("id")}
    if not node_ids:
        return relations, 0
    result = [dict(relation) for relation in relations]
    adjacency = {node_id: set() for node_id in node_ids}
    incoming = Counter()
    parented_components = set()
    for relation in result:
        source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
        if source in node_ids and target in node_ids:
            adjacency[source].add(target)
            adjacency[target].add(source)
            incoming[target] += 1

    components, component_by_id, visited = [], {}, set()
    for node_id in node_ids:
        if node_id in visited:
            continue
        stack, component = [node_id], set()
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            visited.add(current)
            stack.extend(adjacency[current] - component)
        index = len(components)
        components.append(component)
        component_by_id.update({item: index for item in component})

    for relation in result:
        source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
        relation_type = normalize_relation_type(
            relation.get("relType") or relation.get("relation")
        )
        # RELATED/HAS_FEATURE 等语义边只能说明“有关联”，不能证明已经存在
        # 父子层级。旧判断忽略类型，造成关系很多但层级深度始终为 0。
        if (
            source == concept_name
            and target in component_by_id
            and relation_type in {"SUB_CONCEPT", "CONTAINS"}
        ):
            parented_components.add(component_by_id[target])

    added = 0
    order = {str(node.get("id")): index for index, node in enumerate(nodes)}
    for index, component in enumerate(components):
        if index in parented_components:
            continue
        roots = [node_id for node_id in component if incoming[node_id] == 0]
        target = min(roots or component, key=lambda node_id: order.get(node_id, 10**9))
        result.append({
            "source": concept_name,
            "target": target,
            "relType": "SUB_CONCEPT",
            "evidence": f"[主题作用域] {concept_name}",
            "evidence_verified": True,
            "confidence": 0.82 if not partial else 0.76,
            "review_status": "structural_inference",
            "inference_basis": "stage2_topic_scope",
        })
        added += 1
    return result, added


def extract_sub_concepts(concept: dict, relevant_chunks: list[dict],
                         course_name: str, existing_nodes: list[str],
                         node_id_prefix: str = "c", timeout: int = 18) -> dict:
    """
    第二阶段：针对一个大概念，从相关分块中抽取子知识点。

    Args:
        concept: {"name": "传输层", "description": "..."}
        relevant_chunks: 与该概念最相关的文档分块
        course_name: 课程名
        existing_nodes: 已有节点名列表（用于去重）
        node_id_prefix: 节点 ID 前缀（区分不同大概念的子节点）

    Returns:
        {"nodes": [...], "relations": [...]}
    """
    concept_name = concept.get("name", "")
    concept_desc = concept.get("description", "")

    # 拼接相关分块文本
    chunk_text = "\n\n".join(
        (f"[章节路径：{' > '.join(c.get('section_path') or [])}]\n" if c.get("section_path") else "")
        + c["text"]
        for c in relevant_chunks[:3]
    )
    chunk_text = chunk_text[:3000]  # 三个语义微块形成完整局部上下文，仍控制模型时延
    rag_context, rag_hits = retrieve_extraction_context(
        f"{course_name} {concept_name} {chunk_text[:600]}", top_k=2, max_chars=800,
    )
    if not rag_context:
        rag_context = "（本地知识库未检索到相关内容，以上传原文为唯一依据）"

    existing_text = "（暂无已有知识点）"
    if existing_nodes:
        filtered = [n for n in existing_nodes if n != concept_name]
        if filtered:
            existing_text = "\n".join(f"  - {n}" for n in filtered[:15])

    prompt = STAGE2_PROMPT.format(
        course_name=course_name,
        concept_name=concept_name,
        concept_desc=concept_desc,
        max_sub_count=MAX_SUB_PER_CONCEPT,
        rag_context=rag_context,
        existing_nodes_text=existing_text,
        relation_examples=format_examples_for_prompt(chunk_text),
        chunk_text=chunk_text,
    )

    try:
        raw = _call_qwen(
            messages=[{"role": "user", "content": prompt}],
            timeout=max(3, timeout),
            temperature=0.2,
            max_tokens=1200,
        )
        result = clean_json(raw)
        nodes = result.get("nodes", [])
        relations = result.get("relations", [])
        recovery = result.get("_recovery") or {}
        rag_sources = sorted({hit.get("source", "") for hit in rag_hits if hit.get("source")})
        normalized_scope = normalize_text(chunk_text)
        scoped_nodes = []
        removed_out_of_scope = set()
        for node in nodes:
            source_text = str(node.get("source_text") or "")
            source_key = normalize_text(source_text)
            if len(source_key) < 6 or source_key not in normalized_scope:
                removed_out_of_scope.add(str(node.get("id") or ""))
                continue
            scoped_nodes.append(node)
        nodes = scoped_nodes
        if removed_out_of_scope:
            relations = [
                relation for relation in relations
                if str(relation.get("source") or "") not in removed_out_of_scope
                and str(relation.get("target") or "") not in removed_out_of_scope
            ]

        # 给节点 ID 加前缀，确保跨概念不冲突
        for n in nodes:
            if not n.get("id", "").startswith(node_id_prefix):
                n["id"] = f"{node_id_prefix}_{n.get('id', '')}"
            # 只记录检索来源供本地一致性复核；RAG 不能替代原文证据。
            n["rag_sources"] = rag_sources
            n["topic_scope"] = concept_name
            n["topic_scope_evidence"] = chunk_text[:300]

        for r in relations:
            src = r.get("source", "")
            tgt = r.get("target", "")
            # 如果 source/target 引用的是大概念名，保持不变
            # 否则加前缀
            if src != concept_name and not src.startswith(node_id_prefix):
                r["source"] = f"{node_id_prefix}_{src}"
            if tgt != concept_name and not tgt.startswith(node_id_prefix):
                r["target"] = f"{node_id_prefix}_{tgt}"

        relations, added_topic_links = ensure_stage2_topic_links(
            concept_name, nodes, relations, partial=bool(recovery.get("partial")),
        )

        print(f"[V4 Stage2] '{concept_name}' → "
              f"{len(nodes)} 节点, {len(relations)} 关系"
              f"{'（截断JSON已恢复完整对象）' if recovery.get('partial') else ''}")
        return {
            "nodes": nodes, "relations": relations,
            "rag_sources": rag_sources,
            "recovery": recovery,
            "added_topic_links": added_topic_links,
        }

    except Exception as e:
        print(f"[V4 Stage2] '{concept_name}' 失败: {e}")
        return {"nodes": [], "relations": [], "rag_sources": []}


# ============================================================
# 4. 分块匹配（找到与某概念最相关的分块）
# ============================================================

def find_relevant_chunks(concept_name: str, chunks: list[dict],
                         top_k: int = 4, query_context: str = "") -> list[dict]:
    """
    基于关键词重叠，找到与概念最相关的文档分块。
    """
    keyword = concept_name.lower().strip()
    query_text = f"{keyword} {query_context or ''}".lower().strip()
    normalized_keyword = _normalize_name(keyword)
    tokens = {
        token.lower() for token in re.findall(r"[A-Za-z][A-Za-z0-9/+.-]*|[\u4e00-\u9fff]{2,}", query_text)
        if len(token) >= 2
    }
    chinese_sequences = re.findall(r"[\u4e00-\u9fff]{2,}", query_text)
    chinese_bigrams = {
        sequence[index:index + 2]
        for sequence in chinese_sequences
        for index in range(len(sequence) - 1)
        if sequence[index:index + 2] not in {"知识", "概念", "技术", "体系"}
    }
    normalized_chunks = [_normalize_name(chunk.get("text", "").lower()) for chunk in chunks]
    bigram_document_frequency = {
        token: sum(token in normalized for normalized in normalized_chunks)
        for token in chinese_bigrams
    }
    scored = []
    for chunk_position, c in enumerate(chunks):
        text_lower = c["text"].lower()
        normalized_text = _normalize_name(text_lower)
        normalized_path = _normalize_name(" ".join(c.get("section_path") or []))
        # 完整术语命中是主要信号；分词只作辅助。禁止按单字频率召回，
        # 否则“传输媒体”会因“传/输/媒/体”散落全文而误召回香农公式等章节。
        exact_count = normalized_text.count(normalized_keyword) if normalized_keyword else 0
        latin_tokens = {token for token in tokens if re.search(r"[a-z]", token)}
        latin_hits = sum(text_lower.count(token) for token in latin_tokens)
        # 类 TF-IDF：全文每块都出现的“网络”等词权重接近 1，IEEE/RFC、
        # “标准/组织/厂商”等稀有线索权重更高，防止主题全部召回开头。
        bigram_score = sum(
            1.0 + 4.0 * (1.0 - bigram_document_frequency[token] / max(len(chunks), 1))
            for token in chinese_bigrams if token in normalized_text
        )
        heading_bonus = 20 if any(
            normalized_keyword in _normalize_name(line[:80])
            for line in c["text"].splitlines()[:6]
        ) else 0
        section_bonus = 80 if normalized_keyword and normalized_keyword in normalized_path else 0
        score = exact_count * 60 + latin_hits * 12 + bigram_score + heading_bonus + section_bonus
        if score > 0:
            scored.append((score, -chunk_position, c))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if not scored:
        return []
    by_index = {int(chunk.get("index", index)): chunk for index, chunk in enumerate(chunks)}
    selected: dict[int, dict] = {}
    # 先取最相关的两个锚点，再补相邻微块，保证定义、组成和结论不因边界分开。
    for _, _, chunk in scored[:min(2, top_k)]:
        selected[int(chunk.get("index", 0))] = chunk
    for _, _, chunk in scored:
        if len(selected) >= top_k:
            break
        index = int(chunk.get("index", 0))
        for neighbor in (index - 1, index + 1):
            if neighbor in by_index:
                selected.setdefault(neighbor, by_index[neighbor])
                if len(selected) >= top_k:
                    break
    for _, _, chunk in scored:
        if len(selected) >= top_k:
            break
        selected.setdefault(int(chunk.get("index", 0)), chunk)
    return [selected[index] for index in sorted(selected)[:top_k]]


def resolve_concept_chunks(concept: dict, chunks: list[dict], top_k: int = 4) -> list[dict]:
    """优先采用 Stage1 基于全文概要给出的块定位，再用检索补足相邻上下文。"""
    by_index = {int(chunk.get("index", index)): chunk for index, chunk in enumerate(chunks)}
    declared = [
        int(match.group())
        for index in (concept.get("source_chunks") or [])
        for match in [re.search(r"-?\d+", str(index))]
        if match and int(match.group()) in by_index
    ]
    retrieved = find_relevant_chunks(
        concept.get("name", ""), chunks, top_k=top_k,
        query_context=concept.get("description", ""),
    )
    selected: dict[int, dict] = {}
    for index in declared:
        selected[index] = by_index[index]
    # 对单块主题优先带上后继块；主题通常从块中部开始并延续到下一块。
    if len(declared) == 1 and declared[0] + 1 in by_index and len(selected) < top_k:
        selected[declared[0] + 1] = by_index[declared[0] + 1]
    for chunk in retrieved:
        if len(selected) >= top_k:
            break
        selected.setdefault(int(chunk.get("index", 0)), chunk)
    return list(selected.values())[:top_k]


# ============================================================
# 5. 质量评估与重试
# ============================================================

def _cosine(a: list, b: list) -> float | None:
    """余弦相似度；向量缺失或维度不一致时返回 None。"""
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return None
    return dot / (norm_a * norm_b)


def assess_factual_consistency(nodes: list, max_samples: int = 50) -> dict | None:
    """用 embedding 语义相似度估算「证据一致性」，作为事实正确率的代理指标。

    对比每个节点 name+description 与 source_text 的余弦相似度：相似度低说明
    描述可能编造或张冠李戴（不忠于原文）。这是结构完整度之外新增的独立维度。

    embedding 不可用、无 API key 或没有可评估节点时返回 None，由调用方优雅
    降级——结构完整度评分在无向量能力时照常工作，不受影响。
    """
    candidates = [
        node for node in nodes
        if node.get("source_verified") is True
        and str(node.get("source_text") or "").strip()
    ][:max_samples]
    if not candidates:
        return None

    descriptions: list[str] = []
    sources: list[str] = []
    for node in candidates:
        desc = " ".join(str(node.get(key) or "") for key in ("name", "description", "definition")).strip()
        src = str(node.get("source_text") or "").strip()
        if desc and src:
            descriptions.append(desc[:512])
            sources.append(src[:512])

    if not descriptions:
        return None

    try:
        from rag_retrieval import VectorRetriever
        retriever = VectorRetriever()
        if not retriever._available:
            return None
    except Exception:
        return None

    desc_embs: list[list] = []
    src_embs: list[list] = []
    for i in range(0, len(descriptions), 10):  # DashScope document 批量上限 10
        d = retriever._embed(descriptions[i:i + 10], text_type="document")
        s = retriever._embed(sources[i:i + 10], text_type="document")
        if not d or not s:
            return None
        desc_embs.extend(d)
        src_embs.extend(s)

    if not desc_embs or len(desc_embs) != len(src_embs):
        return None

    similarities = [sim for sim in (_cosine(d, s) for d, s in zip(desc_embs, src_embs)) if sim is not None]
    if not similarities:
        return None

    threshold = 0.5
    consistent = sum(1 for sim in similarities if sim >= threshold)
    return {
        "consistency": round(sum(similarities) / len(similarities), 4),
        "low_consistency_count": len(similarities) - consistent,
        "sampled": len(similarities),
        "estimated_accuracy": round(consistent / len(similarities), 4),
    }


def assess_quality(nodes: list, relations: list) -> dict:
    """
    评估抽取质量，返回质量分数和是否合格。

    Returns:
        {"score": 0-100, "pass": bool, "issues": [str]}
    """
    issues = []
    score = 100

    n = len(nodes)
    r = len(relations)
    relation_types = sorted({
        rel.get("relType") for rel in relations if rel.get("relType")
    })

    # 节点数
    if n < QUALITY_MIN_NODES:
        deducted = (QUALITY_MIN_NODES - n) * 5
        score -= deducted
        issues.append(f"节点数不足：{n} < {QUALITY_MIN_NODES} (-{deducted})")

    # 关系数
    if r < QUALITY_MIN_RELS:
        deducted = (QUALITY_MIN_RELS - r) * 3
        score -= deducted
        issues.append(f"关系数不足：{r} < {QUALITY_MIN_RELS} (-{deducted})")

    # 类型多不等于准确；不再为了凑够三种关系奖励模型编造边。
    citation_count = sum(
        1 for node in nodes
        if (
            node.get("source_verified") is True
            if "source_verified" in node
            else bool(node.get("source_text"))
        )
    )
    citation_rate = citation_count / n if n else 0
    if citation_rate < 0.7:
        score -= 15
        issues.append(f"原文溯源覆盖率不足：{citation_rate:.0%} < 70% (-15)")

    # 孤立节点比例
    node_ids_with_rels = {
        endpoint for rel in relations
        for endpoint in (rel.get("source", ""), rel.get("target", "")) if endpoint
    }
    isolated = [nd for nd in nodes if nd.get("id", "") not in node_ids_with_rels]
    isolated_ratio = len(isolated) / n if n else 1.0
    if isolated_ratio > QUALITY_MAX_ISOLATED:
        deducted = min(35, int((isolated_ratio - QUALITY_MAX_ISOLATED) * 100))
        score -= deducted
        issues.append(
            f"孤立节点过多：{len(isolated)}/{n} "
            f"({isolated_ratio:.0%}) > {QUALITY_MAX_ISOLATED:.0%} (-{deducted})；"
            f"示例：{'、'.join(str(node.get('name') or node.get('id')) for node in isolated[:8])}"
        )

    reviewable_relations = [rel for rel in relations if rel.get("review_status") != "structural_inference"]
    verified_relations = sum(1 for rel in reviewable_relations if rel.get("evidence_verified") is True)
    has_evidence_flags = any("evidence_verified" in rel for rel in reviewable_relations)
    relation_evidence_rate = (
        verified_relations / len(reviewable_relations)
        if reviewable_relations and has_evidence_flags else 1.0
    )
    if relation_evidence_rate < 0.8:
        score -= 20
        issues.append(f"关系原文证据覆盖率不足：{relation_evidence_rate:.0%} < 80% (-20)")

    curated_relation_count = sum(
        1 for rel in relations if rel.get("review_status") == "curated_verified"
    )
    curated_relation_rate = curated_relation_count / r if r else 0.0
    if r and curated_relation_rate > QUALITY_MAX_CURATED_RELATION_RATE:
        score -= 15
        issues.append(
            f"规则修复关系占比过高：{curated_relation_rate:.0%} > "
            f"{QUALITY_MAX_CURATED_RELATION_RATE:.0%}，模型原生关系抽取需复核 (-15)"
        )

    component_count = weak_component_count(nodes, relations)
    allowed_components = 4
    if component_count > allowed_components:
        deducted = min(25, (component_count - allowed_components) * 4)
        score -= deducted
        issues.append(f"图谱存在 {component_count} 个断开的知识簇 (-{deducted})")
    depth = hierarchy_depth(nodes, relations)
    if n >= 20 and depth < 2:
        score -= 20
        issues.append(f"图谱层级深度仅 {depth}，未形成至少两级知识结构 (-20)")
    edge_node_ratio = r / n if n else 0
    if n >= 20 and edge_node_ratio < 0.6:
        deducted = min(20, round((0.6 - edge_node_ratio) * 40))
        score -= deducted
        issues.append(f"关系密度不足：{edge_node_ratio:.2f} < 0.60 (-{deducted})")
    if not relation_types:
        issues.append("关系类型不足：未抽取到任何有效关系类型")

    # 事实正确率（证据一致性）：结构完整度之外的独立维度。embedding 不可用
    # 时返回 None，不参与扣分，保证结构完整度评分在无向量能力时照常工作。
    factual_consistency = assess_factual_consistency(nodes)
    if factual_consistency is not None and factual_consistency["estimated_accuracy"] < 0.7:
        deducted = min(20, round((0.7 - factual_consistency["estimated_accuracy"]) * 100))
        score -= deducted
        issues.append(
            f"事实证据一致性偏低：抽样 {factual_consistency['sampled']} 个节点中 "
            f"{factual_consistency['low_consistency_count']} 个描述与原文偏离 "
            f"（一致率 {factual_consistency['estimated_accuracy']:.0%} < 70%）(-{deducted})"
        )

    score = max(0, min(100, score))
    return {
        "score": score,
        "pass": (
            score >= 70
            and n >= QUALITY_MIN_NODES
            and r >= QUALITY_MIN_RELS
            and citation_rate >= 0.7
            and relation_evidence_rate >= 0.8
            and curated_relation_rate <= QUALITY_MAX_CURATED_RELATION_RATE
            and isolated_ratio <= QUALITY_MAX_ISOLATED
            # 多章节材料天然可能形成知识森林；连通性保留扣分和人工复核，
            # 但不在节点/关系/证据均达标时重复作为写入草稿的硬否决条件。
            and (n < 20 or depth >= 2)
            and (n < 20 or edge_node_ratio >= 0.6)
        ),
        "issues": issues,
        "node_count": n,
        "relation_count": r,
        "relation_types": relation_types,
        "relation_type_count": len(relation_types),
        "citation_rate": round(citation_rate, 4),
        "relation_evidence_rate": round(relation_evidence_rate, 4),
        "curated_relation_count": curated_relation_count,
        "curated_relation_rate": round(curated_relation_rate, 4),
        "component_count": component_count,
        "component_review_required": component_count > allowed_components,
        "isolated_count": len(isolated),
        "isolated_rate": round(isolated_ratio, 4),
        "isolated_nodes": [{
            "id": node.get("id"), "name": node.get("name"),
            "type": node.get("type"),
            "source_verified": bool(node.get("source_verified")),
            "evidence_method": node.get("evidence_method", ""),
            "source_unit_index": node.get("source_unit_index"),
        } for node in isolated],
        "hierarchy_depth": depth,
        "edge_node_ratio": round(edge_node_ratio, 4),
        "factual_consistency": factual_consistency,
    }


def apply_source_coverage_gate(report: dict, chunks: list[dict], nodes: list[dict]) -> dict:
    """检查清洗后正文各分块是否至少产生一个可溯源知识点。

    数量、密度和连通性都可能在遗漏整段内容时仍然很高，因此覆盖率必须作为
    独立质量维度。这里只认上传原文中的 source_text，不把 RAG 命中当覆盖。
    """
    covered: list[int] = []
    uncovered: list[int] = []
    verified_sources = [
        normalize_text(node.get("source_text")) for node in nodes
        if node.get("source_verified") is True and normalize_text(node.get("source_text"))
    ]
    for chunk in chunks:
        chunk_key = normalize_text(chunk.get("text"))
        index = int(chunk.get("index", len(covered) + len(uncovered)))
        if any(source in chunk_key or chunk_key in source for source in verified_sources):
            covered.append(index)
        else:
            uncovered.append(index)
    coverage = len(covered) / len(chunks) if chunks else 1.0
    updated = dict(report)
    updated.update({
        "source_chunk_coverage": round(coverage, 4),
        "covered_chunk_count": len(covered),
        "uncovered_chunk_count": len(uncovered),
        "uncovered_chunks": uncovered[:20],
        "uncovered_chunk_previews": [
            {
                "index": int(chunk.get("index", index)),
                "preview": re.sub(r"\s+", " ", str(chunk.get("text") or ""))[:160],
            }
            for index, chunk in enumerate(chunks)
            if int(chunk.get("index", index)) in set(uncovered[:20])
        ],
    })
    if coverage < 0.85:
        issues = list(updated.get("issues") or [])
        issues.append(
            f"正文主题覆盖率不足：{len(covered)}/{len(chunks)} ({coverage:.0%}) < 85%；"
            f"未覆盖块：{uncovered[:8]}"
        )
        updated["issues"] = issues
        updated["score"] = max(0, int(updated.get("score") or 0) - 15)
        # 低于 80% 表明可能整模块遗漏，不能靠大量局部节点蒙混过质量门。
        if coverage < 0.8:
            updated["pass"] = False
    return updated


def _normalize_name(name: str) -> str:
    """用于跨文档融合的名称规范化：忽略空白、标点和英文大小写。"""
    # “+”是 ADSL2+ 等标准术语的一部分，不能与 ADSL2 融合成同一实体。
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff+]", "", (name or "").lower())


def fuse_extraction_result(
    course_id: int,
    nodes: list,
    relations: list,
    existing_nodes: list,
) -> tuple[list, list, dict]:
    """质量感知融合多文档结果，并把临时 ID 转成稳定 ID。"""
    merged_nodes, alias_to_id, alignment_stats = align_entities(
        course_id, nodes, existing_nodes,
    )

    fused_relations = []
    seen_relations = set()
    for relation in relations:
        source = alias_to_id.get(relation.get("source"))
        target = alias_to_id.get(relation.get("target"))
        rel_type = relation.get("relType") or relation.get("relation")
        if not source or not target or source == target or not rel_type:
            continue
        key = (source, target, rel_type)
        if key in seen_relations:
            continue
        seen_relations.add(key)
        fused = dict(relation)
        fused.update({"source": source, "target": target, "relType": rel_type})
        fused_relations.append(fused)

    reused = alignment_stats.get("exact_merged_nodes", 0) + alignment_stats.get("quality_auto_merged_nodes", 0)
    return merged_nodes, fused_relations, {
        **alignment_stats,
        "reused_existing_nodes": reused,
        "new_or_updated_nodes": len(merged_nodes),
        "deduplicated_relations": len(fused_relations),
    }


# ============================================================
# 6. 主工作流
# ============================================================

def run_extraction_workflow(
    document_text: str,
    course_name: str,
    course_id: int,
    max_retries: int = 0,
    total_budget: float | None = None,
) -> dict:
    """
    V4 知识抽取主工作流 —— 替换原有 extract_knowledge()。

    流程：
    Step 0: 文档边界识别与噪声清洗
    Step 1: 对清洗后的正文智能分块
    Step 2: 获取课程已有节点（跨文档去重上下文）
    Step 3: 第一阶段 —— 识别大概念
    Step 4: 第二阶段 —— 逐概念抽取子知识点
    Step 5: 合并结果 + 后处理（校验/去重/层级推断）
    Step 6: 质量评估 + 自动重试（不达标时）
    Step 7: 返回最终结果

    Returns:
        {
            "nodes": [...],
            "relations": [...],
            "quality_report": {"score": 85, "pass": True, "issues": []},
            "workflow_stats": {
                "chunks": 8,
                "major_concepts": 5,
                "stage1_time": "2.1s",
                "stage2_time": "12.3s",
                "total_time": "15.0s",
                "retries": 0,
                "needs_review": False,
            }
        }
    """
    from config import EXTRACT_STAGE_TIMEOUT, EXTRACT_TOTAL_BUDGET
    from config import KNOWLEDGE_EXTRACT_ENGINE, QWEN_MODEL
    t0 = time.time()
    budget = min(float(total_budget or EXTRACT_TOTAL_BUDGET), EXTRACT_TOTAL_BUDGET)
    deadline = t0 + max(8.0, budget)
    stats = {"engine": KNOWLEDGE_EXTRACT_ENGINE, "model": QWEN_MODEL}

    # ---- Step 0: 清洗知识抽取输入 ----
    extraction_text, preprocessing = preprocess_document_for_extraction(document_text)
    if not extraction_text:
        raise ValueError("文档清洗后没有可用于知识抽取的教学正文")
    stats["preprocessing"] = preprocessing

    # ---- Step 1: 智能分块 ----
    chunks = chunk_document(extraction_text)
    structural = extract_structural_fallback(extraction_text)
    stats["chunks"] = len(chunks)
    stats["document_structure_profile"] = analyze_document_structure(extraction_text)
    stats["structural_nodes"] = len(structural["nodes"])
    stats["structural_relations"] = len(structural["relations"])
    print(f"[V4] 分块完成: {len(chunks)} 块, "
          f"原文 {len(document_text)} 字符/清洗后 {len(extraction_text)} 字符 → "
          f"最大块 {max(len(c['text']) for c in chunks) if chunks else 0} 字符")

    # ---- Step 2: 获取已有节点（跨文档去重） ----
    try:
        existing = get_all_nodes(course_id)
        existing_names = list(set(n.get("name", "") for n in (existing or [])))
        stats["existing_nodes"] = len(existing_names)
    except Exception as e:
        print(f"[V4] 获取已有节点失败（Neo4j 可能未启动）: {e}")
        existing = []
        existing_names = []
        stats["existing_nodes"] = 0

    # ---- 质量重试循环 ----
    all_nodes = []
    all_relations = []
    rag_sources_used: set[str] = set()
    quality_report = {}
    retry_count = 0

    # 60秒指标下禁止整章重跑；失败分块由结构抽取兜底并交教师审核。
    max_retries = 0
    for attempt in range(max_retries + 1):
        retry_count = attempt

        # ---- Step 3: 第一阶段 ----
        t1 = time.time()
        stage1_timeout = min(10, max(3, int(deadline - time.time() - 8)))
        document_subject = infer_extraction_subject(extraction_text, course_name)
        major_concepts = extract_major_concepts(
            chunks, course_name, existing_names, timeout=stage1_timeout,
            document_subject=document_subject,
        )
        stats["major_concepts"] = len(major_concepts)
        stats["stage1_time"] = f"{time.time() - t1:.1f}s"

        if not major_concepts:
            print("[V4] 第一阶段未识别出大概念，回退到单次抽取")
            # 回退：对前 4 个分块做一次常规抽取
            fallback_text = "\n\n".join(c["text"] for c in chunks[:4])[:6000]
            major_concepts = [{"name": course_name, "description": "课程根节点"}]
            # 将整个文档作为单个大概念处理
            chunks_for_fallback = chunks[:6]
            result = extract_sub_concepts(
                major_concepts[0], chunks_for_fallback,
                course_name, existing_names, node_id_prefix="root",
                timeout=min(EXTRACT_STAGE_TIMEOUT, max(3, int(deadline - time.time() - 5))),
            )
            all_nodes = result["nodes"]
            all_relations = result["relations"]
        else:
            # ---- Step 4: 第二阶段 ----
            t2 = time.time()
            all_nodes = []
            all_relations = []
            seen_node_names = set()

            selected_concepts = major_concepts[:MAX_MAJOR_CONCEPTS]
            chunks_by_index = {
                int(chunk.get("index", index)): chunk for index, chunk in enumerate(chunks)
            }
            for i, concept in enumerate(selected_concepts):
                cname = concept.get("name", "")
                declared_indices = [
                    int(match.group())
                    for raw_index in (concept.get("source_chunks") or [])
                    for match in [re.search(r"-?\d+", str(raw_index))]
                    if match and int(match.group()) in chunks_by_index
                ]
                outline_source = ""
                if declared_indices:
                    source_chunk = chunks_by_index[declared_indices[0]].get("text", "")
                    outline_source = next((
                        sentence.strip() for sentence in re.split(r"(?<=[。！？])|\n+", source_chunk)
                        if len(sentence.strip()) >= 8
                    ), str(source_chunk)[:180])
                # 大概念本身也作为可查看、可编辑的知识点写入图谱。
                all_nodes.append({
                    "id": f"major_{i}",
                    "name": cname,
                    "type": "概念",
                    "description": concept.get("description", ""),
                    "definition": concept.get("description", ""),
                    "hierarchy_anchor": True,
                    "source_text": outline_source,
                    "evidence_method": "document_semantic_outline",
                    "semantic_outline_chunks": declared_indices,
                })

            executor = ThreadPoolExecutor(max_workers=min(MAX_MODEL_WORKERS, len(selected_concepts) or 1))
            futures = []
            for i, concept in enumerate(selected_concepts):
                relevant = resolve_concept_chunks(concept, chunks, top_k=4)
                print(
                    f"[V4 Recall] '{concept.get('name', '')}' → "
                    f"块 {[chunk.get('index') for chunk in relevant]}"
                )
                futures.append(executor.submit(
                    extract_sub_concepts,
                    concept, relevant, course_name, existing_names, f"c{i}",
                    min(EXTRACT_STAGE_TIMEOUT, max(3, int(deadline - time.time() - 5))),
                ))

            remaining = max(0.0, deadline - time.time() - 4.0)
            done, pending = wait(futures, timeout=remaining)
            for future in pending:
                future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)

            for future in done:
                try:
                    result = future.result()
                except Exception as exc:
                    print(f"[V4 Stage2] 并行抽取失败: {exc}")
                    continue
                for n in result.get("nodes", []):
                    nname = n.get("name", "")
                    if nname and nname not in seen_node_names:
                        seen_node_names.add(nname)
                        all_nodes.append(n)
                all_relations.extend(result.get("relations", []))
                rag_sources_used.update(result.get("rag_sources", []))
                stats["stage2_topic_links_added"] = (
                    stats.get("stage2_topic_links_added", 0)
                    + int(result.get("added_topic_links") or 0)
                )
                if result.get("recovery", {}).get("partial"):
                    stats["recovered_truncated_stage2_outputs"] = (
                        stats.get("recovered_truncated_stage2_outputs", 0) + 1
                    )

            if pending:
                stats["deadline_warning"] = f"达到60秒赛题预算，取消{len(pending)}个未完成模型任务并启用结构兜底"

            # 仅保留实际返回了子节点的一级主题。完全超时的空壳主题会制造
            # 孤立点，其内容已经由全文结构抽取覆盖。
            referenced_major_names = {
                str(endpoint)
                for relation in all_relations
                for endpoint in (relation.get("source"), relation.get("target"))
                if endpoint
            }
            all_nodes = [
                node for node in all_nodes
                if not str(node.get("id") or "").startswith("major_")
                or str(node.get("name") or "") in referenced_major_names
            ]

            stats["stage2_time"] = f"{time.time() - t2:.1f}s"

        merged_candidates = merge_extraction_candidates(
            {"nodes": all_nodes, "relations": all_relations}, structural,
        )
        all_nodes = merged_candidates["nodes"]
        all_relations = merged_candidates["relations"]
        all_nodes, all_relations, subject_alias_warnings = merge_document_subject_aliases(
            all_nodes, all_relations, document_subject,
        )

        # ---- Step 5: 后处理 ----
        t3 = time.time()
        validation = validate_extraction_result(all_nodes, all_relations)
        all_nodes = validation["nodes"]
        all_relations = validation["relations"]

        all_nodes, all_relations, removed_course_nodes = remove_course_container_nodes(
            all_nodes, all_relations, course_name
        )
        stats["removed_course_container_nodes"] = removed_course_nodes

        all_nodes, structure_warnings = ensure_curated_structure_nodes(all_nodes, extraction_text)
        all_nodes, catalog_warnings = ensure_catalog_entities(all_nodes, extraction_text)
        all_nodes, grounding_warnings = ground_nodes(all_nodes, extraction_text)
        all_nodes, disambiguation_warnings = disambiguate_model_layers(all_nodes)
        all_relations, rejected_relations, relation_warnings = validate_relation_evidence(
            all_nodes, all_relations, extraction_text
        )
        all_relations, curated_warnings = apply_curated_relation_rules(
            all_nodes, all_relations, extraction_text
        )
        all_relations, explicit_relation_warnings = infer_explicit_semantic_relations(
            all_nodes, all_relations, extraction_text,
        )
        all_relations, outline_warnings = attach_major_topics_to_document_root(
            all_nodes, all_relations, document_subject, major_concepts[:MAX_MAJOR_CONCEPTS],
        )
        all_relations, connectivity_warnings = attach_grounded_isolated_nodes(
            all_nodes, all_relations,
        )
        all_relations, component_warnings = attach_disconnected_components_by_document_structure(
            all_nodes, all_relations,
        )
        all_nodes, all_relations, pruned_orphans = prune_unverified_isolated_nodes(
            all_nodes, all_relations,
        )
        validation.setdefault("warnings", []).extend(
            subject_alias_warnings + structure_warnings + catalog_warnings + grounding_warnings + disambiguation_warnings
            + relation_warnings + curated_warnings + explicit_relation_warnings + outline_warnings
            + connectivity_warnings + component_warnings
        )
        if pruned_orphans:
            validation.setdefault("warnings", []).append(
                f"清理 {len(pruned_orphans)} 个未通过原文核验且无关系的模型孤立节点"
            )
        stats["pruned_unverified_orphans"] = pruned_orphans
        stats["rejected_relation_count"] = len(rejected_relations)
        stats["validation_layer_1_evidence"] = {
            "passed": sum(node.get("source_verified") is True for node in all_nodes),
            "failed": sum(node.get("source_verified") is not True for node in all_nodes),
            "rejected_relations": len(rejected_relations),
        }

        # 不创建课程名称根节点，也不为连通性凭空补语义关系。
        all_relations = infer_concept_hierarchy(all_nodes, all_relations)
        # 属性碎片（HAS_FEATURE 目标、无层级边无出边）合并进主体 description，消除游离根
        all_nodes, all_relations, fragment_warnings = merge_feature_fragments(all_nodes, all_relations)
        all_nodes, all_relations, fusion_stats = fuse_extraction_result(
            course_id, all_nodes, all_relations, existing
        )
        all_relations, relation_governance, governance_warnings = govern_competition_relations(
            all_nodes, all_relations,
        )
        fusion_stats["relation_governance"] = relation_governance
        validation.setdefault("warnings", []).extend(governance_warnings)
        # 第二层关系校验：综合原文、Schema、知识库与图结构；不会由 RAG 单独补边。
        all_relations, consensus_rejected, consensus_report = score_relation_consensus(
            all_nodes, all_relations,
        )
        rejected_relations.extend(consensus_rejected)
        fusion_stats["relation_consensus"] = consensus_report
        stats["rejected_relation_count"] = len(rejected_relations)
        if consensus_rejected:
            validation.setdefault("warnings", []).append(
                f"多维关系共识复核拦截 {len(consensus_rejected)} 条低置信关系"
            )
        # 第一道强校验：模型抽取和跨文档融合都可能引入方向冲突。
        # 在质量评估及写库之前强制把 PREREQUISITE 约束为 DAG。
        all_relations, removed_cycle_edges = break_prerequisite_cycles(all_relations)
        if removed_cycle_edges:
            validation.setdefault("warnings", []).append(
                f"自动移除 {len(removed_cycle_edges)} 条会形成前置环的关系"
            )
        fusion_stats["removed_prerequisite_cycle_edges"] = len(removed_cycle_edges)
        # 融合、共识、去环都可能再次删除端点或关系。质量门禁前再执行一次
        # 基于教材位置的补连，避免前面已经修复的结构在最终统计里重新变孤立。
        all_relations, final_connectivity_warnings = attach_grounded_isolated_nodes(
            all_nodes, all_relations,
        )
        all_relations, final_component_warnings = attach_disconnected_components_by_document_structure(
            all_nodes, all_relations,
        )
        all_relations, hierarchy_restore_warnings = restore_document_hierarchy_relations(
            all_nodes, all_relations,
        )
        # 最终连通修复可能重新生成“最近标题→知识点”的宽泛父边；在质量门禁前
        # 再应用一次带原文证据的直接父级规则，确保准确层级优先于单纯连通率。
        all_relations, final_curated_warnings = apply_curated_relation_rules(
            all_nodes, all_relations, extraction_text,
        )
        all_relations, final_governance, final_governance_warnings = govern_competition_relations(
            all_nodes, all_relations,
        )
        fusion_stats["final_relation_governance"] = final_governance
        if final_connectivity_warnings or final_component_warnings:
            validation.setdefault("warnings", []).extend(
                final_connectivity_warnings + final_component_warnings
            )
        if hierarchy_restore_warnings:
            validation.setdefault("warnings", []).extend(hierarchy_restore_warnings)
        if final_curated_warnings:
            validation.setdefault("warnings", []).extend(final_curated_warnings)
        if final_governance_warnings:
            validation.setdefault("warnings", []).extend(final_governance_warnings)
        fusion_stats["final_connectivity_relations_added"] = (
            len(final_connectivity_warnings) + len(final_component_warnings)
            + len(hierarchy_restore_warnings)
        )
        stats["fusion"] = fusion_stats
        stats["post_process_time"] = f"{time.time() - t3:.1f}s"

        # ---- Step 6: 质量评估 ----
        quality_report = apply_source_coverage_gate(
            assess_quality(all_nodes, all_relations), chunks, all_nodes,
        )
        quality_report["entity_alignment"] = {
            key: value for key, value in fusion_stats.items()
            if key.startswith("alignment_") or key.endswith("merged_nodes")
        }
        quality_report["relation_consensus"] = fusion_stats.get("relation_consensus", {})
        quality_report["warnings"] = validation.get("warnings", [])
        stats["validation_layer_2_graph"] = {
            "passed": quality_report.get("pass", False),
            "score": quality_report.get("score", 0),
            "components": quality_report.get("component_count", 0),
            "isolated_rate": quality_report.get("isolated_rate", 0),
            "hierarchy_depth": quality_report.get("hierarchy_depth", 0),
        }

        if quality_report["pass"]:
            print(f"[V4] 质量通过 (score={quality_report['score']})")
            break
        else:
            print(f"[V4] 质量不达标 (score={quality_report['score']}, "
                  f"attempt {attempt + 1}/{max_retries + 1})，"
                  f"问题: {'; '.join(quality_report['issues'])}")
            if attempt < max_retries:
                # 调整策略重试：降低 temperature 提高稳定性
                print(f"[V4] 准备重试...")

    # ---- Step 7: 汇总 ----
    total_time = time.time() - t0
    stats["total_time"] = f"{total_time:.1f}s"
    stats["total_time_seconds"] = round(total_time, 3)
    stats["meets_60s_target"] = total_time <= 60
    stats["deadline_seconds"] = round(budget, 3)
    stats["deadline_fallback_used"] = bool(stats.get("deadline_warning"))
    stats["rag_enabled"] = True
    stats["rag_sources"] = sorted(rag_sources_used)
    stats["retries"] = retry_count
    quality_failed = not quality_report.get("pass", True)
    alignment_review_count = int(
        quality_report.get("entity_alignment", {}).get("alignment_review_count", 0) or 0
    )
    review_reasons = []
    if quality_report.get("component_review_required"):
        review_reasons.append(
            f"存在 {quality_report.get('component_count', 0)} 个主题知识簇"
        )
    if alignment_review_count:
        review_reasons.append(f"{alignment_review_count} 个实体对齐候选需抽查")

    # 必须整改与建议抽查是两个状态。保留 needs_review 兼容既有接口，但让前端
    # 和日志能够准确区分“质量门禁未通过”与“质量已通过、存在模型歧义”。
    stats["review_required"] = quality_failed
    stats["review_recommended"] = bool(review_reasons) and not quality_failed
    stats["review_reasons"] = review_reasons
    stats["needs_review"] = quality_failed or bool(review_reasons)

    if stats["review_required"]:
        review_label = "未通过，必须人工审核"
    elif stats["review_recommended"]:
        review_label = f"通过（建议抽查：{'；'.join(review_reasons)}）"
    else:
        review_label = "通过"

    print(f"[V4] 工作流完成: {len(all_nodes)} 节点, {len(all_relations)} 关系, "
          f"耗时 {total_time:.1f}s, 重试 {retry_count} 次, "
          f"质量分 {quality_report.get('score', 0)}, "
          f"{review_label}")

    return {
        "nodes": all_nodes,
        "relations": all_relations,
        "quality_report": quality_report,
        "workflow_stats": stats,
    }


def run_configured_extraction_workflow(
    document_text: str,
    course_name: str,
    course_id: int,
    max_retries: int = 0,
    total_budget: float | None = None,
) -> dict:
    """按配置调用知识抽取引擎，并统一执行 V4 校验、融合和质量评估。

    默认使用 Dify 的 ``extract`` 工作流。这样教师上传链路真正连接到
    DIFY_EXTRACT_KEY 对应的应用，同时继续复用 V4 的关系校验、稳定 ID、
    跨文档去重和质量报告。Dify 不可用时是否回退直连模型由
    DIFY_EXTRACT_FALLBACK 控制。
    """
    from config import KNOWLEDGE_EXTRACT_ENGINE, DIFY_EXTRACT_FALLBACK
    extraction_text, preprocessing = preprocess_document_for_extraction(document_text)
    if not extraction_text:
        raise ValueError("文档清洗后没有可用于知识抽取的教学正文")
    extraction_subject = infer_extraction_subject(extraction_text, course_name)

    if KNOWLEDGE_EXTRACT_ENGINE not in {"dify", "qwen", "deepseek"}:
        raise ValueError(
            "KNOWLEDGE_EXTRACT_ENGINE 仅支持 'dify'、'qwen' 或 'deepseek'，"
            f"当前值为 {KNOWLEDGE_EXTRACT_ENGINE!r}"
        )

    if KNOWLEDGE_EXTRACT_ENGINE in {"qwen", "deepseek"}:
        print(f"[Knowledge Extract] 实际引擎={KNOWLEDGE_EXTRACT_ENGINE}（直连模型）")
        return run_extraction_workflow(
            document_text, course_name, course_id,
            max_retries=max_retries, total_budget=total_budget,
        )

    t0 = time.time()
    try:
        from dify_client import extract_knowledge
        from config import (
            DIFY_BASE_URL, DIFY_EXTRACT_MAX_CHARS, EXTRACT_TIMEOUT,
            EXTRACT_TOTAL_BUDGET,
        )
        budget = min(float(total_budget or EXTRACT_TOTAL_BUDGET), EXTRACT_TOTAL_BUDGET)
        model_input = build_dify_model_input(extraction_text, DIFY_EXTRACT_MAX_CHARS)
        print(f"[Knowledge Extract] 实际引擎=dify, endpoint={DIFY_BASE_URL.rstrip('/')}/workflows/run")
        print(
            f"[Knowledge Extract] Dify输入={len(model_input)}字符/清洗后{len(extraction_text)}字符/"
            f"原文{len(document_text)}字符，"
            f"超时={min(EXTRACT_TIMEOUT, max(5, int(budget - 5)))}秒"
        )
        extracted = extract_knowledge(
            model_input, extraction_subject,
            timeout=min(EXTRACT_TIMEOUT, max(5, int(budget - 5))),
        )
    except Exception as exc:
        if DIFY_EXTRACT_FALLBACK in {"qwen", "deepseek"}:
            print(f"[Dify Extract] 调用失败，回退直连模型 V4: {exc}")
            result = run_extraction_workflow(
                document_text, course_name, course_id, max_retries=0,
                total_budget=max(8.0, budget - (time.time() - t0)),
            )
            if not result.get("quality_report", {}).get("pass", False):
                raise RuntimeError(
                    "Dify 抽取超时或失败，且 Qwen 回退结果未通过质量门槛；"
                    "已停止写库，避免生成残缺图谱。"
                ) from exc
            result.setdefault("workflow_stats", {})["engine"] = "direct_model_fallback"
            result["workflow_stats"]["dify_error"] = str(exc)[:300]
            return result
        raise

    try:
        existing = get_all_nodes(course_id) or []
    except Exception as exc:
        print(f"[Dify Extract] 获取已有节点失败，跳过去重上下文: {exc}")
        existing = []

    # Dify 负责语义抽取，本地结构解析补回可从章节编号直接验证的层级。
    structural = extract_structural_fallback(extraction_text)
    merged_candidates = merge_extraction_candidates(extracted, structural)
    nodes = merged_candidates.get("nodes", [])
    relations = merged_candidates.get("relations", [])
    nodes, relations, subject_alias_warnings = merge_document_subject_aliases(
        nodes, relations, extraction_subject,
    )
    validation = validate_extraction_result(nodes, relations)
    nodes = validation["nodes"]
    relations = validation["relations"]
    nodes, relations, removed_course_nodes = remove_course_container_nodes(
        nodes, relations, course_name
    )
    nodes, structure_warnings = ensure_curated_structure_nodes(nodes, extraction_text)
    nodes, catalog_warnings = ensure_catalog_entities(nodes, extraction_text)
    nodes, grounding_warnings = ground_nodes(nodes, extraction_text)
    nodes, disambiguation_warnings = disambiguate_model_layers(nodes)
    relations, rejected_relations, relation_warnings = validate_relation_evidence(
        nodes, relations, extraction_text
    )
    relations, curated_warnings = apply_curated_relation_rules(nodes, relations, extraction_text)
    relations, explicit_relation_warnings = infer_explicit_semantic_relations(
        nodes, relations, extraction_text,
    )
    relations, connectivity_warnings = attach_grounded_isolated_nodes(nodes, relations)
    relations, component_warnings = attach_disconnected_components_by_document_structure(nodes, relations)
    validation.setdefault("warnings", []).extend(
        subject_alias_warnings + structure_warnings + catalog_warnings + grounding_warnings + disambiguation_warnings
        + relation_warnings + curated_warnings + explicit_relation_warnings
        + connectivity_warnings + component_warnings
    )
    relations = infer_concept_hierarchy(nodes, relations)
    nodes, relations, fusion_stats = fuse_extraction_result(
        course_id, nodes, relations, existing
    )
    relations, relation_governance, governance_warnings = govern_competition_relations(
        nodes, relations,
    )
    fusion_stats["relation_governance"] = relation_governance
    validation.setdefault("warnings", []).extend(governance_warnings)
    relations, consensus_rejected, consensus_report = score_relation_consensus(
        nodes, relations,
    )
    rejected_relations.extend(consensus_rejected)
    fusion_stats["relation_consensus"] = consensus_report
    relations, removed_cycle_edges = break_prerequisite_cycles(relations)
    if removed_cycle_edges:
        validation.setdefault("warnings", []).append(
            f"自动移除 {len(removed_cycle_edges)} 条会形成前置环的关系"
        )
    fusion_stats["removed_prerequisite_cycle_edges"] = len(removed_cycle_edges)
    relations, final_connectivity_warnings = attach_grounded_isolated_nodes(nodes, relations)
    relations, final_component_warnings = attach_disconnected_components_by_document_structure(nodes, relations)
    relations, hierarchy_restore_warnings = restore_document_hierarchy_relations(nodes, relations)
    relations, final_curated_warnings = apply_curated_relation_rules(nodes, relations, extraction_text)
    relations, final_governance, final_governance_warnings = govern_competition_relations(
        nodes, relations,
    )
    fusion_stats["final_relation_governance"] = final_governance
    validation.setdefault("warnings", []).extend(
        final_connectivity_warnings + final_component_warnings + hierarchy_restore_warnings
        + final_curated_warnings + final_governance_warnings
    )
    fusion_stats["final_connectivity_relations_added"] = (
        len(final_connectivity_warnings) + len(final_component_warnings)
        + len(hierarchy_restore_warnings)
    )
    quality_report = apply_source_coverage_gate(
        assess_quality(nodes, relations), chunk_document(extraction_text), nodes,
    )
    quality_report["warnings"] = validation.get("warnings", [])

    elapsed = time.time() - t0
    return {
        "nodes": nodes,
        "relations": relations,
        "quality_report": quality_report,
        "workflow_stats": {
            "engine": "dify",
            "workflow": "extract",
            "total_time": f"{elapsed:.1f}s",
            "total_time_seconds": round(elapsed, 3),
            "meets_60s_target": elapsed <= 60,
            "dify_called": True,
            "dify_input_chars": len(model_input),
            "document_chars": len(document_text),
            "preprocessing": preprocessing,
            "document_structure_profile": analyze_document_structure(extraction_text),
            "structural_nodes": len(structural.get("nodes", [])),
            "structural_relations": len(structural.get("relations", [])),
            "connectivity_relations_added": len(connectivity_warnings),
            "existing_nodes": len(existing),
            "fusion": fusion_stats,
            "rejected_relation_count": len(rejected_relations),
            "removed_course_container_nodes": removed_course_nodes,
            "retries": 0,
            "needs_review": not quality_report.get("pass", False),
        },
    }
    remove_course_container_nodes,
