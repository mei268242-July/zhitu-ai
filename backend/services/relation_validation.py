"""Evidence-first validation for extracted knowledge graph relations."""
from __future__ import annotations

import re
import json
import hashlib
from functools import lru_cache
from pathlib import Path

from services.relation_examples import aliases_for

NETWORK_RULES_FILE = Path(__file__).resolve().parent.parent / "data" / "network_relation_rules.json"
NETWORK_ENTITY_CATALOG_FILE = Path(__file__).resolve().parent.parent / "data" / "network_entity_catalog.json"

# These are domain concepts explicitly named by the source document but often
# omitted by the model because they appear inside an enumeration sentence.
# Adding them from an exact quote is safer than connecting sibling concepts to
# the course-title node (which is intentionally forbidden).
CURATED_STRUCTURE_NODES = (
    {
        "name": "交换方式",
        "type": "概念",
        "required_phrase": "核心交换方式",
        "description": "网络数据交换采用的基本方式分类。",
    },
    {
        "name": "协议分层结构",
        "type": "概念",
        "required_phrase": "协议分层结构的必要性",
        "description": "将复杂网络通信功能划分为相互协作层次的组织结构。",
    },
    {
        "name": "SDN控制器",
        "type": "工具",
        "required_phrase": "SDN控制器集中控制",
        "description": "软件定义网络中集中管理控制平面并下发转发规则的核心组件。",
    },
    {
        "name": "TCP/IP传输层",
        "type": "概念",
        "required_phrase": "TCP/IP传输层",
        "description": "TCP/IP参考模型中负责端到端数据传输的层次。",
    },
    {
        "name": "TCP/IP应用层",
        "type": "概念",
        "required_phrase": "TCP/IP应用层",
        "description": "TCP/IP参考模型中包含各种高层应用协议的层次。",
    },
    {
        "name": "目的系统",
        "type": "模型",
        "required_phrase": "源系统和目的系统之间",
        "description": "数据通信系统中接收、还原并输出消息的一侧。",
    },
    {
        "name": "发送器",
        "type": "工具",
        "required_phrase": "发送器编码后",
        "description": "把源点产生的数据转换为适合传输的信号。",
    },
)


ALLOWED_RELATION_TYPES = {
    "SUB_CONCEPT", "PREREQUISITE", "CONTAINS", "RELATED_TO",
    "EXTENDS_FROM", "APPLICATION", "CONTRASTS_WITH", "HAS_FEATURE",
}
RELATION_TYPE_ALIASES = {"RELATED": "RELATED_TO"}

# 赛题明确要求重点识别的三类横向语义关系。CONTAINS / SUB_CONCEPT 只承担
# 可视化层级骨架；其他细分语义在最终图谱中归并为 RELATED_TO，避免同一事实
# 被“扩展/对比/特征/相关”等近义边重复表达。
COMPETITION_SEMANTIC_TYPES = {"PREREQUISITE", "RELATED_TO", "APPLICATION"}
STRUCTURAL_BACKBONE_TYPES = {"CONTAINS", "SUB_CONCEPT"}
COMPETITION_GRAPH_TYPES = COMPETITION_SEMANTIC_TYPES | STRUCTURAL_BACKBONE_TYPES
LEGACY_TO_COMPETITION_TYPE = {
    "EXTENDS_FROM": "RELATED_TO",
    "CONTRASTS_WITH": "RELATED_TO",
    "HAS_FEATURE": "RELATED_TO",
}

PREREQUISITE_CUES = (
    "前提", "前置", "先掌握", "先学习", "必须先", "应先", "需要先",
    "学习基础", "基础知识", "在学习", "之前", "先理解", "先了解",
    "依赖于", "依赖", "建立在", "以此为基础", "在此基础上",
)
# 关系类型线索词（自然中文模式）
# 经验：原始词典太窄，导致"X 有三种 Y"这类中文常见的枚举表达被误拦截，
# 进而让图谱几乎全是孤立节点。下面扩展覆盖常见句式。
TYPE_CUES = {
    "SUB_CONCEPT": (
        "包括", "包含", "包含", "分为", "可分", "主要有", "由以下",
        # 常见自然句式：枚举/包含/分类
        "有", "其中", "有种", "有个", "有类", "类型有", "方式有",
        "分为", "划分", "分类", "种类", "类型", "方式", "方法",
        "部分", "组成", "构成", "包含", "组成", "构成",
        "模块", "环节", "阶段", "步骤", "层面", "结构", "要素",
    ),
    "CONTAINS": (
        "包括", "包含", "组成", "由", "构成",
        # 常见自然句式：列举子项
        "有", "其中", "有种", "有个", "有类", "字段", "首部", "尾部",
        "步骤", "阶段", "环节", "过程", "模块", "部分", "构成",
    ),
    "APPLICATION": (
        "使用", "采用", "用于", "应用", "实现", "完成",
        "支持", "完成", "支持", "负责", "进行", "通过", "基于",
        "适用于", "借助", "借助", "经由", "采用", "运行", "执行",
        "典型", "例如", "如",
    ),
    "EXTENDS_FROM": (
        "扩展", "基于", "在此基础上", "演进", "改进",
        "升级", "改进", "增强", "基于", "继承", "衍生", "发展",
    ),
    "CONTRASTS_WITH": (
        "相比", "对比", "区别", "不同", "而", "则",
        "而是", "而非", "而不是", "差别", "差异", "区别于", "不同于",
        "优于", "弱于", "好于", "差于",
    ),
    "RELATED_TO": (
        "相关", "对应", "映射", "关联", "负责", "提供",
        "联系", "相互", "关联", "关联到", "与", "和",
        "映射到", "对应到", "对应于", "关联于",
    ),
    "HAS_FEATURE": (
        "特点", "特征", "特性", "优点", "缺点", "优势", "不足", "性能",
        "具有", "具备", "表现为", "能够", "可以", "集中", "全局",
    ),
}

# 高频教材术语的“补漏”规则。它们不是领域常识硬连边：只有原文同时命中
# 指定端点和明确关系句式时才生效。其他关系仍由模型提出并经
# validate_relation_evidence 校验，防止通用关键词跨句误连。
EXPLICIT_SEMANTIC_RULES = (
    {"source": ("ADSL",), "target": ("DMT调制技术",), "relType": "APPLICATION",
     "patterns": (r"adsl.{0,100}(?:采用|使用|表示它使用).{0,24}(?:dmt|离散多音调)",)},
    {"source": ("DMT调制技术",), "target": ("频分复用", "频分多路复用"), "relType": "APPLICATION",
     "patterns": (r"(?:dmt|离散多音调).{0,30}采用频分复用",)},
    {"source": ("ADSL",), "target": ("自适应调制", "自适应调制技术"), "relType": "APPLICATION",
     "patterns": (r"adsl.{0,24}采用自适应调制",)},
    {"source": ("PCM体制",), "target": ("时分复用", "时分多路复用"), "relType": "APPLICATION",
     "patterns": (r"(?:pcm|脉码调制).{0,100}(?:采用|使用|用).{0,24}时分复用",)},
    {"source": ("CATV网", "CATV"), "target": ("频分复用", "频分多路复用"), "relType": "APPLICATION",
     "patterns": (r"catv网.{0,80}采用.{0,24}频分复用",)},
    {"source": ("光缆", "光纤"), "target": ("波分复用", "WDM"), "relType": "APPLICATION",
     "patterns": (r"(?:光缆|光纤).{0,100}(?:采用|使用).{0,24}(?:密集)?波分复用",)},
    {"source": ("波分复用", "WDM"), "target": ("密集波分复用", "DWDM"), "relType": "SUB_CONCEPT",
     "patterns": (r"(?:波分复用|wdm).{0,160}(?:密集波分复用|dwdm)",
                  r"(?:密集波分复用|dwdm).{0,80}(?:波分复用|wdm)",)},
    {"source": ("CATV网", "CATV"), "target": ("HFC网", "光纤同轴混合网（HFC网）", "HFC"), "relType": "PREREQUISITE",
     "patterns": (r"hfc网.{0,30}(?:在|基于).{0,36}catv.{0,24}基础.{0,30}开发",)},
    {"source": ("SONET",), "target": ("SDH",), "relType": "PREREQUISITE",
     "patterns": (r"以.{0,24}sonet.{0,12}为基础.{0,40}制定.{0,40}sdh",)},
    {"source": ("ADSL",), "target": ("ADSL2",), "relType": "PREREQUISITE",
     "patterns": (r"adsl2(?!\+).{0,60}第二代adsl",)},
    {"source": ("ADSL",), "target": ("ADSL2+",), "relType": "PREREQUISITE",
     "patterns": (r"adsl2\+.{0,60}第二代adsl",)},
    {"source": ("时分复用", "TDM"), "target": ("统计时分复用", "STDM"), "relType": "PREREQUISITE",
     "patterns": (r"统计时分复用(?:stdm)?.{0,30}(?:是|是一种)改进的时分复用",)},
    {"source": ("SONET",), "target": ("SDH",), "relType": "CONTRASTS_WITH",
     "patterns": (r"(?:sdh.{0,10}(?:与|和)sonet|sonet.{0,10}(?:与|和)sdh).{0,40}(?:不同点|区别|差异)",)},
    {"source": ("SONET",), "target": ("物理层", "OSI物理层"), "relType": "RELATED_TO",
     "patterns": (r"sonet.{0,30}(?:对应于|对应).{0,20}(?:osi)?物理层",)},
)


def _has_sub_concept_or_contains_heuristic(
    evidence: str, source_name: str, target_name: str, rel_type: str,
) -> bool:
    """SUB_CONCEPT/CONTAINS 的枚举模式启发式。

    自然中文常见模式：
        "X 有三种 Y：Y1、Y2 和 Y3。"
        "X 由 Y1、Y2、Y3 构成。"
        "X 包括 Y1、Y2、Y3。"
        "X 的主要 Y 是 Y1、Y2、Y3。"
        "X 包括 Y1、Y2、Y3 等字段。"

    只要 evidence 同时包含两端点名字，并且包含顿号/逗号/和 等并列标点，
    或者包含"有/包括/包含/由/构成/分为"等枚举词，即可视为枚举表达。
    """
    if not evidence:
        return False
    if rel_type not in {"SUB_CONCEPT", "CONTAINS"}:
        return False
    normalized = normalize_text(evidence)
    if not normalized:
        return False
    # 端点名字必须都出现在 evidence 中
    source_aliases = aliases_for(source_name)
    target_aliases = aliases_for(target_name)
    if not any(alias and alias in normalized for alias in source_aliases):
        return False
    if not any(alias and alias in normalized for alias in target_aliases):
        return False
    # 必须包含枚举并列标点
    enum_separators = ("、", ",", "，", "和", "与", "及", "或")
    if not any(sep in evidence for sep in enum_separators):
        return False
    # 至少包含一个枚举/包含信号词
    enum_signals = (
        "有", "包括", "包含", "由", "构成", "组成", "分为", "可分",
        "其中", "种类", "类型", "方式", "方法", "模块", "字段",
        "步骤", "环节", "阶段", "层面", "部分", "结构", "要素",
    )
    return any(signal in evidence for signal in enum_signals)


def normalize_text(value: str) -> str:
    # 保留标准名称中具有语义的“+”（例如 ADSL2+）。
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff+]", "", str(value or "").lower())


def normalize_relation_type(value: str) -> str:
    relation_type = str(value or "").strip().upper()
    return RELATION_TYPE_ALIASES.get(relation_type, relation_type)


def _evidence_units(document_text: str) -> list[str]:
    units = []
    for paragraph in re.split(r"\n\s*\n|(?<=[。！？；!?;])", document_text or ""):
        value = paragraph.strip()
        if value and len(normalize_text(value)) >= 4:
            units.append(value)
    return units


def _name_matches(text: str, name: str) -> bool:
    normalized = normalize_text(text)
    return any(alias and alias in normalized for alias in aliases_for(name))


def _concept_forms(name: str) -> set[str]:
    forms = set(aliases_for(name))
    suffixes = ("参考模型", "模型", "协议", "服务", "技术", "机制", "控制器")
    for form in list(forms):
        for suffix in suffixes:
            normalized_suffix = normalize_text(suffix)
            # Two-character Chinese bases such as “网络” from “网络协议” are
            # far too broad and can turn a comparison paragraph into false
            # hierarchy evidence. Keep only sufficiently distinctive bases.
            if form.endswith(normalized_suffix) and len(form) - len(normalized_suffix) >= 3:
                forms.add(form[:-len(normalized_suffix)])
    forms.update(token.lower() for token in re.findall(r"[A-Za-z][A-Za-z0-9/+-]*", name or ""))
    return {form for form in forms if len(form) >= 2}


def _strict_explicit_forms(name: str) -> set[str]:
    """Return only unexpanded forms safe for generic semantic edge recovery."""
    normalized = normalize_text(name)
    forms = {normalized} if normalized else set()
    # An acronym is safe only when it is the complete entity name. Extracting
    # “ADSL” from “ADSL接入网组成” would falsely mark that composite node as
    # mentioned in every sentence that merely contains ADSL.
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9/+.\-]*", (name or "").strip()):
        forms.add((name or "").strip().lower())
    # Two-character Chinese words such as “复用/调制/光纤” occur inside many
    # longer concepts. Domain-reviewed rules can still connect them safely.
    return {form for form in forms if len(form) >= 3}


def _name_matches_relaxed(text: str, name: str) -> bool:
    normalized = normalize_text(text)
    return any(form in normalized for form in _concept_forms(name))


def _find_unit(units: list[str], *names: str) -> str:
    for unit in units:
        if all(_name_matches(unit, name) for name in names if name):
            return unit
    return ""


def _find_unit_with_index(units: list[str], *names: str, relaxed: bool = False) -> tuple[int | None, str]:
    matcher = _name_matches_relaxed if relaxed else _name_matches
    for index, unit in enumerate(units):
        if all(matcher(unit, name) for name in names if name):
            return index, unit
    return None, ""


def _find_best_relation_evidence(units: list[str], source_name: str, target_name: str, rel_type: str) -> str:
    cues = TYPE_CUES.get(rel_type, ())
    candidates = [
        unit for unit in units
        if _name_matches_relaxed(unit, source_name) and _name_matches_relaxed(unit, target_name)
    ]
    if not candidates:
        return ""
    return max(candidates, key=lambda unit: (sum(cue in unit for cue in cues), -len(unit)))


def _verify_provided_evidence(evidence: str, document_text: str) -> bool:
    normalized = normalize_text(evidence)
    return bool(normalized and len(normalized) >= 6 and normalized in normalize_text(document_text))


def _prerequisite_direction_supported(evidence: str, source_name: str, target_name: str) -> bool:
    """Verify that the quoted teaching-order wording supports source -> target."""
    normalized = normalize_text(evidence)
    for source in aliases_for(source_name):
        for target in aliases_for(target_name):
            if not source or not target:
                continue
            patterns = (
                rf"{re.escape(target)}.*(?:之前|前提).*(?:先掌握|先学习|掌握|学习)?{re.escape(source)}",
                rf"(?:先掌握|先学习|先理解|先了解|必须先|应先|需要先){re.escape(source)}.*{re.escape(target)}",
                rf"{re.escape(source)}.*(?:是|作为).*(?:{re.escape(target)}).*(?:前提|基础)",
                rf"{re.escape(source)}.*(?:前提|基础).*(?:{re.escape(target)})",
                rf"(?:学习|理解|掌握)?{re.escape(target)}.*(?:依赖于|依赖|建立在|要求具备|需要掌握).*(?:{re.escape(source)})",
                rf"{re.escape(target)}.*(?:以|把){re.escape(source)}.*(?:为基础|作为基础)",
                rf"(?:先|首先).*(?:学习|理解|掌握|了解)?{re.escape(source)}.*(?:再|然后|进而|随后).*(?:学习|理解|掌握|分析)?{re.escape(target)}",
                # “B 在 A 基础上开发 / B 是改进的 A”也是明确概念依赖。
                rf"{re.escape(target)}.*(?:基于|在).*{re.escape(source)}.*(?:基础|改进|演进|发展|衍生)",
                rf"(?:以|基于).*{re.escape(source)}.*(?:为基础|作为基础).*(?:制定|开发|发展|演进|改进|衍生).*{re.escape(target)}",
                rf"{re.escape(target)}.*(?:第二代|新一代|改进版|增强版|升级版|改进的).*{re.escape(source)}",
            )
            if any(re.search(pattern, normalized) for pattern in patterns):
                return True
    return False


def _application_direction_supported(evidence: str, source_name: str, target_name: str) -> bool:
    """Validate the user/category -> applied technology/example direction."""
    normalized = normalize_text(evidence)
    connector = r"(?:使用|采用|用于|应用|通过|典型协议是|典型技术是|包括|例如|如)"
    for source in _concept_forms(source_name):
        for target in _concept_forms(target_name):
            if re.search(rf"{re.escape(source)}.*{connector}.*{re.escape(target)}", normalized):
                return True
    return False


def ground_nodes(nodes: list[dict], document_text: str) -> tuple[list[dict], list[str]]:
    """Replace model summaries with exact source sentences whenever possible."""
    units = _evidence_units(document_text)
    warnings = []
    grounded = []

    def exact_supplied_unit_index(supplied_text: str) -> int | None:
        supplied_key = normalize_text(supplied_text)
        if not supplied_key:
            return None
        for index, unit in enumerate(units):
            unit_key = normalize_text(unit)
            if supplied_key == unit_key or supplied_key in unit_key or unit_key in supplied_key:
                return index
        return None

    for raw_node in nodes:
        node = dict(raw_node)
        original_evidence_method = node.get("evidence_method")
        supplied = str(node.get("source_text") or "").strip()
        supplied_verified = _verify_provided_evidence(supplied, document_text)
        structural_source = original_evidence_method == "document_structure"
        semantic_outline_source = original_evidence_method == "document_semantic_outline"
        if supplied_verified and (
            structural_source or semantic_outline_source
            or _name_matches_relaxed(supplied, node.get("name", ""))
        ):
            node["source_verified"] = True
            # 后续章节归属补连依赖 document_structure，不能在原文校验时覆盖它。
            node["evidence_method"] = (
                "document_structure" if structural_source
                else "document_semantic_outline" if semantic_outline_source
                else "model_exact_quote"
            )
            source_index = exact_supplied_unit_index(supplied)
            if source_index is None:
                source_index, _ = _find_unit_with_index(units, node.get("name", ""), relaxed=False)
            if source_index is None:
                source_index, _ = _find_unit_with_index(units, node.get("name", ""), relaxed=True)
            node["source_unit_index"] = source_index
        else:
            source_index, exact_unit = _find_unit_with_index(units, node.get("name", ""), relaxed=False)
            if not exact_unit:
                source_index, exact_unit = _find_unit_with_index(units, node.get("name", ""), relaxed=True)
            if exact_unit:
                node["source_text"] = exact_unit
                node["source_verified"] = True
                node["evidence_method"] = "term_matched_source"
                node["source_unit_index"] = source_index
            else:
                node["source_verified"] = False
                node["evidence_method"] = "unverified"
                node["source_unit_index"] = None
                warnings.append(f"知识点“{node.get('name', '')}”未找到可核验原文")
        if node.get("source_verified") is True:
            support = f"{node.get('name', '')} {node.get('source_text', '')}"
            acronym_pattern = r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9/+.-]{1,15}(?![A-Za-z0-9])"
            supported_acronyms = {
                token.upper() for token in re.findall(acronym_pattern, support)
            }
            for field in ("description", "definition"):
                summary = str(node.get(field) or "").strip()
                summary_acronyms = {
                    token.upper() for token in re.findall(acronym_pattern, summary)
                }
                # 模型把邻段 FDM 写进 TDM 定义时，实体仍可命中原文，但解释事实已错。
                # 任何原文/名称都不支持的显式缩写都视为上下文串段，退回原文句。
                if summary_acronyms - supported_acronyms:
                    node[field] = str(node.get("source_text") or "")[:180]
                    warnings.append(f"知识点“{node.get('name', '')}”的{field}含原文不支持缩写，已回退原文")
        grounded.append(node)
    return grounded, warnings


def ensure_curated_structure_nodes(nodes: list[dict], document_text: str) -> tuple[list[dict], list[str]]:
    """Recover explicitly stated structural nodes that enumeration extraction missed."""
    result = [dict(node) for node in nodes]
    existing = {normalize_text(node.get("name")) for node in result}
    units = _evidence_units(document_text)
    warnings = []
    for spec in CURATED_STRUCTURE_NODES:
        name = spec["name"]
        if normalize_text(name) in existing:
            continue
        source_index = next(
            (index for index, unit in enumerate(units) if spec["required_phrase"] in unit),
            None,
        )
        if source_index is None:
            continue
        digest = hashlib.sha1(normalize_text(name).encode("utf-8")).hexdigest()[:12]
        source_text = units[source_index]
        result.append({
            "id": f"curated_{digest}",
            "name": name,
            "type": spec["type"],
            "description": spec["description"],
            "definition": spec["description"],
            "source_text": source_text,
            "source_verified": True,
            "source_unit_index": source_index,
            "evidence_method": "curated_exact_source",
        })
        existing.add(normalize_text(name))
        warnings.append(f"依据原文枚举补全结构知识点：{name}")
    return result, warnings


@lru_cache(maxsize=1)
def _load_network_entity_catalog() -> tuple[dict, ...]:
    if not NETWORK_ENTITY_CATALOG_FILE.is_file():
        return ()
    data = json.loads(NETWORK_ENTITY_CATALOG_FILE.read_text(encoding="utf-8"))
    return tuple(item for item in data if isinstance(item, dict) and item.get("name"))


def ensure_catalog_entities(nodes: list[dict], document_text: str) -> tuple[list[dict], list[str]]:
    """Recover reviewed domain terms only when an exact source occurrence exists."""
    result = [dict(node) for node in nodes]
    existing = {normalize_text(node.get("name")) for node in result}
    units = _evidence_units(document_text)
    warnings = []
    for spec in _load_network_entity_catalog():
        name = str(spec["name"])
        if normalize_text(name) in existing:
            continue
        aliases = [name, *(spec.get("aliases") or [])]
        source_index, source_text = next((
            (index, unit) for index, unit in enumerate(units)
            if any(normalize_text(alias) in normalize_text(unit) for alias in aliases if alias)
        ), (None, ""))
        if source_index is None:
            continue
        digest = hashlib.sha1(normalize_text(name).encode("utf-8")).hexdigest()[:12]
        result.append({
            "id": f"catalog_{digest}", "name": name,
            "type": spec.get("type", "概念"),
            "description": source_text[:180], "definition": source_text[:180],
            "source_text": source_text, "source_verified": True,
            "source_unit_index": source_index, "evidence_method": "catalog_exact_source",
        })
        existing.add(normalize_text(name))
        warnings.append(f"依据原文补全标准术语实体：{name}")
    return result, warnings


def disambiguate_model_layers(nodes: list[dict]) -> tuple[list[dict], list[str]]:
    """Use stable model-qualified layer names across repeated extractions."""
    osi_layers = {"物理层", "数据链路层", "网络层", "传输层", "会话层", "表示层", "应用层"}
    tcp_ip_layers = {"网络接口层", "互联网层", "传输层", "应用层"}
    result, warnings = [], []
    for raw_node in nodes:
        node = dict(raw_node)
        name = str(node.get("name") or "")
        source_text = str(node.get("source_text") or "")
        if name in osi_layers and f"OSI{name}" in source_text:
            node["name"] = f"OSI{name}"
            warnings.append(f"同名层次已消歧：{name} → OSI{name}")
        elif name in tcp_ip_layers and f"TCP/IP{name}" in source_text:
            node["name"] = f"TCP/IP{name}"
            warnings.append(f"模型层次名称已规范：{name} → TCP/IP{name}")
        result.append(node)
    return result, warnings


def validate_relation_evidence(
    nodes: list[dict], relations: list[dict], document_text: str,
) -> tuple[list[dict], list[dict], list[str]]:
    """Keep relations whose direction/type is supported by an exact source unit."""
    node_by_id = {str(node.get("id")): node for node in nodes if node.get("id")}
    units = _evidence_units(document_text)
    accepted, rejected, warnings = [], [], []
    seen = set()

    for raw_relation in relations:
        relation = dict(raw_relation)
        source = str(relation.get("source") or "")
        target = str(relation.get("target") or "")
        rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
        source_node, target_node = node_by_id.get(source), node_by_id.get(target)
        reason = ""
        if not source_node or not target_node or source == target:
            reason = "关系端点不存在或形成自环"
        elif rel_type not in ALLOWED_RELATION_TYPES:
            reason = f"不支持的关系类型 {rel_type or '(空)'}"

        if reason:
            relation["rejection_reason"] = reason
            rejected.append(relation)
            continue

        source_name, target_name = source_node.get("name", ""), target_node.get("name", "")
        if rel_type in {"SUB_CONCEPT", "CONTAINS"} and (
            (str(source_name).startswith("TCP/IP") and str(target_name).startswith("OSI"))
            or (str(source_name).startswith("OSI") and str(target_name).startswith("TCP/IP"))
        ):
            relation.update({
                "relType": rel_type,
                "rejection_reason": "不同参考模型的专属层次不能建立包含或子概念关系",
            })
            rejected.append(relation)
            warnings.append(f"已拦截跨模型层级：{source_name} → {target_name}（{rel_type}）")
            continue
        supplied = str(relation.get("evidence") or relation.get("source_text") or "").strip()
        evidence = supplied if _verify_provided_evidence(supplied, document_text) else ""
        if not evidence or not (_name_matches_relaxed(evidence, source_name) and _name_matches_relaxed(evidence, target_name)):
            evidence = _find_best_relation_evidence(units, source_name, target_name, rel_type)

        source_index = source_node.get("source_unit_index")
        target_index = target_node.get("source_unit_index")
        structural_evidence = ""
        trusted_position_inference = (
            relation.get("review_status") == "structural_inference"
            and relation.get("inference_basis") in {
                "document_structure", "document_structure_position",
                "document_structure_parent", "stage2_topic_scope",
            }
        )
        if (
            rel_type in {"SUB_CONCEPT", "CONTAINS", "RELATED_TO", "CONTRASTS_WITH"}
            and trusted_position_inference
            and isinstance(source_index, int) and isinstance(target_index, int)
            and (
                0 <= target_index - source_index <= 10
                if rel_type in {"SUB_CONCEPT", "CONTAINS"}
                else abs(target_index - source_index) <= 10
            )
            and source_node.get("source_verified") is True
            and target_node.get("source_verified") is True
        ):
            structural_evidence = (
                f"[相邻教材段落] {source_node.get('source_text', '')} || "
                f"{target_node.get('source_text', '')}"
            )

        structural = (
            relation.get("review_status") == "structural_inference"
            and bool(source_node.get("hierarchy_anchor"))
            and rel_type in {"SUB_CONCEPT", "CONTAINS"}
            and target_node.get("source_verified") is True
        )
        document_structural = (
            relation.get("review_status") == "structural_inference"
            and relation.get("inference_basis") == "document_structure"
            and rel_type in {"SUB_CONCEPT", "CONTAINS"}
            and source_node.get("source_verified") is True
            and target_node.get("source_verified") is True
        )
        topic_scoped = (
            relation.get("review_status") == "structural_inference"
            and relation.get("inference_basis") == "stage2_topic_scope"
            and rel_type == "SUB_CONCEPT"
            and normalize_text(target_node.get("topic_scope")) == normalize_text(source_name)
            and source_node.get("source_verified") is True
            and target_node.get("source_verified") is True
        )
        if rel_type == "APPLICATION" and evidence:
            forward = _application_direction_supported(evidence, source_name, target_name)
            reverse = _application_direction_supported(evidence, target_name, source_name)
            if not forward and reverse:
                source, target = target, source
                source_node, target_node = target_node, source_node
                source_name, target_name = target_name, source_name
                relation["direction_corrected"] = True
                warnings.append(f"已依据原文纠正 APPLICATION 方向：{source_name} → {target_name}")
            elif not forward:
                reason = "原文不足以支持 APPLICATION 当前方向"

        if rel_type == "PREREQUISITE":
            if not evidence or not any(cue in evidence for cue in PREREQUISITE_CUES):
                reason = "前置知识缺少明确的学习顺序原文证据"
            elif not _prerequisite_direction_supported(evidence, source_name, target_name):
                reason = "原文教学顺序不支持当前前置关系方向"
        elif not reason and not structural and not document_structural and not topic_scoped and not structural_evidence:
            cues = TYPE_CUES.get(rel_type, ())
            if not evidence:
                reason = "原文中未找到同时支持两个端点的证据"
            elif cues and not any(cue in evidence for cue in cues):
                # 先尝试枚举模式启发式：端点都在 evidence 中且含并列标点+枚举词
                if not _has_sub_concept_or_contains_heuristic(
                    evidence, source_name, target_name, rel_type,
                ):
                    reason = f"原文不足以支持 {rel_type} 类型或方向"

        if reason:
            relation.update({"relType": rel_type, "rejection_reason": reason})
            rejected.append(relation)
            warnings.append(f"已拦截 {source_name} → {target_name}（{rel_type}）：{reason}")
            continue

        key = (source, target, rel_type)
        if key in seen:
            continue
        seen.add(key)
        relation.update({
            "source": source,
            "target": target,
            "relType": rel_type,
            "evidence": evidence or structural_evidence or str(relation.get("evidence") or ""),
            "evidence_verified": bool(evidence or structural_evidence or document_structural or topic_scoped),
            "review_status": "verified" if evidence else "structured_verified" if (structural_evidence or document_structural or topic_scoped) else "structural_inference",
        })
        supplied_confidence = relation.get("confidence")
        try:
            confidence = float(supplied_confidence)
        except (TypeError, ValueError):
            confidence = 0.9 if evidence else 0.82 if structural_evidence else 0.65
        if confidence <= 0 and (evidence or structural_evidence or document_structural):
            confidence = 0.9 if evidence else 0.82
        relation["confidence"] = max(0.0, min(1.0, confidence))
        accepted.append(relation)

    return accepted, rejected, warnings


def _first_form_position(text: str, node_name: str) -> tuple[int, str]:
    candidates = []
    for form in _concept_forms(node_name):
        if not form:
            continue
        # 中文教材经 normalize_text 后会把 “SONET 和 SDH” 压成
        # “sonetsdh”，因此不能依赖英文单词边界；标准缩写用精确子串即可。
        position = text.find(form)
        if position >= 0:
            candidates.append((position, form))
    return min(candidates, default=(-1, ""), key=lambda item: item[0])


def _explicit_relation_type(
    evidence: str, source_name: str, target_name: str, *, strict: bool = False,
) -> str:
    """Classify only explicit, direction-bearing wording between two entities."""
    text = normalize_text(evidence)
    evidence_clauses = [normalize_text(clause) for clause in re.split(r"[，,；;。！？!?]", evidence) if normalize_text(clause)]
    if re.search(r"(?:^|\d)(?:试比较|试说明|试解释|试讨论|思考题|练习题)", text):
        return ""

    if strict:
        # 通用补边不能使用去掉“技术/模型/协议”等后缀后的宽松词形，否则
        # “传输媒体/导向传输媒体”等重叠名称会在同一段中两两误连。
        source_forms = sorted(_strict_explicit_forms(source_name), key=len, reverse=True)
        target_forms = sorted(_strict_explicit_forms(target_name), key=len, reverse=True)
    else:
        source_forms = sorted(_concept_forms(source_name), key=len, reverse=True)
        target_forms = sorted(_concept_forms(target_name), key=len, reverse=True)

    def token(form: str) -> str:
        return re.escape(form)

    for source_form in source_forms:
        for target_form in target_forms:
            if not source_form or not target_form or source_form == target_form:
                continue
            source = token(source_form)
            target = token(target_form)
            # 赛题核心：显式教学顺序或明确概念依赖。循环两种端点顺序调用本
            # 函数，因此这里只判断 source -> target 的方向。
            prerequisite_patterns = (
                rf"{target}.{{0,10}}(?:之前|前提).{{0,20}}(?:先掌握|先学习|先理解|先了解|必须先|应先|需要先|掌握|学习)?{source}",
                rf"(?:先掌握|先学习|先理解|先了解|必须先|应先|需要先){source}.{{0,32}}{target}",
                rf"{source}.{{0,18}}(?:是|作为).{{0,18}}{target}.{{0,12}}(?:前提|基础)",
                rf"{target}.{{0,24}}(?:依赖于|依赖|建立在|要求具备|需要掌握).{{0,18}}{source}",
                rf"{target}.{{0,18}}(?:以|把){source}.{{0,8}}(?:为基础|作为基础)",
                rf"(?:先|首先).{{0,8}}(?:学习|理解|掌握|了解)?{source}.{{0,24}}(?:再|然后|进而|随后).{{0,12}}(?:学习|理解|掌握|分析)?{target}",
                rf"{target}.{{0,20}}(?:基于|在).{{0,16}}{source}.{{0,12}}(?:基础|改进|演进|发展|衍生)",
                rf"(?:以|基于).{{0,8}}{source}.{{0,8}}(?:为基础|作为基础).{{0,20}}(?:制定|开发|发展|演进|改进|衍生).{{0,12}}{target}",
                rf"{target}.{{0,18}}(?:第二代|新一代|改进版|增强版|升级版|改进的).{{0,18}}{source}",
            )
            if any(re.search(pattern, text) for pattern in prerequisite_patterns):
                return "PREREQUISITE"
            # 方向明确的“主体采用技术”模式，限制端点距离，避免从长段落里跨句拼关系。
            application_cues = "采用|使用|利用|借助" if strict else "采用|使用|利用|借助|应用|通过"
            source_gap = 6 if strict else 24
            target_gap = 5 if strict else 24
            if re.search(
                rf"{source}.{{0,{source_gap}}}(?:{application_cues}).{{0,{target_gap}}}{target}", text,
            ):
                return "APPLICATION"
            # “HFC 在 CATV 基础上开发”或“以 SONET 为基础制定 SDH”。
            if strict:
                extends_from = (
                    re.search(
                        rf"{source}.{{0,8}}(?:基于|在).{{0,20}}{target}.{{0,8}}基础.{{0,12}}(?:开发|制定|发展|演进|改进|衍生)", text,
                    )
                    or re.search(
                        rf"(?:以|基于).{{0,6}}{target}.{{0,6}}(?:为|的)?基础.{{0,12}}(?:制定|开发|发展|演进|改进|衍生).{{0,10}}{source}", text,
                    )
                    or re.search(
                        rf"{source}.{{0,8}}(?:是|为)?(?:第二代|新一代|改进版|增强版|升级版).{{0,8}}{target}", text,
                    )
                )
            else:
                extends_from = (
                    re.search(
                        rf"{source}.{{0,20}}(?:基于|在|从).{{0,12}}{target}.{{0,12}}基础.{{0,16}}(?:开发|制定|发展|演进|改进|衍生)", text,
                    )
                    or re.search(
                        rf"(?:以|基于|在).{{0,8}}{target}.{{0,8}}(?:为|的)?基础.{{0,16}}(?:制定|开发|发展|演进|改进|衍生).{{0,12}}{source}", text,
                    )
                    or re.search(
                        rf"{source}.{{0,18}}(?:第二代|新一代|改进版|增强版|升级版|由).{{0,18}}{target}", text,
                    )
                )
            if extends_from:
                return "EXTENDS_FROM"
            same_clause = any(source_form in clause and target_form in clause for clause in evidence_clauses)
            if same_clause and re.search(
                rf"{source}.{{0,20}}(?:对应|相当于|映射到|等同于).{{0,20}}{target}", text,
            ):
                return "RELATED_TO"
            if same_clause and re.search(
                rf"{source}.{{0,12}}(?:与|和){target}.{{0,18}}(?:相关|关联|联系|协同|配合|共同作用)", text,
            ) or re.search(
                rf"{source}.{{0,12}}(?:关联|联系|相关于){target}", text,
            ) and same_clause:
                return "RELATED_TO"
            if re.search(
                rf"{source}.{{0,24}}(?:相比|比较|区别于|不同于|优于|低于|高于).{{0,24}}{target}", text,
            ) or re.search(
                rf"{source}.{{0,16}}(?:与|和).{{0,8}}{target}.{{0,24}}(?:不同点|区别|差异)", text,
            ):
                return "CONTRASTS_WITH"
    return ""


def infer_explicit_semantic_relations(
    nodes: list[dict], relations: list[dict], document_text: str,
) -> tuple[list[dict], list[str]]:
    """Recover non-hierarchical relations from explicit source wording.

    Unlike connectivity repair, this function never creates an edge from mere
    co-occurrence. Both grounded endpoints and a direction/type cue must appear in
    the same source paragraph.
    """
    grounded = [node for node in nodes if node.get("id") and node.get("source_verified") is True]
    result = [dict(relation) for relation in relations]
    seen = {
        (str(relation.get("source")), str(relation.get("target")), normalize_relation_type(relation.get("relType") or relation.get("relation")))
        for relation in result
    }
    by_name = {normalize_text(node.get("name")): node for node in grounded}
    units = _evidence_units(document_text)
    warnings = []
    for rule in EXPLICIT_SEMANTIC_RULES:
        source = next((by_name.get(normalize_text(name)) for name in rule["source"] if by_name.get(normalize_text(name))), None)
        target = next((by_name.get(normalize_text(name)) for name in rule["target"] if by_name.get(normalize_text(name))), None)
        if not source or not target or source is target:
            continue
        evidence = next((
            unit for unit in units
            if any(re.search(pattern, normalize_text(unit)) for pattern in rule["patterns"])
        ), "")
        if not evidence:
            continue
        source_id, target_id, rel_type = str(source["id"]), str(target["id"]), rule["relType"]
        key = (source_id, target_id, rel_type)
        reverse_key = (target_id, source_id, rel_type)
        if key in seen or (rel_type == "CONTRASTS_WITH" and reverse_key in seen):
            continue
        seen.add(key)
        result.append({
            "source": source_id, "target": target_id, "relType": rel_type,
            "evidence": evidence, "evidence_verified": True,
            "confidence": 0.96, "review_status": "explicit_pattern_verified",
            "inference_basis": "reviewed_explicit_relation_rule",
        })
        warnings.append(
            f"依据原文明示关系补全：{source.get('name')} → {target.get('name')}（{rel_type}）"
        )

    # 上面的课程规则只覆盖少量高频术语。教材里还存在大量同样明确、但无法
    # 预先穷举实体名称的句式（例如“A采用B”“A基于B发展”“A与B不同”）。
    # 旧实现虽然提供了 _explicit_relation_type 通用判定器，却从未调用它，
    # 导致图谱最终几乎只剩章节父子边。这里按原文段落先找出共同出现的已核验
    # 实体，再使用严格的方向和距离模式补充横向语义边；不会依据单纯共现补边。
    for unit in units:
        normalized_unit = normalize_text(unit)
        if not normalized_unit or re.search(
            r"(?:^|\d)(?:试比较|试说明|试解释|试讨论|思考题|练习题)",
            normalized_unit,
        ):
            continue

        candidates = []
        for node in grounded:
            name = str(node.get("name") or "")
            spans = []
            for form in _strict_explicit_forms(name):
                pattern = re.escape(form)
                if re.fullmatch(r"[a-z][a-z0-9/+.-]*", form):
                    # “TCP”不能仅因出现在“TCP/IP网络接口层”中就算作独立实体。
                    pattern = rf"(?<![a-z0-9/+.-]){pattern}(?![a-z0-9/+.-])"
                spans.extend((match.start(), match.end()) for match in re.finditer(pattern, normalized_unit))
            if spans:
                candidates.append((node, spans))

        # 仅作为另一个更长实体名称子串出现的不算独立提及。例如
        # “统计时分复用”不能同时证明“时分复用”和“复用”也被单独讨论。
        mentioned = []
        for node, spans in candidates:
            independently_mentioned = any(
                not any(
                    other is not node and other_start <= start and end <= other_end
                    and (other_end - other_start) > (end - start)
                    for other, other_spans in candidates
                    for other_start, other_end in other_spans
                )
                for start, end in spans
            )
            if independently_mentioned:
                mentioned.append(node)

        # 一个长段落若命中太多术语，实体两两组合容易产生跨句误连。严格模式
        # 本身还会限制端点距离，这里再加数量上限，只处理信息边界清晰的段落。
        if len(mentioned) < 2 or len(mentioned) > 12:
            continue

        for source in mentioned:
            for target in mentioned:
                if source is target:
                    continue
                source_name = normalize_text(source.get("name"))
                target_name = normalize_text(target.get("name"))
                # “ADSL”和“ADSL接入网组成”这类名称共享完整词形时，单靠
                # 字符位置无法证明段落同时提到了两个独立实体。
                if source_name in target_name or target_name in source_name:
                    continue
                source_id, target_id = str(source["id"]), str(target["id"])
                rel_type = _explicit_relation_type(
                    unit, str(source.get("name") or ""), str(target.get("name") or ""),
                    strict=True,
                )
                if not rel_type:
                    continue
                key = (source_id, target_id, rel_type)
                reverse_key = (target_id, source_id, rel_type)
                if key in seen or (rel_type == "CONTRASTS_WITH" and reverse_key in seen):
                    continue
                seen.add(key)
                result.append({
                    "source": source_id,
                    "target": target_id,
                    "relType": rel_type,
                    "evidence": unit,
                    "evidence_verified": True,
                    "confidence": 0.94,
                    "review_status": "explicit_pattern_verified",
                    "inference_basis": "generic_explicit_relation_pattern",
                })
                warnings.append(
                    f"依据原文明示句式补全：{source.get('name')} → "
                    f"{target.get('name')}（{rel_type}）"
                )
    return result, warnings


@lru_cache(maxsize=1)
def _load_network_relation_rules() -> tuple[dict, ...]:
    if not NETWORK_RULES_FILE.is_file():
        return ()
    data = json.loads(NETWORK_RULES_FILE.read_text(encoding="utf-8"))
    return tuple(item for item in data if isinstance(item, dict))


def apply_curated_relation_rules(
    nodes: list[dict], relations: list[dict], document_text: str,
) -> tuple[list[dict], list[str]]:
    """Apply reviewed course-domain mappings only when both grounded nodes exist."""
    by_name = {normalize_text(node.get("name")): node for node in nodes if node.get("id")}
    result = [dict(relation) for relation in relations]
    warnings = []
    for rule in _load_network_relation_rules():
        source_node = by_name.get(normalize_text(rule.get("source")))
        if not source_node or source_node.get("source_verified") is not True:
            continue
        for target_name in rule.get("targets", []):
            target_node = by_name.get(normalize_text(target_name))
            if not target_node or target_node.get("source_verified") is not True:
                continue
            source_id, target_id = str(source_node["id"]), str(target_node["id"])
            rel_type = normalize_relation_type(rule.get("relType"))
            # immediateParent 只用于人工审定的“直接父级”规则。它会移除由
            # 最近标题兜底造成的错误扁平父边，但保留模型明确抽取的语义边和
            # 非层级关系，避免为了连通率篡改知识含义。
            if rule.get("immediateParent") and rel_type in {"SUB_CONCEPT", "CONTAINS"}:
                result = [
                    relation for relation in result
                    if not (
                        str(relation.get("target")) == target_id
                        and str(relation.get("source")) != source_id
                        and normalize_relation_type(relation.get("relType") or relation.get("relation"))
                        in {"SUB_CONCEPT", "CONTAINS"}
                        and (
                            str(relation.get("review_status") or "")
                            in {"structural_inference", "structured_verified"}
                            or str(relation.get("inference_basis") or "") in {
                                "document_structure_position",
                                "document_structure_cross_component",
                                "document_semantic_outline",
                                "stage2_topic_scope",
                            }
                        )
                    )
                ]
            # Curated mappings are authoritative for this pair. Preserve an
            # already verified exact match so the report can distinguish model
            # extraction from rule-based repair; only stale reverse/type variants
            # are removed.
            pair_relations = [
                relation for relation in result
                if {str(relation.get("source")), str(relation.get("target"))} == {source_id, target_id}
            ]
            exact_matches = [
                relation for relation in pair_relations
                if str(relation.get("source")) == source_id
                and str(relation.get("target")) == target_id
                and normalize_relation_type(relation.get("relType") or relation.get("relation")) == rel_type
                and relation.get("evidence_verified") is True
            ]
            result = [
                relation for relation in result
                if {str(relation.get("source")), str(relation.get("target"))} != {source_id, target_id}
            ]
            if exact_matches:
                best = max(exact_matches, key=lambda item: (len(str(item.get("evidence") or "")), float(item.get("confidence") or 0)))
                result.append(best)
                continue

            direct_evidence = _find_best_relation_evidence(
                _evidence_units(document_text), rule.get("source", ""), target_name, rel_type,
            )
            evidence_parts = [source_node.get("source_text", ""), target_node.get("source_text", "")]
            evidence = direct_evidence or "[课程关系规则+原文节点证据] " + " || ".join(
                part for part in dict.fromkeys(evidence_parts) if part
            )
            result.append({
                "source": source_id,
                "target": target_id,
                "relType": rel_type,
                "evidence": evidence,
                "evidence_verified": True,
                "confidence": 0.95 if direct_evidence else 0.88,
                "review_status": "curated_verified",
            })
            if pair_relations:
                warnings.append(f"课程规则已纠正关系：{rule.get('source')} → {target_name}（{rel_type}）")
    deduplicated, seen = [], set()
    for relation in result:
        key = (relation.get("source"), relation.get("target"), relation.get("relType"))
        if key not in seen:
            seen.add(key)
            deduplicated.append(relation)
    return deduplicated, warnings


def _relation_quality(relation: dict, source: dict, target: dict) -> tuple:
    """为重复/冲突裁决生成稳定、可解释的质量排序键。"""
    rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
    evidence = str(relation.get("evidence") or "")
    source_name = str(source.get("name") or source.get("label") or "")
    target_name = str(target.get("name") or target.get("label") or "")
    explicit = 0.0
    if rel_type == "PREREQUISITE" and _prerequisite_direction_supported(evidence, source_name, target_name):
        explicit = 4.0
    elif rel_type == "APPLICATION" and _application_direction_supported(evidence, source_name, target_name):
        explicit = 4.0
    elif rel_type == "RELATED_TO" and _explicit_relation_type(
        evidence, source_name, target_name, strict=True,
    ) in {"RELATED_TO", "EXTENDS_FROM", "CONTRASTS_WITH"}:
        explicit = 3.0
    elif rel_type in STRUCTURAL_BACKBONE_TYPES:
        source_level, target_level = source.get("structure_level"), target.get("structure_level")
        if isinstance(source_level, int) and isinstance(target_level, int) and source_level < target_level:
            explicit = 2.5
        if relation.get("review_status") in {"structural_inference", "structured_verified"}:
            explicit = max(explicit, 2.25)
    status_rank = {
        "curated_verified": 5.0, "explicit_pattern_verified": 4.8,
        "consensus_verified": 4.4, "verified": 4.2,
        "structured_verified": 3.8, "structural_inference": 3.2,
        "needs_review": 1.5, "unverified": 0.5,
    }.get(str(relation.get("review_status") or ""), 1.0)
    return explicit, status_rank, float(relation.get("confidence") or 0), len(evidence)


def govern_competition_relations(nodes: list[dict], relations: list[dict]) -> tuple[list[dict], dict, list[str]]:
    """将关系收敛到赛题语义，去除重复，并裁决同一节点对的冲突。"""
    node_by_id = {
        str(node.get("id") or node.get("node_id")): node
        for node in nodes if node.get("id") or node.get("node_id")
    }
    stats = {"input": len(relations), "output": 0, "canonicalized": 0,
             "exact_duplicates_removed": 0, "conflicts_removed": 0}
    normalized = []
    for raw in relations:
        relation = dict(raw)
        source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
        rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
        if source not in node_by_id or target not in node_by_id or source == target:
            stats["conflicts_removed"] += 1
            continue
        # 有明确依赖证据的历史“扩展自”关系，在学习路径中规范为
        # “基础概念 -> 新概念”；证据不足的扩展关系才退化为 RELATED_TO。
        original_rel_type = rel_type
        if rel_type == "EXTENDS_FROM" and _prerequisite_direction_supported(
            str(relation.get("evidence") or ""),
            str(node_by_id[target].get("name") or node_by_id[target].get("label") or ""),
            str(node_by_id[source].get("name") or node_by_id[source].get("label") or ""),
        ):
            source, target = target, source
            canonical = "PREREQUISITE"
            relation["direction_normalized"] = True
            relation["inference_basis"] = "legacy_extension_explicit_dependency"
        else:
            canonical = LEGACY_TO_COMPETITION_TYPE.get(rel_type, rel_type)
        if canonical != rel_type:
            relation["original_relation_type"] = original_rel_type
            rel_type = canonical
            stats["canonicalized"] += 1
        if rel_type not in COMPETITION_GRAPH_TYPES:
            stats["conflicts_removed"] += 1
            continue
        # RELATED_TO 是对称语义，统一端点次序可以消除 A→B / B→A 双份边。
        if rel_type == "RELATED_TO" and source > target:
            source, target = target, source
            relation["direction_normalized"] = True
        relation.update({"source": source, "target": target, "relType": rel_type})
        normalized.append(relation)

    exact = {}
    for relation in normalized:
        key = (relation["source"], relation["target"], relation["relType"])
        current = exact.get(key)
        quality = _relation_quality(relation, node_by_id[relation["source"]], node_by_id[relation["target"]])
        if current is None:
            exact[key] = relation
        else:
            current_quality = _relation_quality(current, node_by_id[current["source"]], node_by_id[current["target"]])
            if quality > current_quality:
                exact[key] = relation
            stats["exact_duplicates_removed"] += 1

    by_pair = {}
    for relation in exact.values():
        by_pair.setdefault(tuple(sorted((relation["source"], relation["target"]))), []).append(relation)
    result, warnings = [], []
    for pair, candidates in sorted(by_pair.items()):
        hierarchy = [r for r in candidates if r["relType"] in STRUCTURAL_BACKBONE_TYPES]
        semantic = [r for r in candidates if r["relType"] in COMPETITION_SEMANTIC_TYPES]
        choose = lambda items: max(
            items,
            key=lambda r: _relation_quality(r, node_by_id[r["source"]], node_by_id[r["target"]]),
            default=None,
        )
        best_hierarchy, best_semantic = choose(hierarchy), choose(semantic)
        stats["conflicts_removed"] += max(0, len(hierarchy) - int(best_hierarchy is not None))
        stats["conflicts_removed"] += max(0, len(semantic) - int(best_semantic is not None))
        if best_hierarchy and best_semantic:
            semantic_quality = _relation_quality(
                best_semantic, node_by_id[best_semantic["source"]], node_by_id[best_semantic["target"]],
            )
            inferred_hierarchy = best_hierarchy.get("review_status") in {"structural_inference", "structured_verified"}
            hierarchy_anchor = bool(node_by_id[best_hierarchy["source"]].get("hierarchy_anchor"))
            if semantic_quality[0] >= 3.0 and best_semantic.get("evidence_verified") is True and inferred_hierarchy and not hierarchy_anchor:
                result.append(best_semantic)
                warnings.append(f"显式语义关系替换推断层级：{pair[0]} ↔ {pair[1]}（{best_semantic['relType']}）")
            else:
                result.append(best_hierarchy)
                warnings.append(f"层级骨架优先于弱语义冲突：{pair[0]} ↔ {pair[1]}（{best_hierarchy['relType']}）")
            stats["conflicts_removed"] += 1
        elif best_hierarchy:
            result.append(best_hierarchy)
        elif best_semantic:
            result.append(best_semantic)
    stats["output"] = len(result)
    if stats["canonicalized"]:
        warnings.append(f"将 {stats['canonicalized']} 条历史关系归一为赛题核心语义")
    if stats["exact_duplicates_removed"] or stats["conflicts_removed"]:
        warnings.append(f"关系治理移除精确重复 {stats['exact_duplicates_removed']} 条、冲突/无效 {stats['conflicts_removed']} 条")
    return result, stats, warnings


def relation_balance_report(nodes: list[dict], relations: list[dict], document_text: str = "") -> dict:
    # 先经过同一套治理逻辑再统计，避免历史 EXTENDS_FROM 在“现有关系”和
    # “新推断关系”中被归到不同类型，也统一 RELATED_TO 的无向端点顺序。
    governed, _, _ = govern_competition_relations(nodes, relations)
    counts = {relation_type: 0 for relation_type in sorted(COMPETITION_GRAPH_TYPES)}
    for relation in governed:
        rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
        if rel_type in counts:
            counts[rel_type] += 1
    hierarchy = sum(counts[t] for t in STRUCTURAL_BACKBONE_TYPES)
    semantic = sum(counts[t] for t in COMPETITION_SEMANTIC_TYPES)
    inferred, _ = infer_explicit_semantic_relations(nodes, [], document_text) if document_text else ([], [])
    normalized_inferred, _, _ = govern_competition_relations(nodes, inferred)
    def signature(relation: dict) -> tuple[str, str, str]:
        source, target = str(relation.get("source")), str(relation.get("target"))
        rel_type = normalize_relation_type(relation.get("relType") or relation.get("relation"))
        if rel_type == "RELATED_TO" and source > target:
            source, target = target, source
        return source, target, rel_type
    current = {signature(relation) for relation in governed}
    current_pairs = {
        tuple(sorted((str(relation.get("source")), str(relation.get("target")))))
        for relation in governed
    }
    # 同一节点对已有层级骨架或更强语义时，候选是被冲突治理合理压制，
    # 不是算法漏识别；只有整对节点都未建立关系才计为真正缺失。
    missing = [
        relation for relation in normalized_inferred
        if signature(relation) not in current
        and tuple(sorted((str(relation.get("source")), str(relation.get("target"))))) not in current_pairs
    ]
    total = hierarchy + semantic
    share = hierarchy / total if total else 0.0
    diagnosis = "algorithm_or_historical_data_gap" if missing else "source_evidence_is_mainly_structural" if share >= .8 else "balanced"
    return {"counts": counts, "hierarchy_count": hierarchy, "semantic_count": semantic,
            "hierarchy_share": round(share, 4), "missing_explicit_semantic_candidates": len(missing),
            "diagnosis": diagnosis}


def remove_course_container_nodes(
    nodes: list[dict], relations: list[dict], course_name: str,
) -> tuple[list[dict], list[dict], int]:
    """Remove course-title/navigation containers from the learning graph."""
    course_key = normalize_text(course_name)
    container_types = {"课程", "课程根节点", "course", "courseroot", "navigation", "导航"}
    removed_ids = set()
    for node in nodes:
        node_id = str(node.get("id") or "")
        node_type = normalize_text(node.get("type"))
        node_name = normalize_text(node.get("name") or node.get("label"))
        explicit_container = node_type in container_types or node_id.lower() == "course_root"
        name_only_container = (
            node_name == course_key
            and node.get("evidence_method") != "document_structure"
            and node.get("source_verified") is not True
        )
        if explicit_container or name_only_container:
            removed_ids.add(node_id)
    clean_nodes = [node for node in nodes if str(node.get("id")) not in removed_ids]
    clean_relations = [
        relation for relation in relations
        if str(relation.get("source")) not in removed_ids
        and str(relation.get("target")) not in removed_ids
    ]
    return clean_nodes, clean_relations, len(removed_ids)


def weak_component_count(nodes: list[dict], relations: list[dict]) -> int:
    ids = {str(node.get("id")) for node in nodes if node.get("id")}
    if not ids:
        return 0
    adjacency = {node_id: set() for node_id in ids}
    for rel in relations:
        source, target = str(rel.get("source") or ""), str(rel.get("target") or "")
        if source in ids and target in ids:
            adjacency[source].add(target)
            adjacency[target].add(source)
    count, visited = 0, set()
    for node_id in ids:
        if node_id in visited:
            continue
        count += 1
        stack = [node_id]
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            stack.extend(adjacency[current] - visited)
    return count


def hierarchy_depth(nodes: list[dict], relations: list[dict]) -> int:
    """Return the longest acyclic SUB_CONCEPT/CONTAINS path."""
    ids = {str(node.get("id")) for node in nodes if node.get("id")}
    children = {node_id: set() for node_id in ids}
    incoming = {node_id: 0 for node_id in ids}
    for relation in relations:
        if normalize_relation_type(relation.get("relType") or relation.get("relation")) not in {"SUB_CONCEPT", "CONTAINS"}:
            continue
        source, target = str(relation.get("source") or ""), str(relation.get("target") or "")
        if source in ids and target in ids and target not in children[source]:
            children[source].add(target)
            incoming[target] += 1
    roots = [node_id for node_id in ids if incoming[node_id] == 0] or list(ids)
    maximum = 0
    for root in roots:
        stack = [(root, 0, frozenset())]
        while stack:
            current, depth, path = stack.pop()
            maximum = max(maximum, depth)
            if current in path:
                continue
            next_path = path | {current}
            stack.extend((child, depth + 1, next_path) for child in children[current])
    return maximum
