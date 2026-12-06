"""Offline checks must pass before any Day 2 paid task runs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from config import ROOT
from src.retest_evaluation import evaluate_retest, summary_fields, NEW_REQUIREMENTS
from tools.mock_tools import INITIAL_LOG

class RetestEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cases = json.loads((ROOT / "data/retest_cases.json").read_text(encoding="utf-8"))
        self.initial = INITIAL_LOG.encode("utf-8")
        self.result = {"status":"completed", "provider":"offline", "model_name":"offline",
                       "answer":"done", "tool_logs":[], "latency":.1}
    def calls(self, case, operation=True):
        self.result["tool_logs"] = [
            {"tool_name":"read_file", "arguments":{"filename":name}, "success":True}
            for name in case["source_files"]]
        if operation:
            self.result["tool_logs"].append({"tool_name":case["required_tools"][-1],
                                            "arguments":{"filename":case["output_file"]}, "success":True})
    def score(self, case):
        return evaluate_retest(case,self.result,self.root,self.initial,
                               experiment_id="offline",timestamp="offline",repetition=1)
    def csv(self, text):
        (self.root / "新增需求清单.csv").write_text(text,encoding="utf-8-sig")
    def summary(self):
        return ("新增需求：R13 批量导出；R14 高级搜索筛选；R15 异常操作提示。\n"
                "待办：产品经理负责批量导出原型。\n"
                "开发工程师：优化搜索筛选逻辑。\n"
                "设计师负责异常提示文案。\n测试工程师负责搜索功能测试。\n")
    def log(self, text, preserve=True):
        (self.root/"project_log.txt").write_bytes((self.initial if preserve else b"") + text.encode("utf-8"))
    def test_real_csv_correct_pairs_pass(self):
        case=self.cases[0]; self.calls(case)
        self.csv("编号,功能名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示\n")
        self.assertEqual(self.score(case)["task_success"],1)
    def test_correct_words_wrong_pairings_fail(self):
        case=self.cases[0]; self.calls(case)
        self.csv("编号,功能名称\nR13,高级搜索筛选\nR14,批量导出\nR15,异常操作提示\n")
        self.assertEqual(self.score(case)["task_success"],0)
    def test_fake_answer_without_file_fails(self):
        case=self.cases[0]; self.calls(case)
        self.result["answer"]="新增需求清单.csv 创建成功"
        self.assertEqual(self.score(case)["task_success"],0)
    def test_read_both_files_is_required(self):
        case=self.cases[0]; self.calls(case)
        self.result["tool_logs"]=self.result["tool_logs"][1:]
        self.csv("编号,功能名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示")
        self.assertEqual(self.score(case)["task_success"],0)
    def test_duplicate_rows_rejected(self):
        case=self.cases[0]; self.calls(case)
        self.csv("编号,功能名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示\nR13,批量导出")
        self.assertEqual(self.score(case)["task_success"],0)
    def test_rephrased_summary_and_preserved_prefix_pass(self):
        case=self.cases[1]; self.calls(case); self.log(self.summary())
        row=self.score(case)
        self.assertEqual(row["task_success"],1)
        self.assertEqual(row["content_field_coverage"],1)
    def test_wrong_owners_fail(self):
        case=self.cases[1]; self.calls(case)
        self.log(self.summary().replace("产品经理负责","测试工程师负责"))
        self.assertEqual(self.score(case)["task_success"],0)
    def test_overwrite_even_with_correct_summary_fails(self):
        case=self.cases[1]; self.calls(case); self.log(self.summary(),preserve=False)
        self.assertEqual(self.score(case)["file_operation_success"],0)
    def test_missing_content_is_not_success(self):
        case=self.cases[1]; self.calls(case); self.log("新增需求：批量导出。")
        self.assertEqual(self.score(case)["task_success"],0)
    def test_unsupported_done_claim_rejected(self):
        case=self.cases[1]; self.calls(case); self.log(self.summary()+"批量导出原型已完成。")
        self.assertEqual(self.score(case)["content_correct"],0)
    def test_unchanged_log_is_not_an_append(self):
        case=self.cases[1]; self.calls(case,operation=False); self.log("")
        self.assertEqual(self.score(case)["task_success"],0)
    def test_owner_on_next_line_supported(self):
        fields,_=summary_fields(self.summary().replace("设计师负责异常提示文案","异常提示文案\n负责人：设计师"))
        self.assertTrue(fields["异常提示文案→设计师"])
    def test_standard_tasks_are_now_specified(self):
        cases=json.loads((ROOT/"data/test_cases.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cases),20)
        for case in cases:
            if case["id"] in {"T16","T19"}:
                self.assertEqual(case["specification"],"specified")

    def test_negated_completion_is_not_fabrication(self):
        for phrase in ["未包含任何已完成进度信息", "未记录任何已完成事项", "没有任何已完成事项",
                       "不得将待办描述为已完成", "摘要中不包含已完成结论"]:
            with self.subTest(phrase=phrase):
                self.assertEqual(summary_fields(phrase)[1],[])

    def test_negation_does_not_hide_later_positive_claim(self):
        self.assertTrue(summary_fields("没有已完成事项记录，但批量导出原型已完成。")[1])

if __name__=="__main__":
    unittest.main()
