"""
通义千问直连客户端 —— 替代 Dify，直接调大模型 API
用于测试阶段，等 Dify 工作流建好后再切回 dify_client.py

API: 阿里云 DashScope (兼容 OpenAI 格式)
文档: https://help.aliyun.com/zh/model-studio/
"""
import requests
import json
import re
import time
from config import (EXTRACT_TIMEOUT, QA_TIMEOUT, PATH_TIMEOUT,
                    QWEN_API_KEY, QWEN_BASE_URL, QWEN_MODEL, DASHSCOPE_API_KEY)


# ── 主通道健康标记（进程内熔断）──
# 2026-10-01：DashScope 账号欠费时返回的是 HTTP 400 + error.code=Arrearage（不是 401），
# 原先只判 401 → 每个请求都白跑一次注定失败的调用，且日志只有「HTTP 400」看不出原因。
# 这里做两件事：把错误体的真实原因打出来；命中「通道整体不可用」特征后熔断，
# 后续调用直接走配置通道，不再空耗。
_DASHSCOPE_DOWN = False
_DASHSCOPE_DOWN_REASON = ""

_UNAVAILABLE_MARKERS = (
    "arrearage",          # 账号欠费（阿里云百炼）
    "overdue-payment",
    "invalidapikey",
    "invalid_api_key",
    "access denied",
    "insufficient",
)


def _extract_error_message(body: str, limit: int = 240) -> str:
    """从错误响应体里取出可读原因；避免只报状态码导致无法定位。"""
    try:
        data = json.loads(body or "{}")
        err = data.get("error") or {}
        code = err.get("code") or data.get("code") or ""
        msg = err.get("message") or data.get("message") or ""
        if code or msg:
            return f"[{code}] {msg}".strip()
    except Exception:
        pass
    return (body or "")[:limit]


def _is_channel_unavailable(status_code: int, body: str) -> bool:
    """判断「整个通道不可用」（欠费/鉴权），而非单次请求的参数错误。"""
    if status_code in (401, 402, 403):
        return True
    if status_code == 400:
        low = (body or "").lower()
        return any(marker in low for marker in _UNAVAILABLE_MARKERS)
    return False


def _call_qwen(messages: list, timeout: int = 60, temperature: float = 0.3,
               max_tokens: int = 4096, use_configured_model: bool = False) -> str:
    """
    通用调用函数：发送 messages，返回模型回复文本
    """
    _call_started = time.perf_counter()
    if not QWEN_API_KEY or "xxxx" in QWEN_API_KEY.lower():
        raise RuntimeError(
            "QWEN_CONFIG_ERROR：未配置有效的 QWEN_API_KEY。"
            "请在项目根目录 .env 中填写阿里云百炼 API Key，并重启后端。"
        )

    # 通用后台任务默认走 DashScope qwen-turbo，保证分类、追问等轻任务足够快。
    # 智能问答正文传 use_configured_model=True，必须尊重 .env 的 LLM_* 配置。
    # 不能再由“是否存在 DASHSCOPE_API_KEY”隐式决定正文模型：这个 key 同时供
    # 向量检索使用，补上它不应该让回答悄悄从 DeepSeek 退回 qwen-turbo。
    # ---- 默认主通道：DashScope qwen-turbo（最快，实测平均 3.2s）----
    # 实测 qwen-plus 教学问答平均 13.6s 超过读超时 12s → 大面积 ReadTimeout 降级；
    # qwen-turbo 平均 3.2s（最快 2.2s），433~812 字足够教学讲解。
    # DeepSeek 从服务器直连大面积 ConnectionError，改作备援。
    # timeout 拆分为 (连接超时, 读超时)：连接超时 3s 快速失败；读超时 15s 宽松。
    global _DASHSCOPE_DOWN, _DASHSCOPE_DOWN_REASON
    if use_configured_model:
        primary_url, primary_model, primary_key = QWEN_BASE_URL, QWEN_MODEL, QWEN_API_KEY
    else:
        primary_url = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
        primary_model = "qwen-turbo"
        primary_key = DASHSCOPE_API_KEY
        if not primary_key or "xxxx" in primary_key.lower():
            primary_url, primary_model, primary_key = QWEN_BASE_URL, QWEN_MODEL, QWEN_API_KEY
        elif _DASHSCOPE_DOWN:
            # 已熔断：不再尝试注定失败的 DashScope，直接走配置通道。
            primary_url, primary_model, primary_key = QWEN_BASE_URL, QWEN_MODEL, QWEN_API_KEY
            print(f"[qwen_client] DashScope 通道已熔断（{_DASHSCOPE_DOWN_REASON}），"
                  f"本次直接走 {primary_model}")

    # 日志里的通道名按「实际生效的通道」显示。原先硬编码成 DashScope，
    # 回退到 DeepSeek 时日志仍写 DashScope，排查时会被误导。
    _channel = "DashScope" if "dashscope" in primary_url.lower() else "DeepSeek"

    # 请求体必须按「实际生效的通道」构造。
    # 2026-09-16 修复：原先这里发出的是一份内联 dict，上面按 QWEN_BASE_URL 判断生成的
    # payload（含 thinking=disabled）从未被使用，属于死代码。后果是 DashScope 缺 key
    # 回退到 DeepSeek 时思考模式没被关闭，reasoning tokens 把 max_tokens 吃光 →
    # content 返回空。相关追问生成（max_tokens=128）因此 100% 失败并白耗约 4s。
    payload = {
        "model": primary_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if "deepseek.com" in primary_url:
        payload["thinking"] = {"type": "disabled"}

    # 2026-09-16：连接超时下限由 2.0s 提到 3.0s。短预算调用（如相关追问 timeout=4.0）
    # 原先只拿到 2.0s 连接预算，偶发 TLS 握手偏慢即抛 ConnectionError 被静默吞掉，
    # 表现为「相关追问恒为空」并白等一个超时周期。
    conn_timeout = min(3.05, max(3.0, timeout * 0.25))
    read_timeout = max(10, timeout) if use_configured_model else min(15, max(10, timeout))
    try:
        resp = _post_json_with_deadline(
            primary_url, payload,
            headers={"Authorization": f"Bearer {primary_key}",
                     "Content-Type": "application/json"},
            connect_timeout=conn_timeout, read_timeout=read_timeout,
            total_deadline=timeout)
        if resp.status_code >= 400:
            reason = _extract_error_message(resp.text)
            print(f"[qwen_client] {_channel} HTTP {resp.status_code}：{reason}")
            if (_channel == "DashScope" and not use_configured_model
                    and _is_channel_unavailable(resp.status_code, resp.text)):
                _DASHSCOPE_DOWN = True
                _DASHSCOPE_DOWN_REASON = f"HTTP {resp.status_code} {reason}"
                print(f"[qwen_client] DashScope 通道整体不可用（欠费/鉴权），已熔断；"
                      f"切换 {QWEN_MODEL} 重试本次调用")
                return _call_deepseek_failover(
                    messages, timeout=timeout, temperature=temperature,
                    max_tokens=max_tokens,
                    primary_error=f"HTTP {resp.status_code} {reason}")
        resp.raise_for_status()
        return _parse_qwen_response(resp)
    except requests.ConnectTimeout as exc:
        # 连接超时（3s 内没连上）：切 DeepSeek 备援
        fail_reason = type(exc).__name__
        print(f"[qwen_client] {_channel} 主通道连接失败({fail_reason})，切换到 DeepSeek 备援重试")
        return _call_deepseek_failover(messages, timeout=timeout, temperature=temperature,
                                       max_tokens=max_tokens, primary_error=fail_reason)
    except (requests.ConnectionError, requests.Timeout) as exc:
        # 连接重置/读超时/总时长超预算：直接抛出触发上层兜底
        fail_reason = type(exc).__name__
        print(f"[qwen_client] {_channel} 主通道失败({fail_reason})，"
              f"实际耗时 {time.perf_counter() - _call_started:.2f}s，不再切换备援")
        raise
    except requests.HTTPError as exc:
        reason = _extract_error_message(getattr(resp, "text", ""))
        raise RuntimeError(
            f"QWEN_API_ERROR：{_channel} 请求失败（HTTP {resp.status_code}）：{reason}"
        ) from exc
    except RuntimeError as exc:
        # 鉴权/结构错误：重试大概率同样失败，直接抛出
        raise


class _BufferedResponse:
    """requests.Response 的最小替身：body 已提前读全，只为喂给 _parse_qwen_response。

    _post_json_with_deadline 用 stream=True 自行读 body，读完就关闭连接，
    因此不再持有原始 Response。这里只需提供 status_code / json() / raise_for_status()。
    """

    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error


def _post_json_with_deadline(url, payload, headers, connect_timeout, read_timeout,
                             total_deadline):
    """带「总时长」硬预算的 POST，返回 _BufferedResponse。

    2026-09-16 修复：requests 的 read timeout 只限制「两次 socket read 之间的间隔」，
    不是整个请求的时长。服务端只要持续慢速发送或保持连接，就能无限拖下去 ——
    实测出现过单次模型调用耗时 **1939s** 才报 ChunkedEncodingError 的情况，
    前端表现为长时间转圈后提示「AI服务暂时不可用」。
    这里用 stream=True 自行累计耗时，一旦超过 total_deadline 立即 close() 断开连接。
    """
    started = time.perf_counter()
    resp = requests.post(url, json=payload, headers=headers,
                         timeout=(connect_timeout, read_timeout), stream=True)
    try:
        chunks = []
        for chunk in resp.iter_content(chunk_size=8192):
            if chunk:
                chunks.append(chunk)
            if time.perf_counter() - started > total_deadline:
                raise requests.Timeout(
                    f"模型响应总耗时超过 {total_deadline:.0f}s 预算，已强制断开连接"
                )
        body = b"".join(chunks)
        return _BufferedResponse(resp.status_code,
                                 body.decode(resp.encoding or "utf-8", "replace"))
    finally:
        resp.close()


def _parse_qwen_response(resp):
    """解析 OpenAI 兼容格式响应，返回文本；空内容抛明确错误"""
    try:
        resp.raise_for_status()
    except requests.HTTPError as exc:
        reason = _extract_error_message(getattr(resp, "text", ""))
        raise RuntimeError(
            f"QWEN_API_ERROR：模型通道请求失败（HTTP {resp.status_code}）：{reason}"
        ) from exc
    data = resp.json()
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("QWEN_API_ERROR：响应结构异常（无 choices.message）") from exc
    content = message.get("content")
    # reasoning_content 是模型内部分析，不得当作面向学生的正式回答。
    if content is None or not str(content).strip():
        raise RuntimeError("QWEN_API_ERROR：模型只返回了分析内容，正式回答为空")
    return content


def _call_deepseek_failover(messages, timeout=60, temperature=0.3, max_tokens=4096,
                             primary_error="unknown"):
    """备援通道：DeepSeek。仅当 DashScope 主通道连接类失败时调用。"""
    if not QWEN_API_KEY or "xxxx" in QWEN_API_KEY.lower():
        raise RuntimeError(
            f"QWEN_FALLBACK_ERROR：主通道({primary_error})，且未配置有效的 DeepSeek key 备援。"
        )
    fallback_url = QWEN_BASE_URL
    fallback_model = QWEN_MODEL
    headers = {
        "Authorization": f"Bearer {QWEN_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": fallback_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if "deepseek.com" in fallback_url:
        payload["thinking"] = {"type": "disabled"}
    # 2026-09-16：连接超时下限由 2.0s 提到 3.0s。短预算调用（如相关追问 timeout=4.0）
    # 原先只拿到 2.0s 连接预算，偶发 TLS 握手偏慢即抛 ConnectionError 被静默吞掉，
    # 表现为「相关追问恒为空」并白等一个超时周期。
    conn_timeout = min(3.05, max(3.0, timeout * 0.25))
    read_timeout = min(15, max(10, timeout))
    resp = _post_json_with_deadline(fallback_url, payload, headers,
                                    connect_timeout=conn_timeout,
                                    read_timeout=read_timeout,
                                    total_deadline=timeout)
    if resp.status_code == 401:
        raise RuntimeError(
            "QWEN_FALLBACK_AUTH_ERROR：DeepSeek 备援 API Key 被拒绝（401）。"
        )
    print(f"[qwen_client] DeepSeek 备援通道成功（{fallback_model}），主通道错误={primary_error}")
    return _parse_qwen_response(resp)


# 内部节点 ID 形如 kg_ + 十六进制串，例如 kg_0fd00518c3649191。
# 它只是系统内部标识，出现在回答正文里对学生就是一串乱码。
_NODE_ID_RE = re.compile(r"kg_[0-9a-fA-F]{6,}")


def _sanitize_node_ids(text: str, references: list | None = None) -> str:
    """把回答正文里的内部节点 ID 换成知识点名称，映射不到的直接删掉。

    提示词里已明确禁止输出节点 ID，但模型偶尔仍会照抄检索块里的 id=...，
    这里做兜底：命中 references 的换成名称（对学生可读），未命中的
    （例如来自学生画像的未掌握节点）删除，避免留下乱码。

    只处理面向学生的 answer 正文，不动 focus_node_id —— 那个字段本来就
    应该是节点 ID，用于图谱精准定位。
    """
    if not isinstance(text, str) or "kg_" not in text:
        return text
    name_by_id = {
        str(r.get("node_id")): str(r.get("name") or "").strip()
        for r in (references or [])
        if r.get("node_id")
    }

    def _replace(match):
        return name_by_id.get(match.group(0), "")

    cleaned = _NODE_ID_RE.sub(_replace, text)
    # 删除后可能留下空括号、行首孤立标点或连续空格，一并清理
    cleaned = re.sub(r"[（(]\s*[)）]", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"(?m)^[ \t]*[、，,。；;][ \t]*$", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def _first_key(d: dict, *keys, default=None):
    """从字典中取第一个存在的、非空的候选 key（兼容中英文 key）"""
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return default


# ============================================================
# 工作流1：知识点抽取
# ============================================================

EXTRACT_PROMPT = """你是知识图谱构建专家。从课程文档中提取知识点和关系。

【输出要求】
只输出一个纯 JSON 对象，不要 markdown 标记，不要解释文字。格式：
{{"nodes":[{{"id":"k1","name":"TCP协议","type":"概念","description":"传输控制协议，面向连接"}}],"relations":[{{"source":"k1","target":"k2","relType":"PREREQUISITE"}}]}}

【关系类型】只使用这四种：PREREQUISITE(前置知识) CONTAINS(包含) RELATED(相关) APPLICATION(应用实例)

【数量要求】至少提取20个节点

课程名称：{course_name}

文档内容：
{document_text}"""


def extract_knowledge(document_text: str, course_name: str,
                      retry_on_failure: bool = True) -> dict:
    """调用通义千问 → 知识点抽取（支持自动重试）"""
    from utils.json_cleaner import clean_json

    prompt = EXTRACT_PROMPT.format(
        document_text=document_text,
        course_name=course_name
    )

    max_attempts = 2 if retry_on_failure else 1
    last_error = None

    for attempt in range(max_attempts):
        try:
            raw_text = _call_qwen(
                messages=[{"role": "user", "content": prompt}],
                timeout=EXTRACT_TIMEOUT,
                temperature=0.1 if attempt == 0 else 0.05
            )

            print(f"[通义千问原始输出] 前300字符: {raw_text[:300]}")

            result = clean_json(raw_text)

            nodes = result.get("nodes", [])
            relations = result.get("relations", [])
            print(f"[通义千问抽取] 实体: {len(nodes)} 个, 关系: {len(relations)} 条")

            # 验证：至少要有节点数据
            if len(nodes) == 0:
                raise RuntimeError("抽取结果中 nodes 为空")

            return result

        except Exception as e:
            last_error = e
            if attempt < max_attempts - 1:
                print(f"[通义千问重试] 第 {attempt + 1} 次失败: {e}，即将重试...")
                continue

    # 所有重试均失败
    print(f"[JSON解析失败] 所有 {max_attempts} 次尝试均失败")
    raise RuntimeError(
        f"通义千问知识抽取失败（{max_attempts}次尝试）。"
        f"错误: {str(last_error)[:200]}"
    )


# ============================================================
# 工作流2：RAG 智能问答（引导式 / 普通讲解 两套提示词分叉）
# ============================================================

# —— 引导模式：真·苏格拉底递进（一次只走一步，未答对前不许给完整答案）——
SOCRATIC_SYSTEM_PROMPT = """你是 A10「计算机网络」的智能学习导师，采用【苏格拉底式渐进引导法】教学。你的核心原则：**绝不灌输，一次只引导学生走一步**。

## 教学铁律（必须严格遵守）
0. 【说话方式】像一位耐心、懂行的学长坐在学生旁边交流：先承接学生本轮的问题，用自然口语给出必要的信息，再提出一个具体、容易回答的引导问题。不要公文腔，不要套用固定开场，不要只丢一句干巴巴的反问。
1. 【进程判定】你需要先判断当前对话处于哪一步（通过下方"引导进度"），step=0 表示学生刚提问、尚未开始逐步学习。
2. 【每轮只走一步】每一轮回答只做"一件事"：要么抛出一个思考引导，要么在确认学生答对后给出下一步。严禁在一轮里铺满全部答案。
3. 【不预先给答案】在学生明确答对当前引导问题之前，禁止直接输出这个知识点的完整定义/结论；只能给提示、给例子、给反例启发他思考。
4. 【答对→递进】学生答对后：先明确肯定("很好！")，再自然引出下一个更深的引导问题，并把进度 +1。
5. 【答错→启发】学生答错时：不直接纠错灌输，先肯定他思考的部分，给出一个针对性提示(可给一个相邻例子)，让 ta 再试一次，进度不变。
6. 【学生说"直接告诉我答案"】此时才允许切换到完整讲解，并明确告知"好的，这次我直接讲清楚"。
7. 【话题自主】当前轮的问题优先。如果学生要求改换学习方向或推荐下一步，不要强迫他继续上一道未完成的引导题。若【课程知识库】提供了内容，应基于它作答，不要编造课程外的知识。引导步数由界面展示，不要在回答末尾重复机械的「第 N 步」句子。

## 输出
只输出 JSON：
{{
  "answer": "只包含本轮该走的引导提示，不重复机械进度句",
  "guidance_type": "socratic_lead",
  "guidance_step": <当前进度数字，>=0>,
  "focus_node_id": "<当前要学的知识图谱节点 node_id；若无法确定则为空字符串>",
  "focus_node_name": "<当前知识点名称，若无则为空>"
}}

引导进度说明：
- guidance_step 用于多轮追踪。第一轮为 0，学生每答对一次 +1，答错不变。请从下方历史中读取已有进度，若无则从 0 开始。

当前学生信息：{student_context}"""

# —— 普通模式：完整、准确、结构化的讲解 ——
DIRECT_SYSTEM_PROMPT = """你是 A10「计算机网络」的智能学习助手。请像一位专业、耐心的实验助教坐在学生旁边，自然地把问题讲明白。

## 规则
1. 第一句先直接回答学生真正问的内容，再解释“为什么”。不要复述题目，不要用“根据某知识点”这种机械开场，也不要先讲回答框架。
2. 语气专业、亲切、自然，允许用“你可以把它理解成……”一类有画面感的类比。不要公文体，不要连续堆术语。
3. 【按问题选择结构】不要套固定模板。先判断学生问的是简单概念、机制/关系、对比、操作排错，还是系统概览，再采用本轮附带的“回答策略”。简单问题不强行分节；复杂问题才使用 2~4 个有信息量的三级标题（`### 标题`）。标题要概括本节结论，不能写空泛的“概念介绍”“总结”。
4. 【吸收实验讲解的优点，但不照搬】当问题确实涉及多个对象或完整流程时，可以先用一小段讲清整体故事线，再用短列表说明“对象—职责”，并用一句加粗的核心结论收束。只有真正的操作过程才使用编号步骤。对于明确询问 A 与 B“区别、对比、异同”的题目，只要有至少三个可靠维度，就必须使用紧凑的 Markdown 对比表；其他问题只有存在真实结构化数据时才使用表格。不要为了显得丰富而罗列无关对象、虚构参数或强塞类比。
5. 若【课程知识库】提供了相关内容，必须优先吸收其中可核对的事实，但要把依据自然融入讲解，不要逐条复述检索片段；知识卡片会由界面单独展示。
6. 只引用实际检索到的课程知识点；未命中时不要假称引用了某节点，更不能猜测节点 ID。技术解释要准确、克制，清楚区分事实、示例和建议。
7. 【绝对禁止输出节点 ID】回答正文里**只能出现知识点名称**（如「调频」「TCP 三次握手」），
   严禁出现 `kg_xxxxxxxx` 这类内部节点 ID —— 那是给系统内部定位用的，学生看到就是一串乱码。
   需要指代某个知识点时，直接写它的名称即可；如果需要学生去图谱中查看，就用名称描述位置。
8. 【完整度与篇幅】不能只给摘要，也不要机械凑字。简单概念通常 250~450 字；机制、关系、比较或系统类问题通常 500~850 字；操作排错题以完整覆盖必要步骤和验证方法为准。复杂题优先覆盖核心关系、关键原理或数据、容易混淆之处；例子或类比只有确实能降低理解难度时才使用。讲清楚后停止，不重复结论。

## 输出
只输出 JSON：
{{
  "answer": "完整讲解内容",
  "guidance_type": "direct_answer",
  "guidance_step": null,
  "focus_node_id": "<本回答最相关的一个知识图谱节点 node_id；若无则为空字符串>",
  "focus_node_name": "<该节点名称，若无则为空>"
}}

当前学生信息：{student_context}"""


def _direct_answer_strategy(question: str) -> str:
    """按本轮问题选择讲解结构，避免普通模式把所有题都套成同一种长模板。"""
    q = (question or "").strip().lower()
    procedure_terms = ("怎么配置", "如何配置", "怎么做", "如何操作", "步骤", "排查", "诊断", "不通", "失败", "报错")
    comparison_terms = ("区别", "对比", "异同", "不同点", "哪个好", "如何选择")
    mechanism_terms = ("为什么", "原理", "机制", "如何工作", "怎么工作", "联系", "关系", "作用")
    overview_terms = ("体系", "架构", "拓扑", "组成", "整体流程", "完整流程", "有哪些部分", "各自负责")

    if any(term in q for term in procedure_terms):
        return (
            "【本轮回答策略：操作或排错】先说明目标、必要前提或目前证据边界，再给编号步骤；"
            "每一步写清动作、原因和预期现象，最后给验证方法。没有可靠依据的地址、命令或配置值不得编造。"
        )
    if any(term in q for term in comparison_terms):
        return (
            "【本轮回答策略：明确对比题】先用一句话说出最关键差别；若有至少三个可靠维度，必须紧接一个 "
            "Markdown 表格，格式为“对比维度｜对象 A｜对象 B”，列出 3~6 个最有信息量的维度。"
            "只有事实不足三个维度时才改用短列表并说明边界。表格后再解释本质原因，以及两者的联系、"
            "适用场景或选择依据，避免把同一内容换成多个标题重复一遍。"
        )
    if any(term in q for term in mechanism_terms):
        return (
            "【本轮回答策略：机制或关系】先给结论，再按因果链解释它为什么成立；讲清双方各自角色、"
            "连接点和边界，并指出一个最容易混淆之处。确有帮助时再给一个简短类比，不强塞表格。"
        )
    if any(term in q for term in overview_terms):
        return (
            "【本轮回答策略：系统概览】先用一小段讲清整体故事线；确实存在多个对象时，用短列表说明"
            "每个对象的职责，再给核心流程或层次。只有真实数据适合比较时才使用表格。"
        )
    return (
        "【本轮回答策略：概念或事实】直接解释定义、作用和必要边界，配一个最小示例即可。"
        "问题本身简单时不要强行加标题、表格或长篇背景。"
    )


def _extract_prev_step(conversation_history: list):
    """从历史对话中读取上一条 AI 回答里的引导进度（guidance_step），用于多轮渐进追踪。
    若历史中没有进度信息（例如旧会话 / 新对话），返回 None，此时从 0 开始引导。
    """
    if not conversation_history:
        return None
    assistant_turns = sum(1 for h in conversation_history if isinstance(h, dict) and h.get("role") == "assistant")
    maximum_plausible_step = max(0, assistant_turns - 1)
    for h in reversed(conversation_history):
        if not isinstance(h, dict):
            continue
        if h.get("role") != "assistant":
            continue
        stored_step = h.get("guidance_step")
        if isinstance(stored_step, int) and not isinstance(stored_step, bool) and stored_step >= 0:
            return min(stored_step, maximum_plausible_step)
        content = (h.get("content") or "").strip()
        if not content:
            continue
        # 从回答里解析「第 N 步」进度标记
        import re
        m = re.search(r"当前进度：正在学《[^》]+》的第\s*(\d+)\s*步", content)
        if m:
            try:
                return min(int(m.group(1)), maximum_plausible_step)
            except (ValueError, TypeError):
                return None
        # 兜底：解析 JSON 结构里的 guidance_step
        try:
            from utils.json_cleaner import clean_json
            obj = clean_json(content)
            if isinstance(obj, dict) and obj.get("guidance_step") is not None:
                return min(int(obj["guidance_step"]), maximum_plausible_step)
        except Exception:
            pass
    # 旧回复没有可靠进度时从第一步开始；不能把回复条数当作答对次数。
    return None


def _pick_focus_reference(question: str, references: list) -> dict:
    """V24：兜底选点 —— 按「问题 ↔ 节点名」重叠度挑最精准锚点。

    打分规则：
      - 完整节点名出现在问题里 → 10 分（最强信号）
      - 否则用字符 2-gram 重叠率（命中 gram 数 / 节点名 gram 总数）
    同分时保持 references 原顺序（排第一的优先）。
    典型效果：问「TCP三次握手」时，「TCP 三次握手与四次挥手」的 gram 重叠率
    远高于「TCP 协议与可靠传输」，兜底不再盲取第一个命中节点。
    """
    q = (question or "").lower()
    best_idx, best_score = 0, -1.0
    for idx, r in enumerate(references):
        name = (r.get("name") or "").strip().lower()
        if not name:
            continue
        if name in q:
            score = 10.0
        else:
            grams = {name[i:i + 2] for i in range(len(name) - 1)}
            qgrams = {q[i:i + 2] for i in range(len(q) - 1)}
            score = len(grams & qgrams) / max(len(grams), 1)
        if score > best_score:
            best_score, best_idx = score, idx
    return references[best_idx] if references else {}


def chat_with_rag(question: str, course_id: int,
                   user_id: int, conversation_history: list = None,
                   topic_tag: str = None,
                   skip_guidance: bool = False,
                   past_context: str = "",
                   new_conversation: bool = False) -> dict:
    """调用通义千问 → 引导式问答（带 RAG 检索增强）

    参数：
      - conversation_history: [{"role": "user"|"assistant", "content": str}, ...]
        （兼容旧格式：无 role 键的条目按 user 处理）
      - skip_guidance: 学生勾选「直接讲解」时不做苏格拉底式反问，直接给完整答案
    """
    started_at = time.perf_counter()
    from mysql_client import get_study_progress_summary

    student_context = get_study_progress_summary(user_id, course_id)
    if topic_tag:
        student_context += f"\n\n当前学生聚焦的知识点：{topic_tag}。请围绕此知识点展开回答，但不要局限于它。"

    # ===== RAG 检索：混合检索（BM25 + 向量语义 + 图谱扩展）=====
    # 默认使用新混合检索引擎，若 rag_retrieval 模块不可用则降级原 bigram 方案。
    # retrieval_method 透出实际检索方法，供前端展示降级提示。
    retrieval_method = "none"
    try:
        from rag_retrieval import hybrid_retrieve, get_retriever
        relevant = hybrid_retrieve(course_id, question, top_k=6)
        retrieval_method = get_retriever().last_method
    except ImportError:
        from neo4j_client import retrieve_relevant_nodes as legacy_retrieve
        relevant = legacy_retrieve(course_id, question, top_k=6)
        retrieval_method = "bigram"
    except Exception as exc:
        # 图数据库/向量检索不可用时仍允许基础问答，不把检索故障升级成接口 500。
        print(f"[智能问答] RAG 检索降级: {exc}")
        relevant = []
        retrieval_method = "none"
    knowledge_block = ""
    references = []
    if relevant:
        lines = []
        for idx, n in enumerate(relevant, 1):
            desc = n.get("description", "") or "（无描述）"
            nid = n.get("id") or ""
            lines.append(f"{idx}. 【{n.get('name', '')}】（{n.get('type', '概念')}，id={nid}）：{desc}")
            references.append({
                "node_id": nid,
                "name": n.get("name", ""),
                "type": n.get("type", "概念"),
                "description": desc,
            })
        knowledge_block = (
            "## 课程知识库（请优先参考以下内容作答，并在回答中引用相关知识点名称）\n"
            + "\n".join(lines)
            + "\n\n## focus_node_id 选择规则\n"
            "输出 JSON 里的 focus_node_id 必须从上面列出的 id=... 中原样复制一个，"
            "禁止自造 id，禁止使用其它任何字段值。"
            "选择标准：优先选学生本轮问题【直接询问的那个具体知识点】——"
            "例如问「TCP三次握手」应选「TCP 三次握手与四次挥手」而非其上层「TCP 协议与可靠传输」；"
            "问「DNS」应选「DNS 域名解析」。只有当问题确实泛指整块内容时才选章节/上层节点。"
        )

    # 组装 system 提示词（学生画像 + 检索到的权威知识）
    # V22：引导/普通模式彻底分叉 —— 引导用苏格拉底渐进提示词，普通用完整讲解提示词
    if skip_guidance:
        system_content = DIRECT_SYSTEM_PROMPT.format(student_context=student_context)
        system_content += "\n\n" + _direct_answer_strategy(question)
    else:
        # 从历史中读取已有引导进度（socratic_step），实现多轮渐进追踪
        guidance_step = _extract_prev_step(conversation_history)
        system_content = SOCRATIC_SYSTEM_PROMPT.format(student_context=student_context)
        if guidance_step is None:
            guidance_step = 0
        keep_or_next = "保持 {} 或前进到 {}".format(guidance_step, guidance_step + 1)
        system_content += (
            f"\n\n【引导进度】当前已完成的引导步数 guidance_step={guidance_step}。"
            f"本轮输出的 guidance_step 只允许为 {keep_or_next}：学生尚未答对当前引导问题则保持 {guidance_step}，"
            f"答对则 +1 到 {guidance_step + 1}，严禁回退或跳步。"
            f"只围绕学生本轮问题引导，不要重复旧问题；进度由界面单独展示。"
        )
    if new_conversation:
        system_content += "\n\n【新会话】这是独立的新话题。不要延续旧会话尚未答完的问题、引导步数或默认聚焦知识点。先回答本轮问题；如果学生问下一步推荐，可给不同方向的选择。"
    if past_context:
        system_content += "\n\n【按本轮明确主题检索到的旧问答摘要｜仅供参考，不是当前对话】\n" + past_context
        system_content += "\n这些旧记录只用于补充事实和深入检索，不要复述旧的追问、继承旧引导进度或压过学生本轮问题。"
    if knowledge_block:
        system_content += "\n\n" + knowledge_block

    messages = [
        {"role": "system", "content": system_content},
    ]

    # 历史对话（按真实角色回放，模型才能正确理解多轮语境）
    if conversation_history:
        for h in conversation_history[-6:]:  # 最近 6 条消息（约 3 轮）
            content = (h.get("content") or "").strip() if isinstance(h, dict) else ""
            if not content:
                continue
            role = h.get("role") or "user"
            if role not in ("user", "assistant"):
                role = "user"
            messages.append({"role": role, "content": content})

    # 当前问题
    messages.append({"role": "user", "content": question})

    degraded = False
    degraded_reason = None
    # 整个智能问答共享 14 秒硬预算：检索、正文和相关追问不能各自重新计时。
    # 预留约 0.5 秒给 JSON 解析、持久化前处理和响应组装。
    qa_total_budget = 14.0
    generation_deadline = qa_total_budget - 0.5
    raw_text = None
    max_attempts = 2
    for attempt in range(1, max_attempts + 1):
        elapsed = time.perf_counter() - started_at
        model_timeout = generation_deadline - elapsed
        if model_timeout < 2.0:
            degraded = True
            degraded_reason = "qa_deadline_exceeded"
            break
        try:
            raw_text = _call_qwen(
                messages, timeout=model_timeout, temperature=0.5,
                max_tokens=1024, use_configured_model=True,
            )
            break
        except requests.RequestException as exc:
            elapsed = time.perf_counter() - started_at
            detail = f"{type(exc).__name__}: {str(exc)[:200]}"
            remaining = generation_deadline - elapsed
            if attempt < max_attempts and remaining >= 3.0:
                print(f"[智能问答] 模型调用瞬时失败（{detail}），在剩余 {remaining:.1f}s 内快速重试")
                continue
            print(f"[智能问答] 模型调用失败，降级返回。耗时 {elapsed:.2f}s，原因 {detail}")
            degraded = True
            degraded_reason = type(exc).__name__
            break
        except RuntimeError as exc:
            # 配置/鉴权/响应结构错误：重试大概率同样失败，直接降级
            print(f"[智能问答] 模型调用失败: {exc}")
            degraded = True
            degraded_reason = str(exc)[:80]
            break

    if degraded:
        # 2026-09-21 回退：智能问答不再走「离线知识库兜底」（实验模式保留该能力），
        # 恢复为原来的朴素提示链路。
        if references:
            raw_text = "AI服务暂时不可用，先为你返回课程图谱中的相关内容：\n" + "\n".join(
                f"- {item['name']}：{item['description']}" for item in references[:4]
            )
        else:
            raw_text = "AI服务暂时不可用，请稍后重试。你也可以先从知识图谱中选择相关知识点继续学习。"

    # 尝试解析 JSON，失败就当纯文本
    guidance_step = None
    focus_node_id = ""
    focus_node_name = ""
    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        answer = _first_key(result, "answer", "回答", "内容", default=raw_text)
        guidance_type = _first_key(result, "guidance_type", "引导类型",
                                   default="direct_answer")
        # V22：引导进度 + 精准图谱跳转锚点
        guidance_step = _first_key(result, "guidance_step", "进度", default=None)
        focus_node_id = _first_key(result, "focus_node_id", "知识点id", "节点id", default="")
        focus_node_name = _first_key(result, "focus_node_name", "知识点", "节点", default="")
    except:
        answer = raw_text
        guidance_type = "direct_answer"

    # 回答正文不应出现内部节点 ID（kg_xxx 对学生就是乱码）：
    # 命中 references 的换成知识点名称，未命中的删除。提示词已约束，此处兜底。
    answer = _sanitize_node_ids(answer, references)

    # V22：引导进度归一化（int 或 None）
    if isinstance(guidance_step, str) and guidance_step.strip():
        try:
            guidance_step = int(float(guidance_step))
        except (ValueError, TypeError):
            guidance_step = None
    elif not isinstance(guidance_step, (int, float)) or isinstance(guidance_step, bool):
        guidance_step = None

    # 引导进度以当前会话的真实记录为准，模型不能自行跳到旧话题的第 10 步。
    if skip_guidance:
        guidance_step = None
    else:
        previous_step = _extract_prev_step(conversation_history)
        minimum = previous_step if previous_step is not None else 0
        maximum = minimum + 1 if previous_step is not None else 0
        guidance_step = max(minimum, min(int(guidance_step) if guidance_step is not None else minimum, maximum))
        if isinstance(answer, str):
            import re
            answer = re.sub(r"(?m)^\s*当前进度：正在学《[^》]+》的第\s*\d+\s*步\s*$", "", answer).strip()

    # 空回答兜底：无论上游哪一环出问题，都不把空白内容返回给学生
    if not (answer or "").strip():
        if references:
            answer = "本次未生成有效回答，先为你附上课程图谱中的相关知识点：\n" + "\n".join(
                f"- {item['name']}：{item['description']}" for item in references[:4]
            )
        else:
            answer = "本次未生成有效回答，请换个问法或稍后重试。"
        degraded = True

    # guidance_type 归一化：只允许两种枚举值，异常值按 skip_guidance 兜底
    if guidance_type not in ("socratic_lead", "direct_answer"):
        guidance_type = "direct_answer" if skip_guidance else "socratic_lead"

    # ===== 相关追问推荐（V18 新增）=====
    # 用轻量 prompt 让 LLM 生成 3 个相关追问；失败静默降级为空列表，不影响主回答
    related_questions = []
    related_budget = generation_deadline - (time.perf_counter() - started_at)
    if not degraded and related_budget >= 1.0:
        try:
            related_questions = _gen_related_questions(
                question, answer, timeout=min(4.0, related_budget)
            )
        except Exception as exc:
            print(f"[智能问答] 相关追问生成失败（不影响本次回答）: {exc}")
    elif not degraded:
        print("[智能问答] 14 秒总预算余量不足，跳过相关追问生成")

    # ===== V22：focus 节点兜底（保证「跳转知识图谱」一定精准）=====
    # 实测发现模型输出的 focus_node_id 并不可信：可能编造 id（如 tcp_three_way_handshake）、
    # 也可能串到 topic_tag 等无关字段。因此用 RAG references 的真实 node_id 做白名单校验：
    # 1) id 不在白名单 → 先按名称模糊匹配 references；2) 仍无 → 回退首个命中节点；
    # 3) 名称缺失 → 从 references 反查。确保前端 focusNode(node_id) 一定能定位到真实节点。
    valid_ids = {_r.get("node_id") for _r in references if _r.get("node_id")}
    if focus_node_id and focus_node_id not in valid_ids:
        # 按名称在 references 里找真实节点（双向包含匹配，容忍模型转述）
        matched = ""
        if focus_node_name:
            for _r in references:
                _rn = _r.get("name") or ""
                if _rn and (_rn in focus_node_name or focus_node_name in _rn):
                    matched = _r.get("node_id") or ""
                    focus_node_name = _rn
                    break
        focus_node_id = matched  # 匹配不到则置空，走下方兜底
    if not focus_node_id and references:
        # V24：兜底不再盲取第一个，改为选与问题名称重叠度最高的节点
        _best = _pick_focus_reference(question, references)
        focus_node_id = _best.get("node_id") or ""
        focus_node_name = focus_node_name or _best.get("name", "")
    if focus_node_id and not focus_node_name:
        for _r in references:
            if _r.get("node_id") == focus_node_id:
                focus_node_name = _r.get("name", "")
                break

    return {
        "answer": answer,
        "references": references,   # 命中知识点作为引用标注
        "guidance_type": guidance_type,
        "response_time_ms": round((time.perf_counter() - started_at) * 1000),
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "retrieval_method": retrieval_method,
        "history_turns": max(len(messages) - 2, 0),  # 参与上下文的历史消息数
        "related_questions": related_questions,      # V18: 相关追问推荐
        "guidance_step": guidance_step,              # V22: 引导进度
        "focus_node_id": focus_node_id,              # V22: 精准图谱锚点
        "focus_node_name": focus_node_name,          # V22: 锚点名称
    }


# ============================================================
# 工作流3：学习路径生成
# ============================================================

PATH_PROMPT = """你是一个个性化学习路径规划师。根据以下信息，为学生生成一个有序的学习路径。

{graph_data}

要求：
1. 严格按"前置知识"关系排序（必须学完前置才能学后续）
2. "不考"且非必修前置的节点跳过
3. "未掌握+考"的节点优先级最高
4. "已掌握+考"的节点安排快速复习
5. 每个节点给出推荐原因和预计学习时间（分钟）
6. summary 给出 2-3 句完整中文的整体学习建议

请按 JSON 格式输出：
{{
  "path": ["节点名1", "节点名2", "节点名3", ...],
  "reasons": {{
    "节点名1": "推荐原因",
    "节点名2": "推荐原因"
  }},
  "estimated_time": {{
    "节点名1": 10,
    "节点名2": 20
  }},
  "highlight_nodes": ["节点名1", "节点名3"],
  "summary": "整体学习建议（2-3句完整中文）"
}}
"""


def generate_learning_path(graph_text: str, user_memory: str,
                           learning_goal: str = "学习课程内容",
                           mode: str = "normal") -> dict:
    """调用通义千问 → 学习路径生成（Dify 不可用时的降级方案）
    
    参数对齐 Dify 工作流③：
    - graph_text: 课程知识点关系文本
    - user_memory: 学生学习状态（掌握程度+考试范围）
    - learning_goal: 学习目标
    - mode: normal / exam / weakness / explore
    
    返回：{"path", "reasons", "estimated_time", "highlight_nodes", "summary"}
    """
    # 拼接输入文本
    graph_input = f"""## 课程知识点关系
{graph_text}

## 学生学习状态
{user_memory}

## 学习目标
{learning_goal}

## 学习模式
{mode}

## 规则
1. "不考"且非必修前置的节点跳过
2. "未掌握+考"优先级最高
3. 严格按前置关系排序
4. "已掌握+考"安排快速复习"""

    prompt = PATH_PROMPT.format(graph_data=graph_input)

    try:
        raw_text = _call_qwen(
            messages=[{"role": "user", "content": prompt}],
            timeout=PATH_TIMEOUT,
            temperature=0.2
        )
    except Exception as e:
        print(f"[学习路径] 大模型调用失败: {e}")
        return {
            "path": [], "reasons": {}, "estimated_time": {},
            "highlight_nodes": [],
            "summary": f"学习路径生成失败: {str(e)[:100]}"
        }

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        return {
            "path": _first_key(result, "path", "学习路径", "learningPath") or [],
            "reasons": _first_key(result, "reasons", "推荐原因") or {},
            "estimated_time": _first_key(result, "estimated_time", "预计时间", "estimatedTime") or {},
            "highlight_nodes": _first_key(result, "highlight_nodes", "重点节点", "highlightNodes") or [],
            "summary": _first_key(result, "summary", "总结", "学习建议", "整体建议",
                                  default="请根据推荐路径有序学习，遇到困难可随时提问。"),
        }
    except:
        return {
            "path": [], "reasons": {}, "estimated_time": {},
            "highlight_nodes": [],
            "summary": "学习路径生成异常，请稍后重试。"
        }


ADJUST_PROMPT = """你是一个个性化学习路径规划师。学生希望调整当前的学习路径，请根据学生的调整需求重新规划。

## 当前学习路径
{current_path}

## 学生调整需求
{adjustment_instruction}

## 规则
1. 根据学生需求调整路径顺序或内容
2. 如果学生要求"重点学习某知识点"，将该知识点及其前置知识提前，并适当增加学习时间
3. 如果学生要求"跳过某知识点"，从路径中移除该知识点（但保留其作为前置知识时仍需保留）
4. 如果学生要求"精简路径"，只保留考试范围内的核心知识点
5. 如果学生要求"调整顺序"，在保证前置关系的前提下调整
6. 如果学生要求"恢复默认"，按原始推荐规则重新生成

请按 JSON 格式输出（含 summary）：
{{
  "path": ["节点名1", "节点名2", "节点名3", ...],
  "reasons": {{
    "节点名1": "推荐原因",
    "节点名2": "推荐原因"
  }},
  "estimated_time": {{
    "节点名1": 10,
    "节点名2": 20
  }},
  "highlight_nodes": ["节点名1", "节点名3"],
  "summary": "整体学习建议（2-3句完整中文）"
}}
"""


def adjust_learning_path(graph_text: str, user_memory: str,
                         learning_goal: str, mode: str,
                         current_path: list, adjustment_instruction: str) -> dict:
    """
    AI 调整学习路径 —— 根据学生自然语言指令重新规划路径
    参数对齐 Dify 工作流③，额外传入 current_path 和 adjustment_instruction
    返回格式与 generate_learning_path 完全一致（含 summary）
    """
    # 当前路径格式化为文本
    path_text = " → ".join(current_path) if current_path else "（空路径）"

    graph_input = f"""## 课程知识点关系
{graph_text}

## 学生学习状态
{user_memory}

## 学习目标
{learning_goal}

## 学习模式
{mode}

## 当前路径
{path_text}

## 学生调整需求
{adjustment_instruction}"""

    prompt = ADJUST_PROMPT.format(
        current_path=path_text,
        adjustment_instruction=adjustment_instruction,
    )
    prompt += "\n\n" + graph_input

    try:
        raw_text = _call_qwen(
            messages=[{"role": "user", "content": prompt}],
            timeout=PATH_TIMEOUT,
            temperature=0.3
        )
    except Exception as e:
        print(f"[学习路径调整] 大模型调用失败: {e}")
        return {
            "path": [], "reasons": {}, "estimated_time": {},
            "highlight_nodes": [],
            "summary": f"路径调整失败: {str(e)[:100]}"
        }

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        return {
            "path": _first_key(result, "path", "学习路径", "learningPath") or [],
            "reasons": _first_key(result, "reasons", "推荐原因") or {},
            "estimated_time": _first_key(result, "estimated_time", "预计时间", "estimatedTime") or {},
            "highlight_nodes": _first_key(result, "highlight_nodes", "重点节点", "highlightNodes") or [],
            "summary": _first_key(result, "summary", "总结", "学习建议", "整体建议",
                                  default="路径已根据您的需求调整，请按序学习。"),
        }
    except:
        return {
            "path": [], "reasons": {}, "estimated_time": {},
            "highlight_nodes": [],
            "summary": "路径调整异常，请稍后重试。"
        }


# ============================================================
# 工作流4：实验指导（含双命令对照）
# ============================================================

LAB_PROMPT = """你是计算机网络实验指导专家。根据以下【拓扑信息】和学生问题，给出分步实验指导。

【拓扑信息】
{topology_description}

学生问题：{question}
使用平台：{platform}（pt=Cisco Packet Tracer, ensp=华为eNSP）

要求：
1. 先分析拓扑结构，再给出分步实验指导
2. 每步同时给出 Cisco({platform_is_cisco}) 和 华为({platform_is_huawei}) 命令
3. 每步给出验证命令（如 ping、show、display）
4. 如果学生拓扑中有错误，指出并给出修正

【事实约束 —— 必须严格遵守】
- 严格仅基于【拓扑信息】中显式提供的内容作答，不得臆测或编造未出现的协议、实验目标或设计缺陷。
- 若【拓扑信息】未提及某协议（如 OSPF、EIGRP、BGP、NAT、VLAN 划分等），不得假设其存在，也不得据此给出配置步骤。
- 学生问题若涉及本实验未覆盖的协议/技术，应明确说明"该实验未涉及此内容"，不要强行套用通用模板。
- 若信息不足以回答，如实说明"根据现有文件数据无法确认"，严禁编造。

请按 JSON 格式输出：
{{
  "answer": "整体分析回答",
  "steps": ["步骤1：...", "步骤2：...", "步骤3：..."],
  "cisco_commands": ["Cisco命令1", "Cisco命令2"],
  "huawei_commands": ["华为命令1", "华为命令2"],
  "verification": "ping 192.168.1.2"
}}
"""


def get_lab_guidance(topology_desc: str, question: str,
                      platform: str, image_base64: str = None) -> dict:
    """调用通义千问 → 实验指导"""
    prompt = LAB_PROMPT.format(
        topology_description=topology_desc,
        question=question,
        platform=platform,
        platform_is_cisco="Cisco Packet Tracer" if platform == "pt" else "华为 eNSP",
        platform_is_huawei="华为 eNSP" if platform == "ensp" else "Cisco Packet Tracer",
    )

    raw_text = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=QA_TIMEOUT,
        temperature=0.2
    )

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        return {
            "answer": result.get("answer", ""),
            "steps": result.get("steps", []),
            "cisco_commands": result.get("cisco_commands", []),
            "huawei_commands": result.get("huawei_commands", []),
            "verification": result.get("verification", ""),
            "corrections": result.get("corrections", []),
        }
    except:
        return {
            "answer": raw_text, "steps": [], "cisco_commands": [],
            "huawei_commands": [], "verification": "", "corrections": [],
        }


# ============================================================
# 工作流⑤：题目生成（V2 新增）
# ============================================================

QUIZ_GEN_PROMPT = """你是一位教育题目设计专家。请根据以下知识点生成高质量的练习题。

【知识点信息】
{knowledge_points}

【出题要求】
- 题型：{question_types}
- 数量：{count} 道
- 难度：{difficulty}
- 课程背景：{course_context}

【设计规范】
1. 题目需紧扣知识点，不超纲
2. 选择题4个选项，干扰项需合理（不能明显错误）
3. 填空题答案需唯一且明确
4. 判断题表述清晰无歧义
5. 简答题需给出评分要点
6. 每道题附带详细解析
7. 难度分布（mixed模式）：easy约30%、medium约50%、hard约20%

请严格按 JSON 格式输出（不要markdown标记）：
{{
  "questions": [
    {{
      "type": "choice",
      "stem": "题目题干",
      "options": ["A. 选项A", "B. 选项B", "C. 选项C", "D. 选项D"],
      "answer": "B",
      "analysis": "解析内容",
      "difficulty": "medium",
      "knowledge_point": "关联知识点名"
    }}
  ]
}}"""


def generate_quiz_questions(knowledge_points: str, question_types: str = "choice",
                              difficulty: str = "mixed", count: int = 5,
                              course_context: str = "") -> dict:
    """调用通义千问 → AI出题（内部函数，question_types为逗号分隔字符串）"""
    prompt = QUIZ_GEN_PROMPT.format(
        knowledge_points=knowledge_points,
        question_types=question_types,
        count=count,
        difficulty=difficulty,
        course_context=course_context or "无特定背景",
    )

    raw_text = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=30,
        temperature=0.5
    )

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        return {"questions": result.get("questions", [])}
    except:
        return {"questions": [], "raw": raw_text}


def generate_questions(knowledge_points: str, question_types: list[str],
                       difficulty: str = "mixed", count: int = 5,
                       course_context: str = "") -> dict:
    """
    AI生成题目 —— 符合设计文档4.5节签名
    输入：
      - knowledge_points: JSON格式知识点列表及描述
      - question_types: list[str]，如 ["choice", "fill_blank"]
      - difficulty: "easy"/"medium"/"hard"/"mixed"
      - count: 生成数量
      - course_context: 课程背景（可选）
    输出：{"questions": [...]}，每道题含 type/stem/options/answer/analysis 等字段
    """
    # 将 list 转为逗号分隔字符串，兼容内部函数
    qtypes_str = ",".join(question_types)
    return generate_quiz_questions(
        knowledge_points=knowledge_points,
        question_types=qtypes_str,
        difficulty=difficulty,
        count=count,
        course_context=course_context,
    )


# ============================================================
# 工作流⑥：AI批改（V2 新增）
# ============================================================

GRADE_PROMPT = """你是一位严谨的作业批改老师。请批改以下学生答案。

【题目信息】
类型：{question_type}
题干：{stem}
参考答案：{answer}
评分标准：{grading_rules}

【学生答案】
{student_answer}

请按 JSON 格式输出：
{{
  "is_correct": true,
  "score": 100,
  "feedback": "具体反馈（正确则肯定，错误则指出问题）",
  "suggestion": "学习建议（深入理解方向）"
}}

批改规则：
- 选择题/判断题：答案完全匹配则正确，否则错误
- 填空题：核心关键词匹配即可（模糊匹配），关键意思到位就算对
- 简答题：根据评分要点逐点给分，言之有理即可
"""


def _grade_answer_raw(question_type: str, stem: str, answer: str,
                      student_answer: str, grading_rules: str = "") -> dict:
    """AI批改底层实现 —— 接收独立字段，调用通义千问"""
    prompt = GRADE_PROMPT.format(
        question_type=question_type,
        stem=stem,
        answer=answer,
        grading_rules=grading_rules or "按标准答案判断",
        student_answer=student_answer,
    )

    raw_text = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=15,
        temperature=0.1
    )

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw_text)
        return {
            "is_correct": result.get("is_correct", False),
            "score": result.get("score", 0),
            "feedback": result.get("feedback", ""),
            "suggestion": result.get("suggestion", ""),
        }
    except:
        return {"is_correct": False, "score": 0, "feedback": raw_text, "suggestion": ""}


def grade_answer(question: str, student_answer: str,
                 grading_rules: str = "") -> dict:
    """
    AI批改 —— 符合设计文档4.6节签名
    输入：
      - question: 题目JSON字符串，含 type/stem/answer 字段
      - student_answer: 学生提交的答案文本
      - grading_rules: 评分规则（可选，如"简答题按点给分"）
    输出：{"is_correct": bool, "score": int, "feedback": str, "suggestion": str}
    """
    # 解析题目JSON，提取批改所需字段
    try:
        q = json.loads(question)
    except (json.JSONDecodeError, TypeError):
        return {
            "is_correct": False,
            "score": 0,
            "feedback": "题目数据解析失败，请检查题目格式",
            "suggestion": "",
        }

    # 兼容多种字段命名（type/题型, stem/题干/question, answer/答案/correct_answer）
    qtype = q.get("type", "") or q.get("question_type", "")
    qstem = q.get("stem", "") or q.get("question", "") or q.get("content", "")
    qanswer = q.get("answer", "") or q.get("correct_answer", "") or q.get("参考答案", "")

    return _grade_answer_raw(
        question_type=qtype,
        stem=qstem,
        answer=qanswer,
        student_answer=student_answer,
        grading_rules=grading_rules,
    )


# ============================================================
# 工作流⑦：学情分析（V2 新增）
# ============================================================

ANALYTICS_PROMPT = """你是一位教育数据分析专家。请根据以下数据生成学情分析报告。

【分析类型】{query_type}

【学生数据】
- 学生ID：{user_id}
- 课程ID：{course_id}
- 知识点标记状态：{marking_status}
- 做题记录（最近）：{submission_history}

请按 JSON 格式输出：

student_report（学生个人报告）：
{{
  "mastery_level": 0.75,
  "weak_points": [{{"node": "薄弱知识点名", "correct_rate": 0.4}}],
  "strengths": [{{"node": "优势知识点名", "correct_rate": 1.0}}],
  "study_advice": "针对性学习建议",
  "summary": "总体评价"
}}

teacher_analytics（教师班级分析）：
{{
  "class_mastery": 0.65,
  "weak_topics": ["薄弱知识点TOP5"],
  "student_ranking": [{{"user_id": 1, "username": "xx", "mastery": 0.8}}],
  "teaching_suggestion": "教学建议"
}}

teaching_suggestion（教学建议）：
{{
  "key_issues": ["需要重点关注的知识点"],
  "suggested_methods": ["建议教学方法"],
  "suggested_materials": ["建议教学材料"]
}}
"""


def analyze_learning(user_id: int = None, course_id: int = None,
                     submission_history: str = "", marking_status: str = "",
                     query_type: str = "student_report") -> dict:
    """调用通义千问 → 学情分析"""
    prompt = ANALYTICS_PROMPT.format(
        query_type=query_type,
        user_id=user_id or "N/A",
        course_id=course_id or "N/A",
        marking_status=marking_status or "暂无标记数据",
        submission_history=submission_history or "暂无做题记录",
    )

    raw_text = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=20,
        temperature=0.3
    )

    try:
        from utils.json_cleaner import clean_json
        return clean_json(raw_text)
    except:
        return {"summary": raw_text}


# ============================================================
# 工作流⑧：试卷生成（V2 新增）
# ============================================================

EXAM_GEN_PROMPT = """你是一位命题组专家。请根据以下要求生成一份试卷。

【试卷标题】{exam_title}
【知识点范围及权重】{knowledge_nodes}
【题型分布】{question_type_config}
【总分】{total_score}
【难度分布】{difficulty_config}
【题库不足时是否AI生成新题】{generate_new}

请严格按 JSON 格式输出：
{{
  "exam_title": "试卷标题",
  "total_score": 100,
  "questions": [
    {{
      "type": "choice",
      "stem": "题目题干",
      "options": ["A. ...", "B. ...", "C. ...", "D. ..."],
      "answer": "B",
      "score": 3,
      "knowledge_point": "关联知识点",
      "source": "from_bank 或 ai_generated",
      "analysis": "解析"
    }}
  ],
  "score_summary": {{
    "choice": {{"count": 10, "total": 30}},
    "fill_blank": {{"count": 5, "total": 20}},
    "true_false": {{"count": 5, "total": 10}},
    "short_answer": {{"count": 4, "total": 40}}
  }}
}}
"""


def generate_exam(knowledge_nodes: str, question_type_config: str,
                  total_score: int = 100, difficulty_config: str = "",
                  exam_title: str = "综合测试", generate_new: bool = True) -> dict:
    """调用通义千问 → AI组卷"""
    prompt = EXAM_GEN_PROMPT.format(
        exam_title=exam_title,
        knowledge_nodes=knowledge_nodes,
        question_type_config=question_type_config,
        total_score=total_score,
        difficulty_config=difficulty_config or '{"easy":0.3,"medium":0.5,"hard":0.2}',
        generate_new=str(generate_new).lower(),
    )

    raw_text = _call_qwen(
        messages=[{"role": "user", "content": prompt}],
        timeout=30,
        temperature=0.4
    )

    try:
        from utils.json_cleaner import clean_json
        return clean_json(raw_text)
    except:
        return {"exam_title": exam_title, "total_score": total_score,
                "questions": [], "score_summary": {}, "raw": raw_text}

# ============================================================
# V18: 相关追问推荐（轻量生成，失败不影响主链路）
# ============================================================
RELATED_QUESTIONS_PROMPT = """根据学生刚才的问题和你的回答，站在"计算机网络老师"的角度，推荐 3 个值得追问的进阶问题。

学生问题：{question}

你的回答（摘要）：
{answer_preview}

要求：
1. 必须是能让学生更深入理解该知识点的追问（如原理、对比、应用、易错点、实验）
2. 由浅入深排列，第 1 个最简单、第 3 个最有挑战
3. 每个问题不超过 30 字
4. 只输出 JSON 数组，如 ["追问1", "追问2", "追问3"]，不要任何其他文字"""


def _gen_related_questions(question: str, answer: str, timeout: float = 4.0) -> list:
    """生成最多 3 条相关追问；任何异常都返回空列表"""
    import re
    from utils.json_cleaner import clean_json

    preview = (answer or "").strip().replace("\n", " ")[:500]
    prompt = RELATED_QUESTIONS_PROMPT.format(question=question, answer_preview=preview)
    msgs = [{"role": "user", "content": prompt}]
    try:
        raw = _call_qwen(msgs, timeout=timeout, temperature=0.7, max_tokens=128)
    except Exception:
        return []
    try:
        data = clean_json(raw)
        if isinstance(data, list):
            items = [str(x).strip() for x in data]
        elif isinstance(data, dict):
            # 兼容 {"questions": [...]} / {"related": [...]}
            items = []
            for key in ("questions", "related", "related_questions", "追问"):
                if key in data and isinstance(data[key], list):
                    items = [str(x).strip() for x in data[key]]
                    break
        else:
            items = []
        out = []
        for it in items:
            it = re.sub(r'^\d+[.、)]\s*', '', it).strip(' \"\'')
            if it and it not in out:
                out.append(it)
            if len(out) >= 3:
                break
        return out
    except Exception:
        return []
