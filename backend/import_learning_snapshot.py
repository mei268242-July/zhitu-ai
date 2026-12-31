"""Incrementally import the checked-in learning analytics snapshot.

The source SQL contains destructive DELETE/UPSERT statements and fixed primary
keys, so it must never be executed against the live database directly.  This
importer loads it into an isolated staging database, remaps foreign keys, and
only inserts rows whose natural identity does not already exist in the target.
Existing target rows are never updated or deleted.
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

import pymysql
import mysql_client


STAGING_DB = "a10_source_learning_snapshot_0818"
TARGET_COURSE_ID = 1
TABLES = (
    "chapter_sections",
    "users",
    "enrollments",
    "questions",
    "question_kp_tags",
    "exams",
    "exam_questions",
    "study_progress",
    "submissions",
    "wrong_book",
)


def connect(database: str | None = mysql_client.MYSQL_DATABASE):
    options: dict[str, Any] = {
        "host": mysql_client.MYSQL_HOST,
        "port": mysql_client.MYSQL_PORT,
        "user": mysql_client.MYSQL_USER,
        "password": mysql_client.MYSQL_PASSWORD,
        "charset": "utf8mb4",
        "cursorclass": pymysql.cursors.DictCursor,
    }
    if database:
        options["database"] = database
    return pymysql.connect(**options)


def split_sql(text: str) -> Iterable[str]:
    """Split a SQL script on semicolons outside quoted strings/comments."""
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    line_comment = False
    block_comment = False
    i = 0
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if line_comment:
            if ch == "\n":
                line_comment = False
                buf.append(ch)
            i += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                i += 2
            else:
                i += 1
            continue
        if quote:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                if quote == "'" and nxt == "'":
                    buf.append(nxt)
                    i += 1
                else:
                    quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif ch == "#" or (ch == "-" and nxt == "-" and (i + 2 == len(text) or text[i + 2].isspace())):
            line_comment = True
            if ch == "-":
                i += 1
        elif ch == "/" and nxt == "*":
            block_comment = True
            i += 1
        elif ch == ";":
            statement = "".join(buf).strip()
            if statement:
                yield statement
            buf.clear()
        else:
            buf.append(ch)
        i += 1
    statement = "".join(buf).strip()
    if statement:
        yield statement


def fetch_all(cur, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cur.execute(sql, args)
    return list(cur.fetchall())


def target_columns(cur, table: str) -> set[str]:
    cur.execute(f"SHOW COLUMNS FROM `{table}`")
    return {row["Field"] for row in cur.fetchall()}


def insert_row(cur, table: str, row: dict[str, Any], columns: set[str], overrides: dict[str, Any] | None = None) -> int:
    values = dict(row)
    values.pop("id", None)
    if overrides:
        values.update(overrides)
    values = {key: value for key, value in values.items() if key in columns}
    names = list(values)
    placeholders = ",".join(["%s"] * len(names))
    cur.execute(
        f"INSERT INTO `{table}` ({','.join(f'`{name}`' for name in names)}) VALUES ({placeholders})",
        tuple(values[name] for name in names),
    )
    return int(cur.lastrowid)


def prepare_staging(admin, snapshot: Path) -> None:
    cur = admin.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS `{STAGING_DB}`")
    cur.execute(f"CREATE DATABASE `{STAGING_DB}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    for table in TABLES:
        cur.execute(f"CREATE TABLE `{STAGING_DB}`.`{table}` LIKE `{mysql_client.MYSQL_DATABASE}`.`{table}`")
    staging = connect(STAGING_DB)
    try:
        stage_cur = staging.cursor()
        for statement in split_sql(snapshot.read_text(encoding="utf-8")):
            stage_cur.execute(statement)
        staging.commit()
    finally:
        staging.close()


def merge_snapshot(target, dry_run: bool) -> tuple[Counter[str], dict[int, int]]:
    source = connect(STAGING_DB)
    counts: Counter[str] = Counter()
    try:
        tc = target.cursor()
        sc = source.cursor()
        columns = {table: target_columns(tc, table) for table in TABLES}

        # Snapshot course_id=1 is explicitly documented as the existing base course.
        tc.execute("SELECT id FROM courses WHERE id=%s", (TARGET_COURSE_ID,))
        if not tc.fetchone():
            raise RuntimeError("Target course_id=1 does not exist")
        course_map = {1: TARGET_COURSE_ID}

        # Source snapshot only contains stu01..stu08. Existing usernames win.
        user_map: dict[int, int] = {1: 1, 2: 2}
        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.users ORDER BY id"):
            tc.execute("SELECT id FROM users WHERE username=%s", (row["username"],))
            found = tc.fetchone()
            if found:
                user_map[row["id"]] = found["id"]
                counts["users_skipped"] += 1
            else:
                user_map[row["id"]] = insert_row(tc, "users", row, columns["users"])
                counts["users_inserted"] += 1

        # Preserve the target hierarchy; match roots/children by course, parent and title.
        chapter_map: dict[int, int] = {}
        chapters = fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.chapter_sections ORDER BY parent_id IS NOT NULL, id")
        pending = list(chapters)
        while pending:
            progressed = False
            for row in pending[:]:
                parent = row.get("parent_id")
                if parent is not None and parent not in chapter_map:
                    continue
                target_parent = chapter_map.get(parent)
                tc.execute(
                    "SELECT id FROM chapter_sections WHERE course_id=%s AND parent_id <=> %s AND title=%s ORDER BY id LIMIT 1",
                    (course_map[row["course_id"]], target_parent, row["title"]),
                )
                found = tc.fetchone()
                if found:
                    chapter_map[row["id"]] = found["id"]
                    counts["chapters_skipped"] += 1
                else:
                    chapter_map[row["id"]] = insert_row(
                        tc, "chapter_sections", row, columns["chapter_sections"],
                        {"course_id": course_map[row["course_id"]], "parent_id": target_parent},
                    )
                    counts["chapters_inserted"] += 1
                pending.remove(row)
                progressed = True
            if not progressed:
                raise RuntimeError("Unresolvable chapter parent mapping")

        question_map: dict[int, int] = {}
        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.questions ORDER BY id"):
            course_id = course_map[row["course_id"]]
            tc.execute(
                "SELECT id FROM questions WHERE course_id=%s AND type=%s AND stem=%s ORDER BY id LIMIT 1",
                (course_id, row["type"], row["stem"]),
            )
            found = tc.fetchone()
            if found:
                question_map[row["id"]] = found["id"]
                counts["questions_skipped"] += 1
            else:
                question_map[row["id"]] = insert_row(
                    tc, "questions", row, columns["questions"],
                    {"course_id": course_id, "created_by": user_map.get(row.get("created_by"), row.get("created_by"))},
                )
                counts["questions_inserted"] += 1

        exam_map: dict[int, int] = {}
        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.exams ORDER BY id"):
            course_id = course_map[row["course_id"]]
            tc.execute("SELECT id FROM exams WHERE course_id=%s AND title=%s ORDER BY id LIMIT 1", (course_id, row["title"]))
            found = tc.fetchone()
            if found:
                exam_map[row["id"]] = found["id"]
                counts["exams_skipped"] += 1
            else:
                exam_map[row["id"]] = insert_row(
                    tc, "exams", row, columns["exams"],
                    {"course_id": course_id, "created_by": user_map.get(row.get("created_by"), row.get("created_by"))},
                )
                counts["exams_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.enrollments ORDER BY id"):
            uid, cid = user_map[row["user_id"]], course_map[row["course_id"]]
            tc.execute("SELECT 1 FROM enrollments WHERE user_id=%s AND course_id=%s", (uid, cid))
            if tc.fetchone():
                counts["enrollments_skipped"] += 1
            else:
                insert_row(tc, "enrollments", row, columns["enrollments"], {"user_id": uid, "course_id": cid})
                counts["enrollments_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.question_kp_tags ORDER BY id"):
            qid = question_map[row["question_id"]]
            tc.execute("SELECT 1 FROM question_kp_tags WHERE question_id=%s AND node_id=%s", (qid, row["node_id"]))
            if tc.fetchone():
                counts["question_tags_skipped"] += 1
            else:
                insert_row(tc, "question_kp_tags", row, columns["question_kp_tags"], {"question_id": qid})
                counts["question_tags_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.exam_questions ORDER BY id"):
            eid, qid = exam_map[row["exam_id"]], question_map[row["question_id"]]
            tc.execute("SELECT 1 FROM exam_questions WHERE exam_id=%s AND question_id=%s", (eid, qid))
            if tc.fetchone():
                counts["exam_questions_skipped"] += 1
            else:
                insert_row(tc, "exam_questions", row, columns["exam_questions"], {"exam_id": eid, "question_id": qid})
                counts["exam_questions_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.study_progress ORDER BY id"):
            uid, cid = user_map[row["user_id"]], course_map[row["course_id"]]
            tc.execute(
                "SELECT 1 FROM study_progress WHERE user_id=%s AND course_id=%s AND node_id=%s",
                (uid, cid, row["node_id"]),
            )
            if tc.fetchone():
                counts["study_progress_skipped"] += 1
            else:
                insert_row(tc, "study_progress", row, columns["study_progress"], {"user_id": uid, "course_id": cid})
                counts["study_progress_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.submissions ORDER BY id"):
            uid = user_map[row["user_id"]]
            eid = exam_map.get(row.get("exam_id")) if row.get("exam_id") is not None else None
            qid = question_map[row["question_id"]]
            tc.execute(
                "SELECT 1 FROM submissions WHERE user_id=%s AND exam_id <=> %s AND question_id=%s "
                "AND student_answer <=> %s AND is_correct <=> %s AND score <=> %s AND submitted_at <=> %s LIMIT 1",
                (uid, eid, qid, row.get("student_answer"), row.get("is_correct"), row.get("score"), row.get("submitted_at")),
            )
            if tc.fetchone():
                counts["submissions_skipped"] += 1
            else:
                insert_row(tc, "submissions", row, columns["submissions"], {"user_id": uid, "exam_id": eid, "question_id": qid})
                counts["submissions_inserted"] += 1

        for row in fetch_all(sc, f"SELECT * FROM `{STAGING_DB}`.wrong_book ORDER BY id"):
            uid, cid, qid = user_map[row["user_id"]], course_map[row["course_id"]], question_map[row["question_id"]]
            tc.execute("SELECT 1 FROM wrong_book WHERE user_id=%s AND course_id=%s AND question_id=%s", (uid, cid, qid))
            if tc.fetchone():
                counts["wrong_book_skipped"] += 1
            else:
                insert_row(tc, "wrong_book", row, columns["wrong_book"], {"user_id": uid, "course_id": cid, "question_id": qid})
                counts["wrong_book_inserted"] += 1

        if dry_run:
            target.rollback()
        else:
            target.commit()
        return counts, chapter_map
    except Exception:
        target.rollback()
        raise
    finally:
        source.close()


def remap_cypher_chapter_ids(statement: str, chapter_map: dict[int, int]) -> str:
    """Remap source chapter IDs without touching course/node IDs or names."""
    pattern = re.compile(r"(\bchapter_id\s*=\s*)(['\"]?)(\d+)(\2)", re.IGNORECASE)

    def replace(match: re.Match[str]) -> str:
        source_id = int(match.group(3))
        target_id = chapter_map.get(source_id)
        if target_id is None:
            raise RuntimeError(f"No target chapter mapping for source chapter_id={source_id}")
        return f"{match.group(1)}{match.group(2)}{target_id}{match.group(4)}"

    return pattern.sub(replace, statement)


def import_neo4j(cypher_path: Path, chapter_map: dict[int, int], dry_run: bool) -> int:
    if dry_run or not cypher_path.exists():
        return 0
    from neo4j_client import _get_driver, close_driver

    driver = _get_driver()
    inserted = 0
    try:
        with driver.session() as session:
            for statement in split_sql(cypher_path.read_text(encoding="utf-8")):
                if not statement.lstrip().upper().startswith("MERGE"):
                    continue
                statement = remap_cypher_chapter_ids(statement, chapter_map)
                safe_statement = re.sub(r"\s+SET\s+", " ON CREATE SET ", statement, count=1, flags=re.IGNORECASE)
                summary = session.run(safe_statement).consume()
                inserted += summary.counters.nodes_created
    finally:
        close_driver()
    return inserted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("sql", type=Path)
    parser.add_argument("--cypher", type=Path)
    parser.add_argument("--apply", action="store_true", help="commit inserts; default is a rollback-only dry run")
    args = parser.parse_args()

    target = connect()
    admin = connect(None)
    try:
        prepare_staging(admin, args.sql)
        counts, chapter_map = merge_snapshot(target, dry_run=not args.apply)
        neo4j_count = import_neo4j(args.cypher, chapter_map, dry_run=not args.apply) if args.cypher else 0
        print("mode:", "apply" if args.apply else "dry-run")
        for key in sorted(counts):
            print(f"{key}: {counts[key]}")
        print("chapter_map:", ", ".join(f"{source}->{target}" for source, target in sorted(chapter_map.items())))
        print("neo4j_nodes_inserted:", neo4j_count)
    finally:
        target.close()
        admin_cur = admin.cursor()
        admin_cur.execute(f"DROP DATABASE IF EXISTS `{STAGING_DB}`")
        admin.close()


if __name__ == "__main__":
    main()
