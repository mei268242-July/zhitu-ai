"""
Packet Tracer 文件导出工具

利用已安装的 Cisco Packet Tracer 将加密 .pkt/.pka 文件导出为可解析格式。

原理：
- PT 7.x 使用 JSON 格式保存 .pkt 文件（可直接读取）
- PT 8.x 的加密 .pkt/.pka 文件可被 PT 7.x/8.x 打开并重新保存为 JSON
- 通过检测 PT 安装状态，提供文件转换指引

增强特性（V3.3）：
- 自动检测 PT 安装版本和路径
- 对于加密文件，提供清晰的转换指引
- 支持将文件复制到 PT saves 目录便于手动打开
- 提供 PT 命令行启动参数（如果可用）
"""
import os
import subprocess
import json
import tempfile
import shutil
import time
from pathlib import Path


def find_pt_install() -> str | None:
    """查找 Packet Tracer 安装路径（返回 bin/PacketTracer.exe 完整路径）"""
    # 常见安装位置
    candidates = [
        r"D:\Program Files\Cisco Packet Tracer 8.1.0",
        r"C:\Program Files\Cisco Packet Tracer 8.2.2",
        r"C:\Program Files\Cisco Packet Tracer 8.2.1",
        r"C:\Program Files\Cisco Packet Tracer 8.1.1",
        r"C:\Program Files\Cisco Packet Tracer 8.0.0",
        r"C:\Program Files\Cisco Packet Tracer 7.3.1",
        r"C:\Program Files\Cisco Packet Tracer 7.3.0",
        r"C:\Program Files\Cisco Packet Tracer 7.2.2",
        r"D:\竞赛\2026服务外包\PacketTracer",
        r"D:\竞赛\2026服务外包\Cisco Packet Tracer 6.2sv\Cisco Packet Tracer 6.2sv",
    ]

    for path in candidates:
        for exe_name in ["PacketTracer.exe", "PacketTracer6.exe", "PacketTracer7.exe", "PacketTracer8.exe"]:
            exe = os.path.join(path, "bin", exe_name)
            if os.path.exists(exe):
                return exe
            exe = os.path.join(path, exe_name)
            if os.path.exists(exe):
                return exe

    # 尝试从注册表找
    try:
        import winreg
        for root in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
            for subkey in [
                r"SOFTWARE\Cisco Packet Tracer",
                r"SOFTWARE\WOW6432Node\Cisco Packet Tracer",
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Cisco Packet Tracer",
            ]:
                try:
                    key = winreg.OpenKey(root, subkey)
                    path, _ = winreg.QueryValueEx(key, "InstallDir")
                    winreg.CloseKey(key)
                    exe = os.path.join(path, "bin", "PacketTracer.exe")
                    if os.path.exists(exe):
                        return exe
                    exe = os.path.join(path, "PacketTracer.exe")
                    if os.path.exists(exe):
                        return exe
                except OSError:
                    pass
    except Exception:
        pass

    return None


def get_pt_saves_dir(pt_exe: str) -> str | None:
    """获取 PT 的 saves 目录路径"""
    pt_dir = os.path.dirname(os.path.dirname(pt_exe))  # bin/.. → PT根目录
    saves = os.path.join(pt_dir, "saves")
    if os.path.isdir(saves):
        return saves
    # 尝试在用户目录下找
    import getpass
    username = getpass.getuser()
    user_saves = os.path.join(rf"C:\Users\{username}", "Cisco Packet Tracer 8.2.2", "saves")
    if os.path.isdir(user_saves):
        return user_saves
    # 搜索常见路径
    for root, dirs, _ in os.walk(pt_dir):
        for d in dirs:
            if d.lower() == "saves":
                return os.path.join(root, d)
    return None


def copy_to_pt_saves(file_path: str) -> dict | None:
    """
    将加密文件复制到 PT saves 目录，方便用户在 PT 中打开。
    返回 {"saves_path": ..., "filename": ...} 或 None
    """
    pt_exe = find_pt_install()
    if not pt_exe:
        return None

    saves_dir = get_pt_saves_dir(pt_exe)
    if not saves_dir:
        return None

    basename = os.path.basename(file_path)
    dest = os.path.join(saves_dir, basename)

    try:
        shutil.copy2(file_path, dest)
        return {
            "saves_path": dest,
            "filename": basename,
            "pt_exe": pt_exe,
        }
    except Exception:
        return None


def open_in_pt(file_path: str) -> dict | None:
    """
    尝试在 PT 中打开文件（异步启动，不等待）。
    返回 {"started": True/False, "pt_exe": ..., "pid": ...}
    """
    pt_exe = find_pt_install()
    if not pt_exe:
        return None

    abs_path = os.path.abspath(file_path)
    if not os.path.exists(abs_path):
        return None

    try:
        proc = subprocess.Popen(
            [pt_exe, abs_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {
            "started": True,
            "pt_exe": pt_exe,
            "pid": proc.pid,
            "message": f"Packet Tracer 正在启动并打开文件... (PID: {proc.pid})"
        }
    except Exception as e:
        return {"started": False, "error": str(e)}


def export_topology(file_path: str) -> dict | None:
    """
    尝试用 Packet Tracer 导出拓扑数据。

    如果 PT 已安装：
    - 对于可解析文件（JSON/ZIP），直接解析
    - 对于加密文件，返回转换指引

    如果 PT 未安装，返回 None。

    Returns:
        {"devices": [...], "links": [...], "description": "..."} 或 None
    """
    ext = os.path.splitext(file_path)[1].lower()

    # 对于 .pkt 文件，尝试直接解析（可能为 JSON 或 ZIP）
    if ext == ".pkt":
        try:
            from utils.lab_parser import _parse_pkt_json, _parse_pkt_zip
            return _parse_pkt_json(file_path, debug=False)
        except Exception:
            pass
        try:
            from utils.lab_parser import _parse_pkt_zip
            return _parse_pkt_zip(file_path, debug=False)
        except Exception:
            pass

    # 对于 .pka 文件，尝试直接解析
    if ext == ".pka":
        try:
            from utils.lab_parser import _parse_pka
            return _parse_pka(file_path, debug=False)
        except Exception:
            pass

    return None


def get_pt_status() -> dict:
    """检查 Packet Tracer 安装状态，返回详细信息"""
    pt_exe = find_pt_install()
    if not pt_exe:
        return {"installed": False, "path": None, "version": None, "saves_dir": None}

    saves = get_pt_saves_dir(pt_exe)
    version = _get_pt_version(pt_exe)

    return {
        "installed": True,
        "path": pt_exe,
        "version": version,
        "saves_dir": saves,
    }


def get_conversion_instructions(file_path: str) -> str:
    """
    获取加密文件的转换指引文本，用于展示给用户。
    """
    status = get_pt_status()
    basename = os.path.basename(file_path)

    lines = []

    if status["installed"]:
        version = status.get("version", "")
        version_text = f" (版本: {version})" if version and version != "unknown" else ""
        lines.append(f"✅ 本机已安装 Cisco Packet Tracer{version_text}")

        if status.get("saves_dir"):
            lines.append(f"\n📂 PT saves 目录: {status['saves_dir']}")
            # 尝试复制文件
            copy_result = copy_to_pt_saves(file_path)
            if copy_result:
                lines.append(f"   ✅ 已将文件复制到 saves 目录: {copy_result['filename']}")
                lines.append(f"\n🔧 转换步骤：")
                lines.append(f"   1. 打开 Cisco Packet Tracer")
                lines.append(f"   2. 在 PT 中打开文件「{basename}」")
                lines.append(f"   3. 菜单「File → Save As」")
                lines.append(f"   4. 保存类型选择「Packet Tracer 7.x (*.pkt)」")
                lines.append(f"   5. 将保存的新文件重新上传到本平台")
            else:
                lines.append(f"\n🔧 转换步骤：")
                lines.append(f"   1. 打开 Cisco Packet Tracer")
                lines.append(f"   2. 将文件「{basename}」拖入 PT 窗口")
                lines.append(f"   3. 菜单「File → Save As」")
                lines.append(f"   4. 保存类型选择兼容格式")
                lines.append(f"   5. 重新上传")
        else:
            lines.append(f"\n🔧 请手动打开 Cisco Packet Tracer 并加载此文件")
    else:
        lines.append(f"⚠️ 本机未安装 Cisco Packet Tracer")
        lines.append(f"\n🔧 建议：")
        lines.append(f"   1. 安装 Cisco Packet Tracer 8.x")
        lines.append(f"   2. 用 PT 打开此文件")
        lines.append(f"   3. 另存为 PT 7.x 兼容格式")
        lines.append(f"   4. 重新上传兼容格式的文件")

    lines.append(f"\n📸 临时方案：直接在 PT 中截图拓扑 → 上传到实验模式截图分析")

    return "\n".join(lines)


def _get_pt_version(pt_exe: str) -> str:
    """获取 PT 版本号"""
    try:
        # PT .exe 属性中包含版本信息
        import win32api
        info = win32api.GetFileVersionInfo(pt_exe, "\\")
        ms = info['FileVersionMS']
        ls = info['FileVersionLS']
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        try:
            # 从路径中提取版本号
            path = os.path.dirname(os.path.dirname(pt_exe))
            for part in path.split(os.sep):
                if part.replace(".", "").replace(" ", "").isdigit():
                    return part
        except Exception:
            pass
    return "unknown"
