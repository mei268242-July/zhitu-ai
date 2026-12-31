from utils.json_cleaner import clean_json


def test_truncated_model_json_recovers_only_complete_nodes():
    raw = '''{
      "nodes": [
        {"id":"k1","name":"xDSL技术","type":"概念"},
        {"id":"k2","name":"ADSL","description":"非对称数字用户线"},
        {"id":"k3","name":"未完成节点","description":"输出在这里被截断
    '''
    result = clean_json(raw)
    assert [node["id"] for node in result["nodes"]] == ["k1", "k2"]
    assert result["relations"] == []
    assert result["_recovery"] == {
        "partial": True,
        "reason": "model_output_truncated",
        "recovered_nodes": 2,
        "recovered_relations": 0,
    }


def test_truncated_relations_array_recovers_complete_relations_too():
    raw = '''{
      "nodes": [{"id":"k1","name":"xDSL"},{"id":"k2","name":"ADSL"}],
      "relations": [
        {"source":"k1","target":"k2","relType":"SUB_CONCEPT"},
        {"source":"k2","target":
    '''
    result = clean_json(raw)
    assert len(result["nodes"]) == 2
    assert result["relations"] == [{
        "source": "k1", "target": "k2", "relType": "SUB_CONCEPT",
    }]
