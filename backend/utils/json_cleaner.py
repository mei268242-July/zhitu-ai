"""
Dify 输出 JSON 清洗与容错

Dify 大模型输出的 JSON 经常带有：
- markdown 标记（```json ... ```）
- 多余说明文字
- 字段名不一致（relType/relation/type、source/src/from）
- 单引号、尾逗号等非标准格式

此模块负责清洗和规范化，确保后续流程拿到干净的 JSON。
"""
import json
import re


def _complete_objects_from_array(text: str, field: str) -> list[dict]:
    """Recover only fully closed JSON objects from a possibly truncated array."""
    match = re.search(rf'"{re.escape(field)}"\s*:\s*\[', text)
    if not match:
        return []
    start = match.end()
    objects = []
    depth = 0
    object_start = None
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                object_start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and object_start is not None:
                try:
                    value = json.loads(text[object_start:index + 1])
                except json.JSONDecodeError:
                    value = None
                if isinstance(value, dict):
                    objects.append(value)
                object_start = None
        elif char == "]" and depth == 0:
            break
    return objects


def _recover_truncated_graph_json(text: str) -> dict | None:
    """Recover a useful graph prefix without inventing missing fields or braces."""
    nodes = _complete_objects_from_array(text, "nodes")
    relations = _complete_objects_from_array(text, "relations")
    if not nodes:
        return None
    return {
        "nodes": nodes,
        "relations": relations,
        "_recovery": {
            "partial": True,
            "reason": "model_output_truncated",
            "recovered_nodes": len(nodes),
            "recovered_relations": len(relations),
        },
    }


def clean_json(raw_text: str) -> dict:
    """
    清洗大模型返回的不规范 JSON

    处理场景：
    1. ```json ... ``` / ``` ... ``` 包裹 → 去标记
    2. 开头有多余文字 → 找第一个 { 或 [
    3. 结尾有多余文字 → 找最后一个 } 或 ]
    4. 字段名统一：relType/relation/type→relType, source/src/from→source
    5. JSON 解析失败 → 尝试修复常见错误（单引号、尾逗号）
    6. Python dict 字符串 → ast.literal_eval
    """
    text = raw_text.strip()

    # 1. 去掉 markdown 代码块标记（完整包裹）
    text = re.sub(r'```(?:json)?\s*\n?', '', text)
    text = re.sub(r'\n?```', '', text)

    # 2. 定位 JSON 起止位置
    start = text.find('{')
    if start == -1:
        start = text.find('[')
    end = text.rfind('}')
    if end == -1:
        end = text.rfind(']')

    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]

    # 3. 尝试多种方式解析
    result = None
    for attempt in range(3):
        try:
            result = json.loads(text)
            break
        except json.JSONDecodeError:
            if attempt == 0:
                # 修正常见错误：单引号→双引号、尾逗号
                text = re.sub(r"(?<!\\)'", '"', text)
                text = re.sub(r',\s*}', '}', text)
                text = re.sub(r',\s*]', ']', text)
            elif attempt == 1:
                # 用 ast.literal_eval 兜底
                try:
                    import ast
                    result = ast.literal_eval(text)
                    break
                except (ValueError, SyntaxError):
                    pass
            else:
                recovered = _recover_truncated_graph_json(text)
                if recovered is not None:
                    result = recovered
                    break
                raise ValueError(f"无法解析 JSON，原始文本前200字符:\n{raw_text[:200]}...")

    if result is None:
        raise ValueError(f"JSON 解析失败:\n{text[:300]}")

    # 4. 统一字段名
    return _normalize_fields(result)


def _normalize_fields(data: dict) -> dict:
    """统一 nodes 和 relations 的字段名"""

    # ---- 标准化 nodes ----
    if "nodes" in data:
        for n in data["nodes"]:
            # 统一 id 字段
            if "id" not in n:
                if "node_id" in n:
                    n["id"] = n["node_id"]
                elif "name" in n:
                    n["id"] = n["name"]  # 用名称兜底
            # 确保 name 字段存在
            if "name" not in n and "id" in n:
                n["name"] = n["id"]

    # ---- 标准化 relations ----
    if "relations" in data:
        for r in data["relations"]:
            # 统一 source 字段
            if "source" not in r:
                r["source"] = r.get("src") or r.get("from") or r.get("start") or ""
            # 统一 target 字段
            if "target" not in r:
                r["target"] = r.get("tgt") or r.get("to") or r.get("end") or ""
            # 统一 relType 字段
            if "relType" not in r:
                r["relType"] = r.get("relation") or r.get("type") or r.get("label") or ""

    return data
