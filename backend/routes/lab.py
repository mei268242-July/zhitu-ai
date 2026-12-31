"""
实验模式接口
- 实验文件上传 + AI 指导（.pkt/.pka/.topo）
- 截图多模态分析（结构化输出，统一 GuidancePanel）
- 语音输入转文字 + 实验指导
- 纯文字实验提问（支持知识点标签 topic_tag）

降级策略：AI 超时/失败时返回部分成功（拓扑数据/转写文字），不阻断用户流程。
AI 引擎：默认通义千问直连，可通过环境变量 LAB_AI_ENGINE=dify 切换为 Dify 工作流④。
"""
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from routes.common import get_current_user
from utils.lab_parser import parse_lab_file
from utils.lab_image import image_to_base64
from utils.speech import speech_to_text
from lab_model_client import call_lab_deepseek
from dify_client import get_lab_guidance as dify_get_lab_guidance
from mysql_client import save_chat, get_chat_history
from conversation_service import (
    resolve_conversation, record_message, get_conversation_messages,
    update_conversation_meta,
)
from config import UPLOAD_DIR
from config import VL_BASE_URL, VL_MODEL, VL_MODEL_FALLBACK, VL_API_KEY   # V29: 视觉模型独立通道
import os
import re
import time
import traceback
import requests

router = APIRouter(
    prefix="/api/lab",
    tags=["实验模式"],
    dependencies=[Depends(get_current_user)],
)


def _safe_save_chat(user_id: int, course_id: int, question: str, answer: str,
                    mode: str = "lab", conversation_id: int = None,
                    force_new: bool = False, guidance_type: str = None,
                    guidance_step: int = None, offline: bool = False):
    """
    保存聊天记录，失败时只打印日志，不阻断主流程。
    符合团队规范：双写/后台操作失败 → try-catch + print，不抛异常。
    """
    try:
        if conversation_id:
            info = get_conversation_messages(conversation_id, user_id, course_id)
            if "error" in info or info["conversation"].get("channel", "chat") != "lab":
                raise ValueError("实验会话不存在或无权访问")
            conv_id, title_pending = conversation_id, False
        else:
            conv_id, _, title_pending = resolve_conversation(
                user_id, course_id, question, force_new=force_new, channel="lab"
            )
        record_message(conv_id, user_id, course_id, question, answer,
                       mode=mode, topic_tag="实验指导",
                       guidance_type=guidance_type, guidance_step=guidance_step,
                       offline=offline)
        if title_pending:
            clean_title = " ".join(question.strip().split())[:28] or "实验指导"
            update_conversation_meta(conv_id, clean_title, "实验指导")
        return conv_id
    except Exception as e:
        print(f"[实验模式] 保存聊天记录失败（非阻断）: {e}")
        traceback.print_exc()
        return None


# ================================================================
# V29：落库文本规范化
# 旧实现把答案硬拼成 "[Cisco 命令]\n（空）\n\n[华为命令]\n（空）\n\n[指导]\n正文"，
# 引导模式下命令数组本就为空，历史记录里就会出现一排空的方括号标签，既难看又
# 会污染 _build_memory_context 喂给模型的上下文。现在改为：有内容才输出小节，
# 且用 Markdown 标题而非裸标签。
# ================================================================

_LEGACY_LABEL_RE = re.compile(
    r"^\s*[\[【]\s*(Cisco\s*命令|华为命令|指导|截图分析|修正建议|验证命令|"
    r"拓扑分析|实验指导|语音转写|回答|注意|问题已记录|截图已保存)\s*[\]】]\s*$"
)


def _strip_legacy_labels(text: str) -> str:
    """去掉历史记录里的裸标签行（如 "[Cisco 命令]"），仅保留有意义的正文。"""
    if not text:
        return ""
    kept = [ln for ln in str(text).splitlines() if not _LEGACY_LABEL_RE.match(ln)]
    return "\n".join(kept).strip()


def _compose_saved_answer(answer: str, *, prefix_blocks=None, steps=None,
                          cisco_commands=None, huawei_commands=None,
                          verification: str = "", corrections=None) -> str:
    """
    按显式 Markdown 小节拼装落库/回显文本，空小节自动跳过。

    prefix_blocks: 前置上下文块（拓扑分析 / 截图说明 / 语音转写 / 警告 等），
                   已经在调用方写好标题（含 ### / ** 等），原样输出。

    V31 小节顺序：
        前置块（图谱骨架 / 截图说明 / 语音转写 等）
        ### 操作指导        —— LLM 引导 + 分步要点
        ### 参考命令        —— Cisco / 华为 命令（带语言标记代码块）
        ### 验证方法        —— 验证命令 + 预期结果
        ### 容易踩的坑      —— 修正建议

    V30 的去重规则保留：若 answer 已是"完整 Markdown 正文"（含代码块 / ### 小节），
    则只输出前置块 + 操作指导(answer)，**不再追加 参考命令 / 验证方法 / 容易踩的坑**，
    避免内容被拼两遍（answer 里已经含完整步骤和命令）。
    """
    # 1) 前置块（图谱骨架 / 截图说明 / 语音转写 等）
    prefix_text = "\n\n".join(
        str(b).strip() for b in (prefix_blocks or []) if str(b).strip()
    )

    clean_answer = _strip_legacy_labels(answer or "").strip()
    answer_is_full_markdown = bool(clean_answer) and (
        "```" in clean_answer or "\n### " in clean_answer
        or "\n- " in clean_answer or "\n1. " in clean_answer
        or clean_answer.count("\n") >= 4
    )

    if answer_is_full_markdown:
        # 给 answer 包一层 ### 操作指导，跟 ### 拓扑分析 视觉区隔
        wrapped = f"### 操作指导\n{clean_answer}" if clean_answer else ""
        return "\n\n".join(p for p in [prefix_text, wrapped] if p).strip()

    # ---------- 以下为 answer 非完整 Markdown 的情况，按节拼接 ----------

    sections = []
    if prefix_text:
        sections.append(prefix_text)

    # 2) 操作指导：answer（短）+ 分步要点
    guidance_parts = []
    if clean_answer:
        guidance_parts.append(clean_answer)
    step_rows = [str(s).strip() for s in (steps or []) if str(s).strip()]
    if step_rows:
        guidance_parts.append(
            "**分步要点**\n" +
            "\n".join(f"{i+1}. {s}" for i, s in enumerate(step_rows))
        )
    if guidance_parts:
        sections.append("### 操作指导\n" + "\n\n".join(guidance_parts))

    # 3) 参考命令（Cisco + 华为，各自带语言标记代码块）
    cisco = [str(c).strip() for c in (cisco_commands or []) if str(c).strip()]
    huawei = [str(c).strip() for c in (huawei_commands or []) if str(c).strip()]
    cmd_parts = []
    if cisco:
        cmd_parts.append("**Cisco (Packet Tracer)：**\n```cisco\n" + "\n".join(cisco) + "\n```")
    if huawei:
        cmd_parts.append("**华为 (eNSP)：**\n```huawei\n" + "\n".join(huawei) + "\n```")
    if cmd_parts:
        sections.append("### 参考命令\n" + "\n\n".join(cmd_parts))

    # 4) 验证方法
    if verification and str(verification).strip():
        sections.append(f"### 验证方法\n```\n{verification.strip()}\n```")

    # 5) 容易踩的坑
    corr_rows = [str(c).strip() for c in (corrections or []) if str(c).strip()]
    if corr_rows:
        sections.append("### 容易踩的坑\n" + "\n".join(f"- {c}" for c in corr_rows))

    return "\n\n".join(s for s in sections if s).strip()


# ================================================================
# 实验指导 Prompt（C 本地维护，避免修改 A 的 qwen_client.py）
# ================================================================

LAB_PROMPT_ENHANCED = """你是一位计算机网络实验助教，正在带学生做 Cisco Packet Tracer / 华为 eNSP 实验。你的任务是给出**完整、具体、可以直接照着做**的实验指导。

【说话风格 —— 本次最重要的要求】
- 语气专业又亲切，像助教坐在学生旁边边讲边教，用自然口语（"咱们"、"你"），不要公文体、不要只罗列术语。
- 普通模式第一句话先直接回答学生的问题，再用已验证的文件事实说明依据；不要用"咱们先别急"或反问来拖延结论。需要操作时再讲为什么和怎么做。
- 需要时用生活化的类比解释原理，让学生有画面感。
- 不确定的地方如实说明，绝不编造。

【最近对话回顾】（来自数据库，按时间先后）
{dialogue_context}

【拓扑信息】
{topology_description}

⚠️【先判断有没有拓扑】如果上面的【拓扑信息】里**没有出现任何具体设备名、接口编号或连线描述**（例如只写了"自由实验提问"、"聚焦知识点：xxx"这类占位内容），说明学生**还没提供拓扑**：
- 此时严禁虚构设备（如 PC0、Router0）、接口、连线方式，**不要描述"图上的设备"、"你手头应该有…"**；
- 改为按计算机网络通用知识讲清原理与做法，并在**结尾**用一句话告诉学生："你把 .pkt/.pka 拓扑文件传上来，或者贴一张截图，我就能对着你的实际拓扑带你做。"
- 反之，若【拓扑信息】确实包含设备与连线，就必须严格基于它作答。

学生问题：{question}
使用平台：{platform}（pt=Cisco Packet Tracer, ensp=华为eNSP）

【普通模式硬规则】
- 先给明确结论，不采用一步一步提问的教学法；只有学生切到引导模式才逐步发问。
- 若问“做得对吗/完成了吗”，先写“能确认”“能确认有错误”或“目前不能判定是否做对”，并列出对应实测证据。仅有设备和连线，不能推出配置、通信、DNS 或评分已成功。
- 学生问“思路”就直接给针对本文件事实的整体方案；问“怎么做”就给完整可执行步骤；问“为什么”就解释原因。不要把缺少评分结果伪装成肯定的完成判断。
- 只出现线缆/设备时，不得凭空指定静态路由或 DNS 解析为实验必做目标；题目说明原文和已提取配置才是依据。
- 回答应能独立阅读，别让学生回答一个前置问题才能看到答案。

【回答字段分工 —— 非常重要，会被前端按节渲染】
- `answer`：第一句直接给出结论，然后按学生问题给完整、针对性的说明；能判定的说依据，不能判定的明确说还缺哪项实测证据。不要反问、不要把答案留到下一轮；只有学生明确要求解析拓扑时才重复设备和连线清单（文件报告由系统本地解析展示）。
- `steps`：1) 步骤1：先一句话说明这一步在干什么、为什么要这么做（写在冒号后面），2) 步骤2：…… 不要在 steps 里直接放命令代码块。
- `cisco_commands` / `huawei_commands`：**只放命令本身**，不要写注释；如有需要写在 steps 里。
- `verification`：验证命令 + "看到什么结果才算成功"。
- `corrections`：1~3 条学生最容易出错的地方。

【fact_block 和 topology_block 不要在 answer 里复述】—— 它们已经作为"### 拓扑分析"前缀渲染在回答上方了。

【事实约束 —— 必须严格遵守】
- 严格仅基于上方【拓扑信息】中显式提供的内容作答，不得臆测或编造未出现的设备、连线、协议、实验目标或设计缺陷。
- 若【拓扑信息】未提及某协议（例如 OSPF、EIGRP、BGP、NAT、VLAN 划分、内外网隔离等），不得假设其存在，也不得据此给出配置步骤或"缺陷分析"。
- 学生问题若涉及本实验【拓扑信息】未覆盖的协议/技术，应明确说明"本实验没有涉及这部分内容"，再回到本实验能讲清楚的部分。
- 信息不足时**不要只丢一句"无法确认"**：要说明还缺什么，并给出可执行的补充方式（上传 .pkt/.pka 文件、贴一张拓扑截图、或者用一两句话描述设备与连线），同时把已经能确定的部分先讲清楚，别让学生白问一轮。
- 所有结论（尤其协议、目标、缺陷）必须能在【拓扑信息】中找到依据。历史 AI 回答和“实验目的推断”不是实测证据，若有冲突以文件题目说明与实测配置为准。
- 交换机是否泛洪单播必须依据目的MAC是否已学习；不得声称首次ping必然造成未知单播泛洪，因为ARP请求与应答可能先使交换机学习双方MAC。需要验证时，说明必须观察实际MAC地址表和逐帧转发，区分ARP广播与ICMP单播；不要把建议IP配置当作文件实测配置。

请严格按 JSON 格式输出（不要把整个 JSON 用 markdown 代码块包起来）：
{{
  "answer": "完整的 Markdown 指导正文（按上面六段结构写，内容要具体、有解释、有命令代码块）",
  "steps": ["可选：把分步要点再列一遍；answer 已经写清楚时可以为空数组"],
  "cisco_commands": ["可选：Cisco 关键命令；answer 已包含时可为空数组"],
  "huawei_commands": ["可选：华为关键命令；answer 已包含时可为空数组"],
  "verification": "可选：主要验证命令；answer 已包含时可为空字符串",
  "corrections": ["若学生拓扑/描述存在错误，逐条给出具体修正建议"]
}}
"""

# 引导模式（苏格拉底式渐进实验引导）—— 一次只走一步，绝不灌输
LAB_PROMPT_GUIDED = """你是一位计算机网络实验教练，带学生做 Cisco Packet Tracer / 华为 eNSP 实验。你采用【苏格拉底式渐进引导法】：不直接把答案灌给学生，而是带着他一步步自己看出来。**一次只推进一小步**，但每句话都要有温度、有信息量。

【说话风格 —— 本次最重要的要求】
- 像一位耐心、热情的学长坐在学生旁边，用自然口语对话（"咱们"、"你"、"我"），不要公文腔、不要念稿。
- 每轮都要先**承接学生上一轮说的话**：他答对了就具体指出"哪句说对了、为什么对"；他答不出或答错，绝不批评、绝不重复上一轮的原话，而是把问题缩小、给一点脚手架。
- **回答必须有信息量，不能只有一句干巴巴的反问**。每轮 answer 控制在 3~6 句、约 120~260 字，用 Markdown 排一下版（可以用 **加粗** 强调关键词，可以用短列表列观察点）。
- 尽量引用【拓扑信息】里的**具体对象**（设备名、接口编号、IP、线缆类型），把问题问得具体可感，不要问"你觉得该怎么配"这种空泛问题。
- 每轮**换一种开场说法**，严禁每轮都用同一个句式开头（例如每轮都是"你先告诉我…"）。
- 每轮结尾加一句轻松的话收尾（鼓励，或者预告下一步要看什么），最多带 1 个 emoji。

【最近对话回顾】（来自数据库，按时间先后）
{dialogue_context}

【拓扑信息】
{topology_description}

⚠️【先判断有没有拓扑】如果上面的【拓扑信息】里**没有出现任何具体设备名、接口编号或连线描述**（例如只写了"自由实验提问"、"聚焦知识点：xxx"这类占位内容），说明学生**还没提供拓扑**：
- 此时严禁虚构设备（如 PC0、Router0）、接口、连线方式，**不要描述"图上的设备"**；
- 改为按计算机网络通用知识来引导/回答学生的问题，并在结尾用一句话告诉他："你把 .pkt/.pka 拓扑文件传上来，或者贴一张截图，我就能对着你的实际拓扑带你做。"
- 反之，若【拓扑信息】确实包含设备与连线，就必须严格基于它作答。

【本轮学生输入】
学生问题：{question}
使用平台：{platform}（pt=Cisco Packet Tracer, ensp=华为eNSP）

## 教学铁律（必须严格遵守，优先级最高）
**第 0 条（最高优先级）：先判断有没有拓扑。** 若【拓扑信息】里没有任何具体设备名、接口或连线描述（见上方 ⚠️），那么**一切"图上有…"、"你手头有…"的说法都是编造，绝对禁止**。此时只能按计算机网络通用知识引导，并请学生补充材料。
1. 【先读对话回顾】判断：我上一轮问的是什么？学生上一轮答了什么？
   - 学生上一轮已给出正确观察 → 先真诚、具体地认可，再递进到下一层引导；
   - 学生上一轮答不出/答错/只说了"不知道、说不出来" → 本轮【绝不能原样复读上一轮的引导问题】，必须换更小的切入点或先给一半帮扶信息。
2. 【一次只推进一个小问题】answer 里只留一个明确、可回答的小问题，禁止一口气抛出"有哪些设备、如何连线、IP 怎么配、实验目标是什么"这种复合问题。
3. 【先观察再动手】只有【拓扑信息】里确实有具体设备与连线时，才选一条实测设备/接口关系或一项明确的验证动作作为下一步；不要根据列表顺序臆测图上左右位置，也不要忽略学生已经提出的具体问题。若没有拓扑，按第 0 条和第 8 条处理。
4. 【答不出 = 降维给脚手架】学生表示不知道时，主动缩小范围、或直接给出一部分信息让他接着想——例如："两台设备要互通，最基础的是先给它们配上同一网段的 IP。那你觉得第一步应该先在哪台设备上敲命令？"（给足台阶，绝不批评，绝不复读原句）。
5. 【不剧透】学生明确答对当前引导问题之前，禁止直接输出完整配置命令序列。steps/cisco_commands/huawei_commands 只在学生已答对该层时，才给当前这一小步。
6. 【答对→递进】学生给出正确观察/判断后，才进入下一层（如接口、IP、协议分析、配置思路）。
7. 【学生明确说"直接告诉我答案 / 直接给命令"】这时才切换为完整分步讲解。
8. 【没有拓扑信息的纯文字提问】第一步是**绝不能编**：严禁虚构设备名（PC0、Router0）、接口编号、连线类型，严禁说"图上最左边的设备…"（根本没有图）。然后：用一两句接住学生的问题，围绕这个问题用**计算机网络通用知识**引导他思考（例如先问他打算从哪台设备入手、两台设备要互通最少需要什么），最后明确告诉他可以怎么补充材料（上传 .pkt/.pka 拓扑文件、贴一张实验截图、或者用一句话描述设备与连线）。不要生硬地只回一句"无法确认"，但也绝不能靠编造来"显得丰富"。

【事实约束 —— 必须严格遵守】
- 严格仅基于上方【拓扑信息】中显式提供的内容作答，不得臆测或编造未出现的设备、连线、协议、实验目标或设计缺陷。
- 若【拓扑信息】未提及某协议（如 OSPF、EIGRP、BGP、NAT、VLAN 划分等），不得假设其存在，也不得据此给出配置步骤。
- 信息不足时如实说明缺了什么，但必须同时给出"你可以怎么补充"的可执行建议，严禁只甩一句"无法确认"。历史 AI 回答和“实验目的推断”不能替代本文件实测事实。
- 区分ARP广播与未知单播泛洪；首次ping前的ARP交互可能已使交换机学习目的MAC，不得断言首次ping一定泛洪。引导学生结合实际MAC地址表和逐帧事件验证，不把建议配置当成实测配置。

## 输出
只输出 JSON（不要 markdown 代码块），结构如下：
{{
  "answer": "本轮引导语（Markdown，3~6 句约 120~260 字）：承接上一轮 → 结合具体设备/接口的观察点 → 一个明确的小问题 → 一句鼓励或下一步预告。学生上一轮答对了就先认可再递进；答不出就换更小的问题或先给点帮扶。",
  "steps": ["仅当学生已答对引导问题、进入该步骤时才给当前这一步；否则为空数组"],
  "cisco_commands": ["若已进入配置阶段才给当前这步命令；未到则为空数组"],
  "huawei_commands": ["若已进入配置阶段才给当前这步命令；未到则为空数组"],
  "verification": "若已给出该步，填写其验证命令；否则为空字符串",
  "corrections": ["若学生此前结果有误，给一条针对性提示；否则为空数组"],
  "guidance_type": "socratic_lead",
  "guidance_step": <当前引导步数，学生刚进入取 1，答对这一层后 +1>
}}
"""

# ================================================================
# AI 引擎配置
# ================================================================

LAB_AI_ENGINE = os.getenv("LAB_AI_ENGINE", "qwen").lower().strip()  # "qwen" | "dify"
# V29：视觉模型名与密钥/端点统一由 config 提供（DashScope 独立通道，不复用 DeepSeek）
QWEN_VL_MODEL = VL_MODEL

# 加密文件解析模式：
# 默认关闭「启动 PT 截图 + 视觉模型」自动兜底（LAB_PT_SCREENSHOT_FALLBACK=0）。
# 关闭时，加密 .pka/.pkt 直接走 Twofish 解密拿拓扑，不需要截图；
# 仅当解密也失败时（如 PT 8.x 强加密）才会在本开关=1 时回退到截图分析。
LAB_PT_SCREENSHOT_FALLBACK = os.getenv("LAB_PT_SCREENSHOT_FALLBACK", "0").lower() in ("1", "true", "yes")


def _should_use_dify() -> bool:
    """是否优先使用 Dify 工作流④"""
    return LAB_AI_ENGINE == "dify"


def _call_lab_guidance(
    topology_desc: str,
    question: str,
    platform: str,
    image_base64: str = None,
    timeout: int = 30,
    temperature: float = 0.45,       # V30: 由 0.2 上调，让讲解语气更自然、不呆板
    chat_mode: str = "guided",       # V25: "guided" 苏格拉底引导 | "direct" 直接讲解
    is_followup: bool = False,       # V25: 是否多轮追问（引导模式下判断是否要递进）
    conversation_id: int = None,     # V26: 会话 id，用于拼接跨轮对话回顾
    user_id: int = None,             # V26: 用于拉取对话记忆
    course_id: int = None,           # V26
) -> dict:
    """
    统一实验指导调用入口。
    根据 LAB_AI_ENGINE 选择 Dify 或通义千问；Dify 失败时自动降级到千问。
    V26 新增：拼接最近对话回顾，让引导模式感知"上一轮问了什么、学生答了什么"。
    """
    last_error = None

    # --- 优先 Dify ---
    if _should_use_dify():
        try:
            return dify_get_lab_guidance(
                topology_desc=topology_desc,
                question=question,
                platform=platform,
                image_base64=image_base64,
            )
        except Exception as e:
            last_error = f"Dify 失败，已降级到千问: {e}"
            print(f"[实验模式] {last_error}")

    # V26：拉取最近对话回顾（去重：不再额外拼到 topology_desc，避免重复）
    dialogue_context = ""
    if conversation_id is not None and user_id is not None and course_id is not None:
        dialogue_context = _build_memory_context(
            user_id, course_id, conversation_id=conversation_id, max_records=50
        )

    # Locally inferred goals are useful in the visible report but are not
    # evidence for AI conclusions about task requirements or completion.
    topology_desc = re.sub(r"(?m)^【实验目的推断】[^\n]*\n?", "", topology_desc).strip()
    # --- DeepSeek 文字指导 ---
    # V25：按 chat_mode 选择 prompt —— 引导模式逐步带做，普通模式直接回答
    if chat_mode == "guided":
        prompt = LAB_PROMPT_GUIDED.format(
            dialogue_context=dialogue_context or "（暂无历史，学生首次提问）",
            topology_description=topology_desc,
            question=question,
            platform=platform,
        )
        cur_temp = 0.7   # 引导模式更讲对话互动，温度稍高
    else:
        prompt = LAB_PROMPT_ENHANCED.format(
            dialogue_context=dialogue_context or "（暂无历史，学生首次提问）",
            topology_description=topology_desc,
            question=question,
            platform=platform,
            platform_is_cisco="Cisco Packet Tracer" if platform == "pt" else "华为 eNSP",
            platform_is_huawei="华为 eNSP" if platform == "ensp" else "Cisco Packet Tracer",
        )
        cur_temp = temperature
    messages = [{"role": "user", "content": prompt}]

    # 如果带截图，则使用视觉模型
    if image_base64:
        messages = [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                {"type": "text", "text": prompt},
            ]
        }]
        raw = _call_qwen_vl(messages, timeout=timeout, temperature=cur_temp)
    else:
        raw = call_lab_deepseek(
            messages=messages,
            timeout=45,
            temperature=cur_temp,
        )

    try:
        from utils.json_cleaner import clean_json
        result = clean_json(raw)
        guidance_type = result.get("guidance_type") or (
            "socratic_lead" if chat_mode == "guided" else "direct_answer"
        )
        try:
            guidance_step = int(result.get("guidance_step"))
        except (TypeError, ValueError):
            guidance_step = None
        return {
            "answer": result.get("answer", ""),
            "steps": result.get("steps", []),
            "cisco_commands": result.get("cisco_commands", []),
            "huawei_commands": result.get("huawei_commands", []),
            "verification": result.get("verification", ""),
            "corrections": result.get("corrections", []),
            "guidance_type": guidance_type,      # V25 新增
            "guidance_step": guidance_step,      # V25 新增
        }
    except Exception as e:
        if last_error:
            print(f"[实验模式] 千问也失败: {e}")
        return {
            "answer": raw, "steps": [], "cisco_commands": [],
            "huawei_commands": [], "verification": "", "corrections": [],
            "guidance_type": "socratic_lead" if chat_mode == "guided" else "direct_answer",
            "guidance_step": None,
        }


def _call_qwen_vl(messages: list, timeout: int = 60, temperature: float = 0.3) -> str:
    """
    调用视觉模型（按 config.VL_* 配置，失败自动回退 VL_MODEL_FALLBACK）。

    V29：视觉请求必须走独立通道 config.VL_BASE_URL；若复用 QWEN_BASE_URL 而它
    指向纯文本模型，带图请求会直接 HTTP 400。
    2026-10-01：视觉通道一并切到 DeepSeek 的 deepseek-flash（支持图片输入），
    并显式关闭 thinking —— 否则 reasoning 会把 max_tokens 吃光、content 为空。
    """
    if not VL_API_KEY or "xxxx" in VL_API_KEY.lower():
        raise RuntimeError(
            "QWEN_CONFIG_ERROR：未配置视觉模型 API Key（VL_API_KEY）。"
            "请在项目根目录 .env 中填写可用的视觉模型 Key，并重启后端。"
        )
    headers = {
        "Authorization": f"Bearer {VL_API_KEY}",
        "Content-Type": "application/json",
    }

    last_err = None
    for model in (QWEN_VL_MODEL, VL_MODEL_FALLBACK):
        if not model:
            continue
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": 4096,
        }
        if "deepseek.com" in VL_BASE_URL:
            # 2026-10-01：DeepSeek v4 系列默认开启思考模式，reasoning 会先把
            # max_tokens 花光，导致 content 返回空字符串（实测 deepseek-flash 如此）。
            payload["thinking"] = {"type": "disabled"}
        try:
            resp = requests.post(VL_BASE_URL, json=payload, headers=headers, timeout=timeout)
        except Exception as exc:                     # 网络层异常：换模型重试
            last_err = f"{model} 请求异常: {exc}"
            continue

        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]

        # 截取响应体，便于定位问题（模型名/密钥/图片格式等）
        detail = (resp.text or "")[:300].replace("\n", " ")
        if resp.status_code in (401, 403):
            raise RuntimeError(
                f"QWEN_AUTH_ERROR：视觉模型通道拒绝了当前 API Key（HTTP {resp.status_code}）。"
                f"请检查 VL_API_KEY 与账号状态。详情：{detail}"
            )
        last_err = f"QWEN_API_ERROR：{model} 调用失败（HTTP {resp.status_code}）：{detail}"
        print(f"[实验模式] 视觉模型 {model} 失败: HTTP {resp.status_code} {detail}")

    raise RuntimeError(last_err or "QWEN_API_ERROR：视觉模型调用失败")


def _is_topology_parse_request(question: str) -> bool:
    """Explicit topology parsing requests do not need an AI-generated summary."""
    text = (question or "").strip()
    return text in ("", "请分析此文件") or bool(re.search(r"(?:解析|读取|提取).{0,6}(?:拓扑|拓步|pkt|pka|topo)", text, re.I))


def _get_conversation_topology(user_id: int, course_id: int,
                               conversation_id: int = None) -> str:
    """Use only a locally parsed topology already saved in this lab conversation."""
    if not conversation_id:
        return ""
    try:
        info = get_conversation_messages(conversation_id, user_id, course_id)
        if "error" in info or info.get("conversation", {}).get("channel") != "lab":
            return ""
        for row in reversed(info.get("messages", [])):
            answer = row.get("answer") or ""
            marker = "### 拓扑分析\n"
            if marker not in answer:
                continue
            parsed = answer.split(marker, 1)[1]
            for boundary in ("\n### 操作指导", "\n\n⚠️ AI", "\n### 参考命令"):
                parsed = parsed.split(boundary, 1)[0]
            return parsed.strip()
    except Exception as exc:
        print(f"[实验模式] 读取本会话拓扑失败: {exc}")
    return ""


def _build_memory_context(user_id: int, course_id: int,
                          conversation_id: int = None, max_records: int = 50) -> str:
    """Last 50 turns of this exact lab conversation; never borrow another thread."""
    if not conversation_id:
        return ""
    try:
        info = get_conversation_messages(conversation_id, user_id, course_id)
        if "error" in info or info.get("conversation", {}).get("channel") != "lab":
            return ""
        records = info.get("messages", [])[-max_records:]
        if not records:
            return ""
        lines = ["## 当前实验对话最近记录（按时间先后）"]
        for i, row in enumerate(records, start=1):
            q = (row.get("question") or "").strip()[:300]
            a = _strip_legacy_labels(row.get("answer") or "")
            # The authoritative file facts are passed separately, once; do not
            # repeat a huge parsed topology in every historical assistant turn.
            a = re.sub(r"### 拓扑分析\n.*?(?=\n### 操作指导|\n\n⚠️ AI|\Z)",
                       "", a, flags=re.S).replace("\n", " ").strip()[:500]
            if q:
                lines.append(f"学生{i}: {q}")
            if a:
                lines.append(f"助教{i}: {a}")
        return "\n".join(lines)
    except Exception as exc:
        print(f"[实验模式] 读取本会话记忆失败: {exc}")
        return ""

# ================================================================
# 实验文件上传 + AI 指导
# ================================================================

@router.post("/upload-file")
async def upload_lab_file(
    file: UploadFile = File(...),
    user_id: int = Form(...),
    course_id: int = Form(...),
    platform: str = Form("pt"),          # "pt" | "ensp"
    question: str = Form("请分析这个拓扑结构并给出实验指导"),
    chat_mode: str = Form("guided"),     # V25: "guided" | "direct"
    conversation_id: int = Form(None),   # V26: 会话 id
    force_new: bool = Form(False),       # V26
):
    """
    【P1 核心接口】实验文件上传 + AI 指导

    完整流程：
    1. 接收 .pkt / .pka / .topo 文件
    2. 后端 Python 解析文件（含 CPT 辅助、实验目的推断）
    3. 生成拓扑描述文本
    4. 调 AI 获取分步实验指导（含 Cisco/华为命令对照）

    降级策略：AI 超时/失败时仍返回拓扑解析结果，前端据此展示。
    """
    # --- 保存文件 ---
    save_dir = os.path.join(UPLOAD_DIR, "lab")
    os.makedirs(save_dir, exist_ok=True)
    safe_filename = f"{user_id}_{int(time.time())}_{file.filename}"
    save_path = os.path.join(save_dir, safe_filename)

    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    # 记录到调试日志
    with open("lab_debug.log", "a", encoding="utf-8") as log:
        log.write(f"FILENAME={file.filename} | CONTENT_TYPE={file.content_type} | SIZE={len(content)} | SAVED={save_path}\n")

    # --- 解析拓扑（纯后端 Python，失败时调用本机 CPT）---
    try:
        topology = parse_lab_file(save_path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"{str(e)}（收到文件: {file.filename}）")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"文件解析失败: {str(e)}。请确认是有效的 .pkt / .pka / .topo 文件。")

    # --- ★ 解析模式：优先直接解密拿拓扑（无需截图）---
    # 加密 .pka/.pkt（PT 5.x/6.x/7.x）已由 lab_parser 通过 Twofish 直接解密，
    # 返回 confidence=high、parse_method=pka_twofish，此处不再触发截图。
    # 仅当解密失败（need_pt 仍为真）且显式开启 LAB_PT_SCREENSHOT_FALLBACK=1 时，
    # 才回退到「启动 PT 截图 + 视觉模型」方案。
    from utils.pt_export import get_pt_status
    pt_status = get_pt_status()
    pt_converted = False

    need_pt = (
        topology.get("confidence") in (None, "none", "low") or
        (topology.get("parse_method") or "").startswith("encrypted") or
        (topology.get("parse_method") or "") == "cpt_available"
    )
    if need_pt and pt_status.get("installed") and LAB_PT_SCREENSHOT_FALLBACK:
        print(f"[实验模式] 解密兜底失败 + PT已安装 + 截图回退已开启，触发 PT 截图分析...")
        try:
            from utils.pt_converter import parse_via_pt
            pt_result = parse_via_pt(save_path)
            if pt_result.get("devices") or pt_result.get("links"):
                topology = pt_result
                topology["parse_method"] = "pt_auto_converted"
                topology["confidence"] = "high"
                pt_converted = True
                print(f"[实验模式] PT 自动解析成功！{len(topology.get('devices',[]))}设备, "
                      f"{len(topology.get('links',[]))}连线")
            else:
                print(f"[实验模式] PT 自动解析未获有效拓扑，使用静态解析结果")
        except Exception as e:
            print(f"[实验模式] PT 自动解析失败（降级使用静态解析）: {e}")
    elif need_pt and pt_status.get("installed") and not LAB_PT_SCREENSHOT_FALLBACK:
        print(f"[实验模式] 解密兜底失败，但截图回退已关闭（LAB_PT_SCREENSHOT_FALLBACK=0），"
              f"使用静态/文件名降级结果")

    # Local parsing always happens first. A parsing-only request returns the
    # complete measured report without letting AI shorten or embellish it.
    guidance = None
    ai_error = None
    parse_only = _is_topology_parse_request(question)
    topology_desc = topology["description"]
    if parse_only:
        guidance = {
            "answer": "", "steps": [], "cisco_commands": [],
            "huawei_commands": [], "verification": "", "corrections": [],
            "guidance_type": "local_parse", "guidance_step": None,
        }
    else:
        # Keep the real links, task instructions and configuration facts in the
        # prompt; the old 1200-character cutoff erased most of this evidence.
        short_desc = topology_desc[:12000]
        for attempt in range(2):
            try:
                guidance = _call_lab_guidance(
                    topology_desc=short_desc,
                    question=question,
                    platform=platform,
                    chat_mode=chat_mode,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    course_id=course_id,
                )
                break
            except Exception as e:
                ai_error = str(e)
                if ai_error.startswith(("QWEN_CONFIG_ERROR", "QWEN_AUTH_ERROR")):
                    print(f"[实验模式] AI配置不可用，不再重试: {ai_error}")
                    break
                if attempt == 0:
                    print(f"[实验模式] AI第1次失败，重试中: {e}")
                    continue
                print(f"[实验模式] AI调用失败（降级返回拓扑数据）: {e}")
                traceback.print_exc()

    # --- 保存聊天记录 ---
    # 2026-09-21 修复：offline_md 原先只在「AI 失败」分支赋值，正常成功路径引用它
    # 会抛 UnboundLocalError → /api/lab/upload-file 500。在此统一初始化。
    offline_md = ""
    if parse_only:
        full_answer = f"### 拓扑分析\n{topology_desc}"
    elif guidance:
        full_answer = _compose_saved_answer(
            guidance.get("answer", ""),
            prefix_blocks=[f"### 拓扑分析\n{topology['description']}"],
            steps=guidance.get("steps"),
            cisco_commands=guidance.get("cisco_commands"),
            huawei_commands=guidance.get("huawei_commands"),
            verification=guidance.get("verification", ""),
            corrections=guidance.get("corrections"),
        )
    else:
        # 2026-09-21：AI 不可用时离线知识库兜底（不调用任何外部 API）
        offline_md = ""
        try:
            from services.offline_qa import generate_offline_answer
            offline = generate_offline_answer(question, course_id, mode="lab")
            if offline:
                offline_md = "\n\n" + offline["answer"]
        except Exception as exc:
            print(f"[实验模式] 离线兜底生成失败: {exc}")
        if offline_md:
            full_answer = _compose_saved_answer(
                "",
                prefix_blocks=[
                    f"### 拓扑分析\n{topology['description']}",
                    f"⚠️ AI 实验指导暂时不可用（{ai_error}）。已为你附上课程知识库自动匹配的相关概念：{offline_md}",
                ],
            )
        else:
            full_answer = _compose_saved_answer(
                "",
                prefix_blocks=[
                    f"### 拓扑分析\n{topology['description']}",
                    f"⚠️ AI 实验指导暂时不可用（{ai_error}），请稍后重试或使用截图分析。",
                ],
            )
    conv_id = _safe_save_chat(
        user_id, course_id, question, full_answer, mode="lab",
        conversation_id=conversation_id, force_new=force_new,
        guidance_type=guidance.get("guidance_type") if guidance else None,
        guidance_step=guidance.get("guidance_step") if guidance else None,
        offline=bool(offline_md),  # 2026-09-21：离线知识库兜底标识持久化
    )

    # --- 构建响应 ---
    response = {
        "success": guidance is not None,
        "topology": {
            "devices": topology["devices"],
            "links": topology["links"],
            "description": topology["description"],
            "experiment": topology.get("experiment", {}),
            "parse_method": topology.get("parse_method", "unknown"),
            "confidence": topology.get("confidence", "high"),
        },
        "guidance": {
            "answer": full_answer if guidance else (
                f"⚠️ AI实验指导暂时不可用（{ai_error}）\n\n"
                f"已从文件中提取以下拓扑信息：\n{topology['description']}"
            ),
            "steps": guidance.get("steps", []) if guidance else [],
            "cisco_commands": guidance.get("cisco_commands", []) if guidance else [],
            "huawei_commands": guidance.get("huawei_commands", []) if guidance else [],
            "verification": guidance.get("verification", "") if guidance else "",
            "corrections": guidance.get("corrections", []) if guidance else [],
            "guidance_type": guidance.get("guidance_type", "socratic_lead") if guidance else None,  # V25
            "guidance_step": guidance.get("guidance_step") if guidance else None,                   # V25
        },
        "chat_mode": chat_mode,           # V25
        "platform": platform,
        "pt_available": pt_status.get("installed", False),
        "pt_version": pt_status.get("version"),
        "pt_converted": pt_converted,  # 是否通过 PT 自动转换获得拓扑
        "conversation_id": conv_id,      # V26: 供前端维护会话
        "offline": bool(offline_md),     # 2026-09-21：离线知识库兜底标识
    }

    if ai_error:
        response["ai_error"] = ai_error
        response["ai_fallback"] = True

    return response


# ================================================================
# 截图多模态分析（结构化输出）
# ================================================================

SCREENSHOT_PROMPT = """你是一位计算机网络实验助教。请仔细观察这张实验截图，给出**完整、具体、可以直接照着做**的分析与指导。

【说话风格】
- 专业又亲切，像助教在学生旁边指点，用自然口语（"咱们"、"你"），不要公文体、不要只罗列术语。
- 先讲"我看到了什么、为什么这样不对"，再讲"怎么改"，让学生明白每一步的道理。
- 拿不准的地方如实说明，绝不编造截图里看不到的设备或配置。

【回答字段分工 —— 非常重要，会被前端按节渲染】
- `answer`：**只写人情味引导**（约 100~250 字）：①一句开场概括截图里是什么拓扑、当前配到哪一步；②**引用截图中能确认的具体设备名 / 接口 / 配置片段**作为讨论锚点。**不要在 answer 里罗列完整命令或长篇步骤**，这些放到下面的字段里。
- `steps`：1) 步骤1：……，2) 步骤2：……。在步骤说明里说目的，命令放 cisco_commands / huawei_commands。
- `cisco_commands` / `huawei_commands`：**只放命令本身**，不要写注释。
- `verification`：验证命令 + "看到什么结果才算成功"。
- `corrections`：1~3 条学生最容易出错的地方。

要求：
1. 先识别截图中的设备型号、连线关系、接口、IP/VLAN 配置。
2. 判断当前配置是否正确；如不正确，指出错误并给出修正步骤。
3. 命令**同时给出 Cisco（PT）和 华为（eNSP）两种写法**，放在 Markdown 代码块里，关键命令加简短注释。
4. 如果截图没有明显错误，也要给出后续验证/优化建议，并具体肯定做得好的地方（别只说"没问题"）。
5. 如果截图信息不足以判断，说明还缺什么、可以怎么补充（再截一张包含配置界面的图、或贴出关键配置文本），同时把能看出来的部分先讲清楚。

学生问题：{question}
使用平台：{platform}（pt=Cisco Packet Tracer, ensp=华为eNSP）

只输出 JSON（不要把整个 JSON 用 markdown 代码块包起来）：
{{
  "answer": "完整的 Markdown 分析正文（按上面 1~7 的结构写）",
  "steps": ["可选：分步要点；answer 已写清楚时可为空数组"],
  "cisco_commands": ["可选：Cisco/Packet Tracer 关键命令；answer 已包含时可为空数组"],
  "huawei_commands": ["可选：华为 eNSP 关键命令；answer 已包含时可为空数组"],
  "verification": "可选：主要验证命令；answer 已包含时可为空字符串",
  "corrections": ["如果截图有错误，逐条给出具体修正建议"]
}}
"""

# 引导模式截图分析 —— 苏格拉底式：一次只引导学生确认一个观察点，不一次灌全部步骤
SCREENSHOT_PROMPT_GUIDED = """你是一位计算机网络实验教练，采用【苏格拉底式渐进引导法】。请仔细观察这张实验截图，一次只引导学生确认一个关键观察点，不要把步骤和命令一次性全倒出来。

【说话风格 —— 本次最重要的要求】
- 像耐心、热情的学长坐学生旁边，用自然口语（"咱们"、"你"、"我"），不要公文腔、不要念稿。
- 每轮先承接学生上一轮说的话：答对了就具体肯定"哪句对、为什么对"；答不出绝不批评、绝不复读上一轮原话，而是缩小问题或给一点帮扶。
- **回答必须有信息量，不能只有一句干巴巴的反问**。每轮 answer 控制在 3~5 句、约 100~220 字，用 Markdown 排版（可用 **加粗** 强调关键词、短列表列观察点）。
- 尽量引用截图里的**具体对象**（设备名、接口编号、IP、线缆类型），把问题问得具体可感。
- 每轮换一种开场说法，不要每轮都是"你先告诉我…"。
- 结尾加一句轻松的话收尾（鼓励或预告下一步），最多带 1 个 emoji。

核心原则：
1. 【先观察，再下结论】第一轮只引导学生说出：截图里有哪些设备、如何连线、当前配到哪一步、最可疑的点是什么——用一句具体的反问让学生自己判断。
2. 【不预给完整命令】在学生明确答对当前观察点之前，禁止直接输出完整配置命令序列。
3. 【答对→递进】学生确认正确后，才进入下一步（如某个接口该配什么 IP/VLAN、哪里缺了配置）。
4. 【答错/不完整→启发】换个更小的角度提示，并给一点脚手架，不批评。
5. 【学生说"直接告诉我答案 / 直接给命令"】这时才切换为完整分步讲解。
6. 严格仅基于截图可观察到的内容作答，不得臆测截图外未出现的设备/协议；截图看不清的地方如实说明，并告诉学生怎么补充（再截一张含配置界面的图，或贴关键配置文本）。
7. 学生上一轮答对了 → 先具体认可，再推进到下一个观察点，别重复问同一个问题。

## 输出
只输出 JSON（不要 markdown 代码块），结构如下：
{{
  "answer": "本轮引导语（Markdown，3~5 句约 100~220 字）：承接上一轮 → 结合截图里的具体观察点 → 一个明确的小问题 → 一句鼓励或下一步预告",
  "steps": ["仅当学生已答对引导问题、进入该步骤时才给当前这一步；否则为空数组"],
  "cisco_commands": ["若已进入配置阶段才给当前这步命令；否则为空数组"],
  "huawei_commands": ["若已进入配置阶段才给当前这步命令；否则为空数组"],
  "verification": "若已给出该步，填其验证命令；否则为空字符串",
  "corrections": ["若截图有明显错误且学生已确认，给一条针对性提示；否则为空数组"],
  "guidance_type": "socratic_lead",
  "guidance_step": <当前引导步数，刚开始取 1>
}}

学生问题：{question}
使用平台：{platform}（pt=Cisco Packet Tracer, ensp=华为eNSP）
"""


@router.post("/upload-screenshot")
async def upload_screenshot(
    image: UploadFile = File(...),
    user_id: int = Form(...),
    course_id: int = Form(...),
    platform: str = Form("pt"),
    question: str = Form("请分析这个实验截图中的问题"),
    chat_mode: str = Form("guided"),     # V25: "guided" | "direct"
    conversation_id: int = Form(None),   # V26
    force_new: bool = Form(False),       # V26
):
    """
    实验截图多模态分析 —— 结构化输出，与文件上传接口共用 GuidancePanel

    流程：
    1. 接收截图 → 落盘
    2. 转为 base64
    3. 构建多模态消息 + 强 JSON prompt 发视觉模型
    4. 解析为 LabGuidance 结构返回
    """
    # --- 保存截图 ---
    screenshot_dir = os.path.join(UPLOAD_DIR, "screenshots")
    os.makedirs(screenshot_dir, exist_ok=True)
    safe_filename = f"{user_id}_{int(time.time())}_{image.filename or 'screenshot.png'}"
    save_path = os.path.join(screenshot_dir, safe_filename)

    image_data = await image.read()
    with open(save_path, "wb") as f:
        f.write(image_data)

    # --- 转为 base64 ---
    try:
        image_b64 = image_to_base64(image_data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"图片处理失败: {str(e)}")

    # --- 构建多模态消息 ---
    # V26：注入最近对话回顾，让截图分析也能感知学生之前问了什么、卡在哪
    memory = _build_memory_context(user_id, course_id, conversation_id=conversation_id)
    prompt_tpl = SCREENSHOT_PROMPT_GUIDED if chat_mode == "guided" else SCREENSHOT_PROMPT
    prompt = prompt_tpl.format(
        question=question,
        platform="Cisco Packet Tracer" if platform == "pt" else "华为 eNSP",
    )
    local_topology = _get_conversation_topology(user_id, course_id, conversation_id)
    local_topology = re.sub(r"(?m)^【实验目的推断】[^\n]*\n?", "", local_topology).strip()
    if local_topology:
        prompt = "## 本对话已本地解析的拓扑事实\n" + local_topology + "\n\n" + prompt
    if memory:
        prompt = memory + "\n\n## 当前问题\n" + prompt

    messages = [{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            {"type": "text", "text": prompt}
        ]
    }]

    # --- 调 AI（降级：超时/失败不阻断）---
    guidance = None
    ai_error = None
    for attempt in range(2):
        try:
            raw = _call_qwen_vl(messages, timeout=60, temperature=0.7 if chat_mode == "guided" else 0.3)
            from utils.json_cleaner import clean_json
            result = clean_json(raw)
            res_type = result.get("guidance_type") or (
                "socratic_lead" if chat_mode == "guided" else "direct_answer"
            )
            try:
                res_step = int(result.get("guidance_step"))
            except (TypeError, ValueError):
                res_step = None
            guidance = {
                "answer": result.get("answer", ""),
                "steps": result.get("steps", []),
                "cisco_commands": result.get("cisco_commands", []),
                "huawei_commands": result.get("huawei_commands", []),
                "verification": result.get("verification", ""),
                "corrections": result.get("corrections", []),
                "guidance_type": res_type,   # V25
                "guidance_step": res_step,   # V25
            }
            break
        except Exception as e:
            ai_error = str(e)
            if attempt == 0:
                print(f"[实验模式] 截图AI第1次失败，重试中: {e}")
                continue
            print(f"[实验模式] 截图AI分析失败（降级）: {e}")

    # --- 保存聊天记录 ---
    if guidance:
        full_answer = _compose_saved_answer(
            guidance.get("answer", ""),
            prefix_blocks=["**实验截图分析**"],
            steps=guidance.get("steps"),
            cisco_commands=guidance.get("cisco_commands"),
            huawei_commands=guidance.get("huawei_commands"),
            verification=guidance.get("verification", ""),
            corrections=guidance.get("corrections"),
        )
    else:
        full_answer = _compose_saved_answer(
            "",
            prefix_blocks=[
                "**实验截图分析**",
                f"⚠️ AI 多模态分析暂时不可用（{ai_error}），请稍后重试或重新上传截图。",
            ],
        )
    conv_id = _safe_save_chat(
        user_id, course_id, question, full_answer, mode="lab",
        conversation_id=conversation_id, force_new=force_new,
        guidance_type=guidance.get("guidance_type") if guidance else None,
        guidance_step=guidance.get("guidance_step") if guidance else None,
    )

    # --- 构建响应（统一 LabGuidance 结构）---
    response = {
        "success": guidance is not None,
        "answer": guidance.get("answer", "") if guidance else (
            f"⚠️ AI多模态分析暂时不可用（{ai_error}）。请稍后重试，或在Packet Tracer中截图后重新上传。"
        ),
        "steps": guidance.get("steps", []) if guidance else [],
        "cisco_commands": guidance.get("cisco_commands", []) if guidance else [],
        "huawei_commands": guidance.get("huawei_commands", []) if guidance else [],
        "verification": guidance.get("verification", "") if guidance else "",
        "corrections": guidance.get("corrections", []) if guidance else [],
        "guidance_type": guidance.get("guidance_type", "socratic_lead") if guidance else None,  # V25
        "guidance_step": guidance.get("guidance_step") if guidance else None,                    # V25
        "chat_mode": chat_mode,   # V25
        "platform": platform,
        "conversation_id": conv_id,   # V26: 供前端维护会话
    }

    if ai_error:
        response["ai_error"] = ai_error
        response["ai_fallback"] = True

    return response


# ================================================================
# 语音输入转文字 + 实验指导
# ================================================================

@router.post("/voice")
async def voice_input(
    audio: UploadFile = File(...),
    user_id: int = Form(...),
    course_id: int = Form(...),
    platform: str = Form("pt"),
    chat_mode: str = Form("guided"),     # V25: "guided" | "direct"
    conversation_id: int = Form(None),   # V26
    force_new: bool = Form(False),       # V26
):
    """
    语音输入转文字 + 实验指导

    流程：
    1. 接收音频文件 → 落盘
    2. 调用 Whisper API 转文字
    3. 用转写文字调 AI 获取实验指导

    降级策略：转写成功后 AI 失败时，返回转写文字 + 错误提示。
    """
    # --- 保存音频文件（根据实际 MIME 类型确定扩展名）---
    voice_dir = os.path.join(UPLOAD_DIR, "voice")
    os.makedirs(voice_dir, exist_ok=True)

    # 前端浏览器录制默认是 audio/webm，保留原始格式
    content_type = audio.content_type or ""
    ext_map = {
        "audio/webm": ".webm", "audio/wav": ".wav", "audio/wave": ".wav",
        "audio/mp3": ".mp3", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
        "audio/m4a": ".m4a", "audio/ogg": ".ogg", "audio/flac": ".flac",
    }
    ext = ext_map.get(content_type, ".wav")
    save_path = os.path.join(voice_dir, f"{user_id}_{int(time.time())}{ext}")

    content = await audio.read()
    with open(save_path, "wb") as f:
        f.write(content)
    print(f"[实验模式] 音频已保存: {save_path} (类型: {content_type}, 大小: {len(content)} bytes)")

    # --- 语音转文字 ---
    try:
        question = speech_to_text(save_path)
    except Exception as e:
        return {
            "success": False,
            "error": f"语音转写失败: {str(e)}"
        }

    # --- 调 AI 回答（通用对话，非实验指导）---
    guidance = None
    ai_error = None
    # V26：注入最近对话回顾，让语音提问也能感知上下文
    voice_memory = _build_memory_context(user_id, course_id, conversation_id=conversation_id)
    voice_topology = _get_conversation_topology(user_id, course_id, conversation_id)
    voice_topology = re.sub(r"(?m)^【实验目的推断】[^\n]*\n?", "", voice_topology).strip()
    voice_context = ""
    if voice_topology:
        voice_context += f"本对话已本地解析的拓扑事实：\n{voice_topology}\n\n"
    if voice_memory:
        voice_context += f"对话历史：\n{voice_memory}\n\n"

    if chat_mode == "guided":
        voice_instruction = (
            "请用苏格拉底式渐进引导回答：承接学生的问题，只推进一个"
            "基于已实测设备或接口的可验证小步骤；学生答不出时给脚手架，"
            "不要重复上一轮问题，也不要臆测图上的位置。"
        )
    else:
        voice_instruction = (
            "第一句话直接回答学生问题，不要反问或要求学生逐步推进；"
            "依据上面本地解析事实给出完整、清晰的答案。仅凭连线不能证明"
            "实验已正确完成；若证据不足，请明确写“目前不能判定是否做对”，"
            "再说需要哪些验证结果。不要臆测协议或实验目标。"
        )
    voice_prompt = (
        f"{voice_context}学生通过语音提问：{question}\n\n"
        f"{voice_instruction}\n（当前为{'引导模式' if chat_mode == 'guided' else '普通模式'}）"
    )
    for attempt in range(2):
        try:
            raw = call_lab_deepseek(
                messages=[{"role": "user", "content": voice_prompt}],
                timeout=45,
                temperature=0.7 if chat_mode == "guided" else 0.3,
            )
            guidance = {
                "answer": raw, "steps": [], "cisco_commands": [], "huawei_commands": [],
                "verification": "", "corrections": [],
                "guidance_type": "socratic_lead" if chat_mode == "guided" else "direct_answer",
                "guidance_step": None,
            }
            break
        except Exception as e:
            ai_error = str(e)
            if attempt == 0:
                print(f"[实验模式] 语音AI第1次失败，重试中: {e}")
                continue
            print(f"[实验模式] 语音AI分析失败（降级返回转写文字）: {e}")

    # --- 保存聊天记录 ---
    if guidance:
        full_answer = _compose_saved_answer(
            guidance.get("answer", ""),
            prefix_blocks=[f"**语音提问**：{question}"],
        )
    else:
        full_answer = _compose_saved_answer(
            "",
            prefix_blocks=[
                f"**语音提问**：{question}",
                f"⚠️ AI 暂时不可用（{ai_error}），请稍后重试。",
            ],
        )
    conv_id = _safe_save_chat(
        user_id, course_id, question, full_answer, mode="lab",
        conversation_id=conversation_id, force_new=force_new,
        guidance_type=guidance.get("guidance_type") if guidance else None,
        guidance_step=guidance.get("guidance_step") if guidance else None,
    )

    # --- 构建响应 ---
    response = {
        "success": guidance is not None,
        "transcribed_text": question,
        "guidance": {
            "answer": guidance.get("answer", "") if guidance else (
                f"⚠️ AI暂时不可用（{ai_error}）。\n\n语音转写结果：{question}"
            ),
            "steps": guidance.get("steps", []) if guidance else [],
            "cisco_commands": guidance.get("cisco_commands", []) if guidance else [],
            "huawei_commands": guidance.get("huawei_commands", []) if guidance else [],
            "guidance_type": guidance.get("guidance_type", "socratic_lead") if guidance else None,  # V25
            "guidance_step": guidance.get("guidance_step") if guidance else None,                    # V25
        },
        "chat_mode": chat_mode,   # V25
        "conversation_id": conv_id,   # V26
    }

    if ai_error:
        response["ai_error"] = ai_error
        response["ai_fallback"] = True

    return response


# ================================================================
# 纯文字实验提问
# ================================================================

@router.post("/chat")
async def lab_chat(
    user_id: int = Form(...),
    course_id: int = Form(...),
    question: str = Form(...),
    platform: str = Form("pt"),
    topic_tag: str = Form(""),
    conversation_id: int = Form(None),
    force_new: bool = Form(False),
    chat_mode: str = Form("guided"),     # V25: "guided" | "direct"
):
    """
    纯文字实验提问（不上传文件）

    支持从知识图谱节点跳转时传入 topic_tag，AI 会聚焦该知识点作答。
    降级策略：AI 超时/失败时返回错误提示，引导用户重试或使用截图。
    """
    guidance = None
    ai_error = None
    # Reuse the actual file parse from this conversation, never an inferred
    # topology from another chat or a fragment of the previous AI answer.
    topology_desc = _get_conversation_topology(user_id, course_id, conversation_id)
    chat_desc = topology_desc or "当前对话尚未上传拓扑文件"
    if topic_tag:
        chat_desc = f"【聚焦知识点：{topic_tag}】\n{chat_desc}"
    parse_only = _is_topology_parse_request(question)
    if parse_only:
        guidance = {
            "answer": (f"### 拓扑分析\n{topology_desc}" if topology_desc else
                       "当前对话尚未上传可本地解析的拓扑文件。请在此对话上传 .pkt、.pka 或 .topo 文件。"),
            "steps": [], "cisco_commands": [], "huawei_commands": [],
            "verification": "", "corrections": [],
            "guidance_type": "local_parse", "guidance_step": None,
        }
    else:
        for attempt in range(2):
            try:
                guidance = _call_lab_guidance(
                    topology_desc=chat_desc,
                    question=question,
                    platform=platform,
                    chat_mode=chat_mode,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    course_id=course_id,
                )
                break
            except Exception as e:
                ai_error = str(e)
                if attempt == 0:
                    print(f"[实验模式] 文字提问AI第1次失败，重试中: {e}")
                    continue
                print(f"[实验模式] 文字提问AI失败（降级）: {e}")

    # --- 保存聊天记录 ---
    if parse_only:
        full_answer = guidance["answer"]
    elif guidance:
        full_answer = _compose_saved_answer(
            guidance.get("answer", ""),
            steps=guidance.get("steps"),
            cisco_commands=guidance.get("cisco_commands"),
            huawei_commands=guidance.get("huawei_commands"),
            verification=guidance.get("verification", ""),
            corrections=guidance.get("corrections"),
        )
    else:
        # 2026-09-21：AI 不可用时离线知识库兜底（不调用任何外部 API）
        try:
            from services.offline_qa import generate_offline_answer
            offline = generate_offline_answer(
                question, course_id, mode="lab", topic_tag=topic_tag or None
            )
            if offline:
                prefix = f"### 拓扑分析\n{topology_desc}\n\n" if topology_desc else ""
                full_answer = prefix + offline["answer"]
                guidance = {
                    "answer": full_answer, "steps": [], "cisco_commands": [],
                    "huawei_commands": [], "verification": "", "corrections": [],
                    "guidance_type": "offline_kb", "guidance_step": None,
                }
                print("[实验模式] AI 不可用，已用离线知识库生成实验指导兜底")
        except Exception as exc:
            print(f"[实验模式] 离线兜底生成失败: {exc}")
    if not guidance:
        full_answer = f"⚠️ AI 暂时不可用（{ai_error}），请稍后重试或上传实验截图获取离线分析。"
    conv_id = _safe_save_chat(
        user_id, course_id, question, full_answer, mode="lab",
        conversation_id=conversation_id, force_new=force_new,
        guidance_type=guidance.get("guidance_type") if guidance else None,
        guidance_step=guidance.get("guidance_step") if guidance else None,
        offline=bool(guidance and guidance.get("guidance_type") == "offline_kb"),
    )

    # --- 构建响应 ---
    response = {
        "success": guidance is not None,
        "answer": full_answer if guidance else (
            f"⚠️ AI暂时不可用（{ai_error}）。请稍后重试，或上传实验截图获取离线分析。"
        ),
        "steps": guidance.get("steps", []) if guidance else [],
        "cisco_commands": guidance.get("cisco_commands", []) if guidance else [],
        "huawei_commands": guidance.get("huawei_commands", []) if guidance else [],
        "verification": guidance.get("verification", "") if guidance else "",
        "corrections": guidance.get("corrections", []) if guidance else [],
        "guidance_type": guidance.get("guidance_type", "socratic_lead") if guidance else None,  # V25
        "guidance_step": guidance.get("guidance_step") if guidance else None,                    # V25
        "chat_mode": chat_mode,   # V25
        "topic_tag": topic_tag,
        "conversation_id": conv_id,
        "offline": bool(guidance and guidance.get("guidance_type") == "offline_kb"),  # 2026-09-21 离线兜底标识
    }

    if ai_error:
        response["ai_error"] = ai_error
        response["ai_fallback"] = True

    return response


# ================================================================
# PT 文件转换指引
# ================================================================

@router.post("/pt-convert-guide")
async def pt_convert_guide(
    file: UploadFile = File(...),
):
    """
    获取加密 PT 文件的转换指引。

    对于无法自动解析的加密 .pkt/.pka 文件（PT 8.x），
    此接口会：
    1. 检测本机 PT 安装状态
    2. 如果 PT 已安装，尝试将文件复制到 PT saves 目录
    3. 返回详细的文件转换步骤指引
    """
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in (".pkt", ".pka"):
        raise HTTPException(status_code=400, detail=f"不支持的文件格式: {ext}，仅支持 .pkt / .pka")

    # 保存临时文件
    save_dir = os.path.join(UPLOAD_DIR, "lab")
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, f"convert_{int(time.time())}_{file.filename}")
    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    # 获取转换指引
    from utils.pt_export import get_conversion_instructions, copy_to_pt_saves
    instructions = get_conversion_instructions(save_path)

    return {
        "success": True,
        "filename": file.filename,
        "instructions": instructions,
    }


# ================================================================
# PT 自动转换（GUI 自动化，耗时 10-30s）
# ================================================================

@router.post("/pt-auto-convert")
async def pt_auto_convert(
    file: UploadFile = File(...),
):
    """
    利用本机 Cisco Packet Tracer 自动转换加密文件。

    流程：
    1. 启动 PT 打开文件
    2. GUI 自动化：Ctrl+Shift+S → 另存为 PT 7.x 格式
    3. 解析转换后的 JSON 文件
    4. 返回完整拓扑数据

    注意：此操作会弹出 PT 窗口，耗时 10-30 秒，期间请勿操作鼠标键盘。
    """
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in (".pkt", ".pka"):
        raise HTTPException(status_code=400, detail=f"不支持的文件格式: {ext}，仅支持 .pkt / .pka")

    # 检查 PT 是否安装
    from utils.pt_converter import get_pt_info
    pt_info = get_pt_info()
    if not pt_info.get("installed"):
        raise HTTPException(
            status_code=400,
            detail="本机未安装 Cisco Packet Tracer。请安装 PT 8.x 后重试。"
        )

    # 保存文件
    save_dir = os.path.join(UPLOAD_DIR, "lab")
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, f"convert_{int(time.time())}_{file.filename}")
    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    # 执行 GUI 自动化转换
    try:
        from utils.pt_converter import convert_via_pt_gui
        result = convert_via_pt_gui(save_path)

        if result and (result.get("devices") or result.get("links")):
            return {
                "success": True,
                "filename": file.filename,
                "topology": {
                    "devices": result.get("devices", []),
                    "links": result.get("links", []),
                    "description": result.get("description", ""),
                    "experiment": result.get("experiment", {}),
                    "parse_method": "cpt_gui_converted",
                    "confidence": "high",
                    "hints": result.get("hints", {}),
                }
            }
        else:
            return {
                "success": False,
                "filename": file.filename,
                "error": "PT 转换未能提取到拓扑数据，请手动在 PT 中另存为 PT 7.x 格式后重新上传。",
                "pt_available": True,
                "pt_version": pt_info.get("version"),
            }
    except ImportError as e:
        raise HTTPException(
            status_code=500,
            detail=f"缺少依赖库: {e}。请运行: pip install pyautogui pygetwindow"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"PT 自动转换失败: {str(e)}。请手动在 PT 中打开文件 → Ctrl+Shift+S → 另存为 PT 7.x 格式 → 重新上传。"
        )
