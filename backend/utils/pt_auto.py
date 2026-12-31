"""
PT6 自动化拓扑提取

通过 GUI 自动化控制 Packet Tracer 6.2：
1. 启动 PT6 打开实验文件
2. 自动截图
3. 发给 qwen-vl-plus 视觉模型分析拓扑
4. 关闭 PT6

需要: pip install pyautogui pillow
"""
import subprocess
import time
import os
import io
import base64
import requests
import tempfile
from config import VL_API_KEY, VL_BASE_URL, VL_MODEL

PT6_EXE = os.getenv("PACKET_TRACER_EXE", "")


def extract_topology_via_pt6(file_path: str) -> dict:
    """
    通过 PT6 GUI 自动化提取拓扑数据。

    流程：
    1. 启动 PT6 并打开文件
    2. 等待加载 → 最大化窗口 → 截图
    3. 发给 qwen-vl-plus 分析
    4. 关闭 PT6
    5. 返回拓扑分析结果
    """
    if not os.path.exists(PT6_EXE):
        return None
    if not os.path.exists(file_path):
        return None

    try:
        import pyautogui
    except ImportError:
        print("[PT Auto] pyautogui 未安装，跳过 GUI 自动化")
        return None

    abs_path = os.path.abspath(file_path)

    print(f"[PT Auto] 启动 PT6 打开: {os.path.basename(file_path)}")

    # 1. 启动 PT6，传文件路径作为参数
    proc = subprocess.Popen(
        [PT6_EXE, abs_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    # 2. 等待 PT6 加载（约5-10秒）
    time.sleep(8)

    # 3. 查找 PT6 窗口
    try:
        import pygetwindow as gw
        windows = gw.getWindowsWithTitle("Packet Tracer")
        if not windows:
            windows = gw.getWindowsWithTitle("Cisco Packet Tracer")
    except ImportError:
        windows = []

    if windows:
        win = windows[0]
        try:
            win.activate()
            win.maximize()
        except:
            pass
        time.sleep(2)

    # 4. 截图
    screenshot = pyautogui.screenshot()
    buf = io.BytesIO()
    screenshot.save(buf, format="PNG")
    img_b64 = base64.b64encode(buf.getvalue()).decode()

    # 5. 关闭 PT6
    try:
        proc.terminate()
        time.sleep(1)
        proc.kill()
    except:
        pass

    # 6. 发给视觉模型分析
    prompt = """请详细分析这张 Cisco Packet Tracer 实验拓扑截图：

1. **设备清单**：列出所有设备（名称、型号）
2. **连线关系**：每条连线的两端设备及接口（如 R1 G0/0 ↔ S1 Fa0/1）
3. **IP配置**：所有可见的 IP 地址和子网
4. **拓扑结构**：整体网络架构（星型/总线/环网等）
5. **问题诊断**：如有配置错误请指出并给出修正命令（Cisco + 华为）"""

    _vision_payload = {
        "model": VL_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                {"type": "text", "text": prompt}
            ]
        }],
        "temperature": 0.3,
        "max_tokens": 4096,
    }
    if "deepseek.com" in VL_BASE_URL:
        _vision_payload["thinking"] = {"type": "disabled"}
    resp = requests.post(
        VL_BASE_URL,
        headers={
            "Authorization": f"Bearer {VL_API_KEY}",
            "Content-Type": "application/json",
        },
        json=_vision_payload,
        timeout=60
    )
    resp.raise_for_status()
    analysis_text = resp.json()["choices"][0]["message"]["content"]

    print(f"[PT Auto] 分析完成 ({len(analysis_text)} 字)")

    return {
        "method": "pt6_gui_automation",
        "analysis": analysis_text,
        "devices": [],
        "links": [],
        "description": analysis_text,
    }
