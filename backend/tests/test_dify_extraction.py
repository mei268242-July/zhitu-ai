import json
from unittest.mock import Mock, patch


def test_extract_knowledge_accepts_structured_dify_outputs():
    import dify_client

    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "data": {
            "status": "succeeded",
            "outputs": {
                "nodes": [{"node_id": "n1", "name": "路由协议"}],
                "relations": [],
            },
        }
    }
    with patch.dict(dify_client.DIFY_WORKFLOW_KEYS, {"extract": "app-test"}), \
         patch("dify_client.requests.post", return_value=response) as post:
        result = dify_client.extract_knowledge("课程原文", "计算机网络")

    assert result["nodes"][0]["id"] == "n1"
    payload = post.call_args.kwargs["json"]
    assert payload["inputs"]["document_text"] == "课程原文"
    assert payload["response_mode"] == "blocking"


def test_extract_knowledge_accepts_json_string_output():
    import dify_client

    payload = {"nodes": [{"id": "n1", "name": "TCP"}], "relations": []}
    with patch(
        "dify_client._call_dify_workflow",
        return_value={"result": json.dumps(payload, ensure_ascii=False)},
    ):
        result = dify_client.extract_knowledge("课程原文", "计算机网络")

    assert result == payload
