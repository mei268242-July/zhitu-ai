"""
教师端 —— 图谱生成与编辑接口
负责人：人员A（AI引擎+图谱核心）

- 文件上传 + 图谱自动生成（P0 核心链路）
- 图谱手动编辑（节点/关系 CRUD）
"""
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from routes.common import require_owned_course, require_teacher
from mysql_client import (get_connection, save_document_record, get_document_records,
                           update_course_node_count, clear_course_document_records,
                           clear_course_chapters, bind_chapters_from_structure,
                           bind_chapter_from_document,
                           get_chapter_record)
from workflow_v4 import assess_quality, run_configured_extraction_workflow
from neo4j_client import (create_knowledge_nodes, create_relations, replace_course_graph, get_full_graph,
                           get_graph_stats, update_node, bind_node_to_chapter,
                           update_relation, touch_draft,
                           save_graph_layout, publish_graph, get_graph_publication_status,
                           set_node_exam_scope,
                           delete_node as neo4j_delete_node, delete_relation,
                           clear_course_draft, get_all_nodes)
from config import MAX_FILE_SIZE, UPLOAD_DIR
from services.graph_validation import (
    break_prerequisite_cycles,
    filter_new_relations_without_cycles,
    relation_type,
    would_create_prerequisite_cycle,
)
from services.relation_validation import hierarchy_depth
from services.relation_repair_service import audit_and_repair_course_relations
from services.document_parser import SUPPORTED_EXTENSIONS, parse_document
import os
import time
import uuid
import json
import asyncio


def _validate_chapter_binding(course_id: int, chapter_id: int | None) -> None:
    if chapter_id is None:
        return
    chapter = get_chapter_record(chapter_id)
    if not chapter or int(chapter["course_id"]) != course_id:
        raise HTTPException(status_code=400, detail="目标章节不属于当前课程")

UPLOAD_JOBS: dict[str, dict] = {}


def _set_upload_job(job_id: str, progress: int, stage: str, message: str, **extra):
    if not job_id:
        return
    job = {
        "job_id": job_id,
        "progress": progress,
        "stage": stage,
        "message": message,
        "updated_at": time.time(),
        **extra,
    }
    UPLOAD_JOBS[job_id] = job
    _persist_upload_job(job)


def _persist_upload_job(job: dict):
    """将上传任务状态持久化到 MySQL，进程重启后前端轮询可恢复进度。

    写库失败不影响上传主流程（仅打印告警）。
    """
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            serializable = {k: v for k, v in job.items()
                            if k not in ("job_id", "progress", "stage", "message", "updated_at")}
            payload = json.dumps(serializable, ensure_ascii=False, default=str)
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO upload_jobs (job_id, progress, stage, message, extra, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON DUPLICATE KEY UPDATE
                         progress = VALUES(progress), stage = VALUES(stage),
                         message = VALUES(message), extra = VALUES(extra),
                         updated_at = VALUES(updated_at)""",
                    (job["job_id"], job["progress"], job["stage"], job["message"],
                     payload, job["updated_at"]),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        print(f"[upload_jobs] 持久化失败（不影响主流程）: {exc}")


def _restore_upload_job(job_id: str) -> dict | None:
    """从 MySQL 恢复任务状态，返回 None 表示无记录。"""
    try:
        from mysql_client import get_connection
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT job_id, progress, stage, message, extra, updated_at "
                    "FROM upload_jobs WHERE job_id = %s",
                    (job_id,),
                )
                row = cur.fetchone()
            if not row:
                return None
            job = {"job_id": row["job_id"], "progress": row["progress"],
                   "stage": row["stage"], "message": row["message"],
                   "updated_at": row["updated_at"]}
            extra = json.loads(row["extra"] or "{}")
            return {**job, **extra}
        finally:
            conn.close()
    except Exception:
        return None


def _read_stored_document(file_path: str, file_ext: str) -> str:
    """读取已上传资料，供教师手动重新生成图谱复用。"""
    if not os.path.isfile(file_path):
        raise FileNotFoundError(file_path)
    return parse_document(file_path, file_ext)["text"]

router = APIRouter(
    prefix="/api/teacher",
    tags=["教师端-图谱"],
    dependencies=[Depends(require_owned_course)],
)


# ================================================================
# 文件上传 + 图谱自动生成（P0 核心接口）
# ================================================================

@router.post("/upload")
async def upload_course_file(
    file: UploadFile = File(...),
    course_id: int = Form(...),
    teacher_id: int = Form(...),
    job_id: str = Form(""),
    chapter_id: int = Form(None),
    current_user: dict = Depends(require_teacher),
):
    """
    【P0 核心接口】教师上传课程文件 → 全文解析 → 后端大模型+RAG抽取 → 写入 Neo4j

    完整流程（6 步，每步记录耗时）：

    Step 1: 接收文件，保存到 UPLOAD_DIR
    Step 2: 根据文件类型解析文本（pdfplumber / python-docx）
    Step 3: 后端直连大模型并结合本地知识库RAG抽取知识点 JSON
    Step 4: JSON 清洗容错
    Step 5: 写入 Neo4j（节点 + 关系）
    Step 6: 记录到 MySQL（文档记录表）

    Returns:
        图谱数据（节点数、关系数、生成时间）
    """
    timeline = {}
    t0 = time.time()
    teacher_id = current_user["user_id"]
    _validate_chapter_binding(course_id, chapter_id)
    _set_upload_job(job_id, 5, "upload", "文件已接收，正在校验并保存")

    # --- Step 1: 保存文件 ---
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    file_ext = os.path.splitext(file.filename or "")[1].lower()
    if file_ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="支持 PDF、DOCX、PPTX、XLSX、文本、网页、电子书及常见图片文件",
        )

    # 文件容器仅做安全上限；解析后的正文不截断，完整参与分块和结构识别。
    max_upload_bytes = MAX_FILE_SIZE
    save_path = os.path.join(UPLOAD_DIR, f"{course_id}_{int(time.time())}{file_ext}")

    content = await file.read(max_upload_bytes + 1)
    if len(content) > max_upload_bytes:
        raise HTTPException(status_code=413, detail=f"文件不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB")
    with open(save_path, "wb") as f:
        f.write(content)
    timeline["file_saved"] = f"{time.time() - t0:.1f}s"
    _set_upload_job(job_id, 20, "saved", "文件保存完成，正在解析全文", timeline=timeline)

    # --- Step 2: 解析文本 ---
    t1 = time.time()

    try:
        parsed_document = await asyncio.to_thread(parse_document, save_path, file_ext)
        text = parsed_document["text"]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    timeline["text_parsed"] = f"{time.time() - t1:.1f}s (共 {len(text)} 字符)"
    timeline["document_parser"] = parsed_document["parser"]
    timeline["parser_warnings"] = parsed_document["warnings"]
    _set_upload_job(
        job_id, 35, "parsed",
        f"全文解析完成，共 {len(text)} 字符，正在进行分块知识抽取",
        timeline=timeline,
    )

    # --- Step 3: 获取课程名 ---
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
    finally:
        conn.close()
    course_name = course["name"] if course else "未命名课程"

    # --- Step 4: 完整文档分块抽取 + 跨文档融合 ---
    t2 = time.time()
    _set_upload_job(job_id, 45, "extracting", "AI正在分块抽取实体、关系与原文溯源", timeline=timeline)
    try:
        from config import EXTRACT_TOTAL_BUDGET
        remaining_budget = max(8.0, EXTRACT_TOTAL_BUDGET - (time.time() - t0))
        extract_result = await asyncio.to_thread(
            run_configured_extraction_workflow,
            text,
            course_name,
            course_id,
            0,  # 60秒指标下不再整章重跑；未完成分块使用确定性结构兜底
            remaining_budget,
        )
    except Exception as e:
        _set_upload_job(job_id, 100, "failed", "知识抽取失败", error=str(e)[:300])
        raise HTTPException(status_code=500, detail=f"知识抽取失败: {str(e)}")
    timeline["ai_extract"] = f"{time.time() - t2:.1f}s"

    # --- Step 5: 数据校验 ---
    nodes = extract_result.get("nodes", [])
    relations = extract_result.get("relations", [])
    for node in nodes:
        node["source_document"] = file.filename or ""
        if chapter_id is not None:
            node["chapter_id"] = chapter_id
    quality_report = extract_result.get("quality_report", {})
    workflow_stats = extract_result.get("workflow_stats", {})
    if not quality_report.get("pass", False):
        issues = "；".join(quality_report.get("issues") or ["结构质量未达到写库标准"])
        _set_upload_job(
            job_id, 100, "failed", "知识抽取质量未达标，原草稿未改动",
            error=issues[:500], quality_report=quality_report,
            workflow_stats=workflow_stats, needs_review=True,
        )
        raise HTTPException(status_code=422, detail=f"知识抽取质量未达标，未写入图谱：{issues}")
    # 第二道强校验：即使单份抽取结果本身无环，与课程已有草稿合并后仍可能成环。
    current_edges = get_full_graph(course_id).get("edges", [])
    relations, rejected_cycle_edges = filter_new_relations_without_cycles(current_edges, relations)
    if rejected_cycle_edges:
        quality_report.setdefault("warnings", []).append(
            f"写库前拦截 {len(rejected_cycle_edges)} 条会形成前置环的关系"
        )
        workflow_stats["rejected_prerequisite_cycle_edges"] = len(rejected_cycle_edges)
    _set_upload_job(
        job_id, 80, "fusing",
        f"抽取完成：{len(nodes)}个实体，正在跨文档去重融合",
        timeline=timeline, quality_report=quality_report,
    )

    # --- Step 6: 写入 Neo4j ---
    t3 = time.time()
    node_count = create_knowledge_nodes(course_id, nodes)
    rel_count = create_relations(course_id, relations)
    touch_draft(course_id)
    timeline["neo4j_write"] = f"{time.time() - t3:.1f}s"
    _set_upload_job(job_id, 92, "writing", "融合完成，正在写入图数据库", timeline=timeline)

    # --- Step 6.5: 从文档结构识别章节并绑定知识点（左侧目录用） ---
    try:
        if chapter_id is not None:
            for node in nodes:
                if node.get("id"):
                    bind_node_to_chapter(str(node["id"]), course_id, chapter_id)
            timeline["chapter_binding"] = {
                "target_chapter_id": chapter_id,
                "bound_count": len(nodes),
            }
        else:
            # 一份文档 = 一个章节：以文件名建立唯一的顶级章节，
            # 该文档的全部节点挂为它的分节点（左侧不再拆出多个章/节）。
            chapter_stats = bind_chapter_from_document(course_id, nodes, file.filename)
            timeline["chapter_binding"] = chapter_stats
    except Exception as exc:
        print(f"[章节识别] 绑定失败（不影响主流程）: {exc}")
        timeline["chapter_binding"] = {"error": str(exc)[:200]}

    # --- Step 6.6: 结构质量分（与图谱发布页同一算法口径，统一前端展示） ---
    structure_quality = _build_graph_quality_report(course_id)
    quality_report = {**quality_report, **structure_quality}

    # --- Step 7: 记录到 MySQL ---
    document_id = save_document_record(
        course_id, file.filename, file_ext, save_path,
        quality_report=quality_report,
        workflow_stats=workflow_stats,
    )
    update_course_node_count(course_id, node_count)

    total_time = time.time() - t0
    timeline["total"] = f"{total_time:.1f}s"

    _set_upload_job(
        job_id, 100, "completed", "图谱生成完成",
        timeline=timeline, quality_report=quality_report,
        needs_review=workflow_stats.get("needs_review", False),
    )

    return {
        "success": True,
        "course_id": course_id,
        "filename": file.filename,
        "document_id": document_id,
        "target_chapter_id": chapter_id,
        "node_count": node_count,
        "relation_count": rel_count,
        "total_time_seconds": round(total_time, 1),
        "timeline": timeline,
        "quality_report": quality_report,
        "workflow_stats": workflow_stats,
        "needs_review": workflow_stats.get("needs_review", False),
        "review_required": workflow_stats.get("review_required", False),
        "review_recommended": workflow_stats.get("review_recommended", False),
        "review_reasons": workflow_stats.get("review_reasons", []),
        "graph_data": get_full_graph(course_id)
    }


@router.get("/upload/status/{job_id}")
async def get_upload_status(job_id: str):
    """供前端轮询真实处理阶段；状态来自上传请求的实际执行节点。

    内存缺失时从 MySQL 恢复（进程重启场景），恢复后缓存回内存。
    """
    job = UPLOAD_JOBS.get(job_id)
    if not job:
        job = _restore_upload_job(job_id)
        if job:
            UPLOAD_JOBS[job_id] = job
    if not job:
        return {"job_id": job_id, "progress": 0, "stage": "waiting", "message": "等待服务器接收文件"}
    return job


# ================================================================
# 图谱编辑
# ================================================================

@router.get("/graph/{course_id}")
async def get_graph(course_id: int):
    """查看课程图谱（含节点描述）"""
    return get_full_graph(course_id)


@router.delete("/graph/{course_id}/clear")
async def clear_course_graph(course_id: int):
    """清空教师草稿及上传资料，使课程回到可重新上传状态；已发布快照不受影响。"""
    graph_result = clear_course_draft(course_id)
    file_paths = clear_course_document_records(course_id)
    deleted_chapters = clear_course_chapters(course_id)
    update_course_node_count(course_id, 0)

    upload_root = os.path.abspath(UPLOAD_DIR)
    deleted_files = 0
    for stored_path in file_paths:
        file_path = os.path.abspath(stored_path)
        try:
            if os.path.commonpath([file_path, upload_root]) == upload_root and os.path.isfile(file_path):
                os.remove(file_path)
                deleted_files += 1
        except (OSError, ValueError):
            # 数据与草稿已经清空时，不因单个遗留文件删除失败而让前端误判整个操作失败。
            continue
    return {
        "success": True,
        **graph_result,
        "deleted_documents": len(file_paths),
        "deleted_chapters": deleted_chapters,
        "deleted_files": deleted_files,
        "published_unchanged": True,
    }


@router.post("/graph/{course_id}/regenerate")
async def regenerate_course_graph(
    course_id: int,
    mode: str = Form("merge"),
    job_id: str = Form(""),
):
    """基于课程已上传资料重新运行抽取，结果仅写入教师草稿。"""
    if mode not in {"merge", "replace"}:
        raise HTTPException(status_code=400, detail="更新方式仅支持 merge 或 replace")

    documents = get_document_records(course_id)
    available = [doc for doc in documents if os.path.isfile(doc.get("file_path") or "")]
    if not available:
        raise HTTPException(status_code=400, detail="没有可用于重新生成的课程资料，请先上传文件")

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM courses WHERE id = %s", (course_id,))
            course = cur.fetchone()
    finally:
        conn.close()
    course_name = course["name"] if course else "未命名课程"

    _set_upload_job(job_id, 5, "regenerate", f"准备重新分析 {len(available)} 份课程资料")
    nodes_by_id: dict[str, dict] = {}
    relations_by_key: dict[tuple, dict] = {}
    document_reports = []

    try:
        for index, document in enumerate(reversed(available), start=1):
            filename = document.get("filename") or os.path.basename(document["file_path"])
            progress = 8 + int((index - 1) / len(available) * 72)
            _set_upload_job(
                job_id, progress, "extracting",
                f"正在重新分析第 {index}/{len(available)} 份：{filename}",
            )
            text = await asyncio.to_thread(
                _read_stored_document, document["file_path"], document.get("file_type") or ""
            )
            if not text.strip():
                continue
            result = await asyncio.to_thread(
                run_configured_extraction_workflow, text, course_name, course_id, 1
            )
            document_reports.append({
                "document_id": document.get("id"),
                "filename": filename,
                "quality_report": result.get("quality_report", {}),
            })
            for node in result.get("nodes", []):
                node_id = node.get("id")
                if not node_id:
                    continue
                previous = nodes_by_id.get(node_id, {})
                sources = list(dict.fromkeys([
                    *(previous.get("source_documents") or []), filename,
                ]))
                merged = {**previous, **node}
                merged["source_document"] = filename
                merged["source_documents"] = sources
                nodes_by_id[node_id] = merged
            for relation in result.get("relations", []):
                key = (
                    relation.get("source"), relation.get("target"),
                    relation.get("relType") or relation.get("relation"),
                )
                if all(key):
                    relations_by_key[key] = relation
    except Exception as exc:
        _set_upload_job(job_id, 100, "failed", "AI 重新生成失败，原草稿未改动", error=str(exc)[:300])
        raise HTTPException(status_code=500, detail=f"AI 重新生成失败，原草稿未改动：{exc}")

    nodes = list(nodes_by_id.values())
    relations = list(relations_by_key.values())
    # 多份文档分别无环，不代表融合后的并集无环；融合完成后必须再次校验。
    relations, fused_cycle_edges = break_prerequisite_cycles(relations)
    if not nodes:
        _set_upload_job(job_id, 100, "failed", "未抽取到知识点，原草稿未改动")
        raise HTTPException(status_code=422, detail="未抽取到知识点，原草稿未改动")

    combined_quality = assess_quality(nodes, relations)
    if not combined_quality.get("pass", False):
        issues = "；".join(combined_quality.get("issues") or ["结构质量未达到写库标准"])
        _set_upload_job(job_id, 100, "failed", "重新抽取质量未达标，原草稿未改动", error=issues[:300])
        raise HTTPException(status_code=422, detail=f"重新抽取质量未达标，未更新草稿：{issues}")

    _set_upload_job(job_id, 85, "writing", "抽取完成，正在生成新的教师草稿")
    try:
        if mode == "replace":
            write_result = replace_course_graph(course_id, nodes, relations)
            node_count = write_result["node_count"]
            relation_count = write_result["relation_count"]
        else:
            current_edges = get_full_graph(course_id).get("edges", [])
            relations, merge_cycle_edges = filter_new_relations_without_cycles(current_edges, relations)
            fused_cycle_edges.extend(merge_cycle_edges)
            node_count = create_knowledge_nodes(course_id, nodes)
            relation_count = create_relations(course_id, relations)
            touch_draft(course_id)
    except Exception as exc:
        failure_message = (
            "草稿写入失败，原草稿已回滚"
            if mode == "replace"
            else "草稿合并未完整完成，请刷新后检查"
        )
        _set_upload_job(job_id, 100, "failed", failure_message, error=str(exc)[:300])
        raise HTTPException(status_code=500, detail=f"草稿写入失败：{exc}")
    try:
        update_course_node_count(course_id, node_count)
    except Exception as exc:
        print(f"[Graph regenerate] MySQL 节点数同步失败: {exc}")

    graph = get_full_graph(course_id)
    _set_upload_job(
        job_id, 100, "completed", "图谱草稿更新完成，请检查后再发布",
        node_count=len(graph.get("nodes", [])), relation_count=len(graph.get("edges", [])),
    )
    return {
        "success": True,
        "mode": mode,
        "documents_processed": len(document_reports),
        "node_count": len(graph.get("nodes", [])),
        "relation_count": len(graph.get("edges", [])),
        "document_reports": document_reports,
        "quality_report": combined_quality,
        "removed_prerequisite_cycle_edges": len(fused_cycle_edges),
        "published_unchanged": True,
        "graph_data": graph,
    }


@router.get("/graph/{course_id}/stats")
async def get_graph_statistics(course_id: int):
    """获取图谱统计信息（节点/关系数、类型分布、关系类型分布）"""
    return get_graph_stats(course_id)


@router.post("/graph/node")
async def add_node(
    course_id: int = Form(...),
    name: str = Form(...),
    node_type: str = Form("概念"),
    description: str = Form(""),
    definition: str = Form(""),
    examples_json: str = Form("[]"),
    resources_json: str = Form("[]"),
    chapter_id: int = Form(None),
):
    """手动添加知识点节点"""
    _validate_chapter_binding(course_id, chapter_id)
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="知识点名称不能为空")
    node_id = f"manual_{uuid.uuid4().hex[:8]}"
    create_knowledge_nodes(course_id, [{
        "id": node_id,
        "name": name,
        "type": node_type,
        "description": description,
        "definition": definition,
        "examples": json.loads(examples_json),
        "resources": json.loads(resources_json),
    }])
    if chapter_id is not None:
        bind_node_to_chapter(node_id, course_id, chapter_id)
    update_course_node_count(course_id, len(get_all_nodes(course_id)))
    touch_draft(course_id)
    return {"success": True, "node_id": node_id}


@router.put("/graph/node")
async def edit_node(
    course_id: int = Form(...),
    node_id: str = Form(...),
    name: str = Form(None),
    node_type: str = Form(None),
    description: str = Form(None),
    definition: str = Form(None),
    examples_json: str = Form(None),
    resources_json: str = Form(None),
    chapter_id: int = Form(None)  # V2 新增：绑定到章节
):
    """编辑知识点属性（V2：支持绑定章节）"""
    _validate_chapter_binding(course_id, chapter_id)
    properties = {}
    if name is not None:
        name = name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="知识点名称不能为空")
        properties["name"] = name
    if node_type is not None:
        properties["type"] = node_type
    if description is not None:
        properties["description"] = description
    if definition is not None:
        properties["definition"] = definition
    if examples_json is not None:
        properties["examples"] = json.loads(examples_json)
    if resources_json is not None:
        properties["resources"] = json.loads(resources_json)
    if chapter_id is not None:
        properties["chapter_id"] = chapter_id

    if not properties:
        raise HTTPException(status_code=400, detail="至少提供一项要更新的属性")

    update_node(course_id, node_id, properties)

    # 同步 Neo4j BELONGS_TO 关系
    if chapter_id is not None:
        bind_node_to_chapter(node_id, course_id, chapter_id)

    touch_draft(course_id)
    return {"success": True}


@router.delete("/graph/node/{course_id}/{node_id}")
async def delete_node(course_id: int, node_id: str):
    """删除知识点节点及其所有关联关系"""
    neo4j_delete_node(course_id, node_id)
    update_course_node_count(course_id, len(get_all_nodes(course_id)))
    touch_draft(course_id)
    return {"success": True}


def _assert_prerequisite_edit_is_acyclic(
    course_id: int,
    source_id: str,
    target_id: str,
    rel_type: str,
    exclude: tuple[str, str, str] | None = None,
):
    """Reject a teacher edit before it can corrupt the persisted draft."""
    if relation_type({"relation": rel_type}) != "PREREQUISITE":
        return
    edges = get_full_graph(course_id).get("edges", [])
    if exclude:
        old_source, old_target, old_type = exclude
        edges = [
            edge for edge in edges
            if not (
                str(edge.get("source")) == str(old_source)
                and str(edge.get("target")) == str(old_target)
                and relation_type(edge) == relation_type({"relation": old_type})
            )
        ]
    if would_create_prerequisite_cycle(edges, source_id, target_id):
        raise HTTPException(
            status_code=409,
            detail="该前置关系会形成循环依赖，已阻止保存；请调整方向或使用 AI 一键修复现有环。",
        )


@router.post("/graph/relation")
async def add_relation(
    course_id: int = Form(...),
    source_id: str = Form(...),
    target_id: str = Form(...),
    rel_type: str = Form(...)
):
    """手动添加关系"""
    _assert_prerequisite_edit_is_acyclic(course_id, source_id, target_id, rel_type)
    create_relations(course_id, [{
        "source": source_id,
        "target": target_id,
        "relType": rel_type
    }])
    touch_draft(course_id)
    return {"success": True, "quality": _build_graph_quality_report(course_id)}


@router.delete("/graph/relation/{course_id}")
async def delete_relation_endpoint(
    course_id: int,
    source_id: str = Form(...),
    target_id: str = Form(...),
    rel_type: str = Form(...)
):
    """删除关系"""
    delete_relation(course_id, source_id, target_id, rel_type)
    touch_draft(course_id)
    return {"success": True, "quality": _build_graph_quality_report(course_id)}


# ================================================================
# V2 新增：关系修改
# ================================================================

@router.put("/graph/relation/{course_id}")
async def edit_relation(
    course_id: int,
    old_source: str = Form(...),
    old_target: str = Form(...),
    old_rel_type: str = Form(...),
    new_source: str = Form(...),
    new_target: str = Form(...),
    new_rel_type: str = Form(None),
):
    """修改关系端点或类型（原子操作：删旧+创新）"""
    _assert_prerequisite_edit_is_acyclic(
        course_id, new_source, new_target, new_rel_type or old_rel_type,
        exclude=(old_source, old_target, old_rel_type),
    )
    update_relation(course_id, old_source, old_target,
                    old_rel_type, new_source, new_target, new_rel_type)
    touch_draft(course_id)
    return {"success": True, "quality": _build_graph_quality_report(course_id)}


# ================================================================
# 图谱发布管理（草稿 → 发布 → 学生可见）
# ================================================================

def _build_graph_quality_report(course_id: int) -> dict:
    """Build a deterministic pre-publish report for teachers and judges."""
    graph = get_full_graph(course_id)
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    node_ids = {str(node.get("id")) for node in nodes if node.get("id")}
    missing_names = sorted(
        str(node.get("id") or f"index:{index}")
        for index, node in enumerate(nodes)
        if not str(node.get("label") or node.get("name") or "").strip()
    )
    missing_descriptions = sorted(
        str(node.get("id") or f"index:{index}")
        for index, node in enumerate(nodes)
        if not str(node.get("description") or node.get("definition") or "").strip()
    )
    relation_types = sorted({str(edge.get("relation", "")).upper() for edge in edges if edge.get("relation")})
    cited = sum(
        1 for node in nodes
        if (
            node.get("source_verified") is True
            if "source_verified" in node
            else bool(node.get("source_text") or node.get("source_document"))
        )
    )
    reviewable_edges = [edge for edge in edges if edge.get("review_status") != "structural_inference"]
    verified_edges = sum(1 for edge in reviewable_edges if edge.get("evidence_verified") is True)
    curated_edges = sum(1 for edge in edges if edge.get("review_status") == "curated_verified")
    connected = {
        str(endpoint)
        for edge in edges
        for endpoint in (edge.get("source"), edge.get("target"))
        if endpoint is not None
    }
    isolated = sorted(node_ids - connected)
    adjacency = {node_id: set() for node_id in node_ids}
    for edge in edges:
        source, target = str(edge.get("source") or ""), str(edge.get("target") or "")
        if source in adjacency and target in adjacency:
            adjacency[source].add(target)
            adjacency[target].add(source)
    component_count, visited = 0, set()
    for node_id in node_ids:
        if node_id in visited:
            continue
        component_count += 1
        stack = [node_id]
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            stack.extend(adjacency[current] - visited)
    dangling_edges = [
        {
            "source": str(edge.get("source") or ""),
            "target": str(edge.get("target") or ""),
            "relation": str(edge.get("relation") or ""),
        }
        for edge in edges
        if str(edge.get("source") or "") not in node_ids
        or str(edge.get("target") or "") not in node_ids
    ]

    labels: dict[str, list[str]] = {}
    for node in nodes:
        normalized = "".join(str(node.get("label", "")).lower().split())
        if normalized:
            labels.setdefault(normalized, []).append(str(node.get("id")))
    duplicates = [ids for ids in labels.values() if len(ids) > 1]

    _, prerequisite_cycle_edges = break_prerequisite_cycles(edges)
    has_prerequisite_cycle = bool(prerequisite_cycle_edges)

    node_count = len(nodes)
    citation_rate = round(cited / max(node_count, 1), 4)
    isolated_rate = round(len(isolated) / max(node_count, 1), 4)
    edge_node_ratio = round(len(edges) / max(node_count, 1), 4)
    depth = hierarchy_depth(nodes, edges)
    relation_evidence_rate = round(
        verified_edges / len(reviewable_edges), 4
    ) if reviewable_edges else 1.0
    curated_relation_rate = round(curated_edges / len(edges), 4) if edges else 0.0
    blockers = []
    warnings = []
    if node_count < 20:
        blockers.append(f"节点数 {node_count} 不足 20")
    if len(relation_types) < 2 and edges:
        warnings.append(f"当前仅有 {len(relation_types)} 种关系类型，请结合原文复核；不为凑类型自动补边")
    if has_prerequisite_cycle:
        blockers.append("前置关系存在环，可能导致学习路径死锁")
    if missing_names:
        blockers.append(f"存在 {len(missing_names)} 个缺少名称的知识点")
    if missing_descriptions:
        blockers.append(f"存在 {len(missing_descriptions)} 个缺少说明的知识点")
    if dangling_edges:
        blockers.append(f"存在 {len(dangling_edges)} 条端点不存在的悬空关系")
    if node_count >= 20 and isolated_rate > 0.25:
        blockers.append(f"孤立知识点比例 {isolated_rate:.0%} 超过 25%")
    if node_count >= 20 and component_count > 4:
        warnings.append(
            f"图谱包含 {component_count} 个主题知识簇；若它们属于同一章节，建议教师补充层级归属后再发布"
        )
    if node_count >= 20 and depth < 2:
        blockers.append(f"图谱层级深度仅 {depth}，至少需要两级知识结构")
    if node_count >= 20 and edge_node_ratio < 0.6:
        blockers.append(f"关系密度仅 {edge_node_ratio:.2f}，低于 0.60")
    if edges and curated_relation_rate > 0.90:
        blockers.append(f"规则修复关系占比 {curated_relation_rate:.0%} 超过 90%，需重新抽取或人工复核")
    if citation_rate < 0.8:
        warnings.append(f"经原文核验的节点覆盖率仅 {citation_rate:.0%}，建议达到 80%")
    if relation_evidence_rate < 0.8:
        warnings.append(f"经原文核验的关系覆盖率仅 {relation_evidence_rate:.0%}，建议达到 80%")
    if component_count > 1:
        warnings.append(f"图谱存在 {component_count} 个断开的知识簇")
    if isolated:
        warnings.append(f"存在 {len(isolated)} 个孤立知识点")
    if duplicates:
        warnings.append(f"存在 {len(duplicates)} 组疑似重名知识点")

    score = 100
    score -= min(30, len(blockers) * 15)
    score -= min(15, round((1 - citation_rate) * 15))
    score -= min(20, round((1 - relation_evidence_rate) * 20))
    score -= min(20, max(0, component_count - 1) * 4)
    score -= min(10, len(isolated) * 2)
    return {
        "ready": not blockers,
        "score": max(0, score),
        "node_count": node_count,
        "edge_count": len(edges),
        "relation_types": relation_types,
        "citation_rate": citation_rate,
        "relation_evidence_rate": relation_evidence_rate,
        "curated_relation_rate": curated_relation_rate,
        "curated_relation_count": curated_edges,
        "component_count": component_count,
        "isolated_rate": isolated_rate,
        "hierarchy_depth": depth,
        "edge_node_ratio": edge_node_ratio,
        "isolated_node_count": len(isolated),
        "duplicate_groups": duplicates,
        "missing_name_nodes": missing_names,
        "missing_description_nodes": missing_descriptions,
        "dangling_edges": dangling_edges,
        "has_prerequisite_cycle": has_prerequisite_cycle,
        "prerequisite_cycle_edges": prerequisite_cycle_edges,
        "blockers": blockers,
        "warnings": warnings,
    }

@router.get("/graph/{course_id}/publish-status")
async def get_publish_status(course_id: int):
    """获取图谱发布状态（版本号、发布时间、草稿是否已修改）"""
    return {**get_graph_publication_status(course_id), "quality": _build_graph_quality_report(course_id)}


@router.get("/graph/{course_id}/quality")
async def get_graph_quality(course_id: int):
    """返回可用于答辩展示的发布前质量报告。"""
    return _build_graph_quality_report(course_id)


@router.post("/graph/{course_id}/repair-prerequisite-cycles")
async def repair_prerequisite_cycles(course_id: int):
    """智能移除每个前置环的最小回边集合，并立即复检教师草稿。"""
    graph = get_full_graph(course_id)
    _, cycle_edges = break_prerequisite_cycles(graph.get("edges", []))
    if not cycle_edges:
        return {
            "success": True,
            "removed_count": 0,
            "removed_edges": [],
            "quality": _build_graph_quality_report(course_id),
        }

    labels = {
        str(node.get("id")): str(node.get("label") or node.get("name") or node.get("id"))
        for node in graph.get("nodes", [])
    }
    removed_edges = []
    for edge in cycle_edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        delete_relation(course_id, source, target, "PREREQUISITE")
        removed_edges.append({
            "source": source,
            "target": target,
            "relation": "PREREQUISITE",
            "source_label": labels.get(source, source),
            "target_label": labels.get(target, target),
        })
    touch_draft(course_id)
    quality = _build_graph_quality_report(course_id)
    if quality["has_prerequisite_cycle"]:
        raise HTTPException(status_code=500, detail="自动修复后复检仍存在前置环，请刷新后重试")
    return {
        "success": True,
        "removed_count": len(removed_edges),
        "removed_edges": removed_edges,
        "quality": quality,
    }


@router.post("/graph/{course_id}/audit-repair-relations")
async def audit_repair_relations(course_id: int, apply: bool = Form(False)):
    """审计赛题核心关系；默认预演，apply=true 时仅更新教师草稿关系。"""
    try:
        report = audit_and_repair_course_relations(course_id, apply=apply)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"关系审计失败：{type(exc).__name__}: {exc}") from exc
    return {"success": True, **report}


@router.post("/graph/{course_id}/layout")
async def save_course_graph_layout(course_id: int, layout_json: str = Form("{}"),
                                   layout_mode: str = Form("")):
    """保存教师当前拖拽布局，不发布学生版本。

    layout_mode 记录保存时所处的布局形态，发布时沿用到学生端
    （学生端默认布局需要与教师端保持一致）。
    """
    try:
        layout_positions = json.loads(layout_json or "{}")
        if not isinstance(layout_positions, dict):
            raise ValueError("layout_json must be an object")
    except (TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="图谱排列坐标格式无效")

    result = save_graph_layout(course_id, layout_positions, layout_mode=layout_mode or None)
    if not result["saved_count"]:
        raise HTTPException(status_code=400, detail="没有可保存的有效节点坐标")
    return {"success": True, **result}


@router.post("/graph/{course_id}/publish")
async def publish_course_graph(course_id: int, layout_json: str = Form("{}"),
                               layout_mode: str = Form("")):
    """
    发布图谱：将当前教师草稿原子复制到学生可见的发布快照。
    发布后学生端将看到此版本，教师继续编辑不影响已发布版本。

    layout_mode：本次发布所采用的布局形态（galaxy-compact / clustered-v2 /
    clustered / tree / radial / radial-classic）。学生端据此把默认布局设为
    与教师端一致，避免把 A 布局的坐标套用到 B 布局上。

    质量门槛：
    - 节点数不少于 20（赛题要求每章不少于 20 个知识点）
    - 关系类型不少于 3 种（赛题要求至少三类关系）
    不满足时返回 422 并给出具体原因，禁止发布。
    """
    quality = _build_graph_quality_report(course_id)
    if not quality["ready"]:
        raise HTTPException(
            status_code=422,
            detail="图谱质量不满足发布要求：" + "；".join(quality["blockers"]),
        )

    try:
        layout_positions = json.loads(layout_json or "{}")
        if not isinstance(layout_positions, dict):
            raise ValueError("layout_json must be an object")
    except (TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="图谱排列坐标格式无效")

    result = publish_graph(course_id, layout_positions, layout_mode=layout_mode or None)
    return {"success": True, "quality": quality, **result}


# ================================================================
# 考试范围管理（教师设置，学生只读）
# ================================================================

@router.put("/graph/{course_id}/node/{node_id}/exam-scope")
async def set_node_exam_scope_endpoint(
    course_id: int,
    node_id: str,
    exam_scope: bool = Form(...),
    current_user: dict = Depends(require_teacher),
):
    """教师设置知识点的考试范围（节点级属性，所有学生可见）。

    与学生个人标记不同，这是节点本身的属性，
    发布后会随节点一起复制到 PublishedKnowledgeNode。
    """
    require_owned_course(course_id, current_user)
    set_node_exam_scope(course_id, node_id, exam_scope)
    touch_draft(course_id)
    return {"success": True, "node_id": node_id, "exam_scope": exam_scope}
