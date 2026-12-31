import json
import unittest
from quiz_service import _rule_based_grade


class ObjectiveGradingFormatsTest(unittest.TestCase):
    def test_full_option_and_letter_are_equivalent(self):
        question = {'type':'choice', 'answer':'B',
                    'options':'["A. 1倍", "B. 2倍", "C. 4倍", "D. 8倍"]'}
        for value in ('B', 'B. 2倍', '2倍'):
            self.assertTrue(_rule_based_grade(question, value)['is_correct'])
        self.assertFalse(_rule_based_grade(question, 'A. 1倍')['is_correct'])

    def test_numeric_false_accepts_chinese_false_but_rejects_true(self):
        question = {'type':'true_false', 'answer':'0'}
        self.assertTrue(_rule_based_grade(question, '错误')['is_correct'])
        self.assertFalse(_rule_based_grade(question, '正确')['is_correct'])

    def test_options_without_prefix_do_not_turn_wrong_answers_into_correct_answers(self):
        question = {'type':'choice', 'answer':'2倍', 'options':['1倍','2倍','4倍','8倍']}
        self.assertTrue(_rule_based_grade(question, 'B')['is_correct'])
        self.assertFalse(_rule_based_grade(question, 'C')['is_correct'])

    def test_missing_options_makes_full_option_text_ungradeable(self):
        """没有 options 时，前端提交的完整选项文本无法归约成选项字母 → 必定判错。

        这正是 2026-10-08 那个「答对了也说错」的根因：submit_and_grade /
        _grade_variant 组装 question 时漏传 options。本用例把该约束显式钉住。
        """
        no_options = {'type': 'choice', 'answer': 'B'}
        self.assertFalse(_rule_based_grade(no_options, 'B. 2倍')['is_correct'])
        with_options = dict(no_options, options='["A. 1倍", "B. 2倍"]')
        self.assertTrue(_rule_based_grade(with_options, 'B. 2倍')['is_correct'])


class SubmitAndGradePassesOptionsTest(unittest.TestCase):
    """回归：批改链路必须把 options 透传给规则批改（否则 AI 降级时选择题全判错）。"""

    def test_submit_and_grade_forwards_options(self):
        import quiz_service

        captured = {}
        orig = {name: getattr(quiz_service, name)
                for name in ('grade_answer', 'get_question_by_id',
                             'save_submission', 'add_to_wrong_book', 'clear_wrong_book')}
        try:
            quiz_service.grade_answer = lambda question, student_answer, grading_rules="": (
                captured.setdefault('question', json.loads(question))
                or {'is_correct': True, 'score': 100, 'feedback': '', 'suggestion': ''}
            )
            quiz_service.get_question_by_id = lambda qid: {
                'id': qid, 'type': 'choice', 'stem': 's', 'answer': 'B',
                'options': '["A. 1倍", "B. 2倍"]',
            }
            quiz_service.save_submission = lambda **kw: 1
            quiz_service.add_to_wrong_book = lambda *a, **k: None
            quiz_service.clear_wrong_book = lambda *a, **k: 1

            quiz_service.submit_and_grade(
                user_id=1, question_id=1, student_answer='B. 2倍',
                course_id=1, exam_id=None)
        finally:
            for name, fn in orig.items():
                setattr(quiz_service, name, fn)

        self.assertIn('options', captured['question'],
                      'submit_and_grade 必须把 options 传给批改器，否则降级规则批改判错')
        self.assertEqual(captured['question']['options'], '["A. 1倍", "B. 2倍"]')


if __name__ == '__main__':
    unittest.main()
