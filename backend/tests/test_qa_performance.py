import requests

import mysql_client
import neo4j_client
import qwen_client


def test_qa_timeout_returns_graph_fallback(monkeypatch):
    """验证 Qwen 超时时降级返回图谱内容（使用混合检索或旧 bigram）"""
    monkeypatch.setattr(mysql_client, "get_study_progress_summary", lambda *_: "掌握率 60%")

    # 优先 mock 新混合检索模块；若未安装 jieba 则降级 mock 旧接口
    try:
        import rag_retrieval
        monkeypatch.setattr(
            rag_retrieval,
            "hybrid_retrieve",
            lambda *_args, **_kwargs: [{
                "id": "n1",
                "name": "测试知识点",
                "type": "概念",
                "description": "来自课程知识图谱的可信说明",
                "definition": "",
                "score": 0.95,
            }],
        )
    except ImportError:
        monkeypatch.setattr(
            neo4j_client,
            "retrieve_relevant_nodes",
            lambda *_args, **_kwargs: [{
                "id": "n1",
                "name": "测试知识点",
                "type": "概念",
                "description": "来自课程知识图谱的可信说明",
            }],
        )

    def timeout(*_args, **_kwargs):
        raise requests.Timeout("model timeout")

    monkeypatch.setattr(qwen_client, "_call_qwen", timeout)
    result = qwen_client.chat_with_rag("请解释这个知识点", 1, 2)

    assert result["degraded"] is True
    assert result["response_time_ms"] < 15_000
    assert result["references"][0]["name"] == "测试知识点"
    assert "测试知识点" in result["answer"]


def test_hybrid_retriever_bm25_fallback():
    """验证混合检索在 BM25 模式下至少可返回结果（无需向量 API）"""
    try:
        from rag_retrieval import HybridRetriever
    except ImportError:
        return  # jieba 未安装，跳过测试

    # 构造模拟节点数据
    mock_nodes = [
        {"id": "k1", "name": "路由协议", "type": "概念",
         "description": "路由器之间交换路由信息的协议", "definition": "RIP、OSPF、BGP等"},
        {"id": "k2", "name": "TCP三次握手", "type": "概念",
         "description": "建立TCP连接的过程", "definition": "SYN→SYN-ACK→ACK"},
        {"id": "k3", "name": "网络拓扑", "type": "概念",
         "description": "网络中节点的物理或逻辑布局", "definition": ""},
    ]

    # Mock BM25 的 fit（跳过 Neo4j 依赖）
    retriever = HybridRetriever()
    retriever._bm25.fit(mock_nodes)
    retriever._vector._available = False  # 强制关闭向量

    results = retriever._bm25.search("什么是路由协议", top_k=3)
    assert len(results) > 0
    # "路由协议" 应该排在最前面
    assert results[0][0] == "k1", f"Expected k1 first, got {results[0][0]}"


def test_jieba_tokenization():
    """验证 jieba 分词效果优于旧 bigram"""
    try:
        from rag_retrieval import jieba_tokenize
    except ImportError:
        return

    # 测试 1：专业术语正确切分
    tokens = jieba_tokenize("路由器之间交换路由信息的协议")
    assert "路由器" in tokens
    assert "路由" in tokens
    assert "协议" in tokens
    # jieba 不会产生 "由器" "间交" 这种无意义 bigram
    assert "由器" not in tokens

    # 测试 2：英文混合
    tokens2 = jieba_tokenize("TCP三次握手的过程")
    assert "TCP" in tokens2 or "tcp" in [t.lower() for t in tokens2]
    assert "三次" in tokens2 or "握手" in tokens2

    # 测试 3：短文本
    tokens3 = jieba_tokenize("")
    assert tokens3 == []

    tokens4 = jieba_tokenize("路由")
    assert len(tokens4) == 1
    assert tokens4[0] == "路由"


def test_vector_retriever_fingerprint_detects_text_change():
    """验证向量索引文本指纹：相同文本指纹一致、变更后不一致、顺序无关。"""
    try:
        from rag_retrieval import VectorRetriever
    except ImportError:
        return

    # 相同文本 → 相同指纹
    fp1 = VectorRetriever._fingerprint({"a": "物理层", "b": "数据链路层"})
    fp2 = VectorRetriever._fingerprint({"a": "物理层", "b": "数据链路层"})
    assert fp1 == fp2

    # 文本变更 → 指纹不同
    fp3 = VectorRetriever._fingerprint({"a": "物理层", "b": "数据链路层（修改）"})
    assert fp1 != fp3

    # 键顺序不影响指纹（内部排序）
    fp4 = VectorRetriever._fingerprint({"b": "数据链路层", "a": "物理层"})
    assert fp1 == fp4

