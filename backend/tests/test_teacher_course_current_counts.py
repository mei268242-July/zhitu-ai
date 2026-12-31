import unittest
from unittest.mock import MagicMock,patch
from routes.teacher_manage import list_teacher_courses

class CurrentCourseCountsTest(unittest.IsolatedAsyncioTestCase):
    async def test_cleared_draft_does_not_show_stale_extraction_count(self):
        conn=MagicMock()
        cur=conn.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[{'id':4,'node_count':98,'student_count':0}]
        with patch('routes.teacher_manage.get_connection',return_value=conn),patch('routes.teacher_manage.get_all_nodes',return_value=[]):
            rows=await list_teacher_courses(999,{'user_id':1,'role':'teacher'})
        self.assertEqual(rows[0]['node_count'],0)
        self.assertEqual(cur.execute.call_args.args[1],(1,))
        conn.close.assert_called_once()
