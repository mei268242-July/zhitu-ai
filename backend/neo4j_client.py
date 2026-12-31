"""
图谱数据存储层（Neo4j 图数据库）

存储内容：
1. 知识点节点和关系 —— 用于图谱渲染和路径生成
2. 用户标记（MASTERY / EXAM_SCOPE）—— 用于图谱染色（双写 MySQL）

Neo4j 连接：bolt://localhost:7687，用户名/密码见 config.py

===== 染色规则（与前端 colors.ts 保持一致）=====
| mastery     | exam  | 颜色     | 含义              |
|-------------|-------|---------|-------------------|
| mastered    | true  | #22C55E | 绿色实线 已掌握+考 |
| mastered    | false | #86EFAC | 绿色虚线 已掌握+不考|
| learning    | true  | #EAB308 | 黄色实线 学习中+考 |
| unfamiliar  | true  | #EF4444 | 红色实线 未掌握+考 |
| unfamiliar  | false | #9CA3AF | 灰色虚线 未掌握+不考|
| null        | null  | #D1D5DB | 浅灰     未标记     |
"""
from neo4j import GraphDatabase
from config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
import math
import re
import time

# ============================================================
# 全局驱动与连接管理
# ============================================================

_driver = None
_NODE_CACHE = {}
_NODE_CACHE_TTL = 300


def invalidate_node_cache(course_id: int | None = None) -> None:
    """图谱发生写操作后清理节点缓存，避免学情分析读取旧节点。"""
    if course_id is None:
        _NODE_CACHE.clear()
    else:
        _NODE_CACHE.pop(int(course_id), None)

# ============================================================
# 知识点向量索引（RAG 向量检索用，Neo4j 5.11+ 支持原生向量索引）
# ============================================================
VECTOR_INDEX_NAME = "knowledge_node_embedding"
VECTOR_DIMENSIONS = 1024  # DashScope text-embedding-v3 默认输出维度


def _get_driver():
    """获取或创建 Neo4j 驱动实例（单例）"""
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(
            NEO4J_URI,
            auth=(NEO4J_USER, NEO4J_PASSWORD),
            connection_timeout=5.0,
            connection_acquisition_timeout=5.0,
        )
    return _driver


def close_driver():
    """关闭 Neo4j 驱动"""
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None


# ============================================================
# 表结构初始化（幂等）
# ============================================================

def init_neo4j_constraints():
    """初始化 Neo4j 约束和索引（启动时调用）。

    必须先验证 Bolt 连接，并消费每条建模语句的结果。旧实现把连接失败也当成
    “可能不支持 IF NOT EXISTS”吞掉，调用方因此会错误打印初始化成功。
    """
    driver = _get_driver()
    driver.verify_connectivity()

    statements = (
        "CREATE CONSTRAINT unique_knowledge_node IF NOT EXISTS "
        "FOR (n:KnowledgeNode) REQUIRE (n.course_id, n.node_id) IS UNIQUE",
        "CREATE CONSTRAINT unique_published_knowledge_node IF NOT EXISTS "
        "FOR (n:PublishedKnowledgeNode) REQUIRE (n.course_id, n.node_id) IS UNIQUE",
        "CREATE CONSTRAINT unique_published_graph IF NOT EXISTS "
        "FOR (g:PublishedGraph) REQUIRE g.course_id IS UNIQUE",
        "CREATE INDEX published_graph_metadata IF NOT EXISTS "
        "FOR (g:PublishedGraph) ON (g.version, g.published_at)",
        "CREATE CONSTRAINT unique_draft_graph IF NOT EXISTS "
        "FOR (d:DraftGraph) REQUIRE d.course_id IS UNIQUE",
        "CREATE INDEX draft_graph_updated_at IF NOT EXISTS "
        "FOR (d:DraftGraph) ON (d.updated_at)",
    )
    with driver.session() as session:
        for statement in statements:
            session.run(statement).consume()

    # 向量索引（Neo4j 5.11+ 原生向量索引）：独立容错。老版本 Neo4j 或社区版
    # 不支持时仅打印告警，不影响其余约束和图谱功能。embedding 属性由
    # rag_retrieval.VectorRetriever 在首次向量检索时持久化写入。
    vector_index_ok = False
    try:
        with driver.session() as session:
            session.run(
                "CREATE VECTOR INDEX knowledge_node_embedding IF NOT EXISTS "
                "FOR (n:KnowledgeNode) ON (n.embedding) "
                "OPTIONS {indexConfig: {`vector.dimensions`: $dims, "
                "`vector.similarity_function`: 'cosine'}}",
                dims=VECTOR_DIMENSIONS,
            ).consume()
        vector_index_ok = True
    except Exception as exc:
        print(f"[Neo4j] 向量索引创建失败（需 Neo4j 5.11+），向量检索将降级为 BM25: {exc}")

    return {"ok": True, "schema_rules": len(statements), "vector_index": vector_index_ok}


# ============================================================
# 关系类型映射
# ============================================================

REL_TYPE_MAP = {
    "前置知识":   "PREREQUISITE",
    "PREREQUISITE": "PREREQUISITE",
    "包含":       "CONTAINS",
    "CONTAINS":   "CONTAINS",
    "相关":       "RELATED",
    "RELATED":    "RELATED",
    "RELATED_TO": "RELATED",
    "应用实例":   "APPLICATION",
    "APPLICATION": "APPLICATION",
    "子概念": "SUB_CONCEPT",
    "SUB_CONCEPT": "SUB_CONCEPT",
    "扩展": "EXTENDS_FROM",
    "EXTENDS_FROM": "EXTENDS_FROM",
    "对比": "CONTRASTS_WITH",
    "CONTRASTS_WITH": "CONTRASTS_WITH",
    "具有特征": "HAS_FEATURE",
    "HAS_FEATURE": "HAS_FEATURE",
}

REL_CN_MAP = {
    "PREREQUISITE": "前置知识",
    "CONTAINS": "包含",
    "RELATED": "相关",
    "APPLICATION": "应用实例",
    "SUB_CONCEPT": "子概念",
    "EXTENDS_FROM": "扩展",
    "CONTRASTS_WITH": "对比",
    "HAS_FEATURE": "具有特征",
}


def _is_course_container_node(node: dict) -> bool:
    """Course titles are page containers, not knowledge points."""
    node_id = str(node.get("id") or node.get("node_id") or "").strip().lower()
    node_type = "".join(str(node.get("type") or "").lower().split()).replace("_", "")
    return node_id == "course_root" or node_type in {
        "课程", "课程根节点", "course", "courseroot", "navigation", "导航",
    }


# ============================================================
# 知识点节点 CRUD
# ============================================================

def create_knowledge_nodes(course_id: int, nodes: list) -> int:
    """批量创建知识点节点（从大模型抽取结果写入）。返回该课程当前节点总数。"""
    invalidate_node_cache(course_id)
    driver = _get_driver()
    with driver.session() as session:
        for node_data in nodes:
            if _is_course_container_node(node_data):
                continue
            nid = node_data.get("id")
            if not nid:
                continue
            name = node_data.get("name", nid)
            ntype = node_data.get("type", "概念")
            desc = node_data.get("description", "")
            # 部分抽取结果只返回 description。保留字段语义的同时，为定义提供可用兜底，
            # 避免教师端出现“有简介但所有节点均暂无定义”的割裂体验。
            definition = node_data.get("definition") or desc
            examples = node_data.get("examples", [])
            resources = node_data.get("resources", [])
            source_text = node_data.get("source_text", "")
            source_verified = bool(node_data.get("source_verified", False))
            evidence_method = node_data.get("evidence_method", "")
            source_document = node_data.get("source_document", "")
            source_documents = node_data.get("source_documents")
            if not isinstance(source_documents, list):
                source_documents = [source_document] if source_document else []
            session.run(
                """
                MERGE (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
                WITH n, properties(n) AS p
                SET n.name = $name, n.type = $type, n.description = $description,
                    n.definition = $definition, n.examples = $examples,
                    n.resources = $resources, n.source_text = $source_text,
                    n.source_verified = $source_verified,
                    n.evidence_method = $evidence_method,
                    n.structure_level = CASE
                      WHEN $structure_level IS NULL THEN p['structure_level']
                      ELSE $structure_level
                    END,
                    n.alignment_status = $alignment_status,
                    n.alignment_confidence = $alignment_confidence,
                    n.alignment_candidate_id = $alignment_candidate_id,
                    n.alignment_candidate_name = $alignment_candidate_name,
                    n.source_document = $source_document,
                    n.source_documents = reduce(
                      sources = COALESCE(p['source_documents'], []),
                      source IN $source_documents |
                        CASE WHEN source IN sources THEN sources ELSE sources + source END
                    )
                """,
                course_id=course_id, node_id=nid,
                name=name, type=ntype, description=desc,
                definition=definition,
                examples=examples if isinstance(examples, list) else [str(examples)],
                resources=resources if isinstance(resources, list) else [str(resources)],
                source_text=source_text, source_document=source_document,
                source_verified=source_verified, evidence_method=evidence_method,
                structure_level=(
                    int(node_data["structure_level"])
                    if node_data.get("structure_level") is not None else None
                ),
                alignment_status=node_data.get("alignment_status", "unique"),
                alignment_confidence=float(node_data.get("alignment_confidence") or 0),
                alignment_candidate_id=node_data.get("alignment_candidate_id", ""),
                alignment_candidate_name=node_data.get("alignment_candidate_name", ""),
                source_documents=source_documents,
            )

        # 返回该课程节点总数
        result = session.run(
            "MATCH (n:KnowledgeNode {course_id: $course_id}) RETURN count(n) AS cnt",
            course_id=course_id
        )
        return result.single()["cnt"]


def get_all_nodes(course_id: int) -> list:
    """获取某课程全部知识点节点（课程级五分钟只读缓存）。"""
    cached = _NODE_CACHE.get(course_id)
    if cached is not None:
        value, created_at = cached
        if time.time() - created_at < _NODE_CACHE_TTL:
            return [dict(item) for item in value]
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            RETURN n.node_id AS id, n.name AS name, n.type AS type,
                   COALESCE(p['description'], '') AS description,
                   CASE WHEN trim(COALESCE(p['definition'], '')) = ''
                        THEN COALESCE(p['description'], '')
                        ELSE p['definition'] END AS definition,
                   COALESCE(p['examples'], []) AS examples,
                   COALESCE(p['resources'], []) AS resources,
                   COALESCE(p['source_text'], '') AS source_text,
                   COALESCE(p['source_verified'], false) AS source_verified,
                   COALESCE(p['evidence_method'], '') AS evidence_method,
                   p['structure_level'] AS structure_level,
                   COALESCE(p['alignment_status'], 'unique') AS alignment_status,
                   COALESCE(p['alignment_confidence'], 0.0) AS alignment_confidence,
                   COALESCE(p['alignment_candidate_id'], '') AS alignment_candidate_id,
                   COALESCE(p['alignment_candidate_name'], '') AS alignment_candidate_name,
                   COALESCE(p['source_document'], '') AS source_document,
                   COALESCE(p['chapter_id'], '') AS chapter_id
            ORDER BY n.name
            """,
            course_id=course_id
        )
        value = [record.data() for record in result]
    _NODE_CACHE[course_id] = (value, time.time())
    return [dict(item) for item in value]


def get_nodes_by_source_document(course_id: int, filename: str) -> list:
    """返回某份资料抽取的节点，供教师人工抽样验证准确率。"""
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            WHERE $filename IN COALESCE(p['source_documents'], [p['source_document']])
            RETURN n.node_id AS node_id, n.name AS name, n.type AS type,
                   COALESCE(p['description'], '') AS description,
                   COALESCE(p['source_text'], '') AS source_text
            ORDER BY n.name
            """,
            course_id=course_id, filename=filename,
        )
        return [record.data() for record in result]


def remove_document_from_graph(course_id: int, filename: str) -> dict:
    invalidate_node_cache(course_id)
    """移除文档来源；只删除不再被其他资料支持的节点及其关系。"""
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            WHERE $filename IN COALESCE(p['source_documents'], [p['source_document']])
            SET n.source_documents = [source IN COALESCE(p['source_documents'], [p['source_document']])
                                      WHERE source <> $filename]
            WITH n, properties(n) AS updated
            WHERE size(updated['source_documents']) = 0
            RETURN n.node_id AS node_id
            """,
            course_id=course_id, filename=filename,
        )
        orphan_ids = [record["node_id"] for record in result]
        if orphan_ids:
            session.run(
                """
                MATCH (n:KnowledgeNode {course_id: $course_id})
                WHERE n.node_id IN $node_ids
                DETACH DELETE n
                """,
                course_id=course_id, node_ids=orphan_ids,
            ).consume()
        deleted = len(orphan_ids)
        remaining_result = session.run(
            "MATCH (n:KnowledgeNode {course_id: $course_id}) RETURN count(n) AS count",
            course_id=course_id,
        )
        return {"deleted_nodes": deleted, "remaining_nodes": remaining_result.single()["count"]}


def update_node(course_id: int, node_id: str, properties: dict):
    invalidate_node_cache(course_id)
    """更新知识点属性（教师手动编辑）"""
    if not properties:
        return
    driver = _get_driver()
    set_items = ", ".join(f"n.{k} = ${k}" for k in properties)
    params = {k: v for k, v in properties.items()}
    params["course_id"] = course_id
    params["node_id"] = node_id
    with driver.session() as session:
        session.run(
            f"""
            MATCH (n:KnowledgeNode {{course_id: $course_id, node_id: $node_id}})
            SET {set_items}
            """,
            **params
        )


def delete_node(course_id: int, node_id: str):
    invalidate_node_cache(course_id)
    """删除知识点及其所有关联关系"""
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            DETACH DELETE n
            """,
            course_id=course_id, node_id=node_id
        )


def _chapter_title_aliases(titles: list[str]) -> list[str]:
    """兼容图谱结构节点仅保存“第二章”或“物理层”的旧数据。"""
    aliases = set()
    for raw_title in titles:
        title = str(raw_title or "").strip()
        if not title:
            continue
        aliases.add(title)
        match = re.match(r"^(第\s*[一二三四五六七八九十百0-9]+\s*[章节篇])\s*(.*)$", title)
        if match:
            aliases.add(match.group(1).replace(" ", ""))
            if match.group(2).strip():
                aliases.add(match.group(2).strip())
    return sorted(aliases)


def rename_chapter_structure_nodes(course_id: int, old_title: str, new_title: str) -> int:
    """同步修改图谱内由文档结构生成的章/节节点名称。"""
    invalidate_node_cache(course_id)
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WHERE n.evidence_method = 'document_structure' AND n.name IN $old_titles
            SET n.name = $new_title
            RETURN count(n) AS updated
            """,
            course_id=course_id,
            old_titles=_chapter_title_aliases([old_title]),
            new_title=new_title,
        ).single()
        return int(result["updated"] if result else 0)


def delete_nodes_in_chapters(
    course_id: int,
    chapter_ids: list[int],
    chapter_titles: list[str] | None = None,
) -> int:
    """删除指定章/节绑定的全部知识点及其图谱关系，返回节点数。"""
    if not chapter_ids:
        return 0
    invalidate_node_cache(course_id)
    normalized_ids = [str(chapter_id) for chapter_id in chapter_ids]
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WHERE toString(COALESCE(n.chapter_id, '')) IN $chapter_ids
               OR (n.evidence_method = 'document_structure' AND n.name IN $chapter_titles)
            WITH collect(n) AS nodes, count(n) AS deleted
            FOREACH (node IN nodes | DETACH DELETE node)
            RETURN deleted
            """,
            course_id=course_id,
            chapter_ids=normalized_ids,
            chapter_titles=_chapter_title_aliases(chapter_titles or []),
        ).single()
        return int(result["deleted"] if result else 0)


def clear_course_draft(course_id: int) -> dict:
    invalidate_node_cache(course_id)
    """清空课程教师草稿，保留已发布给学生的独立快照。"""
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH collect(n) AS nodes, count(n) AS deleted_nodes
            FOREACH (node IN nodes | DETACH DELETE node)
            MERGE (d:DraftGraph {course_id: $course_id})
            SET d.updated_at = datetime()
            RETURN deleted_nodes
            """,
            course_id=course_id,
        ).single()
    return {"deleted_nodes": int(result["deleted_nodes"] if result else 0)}


# ============================================================
# 关系 CRUD
# ============================================================

def create_relations(course_id: int, relations: list) -> int:
    """批量创建关系（从大模型抽取结果写入）。返回成功创建的关系数。"""
    count = 0
    driver = _get_driver()
    with driver.session() as session:
        for rel in relations:
            rel_type = REL_TYPE_MAP.get(rel.get("relType", ""))
            if not rel_type:
                continue
            src = rel.get("source")
            tgt = rel.get("target")
            if not src or not tgt:
                continue
            if rel.get("review_status") == "curated_verified":
                # Reviewed course rules supersede stale reverse/wrong-type edges left by
                # earlier extraction versions for the same concept pair.
                session.run(
                    """
                    MATCH (a:KnowledgeNode {course_id: $course_id, node_id: $source})
                    MATCH (b:KnowledgeNode {course_id: $course_id, node_id: $target})
                    MATCH (a)-[old]-(b)
                    DELETE old
                    """,
                    course_id=course_id, source=src, target=tgt,
                ).consume()
            result = session.run(
                f"""
                MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $source}})
                MATCH (b:KnowledgeNode {{course_id: $course_id, node_id: $target}})
                MERGE (a)-[r:{rel_type}]->(b)
                SET r.evidence=$evidence, r.confidence=$confidence,
                    r.evidence_verified=$evidence_verified,
                    r.review_status=$review_status,
                    r.validation_sources=$validation_sources,
                    r.consensus_score=$consensus_score,
                    r.schema_score=$schema_score,
                    r.rag_consistency=$rag_consistency,
                    r.graph_consistency=$graph_consistency
                """,
                course_id=course_id, source=src, target=tgt,
                evidence=rel.get("evidence", ""),
                confidence=float(rel.get("confidence") or 0),
                evidence_verified=bool(rel.get("evidence_verified", False)),
                review_status=rel.get("review_status", "unverified"),
                validation_sources=rel.get("validation_sources", []),
                consensus_score=float(rel.get("consensus_score") or 0),
                schema_score=float(rel.get("schema_score") or 0),
                rag_consistency=float(rel.get("rag_consistency") or 0),
                graph_consistency=float(rel.get("graph_consistency") or 0),
            )
            count += result.consume().counters.relationships_created
    return count


def replace_course_graph(course_id: int, nodes: list, relations: list) -> dict:
    invalidate_node_cache(course_id)
    """在单个事务中用重新抽取结果替换教师草稿。

    发布快照使用独立标签，不会受影响；事务失败时 Neo4j 会自动回滚，避免教师
    因重新计算失败而丢失当前草稿。
    """
    valid_nodes = [
        node for node in nodes
        if node.get("id") and not _is_course_container_node(node)
    ]

    def _replace(tx):
        tx.run(
            "MATCH (n:KnowledgeNode {course_id: $course_id}) DETACH DELETE n",
            course_id=course_id,
        ).consume()

        for node_data in valid_nodes:
            description = node_data.get("description", "")
            source_document = node_data.get("source_document", "")
            source_documents = node_data.get("source_documents") or (
                [source_document] if source_document else []
            )
            tx.run(
                """
                CREATE (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
                SET n.name=$name, n.type=$type, n.description=$description,
                    n.definition=$definition, n.examples=$examples,
                    n.resources=$resources, n.source_text=$source_text,
                    n.source_verified=$source_verified,
                    n.evidence_method=$evidence_method,
                    n.alignment_status=$alignment_status,
                    n.alignment_confidence=$alignment_confidence,
                    n.alignment_candidate_id=$alignment_candidate_id,
                    n.alignment_candidate_name=$alignment_candidate_name,
                    n.source_document=$source_document,
                    n.source_documents=$source_documents,
                    n.exam_scope=$exam_scope
                """,
                course_id=course_id,
                node_id=node_data["id"],
                name=node_data.get("name") or node_data.get("label") or node_data["id"],
                type=node_data.get("type", "概念"),
                description=description,
                definition=node_data.get("definition") or description,
                examples=node_data.get("examples") if isinstance(node_data.get("examples"), list) else [],
                resources=node_data.get("resources") if isinstance(node_data.get("resources"), list) else [],
                source_text=node_data.get("source_text", ""),
                source_verified=bool(node_data.get("source_verified", False)),
                evidence_method=node_data.get("evidence_method", ""),
                alignment_status=node_data.get("alignment_status", "unique"),
                alignment_confidence=float(node_data.get("alignment_confidence") or 0),
                alignment_candidate_id=node_data.get("alignment_candidate_id", ""),
                alignment_candidate_name=node_data.get("alignment_candidate_name", ""),
                source_document=source_document,
                source_documents=source_documents,
                exam_scope=bool(node_data.get("exam_scope", True)),
            ).consume()

        created_relations = 0
        for relation in relations:
            rel_type = REL_TYPE_MAP.get(relation.get("relType") or relation.get("relation") or "")
            source = relation.get("source")
            target = relation.get("target")
            if not rel_type or not source or not target:
                continue
            result = tx.run(
                f"""
                MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $source}})
                MATCH (b:KnowledgeNode {{course_id: $course_id, node_id: $target}})
                MERGE (a)-[r:{rel_type}]->(b)
                SET r.evidence=$evidence, r.confidence=$confidence,
                    r.evidence_verified=$evidence_verified,
                    r.review_status=$review_status,
                    r.validation_sources=$validation_sources,
                    r.consensus_score=$consensus_score,
                    r.schema_score=$schema_score,
                    r.rag_consistency=$rag_consistency,
                    r.graph_consistency=$graph_consistency
                """,
                course_id=course_id,
                source=source,
                target=target,
                evidence=relation.get("evidence", ""),
                confidence=float(relation.get("confidence") or 0),
                evidence_verified=bool(relation.get("evidence_verified", False)),
                review_status=relation.get("review_status", "unverified"),
                validation_sources=relation.get("validation_sources", []),
                consensus_score=float(relation.get("consensus_score") or 0),
                schema_score=float(relation.get("schema_score") or 0),
                rag_consistency=float(relation.get("rag_consistency") or 0),
                graph_consistency=float(relation.get("graph_consistency") or 0),
            )
            created_relations += result.consume().counters.relationships_created
        tx.run(
            "MERGE (d:DraftGraph {course_id: $course_id}) SET d.updated_at=datetime()",
            course_id=course_id,
        ).consume()
        return created_relations

    driver = _get_driver()
    with driver.session() as session:
        created_relations = session.execute_write(_replace)
    return {"node_count": len(valid_nodes), "relation_count": created_relations}


def delete_relation(course_id: int, source_id: str, target_id: str, rel_type: str):
    """删除指定关系"""
    rel_type = REL_TYPE_MAP.get(rel_type)
    if not rel_type:
        raise ValueError("不支持的关系类型")
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            f"""
            MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $source}})
                  -[r:{rel_type}]->
                  (b:KnowledgeNode {{course_id: $course_id, node_id: $target}})
            DELETE r
            """,
            course_id=course_id, source=source_id, target=target_id
        )


def replace_course_relations(course_id: int, relations: list) -> dict:
    """原子替换教师草稿中的知识关系；节点和学生已发布快照保持不变。"""
    prepared = []
    for relation in relations:
        rel_type = REL_TYPE_MAP.get(relation.get("relType") or relation.get("relation") or "")
        source, target = relation.get("source"), relation.get("target")
        if not rel_type or not source or not target or str(source) == str(target):
            continue
        prepared.append((rel_type, str(source), str(target), relation))

    def _replace(tx):
        removed = tx.run(
            """
            MATCH (a:KnowledgeNode {course_id: $course_id})-[r]->
                  (b:KnowledgeNode {course_id: $course_id})
            DELETE r
            """,
            course_id=course_id,
        ).consume().counters.relationships_deleted
        created = 0
        for rel_type, source, target, relation in prepared:
            result = tx.run(
                f"""
                MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $source}})
                MATCH (b:KnowledgeNode {{course_id: $course_id, node_id: $target}})
                MERGE (a)-[r:{rel_type}]->(b)
                SET r.evidence=$evidence, r.confidence=$confidence,
                    r.evidence_verified=$evidence_verified,
                    r.review_status=$review_status,
                    r.validation_sources=$validation_sources,
                    r.consensus_score=$consensus_score,
                    r.schema_score=$schema_score,
                    r.rag_consistency=$rag_consistency,
                    r.graph_consistency=$graph_consistency,
                    r.original_relation_type=$original_relation_type
                """,
                course_id=course_id, source=source, target=target,
                evidence=relation.get("evidence", ""),
                confidence=float(relation.get("confidence") or 0),
                evidence_verified=bool(relation.get("evidence_verified", False)),
                review_status=relation.get("review_status", "unverified"),
                validation_sources=relation.get("validation_sources", []),
                consensus_score=float(relation.get("consensus_score") or 0),
                schema_score=float(relation.get("schema_score") or 0),
                rag_consistency=float(relation.get("rag_consistency") or 0),
                graph_consistency=float(relation.get("graph_consistency") or 0),
                original_relation_type=relation.get("original_relation_type", ""),
            )
            created += result.consume().counters.relationships_created
        tx.run(
            "MERGE (d:DraftGraph {course_id: $course_id}) SET d.updated_at=datetime()",
            course_id=course_id,
        ).consume()
        return removed, created

    invalidate_node_cache(course_id)
    driver = _get_driver()
    with driver.session() as session:
        removed, created = session.execute_write(_replace)
    return {"removed_count": removed, "created_count": created, "relation_count": len(prepared)}


# ============================================================
# 图谱查询
# ============================================================

def get_full_graph(course_id: int) -> dict:
    """获取完整图谱数据（供前端 AntV G6 渲染用，含节点描述）"""
    driver = _get_driver()
    with driver.session() as session:
        nodes_result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            RETURN n.node_id AS id, n.name AS label, n.type AS type,
                   COALESCE(p['description'], '') AS description,
                   CASE WHEN trim(COALESCE(p['definition'], '')) = ''
                        THEN COALESCE(p['description'], '')
                        ELSE p['definition'] END AS definition,
                   COALESCE(p['examples'], []) AS examples,
                   COALESCE(p['resources'], []) AS resources,
                   COALESCE(p['source_text'], '') AS source_text,
                   COALESCE(p['source_verified'], false) AS source_verified,
                   COALESCE(p['evidence_method'], '') AS evidence_method,
                   p['structure_level'] AS structure_level,
                   COALESCE(p['alignment_status'], 'unique') AS alignment_status,
                   COALESCE(p['alignment_confidence'], 0.0) AS alignment_confidence,
                   COALESCE(p['alignment_candidate_id'], '') AS alignment_candidate_id,
                   COALESCE(p['alignment_candidate_name'], '') AS alignment_candidate_name,
                   COALESCE(p['source_document'], '') AS source_document,
                   COALESCE(n.chapter_id, '') AS chapter_id,
                   COALESCE(p['exam_scope'], true) AS exam_scope,
                   p['layout_x'] AS layout_x, p['layout_y'] AS layout_y
            ORDER BY n.name
            """,
            course_id=course_id
        )
        nodes = [record.data() for record in nodes_result]
        nodes = [node for node in nodes if not _is_course_container_node(node)]
        visible_node_ids = {str(node["id"]) for node in nodes}

        edges_result = session.run(
            """
            MATCH (a:KnowledgeNode {course_id: $course_id})
                  -[r]->
                  (b:KnowledgeNode {course_id: $course_id})
            WITH a, b, r, properties(r) AS rp
            RETURN a.node_id AS source, b.node_id AS target, type(r) AS relation,
                   COALESCE(rp['evidence'], '') AS evidence,
                   COALESCE(rp['confidence'], 0.0) AS confidence,
                   COALESCE(rp['evidence_verified'], false) AS evidence_verified,
                   COALESCE(rp['review_status'], 'unverified') AS review_status,
                   COALESCE(rp['validation_sources'], []) AS validation_sources,
                   COALESCE(rp['consensus_score'], 0.0) AS consensus_score,
                   COALESCE(rp['schema_score'], 0.0) AS schema_score,
                   COALESCE(rp['rag_consistency'], 0.0) AS rag_consistency,
                   COALESCE(rp['graph_consistency'], 0.0) AS graph_consistency
            """,
            course_id=course_id
        )
        edges = [record.data() for record in edges_result]
        edges = [
            edge for edge in edges
            if str(edge.get("source")) in visible_node_ids
            and str(edge.get("target")) in visible_node_ids
        ]

    return {"nodes": nodes, "edges": edges}


def get_published_graph(course_id: int) -> dict | None:
    """读取学生可见的发布快照；未发布时返回 None。"""
    driver = _get_driver()
    with driver.session() as session:
        meta = session.run(
            "MATCH (g:PublishedGraph {course_id: $course_id}) "
            "RETURN g.version AS version, toString(g.published_at) AS published_at, "
            "       COALESCE(g.layout_mode, '') AS layout_mode",
            course_id=course_id,
        ).single()
        if not meta:
            return None
        nodes_result = session.run(
            """
            MATCH (n:PublishedKnowledgeNode {course_id: $course_id})
            WITH n, properties(n) AS p
            RETURN n.node_id AS id, n.name AS label, n.type AS type,
                   COALESCE(p['description'], '') AS description,
                   CASE WHEN trim(COALESCE(p['definition'], '')) = ''
                        THEN COALESCE(p['description'], '')
                        ELSE p['definition'] END AS definition,
                   COALESCE(p['examples'], []) AS examples,
                   COALESCE(p['resources'], []) AS resources,
                   COALESCE(p['source_text'], '') AS source_text,
                   COALESCE(p['source_verified'], false) AS source_verified,
                   COALESCE(p['evidence_method'], '') AS evidence_method,
                   p['structure_level'] AS structure_level,
                   COALESCE(p['source_document'], '') AS source_document,
                   COALESCE(p['chapter_id'], '') AS chapter_id,
                   COALESCE(p['exam_scope'], true) AS exam_scope,
                   p['layout_x'] AS layout_x, p['layout_y'] AS layout_y
            ORDER BY n.name
            """,
            course_id=course_id,
        )
        edges_result = session.run(
            """
            MATCH (a:PublishedKnowledgeNode {course_id: $course_id})-[r]->
                  (b:PublishedKnowledgeNode {course_id: $course_id})
            WITH a, b, r, properties(r) AS rp
            RETURN a.node_id AS source, b.node_id AS target, type(r) AS relation,
                   COALESCE(rp['evidence'], '') AS evidence,
                   COALESCE(rp['confidence'], 0.0) AS confidence,
                   COALESCE(rp['evidence_verified'], false) AS evidence_verified,
                   COALESCE(rp['review_status'], 'unverified') AS review_status,
                   COALESCE(rp['validation_sources'], []) AS validation_sources,
                   COALESCE(rp['consensus_score'], 0.0) AS consensus_score,
                   COALESCE(rp['schema_score'], 0.0) AS schema_score,
                   COALESCE(rp['rag_consistency'], 0.0) AS rag_consistency,
                   COALESCE(rp['graph_consistency'], 0.0) AS graph_consistency
            """,
            course_id=course_id,
        )
        nodes = [record.data() for record in nodes_result]
        nodes = [node for node in nodes if not _is_course_container_node(node)]
        visible_node_ids = {str(node["id"]) for node in nodes}
        edges = [record.data() for record in edges_result]
        edges = [
            edge for edge in edges
            if str(edge.get("source")) in visible_node_ids
            and str(edge.get("target")) in visible_node_ids
        ]
        return {
            "nodes": nodes,
            "edges": edges,
            "publication": meta.data(),
        }


def get_graph_publication_status(course_id: int) -> dict:
    """返回发布版本及草稿是否已变化。"""
    driver = _get_driver()
    with driver.session() as session:
        row = session.run(
            """
            OPTIONAL MATCH (g:PublishedGraph {course_id: $course_id})
            OPTIONAL MATCH (d:DraftGraph {course_id: $course_id})
            RETURN g.version AS version, toString(g.published_at) AS published_at,
                   toString(d.updated_at) AS draft_updated_at,
                   CASE WHEN g IS NULL THEN true
                        WHEN d.updated_at IS NULL THEN false
                        ELSE d.updated_at > g.published_at END AS dirty
            """,
            course_id=course_id,
        ).single()
        data = row.data() if row else {}
        data["published"] = bool(data.get("version"))
        return data


def touch_draft(course_id: int) -> None:
    """标记教师草稿已变化。"""
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            "MERGE (d:DraftGraph {course_id: $course_id}) SET d.updated_at=datetime()",
            course_id=course_id,
        ).consume()


def save_graph_layout(course_id: int, layout_positions: dict | None = None,
                      layout_mode: str | None = None) -> dict:
    """仅保存教师草稿节点坐标，不发布学生图谱。

    2026-09-16 新增 layout_mode：把教师保存时所处的布局形态一并记到草稿上，
    发布时无需前端再次回传即可沿用。
    """
    rows = []
    for node_id, position in (layout_positions or {}).items():
        if not isinstance(position, dict):
            continue
        try:
            x, y = float(position.get("x")), float(position.get("y"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            rows.append({"node_id": str(node_id), "x": x, "y": y})

    if not rows:
        return {"saved_count": 0}

    driver = _get_driver()
    with driver.session() as session:
        record = session.run(
            """
            UNWIND $rows AS row
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: row.node_id})
            SET n.layout_x = row.x, n.layout_y = row.y
            RETURN count(n) AS saved_count
            """,
            course_id=course_id,
            rows=rows,
        ).single()
        if layout_mode:
            session.run(
                "MERGE (d:DraftGraph {course_id: $course_id}) SET d.layout_mode = $layout_mode",
                course_id=course_id, layout_mode=layout_mode,
            ).consume()
    touch_draft(course_id)
    invalidate_node_cache(course_id)
    return {"saved_count": int(record["saved_count"] if record else 0),
            "layout_mode": layout_mode or ""}


def publish_graph(course_id: int, layout_positions: dict | None = None,
                  layout_mode: str | None = None) -> dict:
    """使用当前教师草稿原子替换学生端发布快照。

    整个发布过程在一个 Neo4j 写事务内完成：
      写入临时版本（PendingKnowledgeNode）→ 校验节点/关系数量 → 删除旧正式版 →
      临时版本切换为正式版 → 更新发布元数据；
    任一步失败整体回滚，旧正式版不受影响。

    2026-09-16 新增 layout_mode：记录发布时所采用的布局形态。
    学生端据此把「默认布局」设为与教师端一致 —— 否则会把 A 布局的坐标
    套用到 B 布局上，表现为布局切换无效、关系线错乱、形态与教师端不一致。
    """
    import uuid

    draft = get_full_graph(course_id)
    layout_positions = layout_positions or {}
    version = uuid.uuid4().hex[:12]
    expected_nodes = len(draft["nodes"])
    driver = _get_driver()

    def _publish(tx) -> int:
        # 1) 写入临时版本节点（PendingKnowledgeNode），不触碰正式版
        for node in draft["nodes"]:
            props = dict(node)
            props["node_id"] = props.pop("id")
            props["name"] = props.pop("label")
            position = layout_positions.get(props["node_id"])
            if isinstance(position, dict):
                try:
                    x, y = float(position.get("x")), float(position.get("y"))
                    if math.isfinite(x) and math.isfinite(y):
                        props["layout_x"], props["layout_y"] = x, y
                except (TypeError, ValueError):
                    pass
            tx.run(
                "CREATE (n:PendingKnowledgeNode) SET n=$props, n.course_id=$course_id",
                props=props, course_id=course_id,
            ).consume()

        # 2) 写入临时版本关系
        created_relations = 0
        for edge in draft["edges"]:
            rel_type = REL_TYPE_MAP.get(edge.get("relation", ""))
            if not rel_type:
                continue
            result = tx.run(
                f"""
                MATCH (a:PendingKnowledgeNode {{course_id: $course_id, node_id: $source}})
                MATCH (b:PendingKnowledgeNode {{course_id: $course_id, node_id: $target}})
                MERGE (a)-[r:{rel_type}]->(b)
                SET r.evidence=$evidence, r.confidence=$confidence,
                    r.evidence_verified=$evidence_verified,
                    r.review_status=$review_status,
                    r.validation_sources=$validation_sources,
                    r.consensus_score=$consensus_score,
                    r.schema_score=$schema_score,
                    r.rag_consistency=$rag_consistency,
                    r.graph_consistency=$graph_consistency
                """,
                course_id=course_id, source=edge["source"], target=edge["target"],
                evidence=edge.get("evidence", ""),
                confidence=float(edge.get("confidence") or 0),
                evidence_verified=bool(edge.get("evidence_verified", False)),
                review_status=edge.get("review_status", "unverified"),
                validation_sources=edge.get("validation_sources", []),
                consensus_score=float(edge.get("consensus_score") or 0),
                schema_score=float(edge.get("schema_score") or 0),
                rag_consistency=float(edge.get("rag_consistency") or 0),
                graph_consistency=float(edge.get("graph_consistency") or 0),
            )
            created_relations += result.consume().counters.relationships_created

        # 3) 校验临时版本节点数必须与草稿一致，防止部分写入造成残缺快照
        check = tx.run(
            "MATCH (n:PendingKnowledgeNode {course_id: $course_id}) RETURN count(n) AS cnt",
            course_id=course_id,
        ).single()
        if check is None or check["cnt"] != expected_nodes:
            raise RuntimeError(
                f"发布校验失败：临时版本节点数 {check['cnt'] if check else 0} != 草稿节点数 {expected_nodes}，已回滚"
            )

        # 4) 删除旧正式版（仅在此步才触碰正式版，失败可整体回滚）
        tx.run(
            "MATCH (n:PublishedKnowledgeNode {course_id: $course_id}) DETACH DELETE n",
            course_id=course_id,
        ).consume()
        tx.run(
            "MATCH (g:PublishedGraph {course_id: $course_id}) DELETE g",
            course_id=course_id,
        ).consume()

        # 5) 临时版本切换为正式版本
        tx.run(
            """
            MATCH (n:PendingKnowledgeNode {course_id: $course_id})
            REMOVE n:PendingKnowledgeNode
            SET n:PublishedKnowledgeNode
            """,
            course_id=course_id,
        ).consume()

        # 6) 更新发布元数据与草稿同步时间
        tx.run(
            """
            MERGE (g:PublishedGraph {course_id: $course_id})
            SET g.version=$version, g.published_at=datetime(),
                g.node_count=$node_count, g.relation_count=$relation_count,
                g.layout_mode=$layout_mode
            MERGE (d:DraftGraph {course_id: $course_id})
            SET d.updated_at=g.published_at, d.layout_mode=$layout_mode
            """,
            course_id=course_id, version=version,
            node_count=expected_nodes, relation_count=created_relations,
            layout_mode=layout_mode or "",
        ).consume()
        return created_relations

    with driver.session() as session:
        created_relations = session.execute_write(_publish)
    return {
        "version": version, "published": True, "dirty": False,
        "node_count": expected_nodes, "relation_count": created_relations,
        "layout_mode": layout_mode or "",
    }


def get_node_names(course_id: int, node_ids) -> dict:
    """批量取 node_id → 知识点名称。

    学生画像（学习记录）里必须给学生看得懂的名称，不能只给内部 node_id：
    实测模型拿到纯 ID 后会输出「****（未掌握）」并声明"只能看到内部标识"。
    """
    ids = [str(n) for n in (node_ids or []) if n]
    if not ids:
        return {}
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """MATCH (n:KnowledgeNode {course_id: $course_id})
               WHERE n.node_id IN $node_ids
               RETURN n.node_id AS node_id, n.name AS name""",
            course_id=course_id, node_ids=ids,
        )
        return {r["node_id"]: (r["name"] or "") for r in result if r["node_id"]}


def get_graph_stats(course_id: int) -> dict:
    """获取图谱统计数据"""
    driver = _get_driver()
    with driver.session() as session:
        # 节点数量
        node_count_result = session.run(
            "MATCH (n:KnowledgeNode {course_id: $course_id}) RETURN count(n) AS cnt",
            course_id=course_id
        )
        node_count = node_count_result.single()["cnt"]

        # 关系数量
        rel_count_result = session.run(
            """MATCH (a:KnowledgeNode {course_id: $course_id})
                      -[r]->(:KnowledgeNode {course_id: $course_id})
               RETURN count(r) AS cnt""",
            course_id=course_id
        )
        rel_count = rel_count_result.single()["cnt"]

        # 节点类型分布
        type_result = session.run(
            """MATCH (n:KnowledgeNode {course_id: $course_id})
               RETURN n.type AS type, count(n) AS count
               ORDER BY count DESC""",
            course_id=course_id
        )
        type_dist = [record.data() for record in type_result]

        # 关系类型分布
        rel_type_result = session.run(
            """MATCH (a:KnowledgeNode {course_id: $course_id})
                      -[r]->(:KnowledgeNode {course_id: $course_id})
               RETURN type(r) AS type, count(r) AS count
               ORDER BY count DESC""",
            course_id=course_id
        )
        rel_type_dist = [record.data() for record in rel_type_result]

        # 孤立节点（无任何关系的节点）
        isolated_result = session.run(
            """MATCH (n:KnowledgeNode {course_id: $course_id})
               WHERE NOT (n)--()
               RETURN count(n) AS cnt""",
            course_id=course_id
        )
        isolated_count = isolated_result.single()["cnt"]

        # 度数最高的节点（Top 5 枢纽节点）
        hub_result = session.run(
            """MATCH (n:KnowledgeNode {course_id: $course_id})-[r]-()
               RETURN n.node_id AS id, n.name AS name, count(r) AS degree
               ORDER BY degree DESC LIMIT 5""",
            course_id=course_id
        )
        hubs = [record.data() for record in hub_result]

    return {
        "node_count": node_count,
        "relation_count": rel_count,
        "isolated_count": isolated_count,
        "type_distribution": type_dist,
        "relation_type_distribution": rel_type_dist,
        "hub_nodes": hubs,
        "graph_density": round(rel_count / max(node_count * (node_count - 1), 1), 4),
    }


def get_graph_text(course_id: int) -> str:
    """
    获取图谱关系文本描述（发给大模型工作流用）
    包含：所有关系 + 孤立节点列表
    输出示例：
    "知识点关系：
      TCP → 前置知识 → 可靠传输
      UDP → 相关 → TCP
     孤立知识点（暂无关系）：IP地址 子网划分"
    """
    driver = _get_driver()
    with driver.session() as session:
        # 获取关系文本
        rel_result = session.run(
            """
            MATCH (a:KnowledgeNode {course_id: $course_id})
                  -[r]->
                  (b:KnowledgeNode {course_id: $course_id})
            RETURN a.name AS source_name, type(r) AS relation, b.name AS target_name
            """,
            course_id=course_id
        )
        rel_rows = [record.data() for record in rel_result]

        # 获取孤立节点
        isolated_result = session.run(
            """MATCH (n:KnowledgeNode {course_id: $course_id})
               WHERE NOT (n)--()
               RETURN n.name AS name, n.type AS type""",
            course_id=course_id
        )
        isolated_rows = [record.data() for record in isolated_result]

    lines = ["## 知识点关系"]
    for r in rel_rows:
        rel_cn = REL_CN_MAP.get(r["relation"], r["relation"])
        lines.append(f"  {r['source_name']} → {rel_cn} → {r['target_name']}")

    if isolated_rows:
        lines.append("\n## 孤立知识点（暂无关系）")
        for n in isolated_rows:
            lines.append(f"  - {n['name']}（{n['type']}）")

    return "\n".join(lines)


# ============================================================
# RAG 轻量检索（无需向量库：基于关键词重叠召回）
# ============================================================

def _tokenize_zh(text: str) -> list:
    """
    中文友好分词：去掉标点/空格，仅保留字母数字与 CJK 汉字，
    长度 >1 时按字符 bigram 切分，作为重叠匹配的最小单元。
    """
    keep = []
    for ch in text:
        if ch.isalnum() or "\u4e00" <= ch <= "\u9fff":
            keep.append(ch)
    s = "".join(keep)
    if len(s) <= 1:
        return [s] if s else []
    return [s[i:i + 2] for i in range(len(s) - 1)]


def retrieve_relevant_nodes(course_id: int, question: str, top_k: int = 6) -> list:
    """
    基于关键词重叠的轻量 RAG 检索：
    从课程知识图谱中召回与问题最相关的知识点，作为大模型回答的
    权威上下文与引用来源（替代缺失的向量数据库）。

    Returns:
        [{"id","name","type","description"}, ...] 按相关度降序
    """
    nodes = get_all_nodes(course_id)
    if not nodes:
        return []

    q_tokens = set(_tokenize_zh(question))
    q_lower = question.lower()

    scored = []
    for n in nodes:
        name = n.get("name", "")
        desc = n.get("description", "") or ""
        text = f"{name} {desc}"

        score = 0
        # 节点名完整出现在问题中 → 强相关信号
        if name and name.lower() in q_lower:
            score += 20
        # bigram 重叠（问题与知识点文本共享的二元组越多越相关）
        n_tokens = set(_tokenize_zh(text))
        score += len(q_tokens & n_tokens) * 2

        if score > 0:
            scored.append((score, n))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [n for _, n in scored[:top_k]]


# ============================================================
# 学生标记操作（双写：Neo4j + MySQL study_progress）
# ============================================================

def _upsert_mark_in_mysql(user_id: int, course_id: int, node_id: str,
                          status=None, exam_scope=None):
    """同步写入 MySQL study_progress 表（双写策略）"""
    from mysql_client import get_connection
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT status, exam_scope
                   FROM study_progress
                   WHERE user_id = %s AND course_id = %s AND node_id = %s""",
                (user_id, course_id, node_id)
            )
            row = cur.fetchone()
            s = status if status is not None else (row["status"] if row else "unfamiliar")
            e = exam_scope if exam_scope is not None else (row["exam_scope"] if row else 0)
            cur.execute(
                """INSERT INTO study_progress
                     (user_id, course_id, node_id, status, exam_scope)
                   VALUES (%s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE status = %s, exam_scope = %s""",
                (user_id, course_id, node_id, s, int(e), s, int(e))
            )
            conn.commit()
    finally:
        conn.close()


def mark_mastery(user_id: int, course_id: int,
                 node_id: str, status: str) -> bool:
    """同步掌握状态到 Neo4j 查询缓存；MySQL 由业务路由统一写入。"""
    driver = _get_driver()
    with driver.session() as session:
        # 1. Neo4j: 创建/更新 (User)-[:MASTERY]->(KnowledgeNode) 关系
        session.run(
            """
            MERGE (u:User {user_id: $user_id})
            WITH u
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            MERGE (u)-[r:MASTERY]->(n)
            SET r.status = $status
            """,
            user_id=user_id, course_id=course_id, node_id=node_id, status=status
        )
    
    return True


def mark_exam_scope(user_id: int, course_id: int,
                     node_id: str, included: bool) -> bool:
    """同步个人备考重点到 Neo4j 查询缓存；MySQL 由业务路由统一写入。"""
    driver = _get_driver()
    with driver.session() as session:
        # 1. Neo4j: 创建/更新 (User)-[:EXAM_SCOPE]->(KnowledgeNode) 关系
        session.run(
            """
            MERGE (u:User {user_id: $user_id})
            WITH u
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            MERGE (u)-[r:EXAM_SCOPE]->(n)
            SET r.included = $included
            """,
            user_id=user_id, course_id=course_id, node_id=node_id,
            included=included
        )

    return True


def set_node_exam_scope(course_id: int, node_id: str, exam_scope: bool) -> bool:
    invalidate_node_cache(course_id)
    """教师设置知识点的考试范围（节点级属性，所有学生可见）。

    与 mark_exam_scope（学生个人标记）不同，这是节点本身的属性，
    在 publish_graph 时会随节点一起复制到 PublishedKnowledgeNode。
    """
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            "MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id}) "
            "SET n.exam_scope = $exam_scope",
            course_id=course_id, node_id=node_id, exam_scope=exam_scope
        ).consume()
    return True


def mark_node(user_id: int, course_id: int,
              node_id: str, status: str = None, included: bool = None) -> bool:
    """
    【合并版】一次会话完成 mastery + exam 标记，减少 Neo4j 往返次数。
    仅传入需要更新的字段即可。
    """
    driver = _get_driver()
    with driver.session() as session:
        if status is not None:
            session.run(
                """
                MERGE (u:User {user_id: $user_id})
                WITH u
                MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
                MERGE (u)-[r:MASTERY]->(n)
                SET r.status = $status
                """,
                user_id=user_id, course_id=course_id, node_id=node_id, status=status
            )
        if included is not None:
            session.run(
                """
                MERGE (u:User {user_id: $user_id})
                WITH u
                MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
                MERGE (u)-[r:EXAM_SCOPE]->(n)
                SET r.included = $included
                """,
                user_id=user_id, course_id=course_id, node_id=node_id,
                included=included
            )
    
    # MySQL 双写
    _upsert_mark_in_mysql(user_id, course_id, node_id,
                          status=status, exam_scope=included)
    return True


def get_user_marking(user_id: int, course_id: int) -> str:
    """
    获取用户标记文本（发给大模型工作流用）
    输出示例："TCP：已掌握，考"
    """
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (u:User {user_id: $user_id})
            MATCH (n:KnowledgeNode {course_id: $course_id})
            OPTIONAL MATCH (u)-[m:MASTERY]->(n)
            OPTIONAL MATCH (u)-[e:EXAM_SCOPE]->(n)
            RETURN n.name AS name,
                   COALESCE(m.status, 'unfamiliar') AS status,
                   COALESCE(e.included, false) AS included
            """,
            user_id=user_id, course_id=course_id
        )
        rows = [record.data() for record in result]

    if not rows:
        return ""

    status_cn = {"mastered": "已掌握", "learning": "学习中", "unfamiliar": "未掌握"}
    lines = []
    for r in rows:
        status = status_cn.get(r["status"], r["status"])
        exam = "考" if r["included"] else "不考"
        lines.append(f"{r['name']}：{status}，{exam}")
    return "\n".join(lines)


# ============================================================
# 章节绑定与教学标记（V2 新增）
# ============================================================

def bind_node_to_chapter(node_id: str, course_id: int, chapter_id: int):
    invalidate_node_cache(course_id)
    """将知识点绑定到章节（BELONGS_TO 关系）"""
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            SET n.chapter_id = $chapter_id
            """,
            course_id=course_id, node_id=node_id, chapter_id=chapter_id
        )


def mark_taught(teacher_id: int, node_id: str, course_id: int):
    invalidate_node_cache(course_id)
    """教师上课标记（TAUGHT 关系）"""
    driver = _get_driver()
    with driver.session() as session:
        session.run(
            """
            MERGE (t:User {user_id: $teacher_id})
            WITH t
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            MERGE (t)-[r:TAUGHT]->(n)
            SET r.taught_at = timestamp()
            """,
            teacher_id=teacher_id, course_id=course_id, node_id=node_id
        )


def get_chapter_graph(course_id: int, chapter_id: int) -> dict:
    """按章节筛选图谱节点（前端章节高亮用）"""
    driver = _get_driver()
    with driver.session() as session:
        nodes_result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id})
            WHERE n.chapter_id = $chapter_id
            RETURN n.node_id AS id, n.name AS label, n.type AS type,
                   n.description AS description, n.chapter_id AS chapter_id
            ORDER BY n.name
            """,
            course_id=course_id, chapter_id=chapter_id
        )
        nodes = [record.data() for record in nodes_result]

        edges_result = session.run(
            """
            MATCH (a:KnowledgeNode {course_id: $course_id})
                  -[r]->
                  (b:KnowledgeNode {course_id: $course_id})
            WHERE a.chapter_id = $chapter_id OR b.chapter_id = $chapter_id
            RETURN a.node_id AS source, b.node_id AS target, type(r) AS relation
            """,
            course_id=course_id, chapter_id=chapter_id
        )
        edges = [record.data() for record in edges_result]

    return {"nodes": nodes, "edges": edges}


def update_relation(course_id: int, old_source: str, old_target: str,
                    old_rel_type: str, new_source: str, new_target: str,
                    new_rel_type: str = None) -> bool:
    """修改关系 source/target/type（原子操作：删旧+创新）"""
    old_rel_type = REL_TYPE_MAP.get(old_rel_type)
    new_rel_type = REL_TYPE_MAP.get(new_rel_type or old_rel_type)
    if not old_rel_type or not new_rel_type:
        raise ValueError("不支持的关系类型")
    driver = _get_driver()
    with driver.session() as session:
        # 删除旧关系
        session.run(
            f"""
            MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $old_source}})
                  -[r:{old_rel_type}]->
                  (b:KnowledgeNode {{course_id: $course_id, node_id: $old_target}})
            DELETE r
            """,
            course_id=course_id, old_source=old_source, old_target=old_target
        )
        # 创建新关系
        session.run(
            f"""
            MATCH (a:KnowledgeNode {{course_id: $course_id, node_id: $new_source}})
            MATCH (b:KnowledgeNode {{course_id: $course_id, node_id: $new_target}})
            MERGE (a)-[r:{new_rel_type}]->(b)
            """,
            course_id=course_id, new_source=new_source, new_target=new_target
        )
    return True


def get_node_detail(course_id: int, node_id: str) -> dict:
    """获取知识点详情（悬浮框用，含关联关系）"""
    driver = _get_driver()
    with driver.session() as session:
        result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
            WITH n, properties(n) AS p
            RETURN n.node_id AS id, n.name AS name, n.type AS type,
                   COALESCE(p['description'], '') AS description,
                   CASE WHEN trim(COALESCE(p['definition'], '')) = ''
                        THEN COALESCE(p['description'], '')
                        ELSE p['definition'] END AS definition,
                   COALESCE(p['examples'], []) AS examples,
                   COALESCE(p['resources'], []) AS resources,
                   COALESCE(p['source_text'], '') AS source_text,
                   COALESCE(p['source_document'], '') AS source_document,
                   COALESCE(n.chapter_id, '') AS chapter_id
            """,
            course_id=course_id, node_id=node_id
        )
        node = result.single()
        if not node:
            return None
        detail = node.data()

        # 获取关联关系
        rels_result = session.run(
            """
            MATCH (n:KnowledgeNode {course_id: $course_id, node_id: $node_id})
                  -[r]-
                  (m:KnowledgeNode)
            RETURN type(r) AS relation, m.node_id AS related_id, m.name AS related_name
            """,
            course_id=course_id, node_id=node_id
        )
        detail["relations"] = [r.data() for r in rels_result]
        return detail


def get_student_node_detail(course_id: int, node_id: str) -> dict:
    """从学生正在浏览的发布快照读取详情，避免详情意外穿透到教师草稿。"""
    published = get_published_graph(course_id)
    if not published:
        return {"id": node_id, "name": "", "description": "教师尚未发布图谱。",
                "definition": "", "examples": [], "resources": [],
                "relations": [], "unpublished": True}

    node = next((item for item in published["nodes"] if item["id"] == node_id), None)
    if not node:
        return {}

    names = {item["id"]: item.get("label", "") for item in published["nodes"]}
    relations = []
    for edge in published["edges"]:
        if edge["source"] == node_id:
            related_id = edge["target"]
        elif edge["target"] == node_id:
            related_id = edge["source"]
        else:
            continue
        relations.append({
            "relation": edge["relation"],
            "related_id": related_id,
            "related_name": names.get(related_id, related_id),
        })

    detail = dict(node)
    detail["name"] = detail.pop("label", "")
    detail["definition"] = detail.get("definition") or detail.get("description", "")
    detail["relations"] = relations
    return detail


def get_graph_with_progress(user_id: int, course_id: int) -> dict:
    """
    获取带学生标记的图谱数据（学生端图谱染色用）
    染色规则与前端一致。

    学生端只读教师已发布的图谱快照（PublishedKnowledgeNode）；
    未发布时返回空图谱与 published=False，前端据此提示「教师尚未发布图谱」，
    禁止回退读取草稿泄露未发布内容。
    """
    published = get_published_graph(course_id)
    if not published:
        return {
            "nodes": [],
            "edges": [],
            "publication": {
                "published": False, "version": None, "published_at": None,
            },
            "message": "教师尚未发布图谱，请联系任课教师。",
        }
    graph_data = {
        "nodes": published["nodes"],
        "edges": published["edges"],
        "publication": published.get("publication", {}),
    }

    markings = {}
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT node_id, status FROM study_progress
                       WHERE user_id=%s AND course_id=%s""",
                    (user_id, course_id),
                )
                markings = {row["node_id"]: row["status"] for row in cur.fetchall()}
        finally:
            conn.close()
    except Exception:
        markings = {}

    # mastery comes from MySQL; exam scope comes from the teacher-owned node.
    COLOR_MAP = {
        ("mastered",   True):  "#22C55E",
        ("mastered",   False): "#86EFAC",
        ("proficient", True):  "#34D399",
        ("proficient", False): "#A7F3D0",
        ("basic",      True):  "#84CC16",
        ("basic",      False): "#D9F99D",
        ("aware",      True):  "#FACC15",
        ("aware",      False): "#FEF08A",
        ("learning",   True):  "#EAB308",
        ("learning",   False): "#FDE68A",
        ("unfamiliar", True):  "#EF4444",
        ("unfamiliar", False): "#9CA3AF",
    }

    for node in graph_data["nodes"]:
        nid = node["id"]
        mastery = markings.get(nid)             # None = 未标记
        exam = node.get("exam_scope", True)     # 从节点属性读取（教师设置）
        if mastery is None:
            # 未标记：浅灰，但 exam 仍反映教师设置（便于筛选）
            node["color"] = "#D1D5DB"
            node["mastery"] = None
            node["exam"] = bool(exam)
        else:
            key = (mastery, bool(exam))
            node["color"] = COLOR_MAP.get(key, "#D1D5DB")
            node["mastery"] = mastery
            node["exam"] = bool(exam)

    return graph_data
