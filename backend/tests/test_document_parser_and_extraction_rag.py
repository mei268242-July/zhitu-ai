import json
import zipfile

from docx import Document

from services.document_parser import _uniform_indices, parse_document
from services.extraction_rag import ExtractionKnowledgeBase


def test_docx_parser_keeps_paragraph_table_paragraph_order_and_marks_rows(tmp_path):
    path = tmp_path / "lesson.docx"
    doc = Document()
    doc.add_paragraph("表前：第二章 物理层")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "协议"
    table.cell(0, 1).text = "作用"
    table.cell(1, 0).text = "TCP"
    table.cell(1, 1).text = "可靠传输"
    doc.add_paragraph("表后：下一节")
    doc.save(path)

    result = parse_document(str(path))
    assert result["text"] == (
        "表前：第二章 物理层\n\n"
        "[表格1行1] 协议 | 作用\n"
        "[表格1行2] TCP | 可靠传输\n\n"
        "表后：下一节"
    )
    assert result["text"].index("表前：第二章 物理层") < result["text"].index("[表格1行1]")
    assert result["text"].index("[表格1行2]") < result["text"].index("表后：下一节")


def test_ocr_page_budget_covers_document_positions():
    assert _uniform_indices(27, 2) == [0, 26]
    assert _uniform_indices(27, 3) == [0, 13, 26]
    assert _uniform_indices(2, 8) == [0, 1]


def test_pptx_ooxml_parser_keeps_slide_order(tmp_path):
    path = tmp_path / "slides.pptx"
    content_types = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
    slide = lambda text: f'''<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
      xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>
      <p:sp><p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>
      </p:spTree></p:cSld></p:sld>'''
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("ppt/slides/slide2.xml", slide("第二页：UDP"))
        archive.writestr("ppt/slides/slide1.xml", slide("第一页：TCP"))
    result = parse_document(str(path))
    assert result["text"].index("第一页：TCP") < result["text"].index("第二页：UDP")


def test_text_parser_supports_gb18030_and_does_not_truncate(tmp_path):
    text = "网络协议是通信规则。" * 3000
    path = tmp_path / "lesson.txt"
    path.write_bytes(text.encode("gb18030"))
    result = parse_document(str(path))
    assert result["text"] == text
    assert result["characters"] == len(text)


def test_html_csv_and_json_are_normalized(tmp_path):
    html_path = tmp_path / "lesson.html"
    html_path.write_text("<h1>网络层</h1><p>IP负责寻址。</p><script>ignore()</script>", encoding="utf-8")
    assert "IP负责寻址" in parse_document(str(html_path))["text"]
    assert "ignore" not in parse_document(str(html_path))["text"]

    csv_path = tmp_path / "lesson.csv"
    csv_path.write_text("协议,作用\nTCP,可靠传输", encoding="utf-8")
    assert "TCP | 可靠传输" in parse_document(str(csv_path))["text"]

    json_path = tmp_path / "lesson.json"
    json_path.write_text(json.dumps({"协议": "UDP"}, ensure_ascii=False), encoding="utf-8")
    assert '"UDP"' in parse_document(str(json_path))["text"]


def test_local_extraction_rag_retrieves_relevant_markdown(tmp_path):
    (tmp_path / "Ch01.md").write_text(
        "运输层\n\nTCP是面向连接的协议，能够提供可靠交付，并使用确认与重传机制。",
        encoding="utf-8",
    )
    (tmp_path / "Ch02.md").write_text(
        "物理层\n\n物理层透明地传送比特流，并规定接口的机械和电气特性。",
        encoding="utf-8",
    )
    kb = ExtractionKnowledgeBase(str(tmp_path))
    hits = kb.retrieve("TCP可靠交付", top_k=1)
    assert hits
    assert hits[0]["source"] == "Ch01.md"
    assert "TCP" in hits[0]["text"]
