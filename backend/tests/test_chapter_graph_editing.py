from fastapi import HTTPException

from neo4j_client import _chapter_title_aliases
from routes.teacher_manage import _clean_chapter_title
from routes import teacher_manage
import asyncio


def test_chapter_title_aliases_cover_full_prefix_and_subject_name():
    aliases = _chapter_title_aliases(["第二章 物理层", "1.1 基础概念"])

    assert "第二章 物理层" in aliases
    assert "第二章" in aliases
    assert "物理层" in aliases
    assert "1.1 基础概念" in aliases


def test_clean_chapter_title_normalizes_whitespace():
    assert _clean_chapter_title("  第二章   物理层  ") == "第二章 物理层"


def test_clean_chapter_title_rejects_blank_name():
    try:
        _clean_chapter_title("   ")
    except HTTPException as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("blank chapter title should be rejected")


def test_delete_chapter_updates_course_count_with_remaining_nodes(monkeypatch):
    monkeypatch.setattr(
        teacher_manage, "_ensure_owned_chapter",
        lambda chapter_id, teacher_id: {
            "id": chapter_id, "course_id": 7, "parent_id": None, "title": "第一章",
        },
    )
    monkeypatch.setattr(
        teacher_manage, "get_chapter_scope",
        lambda chapter_id: {"chapter_ids": [chapter_id], "chapter_titles": ["第一章"]},
    )
    monkeypatch.setattr(teacher_manage, "delete_nodes_in_chapters", lambda *args: 3)
    monkeypatch.setattr(teacher_manage, "delete_chapter", lambda chapter_id: True)
    monkeypatch.setattr(teacher_manage, "get_all_nodes", lambda course_id: [{}, {}])
    count_updates = []
    monkeypatch.setattr(
        teacher_manage, "update_course_node_count",
        lambda course_id, node_count: count_updates.append((course_id, node_count)),
    )
    monkeypatch.setattr(teacher_manage, "touch_draft", lambda course_id: None)

    result = asyncio.run(teacher_manage.delete_chapter_endpoint(
        chapter_id=28,
        course_id=7,
        current_user={"user_id": 1},
    ))

    assert result["success"] is True
    assert result["deleted_nodes"] == 3
    assert result["remaining_nodes"] == 2
    assert count_updates == [(7, 2)]
