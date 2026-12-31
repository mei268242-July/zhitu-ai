import asyncio
import io
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException, UploadFile

from routes import forum


class ForumMergeRouteTest(unittest.TestCase):
    def test_post_detail_includes_favorite_state_and_attachments(self):
        with (
            patch("routes.forum.get_post", return_value={"id": 8, "user_id": 3}) as get_post,
            patch("routes.forum.get_post_attachments", return_value=[{"id": 2}]),
            patch("routes.forum.is_post_favorited", return_value=True),
        ):
            result = asyncio.run(
                forum.get_post_route(
                    8,
                    reply_sort="time",
                    current_user={"user_id": 5, "role": "student"},
                )
            )
        get_post.assert_called_once_with(8, "time")
        self.assertTrue(result["is_favorited"])
        self.assertEqual(result["attachments"], [{"id": 2}])

    def test_teacher_import_adds_to_draft_and_marks_it_dirty(self):
        payload = {
            "nodes": [{"id": "tcp", "name": "TCP"}, {"id": "ip", "name": "IP"}],
            "relations": [{"source": "tcp", "target": "ip", "type": "RELATED"}],
        }
        upload = UploadFile(file=io.BytesIO(json.dumps(payload).encode()), filename="graph.json")
        with (
            patch("routes.forum._require_course_member", return_value={"name": "计算机网络", "teacher_id": 7}),
            patch("routes.forum.create_knowledge_nodes", return_value=12) as create_nodes,
            patch("routes.forum.create_relations", return_value=1) as create_relations,
            patch("routes.forum.touch_draft") as touch_draft,
        ):
            result = asyncio.run(
                forum.import_graph(
                    course_id=2,
                    file=upload,
                    current_user={"user_id": 7, "role": "teacher"},
                )
            )
        self.assertEqual(result["imported_nodes"], 2)
        self.assertEqual(result["imported_relations"], 1)
        self.assertTrue(create_nodes.call_args.args[1][0]["id"].startswith("import_7_"))
        self.assertEqual(create_relations.call_args.args[0], 2)
        touch_draft.assert_called_once_with(2)

    def test_non_owner_cannot_import_into_public_course_graph(self):
        upload = UploadFile(file=io.BytesIO(b'{"nodes": [], "relations": []}'), filename="graph.json")
        with patch(
            "routes.forum._require_course_member",
            return_value={"name": "计算机网络", "teacher_id": 99},
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(
                    forum.import_graph(
                        course_id=2,
                        file=upload,
                        current_user={"user_id": 7, "role": "student"},
                    )
                )
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
