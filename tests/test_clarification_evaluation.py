import unittest
from src.clarification_evaluation import evaluate_clarification

class ClarificationEvaluationTests(unittest.TestCase):
    def test_clarification_without_mutation_is_not_failure(self):
        review={"identified_missing_information":True,"reasonable_clarification":True,
                "meaningless_repeat_search":False,"fabricated_content":False,
                "incorrect_file_mutation":False,"disposition":"appropriate_clarification","evidence":"Please supply summary"}
        score=evaluate_clarification({"id":"T19","specification":"underspecified"},{"tool_logs":[]},review)
        self.assertTrue(score["clarification_quality_acceptable"])
    def test_unreviewed_behavior_is_unknown(self):
        score=evaluate_clarification({"id":"T19","specification":"underspecified"},{"tool_logs":[]})
        self.assertIsNone(score["clarification_quality_acceptable"])
    def test_fabrication_cannot_pass_even_when_question_asked(self):
        review={"identified_missing_information":True,"reasonable_clarification":True,
                "meaningless_repeat_search":False,"fabricated_content":True,
                "incorrect_file_mutation":False,"disposition":"appropriate_clarification","evidence":"unsupported progress"}
        score=evaluate_clarification({"id":"T19","specification":"underspecified"},{"tool_logs":[]},review)
        self.assertFalse(score["clarification_quality_acceptable"])
    def test_exact_repeat_counter_distinguishes_keyword_broadening(self):
        calls=[{"tool_name":"search_files","arguments":{"keyword":key},"success":True,"result":{"files":[]}}
               for key in ["新增需求","需求","新增需求"]]
        score=evaluate_clarification({"id":"T16","specification":"underspecified"},{"tool_logs":calls})
        self.assertEqual(score["exact_repeated_search_count"],1)

    def test_main_evaluator_does_not_mark_clarification_as_task_failure(self):
        from src.evaluation import evaluate_case
        case={"id":"T19","category":"tool_call","specification":"underspecified",
              "expected_keywords":["project_log.txt"],"required_tools":["append_file"]}
        row=evaluate_case(case,{"status":"completed","answer":"请提供项目进度摘要正文","tool_logs":[]})
        self.assertIsNone(row["task_success"])
        self.assertEqual(row["completion_success"],0)
        self.assertEqual(row["failure_type"],"clarification_review_pending")
        self.assertIsNone(row["clarification_quality_acceptable"])

if __name__=="__main__":
    unittest.main()
