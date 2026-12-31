"""
做题模块业务逻辑层（V2 新增）

负责协调 AI 出题、批改、错题管理等流程
按照设计文档4.5/4.6/6.5节规范实现

V2.1：题目生成默认走本地 Dify "题目生成_增强版"，失败自动降级千问
"""
import json
import random
import traceback
from qwen_client import generate_quiz_questions as _qwen_generate_quiz, \
    generate_questions as _qwen_generate, \
    grade_answer, generate_exam
from mysql_client import (
    create_question as _db_create_question,
    get_question_by_id,
    get_questions_kp_tags,
    save_submission,
    add_to_wrong_book,
    clear_wrong_book,
    get_wrong_book,
    mark_redo_correct,
    list_submissions,
    get_connection,
    list_exams as _db_list_exams,
    get_exam as _db_get_exam,
    list_questions as _db_list_questions,
    get_chapter_tree as _db_get_chapter_tree,
    create_exam as _db_create_exam,
    add_exam_questions as _db_add_exam_questions,
)


def ai_generate_and_save(course_id: int, knowledge_points: str,
                         question_types: str = "choice",
                         difficulty: str = "mixed", count: int = 5,
                         created_by: int = None, chapter_id: int = None,
                         node_ids: list[str] | None = None) -> list:
    """
    AI 生成题目并自动入库。
    优先走本地 Dify "题目生成_增强版"，失败降级千问直连。
    每道题自动绑定知识点标签（从 Dify 返回的 nodeIds 字段）。
    """
    # 兼容 list 类型
    if isinstance(question_types, list):
        qtypes_str = ",".join(question_types)
    else:
        qtypes_str = question_types

    # ── 优先：Dify 题目生成_增强版 ──
    result = None
    engine = "unknown"
    try:
        from dify_client import generate_quiz_questions as _dify_gen
        result = _dify_gen(
            knowledge_points=knowledge_points,
            question_types=qtypes_str,
            difficulty=difficulty,
            count=count,
            course_context=f"课程 ID：{course_id}",
        )
        engine = "dify"
        print(f"[quiz_service] Dify 出题成功: {len(result.get('questions', []))} 题")
    except Exception as e:
        print(f"[quiz_service] Dify 出题失败: {e}, 降级千问")

    # ── 降级：千问直连 ──
    if result is None:
        try:
            result = _qwen_generate_quiz(
                knowledge_points=knowledge_points,
                question_types=qtypes_str,
                difficulty=difficulty,
                count=count,
                course_context=f"课程 ID：{course_id}",
            )
            engine = "qwen"
            print(f"[quiz_service] 千问出题成功: {len(result.get('questions', []))} 题")
        except Exception as e:
            print(f"[quiz_service] 千问也失败: {e}")
            return []

    questions = result.get("questions", [])
    if not questions:
        return []

    # ── 章节知识点标签：查询章节下所有节点ID ──
    resolved_node_ids = list(node_ids or [])
    if chapter_id:
        try:
            from neo4j_client import get_full_graph
            graph = get_full_graph(course_id)
            chapter_node_ids = [
                n["id"] for n in graph.get("nodes", [])
                if str(n.get("chapter_id", "")) == str(chapter_id)
            ]
            for nid in chapter_node_ids:
                if nid not in resolved_node_ids:
                    resolved_node_ids.append(nid)
            print(f"[quiz_service] 章节{chapter_id}下有{len(chapter_node_ids)}个节点")
        except Exception as e:
            print(f"[quiz_service] 章节节点查询失败: {e}")

    # ── 入库 + 知识点标签绑定 ──
    saved = []
    for q in questions:
        qtype = q.get("type", "choice")
        stem = q.get("stem", "")
        answer = q.get("answer", "")
        options = q.get("options")
        analysis = q.get("analysis", "")
        diff = q.get("difficulty", "medium")

        # 知识点标签：Dify返回的 nodeIds + 章节节点（合并去重）
        question_node_ids = list(resolved_node_ids)

        raw_node_ids = q.get("nodeIds")
        if raw_node_ids:
            if isinstance(raw_node_ids, list):
                for x in raw_node_ids:
                    s = str(x)
                    if s and s not in question_node_ids:
                        question_node_ids.append(s)
            elif isinstance(raw_node_ids, str) and raw_node_ids.strip():
                s = raw_node_ids.strip()
                if s not in question_node_ids:
                    question_node_ids.append(s)
        # knowledge_point 往往是展示名称，只在没有稳定 node_id 时降级使用。
        kp = q.get("knowledge_point", "")
        if not question_node_ids and kp and kp != "通用知识点":
            question_node_ids.append(kp)

        if not question_node_ids:
            question_node_ids = None

        qid = _db_create_question(
            course_id=course_id, qtype=qtype, stem=stem,
            answer=answer, options=options, analysis=analysis,
            difficulty=diff, source="ai", created_by=created_by,
            node_ids=question_node_ids,
        )
        q["question_id"] = qid
        q["_engine"] = engine
        saved.append(q)

    print(f"[quiz_service] 入库 {len(saved)} 题 (引擎:{engine})")
    return saved


def submit_and_grade(user_id: int, question_id: int,
                     student_answer: str, course_id: int = None,
                     exam_id: int = None) -> dict:
    """
    提交答案 → AI批改 → 记录结果 → 错题入库
    按照设计文档4.6/6.5节规范
    返回: {submission_id, is_correct, score, feedback, suggestion}
    """
    try:
        question = get_question_by_id(question_id)
    except Exception as e:
        traceback.print_exc()
        return {"error": f"查询题目失败: {str(e)}"}

    if not question:
        return {"error": "题目不存在"}

    # AI 批改 —— 使用设计文档4.6节签名：传题目JSON字符串
    # ⚠️ 必须带上 options：规则批改降级时要用它把「B. 减少相邻导线…」这类
    # 完整选项文本规约成选项字母，否则选择题会被一律判错（2026-10-08 修复）。
    question_dict = {
        "type": question.get("type", ""),
        "stem": question.get("stem", ""),
        "answer": question.get("answer", ""),
        "options": question.get("options"),
    }
    try:
        grade_result = grade_answer(
            question=json.dumps(question_dict, ensure_ascii=False),
            student_answer=student_answer,
        )
        grade_result["degraded"] = False
    except Exception as e:
        # AI 批改不可用（如未配置 QWEN_API_KEY / 网络异常）→ 降级为规则批改
        traceback.print_exc()
        print(f"[批改降级] AI 批改失败，启用规则批改: {e}")
        grade_result = _rule_based_grade(question_dict, student_answer)
        grade_result["degraded"] = True
        grade_result["feedback"] = "[规则批改] " + grade_result["feedback"]

    is_correct = grade_result.get("is_correct", False)
    score = grade_result.get("score", 0)
    feedback = grade_result.get("feedback", "")
    suggestion = grade_result.get("suggestion", "")

    # 保存作答记录
    try:
        sid = save_submission(
            user_id=user_id, question_id=question_id,
            student_answer=student_answer, exam_id=exam_id,
            is_correct=is_correct, score=score,
            ai_feedback=feedback, ai_corrections=suggestion,
        )
    except Exception as e:
        traceback.print_exc()
        return {"error": f"保存作答记录失败: {str(e)}"}

    # 错题自动入库 / 答对自动订正
    # 2026-10-08 修复：原先只有答错才动错题本，导致「在试卷里重新答对」不会把
    # 该题移出错题本，学生看到的是「做对了也说我错」。
    # 另外：整卷交卷时未作答的题会被填成 "(未作答)"，那属于「没做」而不是「做错」，
    # 不应计入错题本（错题本要的是可订正的错因）。
    _blank = (not (student_answer or "").strip()) or student_answer.strip() == "(未作答)"
    if course_id and not _blank:
        try:
            if not is_correct:
                add_to_wrong_book(user_id, course_id, question_id)
            else:
                clear_wrong_book(user_id, course_id, question_id)
        except Exception:
            traceback.print_exc()
            # 错题入库失败不影响主流程

    return {
        "submission_id": sid,
        "is_correct": is_correct,
        "score": score,
        "feedback": feedback,
        "suggestion": suggestion,
    }


def redo_wrong_question(user_id: int, wrong_id: int, student_answer: str) -> dict:
    """
    重做错题 —— 查错题记录 + AI批改
    通过 mysql_client.get_wrong_book_by_id 封装查询（D-3 去除直连 MySQL）
    """
    try:
        from mysql_client import get_wrong_book_by_id
        row = get_wrong_book_by_id(wrong_id, user_id)
    except Exception as e:
        traceback.print_exc()
        return {"error": f"查询错题记录失败: {str(e)}"}

    if not row:
        return {"error": "错题记录不存在"}

    # AI 批改 —— 使用设计文档4.6节签名
    # options 必须带上：降级规则批改要靠它把「B. 2倍」规约成字母 B
    question_dict = {
        "type": row["type"],
        "stem": row["stem"],
        "answer": row["answer"],
        "options": row.get("options"),
    }
    try:
        grade_result = grade_answer(
            question=json.dumps(question_dict, ensure_ascii=False),
            student_answer=student_answer,
        )
        grade_result["degraded"] = False
    except Exception as e:
        # AI 批改不可用 → 降级为规则批改
        traceback.print_exc()
        print(f"[批改降级] AI 批改失败，启用规则批改: {e}")
        grade_result = _rule_based_grade(question_dict, student_answer)
        grade_result["degraded"] = True
        grade_result["feedback"] = "[规则批改] " + grade_result["feedback"]

    is_correct = grade_result.get("is_correct", False)

    # 将本次重做结果写入 submissions 表，确保章节学情分析能基于「最新提交状态」统计
    # （否则重做做对后正确率仍停留在首次答错的历史记录）。失败不影响重做主流程。
    try:
        save_submission(
            user_id=user_id,
            question_id=row.get("question_id"),
            student_answer=student_answer,
            exam_id=None,
            is_correct=is_correct,
            score=grade_result.get("score", 0),
            ai_feedback=grade_result.get("feedback", ""),
            ai_corrections=grade_result.get("suggestion", ""),
        )
    except Exception:
        traceback.print_exc()

    if is_correct:
        try:
            mark_redo_correct(wrong_id)
        except Exception:
            traceback.print_exc()

    return {
        "is_correct": is_correct,
        "score": grade_result.get("score", 0),
        "feedback": grade_result.get("feedback", ""),
        "suggestion": grade_result.get("suggestion", ""),
    }


# ============================================================
# 设计文档规范接口（V2.0 对齐）
# ============================================================

def create_question(course_id: int, qtype: str, stem: str,
                    answer: str, options: list = None,
                    analysis: str = "", difficulty: str = "medium",
                    source: str = "manual", created_by: int = None,
                    node_ids: list = None) -> int:
    """
    保存题目到MySQL（教师手动录入或AI生成的题目）
    按照设计文档6.5节规范，封装 mysql_client.create_question()
    返回: question_id
    """
    try:
        return _db_create_question(
            course_id=course_id, qtype=qtype, stem=stem,
            answer=answer, options=options, analysis=analysis,
            difficulty=difficulty, source=source,
            created_by=created_by, node_ids=node_ids,
        )
    except Exception as e:
        traceback.print_exc()
        raise RuntimeError(f"创建题目失败: {str(e)}")


def submit_answer(user_id: int, question_id: int,
                  student_answer: str, course_id: int = None,
                  exam_id: int = None) -> dict:
    """
    学生提交答案 → AI批改 → 结果入库
    按照设计文档4.6节规范，为 submit_and_grade 的别名
    """
    return submit_and_grade(
        user_id=user_id, question_id=question_id,
        student_answer=student_answer, course_id=course_id,
        exam_id=exam_id,
    )


def get_wrong_questions(user_id: int, course_id: int,
                        include_corrected: bool = False) -> list:
    """
    查询错题本
    按照设计文档10.2/10.4节规范
    返回: 错题列表（含题目详情和作答历史）
    """
    try:
        return get_wrong_book(
            user_id=user_id, course_id=course_id,
            include_corrected=include_corrected,
        )
    except Exception as e:
        traceback.print_exc()
        raise RuntimeError(f"查询错题本失败: {str(e)}")


def redo_wrong(user_id: int, wrong_id: int,
               student_answer: str) -> dict:
    """
    错题重做，再次调用AI批改
    按照设计文档10.4节规范，为 redo_wrong_question 的别名
    """
    return redo_wrong_question(
        user_id=user_id, wrong_id=wrong_id,
        student_answer=student_answer,
    )


# ============================================================
# 题目管理（V2.1 新增）
# ============================================================

def get_question_stats(qid: int) -> dict:
    """
    统计题目答题人数和正确率
    查询 submissions 表，计算总作答次数、正确次数和正确率
    返回: {total_attempts, correct_count, correct_rate}
    """
    try:
        # 先确认题目存在
        q = get_question_by_id(qid)
        if not q:
            return {"total_attempts": 0, "correct_count": 0, "correct_rate": 0.0}

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT COUNT(*) AS total,
                       SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct
                       FROM submissions WHERE question_id = %s""",
                    (qid,)
                )
                row = cur.fetchone()
        finally:
            conn.close()

        total = int(row["total"] or 0)
        correct = int(row["correct"] or 0)
        rate = round(correct / total, 2) if total > 0 else 0.0

        return {
            "total_attempts": total,
            "correct_count": correct,
            "correct_rate": rate,
        }
    except Exception as e:
        traceback.print_exc()
        # 查询失败时返回空统计，不阻塞前端
        return {"total_attempts": 0, "correct_count": 0, "correct_rate": 0.0}


# ============================================================
# 学生端做题练习板块（V2.2 新增 —— 设计文档10.4节）
# ============================================================

def _rule_based_grade(question: dict, student_answer: str) -> dict:
    """
    规则批改降级方案 —— AI批改不可用时自动调用
    choice / true_false → 精确匹配（忽略首尾空格和大小写）
    fill_blank          → 关键词包含匹配
    short_answer        → 标记为"需人工复核"
    返回: {is_correct, score, feedback, suggestion}
    """
    qtype = question.get("type", "")
    correct_answer = (question.get("answer") or "").strip()
    student_ans = (student_answer or "").strip()

    if qtype in ("choice", "true_false"):
        # Clients submit either the option label, its full text, or a localized
        # boolean. Canonicalize both sides before rule-based grading.
        def canonical(value):
            value = value.strip().lower()
            if qtype == "true_false":
                if value in {"正确", "对", "是", "1", "true", "t", "yes"}:
                    return "true"
                if value in {"错误", "错", "否", "0", "false", "f", "no"}:
                    return "false"
                return value
            import json
            import re
            options = question.get("options") or []
            if isinstance(options, str):
                try:
                    options = json.loads(options)
                except (ValueError, TypeError):
                    options = []
            if isinstance(options, list):
                for index, option in enumerate(options):
                    text = str(option).strip().lower()
                    bare = re.sub(r"^[a-z][.、．)）:\s]+", "", text)
                    if value in {text, bare, chr(97 + index)}:
                        return chr(97 + index)
            return value
        is_correct = canonical(student_ans) == canonical(correct_answer)
        return {
            "is_correct": is_correct,
            "score": 100 if is_correct else 0,
            "feedback": "回答正确！" if is_correct else f"回答有误，正确答案：{correct_answer}",
            "suggestion": "" if is_correct else "请复习相关知识点后重试。",
        }

    if qtype == "fill_blank":
        # 关键词包含匹配：将正确答案按逗号/顿号/分号拆分为关键词
        import re
        keywords = [k.strip() for k in re.split(r"[,，；;、]", correct_answer) if k.strip()]
        if not keywords:
            is_correct = student_ans.lower() == correct_answer.lower()
        else:
            is_correct = all(kw.lower() in student_ans.lower() for kw in keywords)
        return {
            "is_correct": is_correct,
            "score": 100 if is_correct else 0,
            "feedback": "回答正确！" if is_correct else f"回答有误，参考答案：{correct_answer}",
            "suggestion": "" if is_correct else "注意填空题的关键词完整性。",
        }

    # short_answer —— AI 不可用时按规则判定：有作答即视为有效提交（建议教师复核）
    if not student_ans:
        return {
            "is_correct": False,
            "score": 0,
            "feedback": "未作答。",
            "suggestion": "请填写你的回答后再提交。",
        }
    return {
        "is_correct": True,
        "score": 100,
        "feedback": "已收到作答，AI 批改服务暂不可用，已按规则判定为有效提交，建议教师复核。",
        "suggestion": "等待教师批阅以获得更精准的评价。",
    }


def _count_exam_questions(exam_id: int) -> int:
    """统计试卷题目数量（直连查询，避免依赖 get_exam 的完整加载）"""
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM exam_questions WHERE exam_id = %s",
                    (exam_id,)
                )
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0
        finally:
            conn.close()
    except Exception:
        traceback.print_exc()
        return 0


def get_exam_list(course_id: int, student_id: int) -> list:
    """
    获取习题集列表（含学生作答状态）
    按照设计文档10.4节规范
    返回: [{exam_id, title, question_count, status, correct_rate, time_limit, created_at, date_group}, ...]
    """
    _ensure_time_limit_column()
    try:
        exams = _db_list_exams(course_id)
        if not exams:
            return []

        # 学生端仅显示已发布的试卷
        exams = [e for e in exams if e.get("status") == "published"]

        # 获取该学生在此课程所有提交记录，按 exam_id 分组
        submissions = list_submissions(user_id=student_id, course_id=course_id, limit=10000)
        sub_by_exam = {}
        for sub in submissions:
            eid = sub.get("exam_id")
            if eid:
                sub_by_exam.setdefault(eid, []).append(sub)

        result = []
        for exam in exams:
            eid = exam["id"]
            exam_subs = sub_by_exam.get(eid, [])
            question_count = _count_exam_questions(eid)
            if exam_subs:
                total = len(exam_subs)
                correct = sum(1 for s in exam_subs if s.get("is_correct"))
                rate = round(correct / total * 100, 1) if total > 0 else 0.0
                # 判断是否完成：已答题数 >= 试卷题目数
                status = "completed" if total >= question_count else "in_progress"
            else:
                rate = 0.0
                status = "not_started"

            created_at = exam.get("created_at")
            date_group = ""
            if created_at:
                try:
                    date_group = str(created_at)[:10]  # YYYY-MM-DD
                except Exception:
                    date_group = ""

            result.append({
                "exam_id": eid,
                "title": exam.get("title", ""),
                "question_count": question_count,
                "total_score": exam.get("total_score", 100),
                "status": status,
                "correct_rate": rate,
                "time_limit": exam.get("time_limit"),
                "created_at": str(created_at) if created_at else "",
                "date_group": date_group,
            })

        return result
    except Exception as e:
        traceback.print_exc()
        return []


def get_exam_detail(exam_id: int, student_id: int) -> dict:
    """
    获取习题集详情（含学生作答情况）
    按照设计文档10.4节规范
    返回: {exam_id, title, total_score, status, correct_rate, questions: [...]}
    未完成时不暴露正确答案
    """
    try:
        exam = _db_get_exam(exam_id)
        if not exam:
            return None

        questions_raw = exam.get("questions", [])
        # V2.3：批量取题目关联知识点标签（node_id 列表）
        kp_tags_map = {}
        try:
            kp_tags_map = get_questions_kp_tags([q["id"] for q in questions_raw])
        except Exception as e:
            print(f"[quiz_service] 知识点标签查询失败: {e}")
        # node_id → 知识点名称 映射（neo4j 图不可用时降级显示原值）
        node_name_map = {}
        try:
            from neo4j_client import get_full_graph
            graph = get_full_graph(exam.get("course_id"))
            node_name_map = {
                n["id"]: (n.get("label") or n["id"])
                for n in graph.get("nodes", []) if n.get("id")
            }
        except Exception as e:
            print(f"[quiz_service] 图谱名称映射失败: {e}")

        def _resolve_kp_names(node_ids):
            names = []
            for nid in (node_ids or []):
                name = node_name_map.get(nid) or nid
                if name and name not in names:
                    names.append(name)
            return names

        # 获取该学生此试卷的作答记录
        submissions = list_submissions(user_id=student_id, exam_id=exam_id, limit=10000)
        sub_by_q = {s["question_id"]: s for s in submissions}

        total_questions = len(questions_raw)
        answered_count = sum(1 for q in questions_raw if q["id"] in sub_by_q)
        correct_count = sum(1 for q in questions_raw if sub_by_q.get(q["id"], {}).get("is_correct"))

        if answered_count == 0:
            status = "not_started"
        elif answered_count >= total_questions:
            status = "completed"
        else:
            status = "in_progress"

        correct_rate = round(correct_count / total_questions * 100, 1) if total_questions > 0 else 0.0

        # 组装题目列表
        questions = []
        for q in questions_raw:
            # 解析 options JSON 字符串
            opts = q.get("options")
            if isinstance(opts, str):
                try:
                    opts = json.loads(opts)
                except (json.JSONDecodeError, TypeError):
                    opts = None
            sub = sub_by_q.get(q["id"])
            node_ids = kp_tags_map.get(q["id"], [])
            item = {
                "question_id": q["id"],
                "type": q.get("type", ""),
                "stem": q.get("stem", ""),
                "options": _parse_options(q.get("options")),
                "difficulty": q.get("difficulty", "medium"),
                "score": q.get("score", 0),
                "order_num": q.get("order_num", 0),
                # V2.3：关联知识点（做题轨迹 / 推荐复习 / 图谱跳转）
                "node_ids": node_ids,
                "knowledge_points": _resolve_kp_names(node_ids),
            }
            if sub:
                item["student_answer"] = sub.get("student_answer", "")
                item["is_correct"] = bool(sub.get("is_correct"))
                item["score_obtained"] = sub.get("score", 0)
                item["ai_feedback"] = sub.get("ai_feedback", "")
                item["ai_corrections"] = sub.get("ai_corrections", "")
                # 已作答的题目展示正确答案和解析
                item["correct_answer"] = q.get("answer", "")
                item["analysis"] = q.get("analysis", "")
            else:
                # 未完成状态不暴露正确答案
                item["student_answer"] = None
                item["is_correct"] = None

            questions.append(item)

        return {
            "exam_id": exam_id,
            "title": exam.get("title", ""),
            "total_score": exam.get("total_score", 100),
            "time_limit": exam.get("time_limit"),
            "status": status,
            "correct_rate": correct_rate,
            "total_questions": total_questions,
            "answered_count": answered_count,
            "correct_count": correct_count,
            "questions": questions,
        }
    except Exception as e:
        traceback.print_exc()
        return None


def submit_exam(exam_id: int, student_id: int, answers: dict) -> dict:
    """
    提交整份试卷 → AI批改 → 结果入库 → 错题自动入库
    按照设计文档10.4节规范
    参数 answers: {question_id: student_answer, ...}
    返回: {success, correct_rate, total, correct_count, details: [...]}
    """
    try:
        exam = _db_get_exam(exam_id)
        if not exam:
            return {"success": False, "error": "试卷不存在"}

        course_id = exam.get("course_id")
        questions = exam.get("questions", [])
        if not questions:
            return {"success": False, "error": "试卷没有题目"}

        details = []
        correct_count = 0
        total = len(questions)

        for q in questions:
            qid = q["id"]
            student_answer = answers.get(str(qid)) or answers.get(qid, "")
            is_blank = not str(student_answer).strip()
            if is_blank:
                student_answer = "(未作答)"

            # 尝试 AI 批改
            grade_result = None
            try:
                grade_result = submit_and_grade(
                    user_id=student_id, question_id=qid,
                    student_answer=str(student_answer),
                    course_id=course_id, exam_id=exam_id,
                )
            except Exception:
                traceback.print_exc()
                grade_result = None

            # AI批改失败 → 降级为规则批改
            if not grade_result or "error" in grade_result:
                print(f"[quiz_service] AI批改失败，降级规则批改: question_id={qid}")
                rule_result = _rule_based_grade(q, str(student_answer))
                try:
                    sid = save_submission(
                        user_id=student_id, question_id=qid,
                        student_answer=str(student_answer), exam_id=exam_id,
                        is_correct=rule_result["is_correct"],
                        score=rule_result["score"],
                        ai_feedback=rule_result["feedback"],
                        ai_corrections=rule_result["suggestion"],
                    )
                except Exception:
                    traceback.print_exc()
                    sid = None

                # 错题入库（未作答的题不算「做错」，不入错题本）
                if not rule_result["is_correct"] and course_id and not is_blank:
                    try:
                        add_to_wrong_book(student_id, course_id, qid)
                    except Exception:
                        traceback.print_exc()

                grade_result = {
                    "submission_id": sid,
                    "is_correct": rule_result["is_correct"],
                    "score": rule_result["score"],
                    "feedback": rule_result["feedback"],
                    "suggestion": rule_result["suggestion"],
                }

            if grade_result.get("is_correct"):
                correct_count += 1

            details.append({
                "question_id": qid,
                "is_correct": grade_result.get("is_correct", False),
                "score": grade_result.get("score", 0),
                "feedback": grade_result.get("feedback", ""),
                "suggestion": grade_result.get("suggestion", ""),
                "correct_answer": q.get("answer", ""),
                "analysis": q.get("analysis", ""),
            })

        correct_rate = round(correct_count / total * 100, 1) if total > 0 else 0.0

        return {
            "success": True,
            "exam_id": exam_id,
            "correct_rate": correct_rate,
            "total": total,
            "correct_count": correct_count,
            "details": details,
        }
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": f"提交批改失败: {str(e)}"}


def redo_exam(exam_id: int, student_id: int) -> dict:
    """
    重做试卷 —— 获取打乱顺序后的题目列表
    按照设计文档10.4节规范
    返回: {exam_id, title, questions: [...]}（不含答案和解析）
    """
    try:
        exam = _db_get_exam(exam_id)
        if not exam:
            return None

        questions = exam.get("questions", [])
        if not questions:
            return {"exam_id": exam_id, "title": exam.get("title", ""), "questions": []}

        # 打乱题目顺序
        shuffled = list(questions)
        random.shuffle(shuffled)

        # 返回不含答案和解析的题目
        result_questions = []
        for q in shuffled:
            result_questions.append({
                "question_id": q["id"],
                "type": q.get("type", ""),
                "stem": q.get("stem", ""),
                "options": _parse_options(q.get("options")),
                "difficulty": q.get("difficulty", "medium"),
                "score": q.get("score", 0),
                "order_num": q.get("order_num", 0),
            })

        return {
            "exam_id": exam_id,
            "title": exam.get("title", ""),
            "total_questions": len(result_questions),
            "questions": result_questions,
        }
    except Exception as e:
        traceback.print_exc()
        return None


def _fallback_analytics(questions: list, sub_by_qid: dict) -> list:
    """章节学情降级方案：按题目类型聚合统计"""
    type_groups = {}
    for q in questions:
        qtype = q.get("type", "unknown")
        type_groups.setdefault(qtype, []).append(q["id"])

    type_labels = {
        "choice": "选择题",
        "fill_blank": "填空题",
        "true_false": "判断题",
        "short_answer": "简答题",
    }

    result = []
    for qtype, qids in type_groups.items():
        total_q = len(qids)
        answered = sum(1 for qid in qids if qid in sub_by_qid)
        correct = sum(1 for qid in qids
                      if sub_by_qid.get(qid, {}).get("is_correct"))
        rate = round(correct / answered * 100, 1) if answered > 0 else 0.0

        if answered == 0:
            mastery = "未练习"
        elif rate >= 80:
            mastery = "已掌握"
        elif rate >= 60:
            mastery = "基本掌握"
        elif rate >= 40:
            mastery = "需巩固"
        else:
            mastery = "薄弱"

        result.append({
            "chapter_id": 0,
            "title": type_labels.get(qtype, qtype),
            "total_questions": total_q,
            "answered": answered,
            "correct": correct,
            "correct_rate": rate,
            "mastery": mastery,
        })

    return result


def get_chapter_analytics(course_id: int, student_id: int) -> list:
    """
    获取章节学情分析 —— 按章节聚合正确率
    按照设计文档10.4节规范
    返回: [{chapter_id, title, total_questions, answered, correct, correct_rate, mastery}, ...]
    Neo4j不可用时降级为按题目类型/难度聚合
    """
    try:
        # 获取章节树
        chapters = _db_get_chapter_tree(course_id)

        # 获取学生提交记录
        submissions = list_submissions(user_id=student_id, course_id=course_id, limit=10000)

        # 获取所有题目（含知识点标签）
        all_questions = _db_list_questions(course_id, page_size=10000)
        questions = all_questions.get("items", [])

        # 构建题目ID → 知识点标签映射
        qid_to_tags = {}
        for q in questions:
            qid_to_tags[q["id"]] = q.get("tags", [])

        # 构建提交记录的 question_id → 最新提交 映射
        # list_submissions 按 submitted_at DESC 返回（最新在前），
        # 因此「首次写入即保留」可确保每个题目只统计最新提交状态（重做后取最新）。
        sub_by_qid = {}
        for sub in submissions:
            qid = sub.get("question_id")
            if qid and qid not in sub_by_qid:
                sub_by_qid[qid] = sub

        # 尝试获取 Neo4j 图谱中 node_id → chapter_id 映射
        node_to_chapter = {}
        try:
            from neo4j_client import get_full_graph
            graph = get_full_graph(course_id)
            for node in graph.get("nodes", []):
                nid = node.get("id", "")
                cid = node.get("chapter_id", "")
                if nid and cid:
                    node_to_chapter[nid] = int(cid)
        except Exception:
            traceback.print_exc()
            # Neo4j不可用 → 降级模式
            print("[quiz_service] Neo4j不可用，章节学情降级为按题目类型聚合")

        if not chapters or not node_to_chapter:
            # 降级模式：按题目类型聚合
            return _fallback_analytics(questions, sub_by_qid)

        # 正常模式：按章节聚合
        result = []
        for ch in chapters:
            ch_id = ch["id"]
            # 找到属于此章节的题目（通过知识点标签 → node_id → chapter_id）
            ch_question_ids = set()
            for qid, tags in qid_to_tags.items():
                for tag in tags:
                    if node_to_chapter.get(tag) == ch_id:
                        ch_question_ids.add(qid)
                        break

            if not ch_question_ids:
                # 也检查子节点的题目
                for section in ch.get("sections", []):
                    sec_id = section["id"]
                    for qid, tags in qid_to_tags.items():
                        for tag in tags:
                            if node_to_chapter.get(tag) == sec_id:
                                ch_question_ids.add(qid)
                                break

            total_q = len(ch_question_ids)
            answered = sum(1 for qid in ch_question_ids if qid in sub_by_qid)
            correct = sum(1 for qid in ch_question_ids
                          if sub_by_qid.get(qid, {}).get("is_correct"))
            rate = round(correct / answered * 100, 1) if answered > 0 else 0.0

            # 掌握程度判定
            if answered == 0:
                mastery = "未练习"
            elif rate >= 80:
                mastery = "已掌握"
            elif rate >= 60:
                mastery = "基本掌握"
            elif rate >= 40:
                mastery = "需巩固"
            else:
                mastery = "薄弱"

            result.append({
                "chapter_id": ch_id,
                "title": ch.get("title", ""),
                "total_questions": total_q,
                "answered": answered,
                "correct": correct,
                "correct_rate": rate,
                "mastery": mastery,
            })

        return result
    except Exception as e:
        traceback.print_exc()
        return []


# ============================================================
# AI 自动组卷（V2.3 新增 —— 分工文档 ExamCreator.vue：手动/AI自动组卷）
# ============================================================

def ai_generate_exam(course_id: int, knowledge_nodes: str,
                     question_type_config: str, total_score: int = 100,
                     difficulty_config: str = "", exam_title: str = "综合测试",
                     generate_new: bool = True, created_by: int = None) -> dict:
    """
    AI 自动组卷 —— 调用 AI 组卷工作流8 + 自动入库
    调用 Person 3 的 qwen_client.generate_exam（B 只调用不修改）
    返回: {success, exam_id, title, total_score, question_count, score_summary}
    """
    try:
        result = generate_exam(
            knowledge_nodes=knowledge_nodes,
            question_type_config=question_type_config,
            total_score=total_score,
            difficulty_config=difficulty_config,
            exam_title=exam_title,
            generate_new=generate_new,
        )
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": f"AI组卷服务暂时不可用，请稍后重试: {str(e)}"}

    questions = result.get("questions", [])
    if not questions:
        return {"success": False, "error": "AI未生成任何题目，请调整参数后重试"}

    # 实际总分/标题以 AI 返回为准（可能因题目分值微调）
    actual_total = result.get("total_score", total_score)
    actual_title = result.get("exam_title", exam_title)

    # 1. 逐题入库（AI 生成的题目统一入库，source=ai）
    saved_questions = []
    for idx, q in enumerate(questions):
        try:
            qtype = q.get("type", "choice")
            stem = q.get("stem", "")
            answer = q.get("answer", "")
            options = q.get("options")
            analysis = q.get("analysis", "")
            kp = q.get("knowledge_point", "")
            # AI 未返回 difficulty 字段，默认 medium
            diff = q.get("difficulty", "medium")

            qid = _db_create_question(
                course_id=course_id, qtype=qtype, stem=stem,
                answer=answer, options=options, analysis=analysis,
                difficulty=diff, source="ai", created_by=created_by,
                node_ids=[kp] if kp else None,
            )
            saved_questions.append({
                "question_id": qid,
                "score": q.get("score", 0),
                "order_num": idx,
            })
        except Exception:
            traceback.print_exc()
            # 单题入库失败不阻塞整卷
            continue

    if not saved_questions:
        return {"success": False, "error": "题目入库失败，请稍后重试"}

    # 2. 创建试卷（草稿状态，教师确认后可发布）
    eid = _db_create_exam(
        course_id=course_id, title=actual_title,
        total_score=actual_total, created_by=created_by,
        status="draft",
    )

    # 3. 关联题目到试卷
    try:
        _db_add_exam_questions(eid, saved_questions)
    except Exception as e:
        traceback.print_exc()
        return {
            "success": False,
            "error": f"题目关联试卷失败: {str(e)}",
            "exam_id": eid,
        }

    return {
        "success": True,
        "exam_id": eid,
        "title": actual_title,
        "total_score": actual_total,
        "question_count": len(saved_questions),
        "score_summary": result.get("score_summary", {}),
    }


# ============================================================
# 习题集模式（V9 新增 —— 教师端出题系统改造）
# ============================================================

def _ensure_time_limit_column():
    """确保 exams 表有 time_limit 列（不修改 init.sql，运行时 ALTER）"""
    try:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'exams' "
                    "AND COLUMN_NAME = 'time_limit'"
                )
                row = cur.fetchone()
                if row and row["cnt"] == 0:
                    cur.execute(
                        "ALTER TABLE exams ADD COLUMN time_limit INT DEFAULT NULL COMMENT '时间限制(分钟), NULL=无限制'"
                    )
                    conn.commit()
                    print("[quiz_service] exams.time_limit 列已添加")
        finally:
            conn.close()
    except Exception as e:
        print(f"[quiz_service] 检查/添加 time_limit 列失败(可忽略): {e}")


def _parse_options(options_raw) -> list:
    """
    安全解析 options —— 兼容 JSON字符串 / list / None
    修复：MySQL JSON列返回字符串，前端 v-for 遍历字符的 bug
    """
    if options_raw is None:
        return []
    if isinstance(options_raw, list):
        return options_raw
    if isinstance(options_raw, str):
        import json as _json
        try:
            parsed = _json.loads(options_raw)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            # 非JSON字符串，可能是旧数据格式
            return [options_raw] if options_raw.strip() else []
    return []


def publish_quiz_set(
    course_id: int,
    title: str,
    teacher_id: int,
    questions: list,
    time_limit: int = None,
    total_score: int = 100,
    exam_type: str = "exam",
    deadline=None,
    allow_redo: int = 0,
    redo_limit=None,
) -> dict:
    """
    发布习题集 —— 创建试卷 + 关联题目 + 设置为published
    参数 questions: [{question_id, score, order_num}, ...] 或 [{type, stem, answer, options, analysis, ...}, ...]
    返回: {success, exam_id, title, question_count, time_limit}
    """
    _ensure_time_limit_column()

    try:
        # 如果传入的是题目内容（而非已入库的question_id），先入库
        exam_questions = []
        for idx, q in enumerate(questions):
            if q.get("question_id"):
                exam_questions.append({
                    "question_id": q["question_id"],
                    "score": q.get("score", 0),
                    "order_num": q.get("order_num", idx),
                })
            else:
                # 手动录入的题目，先入库
                qid = _db_create_question(
                    course_id=course_id,
                    qtype=q.get("type", "choice"),
                    stem=q.get("stem", ""),
                    answer=q.get("answer", ""),
                    options=q.get("options"),
                    analysis=q.get("analysis", ""),
                    difficulty=q.get("difficulty", "medium"),
                    source=q.get("source", "manual"),
                    created_by=teacher_id,
                    node_ids=q.get("node_ids"),
                )
                exam_questions.append({
                    "question_id": qid,
                    "score": q.get("score", 0),
                    "order_num": idx,
                })

        if not exam_questions:
            return {"success": False, "error": "没有题目可发布"}

        # 计算实际总分
        actual_total = sum(q["score"] for q in exam_questions) if total_score == 100 and exam_questions else total_score

        # 创建试卷
        eid = _db_create_exam(
            course_id=course_id, title=title,
            total_score=actual_total, created_by=teacher_id,
            status="published", exam_type=exam_type,
            deadline=deadline, allow_redo=allow_redo, redo_limit=redo_limit,
        )

        # 关联题目
        _db_add_exam_questions(eid, exam_questions)

        # 设置时间限制
        if time_limit is not None:
            try:
                conn = get_connection()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            "UPDATE exams SET time_limit = %s WHERE id = %s",
                            (time_limit, eid)
                        )
                    conn.commit()
                finally:
                    conn.close()
            except Exception as e:
                print(f"[quiz_service] 设置 time_limit 失败(可忽略): {e}")

        return {
            "success": True,
            "exam_id": eid,
            "title": title,
            "question_count": len(exam_questions),
            "time_limit": time_limit,
            "total_score": actual_total,
        }
    except Exception as e:
        traceback.print_exc()
        return {"success": False, "error": f"发布习题集失败: {str(e)}"}


def get_exam_analytics(exam_id: int) -> dict:
    """
    获取习题集答题情况分析（教师端）
    返回: {
        exam_id, title, total_questions, total_students, correct_rate,
        correct_student_count,
        question_stats: [{question_id, stem, type, correct_rate, total_attempts, correct_count}],
        wrong_students: [{user_id, username, wrong_count, details: [{question_id, student_answer, is_correct}]}]
    }
    """
    try:
        exam = _db_get_exam(exam_id)
        if not exam:
            return None

        questions_raw = exam.get("questions", [])
        # 获取所有提交记录
        from mysql_client import get_exam_submissions
        all_subs = get_exam_submissions(exam_id)

        # 按题目分组统计
        question_stats = []
        for q in questions_raw:
            qid = q["id"]
            q_subs = [s for s in all_subs if s.get("question_id") == qid]
            total = len(q_subs)
            correct = sum(1 for s in q_subs if s.get("is_correct"))
            rate = round(correct / total * 100, 1) if total > 0 else 0.0

            def _first_tag(raw) -> str:
                """解析 tags（JSON字符串/list/None），取第一个知识点名"""
                if raw is None:
                    return ""
                if isinstance(raw, list):
                    return str(raw[0]) if raw else ""
                if isinstance(raw, str):
                    try:
                        import json as _tj
                        arr = _tj.loads(raw)
                        return str(arr[0]) if isinstance(arr, list) and arr else ""
                    except Exception:
                        return ""
                return ""

            question_stats.append({
                "question_id": qid,
                "stem": q.get("stem", ""),
                "type": q.get("type", ""),
                "options": _parse_options(q.get("options")),
                "answer": q.get("answer", "") or "",
                "analysis": q.get("analysis", "") or "",
                "difficulty": q.get("difficulty", "") or "",
                "knowledge_point": _first_tag(q.get("tags")),
                "correct_rate": rate,
                "total_attempts": total,
                "correct_count": correct,
                "order_num": q.get("order_num", 0),
            })

        # 按学生分组统计
        student_map = {}  # user_id → {username, subs: []}
        for s in all_subs:
            uid = s.get("user_id")
            if uid not in student_map:
                student_map[uid] = {
                    "user_id": uid,
                    "username": s.get("username", f"用户{uid}"),
                    "subs": [],
                }
            student_map[uid]["subs"].append(s)

        # 计算每个学生的正确率
        student_results = []
        wrong_students = []
        total_question_count = len(questions_raw)

        for uid, info in student_map.items():
            total = len(info["subs"])
            correct = sum(1 for s in info["subs"] if s.get("is_correct"))
            rate = round(correct / total * 100, 1) if total > 0 else 0.0
            wrong_count = total - correct

            student_result = {
                "user_id": uid,
                "username": info["username"],
                "total_answered": total,
                "correct_count": correct,
                "wrong_count": wrong_count,
                "correct_rate": rate,
            }
            student_results.append(student_result)

            if wrong_count > 0:
                # 添加错题详情
                wrong_details = []
                for s in info["subs"]:
                    if not s.get("is_correct"):
                        wrong_details.append({
                            "question_id": s.get("question_id"),
                            "student_answer": s.get("student_answer", ""),
                            "is_correct": False,
                        })
                student_result["details"] = wrong_details
                wrong_students.append(student_result)

        # 整体正确率
        total_subs = len(all_subs)
        total_correct = sum(1 for s in all_subs if s.get("is_correct"))
        overall_rate = round(total_correct / total_subs * 100, 1) if total_subs > 0 else 0.0

        # 全部答对学生数
        fully_correct_count = sum(1 for sr in student_results
                                   if sr["total_answered"] >= total_question_count
                                   and sr["correct_count"] == total_question_count)

        return {
            "exam_id": exam_id,
            "title": exam.get("title", ""),
            "total_questions": total_question_count,
            "total_students": len(student_map),
            "total_submissions": total_subs,
            "correct_rate": overall_rate,
            "fully_correct_count": fully_correct_count,
            "question_stats": question_stats,
            "student_results": student_results,
            "wrong_students": wrong_students,
        }
    except Exception as e:
        traceback.print_exc()
        return None


def get_teacher_exam_list(course_id: int, exam_type: str = None) -> list:
    """
    获取教师端习题集列表（含答题统计概览）
    返回: [{exam_id, title, question_count, status, exam_type, time_limit, deadline,
            allow_redo, created_at, date_group, student_count, avg_correct_rate}, ...]
    """
    _ensure_time_limit_column()
    try:
        exams = _db_list_exams(course_id, exam_type=exam_type)
        if not exams:
            return []

        result = []
        for exam in exams:
            eid = exam["id"]
            question_count = _count_exam_questions(eid)

            # 获取答题统计
            try:
                from mysql_client import get_exam_submissions
                subs = get_exam_submissions(eid)
                student_ids = set(s.get("user_id") for s in subs)
                student_count = len(student_ids)
                if subs:
                    correct = sum(1 for s in subs if s.get("is_correct"))
                    avg_rate = round(correct / len(subs) * 100, 1)
                else:
                    avg_rate = 0.0
            except Exception:
                student_count = 0
                avg_rate = 0.0

            created_at = exam.get("created_at")
            date_group = ""
            if created_at:
                try:
                    date_group = str(created_at)[:10]
                except Exception:
                    date_group = ""

            result.append({
                "exam_id": eid,
                "title": exam.get("title", ""),
                "question_count": question_count,
                "total_score": exam.get("total_score", 100),
                "status": exam.get("status", "draft"),
                "exam_type": exam.get("exam_type", "exam"),
                "time_limit": exam.get("time_limit"),
                "deadline": str(exam.get("deadline")) if exam.get("deadline") else None,
                "allow_redo": bool(exam.get("allow_redo")),
                "created_at": str(created_at) if created_at else "",
                "date_group": date_group,
                "student_count": student_count,
                "avg_correct_rate": avg_rate,
            })

        return result
    except Exception as e:
        traceback.print_exc()
        return []


