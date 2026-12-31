"""统一非结构化课程资料解析器。

全文解析与模型上下文预算解耦：本模块不截断正文，后续抽取器再按覆盖率和相关性选块。
"""
from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pdfplumber
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".pptx", ".txt", ".md", ".markdown",
    ".html", ".htm", ".csv", ".json", ".xml", ".xlsx", ".rtf", ".epub",
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
OCR_MAX_PAGES = max(1, int(os.getenv("OCR_MAX_PAGES", "1")))
OCR_DPI = max(72, int(os.getenv("OCR_DPI", "110")))
_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise RuntimeError(
                "检测到扫描文档或图片，但本地OCR未安装。请执行 "
                "pip install -r backend/requirements.txt 后重启后端"
            ) from exc
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _ocr_image(image) -> str:
    import numpy as np
    engine = _get_ocr_engine()
    result, _ = engine(np.asarray(image.convert("RGB")))
    if not result:
        return ""
    # RapidOCR: [[box, text, confidence], ...]
    return "\n".join(str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip())


def _uniform_indices(total: int, count: int) -> list[int]:
    """在固定预算内均匀覆盖首、中、尾位置。"""
    if total <= 0:
        return []
    count = min(max(1, count), total)
    if count == 1:
        return [0]
    return sorted({round(i * (total - 1) / (count - 1)) for i in range(count)})


def _clean(text: str) -> str:
    text = (text or "").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _docx_text(path: str) -> str:
    doc = Document(path)
    blocks: list[str] = []
    table_index = 0

    # doc.paragraphs 和 doc.tables 是两个彼此独立的列表。先读完段落再读表格会把
    # 正文中间的表格全部移动到文末，进而破坏章节归属。这里直接遍历 document.xml
    # 的 body 子元素，按 Word 中的真实顺序交错处理顶层段落和表格。
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            text = Paragraph(child, doc).text.strip()
            if text:
                blocks.append(text)
            continue

        if child.tag != qn("w:tbl"):
            continue

        table_index += 1
        table_lines = []
        table = Table(child, doc)
        for row_index, row in enumerate(table.rows, 1):
            cells = [re.sub(r"\s+", " ", cell.text).strip() for cell in row.cells]
            if any(cells):
                # 显式行标记既保留表格来源，也避免“51.840 | ...”等数据行被后续
                # 标题正则误认成章节编号。
                table_lines.append(
                    f"[表格{table_index}行{row_index}] " + " | ".join(cells)
                )
        if table_lines:
            blocks.append("\n".join(table_lines))

    # 双换行保留 Word 块边界，供后续按段落/章节分块；表内各行仍用单换行聚合。
    return "\n\n".join(blocks)


def _pdf_text(path: str) -> tuple[str, list[str]]:
    pages, warnings, scan_pages = [], [], []
    with pdfplumber.open(path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            text = page.extract_text(x_tolerance=2, y_tolerance=3) or ""
            tables = page.extract_tables() or []
            table_lines = []
            for table in tables:
                for row in table or []:
                    cells = [re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row]
                    if any(cells):
                        table_lines.append(" | ".join(cells))
            combined = "\n".join(part for part in (text, *table_lines) if part).strip()
            if combined:
                pages.append((page_no, f"[第{page_no}页]\n{combined}"))
            else:
                scan_pages.append((page_no, page))

        selected = set(_uniform_indices(len(scan_pages), OCR_MAX_PAGES))
        for scan_index, (page_no, page) in enumerate(scan_pages):
            if scan_index not in selected:
                continue
            try:
                ocr_text = _ocr_image(page.to_image(resolution=OCR_DPI).original)
            except RuntimeError:
                ocr_text = ""
            if ocr_text:
                pages.append((page_no, f"[第{page_no}页｜OCR]\n{ocr_text}"))
                warnings.append(f"第{page_no}页无文本层，已使用本地OCR")
            else:
                warnings.append(f"第{page_no}页无可提取文本，且OCR不可用或未识别到文字")
        skipped = len(scan_pages) - len(selected)
        if skipped > 0:
            warnings.append(
                f"扫描页共{len(scan_pages)}页；为满足60秒指标覆盖OCR其中{len(selected)}页，"
                f"其余{skipped}页未进入本次初始图谱，可提高OCR_MAX_PAGES后手动更新"
            )
    pages.sort(key=lambda item: item[0])
    return "\n\n".join(text for _, text in pages), warnings


def _pptx_text(path: str) -> str:
    # 不依赖 python-pptx，直接按幻灯片顺序读取 OOXML 文本节点。
    namespace = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    slides = []
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        names.sort(key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
        for index, name in enumerate(names, 1):
            root = ET.fromstring(archive.read(name))
            parts = [node.text.strip() for node in root.findall(".//a:t", namespace) if node.text and node.text.strip()]
            if parts:
                slides.append(f"[第{index}页幻灯片]\n" + "\n".join(parts))
    return "\n\n".join(slides)


def _xlsx_text(path: str) -> str:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    lines = []
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in item.findall(".//m:t", ns)) for item in root.findall("m:si", ns)]
        sheets = [n for n in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
        sheets.sort(key=lambda n: int(re.search(r"sheet(\d+)\.xml", n).group(1)))
        for sheet_no, name in enumerate(sheets, 1):
            lines.append(f"[工作表{sheet_no}]")
            root = ET.fromstring(archive.read(name))
            for row in root.findall(".//m:row", ns):
                values = []
                for cell in row.findall("m:c", ns):
                    value = cell.find("m:v", ns)
                    text = value.text if value is not None and value.text else ""
                    if cell.get("t") == "s" and text.isdigit() and int(text) < len(shared):
                        text = shared[int(text)]
                    elif cell.get("t") == "inlineStr":
                        text = "".join(t.text or "" for t in cell.findall(".//m:t", ns))
                    values.append(text)
                if any(values):
                    lines.append(" | ".join(values))
    return "\n".join(lines)


def _epub_text(path: str) -> str:
    parts = []
    with zipfile.ZipFile(path) as archive:
        names = sorted(n for n in archive.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        for name in names:
            raw = _decode(archive.read(name))
            raw = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", " ", raw, flags=re.I)
            text = html.unescape(re.sub(r"<[^>]+>", "\n", raw))
            if text.strip():
                parts.append(text)
    return "\n\n".join(parts)


def parse_document(path: str, extension: str | None = None) -> dict:
    """返回完整文本、解析器信息和警告；不对正文长度做截断。"""
    suffix = (extension or Path(path).suffix).lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的文档格式: {suffix}")
    warnings: list[str] = []
    if suffix == ".pdf":
        text, warnings = _pdf_text(path)
        parser = "pdfplumber_text_and_tables"
    elif suffix == ".docx":
        text, parser = _docx_text(path), "python_docx_paragraphs_and_tables"
    elif suffix == ".pptx":
        text, parser = _pptx_text(path), "pptx_ooxml"
    elif suffix == ".xlsx":
        text, parser = _xlsx_text(path), "xlsx_ooxml"
    elif suffix == ".epub":
        text, parser = _epub_text(path), "epub_xhtml"
    elif suffix in IMAGE_EXTENSIONS:
        from PIL import Image
        with Image.open(path) as image:
            text = _ocr_image(image)
        parser = "rapidocr_image"
    else:
        data = Path(path).read_bytes()
        raw = _decode(data)
        if suffix in {".html", ".htm"}:
            raw = re.sub(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", " ", raw, flags=re.I)
            text, parser = html.unescape(re.sub(r"<[^>]+>", "\n", raw)), "html_text"
        elif suffix == ".rtf":
            text = re.sub(r"\\'[0-9a-fA-F]{2}|\\[a-zA-Z]+-?\d* ?|[{}]", " ", raw)
            parser = "rtf_text"
        elif suffix == ".csv":
            rows = csv.reader(io.StringIO(raw))
            text, parser = "\n".join(" | ".join(cell.strip() for cell in row) for row in rows), "csv_rows"
        elif suffix == ".json":
            try:
                text = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                text, warnings = raw, ["JSON格式不完整，已按纯文本解析"]
            parser = "json_text"
        elif suffix == ".xml":
            text, parser = re.sub(r"<[^>]+>", "\n", raw), "xml_text"
        else:
            text, parser = raw, "plain_text"
    text = _clean(text)
    if not text:
        detail = "；".join(warnings) or "文件不含可读取文本"
        raise ValueError(f"文件内容为空，无法解析：{detail}")
    return {
        "text": text,
        "parser": parser,
        "warnings": warnings,
        "characters": len(text),
        "lines": len(text.splitlines()),
    }
