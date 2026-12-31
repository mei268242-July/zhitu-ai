#!/usr/bin/env python3
"""
实验文件解析测试工具

用于调试和验证 .pkt / .pka / .topo 文件的解析结果。
不依赖 FastAPI / MySQL / Neo4j，可独立运行。

用法：
    # 分析单个文件（详细模式）
    python test_lab_parser.py path/to/file.pkt

    # 分析单个文件（简洁模式）
    python test_lab_parser.py path/to/file.pkt --quiet

    # 批量分析目录下所有实验文件
    python test_lab_parser.py path/to/dir/ --batch

    # 只显示文件头信息（快速判断格式）
    python test_lab_parser.py path/to/file.pkt --header-only

    # 查看帮助
    python test_lab_parser.py --help
"""
import os
import sys
import json
import argparse
from pathlib import Path

# 确保可以导入项目模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.lab_parser import parse_lab_file


# ================================================================
# 文件头分析
# ================================================================

def analyze_header(file_path: str) -> dict:
    """分析文件头部，判断文件真实格式"""
    size = os.path.getsize(file_path)
    with open(file_path, 'rb') as f:
        header = f.read(128)

    info = {
        "file": os.path.basename(file_path),
        "ext": os.path.splitext(file_path)[1].lower(),
        "size": size,
        "size_human": _human_size(size),
        "header_hex": header[:64].hex(),
        "header_text": _safe_decode(header[:64]),
    }

    # 判断格式
    if header[:1] == b'{' or header[:1] == b'[':
        info["detected"] = "JSON (PT 7.x/8.x 明文)"
    elif header[:4] == b'PK\x03\x04':
        info["detected"] = "ZIP (PT 5.x/6.x 或 PKA)"
    elif b'PK\x03\x04' in header[:200]:
        info["detected"] = "ZIP (带自定义头部的 PT 文件)"
    elif header[:5].lstrip(b'\xef\xbb\xbf')[:5] == b'<?xml':
        info["detected"] = "XML (eNSP .topo)"
    elif b'<Topo' in header or b'<Device' in header or b'<Node' in header:
        info["detected"] = "XML (eNSP 拓扑)"
    else:
        # 检测是否加密
        unique = len(set(header[:256]))
        entropy = unique / 256.0 if len(header) >= 256 else unique / len(header)
        if entropy > 0.85:
            info["detected"] = f"加密二进制 (PT 8.x, 熵={entropy:.2f})"
        elif entropy > 0.70 and info["size"] > 5000:
            info["detected"] = f"疑似加密 (熵={entropy:.2f})"
        else:
            info["detected"] = "未知格式（二进制/PKT自定义头部）"

    return info


def _safe_decode(data: bytes) -> str:
    """安全解码为可读文本"""
    try:
        return data.decode('utf-8', errors='replace')[:200]
    except Exception:
        return repr(data)[:200]


def _human_size(size: int) -> str:
    """人类可读的文件大小"""
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


# ================================================================
# 主逻辑
# ================================================================

def test_single(file_path: str, quiet: bool = False) -> bool:
    """测试单个文件，返回是否成功"""
    if not os.path.exists(file_path):
        print(f"\n{'='*60}")
        print(f"❌ 文件不存在: {file_path}")
        print(f"{'='*60}\n")
        return False

    # ---- 文件头分析 ----
    header_info = analyze_header(file_path)

    print(f"\n{'='*60}")
    print(f"📄 文件: {header_info['file']}")
    print(f"{'='*60}")
    print(f"  扩展名:     {header_info['ext']}")
    print(f"  文件大小:   {header_info['size_human']} ({header_info['size']} bytes)")
    print(f"  检测格式:   {header_info['detected']}")
    print(f"  文件头HEX:  {header_info['header_hex'][:80]}...")
    if not quiet:
        print(f"  文件头文本: {header_info['header_text'][:100]}")

    # ---- 尝试解析 ----
    print(f"\n  ⏳ 开始解析...")
    try:
        result = parse_lab_file(file_path, debug=not quiet)

        devices = result.get("devices", [])
        links = result.get("links", [])
        desc = result.get("description", "")

        print(f"\n  ✅ 解析成功！")
        print(f"  {'─'*50}")
        print(f"  设备数量:   {len(devices)}")
        print(f"  连线数量:   {len(links)}")

        if devices:
            print(f"\n  📋 设备列表:")
            for i, d in enumerate(devices, 1):
                cfg = d.get("config", "")
                cfg_str = f" | 配置: {cfg[:80]}..." if cfg else ""
                print(f"     {i}. {d['name']:20s}  类型: {d['type']:15s}{cfg_str}")

            # 统计设备类型
            type_count = {}
            for d in devices:
                t = d["type"]
                type_count[t] = type_count.get(t, 0) + 1
            print(f"\n  📊 设备类型统计:")
            for t, c in sorted(type_count.items(), key=lambda x: -x[1]):
                bar = "█" * min(c, 30)
                print(f"     {t:20s} × {c:2d}  {bar}")

        if links:
            print(f"\n  🔗 连线列表 (共{len(links)}条):")
            for i, link in enumerate(links[:20], 1):
                ltype = f" ({link['type']})" if link.get('type') else ""
                print(f"     {i:2d}. {link['from']:20s} ↔ {link['to']:20s}{ltype}")
            if len(links) > 20:
                print(f"     ... 还有 {len(links) - 20} 条连线未显示")

        if not devices and not links:
            print(f"\n  ⚠️  未能提取到设备和连线信息")
            print(f"  降级描述: {desc[:200]}...")

        print(f"\n  📝 拓扑描述(前500字):")
        print(f"  {'─'*50}")
        for line in desc.split('\n')[:15]:
            print(f"  {line}")
        if len(desc.split('\n')) > 15:
            print(f"  ... (共 {len(desc.split(chr(10)))} 行)")

        print(f"\n  {'='*60}")
        return True

    except ValueError as e:
        print(f"\n  ❌ 解析失败（参数错误）: {e}")
    except Exception as e:
        print(f"\n  ❌ 解析失败（未知错误）: {e}")
        if not quiet:
            import traceback
            print(f"\n  完整错误堆栈:")
            traceback.print_exc()

    print(f"\n  {'='*60}")
    return False


def test_batch(directory: str) -> None:
    """批量测试目录下所有实验文件"""
    extensions = {'.pkt', '.pka', '.topo'}
    files = []

    for root, _, filenames in os.walk(directory):
        for f in filenames:
            ext = os.path.splitext(f)[1].lower()
            if ext in extensions:
                files.append(os.path.join(root, f))

    if not files:
        print(f"❌ 目录中未找到 .pkt / .pka / .topo 文件: {directory}")
        return

    print(f"\n🔍 找到 {len(files)} 个实验文件\n")

    success = 0
    fail = 0
    for f in sorted(files):
        ok = test_single(f, quiet=True)
        if ok:
            success += 1
        else:
            fail += 1

    print(f"\n{'='*60}")
    print(f"📊 批量测试结果: 成功 {success} / 失败 {fail} / 总计 {len(files)}")
    print(f"{'='*60}")


def header_only(file_path: str) -> None:
    """只显示文件头信息"""
    if not os.path.exists(file_path):
        print(f"❌ 文件不存在: {file_path}")
        return

    info = analyze_header(file_path)
    print(f"\n📄 {info['file']}")
    print(f"  扩展名:   {info['ext']}")
    print(f"  大小:     {info['size_human']}")
    print(f"  格式:     {info['detected']}")
    print(f"  头部HEX:  {info['header_hex']}")
    print(f"  头部文本: {info['header_text']}")


# ================================================================
# 入口
# ================================================================

def main():
    parser = argparse.ArgumentParser(
        description="实验文件解析测试工具 - 支持 .pkt / .pka / .topo",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python test_lab_parser.py experiment.pkt           # 详细分析单个文件
  python test_lab_parser.py experiment.pka --quiet   # 简洁模式
  python test_lab_parser.py ./lab_files/ --batch     # 批量分析目录
  python test_lab_parser.py experiment.pkt --header-only  # 只看文件头
        """
    )
    parser.add_argument(
        "target",
        help="实验文件路径 或 包含实验文件的目录（需配合 --batch）"
    )
    parser.add_argument(
        "--batch", action="store_true",
        help="批量模式：分析目录下所有 .pkt/.pka/.topo 文件"
    )
    parser.add_argument(
        "--quiet", "-q", action="store_true",
        help="简洁模式：不输出调试信息"
    )
    parser.add_argument(
        "--header-only", action="store_true",
        help="仅显示文件头信息，不进行完整解析"
    )

    args = parser.parse_args()

    if args.header_only:
        header_only(args.target)
    elif args.batch:
        if not os.path.isdir(args.target):
            print(f"❌ --batch 模式需要指定目录: {args.target}")
            sys.exit(1)
        test_batch(args.target)
    else:
        ok = test_single(args.target, quiet=args.quiet)
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
