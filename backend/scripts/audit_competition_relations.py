"""CLI：预演或应用赛题核心关系审计修复。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from mysql_client import get_connection  # noqa: E402
from services.relation_repair_service import audit_and_repair_course_relations  # noqa: E402


def course_ids() -> list[int]:
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM courses ORDER BY id")
            return [int(row["id"]) for row in cursor.fetchall()]
    finally:
        connection.close()


def main():
    # Windows 控制台常为 GBK；显式使用 UTF-8，避免报告含特殊符号时打印失败。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--course-id", type=int, action="append", dest="course_ids")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--apply", action="store_true", help="写回教师草稿；默认只读预演")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    ids = course_ids() if args.all else (args.course_ids or [])
    if not ids:
        parser.error("请传 --course-id ID（可重复）或 --all")
    reports = []
    for course_id in ids:
        try:
            reports.append(audit_and_repair_course_relations(course_id, apply=args.apply))
        except Exception as exc:
            reports.append({"course_id": course_id, "error": f"{type(exc).__name__}: {exc}"})
    payload = json.dumps(reports, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
