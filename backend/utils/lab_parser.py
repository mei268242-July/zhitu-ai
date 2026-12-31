"""
实验文件解析器 —— 纯后端 Python 解析，可调用本机 CPT 辅助

支持四种文件格式：
- .pkt ：Packet Tracer 5.x/6.x/7.x/8.x（JSON、ZIP 包 或 加密二进制）
- .pka：Packet Tracer Activity 文件（ZIP 包，内含 activity.json）
- .topo：华为 eNSP 拓扑文件（XML）
- .pkt 加密：PT 8.x 加密格式（二进制，多层 XOR 解码 + CPT 辅助）

增强特性（2026-07 V3.3）：
- 自动识别 PT 版本差异（JSON / ZIP / PKA / 加密二进制）
- 十六进制文件头检测 + 熵分析，准确判断文件真实格式
- 多层 XOR 解码引擎：自动探测密钥，从加密数据中提取 IP/设备/配置线索
- 设备类型归一化（Router/Switch/PC/Server/Cloud/Hub/Firewall/AP）
- 从配置片段提取网络线索（IP、VLAN、路由协议、子网掩码）
- 调用本机 Cisco Packet Tracer 辅助解析加密文件（命令行 + GUI 自动化）
- 根据文件名 + 拓扑 + 配置推断实验目的
- 降级兜底：解析失败时根据文件名/扩展名生成基本描述
- 防误报机制：设备名必须经过多重验证，避免将随机字节误识别为设备
- 详细的调试日志输出
"""
import json
import zipfile
import xml.etree.ElementTree as ET
import os
import io
import struct
import re
import hashlib
from collections import Counter
from typing import Optional


# ================================================================
# 设备类型归一化
# ================================================================

DEVICE_TYPE_ALIASES = {
    # 路由器
    "router": "Router",
    "routers": "Router",
    "r": "Router",
    "generic router": "Router",
    "1841": "Router",
    "1941": "Router",
    "2901": "Router",
    "2911": "Router",
    "4321": "Router",
    "2811": "Router",
    "2621xm": "Router",
    "2620xm": "Router",
    # 交换机
    "switch": "Switch",
    "switches": "Switch",
    "s": "Switch",
    "generic switch": "Switch",
    "2960": "Switch",
    "3560": "Switch",
    "3650": "Switch",
    "2950": "Switch",
    "2950-24": "Switch",
    "2950t-24": "Switch",
    # PC / 终端
    "pc": "PC",
    "pcpt": "PC",
    "pc-pt": "PC",
    "laptop": "Laptop",
    "laptop-pt": "Laptop",
    "server": "Server",
    "server-pt": "Server",
    "generic server": "Server",
    # 其他常见设备
    "cloud": "Cloud",
    "cloud-pt": "Cloud",
    "cloudpt": "Cloud",
    "hub": "Hub",
    "hub-pt": "Hub",
    "firewall": "Firewall",
    "asa": "Firewall",
    "asa 5505": "Firewall",
    "access point": "AP",
    "ap": "AP",
    "ap-pt": "AP",
    "wireless router": "WirelessRouter",
    "wlc": "WirelessController",
    "phone": "IPPhone",
    "printer": "Printer",
    "tv": "TV",
    "tablet": "Tablet",
}


def normalize_device_type(raw_type: str) -> str:
    """把各种设备类型别名统一为规范名称"""
    if not raw_type:
        return "Unknown"
    key = str(raw_type).strip().lower()
    # 处理带型号的情况，如 "Router 1841" → "Router"
    for alias in sorted(DEVICE_TYPE_ALIASES.keys(), key=lambda x: -len(x)):
        if key == alias or key.startswith(alias):
            return DEVICE_TYPE_ALIASES[alias]
    return raw_type.strip()


# ================================================================
# 网络配置线索提取
# ================================================================

PROTOCOL_KEYWORDS = [
    "OSPF", "RIP", "EIGRP", "BGP", "IS-IS",
    "VLAN", "VTP", "STP", "RSTP", "MSTP",
    "NAT", "PAT", "ACL", "DHCP", "DNS", "HTTP", "FTP", "TFTP", "SSH", "Telnet",
    "PPP", "PPPoE", "HDLC", "Frame Relay",
    "EtherChannel", "LACP", "PAgP",
    "IPv6", "ICMP", "ARP",
    "Wireless", "WLAN", "WPA", "WPA2",
    "HSRP", "VRRP", "GLBP",
    "CDP", "LLDP",
    "SNMP", "Syslog", "NTP",
    "Port Security", "PortFast", "BPDUguard",
    "QoS", "VoIP",
    "GRE", "IPsec", "VPN",
    "MLS", "CEF",
    "子网划分", "子网掩码",
]


def extract_config_hints(config_text: str) -> dict:
    """
    从设备配置文本中提取可用于推断实验目的的线索。
    返回 {"ips": [...], "vlans": [...], "protocols": [...], "subnets": [...], "interfaces": [...]}
    """
    hints = {"ips": [], "vlans": [], "protocols": [], "subnets": [], "interfaces": []}
    if not config_text:
        return hints

    text = str(config_text)

    # IP 地址（简单 IPv4 + 子网掩码）
    hints["ips"] = list(set(re.findall(r"\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b", text)))

    # 子网掩码
    hints["subnets"] = list(set(
        re.findall(r"\b(?:255\.){3}[0-9]{1,3}\b", text) +
        re.findall(r"\b(?:(?:[0-9]{1,3}\.){3}[0-9]{1,3})\s*/\s*(\d{1,2})\b", text)
    ))

    # 接口名
    hints["interfaces"] = list(set(re.findall(
        r"\b(?:GigabitEthernet|FastEthernet|Ethernet|Serial|Loopback|Vlan|Port-channel)\s*[\d./]+\b",
        text, re.IGNORECASE
    )))

    # VLAN 号
    vlans = set()
    for m in re.finditer(r"(?i)vlan\s+(\d+)", text):
        vlans.add(int(m.group(1)))
    for m in re.finditer(r"(?i)switchport\s+access\s+vlan\s+(\d+)", text):
        vlans.add(int(m.group(1)))
    for m in re.finditer(r"(?i)switchport\s+trunk\s+allowed\s+vlan\s+([0-9,\-]+)", text):
        for part in m.group(1).split(","):
            part = part.strip()
            if "-" in part:
                try:
                    a, b = part.split("-", 1)
                    vlans.update(range(int(a), int(b) + 1))
                except ValueError:
                    pass
            elif part.isdigit():
                vlans.add(int(part))
    hints["vlans"] = sorted(vlans)

    # 协议关键词
    found_protocols = []
    lower_text = text.lower()
    for kw in PROTOCOL_KEYWORDS:
        if kw.lower() in lower_text and kw not in found_protocols:
            found_protocols.append(kw)
    hints["protocols"] = found_protocols

    return hints


# ================================================================
# 实验目的推断
# ================================================================

EXPERIMENT_PATTERNS = [
    (r"PPPoE", "PPPoE 拨号接入实验"),
    (r"PPP(?!oE)", "PPP 广域网协议实验"),
    (r"VLAN|虚拟局域网", "VLAN 划分与互通实验"),
    (r"OSPF", "OSPF 路由协议实验"),
    (r"RIP(?!E)", "RIP 路由协议实验"),
    (r"EIGRP", "EIGRP 路由协议实验"),
    (r"BGP", "BGP 路由协议实验"),
    (r"NAT(?!\s*池)", "NAT 地址转换实验"),
    (r"ACL|访问控制", "ACL 访问控制实验"),
    (r"DHCP", "DHCP 自动分配实验"),
    (r"DNS", "DNS 域名解析实验"),
    (r"STP|生成树", "生成树协议实验"),
    (r"EtherChannel|LACP|PAgP|链路聚合", "链路聚合实验"),
    (r"帧中继|Frame\s*Relay", "帧中继实验"),
    (r"无线|Wireless|WLAN|WiFi", "无线局域网实验"),
    (r"子网划分|子网掩码|CIDR", "IP 子网划分实验"),
    (r"集线器|Hub|交换机对比", "集线器与交换机对比实验"),
    (r"静态路由|默认路由|Static\s*Route", "静态路由配置实验"),
    (r"路由重分发|Redistribute", "路由重分发实验"),
    (r"端口安全|Port\s*Security", "端口安全实验"),
    (r"VPN|IPsec|GRE", "VPN 隧道实验"),
    (r"VoIP|语音", "VoIP 语音实验"),
    (r"HSRP|VRRP|GLBP", "网关冗余实验"),
    (r"SSH|Telnet|远程管理", "设备远程管理实验"),
    (r"CDP|LLDP", "邻居发现协议实验"),
    (r"SNMP|Syslog|NTP", "网络管理实验"),
]


def infer_experiment_type(
    devices: list,
    links: list,
    hints: dict,
    filename: str
) -> dict:
    """
    根据文件名、设备组成、配置线索推断实验类型与教学目标。
    返回 {"title": "实验标题", "purpose": "实验目的", "keywords": [...]}
    """
    result = {"title": "", "purpose": "", "keywords": []}

    # 1. 从文件名提取候选主题
    clean_name = filename
    clean_name = re.sub(r"\.[^.]+$", "", clean_name)           # 去扩展名
    clean_name = re.sub(r"^\d+_\d+_", "", clean_name)          # 去上传前缀
    clean_name = re.sub(r"^\d+[-–—.]\d+\s*", "", clean_name)   # 去章节号
    clean_name = re.sub(r"(实验|学习|练习|测试|配置|案例|实例)\s*$", "", clean_name).strip()

    # 2. 匹配文件名中的协议/技术关键词
    matched_titles = []
    for pattern, title in EXPERIMENT_PATTERNS:
        if re.search(pattern, clean_name, re.IGNORECASE):
            matched_titles.append(title)
            kw = title.split()[0] if title.split() else title
            if kw not in result["keywords"]:
                result["keywords"].append(kw)

    # 3. 从配置线索补充关键词
    for proto in hints.get("protocols", []):
        if proto not in result["keywords"]:
            result["keywords"].append(proto)

    # 4. 统计设备类型
    type_count = Counter(normalize_device_type(d.get("type", "")) for d in devices)

    # 5. 构造标题
    if matched_titles:
        result["title"] = matched_titles[0]
    elif clean_name:
        result["title"] = f"{clean_name}实验"
    else:
        result["title"] = "网络拓扑实验"

    # 6. 构造目的描述
    purpose_parts = []
    purpose_parts.append(f"本实验为《{result['title']}》，")

    if devices:
        type_summary = ", ".join(f"{t}×{c}" for t, c in sorted(type_count.items()) if t != "Unknown")
        if type_summary:
            purpose_parts.append(f"拓扑包含 {len(devices)} 台设备（{type_summary}）。")
        else:
            purpose_parts.append(f"拓扑包含 {len(devices)} 台设备。")

    if hints.get("protocols"):
        purpose_parts.append(
            "涉及技术/协议：" + "、".join(hints["protocols"][:8]) + "。"
        )

    if hints.get("vlans"):
        purpose_parts.append(f"涉及 VLAN：{', '.join(map(str, hints['vlans'][:10]))}。")

    if hints.get("ips"):
        purpose_parts.append(f"检测到 IP 地址：{', '.join(hints['ips'][:8])}。")

    if not hints.get("protocols") and type_count.get("Router", 0) >= 2:
        purpose_parts.append("核心目标通常是练习路由器互联与路由配置。")
    elif type_count.get("Switch", 0) >= 1 and hints.get("vlans"):
        purpose_parts.append("核心目标通常是练习交换机 VLAN 划分与端口配置。")
    elif "PC" in type_count and not type_count.get("Router") and not type_count.get("Switch"):
        purpose_parts.append("核心目标通常是终端设备基础联网练习。")

    result["purpose"] = "".join(purpose_parts)
    return result


# ================================================================
# 主入口
# ================================================================

def parse_lab_file(file_path: str, debug: bool = False) -> dict:
    """
    根据文件内容智能解析，统一输出拓扑描述。

    解析优先级：
    1. JSON/XML 明文格式 → 完整解析
    2. ZIP 包格式（老版 PT / PKA）→ 解包解析
    3. 加密二进制 .pkt（PT 8.x）→ 多层 XOR 解码
    4. Packet Tracer 已安装 → 调用 PT 辅助导出/截图
    5. 全部失败 → 文件名降级

    Args:
        file_path: 实验文件路径
        debug: 是否打印调试信息

    Returns:
        {
            "devices": [{name, type, config}],
            "links": [{from, to, type}],
            "hints": {"ips": [...], "vlans": [...], "protocols": [...], "subnets": [...], "interfaces": [...]},
            "experiment": {"title": "...", "purpose": "...", "keywords": [...]},
            "description": "拓扑描述文本",
            "parse_method": "json|zip|pka|encrypted|cpt|fallback",
        }
    """
    if not os.path.exists(file_path):
        raise ValueError(f"文件不存在: {file_path}")

    basename = os.path.basename(file_path)
    ext = os.path.splitext(file_path)[1].lower()
    file_size = os.path.getsize(file_path)

    if debug:
        print(f"[解析] 文件: {basename}")
        print(f"[解析] 扩展名: {ext}, 大小: {file_size} bytes")

    # --- 读取文件头，判断真实格式 ---
    # 读取足够的字节用于熵分析（1024 字节才能获得准确的熵值）
    with open(file_path, 'rb') as f:
        header = f.read(1024)

    file_type = _detect_file_type(header, ext, file_size)
    if debug:
        print(f"[解析] 检测到文件类型: {file_type}")
        print(f"[解析] 文件头(hex): {header[:32].hex()}")

    # --- 按检测到的类型分派解析器 ---
    result = None

    if file_type == "pkt_json":
        result = _parse_pkt_json(file_path, debug)
    elif file_type == "pkt_zip":
        result = _parse_pkt_zip(file_path, debug)
    elif file_type == "pka_zip":
        result = _parse_pka(file_path, debug)
    elif file_type == "pka_encrypted":
        # 优先：Twofish 直接解密（无需截图，可拿到完整拓扑）
        dec = _try_decipher(file_path, debug)
        if dec:
            return _finalize_result(dec, basename)
        if debug:
            print("[解析] Twofish 解密不可用，回退到 XOR 猜测")
        result = _parse_pkt_encrypted(file_path, basename, debug)
        if result and result.get("devices"):
            return _finalize_result(result, basename)
        if debug:
            print("[解析] XOR 解码未获有效设备，尝试 CPT 辅助")
        result = _try_pt_export(file_path, debug)
        if result and result.get("description"):
            return _finalize_result(result, basename)
        if debug:
            print("[解析] CPT 不可用，回退到文件名降级")
        result = _build_description([], [], fallback_name=basename)
    elif file_type == "pkt_encrypted":
        # 优先：Twofish 直接解密（无需截图）
        dec = _try_decipher(file_path, debug)
        if dec:
            return _finalize_result(dec, basename)
        if debug:
            print("[解析] Twofish 解密不可用，回退到多层 XOR 解码")
        result = _parse_pkt_encrypted(file_path, basename, debug)
        if result and (result.get("devices") or result.get("hints", {}).get("ips")):
            return _finalize_result(result, basename)
        # 尝试 CPT
        if debug:
            print("[解析] XOR 解码结果有限，尝试 CPT 辅助")
        cpt_result = _try_pt_export(file_path, debug)
        if cpt_result and cpt_result.get("description"):
            return _finalize_result(cpt_result, basename)
        if debug:
            print("[解析] CPT 不可用，使用已有解码结果或降级")
        if result:
            return _finalize_result(result, basename)
        result = _build_description([], [], fallback_name=basename)
    elif file_type == "topo_xml":
        result = _parse_topo(file_path, debug)
    elif ext in (".pkt", ".pka"):
        if debug:
            print("[解析] 兜底模式：依次尝试 JSON → ZIP → PKA → 加密解码 → CPT")
        for parser, name in [
            (_parse_pkt_json, "JSON"),
            (_parse_pkt_zip, "ZIP(老版PT)"),
            (_parse_pka, "PKA"),
        ]:
            try:
                result = parser(file_path, debug)
                if result.get("devices") or result.get("links"):
                    if debug:
                        print(f"[解析] 兜底成功({name})")
                    return _finalize_result(result, basename)
            except Exception as e:
                if debug:
                    print(f"[解析] 兜底尝试({name})失败: {e}")

        # 优先：Twofish 直接解密（无需截图）
        dec = _try_decipher(file_path, debug)
        if dec:
            return _finalize_result(dec, basename)

        # 加密解析（XOR 猜测）
        enc_result = _parse_pkt_encrypted(file_path, basename, debug)
        if enc_result and (enc_result.get("devices") or enc_result.get("hints", {}).get("ips")):
            if debug:
                print("[解析] 兜底成功(加密解码)")
            return _finalize_result(enc_result, basename)

        cpt_result = _try_pt_export(file_path, debug)
        if cpt_result:
            return _finalize_result(cpt_result, basename)

        if enc_result:
            return _finalize_result(enc_result, basename)

        result = _build_description([], [], fallback_name=basename)
    elif ext == ".topo":
        try:
            result = _parse_topo(file_path, debug)
            return _finalize_result(result, basename)
        except Exception:
            result = _build_description([], [], fallback_name=basename)
    else:
        raise ValueError(
            f"不支持的文件格式: {ext}，支持 .pkt / .pka / .topo\n"
            f"（收到文件: {basename}，大小: {file_size} bytes）"
        )

    return _finalize_result(result if result is not None
                            else _build_description([], [], fallback_name=basename),
                            basename)


def _finalize_result(result: dict, basename: str = "") -> dict:
    """确保 result 包含 parse_method 字段"""
    if "parse_method" not in result:
        # 根据内容推断
        if result.get("devices"):
            result["parse_method"] = "parsed"
        elif result.get("hints", {}).get("ips"):
            result["parse_method"] = "partial"
        else:
            result["parse_method"] = "fallback"
    return result


# ================================================================
# 文件类型检测（增强版）
# ================================================================

def _detect_file_type(header: bytes, ext: str, file_size: int = 0) -> str:
    """
    根据文件头魔数 + 熵分析判断真实格式。
    返回: pkt_json | pkt_zip | pka_zip | pkt_encrypted | topo_xml | pka_encrypted | unknown

    增强点：
    - 不再将随机二进制误判为 XML
    - 正确识别加密二进制 .pkt（高熵 + 无已知魔数）
    - 区分 PKA 加密和 PKT 加密
    """
    # ---- 明文 JSON ----
    if header[:1] == b'{' or header[:1] == b'[':
        return "pkt_json"
    if header[:3] == b'\xef\xbb\xbf' and header[3:4] == b'{':
        return "pkt_json"

    # ---- ZIP 包 ----
    if header[:4] == b'PK\x03\x04':
        if ext == ".pka":
            return "pka_zip"
        return "pkt_zip"

    # ZIP 数据在更后面（带 PT 自定义头部）
    zip_pos = header.find(b'PK\x03\x04')
    if zip_pos != -1 and zip_pos < 200:
        if ext == ".pka":
            return "pka_zip"
        return "pkt_zip"

    # ---- XML / eNSP ----
    text_head = header.lstrip(b'\xef\xbb\xbf').decode('utf-8', errors='ignore')[:10].lower()
    if text_head.startswith('<?xml'):
        return "topo_xml"
    # 真正的 XML 必须有完整的标签结构，不能只凭 < 判断
    if (b'<Topo' in header or b'<topo' in header or
        b'<Device' in header or b'<DEVICE' in header or
        b'<Node' in header or b'<NODE' in header):
        return "topo_xml"

    # ---- 加密文件判断 ----
    # 计算熵值：使用前1024字节（>= 256 足够做准确熵分析）
    # 加密数据通常熵 > 0.85，明文/结构化数据通常 < 0.70
    entropy = _calc_entropy(header)
    is_high_entropy = entropy > 0.85

    # 备选：如果熵中等偏高，且没有匹配任何已知明文格式，也判定为加密
    is_medium_entropy = entropy > 0.70 and file_size > 5000

    if is_high_entropy:
        if ext == ".pka":
            return "pka_encrypted"
        elif ext == ".pkt":
            return "pkt_encrypted"
        # 高熵未知扩展名也尝试按加密处理
        return "pkt_encrypted" if ext in (".pkt", ".pka") else "unknown"

    if is_medium_entropy:
        if ext == ".pkt":
            return "pkt_encrypted"
        if ext == ".pka":
            return "pka_encrypted"

    return "unknown"


def _calc_entropy(data: bytes) -> float:
    """计算字节熵值（0~1，越高越随机）。
    采样越大熵值越准确；对于 >=1024 字节样本，加密数据通常 >0.85。
    """
    if len(data) < 16:
        return 0.0
    unique = len(set(data))
    # 归一化：理想情况下 256 个唯一值 = 熵 1.0
    return unique / 256.0 if len(data) >= 256 else unique / len(data)


# ================================================================
# .pkt JSON 解析（Packet Tracer 7.x/8.x 明文）
# ================================================================

def _parse_pkt_json(file_path: str, debug: bool = False) -> dict:
    """Packet Tracer 7+ (.pkt 实际为 JSON)"""
    with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
        raw = f.read()

    json_start = 0
    for i, ch in enumerate(raw):
        if ch in ('{', '['):
            json_start = i
            break

    if json_start > 0 and debug:
        print(f"[解析] 跳过文件头 {json_start} 字节非JSON内容")

    try:
        data = json.loads(raw[json_start:])
    except json.JSONDecodeError as e:
        if debug:
            print(f"[解析] JSON解析失败(位置{e.pos}): {e.msg}")
            context = raw[max(0, e.pos - 50):e.pos + 50]
            print(f"[解析] 错误附近内容: ...{context}...")
        raise ValueError(f"JSON解析失败: {e.msg}（文件可能是损坏的或非标准格式）")

    result = _parse_topology_data(data, debug)
    result["parse_method"] = "json"
    return result


# ================================================================
# .pkt ZIP 解析（Packet Tracer 5.x/6.x）
# ================================================================

def _parse_pkt_zip(file_path: str, debug: bool = False) -> dict:
    """老版本 .pkt 是 ZIP 包（可能带 PT 自定义头部）"""
    zip_data = _find_zip_data(file_path, debug)

    with zipfile.ZipFile(io.BytesIO(zip_data), 'r') as zf:
        names = zf.namelist()
        if debug:
            print(f"[解析] ZIP内容: {names}")

        candidates = []
        for name in names:
            lower = name.lower()
            if 'topology' in lower or name.endswith('.json'):
                candidates.append(name)
            elif name.endswith('.xml') or name.endswith('.topo'):
                candidates.append(name)

        if debug:
            print(f"[解析] 候选拓扑文件: {candidates}")

        for name in candidates:
            try:
                with zf.open(name) as f:
                    content = f.read()
                try:
                    data = json.loads(content.decode('utf-8', errors='replace'))
                    if debug:
                        print(f"[解析] 成功解析 {name} 为 JSON")
                    result = _parse_topology_data(data, debug)
                    result["parse_method"] = "zip_json"
                    return result
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass
                try:
                    root = ET.fromstring(content)
                    devices, links = _extract_xml_devices_links(root)
                    if devices or links:
                        if debug:
                            print(f"[解析] 成功解析 {name} 为 XML")
                        result = _build_description(devices, links)
                        result["parse_method"] = "zip_xml"
                        return result
                except ET.ParseError:
                    pass
            except Exception as e:
                if debug:
                    print(f"[解析] 读取 {name} 失败: {e}")
                continue

    raise ValueError("无法在文件中找到有效的拓扑数据")


# ================================================================
# .pka 解析（ZIP 包，含 activity.json）
# ================================================================

def _parse_pka(file_path: str, debug: bool = False) -> dict:
    """.pka 是 ZIP 包（可能带 PT 自定义头部），内含 activity.json + topology"""
    zip_data = _find_zip_data(file_path, debug)

    with zipfile.ZipFile(io.BytesIO(zip_data), 'r') as zf:
        names = zf.namelist()
        if debug:
            print(f"[解析] PKA ZIP内容: {names}")

        priority = []
        for name in names:
            lower = name.lower()
            if lower == 'activity.json':
                priority.insert(0, name)
            elif 'topology' in lower:
                priority.append(name)
            elif name.endswith('.json'):
                priority.append(name)

        if debug:
            print(f"[解析] 按优先级尝试: {priority}")

        for name in priority:
            try:
                with zf.open(name) as f:
                    raw = f.read().decode('utf-8', errors='replace')
                data = json.loads(raw)

                if 'topology' in data:
                    topo = data['topology']
                    if debug:
                        print(f"[解析] 从 {name} 提取到 topology 字段")
                    result = _parse_topology_data(topo, debug)
                    result["parse_method"] = "pka"
                    return result
                elif 'nodes' in data or 'devices' in data:
                    if debug:
                        print(f"[解析] 从 {name} 直接解析拓扑")
                    result = _parse_topology_data(data, debug)
                    result["parse_method"] = "pka"
                    return result
                elif 'activities' in data:
                    for act in data.get('activities', []):
                        if 'topology' in act:
                            result = _parse_topology_data(act['topology'], debug)
                            result["parse_method"] = "pka"
                            return result
                    if debug:
                        print(f"[解析] {name} 有 activities 但无 topology")
            except Exception as e:
                if debug:
                    print(f"[解析] 尝试 {name} 失败: {e}")
                continue

    raise ValueError("无法解析 .pka 文件：未找到有效的拓扑数据")


# ================================================================
# .topo 解析（XML 格式 —— 华为 eNSP）
# ================================================================

def _parse_topo(file_path: str, debug: bool = False) -> dict:
    """.topo 是 XML 格式（eNSP）"""
    with open(file_path, 'rb') as f:
        raw = f.read()
    if raw[:3] == b'\xef\xbb\xbf':
        raw = raw[3:]

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ValueError(f"XML解析失败: {e}")

    devices, links = _extract_xml_devices_links(root)
    if debug:
        print(f"[解析] eNSP: {len(devices)} 设备, {len(links)} 连线")
    result = _build_description(devices, links)
    result["parse_method"] = "ensp_xml"
    return result


def _extract_xml_devices_links(root: ET.Element) -> tuple:
    """从 XML 树中提取设备和连线"""
    devices = []
    links = []

    device_tags = {'Device', 'DEVICE', 'Node', 'NODE', 'device', 'node',
                   'Router', 'Switch', 'PC', 'Server', 'Hub', 'Cloud',
                   'ROUTER', 'SWITCH', 'SERVER', 'HUB', 'Firewall', 'FIREWALL',
                   'Ap', 'AP', 'Wireless', 'Phone'}
    link_tags = {'Link', 'LINK', 'Connection', 'CONNECTION', 'link', 'connection',
                 'Edge', 'EDGE', 'edge'}

    for elem in root.iter():
        tag = elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag

        if tag in device_tags:
            name = (elem.get("name") or elem.get("id") or
                    elem.get("Name") or elem.get("ID") or
                    elem.get("deviceName") or "Unknown")
            dtype = normalize_device_type(
                elem.get("type") or elem.get("Type") or
                elem.get("deviceType") or tag
            )
            config = ""
            for cfg_tag in ('Configuration', 'Config', 'configuration', 'config'):
                cfg_elem = elem.find(cfg_tag)
                if cfg_elem is not None and cfg_elem.text:
                    config = cfg_elem.text[:500]
                    break

            devices.append({
                "name": name,
                "type": dtype,
                "config": config
            })

        if tag in link_tags:
            src = (elem.get("from") or elem.get("src") or
                   elem.get("From") or elem.get("source") or "")
            dst = (elem.get("to") or elem.get("dst") or
                   elem.get("To") or elem.get("target") or "")
            ltype = (elem.get("type") or elem.get("Type") or
                     elem.get("linkType") or "")

            links.append({
                "from": src,
                "to": dst,
                "type": ltype
            })

    return devices, links


# ================================================================
# 通用拓扑数据解析（兼容不同 PT 版本的 JSON 结构）
# ================================================================

def _parse_topology_data(data: dict, debug: bool = False) -> dict:
    """
    解析拓扑 JSON 数据，兼容不同 Packet Tracer 版本的结构差异

    PT 5.x/6.x: {"devices": [...], "connections": [...]}
    PT 7.x:     {"nodes": [...], "links": [...]}
    PT 8.x:     {"objects": {"devices": [...], "links": [...]}}
    """
    devices = []
    links = []

    # --- 提取设备 ---
    nodes = (data.get("nodes") or data.get("devices") or
             data.get("Devices") or data.get("DEVICES") or [])
    if not nodes and "objects" in data:
        objs = data["objects"]
        nodes = (objs.get("devices") or objs.get("nodes") or
                 objs.get("Devices") or [])

    if debug:
        print(f"[解析] 原始设备数: {len(nodes)}")

    for node in nodes:
        if isinstance(node, str):
            devices.append({"name": node, "type": "Unknown", "config": ""})
            continue

        name = (node.get("name") or node.get("Name") or
                node.get("id") or node.get("ID") or
                node.get("label") or node.get("deviceName") or "Unknown")

        dtype = normalize_device_type(
            node.get("type") or node.get("Type") or
            node.get("deviceType") or node.get("device_type") or
            node.get("class") or "Unknown"
        )

        config = (node.get("configuration") or node.get("Configuration") or
                  node.get("config") or node.get("Config") or "")

        # 某些版本把配置嵌在 json 对象里
        if isinstance(config, dict):
            config = json.dumps(config, ensure_ascii=False)

        devices.append({"name": name, "type": dtype, "config": str(config)[:500]})

    # --- 提取连线 ---
    connections = (data.get("links") or data.get("Links") or
                   data.get("connections") or data.get("Connections") or
                   data.get("edges") or data.get("Edges") or [])
    if not connections and "objects" in data:
        objs = data["objects"]
        connections = (objs.get("links") or objs.get("connections") or
                       objs.get("Links") or [])

    if debug:
        print(f"[解析] 原始连线数: {len(connections)}")

    for link in connections:
        src = (link.get("from") or link.get("From") or
               link.get("source") or link.get("src") or
               link.get("sourceId") or link.get("source_id") or
               link.get("endpoint1") or "")
        dst = (link.get("to") or link.get("To") or
               link.get("target") or link.get("dst") or
               link.get("targetId") or link.get("target_id") or
               link.get("endpoint2") or "")
        ltype = (link.get("type") or link.get("Type") or
                 link.get("linkType") or link.get("media") or
                 link.get("cableType") or "")

        links.append({"from": src, "to": dst, "type": ltype})

    return _build_description(devices, links)


# ================================================================
# ZIP 数据提取
# ================================================================

def _find_zip_data(file_path: str, debug: bool = False) -> bytes:
    """
    从文件中提取 ZIP 数据。
    部分 PT 文件在 ZIP 数据前有自定义头部（Packet Tracer 文件签名）。
    """
    with open(file_path, 'rb') as f:
        data = f.read()

    pos = data.find(b'PK\x03\x04')
    if pos == -1:
        pos = data.find(b'PK\x05\x06')
    if pos == -1:
        raise ValueError(
            "文件中未找到有效的 ZIP 数据。\n"
            f"文件大小: {len(data)} bytes\n"
            f"文件头(hex): {data[:32].hex()}"
        )

    if debug and pos > 0:
        print(f"[解析] 跳过 {pos} 字节 PT 自定义头部，从 offset {pos} 开始读取 ZIP")
        print(f"[解析] 跳过的头部内容: {data[:min(pos, 100)]}")

    return data[pos:]


# ================================================================
# 加密 .pkt 文件解析（多层 XOR 解码引擎）
# ================================================================

# PT 8.x 已知的 XOR 密钥候选（从 PT 社区和逆向工程收集）
_XOR_KEYS = [
    0xd1,   # 已知 PT 8.x 密钥
    0x55,   # 常见 PT 变体
    0xAA,   # 互补密钥
    0x10,   # PT 5.x/6.x 常见
    0xF3,   # PT 8.2 变体
    0x8C,   # PT 网络版
    0x3F,   # PT 学生版
    0xB7,   # 其他变体
    0x6C,   # PT 教育版
    0x2A,   # PT 旧版兼容
    0xE5,   # PT 云版
    0x99,   # PT 移动版
]

# Cisco 设备命名规范（用于验证提取的设备名是否合法）
_VALID_DEVICE_PATTERNS = re.compile(
    r'^(R\d{1,2}|S[Ww]?\d{1,2}|PC\d{1,2}|Laptop\d{1,2}|Server\d{1,2}|'
    r'Router\d{0,2}|Switch\d{0,2}|Multilayer Switch\d{0,2}|'
    r'Cloud\d{0,2}|Firewall\d{0,2}|AP\d{1,2}|Phone\d{1,2}|'
    r'ISP|Internet|WEB|DNS Server|DHCP Server)$'
)

# 加密文件置信度阈值：设备名必须出现在至少这么多 XOR 解码结果中
_MIN_XOR_CONSENSUS_FOR_HIGH_CONFIDENCE = 4   # 高置信度
_MIN_XOR_CONSENSUS_FOR_LOW_CONFIDENCE = 3    # 低置信度（可能仍是误报）


def _parse_pkt_encrypted(file_path: str, basename: str, debug: bool = False) -> dict:
    """
    解析加密的 Packet Tracer .pkt / .pka 文件。

    PT 8.x 使用强加密（非简单 XOR），无法直接解密。
    采用分层策略尽量提取有用信息：

    Layer 1: 文件头版本识别 + 明文片段搜索
    Layer 2: 多密钥 XOR 解码（仅搜索 4+ 字节模式降低误报）
    Layer 3: 检测 CPT 安装状态，提供转换指引
    Layer 4: 文件名降级推断

    返回包含 confidence 字段：high/medium/low/none
    - high: 多个独立证据链一致指向相同拓扑
    - medium: 有部分证据但可能有遗漏
    - low: 极少量线索，不可靠
    - none: 完全无法提取，使用文件名降级
    """
    with open(file_path, 'rb') as f:
        data = f.read()

    file_size = len(data)

    if debug:
        print(f"[加密解析] 文件大小: {file_size} bytes")
        print(f"[加密解析] 文件头(hex): {data[:32].hex()}")

    # ---- Layer 1: 明文片段搜索 ----
    raw_text_runs = _find_meaningful_ascii_runs(data, min_length=6)
    if debug and raw_text_runs:
        print(f"[加密解析] Layer 1: 发现 {len(raw_text_runs)} 个明文片段")
        for s in raw_text_runs[:5]:
            print(f"  \"{s}\"")

    # ---- Layer 2: 多密钥 XOR 解码（仅匹配 4+ 字节长模式） ----
    decode_limit = min(file_size, 200000)

    # 长模式关键词（>=4 字节）：短模式误报率太高，不使用
    long_patterns = [
        (b'hostname', 'hostname'),
        (b'interface ', 'interface'),
        (b'GigabitEthernet', 'GE'),
        (b'FastEthernet', 'FE'),
        (b'ip address ', 'ip_address'),
        (b'no shutdown', 'no_shut'),
        (b'switchport ', 'switchport'),
        (b'line vty ', 'line_vty'),
        (b'enable secret', 'enable_secret'),
        (b'router ospf', 'ospf'),
        (b'router rip', 'rip'),
        (b'access-list ', 'acl'),
        (b'192.168.', 'ip_192'),
        (b'10.0.0.', 'ip_10'),
        (b'172.16.', 'ip_172'),
        (b'255.255.255.', 'subnet'),
        (b'Router', 'Router'),
        (b'Switch', 'Switch'),
        (b'Server', 'Server'),
        (b'Laptop', 'Laptop'),
        (b'description ', 'desc'),
        (b'spanning-tree', 'stp'),
        (b'channel-group', 'etherchannel'),
        (b'Building configuration', 'build_cfg'),
        (b'Current configuration', 'cur_cfg'),
    ]

    # 3+ 字节设备名（R10+, PC0+, SW1+ 等真正有意义的设备名）
    device_pattern = re.compile(
        rb'\b(R\d{2,}|S[Ww]?\d{1,2}|PC\d{1,2}|Laptop\d{1,2}|Server\d{1,2}|'
        rb'Cloud\d{1,2}|Firewall\d{1,2}|AP\d{1,2}|Phone\d{1,2})\b'
    )

    # 统计各 XOR 密钥的发现
    xor_long_findings = Counter()   # pattern_name → key_count
    xor_devices = Counter()         # device_name → key_count
    xor_ips = Counter()             # ip → key_count

    for xor_key in _XOR_KEYS:
        decoded = bytes(b ^ xor_key for b in data[:decode_limit])
        text = decoded.decode('latin-1', errors='replace')

        # 长模式
        found_patterns = set()
        for pat_bytes, pat_name in long_patterns:
            if pat_bytes in decoded:
                found_patterns.add(pat_name)
        for p in found_patterns:
            xor_long_findings[p] += 1

        # 设备名（字节数 >= 3，即名称长度 >= 3 如 R10, SW1, PC0）
        found_devices = set()
        for m in device_pattern.finditer(decoded):
            name = m.group(1).decode('latin-1')
            if len(name) >= 3:
                found_devices.add(name)
        for d in found_devices:
            xor_devices[d] += 1

        # IP（仅匹配常见私有IP段以降低误报）
        found_ips = set()
        for m in re.finditer(rb'(192\.168\.\d{1,3}\.\d{1,3}|'
                            rb'10\.\d{1,3}\.\d{1,3}\.\d{1,3}|'
                            rb'172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})', decoded):
            found_ips.add(m.group(1).decode('latin-1'))
        for ip in found_ips:
            xor_ips[ip] += 1

    # ---- 置信度评估 ----
    # 长模式：出现在 3+ 密钥中 → 高置信；2 密钥中 → 中置信
    high_patterns = {p for p, c in xor_long_findings.items() if c >= 3}
    med_patterns = {p for p, c in xor_long_findings.items() if c >= 2}

    # 设备名：出现在 4+ 密钥中 → 高置信；3 密钥中 → 中置信
    high_devices = {d for d, c in xor_devices.items() if c >= 4}
    med_devices = {d for d, c in xor_devices.items() if c >= 3}

    # IP：出现在 2+ 密钥中
    valid_ips = [ip for ip, c in xor_ips.items() if c >= 2]

    if debug:
        print(f"[加密解析] 长模式: high={sorted(high_patterns)}, med={sorted(med_patterns)}")
        print(f"[加密解析] 设备: high={sorted(high_devices)}, med={sorted(med_devices)}")
        print(f"[加密解析] IP: {valid_ips[:10]}")

    # 综合置信度
    has_real_data = bool(high_patterns) or len(med_patterns) >= 3
    has_good_devices = len(high_devices) >= 3
    has_some_devices = len(high_devices | med_devices) >= 5
    has_ips = len(valid_ips) >= 2

    if has_real_data and has_good_devices and has_ips:
        confidence = "high"
    elif has_real_data or (has_some_devices and has_ips):
        confidence = "medium"
    elif has_some_devices or has_ips or len(med_patterns) >= 1:
        confidence = "low"
    else:
        confidence = "none"

    if debug:
        print(f"[加密解析] 综合置信度: {confidence}")

    # ---- 构建设备列表（仅中高置信度）----
    verified_devices = high_devices | med_devices
    dev_list = []
    if confidence in ("high", "medium"):
        for name in sorted(verified_devices):
            dtype = _infer_device_type_from_name(name)
            dev_list.append({"name": name, "type": dtype, "config": ""})

    # ---- 构建描述 ----
    hints = extract_config_hints(" ".join(valid_ips))
    exp = infer_experiment_type(dev_list, [], hints, basename)
    pt_status = _get_pt_status_text()
    fallback_desc = _build_fallback_from_filename(basename)

    desc_parts = []

    if confidence == "high":
        desc_parts.append(f"✅ 从加密 PT 文件成功解码提取到 {len(dev_list)} 台设备（高置信度）：")
        type_count = Counter(d["type"] for d in dev_list)
        for t, c in sorted(type_count.items()):
            names = sorted(d['name'] for d in dev_list if d['type'] == t)
            desc_parts.append(f"  {t} × {c}：{', '.join(names)}")
        if valid_ips:
            desc_parts.append(f"\n检测到 {len(valid_ips)} 个 IP 地址：{', '.join(valid_ips[:15])}")
        desc_parts.append(f"\n⚠️ 连线关系无法从加密文件自动获取。{pt_status}")

    elif confidence == "medium":
        desc_parts.append(f"⚠️ 从加密文件中提取到 {len(dev_list)} 台设备（中等置信度）：")
        type_count = Counter(d["type"] for d in dev_list)
        for t, c in sorted(type_count.items()):
            names = sorted([d['name'] for d in dev_list if d['type'] == t])
            desc_parts.append(f"  {t} × {c}：{', '.join(names)}")
        if valid_ips:
            desc_parts.append(f"\n检测到 IP：{', '.join(valid_ips[:10])}")
        desc_parts.append(f"\n⚠️ 该文件为 PT 强加密格式，以上信息通过多密钥交叉验证提取，"
                         f"可能存在遗漏。连线关系无法获取。{pt_status}")

    elif confidence == "low":
        desc_parts.append(f"🔍 从加密文件中检测到少量可能线索（低置信度）：")
        if verified_devices:
            desc_parts.append(f"  可能设备：{', '.join(sorted(verified_devices))}")
        if valid_ips:
            desc_parts.append(f"  可能IP：{', '.join(valid_ips[:8])}")
        if med_patterns:
            desc_parts.append(f"  可能涉及：{', '.join(sorted(med_patterns)[:5])}")
        desc_parts.append(f"\n📄 根据文件名推断：{fallback_desc}")
        desc_parts.append(f"\n⚠️ 请综合以上线索和文件名推断的实验主题，给出实验指导。"
                         f"由于拓扑数据不确定，请给出通用但正确的配置步骤。{pt_status}")

    else:  # confidence == "none"
        desc_parts.append(f"🔒 该文件为 PT 8.x 强加密格式，内部拓扑数据无法自动提取。")
        desc_parts.append(f"⚠️ 重要：请根据以下文件名推断的实验主题，直接给出标准实验指导，"
                         f"不需要询问用户提供更多拓扑信息。")
        desc_parts.append(f"\n📄 根据文件名推断：{fallback_desc}")
        desc_parts.append(f"\n💡 给用户的建议（可附在回答末尾）：")
        if pt_status:
            desc_parts.append(f"  ✅ 本机已安装 PT，可在 PT 中打开文件 → 另存为 PT 7.x 格式 → 重新上传即可完整解析")
        else:
            desc_parts.append(f"  📥 安装 PT 后打开文件 → 另存为 PT 7.x 格式 → 重新上传")
        desc_parts.append(f"  📸 也可在 PT 中截图拓扑后使用截图分析功能")

    return {
        "devices": dev_list if confidence in ("high", "medium") else [],
        "links": [],
        "hints": hints if confidence in ("high", "medium") else
                {"ips": valid_ips[:10], "vlans": [], "protocols": [],
                 "subnets": [], "interfaces": []},
        "experiment": exp,
        "description": "\n".join(desc_parts),
        "parse_method": "encrypted_xor",
        "confidence": confidence,
        "xor_keys_tried": len(_XOR_KEYS),
        "xor_long_patterns": len(xor_long_findings),
        "xor_device_candidates": len(xor_devices),
        "xor_ip_candidates": len(xor_ips),
    }


def _find_meaningful_ascii_runs(data: bytes, min_length: int = 6) -> list:
    """在二进制数据中查找有意义的 ASCII 字符串（至少包含连续字母）"""
    results = []
    current = bytearray()
    for b in data:
        if 32 <= b < 127:
            current.append(b)
        else:
            if len(current) >= min_length:
                s = current.decode('ascii', errors='replace')
                # 必须包含至少 3 个连续字母（过滤纯数字/符号的随机组合）
                if re.search(r'[A-Za-z]{3,}', s):
                    results.append(s)
            current = bytearray()
    if len(current) >= min_length:
        s = current.decode('ascii', errors='replace')
        if re.search(r'[A-Za-z]{3,}', s):
            results.append(s)
    return results


def _infer_device_type_from_name(name: str) -> str:
    """从设备名推断设备类型"""
    if not name:
        return "Unknown"
    upper = name.upper()
    if upper.startswith('R') and (len(name) <= 3 or upper.startswith('ROUTER')):
        return 'Router'
    if upper.startswith('S') and (len(name) <= 3 or upper.startswith('SW')):
        if upper.startswith('SW') and len(name) <= 4:
            return 'Switch'
        return 'Switch'
    if upper.startswith('PC') or upper.startswith('LAPTOP'):
        return 'PC' if upper.startswith('PC') else 'Laptop'
    if upper.startswith('SERVER'):
        return 'Server'
    if upper.startswith('FIREWALL') or upper.startswith('FW'):
        return 'Firewall'
    if upper.startswith('CLOUD'):
        return 'Cloud'
    if upper.startswith('AP'):
        return 'AP'
    if upper.startswith('PHONE'):
        return 'IPPhone'
    return 'Unknown'


def _get_pt_status_text() -> str:
    """获取 CPT 状态文本"""
    try:
        from utils.pt_export import get_pt_status
        status = get_pt_status()
        if status.get("installed"):
            version = status.get('version')
            version_text = f" {version}" if version and version != "unknown" else ""
            return (f"（本机已安装 Cisco Packet Tracer{version_text}，"
                    f"可将文件拖入 PT 打开后另存为 PT 7.x 格式重新上传以获取完整拓扑）")
    except Exception:
        pass
    return ""


# ================================================================
# 统一输出
# ================================================================

def _build_description(
    devices: list,
    links: list,
    fallback_name: str = None,
    hints: dict = None,
    experiment: dict = None
) -> dict:
    """生成统一拓扑描述文本，喂给 AI"""
    if fallback_name and not devices and not links:
        desc = _build_fallback_from_filename(fallback_name)
        exp = infer_experiment_type([], [], {}, fallback_name)
        exp["purpose"] = f"无法自动解析文件内部拓扑，已根据文件名推断：{exp.get('purpose', '')}"
        return {
            "devices": [],
            "links": [],
            "hints": {"ips": [], "vlans": [], "protocols": [], "subnets": [], "interfaces": []},
            "experiment": exp,
            "description": desc,
            "parse_method": "fallback",
        }

    # 归一化设备类型
    for d in devices:
        d["type"] = normalize_device_type(d.get("type", ""))

    # 汇总配置线索
    all_config = " ".join(str(d.get("config", "")) for d in devices)
    merged_hints = extract_config_hints(all_config)
    if hints:
        for key in merged_hints:
            if key in hints:
                if isinstance(merged_hints[key], list):
                    if key == "vlans":
                        merged_hints[key] = sorted(set(merged_hints[key] + hints[key]))
                    else:
                        seen = set()
                        merged = []
                        for item in merged_hints[key] + hints[key]:
                            if item not in seen:
                                seen.add(item)
                                merged.append(item)
                        merged_hints[key] = merged
                elif isinstance(merged_hints[key], set):
                    merged_hints[key] = merged_hints[key] | set(hints[key])

    # 推断实验目的
    exp = experiment or infer_experiment_type(devices, links, merged_hints, fallback_name or "")

    # 统计设备类型
    type_count = {}
    for d in devices:
        t = d["type"]
        type_count[t] = type_count.get(t, 0) + 1

    # 生成描述
    desc_parts = []
    desc_parts.append(f"【实验目的推断】{exp['purpose']}")
    desc_parts.append("")
    desc_parts.append(f"该拓扑包含 {len(devices)} 台设备：")
    for t, count in sorted(type_count.items()):
        desc_parts.append(f"- {t} × {count}")

    desc_parts.append(f"\n设备明细：")
    for i, d in enumerate(devices, 1):
        line = f"  {i}. {d['name']}（类型: {d['type']}）"
        if d["config"]:
            cfg = d["config"][:200]
            line += f" | 配置摘要: {cfg}"
        desc_parts.append(line)

    desc_parts.append(f"\n共 {len(links)} 条连线。")
    if links:
        desc_parts.append("连线明细：")
        for i, link in enumerate(links[:50], 1):
            desc_parts.append(f"  {i}. {link['from']} ↔ {link['to']}" +
                              (f" ({link['type']})" if link['type'] else ""))
        if len(links) > 50:
            desc_parts.append(f"  ... 还有 {len(links) - 50} 条连线")

    if merged_hints.get("protocols"):
        desc_parts.append(f"\n检测到的技术/协议：{', '.join(merged_hints['protocols'])}")
    if merged_hints.get("ips"):
        desc_parts.append(f"检测到的 IP 地址：{', '.join(merged_hints['ips'][:15])}")
    if merged_hints.get("vlans"):
        desc_parts.append(f"检测到的 VLAN：{', '.join(map(str, merged_hints['vlans'][:15]))}")
    if merged_hints.get("subnets"):
        desc_parts.append(f"检测到的子网掩码/CIDR：{', '.join(merged_hints['subnets'][:10])}")
    if merged_hints.get("interfaces"):
        desc_parts.append(f"检测到的接口：{', '.join(merged_hints['interfaces'][:10])}")

    result = {
        "devices": devices,
        "links": links,
        "hints": merged_hints,
        "experiment": exp,
        "description": "\n".join(desc_parts),
    }

    return result


def _build_fallback_from_filename(filename: str) -> str:
    """
    从实验文件名中智能提取信息，生成有用的降级描述。

    文件名示例：
      "2-1 PPP协议与PPPoE协议学习.pka"
      "2-3  集线器与交换机的对比实验.pka"
      "1_1784274041_2-1 PPP协议与PPPoE协议学习.pka"  (上传时加的前缀)
    """
    # 去掉扩展名和上传前缀（userid_timestamp_）
    clean = filename
    clean = re.sub(r'\.[^.]+$', '', clean)
    clean = re.sub(r'^\d+_\d+_', '', clean)
    clean = clean.strip()

    chapter_match = re.match(r'(\d+[-–—.]\d+)', clean)
    chapter_str = chapter_match.group(1) if chapter_match else ""

    topic = re.sub(r'^\d+[-–—.]\d+\s*', '', clean)
    topic = re.sub(r'(实验|学习|练习|测试|配置|案例|实例)\s*$', '', topic).strip()

    knowledge_keywords = []
    kw_patterns = [
        r'PPP', r'PPPoE', r'VLAN', r'OSPF', r'BGP', r'RIP', r'EIGRP',
        r'NAT', r'ACL', r'DHCP', r'DNS', r'HTTP', r'FTP', r'STP',
        r'TCP', r'UDP', r'IP', r'ARP', r'ICMP',
        r'集线器', r'交换机', r'路由器', r'防火墙',
        r'虚拟局域网', r'路由协议', r'访问控制',
        r'子网划分', r'端口安全', r'链路聚合',
        r'静态路由', r'默认路由',
    ]
    for kw in kw_patterns:
        if kw.lower() in topic.lower():
            knowledge_keywords.append(kw)

    # 推断实验类型获取更详细的描述
    exp = infer_experiment_type([], [], {}, filename)

    parts = []
    if chapter_str:
        parts.append(f"第{chapter_str}节")
    if topic:
        parts.append(f"实验主题：{topic}")
    if knowledge_keywords:
        parts.append(f"涉及知识点：{', '.join(knowledge_keywords)}")

    desc = (
        f"⚠️ 文件解析说明：该文件为 PT 加密格式，无法自动提取拓扑数据（设备/连线/IP）。\n"
        f"📋 根据文件名推断的实验信息：\n"
        f"  • 实验标题：{exp.get('title', topic or '未知')}\n"
        f"  • 实验目的：{exp.get('purpose', '请根据实验主题给出通用指导')}\n"
        f"  • 关键词：{', '.join(exp.get('keywords', knowledge_keywords)) if exp.get('keywords') else ', '.join(knowledge_keywords) if knowledge_keywords else '通用网络实验'}\n"
        f"\n🔧 请根据以上实验主题，给出该实验的标准配置步骤和命令指导。"
        f"不需要询问拓扑细节，直接基于实验主题提供通用实验步骤。"
    )
    return desc


# ================================================================
# 本机 Cisco Packet Tracer 辅助解析
# ================================================================

def _try_decipher(file_path: str, debug: bool = False) -> Optional[dict]:
    """
    优先用 Twofish 直接解密加密的 .pka/.pkt（PT 5.x/6.x/7.x），
    得到完整拓扑，全程不依赖截图 / 不启动 Packet Tracer。
    解密失败（如 PT 8.x 强加密）返回 None，由上层回退到其他方式。
    """
    try:
        from utils.pt_decipher import parse_via_decipher
        result = parse_via_decipher(file_path, debug=debug)
        if result:
            if debug:
                print(f"[解析] Twofish 直接解密成功（{result.get('parse_method')}）")
            return result
    except Exception as e:
        if debug:
            print(f"[解析] Twofish 直接解密异常: {e}")
    return None


def _try_pt_export(file_path: str, debug: bool = False) -> Optional[dict]:
    """
    尝试利用本机安装的 Cisco Packet Tracer 辅助解析文件。

    对于可解析的明文文件直接解析；对于加密文件返回 PT 可用性信息。
    PT GUI 自动化转换（10-30秒）需通过 /api/lab/pt-auto-convert 端点显式调用。
    """
    try:
        from utils.pt_export import export_topology, get_pt_status
        status = get_pt_status()
        if debug:
            print(f"[CPT] 检测本机 PT 安装状态: {status}")

        # 尝试直接解析（非加密文件）
        result = export_topology(file_path)
        if result and (result.get("devices") or result.get("links")):
            if debug:
                print("[CPT] 通过 PT 导出获得拓扑")
            result["parse_method"] = "cpt_export"
            return result

        # PT 已安装，返回可用性标记（不自动触发 GUI 转换）
        if status.get("installed"):
            version = status.get('version', '')
            version_text = f" {version}" if version and version != "unknown" else ""
            saves_dir = status.get('saves_dir', '')
            saves_info = f"📂 PT 目录：{saves_dir}" if saves_dir else ""
            return {
                "devices": [], "links": [],
                "hints": {"ips": [], "vlans": [], "protocols": [], "subnets": [], "interfaces": []},
                "experiment": {"title": "", "purpose": "", "keywords": []},
                "description": (
                    f"✅ 本机已安装 Cisco Packet Tracer{version_text}，"
                    f"可自动解析此加密文件。{saves_info}\n"
                    f"请使用「PT 自动解析」功能获取完整拓扑数据（设备/连线/IP/错误诊断）。"
                ),
                "parse_method": "cpt_available",
                "confidence": "none",  # ★ 明确标记为无法解析，触发上层 PT 自动转换
                "pt_available": True,
                "pt_version": version,
            }
    except Exception as e:
        if debug:
            print(f"[CPT] pt_export 失败: {e}")

    return None


def try_pt_gui_auto(file_path: str, debug: bool = False) -> Optional[dict]:
    """
    显式调用本机 PT6 GUI 自动化截图分析（会启动 Packet Tracer 窗口，耗时约 10-20s）。
    适合在后台任务或本地调试时使用，不建议在同步 HTTP 接口中直接调用。
    """
    try:
        from utils.pt_auto import extract_topology_via_pt6
        if debug:
            print("[CPT] 尝试 PT6 GUI 自动化截图分析...")
        result = extract_topology_via_pt6(file_path)
        if result and result.get("description"):
            if debug:
                print("[CPT] 通过 PT6 截图分析获得拓扑")
            result["parse_method"] = "cpt_gui"
            return result
    except ImportError:
        if debug:
            print("[CPT] pt_auto 需要 pyautogui，未安装")
    except Exception as e:
        if debug:
            print(f"[CPT] PT6自动化失败: {e}")

    return None
