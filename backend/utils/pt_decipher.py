"""
Packet Tracer 加密文件【直接解密 + 拓扑提取】—— 无需截图

原理（逆向工程结论，与 pka-decipher 一致）：
  .pka / .pkt（PT 5.x/6.x/7.x 加密版）= 加密二进制容器
    原始字节
      → Stage1：整体反序 + 按位置派生的 XOR（轻量扰乱）
      → Twofish(EAX 模式) 解密，固定密钥(全 0x89)、固定 nonce(全 0x10)
      → Stage2：每个字节 XOR (length - index) & 0xFF
      → 得到 "4字节大端未压缩长度 + zlib 数据"，解压 → 内部 XML
  解密后即可像解析 XML 一样直接提取：设备、连线(含端口)、IP、题目说明、评分规则。

本模块只做"解密 + 结构化提取"，不调用任何视觉模型、不启动 Packet Tracer GUI。
依赖：纯 Python（Twofish/EAX 实现见 utils/pka_decipher/，零第三方加密库）。

返回结构与 utils.lab_parser.parse_lab_file 完全一致：
  { "devices": [...], "links": [...], "hints": {...}, "experiment": {...},
    "description": "...", "parse_method": "pka_twofish", "confidence": "high" }
"""
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter


# ================================================================
# 解密入口
# ================================================================

def decrypt_pkt_file(file_path: str) -> bytes:
    """读取加密 .pkt/.pka 文件并解密为内部 XML 字节。失败抛异常。"""
    from .pka_decipher.pt_crypto import decrypt_pkt
    with open(file_path, "rb") as f:
        raw = f.read()
    return decrypt_pkt(raw)


# ================================================================
# XML 清洗（去除 XML 1.0 非法控制字符，但保留 UTF-8 多字节 0x80+）
# ================================================================

_ILLEGAL_CTRL = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _sanitize_xml_bytes(b: bytes) -> bytes:
    return _ILLEGAL_CTRL.sub(b'', b)


# PT ENGINE 的 TYPE 文本 → 规范设备类型（补充 lab_parser 的别名表未覆盖项）
_PT_TYPE_MAP = {
    "dslmodem": "Modem",
    "dsl-modem": "Modem",
    "modem": "Modem",
    "accesspoint": "AP",
    "wirelessrouter": "WirelessRouter",
    "multilayerswitch": "Switch",
    "laptop": "Laptop",
}


def _norm_type(raw: str) -> str:
    """把 PT 设备类型归一化（兼容 lab_parser.normalize_device_type）"""
    from utils.lab_parser import normalize_device_type
    key = (raw or "").strip().lower()
    if key in _PT_TYPE_MAP:
        return _PT_TYPE_MAP[key]
    return normalize_device_type(raw)


def _resolve_device(name_by_idx: dict, ref: str) -> str:
    """把 LINK 中的 FROM/TO（设备序号或名称）解析为设备名。
    优先按 1-based 序号映射，再试 0-based；若本身就是名称则原样返回。"""
    if not ref:
        return ""
    if not ref.isdigit():
        return ref
    idx = int(ref)
    if idx in name_by_idx:
        return name_by_idx[idx]
    if (idx + 1) in name_by_idx:
        return name_by_idx[idx + 1]
    if (idx - 1) in name_by_idx:
        return name_by_idx[idx - 1]
    return ref


# ================================================================
# 协议事实自检（仅扫描【题目说明】作者原文，不扫描设备能力模板，
# 避免把 PT 每个设备自带的协议声明误判为"本实验启用"）
# ================================================================

# 协议关键词：name -> 匹配正则（小写）
_PROTOCOL_PATTERNS = [
    ("RIP", [r"rip"]),
    ("OSPF", [r"ospf"]),
    ("EIGRP", [r"eigrp"]),
    ("BGP", [r"bgp", r"边界网关"]),
    ("VLAN", [r"vlan", r"虚拟局域网"]),
    ("NAT", [r"\bnat\b", r"地址转换", r"网络地址转换"]),
    ("DHCP", [r"dhcp"]),
    ("ARP", [r"\barp\b", r"地址解析"]),
    ("DNS", [r"\bdns\b", r"域名"]),
    ("HTTP/Web", [r"http", r"web\s*服务", r"网页服务", r"万维网"]),
    ("TCP/IP封装", [r"tcp/ip", r"数据封装", r"分组传输"]),
    ("静态路由", [r"静态路由", r"ip\s+route"]),
    ("PPP", [r"\bppp\b"]),
    ("ACL", [r"\bacl\b", r"访问控制列表"]),
    ("STP", [r"\bstp\b", r"生成树"]),
    ("帧中继", [r"帧中继", r"frame\s*relay"]),
]

# 即便"未提及"也应从分析中排除的高级/企业级协议（防 AI 套模板脑补）
_NEGATIVE_CANDIDATES = ["OSPF", "EIGRP", "BGP", "NAT", "VLAN", "ACL", "PPP", "STP", "帧中继"]


def _extract_mentioned_protocols(text: str) -> list:
    """从题目说明原文中提取被提及的协议/技术名（按出现顺序去重）。"""
    if not text:
        return []
    low = text.lower()
    found = []
    for name, pats in _PROTOCOL_PATTERNS:
        for p in pats:
            if re.search(p, low):
                found.append(name)
                break
    return found


def _build_fact_block(instructions: str, mentioned: list) -> str:
    """生成【事实边界】锚块，作为 description 的最前部分，约束 AI 不得臆测。"""
    lines = ["【事实边界｜仅依据本文件实测内容，禁止臆测】"]
    if mentioned:
        lines.append("本实验实际涉及的协议/技术（来自题目说明）：" + "、".join(mentioned))
    else:
        lines.append("题目说明中未明确列出具体协议，请以拓扑设备为准，不要假定额外协议。")
    missing = [p for p in _NEGATIVE_CANDIDATES if p not in mentioned]
    if missing:
        lines.append(
            "以下协议在题目说明与配置中【未出现】，请不要在分析中假定其存在："
            + "、".join(missing)
        )
    lines.append(
        "实验目标须以上方【题目说明】原文为准，不得自行扩展为未提及的目标"
        "（如“内外网隔离”“多区域企业网”等通用模板）。"
    )
    return "\n".join(lines)


def _build_topology_block(links: list) -> str:
    """生成【实测拓扑连线】锚块：逐条列出已端点校验的连线，约束 AI 不得改写/合并/补充。

    上一版 AI 分析曾把 DSL Modem0 描述成“连接 PC0/DNS/Web/交换机 的中心汇聚点”，
    实际文件里它只连 PC0 + Cloud1。把实测连线明文列出并加禁止改写约束，可彻底消除此类拓扑幻觉。
    """
    _MEDIUM_ZH = {"eCopper": "铜线", "eSerial": "串行", "ePhoneLine": "电话线",
                  "eFiber": "光纤", "eWireless": "无线"}
    lines = ["【实测拓扑连线｜以下为文件解密后逐条提取、且端点均已校验存在的连接，"
             "禁止改写、合并、或补充任何未列出的连接（如不得声称某设备为“中心汇聚点”）】"]
    if not links:
        lines.append("（本文件未提取到连线信息）")
        return "\n".join(lines)
    for i, l in enumerate(links, 1):
        fp = (":" + l["from_port"]) if l.get("from_port") else ""
        tp = (":" + l["to_port"]) if l.get("to_port") else ""
        medium = l.get("type", "")
        zh = _MEDIUM_ZH.get(medium, medium or "链路")
        lines.append(f"  {i}. {l['from']}{fp} ——{zh}——> {l['to']}{tp}")
    return "\n".join(lines)


# ================================================================
# 从解密后的 XML 提取拓扑
# ================================================================

def parse_deciphered_xml(xml_bytes: bytes, basename: str = "") -> dict:
    """
    解析解密后的 Packet Tracer 内部 XML，提取拓扑并组织为统一结构。
    默认提取首个 PACKETTRACER5 网络（初始网络）；同时抽取题目说明与评分线索。
    """
    xml = _sanitize_xml_bytes(xml_bytes)
    root = ET.fromstring(xml)

    version_el = root.find("VERSION")
    version = (version_el.text or "").strip() if version_el is not None else ""

    nets = root.findall("PACKETTRACER5")
    net = nets[0] if nets else root

    # ---- 设备 ----
    dev_elems = net.findall(".//DEVICE")
    devices = []
    name_by_idx = {}
    # mem2name：mem_addr(设备稳定主键) -> 设备名。
    # 用 CABLE 的 FROM_DEVICE_MEM_ADDR/TO_DEVICE_MEM_ADDR 做连线映射，
    # 绝不用易变的 LINK/FROM/TO 序号（不同 PT 版本/文件序号排序会错位，
    # 上一版代码因此把 DSL Modem0 误连到 DNS/Web/交换机）。
    mem2name = {}
    for i, dev in enumerate(dev_elems, start=1):
        eng = dev.find("ENGINE")
        if eng is None:
            continue
        t = eng.find("TYPE")
        n = eng.find("NAME")
        dtype = (t.text or "").strip() if t is not None else ""
        dname = (n.text or "").strip() if n is not None else ""
        model = (t.get("model", "") if t is not None else "")
        name = dname or f"dev{i}"
        name_by_idx[i] = name
        for a in dev.iter("DEV_ADDR"):
            if a.text:
                mem2name[a.text.strip()] = name
        devices.append({
            "name": name,
            "type": _norm_type(dtype),
            "model": model,
            "config": "",
        })

    # ---- 连线（含端口）----
    # 权威映射：以 CABLE 的 FROM_DEVICE_MEM_ADDR / TO_DEVICE_MEM_ADDR 为准；
    # 仅当该字段缺失（极老格式）时才回退到 FROM/TO 序号。
    links = []
    for link in net.findall(".//LINK"):
        cable = link.find("CABLE")
        if cable is None:
            continue
        def _g(tag):
            e = cable.find(tag)
            return (e.text or "").strip() if e is not None else ""

        ltype_el = link.find("TYPE")
        ltype = (ltype_el.text or "").strip() if ltype_el is not None else ""

        fma = _g("FROM_DEVICE_MEM_ADDR")
        tma = _g("TO_DEVICE_MEM_ADDR")
        fname = mem2name.get(fma) if fma else ""
        tname = mem2name.get(tma) if tma else ""
        # 兜底：无 mem_addr 的老格式，使用序号映射
        if not fname:
            fname = _resolve_device(name_by_idx, _g("FROM"))
        if not tname:
            tname = _resolve_device(name_by_idx, _g("TO"))

        ports = cable.findall("PORT")
        fport = (ports[0].text or "").strip() if len(ports) >= 1 else ""
        tport = (ports[1].text or "").strip() if len(ports) >= 2 else ""
        links.append({
            "from": fname,
            "to": tname,
            "from_port": fport,
            "to_port": tport,
            "type": ltype,
        })

    # ---- 自检：所有连线端点必须解析为真实设备名 ----
    # 若解析失败（端点仍是序号或未知名），显式报警，绝不静默把错误拓扑喂给 AI。
    valid_names = {d["name"] for d in devices}
    bad = [l for l in links if l["from"] not in valid_names or l["to"] not in valid_names]
    if bad:
        sys.stderr.write(
            "[pt_decipher] 警告：%d 条连线端点未能解析为真实设备：%r\n" % (len(bad), bad)
        )

    # ---- IP / 协议线索（从网络 XML 文本中提取）----
    net_xml = ET.tostring(net, encoding="unicode", method="xml")
    hints = _extract_hints(net_xml)

    # ---- 题目说明（INSTRUCTIONS，UTF-8 原样正确解码）----
    instructions = _extract_instructions(root)

    # ---- 关键修复：用【题目说明】作者原文覆盖被误判的协议清单 ----
    # 网络 XML 里每个路由器都自带 OSPF="yes" 等能力模板声明，
    # extract_config_hints 直接扫 XML 会把未启用的协议误判为"本实验涉及"。
    # 题目说明是作者本人编写的真正实验内容，才是协议范围的权威来源；
    # 用它覆盖 hints["protocols"]，可彻底消除 description 里的协议幻觉。
    hints["protocols"] = _extract_mentioned_protocols(instructions)

    # ---- 评分线索（COMPARISONS 节点数量 + 总分）----
    comparisons = _extract_comparisons(root)

    # ---- 实验目的推断（复用 lab_parser 的推断逻辑）----
    from utils.lab_parser import infer_experiment_type, _build_description
    exp = infer_experiment_type(devices, links, hints, basename)

    # ---- 协议事实自检：仅从【题目说明】作者原文提取真实涉及的协议 ----
    mentioned = _extract_mentioned_protocols(instructions)
    fact_block = _build_fact_block(instructions, mentioned)

    # ---- 组装描述文本（事实边界前置 → 实测拓扑 → 题目说明 → 评分规则）----
    topo_block = _build_topology_block(links)
    result = _build_description(devices, links, hints=hints, experiment=exp)
    desc = fact_block + "\n\n" + topo_block + "\n\n" + (result.get("description", ""))

    extra = []
    if version:
        extra.append(f"【文件版本】Packet Tracer {version}（已直接解密，无需截图）")
    if instructions:
        extra.append("【题目说明】\n" + instructions)
    if comparisons:
        extra.append(
            f"【评分规则】共 {comparisons['count']} 个评分项，满分 {comparisons['points']} 分"
        )
    if extra:
        desc = desc + "\n\n" + "\n\n".join(extra)

    result["description"] = desc
    result["parse_method"] = "pka_twofish"
    result["confidence"] = "high"
    result["version"] = version
    result["instructions"] = instructions
    result.setdefault("hints", hints)
    if comparisons:
        result["comparisons"] = comparisons
    return result


def _extract_hints(net_xml: str) -> dict:
    """从网络 XML 文本中提取 IP / VLAN / 协议 / 接口等线索。"""
    from utils.lab_parser import extract_config_hints
    return extract_config_hints(net_xml)


_INSTRUCTIONS_MAX_CHARS = 2000  # 题目说明纯文本上限（防 Word 导出 HTML 污染）


def _extract_instructions(root: ET.Element) -> str:
    """抽取题目说明文本（INSTRUCTIONS > PAGE），并做 HTML→纯文本 + 长度上限。

    2026-09-21 修复：作者常把 Word 导出的 HTML 直接粘进题目说明，原始内容可达
    数万字符（<html>/<style>/mso-*、条件注释内嵌 <o:...> XML）。这段原文此前被
    原样拼进「拓扑分析 → 题目说明」，导致：
      ① 前端按纯文本渲染出一大段标签，看起来像乱码；
      ② 随回答落库、并回灌模型提示词，形成长期污染；
      ③ `<meta http-equiv>` / `xmlns="http://…"` 里的 "http" 被协议识别
         误判成「本实验涉及 HTTP」，产生协议幻觉。
    因此这里统一转纯文本并加上限。
    """
    ins = root.find(".//INSTRUCTIONS")
    if ins is None:
        return ""
    pages = ins.findall("PAGE")
    texts = []
    for p in pages:
        if p.text and p.text.strip():
            texts.append(p.text.strip())
    raw = "\n".join(texts)
    # 若 PAGE 无文本，尝试直接取 INSTRUCTIONS 文本
    if not raw and ins.text and ins.text.strip():
        raw = ins.text.strip()
    if not raw:
        return ""
    from utils.text_clean import html_to_text
    return html_to_text(raw, max_len=_INSTRUCTIONS_MAX_CHARS)


def _extract_comparisons(root: ET.Element) -> dict:
    """统计评分树 COMPARISONS 的评分项数量与总分。"""
    comp = root.find("COMPARISONS")
    if comp is None:
        return {}
    points_nodes = comp.findall(".//POINTS")
    total = 0
    for p in points_nodes:
        txt = (p.text or "").strip()
        try:
            total += int(float(txt))
        except ValueError:
            pass
    return {
        "count": len(points_nodes),
        "points": total,
    }


# ================================================================
# 高层入口
# ================================================================

def parse_via_decipher(file_path: str, debug: bool = False) -> dict:
    """
    对加密 .pka/.pkt 文件：直接解密 + 提取拓扑。
    成功返回统一结构（confidence=high）；解密失败（如 PT 8.x 强加密）返回 None。
    """
    try:
        xml_bytes = decrypt_pkt_file(file_path)
    except Exception as e:
        if debug:
            print(f"[解密] Twofish 解密失败（可能不是 PT 5-7.x 加密格式）: {e}")
        return None

    try:
        result = parse_deciphered_xml(xml_bytes, os.path.basename(file_path))
        if debug:
            print(f"[解密] 解密成功，提取到 {len(result.get('devices', []))} 设备 / "
                  f"{len(result.get('links', []))} 连线")
        return result
    except Exception as e:
        if debug:
            print(f"[解密] XML 解析失败（解密输出非预期结构）: {e}")
        return None


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python pt_decipher.py <加密.pka/.pkt>")
        sys.exit(1)
    r = parse_via_decipher(sys.argv[1], debug=True)
    if not r:
        print("解密/解析失败")
        sys.exit(1)
    print(f"\n设备({len(r['devices'])}):")
    for d in r["devices"]:
        print(f"  - {d['name']} ({d['type']})")
    print(f"\n连线({len(r['links'])}):")
    for l in r["links"][:30]:
        fp = f":{l['from_port']}" if l.get('from_port') else ""
        tp = f":{l['to_port']}" if l.get('to_port') else ""
        print(f"  - {l['from']}{fp} ↔ {l['to']}{tp} ({l.get('type','')})")
    print(f"\n描述(前 800 字):\n{r['description'][:800]}")
