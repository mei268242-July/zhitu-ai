"""
离线知识库答案生成器（AI 服务不可用时的兜底链路）
=================================================

设计目标：
  当 LLM / Dify / 向量生成等外部 API 不可用（ProxyError / ReadTimeout / 401 /
  网络离线）时，本模块直接从课程知识图谱构造结构化答案，**全程不调用任何外部
  API**，因此即使在完全断网、密钥失效、代理软件退出的极端情况下也能给出可用结果。

链路：
  用户提问
    └─ ① 纯本地 BM25 关键词检索（jieba 分词，命中课程知识节点，无任何网络请求）
    └─ ② 从已发布图谱快照抽取命中节点的「父概念 / 前置知识」（本地 Neo4j 快照）
    └─ ③ 代码拼装 markdown 回答（含知识点描述/定义、关系提示、免责声明）

与 chat_with_rag 的关系：
  chat_with_rag 在 LLM 调用失败（degraded=True）时调用本模块；若本模块也无内容
  可答（Neo4j 完全不可用），返回 None，由上层回退到最朴素的「请稍后重试」文案。
"""

from typing import List, Dict, Optional


def _retrieve_bm25_only(course_id: int, question: str, top_k: int = 6) -> List[dict]:
    """纯本地 BM25 检索：只依赖 jieba + 内存索引，不触发任何 embedding / LLM API。"""
    try:
        from rag_retrieval import BM25Retriever
        from neo4j_client import get_all_nodes
    except Exception as exc:  # pragma: no cover - 依赖缺失属于环境故障
        print(f"[离线问答] 依赖导入失败: {exc}")
        return []

    try:
        nodes = get_all_nodes(course_id)
        if not nodes:
            return []
        bm = BM25Retriever()
        bm.fit(nodes)
        hits = bm.search(question, top_k=min(top_k * 3, 30))
        node_map = {n.get("id"): n for n in nodes}
        results = []
        for nid, score in hits:
            n = node_map.get(nid)
            if not n:
                continue
            results.append({
                "id": n.get("id"),
                "name": n.get("name", ""),
                "type": n.get("type", "概念"),
                "description": n.get("description", ""),
                "definition": n.get("definition", ""),
                "score": round(score, 4),
            })
            if len(results) >= top_k:
                break
        return results
    except Exception as exc:
        print(f"[离线问答] BM25 检索失败（降级为空）: {exc}")
        return []


def _enrich_relations(course_id: int, refs: List[dict]) -> Dict[str, dict]:
    """从已发布快照抽取每个命中节点的父概念 / 前置知识（按名称，本地读取）。"""
    out: Dict[str, dict] = {}
    try:
        from neo4j_client import get_published_graph
        pub = get_published_graph(course_id)
        if not pub:
            return out
        names = {n["id"]: n.get("label", "") for n in pub.get("nodes", [])}
        ids = {r.get("id") for r in refs if r.get("id")}
        for nid in ids:
            parents, prereqs = [], []
            for e in pub.get("edges", []):
                if e.get("source") == nid and e.get("relation") == "PREREQUISITE":
                    prereqs.append(names.get(e.get("target"), e.get("target", "")))
                if e.get("target") == nid and e.get("relation") in ("CONTAINS", "SUB_CONCEPT"):
                    parents.append(names.get(e.get("source"), e.get("source", "")))
            out[nid] = {"parents": parents[:3], "prereqs": prereqs[:5]}
    except Exception as exc:
        print(f"[离线问答] 关系抽取失败（跳过，不影响主回答）: {exc}")
    return out


def generate_offline_answer(
    question: str,
    course_id: int,
    references: Optional[List[dict]] = None,
    mode: str = "chat",
    topic_tag: str = None,
) -> Optional[dict]:
    """
    构造离线知识库答案。

    Args:
        question:    学生原始提问
        course_id:   课程 ID
        references:  若上层已检索到知识节点（如 chat_with_rag 的 RAG 结果）可直接复用；
                     为空则本地 BM25 重新检索
        mode:        "chat" | "lab"，仅用于文案微调
        topic_tag:   聚焦知识点（实验指导从图谱节点跳转时传入）

    Returns:
        构造好的答案字典（answer/references/focus_node_id/.../offline=True），
        本地无任何可答内容时返回 None。
    """
    if not references:
        references = _retrieve_bm25_only(course_id, question, top_k=5)
    refs = [r for r in (references or []) if (r.get("name") or r.get("description"))]
    if not refs:
        return None

    rels = _enrich_relations(course_id, refs)
    top = refs[0]

    scope_word = "实验" if mode == "lab" else "学习"
    parts = [
        "📚 **离线知识库答案**",
        "> AI 服务暂不可用，以下答案由课程知识图谱**自动生成（不调用任何 AI 接口）**，"
        "可能不如 AI 讲解深入，仅供参考。",
        "",
    ]
    if topic_tag:
        parts.append(f"**聚焦知识点**：{topic_tag}")
        parts.append("")

    if mode == "lab":
        parts.append("你的问题偏向实验操作，知识库主要覆盖原理性内容；以下先给出相关概念，"
                     "具体命令与拓扑步骤建议待 AI 恢复后重新提问。")
        parts.append("")

    parts.append(f"根据问题关键词，从课程知识图谱匹配到以下与本次{scope_word}相关的内容：")
    parts.append("")

    for i, r in enumerate(refs[:5], 1):
        block = [f"### {i}. {r.get('name', '')}（{r.get('type', '概念')}）"]
        desc = (r.get("definition") or r.get("description") or "").strip()
        if desc:
            block.append(desc)
        rel = rels.get(r.get("id"))
        if rel:
            if rel.get("parents"):
                block.append(f"**所属 / 上层概念**：{'、'.join([p for p in rel['parents'] if p])}")
            if rel.get("prereqs"):
                block.append(f"**建议先掌握**：{'、'.join([p for p in rel['prereqs'] if p])}")
        parts.append("\n".join(block))
        parts.append("")

    parts.append("---")
    parts.append("💡 待 AI 服务恢复后重新提问，可获得结合你{0}进度、带示例代码与分步讲解的个性化回答。"
                 .format("实验" if mode == "lab" else "学习"))

    answer = "\n".join(parts)

    return {
        "answer": answer,
        "references": [
            {
                "node_id": r.get("id"),
                "name": r.get("name", ""),
                "type": r.get("type", "概念"),
                "description": r.get("description", ""),
            }
            for r in refs
        ],
        "focus_node_id": top.get("id", ""),
        "focus_node_name": top.get("name", ""),
        "retrieval_method": "offline-bm25",
        "offline": True,
        "degraded": True,
    }
