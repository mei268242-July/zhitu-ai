"""
混合 RAG 检索模块 (Hybrid RAG Retrieval)
==========================================

面向比赛展示的工业级检索方案，结合三种检索范式：

  Pipeline:
    用户提问
      ├─ ① BM25 关键词检索 (jieba 分词, 稀疏匹配)
      ├─ ② 向量语义检索 (DashScope text-embedding-v3, 稠密匹配)
      ├─ ③ 加权融合 (Weighted Sum Fusion)
      ├─ ④ 图谱扩展 (Neo4j 1-hop 邻居: CONTAINS/RELATED/PREREQUISITE)
      └─ ⑤ 重排序 → top-k

  降级链: 向量+BM25 → 纯BM25 → 原bigram兜底 (逐级优雅降级)

设计原则:
  - 零外部向量库依赖: 向量缓存在内存, 可选写入 Neo4j 原生向量索引
  - 与现有 Dify 主方案互补: 仅作为 Qwen 备用链路的检索增强
  - 每层独立可拔插: 通过环境变量控制向量检索开关

使用方式:
  from rag_retrieval import HybridRetriever
  retriever = HybridRetriever()
  results = retriever.retrieve(course_id, "你的问题", top_k=6)
"""

import os
import re
import time
import hashlib
import json
import threading
from math import log
from collections import defaultdict
from typing import List, Dict, Optional, Tuple

import jieba
import requests

# ============================================================
# 配置
# ============================================================

# 向量检索开关：设为 "on" 启用（需要 DASHSCOPE_API_KEY）
VECTOR_ENABLED = os.getenv("RAG_VECTOR_ENABLED", "on").strip().lower()

# DashScope embedding 模型
EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-v3")

# embedding 向量维度（需与 Neo4j 向量索引 `vector.dimensions` 保持一致）
EMBEDDING_DIMENSIONS = int(os.getenv("RAG_EMBEDDING_DIMENSIONS", "1024"))

# 融合权重：BM25 与向量得分的比例
BM25_WEIGHT = float(os.getenv("RAG_BM25_WEIGHT", "0.4"))
VECTOR_WEIGHT = float(os.getenv("RAG_VECTOR_WEIGHT", "0.6"))

# 图谱扩展：沿关系向外扩展几跳
GRAPH_EXPANSION_HOPS = int(os.getenv("RAG_GRAPH_HOPS", "1"))

# 扩展时使用的边类型（按相关性排序）
EXPANSION_RELATIONS = ["CONTAINS", "SUB_CONCEPT", "PREREQUISITE", "RELATED"]


# ============================================================
# 工具函数
# ============================================================

def _normalize_text(text: str) -> str:
    """去除多余空白、统一中文标点影响。"""
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    return text


def jieba_tokenize(text: str) -> List[str]:
    """jieba 精确模式分词，过滤单字和空白。"""
    if not text:
        return []
    words = jieba.lcut(text)
    return [w.strip() for w in words if len(w.strip()) > 1]


def _make_cache_key(course_id: int) -> str:
    """生成课程级缓存键（节点数 + 最后更新时间取 hash）。"""
    return f"course_{course_id}"


# ============================================================
# ① BM25 稀疏检索
# ============================================================

class BM25Retriever:
    """
    标准 BM25 实现，使用 jieba 分词。
    
    BM25 公式:
      score(D, Q) = Σ IDF(qi) · (tf(qi,D) · (k1+1)) / (tf(qi,D) + k1·(1-b + b·|D|/avgdl))
    
    其中:
      IDF(qi) = log((N - df(qi) + 0.5) / (df(qi) + 0.5) + 1)
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self._docs: List[str] = []          # 文档文本列表
        self._doc_ids: List[str] = []       # 文档对应 node_id
        self._doc_freqs: Dict[str, int] = defaultdict(int)  # term → 出现在多少文档中
        self._doc_lengths: List[int] = []   # 每个文档的分词数
        self._avgdl: float = 0.0
        self._N: int = 0
        self._fitted: bool = False

    def fit(self, nodes: List[dict]):
        """
        用课程全部知识点拟合 BM25 索引。
        
        Args:
            nodes: [{"id", "name", "description", "definition", ...}, ...]
        """
        self._docs = []
        self._doc_ids = []
        self._doc_freqs.clear()
        self._doc_lengths = []

        for n in nodes:
            # 拼接所有文本字段
            parts = [
                n.get("name", ""),
                n.get("description", ""),
                n.get("definition", ""),
            ]
            # examples 和 source_text 较长，仅取前 200 字符避免噪声
            for key in ("examples", "source_text"):
                val = n.get(key, "")
                if isinstance(val, list):
                    val = " ".join(str(v) for v in val)
                if val:
                    parts.append(str(val)[:200])

            doc_text = " ".join(p for p in parts if p)
            self._docs.append(doc_text)
            self._doc_ids.append(n.get("id", ""))

        self._N = len(self._docs)
        for doc in self._docs:
            tokens = jieba_tokenize(doc)
            self._doc_lengths.append(len(tokens))
            for token in set(tokens):
                self._doc_freqs[token] += 1

        self._avgdl = sum(self._doc_lengths) / max(self._N, 1)
        self._fitted = True

    def search(self, query: str, top_k: int = 20) -> List[Tuple[str, float]]:
        """
        检索并返回 (node_id, score) 列表，按分数降序。
        """
        if not self._fitted or self._N == 0:
            return []

        query_tokens = jieba_tokenize(query)
        if not query_tokens:
            return []

        # 预计算 query token 的 IDF
        idf_map = {}
        for qt in set(query_tokens):
            df = self._doc_freqs.get(qt, 0)
            idf_map[qt] = log((self._N - df + 0.5) / (df + 0.5) + 1.0)

        scores = []
        for i in range(self._N):
            doc_tokens = jieba_tokenize(self._docs[i])
            dl = max(self._doc_lengths[i], 1)

            # 词频统计
            tf = defaultdict(int)
            for t in doc_tokens:
                tf[t] += 1

            score = 0.0
            for qt in set(query_tokens):
                idf = idf_map.get(qt, 0)
                if idf <= 0:
                    continue
                term_tf = tf.get(qt, 0)
                if term_tf == 0:
                    continue
                numerator = term_tf * (self.k1 + 1)
                denominator = term_tf + self.k1 * (1 - self.b + self.b * dl / max(self._avgdl, 1))
                score += idf * numerator / denominator

            if score > 0:
                scores.append((self._doc_ids[i], score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


# ============================================================
# ② 向量稠密检索（DashScope text-embedding-v3）
# ============================================================

class VectorRetriever:
    """
    基于 DashScope 文本嵌入 + Neo4j 原生向量索引的语义检索。

    embedding 持久化到 KnowledgeNode 节点的 embedding 属性（同时记录 embedding_text
    用于检测文本变更），检索通过 db.index.vector.queryNodes 在 Neo4j 内部完成余弦
    近邻搜索。无需内存向量缓存，也不在 Python 侧做全量余弦计算。

    降级链：Neo4j 向量索引不可用（版本 < 5.11 或索引缺失）时 search 返回空，
    由 HybridRetriever 回退到纯 BM25。
    """

    def __init__(self):
        # 向量检索只能走能提供 embedding 的通道（当前为阿里云百炼 text-embedding-v3）。
        # 2026-10-01：QWEN_API_KEY 已统一指向 DeepSeek（无 embedding 接口），不能再作为
        # 回退 —— 否则每轮问答都会拿 DeepSeek key 去打百炼端点白等一次 401。
        # 无 key 时 _available=False，检索直接降级 BM25，零额外开销。
        self._api_key = os.getenv("DASHSCOPE_API_KEY", "")
        self._base_url = "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
        self._available = bool(self._api_key) and VECTOR_ENABLED == "on"
        # 向量索引可用性：首次 db.index.vector.queryNodes 失败后置 False，永久降级 BM25。
        self._index_available = True
        # 课程级"已索引"标记：course_id → 节点文本指纹（文本变了会触发重新嵌入）。
        self._indexed: Dict[int, str] = {}
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self._available and self._index_available

    def _embed(self, texts: List[str], text_type: str = "document") -> Optional[List[List[float]]]:
        """
        调用 DashScope embedding API。

        Args:
            texts: 待嵌入文本列表（document 批量上限 10 条，query 上限 25 条）
            text_type: "document" 或 "query"
        Returns:
            嵌入向量列表，失败返回 None
        """
        if not self._available:
            return None

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": EMBEDDING_MODEL,
            "input": {"texts": texts},
            "parameters": {"text_type": text_type, "dimensions": EMBEDDING_DIMENSIONS},
        }

        try:
            resp = requests.post(self._base_url, json=payload, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            # DashScope 返回格式: {"output": {"embeddings": [{"embedding": [...], "text_index": 0}, ...]}}
            embeddings = data.get("output", {}).get("embeddings", [])
            # 按 text_index 排序
            embeddings.sort(key=lambda e: e.get("text_index", 0))
            return [e["embedding"] for e in embeddings]
        except requests.HTTPError as exc:
            # 2026-09-16 新增熔断：鉴权类失败（Key 无效 / 被封禁）重试必然同样失败，
            # 但原先每次问答都会再发起一次注定 401 的请求并白等一个往返（实测约 1~2s）。
            # 这里直接把 _available 置 False，本进程内后续调用不再尝试向量检索。
            status = getattr(exc.response, "status_code", None)
            body = getattr(exc.response, "text", "") or ""
            # 账号欠费时 DashScope 返回 HTTP 400 + code=Arrearage（不是 401）；
            # 原先只判 401/403 → 每次问答都白等一个注定失败的 embedding 往返。
            from qwen_client import _extract_error_message, _is_channel_unavailable
            if status in (401, 403) or _is_channel_unavailable(status, body):
                self._available = False
                print(f"[VectorRetriever] Embedding 通道不可用"
                      f"（HTTP {status} {_extract_error_message(body)}），"
                      f"已熔断向量检索并降级 BM25。请检查 DASHSCOPE_API_KEY 的账号状态。")
            else:
                print(f"[VectorRetriever] Embedding API 调用失败: {exc}")
            return None
        except Exception as exc:
            print(f"[VectorRetriever] Embedding API 调用失败: {exc}")
            return None

    def _build_doc_text(self, node: dict) -> str:
        """构建节点的嵌入文本：名称 + 描述 + 定义（前 512 字符）。"""
        parts = [
            node.get("name", ""),
            node.get("description", ""),
            node.get("definition", ""),
        ]
        text = " ".join(p for p in parts if p)
        return _normalize_text(text)[:512]

    @staticmethod
    def _fingerprint(expected: Dict[str, str]) -> str:
        """节点文本指纹，用于判断课程节点是否发生过文本变更。"""
        return hashlib.md5(
            "".join(f"{nid}\x00{text}\x00" for nid, text in sorted(expected.items())).encode("utf-8")
        ).hexdigest()

    def _fetch_embedding_texts(self, course_id: int) -> Dict[str, str]:
        """从 Neo4j 读取课程节点的 node_id → embedding_text 映射。"""
        from neo4j_client import _get_driver
        driver = _get_driver()
        with driver.session() as session:
            result = session.run(
                "MATCH (n:KnowledgeNode {course_id: $course_id}) "
                "RETURN n.node_id AS node_id, n.embedding_text AS embedding_text",
                course_id=course_id,
            )
            return {record["node_id"]: record.get("embedding_text") for record in result}

    def _persist_embeddings(self, course_id: int, items: List[dict]) -> None:
        """批量把 embedding 与 embedding_text 写回 Neo4j 节点属性。"""
        from neo4j_client import _get_driver
        driver = _get_driver()
        batch = [
            {"node_id": it["id"], "embedding": it["embedding"], "text": it["text"]}
            for it in items
        ]
        with driver.session() as session:
            session.run(
                "UNWIND $batch AS item "
                "MATCH (n:KnowledgeNode {course_id: $course_id, node_id: item.node_id}) "
                "SET n.embedding = item.embedding, n.embedding_text = item.text",
                course_id=course_id, batch=batch,
            )

    def index(self, course_id: int, nodes: List[dict]) -> bool:
        """
        为缺失或文本已变更的节点计算 embedding 并持久化到 Neo4j。
        每批 20 条调用 API，避免单次请求过大。
        """
        if not self._available:
            return False

        expected = {n.get("id"): self._build_doc_text(n) for n in nodes if n.get("id")}
        fingerprint = self._fingerprint(expected)
        with self._lock:
            if self._indexed.get(course_id) == fingerprint:
                return True

        try:
            existing_texts = self._fetch_embedding_texts(course_id)
        except Exception as exc:
            print(f"[VectorRetriever] 读取节点 embedding 状态失败: {exc}")
            return False

        stale = [
            {"id": nid, "text": text}
            for nid, text in expected.items()
            if existing_texts.get(nid) != text
        ]
        if not stale:
            with self._lock:
                self._indexed[course_id] = fingerprint
            return True

        batch_size = 10  # DashScope text-embedding-v3 document 批量上限为 10
        for i in range(0, len(stale), batch_size):
            batch = stale[i:i + batch_size]
            embs = self._embed([it["text"] for it in batch], text_type="document")
            if embs is None:
                print(f"[VectorRetriever] 批次 {i // batch_size} 嵌入失败，跳过向量检索")
                return False
            for it, emb in zip(batch, embs):
                it["embedding"] = emb

        try:
            self._persist_embeddings(course_id, stale)
        except Exception as exc:
            print(f"[VectorRetriever] embedding 持久化到 Neo4j 失败: {exc}")
            return False

        with self._lock:
            self._indexed[course_id] = fingerprint
        print(f"[VectorRetriever] 课程 {course_id}: {len(stale)} 个节点 embedding 已持久化到 Neo4j")
        return True

    def search(self, course_id: int, query: str, top_k: int = 20) -> List[Tuple[str, float]]:
        """通过 Neo4j 原生向量索引做余弦近邻检索。

        优先使用 Cypher 25 的 SEARCH 子句（Neo4j 2026.01+），失败时回退
        到 db.index.vector.queryNodes（Neo4j 5.11+，2026.04 起弃用但可用），
        两者都失败则永久降级 BM25。
        """
        if not self.available:
            return []

        query_embs = self._embed([_normalize_text(query)[:256]], text_type="query")
        if not query_embs:
            return []
        query_vec = query_embs[0]

        from neo4j_client import _get_driver, VECTOR_INDEX_NAME
        driver = _get_driver()

        # 索引名是 Cypher 标识符，无法参数化；它是代码内常量，非用户输入，安全。
        search_cypher = (
            f"MATCH (n:KnowledgeNode) "
            f"SEARCH n IN (VECTOR INDEX {VECTOR_INDEX_NAME} FOR $query_vector LIMIT $top_k) "
            f"SCORE AS score "
            f"WHERE n.course_id = $course_id "
            f"RETURN n.node_id AS node_id, score ORDER BY score DESC"
        )
        legacy_cypher = (
            "CALL db.index.vector.queryNodes($index_name, $top_k, $query_vector) "
            "YIELD node, score "
            "WHERE node.course_id = $course_id "
            "RETURN node.node_id AS node_id, score ORDER BY score DESC"
        )
        attempts = (
            (search_cypher, {"query_vector": query_vec, "top_k": top_k, "course_id": course_id}),
            (legacy_cypher, {"index_name": VECTOR_INDEX_NAME, "top_k": top_k,
                             "query_vector": query_vec, "course_id": course_id}),
        )
        for cypher, params in attempts:
            try:
                with driver.session() as session:
                    result = session.run(cypher, **params)
                    return [(record["node_id"], float(record["score"])) for record in result]
            except Exception as exc:
                print(f"[VectorRetriever] 向量检索语法失败，尝试回退: {exc}")

        print("[VectorRetriever] Neo4j 向量索引查询失败，向量检索降级为 BM25")
        with self._lock:
            self._index_available = False
        return []



# ============================================================
# ④ 图谱扩展
# ============================================================

class GraphExpander:
    """
    利用 Neo4j 图结构扩展检索结果。
    
    对于每个候选节点，沿 CONTAINS/SUB_CONCEPT/PREREQUISITE/RELATED
    关系做 1-hop 邻居扩展，子节点和父节点各加权加入候选集。
    """

    # 关系衰减因子：扩展节点得分 = 原节点得分 × decay
    RELATION_DECAY = {
        "CONTAINS": 0.7,        # 层级关系强相关
        "SUB_CONCEPT": 0.65,
        "PREREQUISITE": 0.5,    # 前置知识中等相关
        "RELATED": 0.4,         # 横向关联偏弱
    }

    def __init__(self):
        self._driver = None

    def _get_driver(self):
        if self._driver is None:
            from neo4j import GraphDatabase
            from config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
            self._driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        return self._driver

    def expand(self, course_id: int, candidates: List[Tuple[str, float]],
               top_k: int = 30) -> List[Tuple[str, float]]:
        """
        扩展候选节点集：对 top 候选做 1-hop 图遍历。
        
        Args:
            course_id: 课程 ID
            candidates: [(node_id, score), ...] 已排序的候选列表
            top_k: 扩展后返回的最大数量
        
        Returns:
            扩展后的 [(node_id, score), ...]，去重并重新归一化
        """
        if not candidates or GRAPH_EXPANSION_HOPS <= 0:
            return candidates[:top_k]

        # 取前 10 个候选做扩展（避免大查询）
        seed_ids = [cid for cid, _ in candidates[:10]]
        if not seed_ids:
            return []

        # 用 Neo4j 查询 1-hop 邻居
        expanded: Dict[str, float] = {}
        # 先放入原始得分
        for nid, score in candidates:
            expanded[nid] = max(expanded.get(nid, 0), score)

        try:
            driver = self._get_driver()
            with driver.session() as session:
                # 出边：种子节点 → 后继
                result = session.run(
                    """
                    MATCH (a:KnowledgeNode {course_id: $course_id})-[r]->(b:KnowledgeNode {course_id: $course_id})
                    WHERE a.node_id IN $seed_ids AND type(r) IN $rel_types
                    RETURN a.node_id AS source, b.node_id AS target, type(r) AS rel,
                           b.name AS name, b.type AS type,
                           b.description AS description
                    """,
                    course_id=course_id,
                    seed_ids=seed_ids,
                    rel_types=EXPANSION_RELATIONS,
                )
                for record in result:
                    source = record["source"]
                    target = record["target"]
                    rel = record["rel"]
                    decay = self.RELATION_DECAY.get(rel, 0.3)
                    source_score = expanded.get(source, 0)
                    bonus = source_score * decay
                    if target not in expanded:
                        expanded[target] = bonus
                    else:
                        expanded[target] = max(expanded[target], bonus)

                # 入边：前驱 → 种子节点（反向扩展，权重更低）
                result2 = session.run(
                    """
                    MATCH (a:KnowledgeNode {course_id: $course_id})-[r]->(b:KnowledgeNode {course_id: $course_id})
                    WHERE b.node_id IN $seed_ids AND type(r) IN $rel_types
                    RETURN a.node_id AS source, b.node_id AS target, type(r) AS rel
                    """,
                    course_id=course_id,
                    seed_ids=seed_ids,
                    rel_types=["CONTAINS", "SUB_CONCEPT", "PREREQUISITE"],
                )
                for record in result2:
                    source = record["source"]
                    target = record["target"]
                    rel = record["rel"]
                    decay = self.RELATION_DECAY.get(rel, 0.3) * 0.6  # 反向衰减更大
                    target_score = expanded.get(target, 0)
                    bonus = target_score * decay
                    if source not in expanded:
                        expanded[source] = bonus
                    else:
                        expanded[source] = max(expanded[source], bonus)

        except Exception as exc:
            print(f"[GraphExpander] 图谱扩展失败，跳过: {exc}")
            return candidates[:top_k]

        # 排序 + 截断
        sorted_items = sorted(expanded.items(), key=lambda x: x[1], reverse=True)
        return sorted_items[:top_k]


# ============================================================
# ⑤ 混合检索主类
# ============================================================

class HybridRetriever:
    """
    混合检索器：协调 BM25 + 向量 + 图谱扩展。
    
    使用方式:
        retriever = HybridRetriever()
        results = retriever.retrieve(course_id, "什么是路由协议？", top_k=6)
        # results: [{"id":"k0","name":"路由协议","type":"概念","description":"...", "score":0.92}, ...]
    """

    def __init__(self):
        self._bm25 = BM25Retriever()
        self._vector = VectorRetriever()
        self._expander = GraphExpander()
        # 每个 course 只 fit 一次（按节点数 + node_id 集合做版本校验）
        self._bm25_fitted: Dict[int, int] = {}  # course_id → node_count
        self._lock = threading.Lock()
        # 最近一次检索实际使用的方法：bm25+vector / bm25 / bigram（供上层透出降级提示）
        self.last_method: str = "bm25"

    def retrieve(self, course_id: int, question: str, top_k: int = 6) -> List[dict]:
        """
        混合检索入口。
        
        流程:
          1. 从 Neo4j 获取课程全部知识点
          2. 并行/串行执行 BM25 + 向量检索
          3. 加权融合
          4. 图谱扩展
          5. 返回 top-k 结果（含完整节点信息）
        
        Args:
            course_id: 课程 ID
            question: 用户问题
            top_k: 返回数量
        
        Returns:
            [{"id","name","type","description","definition","score"}, ...]
        """
        from neo4j_client import get_all_nodes

        t0 = time.perf_counter()

        # Step 0: 获取节点
        nodes = get_all_nodes(course_id)
        if not nodes:
            print("[HybridRetriever] 课程无知识点")
            return []

        node_count = len(nodes)

        # 确保 BM25 索引是最新的（以节点数量为简易版本标记）
        with self._lock:
            need_refit = (course_id not in self._bm25_fitted or
                          self._bm25_fitted[course_id] != node_count)
        if need_refit:
            self._bm25.fit(nodes)
            with self._lock:
                self._bm25_fitted[course_id] = node_count

        # Step 1: BM25 检索
        bm25_results = self._bm25.search(question, top_k=min(node_count, 30))
        bm25_map = {nid: score for nid, score in bm25_results}

        # Step 2: 向量检索（如果可用）
        vector_map: Dict[str, float] = {}
        if self._vector.available:
            self._vector.index(course_id, nodes)
            vector_results = self._vector.search(course_id, question, top_k=min(node_count, 30))
            vector_map = {nid: score for nid, score in vector_results}

        # Step 2b: 名字精确命中加分（保留原逻辑的强信号）
        q_lower = question.lower()
        exact_bonus: Dict[str, float] = {}
        for n in nodes:
            name = n.get("name", "")
            if name and name.lower() in q_lower:
                exact_bonus[n.get("id", "")] = 0.15  # 名字命中固定加分

        # Step 3: 加权融合
        all_ids = set(bm25_map.keys()) | set(vector_map.keys()) | set(exact_bonus.keys())
        fused: Dict[str, float] = {}

        if bm25_map or vector_map:
            # 归一化 BM25 分数到 [0, 1]
            bm25_max = max(bm25_map.values()) if bm25_map else 1.0
            # 归一化向量分数到 [0, 1]
            vec_max = max(vector_map.values()) if vector_map else 1.0

            for nid in all_ids:
                bm25_norm = bm25_map.get(nid, 0) / max(bm25_max, 0.001)
                vec_norm = vector_map.get(nid, 0) / max(vec_max, 0.001)

                if vector_map:
                    # 向量可用：双路融合
                    score = BM25_WEIGHT * bm25_norm + VECTOR_WEIGHT * vec_norm
                else:
                    # 纯 BM25
                    score = bm25_norm

                score += exact_bonus.get(nid, 0)
                if score > 0:
                    fused[nid] = score
        else:
            # 两路都失败 → 降级到原 bigram 兜底
            print("[HybridRetriever] BM25 和向量均无结果，降级 bigram")
            self.last_method = "bigram"
            from neo4j_client import retrieve_relevant_nodes as legacy_retrieve
            return legacy_retrieve(course_id, question, top_k)

        # Step 4: 图谱扩展
        sorted_fused = sorted(fused.items(), key=lambda x: x[1], reverse=True)
        expanded = self._expander.expand(course_id, sorted_fused, top_k=max(top_k * 3, 20))

        # Step 5: 组装最终结果（附完整节点信息）
        node_map = {n.get("id"): n for n in nodes}
        results = []
        for nid, score in expanded:
            node = node_map.get(nid)
            if node:
                item = {
                    "id": node.get("id"),
                    "name": node.get("name", ""),
                    "type": node.get("type", "概念"),
                    "description": node.get("description", ""),
                    "definition": node.get("definition", ""),
                    "score": round(score, 4),
                }
                results.append(item)
            if len(results) >= top_k:
                break

        elapsed = (time.perf_counter() - t0) * 1000
        method = "bm25+vector" if vector_map else "bm25"
        self.last_method = method
        print(f"[HybridRetriever] 课程{ course_id} 检索完成 | "
              f"方法={ method} | 节点数={ node_count} | "
              f"耗时={ elapsed:.0f}ms | 结果数={ len(results)}")

        return results


# ============================================================
# 全局单例
# ============================================================

_retriever: Optional[HybridRetriever] = None
_retriever_lock = threading.Lock()


def get_retriever() -> HybridRetriever:
    """获取 HybridRetriever 全局单例。"""
    global _retriever
    if _retriever is None:
        with _retriever_lock:
            if _retriever is None:
                _retriever = HybridRetriever()
    return _retriever


def hybrid_retrieve(course_id: int, question: str, top_k: int = 6) -> List[dict]:
    """便捷函数：等同于 get_retriever().retrieve(...) """
    return get_retriever().retrieve(course_id, question, top_k)
