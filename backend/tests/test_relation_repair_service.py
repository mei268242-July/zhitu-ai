from unittest.mock import patch

from services.relation_repair_service import audit_and_repair_course_relations


@patch("services.relation_repair_service.get_document_records", return_value=[])
@patch("services.relation_repair_service.get_full_graph")
def test_dry_run_governs_duplicates_without_persisting(get_graph, _get_documents):
    get_graph.return_value = {
        "nodes": [{"id": "a", "label": "A协议"}, {"id": "b", "label": "B协议"}],
        "edges": [
            {"source": "a", "target": "b", "relation": "CONTRASTS_WITH", "confidence": .9},
            {"source": "b", "target": "a", "relation": "RELATED", "confidence": .8},
        ],
    }
    with patch("services.relation_repair_service.replace_course_relations") as replace:
        report = audit_and_repair_course_relations(1, apply=False)
    replace.assert_not_called()
    assert report["applied"] is False
    assert report["governance"]["canonicalized"] == 1
    assert report["after"]["semantic_count"] == 1


@patch("services.relation_repair_service.get_document_records", return_value=[])
@patch("services.relation_repair_service.get_full_graph")
def test_apply_replaces_only_relations(get_graph, _get_documents):
    get_graph.return_value = {
        "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        "edges": [{"source": "a", "target": "b", "relation": "CONTAINS"}],
    }
    with patch("services.relation_repair_service.replace_course_relations", return_value={"relation_count": 1}) as replace:
        report = audit_and_repair_course_relations(1, apply=True)
    replace.assert_called_once()
    assert report["applied"] is True
    assert report["persistence"]["relation_count"] == 1
