from import_learning_snapshot import remap_cypher_chapter_ids


def test_remap_cypher_chapter_ids_handles_quoted_and_numeric_values():
    statement = 'MERGE (n {node_id: "kp-1"}) SET n.chapter_id="3", n.course_id=1, n.other_chapter_id=3'

    result = remap_cypher_chapter_ids(statement, {3: 27})

    assert 'n.chapter_id="27"' in result
    assert "n.course_id=1" in result
    assert "n.other_chapter_id=3" in result


def test_remap_cypher_chapter_ids_rejects_unmapped_source_chapter():
    try:
        remap_cypher_chapter_ids("MERGE (n) SET n.chapter_id=99", {3: 27})
    except RuntimeError as exc:
        assert "chapter_id=99" in str(exc)
    else:
        raise AssertionError("expected an unmapped chapter ID to be rejected")
