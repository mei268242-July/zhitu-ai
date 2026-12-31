-- ============================================================
-- Neo4j 向量索引创建脚本（可选/一次性执行）
-- ============================================================
-- 用途：在 Neo4j 中为 KnowledgeNode 节点创建向量索引，
--       用于持久化存储 embedding，支持原生向量相似度检索。
--
-- 前提条件：
--   - Neo4j >= 5.13（向量索引为 5.13+ 企业版功能）
--     Community Edition 不支持原生向量索引，但本项目的
--     rag_retrieval.py 已内置内存缓存方案作为降级。
--   - embedding 维度需与 DashScope text-embedding-v3 一致
--     （当前为 1024 维；如切换模型需同步修改）
--
-- 执行方式：
--   1. Neo4j Browser 中直接运行
--   2. 或 cypher-shell -u neo4j -p <password> -f 此文件
--
-- 注意：
--   此脚本是可选增强。不执行不影响系统正常运行，
--   HybridRetriever 默认使用内存缓存存放 embedding。
-- ============================================================

-- 步骤 1：创建向量索引（仅需执行一次）
-- 若已存在同名索引会报错，可先 DROP 或用 IF NOT EXISTS（5.18+）
CREATE VECTOR INDEX knowledge_node_embeddings IF NOT EXISTS
FOR (n:KnowledgeNode) ON (n.embedding)
OPTIONS {
  indexConfig: {
    `vector.dimensions`: 1024,
    `vector.similarity_function`: 'cosine'
  }
};

-- 步骤 2（可选）：验证索引创建成功
SHOW VECTOR INDEXES YIELD name, state, type, entityType, labelsOrTypes
WHERE name = 'knowledge_node_embeddings'
RETURN name, state, entityType;

-- 步骤 3：示例 —— 为已有节点写入 embedding 的 Cypher 模板
-- （实际写入由 Python 端 rag_retrieval.py 的 VectorRetriever.index() 负责）
-- 以下仅为手动测试参考：

/*
MATCH (n:KnowledgeNode {course_id: 1, node_id: 'k0'})
SET n.embedding = [0.012, -0.034, ...]   -- 1024 维向量
RETURN n.name, size(n.embedding) AS dims;
*/

-- 步骤 4：示例 —— 向量相似度检索查询
-- （实际使用时 Python 端通过 Neo4j Python driver 执行类似查询）

/*
MATCH (n:KnowledgeNode {course_id: $course_id})
WHERE n.embedding IS NOT NULL
CALL db.index.vector.queryNodes(
  'knowledge_node_embeddings',
  $top_k,
  $query_embedding
) YIELD node, score
RETURN node.node_id AS id, node.name AS name, score
ORDER BY score DESC;
*/
