"""
会话服务（V14 增强）
负责人：Person 3（AI交互与智能分析）

核心改进：
- 每个会话自动提取核心主题作为「类别」，基于 AI 语义提取（优先）+ 知识图谱匹配（兜底）
- 一旦用户脱离当前会话 → 立即触发归类（finalize），确保类别不为空
- 点击会话可展开完整历史问答记录（多轮问答归入同一会话）
- 会话列表按类别分组展示，同类别会话聚拢

判定策略：
1. 续问识别：短问句 + 指代词 + 与前文高度相关 → 视为同一会话
2. AI 主题归类（有 Key 时）：取会话全部内容，让大模型输出 1-3 个关键词作为类别
3. 知识图谱匹配（无 Key 时）：从 Neo4j 知识点名称中匹配
4. 关闭会话时强制归类：若 category 仍为空，用首条问题截断作为类别
"""
import time
import json  # V28: 序列化/反序列化 references / related_questions 富元数据
from mysql_client import get_connection
from config import QWEN_API_KEY
from neo4j_client import get_all_nodes
from utils.text_clean import clean_db_text  # 2026-09-21: 回显/回灌前清洗残留 HTML

# ── 模块级缓存：课程知识点名称（避免每条消息都查 Neo4j）──
_node_cache: dict = {}          # course_id -> (timestamp, [names])
_NODE_CACHE_TTL = 300           # 5 分钟

# 续问 / 指代 标记（命中其一 + 问句长度短 → 视为延续当前会话）
_FOLLOW_UP_MARKERS = [
    "为什么", "怎么", "如何", "怎样", "那", "这个", "那个", "它", "他", "她",
    "继续", "还有", "如果", "是不是", "对吗", "什么意思", "解释", "举例",
    "区别", "对比", "vs", "VS", "具体来说", "也就是说", "换句话说", "那如果",
    "换句话说", "能再", "再讲", "详细说明", "展开", "举个例子", "比如",
]

# 主题相似度阈值（Jaccard，二元文法）。低于此值判定为「偏离」
_SIMILARITY_THRESHOLD = 0.18

# ================================================================
# V16: 类别归并映射 —— 将具体术语归入上层概念
# ================================================================
_CATEGORY_MERGE_MAP = {
    # 网络协议类
    "ARP": "网络协议", "RARP": "网络协议", "IP": "网络协议",
    "ICMP": "网络协议", "IGMP": "网络协议", "TCP": "网络协议",
    "UDP": "网络协议", "HTTP": "网络协议", "HTTPS": "网络协议",
    "FTP": "网络协议", "SMTP": "网络协议", "POP3": "网络协议",
    "IMAP": "网络协议", "DNS": "网络协议", "DHCP": "网络协议",
    "SNMP": "网络协议", "OSPF": "网络协议", "RIP": "网络协议",
    "BGP": "网络协议", "MAC": "网络协议", "NAT": "网络协议",
    "SSH": "网络协议", "TELNET": "网络协议", "TLS": "网络协议",
    "SSL": "网络协议", "STP": "网络协议", "VLAN": "网络协议",
    "TCP协议": "网络协议", "UDP协议": "网络协议", "IP协议": "网络协议",
    "ARP协议": "网络协议", "HTTP协议": "网络协议", "DNS协议": "网络协议",
    "三次握手": "网络协议", "四次挥手": "网络协议",
    "TCP/IP": "网络协议", "协议": "网络协议",
    # 子网/地址类
    "IP地址": "IP地址与子网划分", "子网掩码": "IP地址与子网划分",
    "CIDR": "IP地址与子网划分", "子网划分": "IP地址与子网划分",
    "网络地址": "IP地址与子网划分", "广播地址": "IP地址与子网划分",
    "主机地址": "IP地址与子网划分", "网段": "IP地址与子网划分",
    "子网": "IP地址与子网划分", "掩码": "IP地址与子网划分",
    "什么是IP地址": "IP地址与子网划分", "什么是子网掩码": "IP地址与子网划分",
    # 网络模型类
    "OSI": "网络参考模型", "七层模型": "网络参考模型",
    "TCP/IP模型": "网络参考模型",
    # 其他常见网络概念
    "端口": "网络端口", "套接字": "网络端口", "Socket": "网络端口",
    "什么是端口": "网络端口",
    # 数据库类
    "视图": "数据库对象", "什么是视图": "数据库对象",
    "存储过程": "数据库对象", "什么是存储过程": "数据库对象",
    "索引": "数据库对象", "事务": "数据库对象",
    "触发器": "数据库对象", "游标": "数据库对象",
    "数据库备份": "数据库管理", "数据库恢复": "数据库管理",
    "简述数据库备份与": "数据库管理", "备份与恢复": "数据库管理",
    # 子网/主机地址兜底（处理旧会话的丑陋截断）
    "已知子网掩码为2": "IP地址与子网划分",
    "一台主机的IP地": "IP地址与子网划分",
    "子网掩码为": "IP地址与子网划分",
    "主机地址为": "IP地址与子网划分",
    # 具体协议兜底
    "以太网": "网络协议", "CSMA/CD": "网络协议",
    "WLAN": "网络协议", "PPP": "网络协议", "HDLC": "网络协议",
}

def normalize_category(raw: str) -> str:
    """
    将原始类别关键词归并到上层概念，同时清理多余格式化字符。
    例如："ARP,IP,ICMP" → "网络协议"
    策略：
    1. 若所有关键词都映射到同一上层类别 → 直接用上层类别
    2. 若部分关键词能映射 → 保留映射后的 + 未映射的原词
    3. 清理分隔符和多余空白
    4. 对未匹配的单关键词，尝试剥离"什么是"等前缀后再匹配
    """
    if not raw:
        return raw

    import re
    parts = [p.strip() for p in raw.replace("，", ",").split(",") if p.strip()]
    if not parts:
        return raw

    mapped = set()
    unmapped = []
    for p in parts:
        if p in _CATEGORY_MERGE_MAP:
            mapped.add(_CATEGORY_MERGE_MAP[p])
        else:
            # 尝试剥离前缀后匹配：什么是X → X, X是什么 → X, 简述X → X
            stripped = re.sub(r"^(什么是|简述|请解释|怎么理解|如何理解|表示)", "", p)
            if stripped != p and stripped in _CATEGORY_MERGE_MAP:
                mapped.add(_CATEGORY_MERGE_MAP[stripped])
            else:
                unmapped.append(p)

    if not mapped:
        # 无映射 → 取第一个有效词
        return unmapped[0] if unmapped else raw

    # 如果有唯一上层类别 → 直接返回
    if len(mapped) == 1:
        return list(mapped)[0]

    # 多个上层类别 → 取第一个
    return list(mapped)[0]


# ================================================================
# 知识图谱节点名称缓存
# ================================================================
def get_course_node_names(course_id: int) -> list:
    """获取课程全部知识点名称（带缓存），用于「核心内容即类别」的匹配。"""
    now = time.time()
    cached = _node_cache.get(course_id)
    if cached and now - cached[0] < _NODE_CACHE_TTL:
        return cached[1]
    try:
        nodes = get_all_nodes(course_id) or []
        names = [n.get("name") for n in nodes if n.get("name")]
        # 长名称优先匹配，避免短名称（如「网络」）误命中
        names.sort(key=len, reverse=True)
        _node_cache[course_id] = (now, names)
        return names
    except Exception:
        # Neo4j 不可用时降级为空列表，不影响基本流程
        return []


# ================================================================
# 文本相似度与续问识别
# ================================================================
def _char_bigrams(text: str) -> set:
    """生成字符二元文法集合（中文按字切，英文按词切近似）"""
    text = (text or "").strip()
    # 去掉空白与常见标点，统一小写
    import re
    text = re.sub(r"\s+", "", text).lower()
    if len(text) <= 1:
        return {text}
    return {text[i:i + 2] for i in range(len(text) - 1)}


def keyword_overlap(a: str, b: str) -> float:
    """字符二元文法 Jaccard 相似度，返回 [0,1]"""
    sa, sb = _char_bigrams(a), _char_bigrams(b)
    if not sa or not sb:
        return 0.0
    inter = sa & sb
    union = sa | sb
    return len(inter) / len(union) if union else 0.0


def is_follow_up(question: str) -> bool:
    """是否像是对上一轮的追问 / 指代延续。同时要求问题较短（<30字），长问题更可能是新话题。"""
    q = (question or "").strip()
    if len(q) > 30:
        return False
    return any(m in q for m in _FOLLOW_UP_MARKERS)


# ================================================================
# AI 增强（可选）：标题生成 + 同主题判定
# ================================================================
def _ai_available() -> bool:
    return bool(QWEN_API_KEY)


def _ai_call(messages: list, timeout: int = 15) -> str:
    """复用 qwen_client 的通用调用（有 Key 才可用）"""
    from qwen_client import _call_qwen
    return _call_qwen(messages, timeout=timeout, temperature=0.2)


def ai_same_topic(conversation_summary: str, new_question: str) -> bool:
    """AI 判定新问题是否与当前会话同主题。仅在 Key 可用时调用。"""
    if not _ai_available():
        return False
    prompt = (
        "判断用户的新问题是否与下面的「当前会话主题」属于同一话题。\n"
        "只回答一个字：同 或 异。\n\n"
        f"当前会话主题：{conversation_summary}\n\n"
        f"用户新问题：{new_question}\n\n"
        "回答："
    )
    try:
        resp = _ai_call([{"role": "user", "content": prompt}], timeout=15)
        return resp.strip().startswith("同")
    except Exception:
        return False


def ai_classify_conversation(questions_and_answers: list) -> tuple:
    """
    AI 分析整个会话的核心主题，返回 (category_keywords, title)。
    - category_keywords: 1-3 个核心关键词，逗号分隔（如 "TCP协议,可靠传输,拥塞控制"）
    - title: 简短会话标题（<=20字）
    仅在 Key 可用时调用。
    """
    if not _ai_available() or not questions_and_answers:
        return "", ""
    # 截取最近 8 轮问答
    qas = questions_and_answers[-16:]  # 每轮=问题+回答，16 = 8轮
    content = "\n".join(
        f"问：{qa[0]}答：{qa[1][:300]}" if isinstance(qa, tuple) else str(qa)
        for qa in qas[-8:]
    )
    prompt = (
        "分析以下学生与AI助教的多轮问答，归纳其核心讨论内容。\n"
        "请用 JSON 格式返回：{\"keywords\": \"关键词1,关键词2\", \"title\": \"会话标题(≤10字)\"}\n\n"
        "规则：\n"
        "1. keywords 提取 1-2 个最核心的技术概念/主题（每个≤6字），忽略提问中的冗长条件\n"
        "2. title 用自然语言概括，如「子网掩码与CIDR计算」「TCP三次握手」「ARP协议解析」\n"
        "3. 示例：\n"
        "  - 问「已知子网掩码为255.255.255.240，求CIDR前缀长度」→ keywords:子网划分,CIDR\n"
        "  - 问「ARP协议的作用是什么」→ keywords:ARP协议\n"
        "  - 问「TCP和UDP的区别」→ keywords:TCP,UDP  title:TCP/UDP对比\n\n"
        f"{content}\n\n"
        "只输出 JSON，不要其他任何文字。"
    )
    try:
        resp = _ai_call([{"role": "user", "content": prompt}], timeout=20).strip()
        # 清理可能的 markdown 代码块
        resp = resp.replace("```json", "").replace("```", "").strip()
        import json
        data = json.loads(resp)
        return data.get("keywords", ""), data.get("title", "")
    except Exception:
        return "", ""




# ================================================================
# 类别 / 标题 提取（V14 增强）
# ================================================================
def detect_category(question: str, answer: str, course_id: int) -> str | None:
    """从问题/回答中匹配课程知识点名称，作为会话「类别」兜底方案。"""
    names = get_course_node_names(course_id)
    qa = (question or "") + " " + (answer or "")
    for name in names:
        if len(name) >= 2 and name in qa:
            return name
    return None


def extract_title_and_category(question: str, answer: str, course_id: int,
                                all_messages: list = None):
    """
    返回 (title, category)。

    优先级：
    1. AI 全面分类（有 Key 且有消息历史时）→ 同时得到 keywords + title
    2. Neo4j 知识点匹配 → category（无 AI 时）
    3. 首条问题截断 → title（无 AI 时）
    4. 最终兜底 → "未归类"
    """
    title = ""
    category = None

    # 尝试 AI 分类
    if _ai_available() and all_messages and len(all_messages) > 0:
        keywords, ai_title = ai_classify_conversation(all_messages)
        if keywords:
            category = keywords
        if ai_title:
            title = ai_title

    # 回退到 Neo4j 匹配
    if not category:
        category = detect_category(question, answer, course_id)

    # V16: 类别归并归一化
    if category:
        category = normalize_category(category)

    # 回退到简单标题
    if not title:
        if category:
            title = category
        else:
            import re
            first = re.split(r"[?？!！\n，,]", (question or "").strip())[0].strip()
            # 在关键分隔符处截断，生成短标题
            for sep in ["分为", "是指", "指的是", "属于"]:
                idx = first.find(sep)
                if 2 < idx <= 12:
                    first = first[:idx].strip()
                    break
            title = first[:10] if first else "新对话"

    return title, category


def finalize_conversation_category(conv_id: int, course_id: int, force: bool = False):
    """
    关闭会话时强制归类：如果会话还没有 category，就尝试生成一个。
    force=True 时即使已有 category 也会重新归一化（V16: 修正不美观的旧类别）。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT title, category FROM conversations WHERE id = %s",
                (conv_id,)
            )
            conv = cur.fetchone()
            if not conv:
                return

            # 如果已有非空 category 且不是强制重归类，跳过
            if not force and conv["category"] and conv["category"].strip():
                return

            # force 模式：已有 category 也重新归一化
            if force and conv["category"] and conv["category"].strip():
                normalized = normalize_category(conv["category"])
                if normalized != conv["category"]:
                    cur.execute(
                        "UPDATE conversations SET category = %s WHERE id = %s",
                        (normalized, conv_id)
                    )
                    conn.commit()
                return

            # 取出该会话的所有问答
            cur.execute(
                """SELECT question, answer FROM chat_history
                   WHERE conversation_id = %s ORDER BY created_at ASC""",
                (conv_id,)
            )
            rows = cur.fetchall()
            if not rows:
                # 无消息 → 归为"未归类"
                cur.execute(
                    "UPDATE conversations SET category = '未归类' WHERE id = %s",
                    (conv_id,)
                )
                conn.commit()
                return

            qas = [(r["question"], r["answer"] or "") for r in rows]

            # 先试 AI
            keywords = ""
            ai_title = ""
            if _ai_available():
                keywords, ai_title = ai_classify_conversation(qas)

            # AI 失败则用 Neo4j
            if not keywords:
                all_text = " ".join(q + " " + a for q, a in qas)
                keywords = detect_category(all_text, "", course_id) or ""

            # 还没有 → 智能提取首条问题的核心关键词
            if not keywords:
                import re
                first_q = rows[0]["question"] or ""
                # 策略1: 在自然分隔符处取前段作为关键词（如"是指"、"属于"前的内容）
                for sep in ["是指", "指的是", "属于", "分为", "用于", "的作用", "与", "和"]:
                    idx = first_q.find(sep)
                    if 3 <= idx <= 12:
                        keywords = first_q[:idx].strip()
                        break
                # 策略2: 提取问句中"什么是X"或"X是什么"中的X
                if not keywords:
                    m = re.search(r"什么是(.+?)(?:[?？]|$)", first_q)
                    if m and len(m.group(1)) >= 2:
                        keywords = m.group(1).strip()[:10]
                if not keywords:
                    m = re.search(r"(.+?)是什么", first_q)
                    if m and len(m.group(1)) >= 2:
                        keywords = m.group(1).strip()[:10]
                # 策略3: 去掉冗余前缀（"已知"、"简述"、"请解释"等），取主体关键词
                if not keywords:
                    cleaned = re.sub(r"^(已知|简述|请解释|请问|如何理解|怎么理解|说一下|描述|介绍)\s*", "", first_q)
                    # 在标点/数字处截断
                    cleaned = re.split(r"[?？!！。；;：:，,（(0-9]", cleaned)[0].strip()
                    keywords = cleaned[:10] if cleaned else ""
                if not keywords:
                    keywords = re.split(r"[?？!！\n。，,]", first_q.strip())[0].strip()[:8]
                if not keywords:
                    keywords = "未归类"

            # V16: 类别归并（ARP→网络协议, 子网掩码→IP地址与子网划分 等）
            keywords = normalize_category(keywords)

            cur.execute(
                "UPDATE conversations SET category = %s WHERE id = %s",
                (keywords, conv_id)
            )
            conn.commit()
    finally:
        conn.close()


# ================================================================
# 会话数据库操作
# ================================================================
def ensure_conversations_table():
    """幂等建表（兜底，主迁移见 init.sql）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """CREATE TABLE IF NOT EXISTS conversations (
                       id INT AUTO_INCREMENT PRIMARY KEY,
                       user_id INT NOT NULL,
                       course_id INT NOT NULL,
                       title VARCHAR(200) NOT NULL DEFAULT '新对话',
                       category VARCHAR(100) DEFAULT NULL,
                       channel VARCHAR(20) NOT NULL DEFAULT 'chat',
                       status ENUM('active','closed') DEFAULT 'active',
                       created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                       updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                       message_count INT DEFAULT 0,
                       FOREIGN KEY (user_id) REFERENCES users(id),
                       FOREIGN KEY (course_id) REFERENCES courses(id),
                       INDEX idx_user_course (user_id, course_id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            )
            cur.execute(
                """SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'conversations'
                     AND COLUMN_NAME = 'channel'"""
            )
            if int(cur.fetchone()["cnt"] or 0) == 0:
                cur.execute(
                    "ALTER TABLE conversations ADD COLUMN channel VARCHAR(20) NOT NULL DEFAULT 'chat' AFTER category"
                )
            # 把旧版仅写入 chat_history 的实验记录迁移成可见的实验会话。
            cur.execute(
                """SELECT DISTINCT user_id, course_id FROM chat_history
                   WHERE mode = 'lab' AND conversation_id IS NULL"""
            )
            for legacy in cur.fetchall():
                cur.execute(
                    """INSERT INTO conversations
                       (user_id, course_id, title, category, channel, status)
                       VALUES (%s, %s, '历史实验记录', '实验指导', 'lab', 'closed')""",
                    (legacy["user_id"], legacy["course_id"]),
                )
                legacy_conv_id = cur.lastrowid
                cur.execute(
                    """UPDATE chat_history SET conversation_id = %s
                       WHERE user_id = %s AND course_id = %s
                         AND mode = 'lab' AND conversation_id IS NULL""",
                    (legacy_conv_id, legacy["user_id"], legacy["course_id"]),
                )
                cur.execute(
                    """UPDATE conversations SET message_count = (
                         SELECT COUNT(*) FROM chat_history WHERE conversation_id = %s
                       ) WHERE id = %s""",
                    (legacy_conv_id, legacy_conv_id),
                )
            cur.execute(
                """SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'chat_history'
                     AND COLUMN_NAME = 'conversation_id'"""
            )
            if int(cur.fetchone()["cnt"] or 0) == 0:
                cur.execute(
                    "ALTER TABLE chat_history ADD COLUMN conversation_id INT DEFAULT NULL"
                )
            cur.execute(
                """SELECT COUNT(*) AS cnt FROM information_schema.STATISTICS
                   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'chat_history'
                     AND INDEX_NAME = 'idx_chat_conversation'"""
            )
            if int(cur.fetchone()["cnt"] or 0) == 0:
                cur.execute(
                    "CREATE INDEX idx_chat_conversation ON chat_history(conversation_id)"
                )
            # V28: 富元数据列（参考知识点/推荐追问/引导进度/图谱锚点/检索方式）
            # 用于会话重载时还原「推荐下一个问题」「图谱知识点跳转链接」等交互元素
            for col, ddl in [
                ("references", "TEXT"),
                ("related_questions", "TEXT"),
                ("guidance_type", "VARCHAR(30)"),
                ("guidance_step", "INT"),
                ("focus_node_id", "VARCHAR(100)"),
                ("focus_node_name", "VARCHAR(255)"),
                ("retrieval_method", "VARCHAR(30)"),
                ("analysis_steps", "TEXT"),
                ("offline", "TINYINT(1) DEFAULT 0"),
            ]:
                cur.execute(
                    """SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS
                       WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'chat_history'
                         AND COLUMN_NAME = %s""",
                    (col,),
                )
                if int(cur.fetchone()["cnt"] or 0) == 0:
                    cur.execute("ALTER TABLE chat_history ADD COLUMN `%s` %s" % (col, ddl))
            conn.commit()
    finally:
        conn.close()


def create_conversation(user_id: int, course_id: int, title: str = "新对话",
                        category: str = None, channel: str = "chat") -> int:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO conversations (user_id, course_id, title, category, channel, status)
                   VALUES (%s, %s, %s, %s, %s, 'active')""",
                (user_id, course_id, title, category, channel)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def get_active_conversation(user_id: int, course_id: int, channel: str = "chat") -> dict | None:
    """获取该用户在该课程下最近一个 active 会话（含其最近若干问题用于判定）"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, user_id, course_id, title, category, status, message_count, created_at, updated_at
                   FROM conversations
                   WHERE user_id = %s AND course_id = %s AND channel = %s AND status = 'active'
                   ORDER BY updated_at DESC LIMIT 1""",
                (user_id, course_id, channel)
            )
            conv = cur.fetchone()
            if not conv:
                return None
            # 取该会话最近 6 条问题，用于偏离判定
            cur.execute(
                """SELECT question FROM chat_history
                   WHERE conversation_id = %s ORDER BY created_at DESC LIMIT 6""",
                (conv["id"],)
            )
            conv["recent_questions"] = [r["question"] for r in cur.fetchall()]
            return conv
    finally:
        conn.close()


def close_conversation(conv_id: int):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE conversations SET status = 'closed' WHERE id = %s",
                (conv_id,)
            )
            conn.commit()
    finally:
        conn.close()


def update_conversation_meta(conv_id: int, title: str = None, category: str = None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if title is not None and category is not None:
                cur.execute(
                    "UPDATE conversations SET title = %s, category = %s WHERE id = %s",
                    (title, category, conv_id)
                )
            elif title is not None:
                cur.execute(
                    "UPDATE conversations SET title = %s WHERE id = %s",
                    (title, conv_id)
                )
            elif category is not None:
                cur.execute(
                    "UPDATE conversations SET category = %s WHERE id = %s",
                    (category, conv_id)
                )
            conn.commit()
    finally:
        conn.close()


def record_message(conv_id: int, user_id: int, course_id: int,
                   question: str, answer: str, mode: str = "normal",
                   topic_tag: str = None,
                   references: list = None, related_questions: list = None,
                   guidance_type: str = None, guidance_step: int = None,
                   focus_node_id: str = None, focus_node_name: str = None,
                   retrieval_method: str = None, analysis_steps: list = None,
                   offline: bool = False):
    """把一条问答写入 chat_history 并归属到会话，同时更新会话计数与时间。

    V28: 增加富元数据列（references/related_questions/guidance_type/guidance_step/
    focus_node_id/focus_node_name/retrieval_method），保证会话重载时能还原
    推荐追问与图谱跳转链接等交互元素。
    2026-09-21: 增加 offline 列，持久化「离线知识库兜底」标识，会话重载后仍显示。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chat_history
                   (user_id, course_id, question, answer, mode, topic_tag, conversation_id,
                    `references`, `related_questions`, `guidance_type`, `guidance_step`,
                    `focus_node_id`, `focus_node_name`, `retrieval_method`, `analysis_steps`,
                    `offline`)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (user_id, course_id, question, answer, mode, topic_tag, conv_id,
                 json.dumps(references, ensure_ascii=False) if references is not None else None,
                 json.dumps(related_questions, ensure_ascii=False) if related_questions is not None else None,
                 guidance_type, guidance_step, focus_node_id, focus_node_name, retrieval_method,
                 json.dumps(analysis_steps, ensure_ascii=False) if analysis_steps is not None else None,
                 1 if offline else 0)
            )
            cur.execute(
                """UPDATE conversations
                   SET message_count = message_count + 1, updated_at = NOW(),
                       status = 'active'
                   WHERE id = %s""",
                (conv_id,)
            )
            conn.commit()
            return cur.lastrowid
    finally:
        conn.close()


def resolve_conversation(user_id: int, course_id: int, question: str,
                         force_new: bool = False, channel: str = "chat"):
    """
    核心：决定本轮问答归属哪个会话。

    返回 (conv_id, is_new, is_title_pending)
    - is_title_pending=True 表示这是该会话的首条消息，需要在拿到回答后生成标题
    """
    active = None if force_new else get_active_conversation(user_id, course_id, channel)

    # 强制新建时，先关闭现有 active 会话
    if force_new:
        existing = get_active_conversation(user_id, course_id, channel)
        if existing:
            finalize_conversation_category(existing["id"], course_id)
            close_conversation(existing["id"])
        conv_id = create_conversation(user_id, course_id, channel=channel)
        return conv_id, True, True

    if active is None:
        conv_id = create_conversation(user_id, course_id, channel=channel)
        return conv_id, True, True

    # 2026-09-16 行为调整：不再因为「主题偏离」自动拆分会话。
    # 学生在同一个对话窗口里连着问不同知识点是正常行为；原逻辑一旦判定偏离，
    # 就 finalize + close 旧会话再新建一个，导致刷新后一次对话被拆成多个对话框。
    # 现在一律归入当前 active 会话；要分新会话时由前端「新建对话」显式触发
    # （force_new=True）。分类与标题仍按本会话首条提问生成，后续追问不会重新归类。
    return active["id"], False, active["message_count"] == 0


def list_conversations(user_id: int, course_id: int, limit: int = 50,
                       channel: str = "chat") -> list:
    """列出该用户在该课程下的全部会话（active 在前，其次按更新时间倒序）。"""
    limit = max(1, min(int(limit), 100))
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT c.id, c.title, c.category, c.status, c.message_count,
                          c.created_at, c.updated_at,
                          COALESCE((
                            SELECT h.question FROM chat_history h
                            WHERE h.conversation_id = c.id
                            ORDER BY h.created_at DESC, h.id DESC LIMIT 1
                          ), '') AS preview
                   FROM conversations c
                   WHERE c.user_id = %s AND c.course_id = %s AND c.channel = %s
                   ORDER BY
                     CASE WHEN c.status = 'active' THEN 0 ELSE 1 END,
                     c.updated_at DESC
                   LIMIT %s""",
                (user_id, course_id, channel, limit)
            )
            rows = cur.fetchall()
            return [{**row, "preview": (row.get("preview") or "")[:40]} for row in rows]
    finally:
        conn.close()


def get_conversation_messages(conv_id: int, user_id: int = None,
                              course_id: int = None) -> dict:
    """返回会话元信息 + 其全部问答（按时间升序）。可附带归属校验。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if user_id is not None and course_id is not None:
                cur.execute(
                    """SELECT id, user_id, course_id, title, category, channel, status, message_count, created_at, updated_at
                       FROM conversations
                       WHERE id = %s AND user_id = %s AND course_id = %s LIMIT 1""",
                    (conv_id, user_id, course_id)
                )
            else:
                cur.execute(
                    """SELECT id, user_id, course_id, title, category, channel, status, message_count, created_at, updated_at
                       FROM conversations WHERE id = %s LIMIT 1""",
                    (conv_id,)
                )
            meta = cur.fetchone()
            if not meta:
                return {"error": "会话不存在"}
            cur.execute(
                """SELECT id, question, answer, mode, topic_tag, created_at,
                          `references`, `related_questions`, `guidance_type`, `guidance_step`,
                          `focus_node_id`, `focus_node_name`, `retrieval_method`, `analysis_steps`,
                          `offline`
                   FROM chat_history
                   WHERE conversation_id = %s ORDER BY created_at ASC""",
                (conv_id,)
            )
            msgs = cur.fetchall()
            # V28: 反序列化 JSON 富元数据（references / related_questions）
            for m in msgs:
                # 2026-09-21：回显与回灌模型前的统一清洗。
                # 历史记录里可能残留 Packet Tracer 题目说明的 Word HTML（实测数万字符），
                # 既让前端显示出一大段标签，又会污染模型上下文。纯文本会原样返回，零副作用。
                m["question"] = clean_db_text(m.get("question"))
                m["answer"] = clean_db_text(m.get("answer"))
                m["references"] = json.loads(m.get("references")) if m.get("references") else []
                m["related_questions"] = json.loads(m.get("related_questions")) if m.get("related_questions") else []
                m["analysis_steps"] = json.loads(m.get("analysis_steps")) if m.get("analysis_steps") else []
            return {
                "conversation": meta,
                "messages": msgs,
                "count": len(msgs),
            }
    finally:
        conn.close()


def delete_conversation(conv_id: int, user_id: int, course_id: int) -> int:
    """删除会话及其全部问答记录（级联删除 chat_history 行）。"""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 先删消息
            cur.execute(
                """DELETE FROM chat_history
                   WHERE conversation_id = %s AND user_id = %s AND course_id = %s""",
                (conv_id, user_id, course_id)
            )
            # 再删会话
            cur.execute(
                """DELETE FROM conversations
                   WHERE id = %s AND user_id = %s AND course_id = %s""",
                (conv_id, user_id, course_id)
            )
            deleted = cur.rowcount
            conn.commit()
            return deleted
    finally:
        conn.close()


def clear_conversations(user_id: int, course_id: int, channel: str = "lab") -> int:
    """清空该用户在该课程下的全部会话及其问答记录（级联删除 chat_history 行）。

    返回删除的会话数。channel 用于区分智能问答(chat) / 实验指导(lab)。
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # 找出该用户该课程下指定 channel 的全部会话 id
            cur.execute(
                """SELECT id FROM conversations
                   WHERE user_id = %s AND course_id = %s AND channel = %s""",
                (user_id, course_id, channel)
            )
            ids = [r["id"] for r in cur.fetchall()]
            if not ids:
                return 0
            # 先级联删除这些会话的所有消息
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(
                """DELETE FROM chat_history
                   WHERE conversation_id IN (%s) AND user_id = %s AND course_id = %s""" % (placeholders, "%s", "%s"),
                ids + [user_id, course_id]
            )
            # 再删除会话
            cur.execute(
                """DELETE FROM conversations
                   WHERE user_id = %s AND course_id = %s AND channel = %s""",
                (user_id, course_id, channel)
            )
            deleted = cur.rowcount
            conn.commit()
            return deleted
    finally:
        conn.close()
