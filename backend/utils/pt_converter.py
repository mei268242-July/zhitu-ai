"""
Packet Tracer 文件自动解析器 —— 通过 PT 截图 + AI 视觉分析提取拓扑

原理：
  1. 启动本机 Cisco Packet Tracer 打开加密 .pkt/.pka 文件
  2. 截图拓扑画布
  3. 发送 qwen-vl-plus 视觉模型分析
  4. 返回结构化拓扑数据（设备、连线、IP、VLAN、错误诊断）

依赖：
    pip install pyautogui pygetwindow pillow

用法：
    python utils/pt_converter.py <文件路径>
"""
import os
import subprocess
import time
import json
import io
import base64
import re
import sys
import tempfile
from pathlib import Path


# ================================================================
# PT 安装检测
# ================================================================

_KNOWN_PT_PATHS = [
    r"D:\Program Files\Cisco Packet Tracer 8.1.0\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 8.2.2\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 8.2.1\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 8.1.1\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 8.0.0\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 7.3.1\bin\PacketTracer.exe",
    r"C:\Program Files\Cisco Packet Tracer 7.3.0\bin\PacketTracer.exe",
]


def find_pt_exe() -> str | None:
    """查找 PT 可执行文件"""
    for path in _KNOWN_PT_PATHS:
        if os.path.exists(path):
            return path
    for base in [r"D:\Program Files", r"C:\Program Files", r"C:\Program Files (x86)"]:
        if not os.path.isdir(base):
            continue
        for entry in os.listdir(base):
            if "cisco" in entry.lower() and "packet" in entry.lower():
                exe = os.path.join(base, entry, "bin", "PacketTracer.exe")
                if os.path.exists(exe):
                    return exe
    try:
        import winreg
        for root in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
            for subkey in [r"SOFTWARE\Cisco Packet Tracer", r"SOFTWARE\WOW6432Node\Cisco Packet Tracer"]:
                try:
                    key = winreg.OpenKey(root, subkey)
                    path, _ = winreg.QueryValueEx(key, "InstallDir")
                    winreg.CloseKey(key)
                    exe = os.path.join(path, "bin", "PacketTracer.exe")
                    if os.path.exists(exe):
                        return exe
                except OSError:
                    pass
    except Exception:
        pass
    return None


def get_pt_info() -> dict:
    """获取 PT 安装信息"""
    pt_exe = find_pt_exe()
    if not pt_exe:
        return {"installed": False}
    pt_dir = os.path.dirname(os.path.dirname(pt_exe))
    saves_dir = os.path.join(pt_dir, "saves")
    return {
        "installed": True,
        "exe_path": pt_exe,
        "install_dir": pt_dir,
        "saves_dir": saves_dir if os.path.isdir(saves_dir) else None,
        "version": _detect_version(pt_exe),
    }


def _detect_version(pt_exe: str) -> str:
    try:
        import win32api
        info = win32api.GetFileVersionInfo(pt_exe, "\\")
        ms, ls = info['FileVersionMS'], info['FileVersionLS']
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        pass
    m = re.search(r'(\d+\.\d+\.\d+)', os.path.dirname(os.path.dirname(pt_exe)))
    return m.group(1) if m else "unknown"


# ================================================================
# 核心：PT 截图 + AI 视觉分析
# ================================================================

def parse_via_pt(file_path: str, output_dir: str = None) -> dict:
    """
    通过 PT 打开文件 → 截图 → AI 视觉分析 → 返回拓扑数据。

    Args:
        file_path: 加密 .pkt/.pka 文件路径
        output_dir: 截图保存目录（None=使用 uploads/lab 目录）

    Returns:
        {"devices": [...], "links": [...], "description": "...", ...}
    """
    pt_exe = find_pt_exe()
    if not pt_exe:
        return {
            "devices": [], "links": [],
            "description": "❌ 未检测到 Cisco Packet Tracer 安装。请安装 PT 8.x 后重试。",
            "parse_method": "pt_not_found",
        }

    try:
        import pyautogui
        import pygetwindow as gw
    except ImportError:
        return {
            "devices": [], "links": [],
            "description": "❌ 缺少依赖库。请运行: pip install pyautogui pygetwindow pillow",
            "parse_method": "no_pyautogui",
        }

    abs_path = os.path.abspath(file_path)
    if not os.path.exists(abs_path):
        return {"devices": [], "links": [], "description": "❌ 文件不存在", "parse_method": "error"}

    if output_dir is None:
        output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads", "lab")
    os.makedirs(output_dir, exist_ok=True)

    print(f"[PT] 启动 Packet Tracer...")
    print(f"[PT] 文件: {os.path.basename(file_path)}")

    # ---- Step 1: 启动 PT ----
    proc = subprocess.Popen(
        [pt_exe, abs_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    # ---- Step 2: 等待加载并关闭登录对话框 ----
    print("[PT] 等待加载（5秒）...")
    time.sleep(5)

    import pyautogui
    import pygetwindow as gw

    # PT 8.x 可能弹出登录对话框，尝试用 Escape 关闭（不用 Alt+F4，避免误关浏览器）
    print("[PT] 关闭可能的登录对话框...")
    time.sleep(2)
    # 多次按 Escape 关闭可能的弹窗（比 Alt+F4 安全得多）
    for _ in range(2):
        pyautogui.press('escape')
        time.sleep(1)
    time.sleep(1)

    # 等待主窗口完全渲染
    print("[PT] 等待拓扑渲染（6秒）...")
    time.sleep(6)

    # 查找 PT 窗口（不强制激活/最大化，避免干扰用户桌面）
    pt_window = None
    for _ in range(5):
        for title in ["Packet Tracer", "Cisco Packet Tracer"]:
            windows = gw.getWindowsWithTitle(title)
            if windows:
                pt_window = windows[0]
                break
        if pt_window:
            break
        time.sleep(2)

    if pt_window:
        try:
            # 仅恢复窗口（如果最小化），不强制最大化或置顶
            if pt_window.isMinimized:
                pt_window.restore()
            time.sleep(1)
        except Exception:
            pass
    else:
        print("[PT] 警告: 未找到 PT 窗口，截图可能为空")

    # ---- Step 3: 截图 ----
    print("[PT] 截图拓扑...")
    screenshot = pyautogui.screenshot()
    buf = io.BytesIO()
    screenshot.save(buf, format="PNG")
    img_b64 = base64.b64encode(buf.getvalue()).decode()
    print(f"   截图大小: {len(img_b64)} chars")

    # 保存截图到文件
    basename = os.path.splitext(os.path.basename(file_path))[0]
    safe_name = re.sub(r'[<>:"/\\|?*()]', '_', basename)
    screenshot_path = os.path.join(output_dir, f"pt_{safe_name}_{int(time.time())}.png")
    screenshot.save(screenshot_path)
    print(f"   截图已保存: {screenshot_path}")

    # ---- Step 4: 关闭 PT ----
    print("[PT] 关闭 PT...")
    try:
        if pt_window:
            pt_window.close()
    except Exception:
        pass
    time.sleep(1)
    try:
        proc.terminate()
    except Exception:
        pass

    # ---- Step 5: AI 视觉分析 ----
    print("[PT] 调用 AI 视觉分析...")
    result = _analyze_via_ai(img_b64, os.path.basename(file_path))
    result["_screenshot_path"] = screenshot_path
    result["parse_method"] = "pt_screenshot_ai"
    return result


# ================================================================
# AI 视觉分析
# ================================================================

def _analyze_via_ai(screenshot_b64: str, filename: str) -> dict:
    """发送截图给 qwen-vl-plus 分析拓扑"""

    # 确保 backend 目录在 Python path 中（兼容直接运行和导入两种方式）
    import sys as _sys
    _backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _backend_dir not in _sys.path:
        _sys.path.insert(0, _backend_dir)

    # 获取 API 配置（视觉通道：与全局一致走 config.VL_*，DeepSeek 用 deepseek-flash 收图）
    QWEN_API_KEY = ""
    QWEN_BASE_URL = ""
    try:
        from config import VL_API_KEY as ak, VL_BASE_URL as bu
        QWEN_API_KEY = ak or ""
        QWEN_BASE_URL = bu or ""
    except Exception as e:
        print(f"[PT Vision] config 导入失败: {e}, 尝试环境变量...")
        import os as _os
        QWEN_API_KEY = _os.getenv("VL_API_KEY", "") or _os.getenv("QWEN_API_KEY", "")
        QWEN_BASE_URL = _os.getenv("VL_BASE_URL", "") or _os.getenv("QWEN_BASE_URL", "")

    if not QWEN_API_KEY:
        return {
            "devices": [], "links": [],
            "description": "❌ AI API Key 未配置，无法进行视觉分析。",
            "parse_method": "no_api_key",
        }

    prompt = f"""你是一个计算机网络实验专家。请仔细分析这张 Cisco Packet Tracer 拓扑截图（文件: {filename}），按以下 JSON 格式输出（只输出 JSON，不要 markdown 代码块）：

{{
  "devices": [
    {{"name": "设备名", "type": "Router/Switch/PC/Server/Laptop/Cloud/Firewall", "interfaces": ["接口如G0/0"], "config_hint": "关键配置摘要"}}
  ],
  "links": [
    {{"from": "设备A", "to": "设备B", "from_port": "源端口", "to_port": "目标端口", "type": "线缆类型"}}
  ],
  "ips": [
    {{"device": "设备名", "interface": "接口", "ip": "IP地址/前缀"}}
  ],
  "vlans": [
    {{"id": 10, "name": "VLAN名称", "members": ["所属设备"]}}
  ],
  "routing": ["路由协议"],
  "topology_type": "拓扑类型描述",
  "analysis": "拓扑整体分析（2-3句）",
  "errors": ["配置错误1", "配置错误2"],
  "suggestions": ["修正建议（含Cisco和华为命令示例）"]
}}

重要要求：
1. 仔细识别每个设备的名称标签、型号、接口信息
2. 如果设备配置窗口中有 IP 地址，请标注
3. 如果设备配置窗口中有 VLAN 配置，请标注
4. 检查 IP 地址冲突、子网掩码不匹配、VLAN 配置错误等常见问题
5. 每条修正建议同时给出 Cisco PT 命令 和 华为 eNSP 命令"""

    try:
        import requests
        from config import VL_MODEL as _VL_MODEL
        _vision_payload = {
            "model": _VL_MODEL,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}},
                    {"type": "text", "text": prompt}
                ]
            }],
            "temperature": 0.3,
            "max_tokens": 4096,
        }
        if "deepseek.com" in QWEN_BASE_URL:
            # DeepSeek v4 默认开思考：不关会把 max_tokens 花在 reasoning 上，content 为空
            _vision_payload["thinking"] = {"type": "disabled"}
        resp = requests.post(
            QWEN_BASE_URL,
            headers={
                "Authorization": f"Bearer {QWEN_API_KEY}",
                "Content-Type": "application/json",
            },
            json=_vision_payload,
            timeout=45  # VL 模型通常 10-20s 返回，45s 足够
        )
        resp.raise_for_status()
        raw_content = resp.json()["choices"][0]["message"]["content"]

        # 清理 AI 输出（去除可能的 markdown 代码块）
        content = raw_content.strip()
        if content.startswith("```"):
            content = re.sub(r'^```(?:json)?\s*\n?', '', content)
            content = re.sub(r'\n?```\s*$', '', content)

        # 解析 JSON
        try:
            from utils.json_cleaner import clean_json
            parsed = clean_json(content)
        except Exception:
            parsed = json.loads(content)

        # 构建统一输出
        devices = []
        for d in parsed.get("devices", []):
            if isinstance(d, dict):
                devices.append({
                    "name": d.get("name", "?"),
                    "type": d.get("type", "Unknown"),
                    "config": d.get("config_hint", ""),
                })

        links = []
        for link in parsed.get("links", []):
            if isinstance(link, dict):
                links.append({
                    "from": link.get("from", "?"),
                    "to": link.get("to", "?"),
                    "type": link.get("type", link.get("from_port", "") + " ↔ " + link.get("to_port", "")),
                })

        ips = parsed.get("ips", [])
        errors = parsed.get("errors", [])
        suggestions = parsed.get("suggestions", [])
        analysis = parsed.get("analysis", "")
        vlans = parsed.get("vlans", [])
        routing = parsed.get("routing", [])

        # 生成描述
        desc_parts = []
        desc_parts.append(f"【拓扑分析】（由 AI 视觉模型自动分析 PT 截图）")
        desc_parts.append(f"\n{analysis}")

        desc_parts.append(f"\n\n📋 设备清单（{len(devices)}台）：")
        for d in devices:
            cfg = f" | {d['config']}" if d.get('config') else ""
            desc_parts.append(f"  - {d['name']}（{d['type']}）{cfg}")

        desc_parts.append(f"\n\n🔗 连线关系（{len(links)}条）：")
        for l in links:
            desc_parts.append(f"  - {l['from']} ↔ {l['to']}（{l.get('type','')}）")

        if ips:
            desc_parts.append(f"\n\n🌐 IP 地址分配：")
            for ip in ips:
                if isinstance(ip, dict):
                    desc_parts.append(f"  - {ip.get('device','?')} {ip.get('interface','?')}: {ip.get('ip','?')}")

        if vlans:
            desc_parts.append(f"\n\n📡 VLAN 配置：")
            for v in vlans:
                if isinstance(v, dict):
                    desc_parts.append(f"  - VLAN {v.get('id','?')} ({v.get('name','?')}): {', '.join(v.get('members',[]))}")

        if routing:
            desc_parts.append(f"\n\n🔀 路由协议：{', '.join(routing)}")

        if errors:
            desc_parts.append(f"\n\n⚠️ 发现的错误（{len(errors)}个）：")
            for i, e in enumerate(errors, 1):
                desc_parts.append(f"  {i}. {e}")

        if suggestions:
            desc_parts.append(f"\n\n✅ 修正建议：")
            for i, s in enumerate(suggestions, 1):
                desc_parts.append(f"  {i}. {s}")

        # 提取 hints
        ip_list = []
        for ip in ips:
            if isinstance(ip, dict):
                ip_list.append(ip.get("ip", ""))
            elif isinstance(ip, str):
                ip_list.append(ip)

        vlan_ids = [v.get("id") for v in vlans if isinstance(v, dict)]

        return {
            "devices": devices,
            "links": links,
            "hints": {
                "ips": ip_list,
                "vlans": vlan_ids,
                "protocols": routing,
                "subnets": [],
                "interfaces": [],
            },
            "experiment": {
                "title": f"{filename}实验",
                "purpose": analysis,
                "keywords": routing,
            },
            "description": "\n".join(desc_parts),
            "_ai_raw": raw_content,
            "_ai_errors": errors,
            "_ai_suggestions": suggestions,
        }

    except Exception as e:
        print(f"[PT AI] 分析失败: {e}")
        import traceback
        traceback.print_exc()
        return {
            "devices": [], "links": [],
            "description": f"❌ AI 视觉分析失败: {str(e)}",
            "parse_method": "ai_failed",
        }


# ================================================================
# 命令行入口
# ================================================================

if __name__ == "__main__":
    if len(sys.argv) < 2:
        info = get_pt_info()
        print("PT Converter - 解析加密 Packet Tracer 文件")
        print(f"  PT 状态: {json.dumps(info, indent=2, ensure_ascii=False)}")
        print(f"  用法: python pt_converter.py <文件路径>")
        sys.exit(0)

    result = parse_via_pt(sys.argv[1])
    print("\n" + "=" * 60)
    print("✅ 解析完成！")
    print("=" * 60)
    print(f"方法: {result.get('parse_method')}")
    print(f"设备: {len(result.get('devices', []))}")
    for d in result.get('devices', []):
        print(f"  - {d['name']} ({d['type']})")
    print(f"连线: {len(result.get('links', []))}")
    for l in result.get('links', []):
        print(f"  - {l.get('from','?')} ↔ {l.get('to','?')}")
    print(f"\n{result.get('description','')[:1000]}")
