import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from routes.student_ai import ensure_path_task_questions


class PathTaskQuestionsTest(unittest.IsolatedAsyncioTestCase):
    async def test_database_json_options_are_arrays_and_answers_remain_private(self):
        options = ['A. 1倍', 'B. 2倍', 'C. 4倍', 'D. 8倍']
        items = [{'id': i, 'type': 'choice', 'options': json.dumps(options),
                  'answer': 'B', 'analysis': '采样定理'} for i in range(5)]
        with patch('mysql_client.list_questions', return_value={'items': items}):
            result = await ensure_path_task_questions(1, 'PCM采样编码', 'PCM采样编码', count=5)
        self.assertEqual(result['items'][0]['options'], options)
        self.assertNotIn('answer', result['items'][0])
        self.assertNotIn('analysis', result['items'][0])
        self.assertIsInstance(items[0]['options'], str)

    async def test_malformed_choice_does_not_become_character_options(self):
        items = [{'id': i, 'type': 'choice', 'options': 'bad json'} for i in range(5)]
        with patch('mysql_client.list_questions', return_value={'items': items}):
            with self.assertRaises(HTTPException) as caught:
                await ensure_path_task_questions(1, 'PCM采样编码', 'PCM采样编码', count=5)
        self.assertEqual(caught.exception.status_code, 502)


if __name__ == '__main__':
    unittest.main()
