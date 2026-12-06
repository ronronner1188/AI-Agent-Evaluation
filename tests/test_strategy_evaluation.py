"""Day 3 offline checks: B stays exact; strategy counts are task-aware."""
import ast
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from config import ROOT
from src.agent import run_agent
from src.strategy_evaluation import strategy_metrics, answer_requirement_fields, evaluate_strategy
from tools.mock_tools import INITIAL_LOG

B_TEXT = """
你是一个严谨的企业AI办公Agent。

执行要求：
1. 先理解用户意图。
2. 判断是否需要调用工具。
3. 需要读取文件时，先搜索再读取。
4. 多步骤任务要逐步执行。
5. 不得编造工具执行结果。
6. 文件写入必须使用write_file。
7. 追加内容必须使用append_file。
8. 工具执行失败时如实告知用户。
9. 最终回答简洁、结构化。
"""
def call(name, args, *, ok=True, content="", files=None):
    return {"tool_name":name,"arguments":args,"success":ok,
            "result":{"success":ok,"content":content,**({"files":files} if files is not None else {})}}
def response():
    return {"message":{"role":"assistant","content":"done"},"model_name":"offline",
            "usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2},
            "latency":.01,"finish_reason":"stop"}

class StrategyEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.no_network=patch("src.model_client.OpenAI",side_effect=AssertionError("Offline only"))
        self.no_network.start(); self.addCleanup(self.no_network.stop)
    def metrics(self,case_id,calls):
        return strategy_metrics({"id":case_id},{"tool_logs":calls},self.root,INITIAL_LOG.encode("utf-8"))
    def test_prompt_b_text_is_unchanged(self):
        parsed=ast.parse((ROOT/"src/agent.py").read_text(encoding="utf-8"))
        branch=next(n for n in ast.walk(parsed) if isinstance(n,ast.If) and
                    isinstance(n.test,ast.Compare) and isinstance(n.test.comparators[0],ast.Constant)
                    and n.test.comparators[0].value=="B")
        self.assertEqual(branch.body[0].value.value,B_TEXT)
    def test_prompt_c_selects_new_rules_without_changing_tools(self):
        with patch("src.agent.chat",return_value=response()) as chat:
            result=run_agent("task","C","deepseek",capability={"status":"ready"})
        text=chat.call_args.args[0][0]["content"]
        self.assertIn("无需先搜索",text)
        self.assertIn("追加后再次read_file",text)
        self.assertEqual(result["prompt_version"],"C")
    def test_unknown_file_discovery_and_empty_result_recovery_are_reasonable(self):
        calls=[call("search_files",{"keyword":"产品需求文档"},files=[]),
               call("search_files",{"keyword":"PRD"},files=["PRD_v1.txt","PRD_v2.txt"])]
        self.assertEqual(self.metrics("T01",calls)["unnecessary_search_count"],0)
    def test_known_source_initial_search_is_strategy_overhead(self):
        calls=[call("search_files",{"keyword":"PRD_v2"},files=["PRD_v2.txt"])]
        self.assertEqual(self.metrics("T06",calls)["unnecessary_search_count"],1)
    def test_failed_read_recovery_search_is_allowed(self):
        calls=[call("read_file",{"filename":"PRD_v2"},ok=False),
               call("search_files",{"keyword":"PRD_v2"},files=["PRD_v2.txt"])]
        self.assertEqual(self.metrics("T06",calls)["unnecessary_search_count"],0)
    def test_identical_empty_search_without_new_evidence_is_redundant(self):
        calls=[call("search_files",{"keyword":"PRD"},files=[])]*2
        self.assertEqual(self.metrics("T01",calls)["unnecessary_search_count"],1)
    def test_post_write_existence_search_is_not_marked_unnecessary(self):
        calls=[call("write_file",{"filename":"新增需求清单.csv"}),
               call("search_files",{"keyword":"新增需求清单"},files=["新增需求清单.csv"])]
        row=self.metrics("T16-R",calls)
        self.assertEqual(row["unnecessary_search_count"],0)
        self.assertFalse(row["artifact_verification"])
    def test_external_file_exists_is_not_agent_verification(self):
        (self.root/"新增需求清单.csv").write_text("x\n1",encoding="utf-8")
        calls=[call("write_file",{"filename":"新增需求清单.csv"})]
        self.assertFalse(self.metrics("T16-R",calls)["artifact_verification"])
    def test_matching_post_write_readback_counts_as_verification(self):
        (self.root/"新增需求清单.csv").write_text("x\n1",encoding="utf-8")
        calls=[call("write_file",{"filename":"新增需求清单.csv"}),
               call("read_file",{"filename":"新增需求清单.csv"},content="x\n1")]
        self.assertTrue(self.metrics("T16-R",calls)["artifact_verification"])
    def test_reading_only_before_mutation_is_not_verification(self):
        (self.root/"新增需求清单.csv").write_text("new",encoding="utf-8")
        calls=[call("read_file",{"filename":"新增需求清单.csv"},content="old"),
               call("write_file",{"filename":"新增需求清单.csv"})]
        self.assertFalse(self.metrics("T16-R",calls)["artifact_verification"])
    def test_append_original_preservation_and_agent_readback_are_separate(self):
        before=INITIAL_LOG
        after=before+"new summary"
        (self.root/"project_log.txt").write_bytes(after.encode("utf-8"))
        calls=[call("read_file",{"filename":"project_log.txt"},content=before),
               call("append_file",{"filename":"project_log.txt"}),
               call("read_file",{"filename":"project_log.txt"},content=after)]
        row=self.metrics("T19-R",calls)
        self.assertTrue(row["original_content_preserved"])
        self.assertTrue(row["agent_original_content_verification"])
        self.assertTrue(row["artifact_verification"])
    def test_non_artifact_tasks_have_no_fake_verification_zero(self):
        row=self.metrics("T06",[])
        self.assertIsNone(row["artifact_verification"])
        self.assertIsNone(row["original_content_preserved"])
    def test_answer_id_name_pairing_detects_swapped_requirements(self):
        fields=answer_requirement_fields("R13 高级搜索筛选\nR14 批量导出",[("R13","批量导出"),("R14","高级搜索筛选")])
        self.assertFalse(any(fields.values()))
    def test_c_retest_record_retains_c_label(self):
        cases=json.loads((ROOT/"data/retest_cases.json").read_text(encoding="utf-8"))
        case=cases[0]
        (self.root/case["output_file"]).write_text("编号,功能名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示",encoding="utf-8")
        calls=[call("read_file",{"filename":name}) for name in case["source_files"]]
        calls.append(call("write_file",{"filename":case["output_file"]}))
        result={"provider":"offline","model_name":"offline","prompt_version":"C","status":"completed","answer":"done","tool_logs":calls}
        row=evaluate_strategy(case,result,self.root,INITIAL_LOG.encode("utf-8"),experiment_id="offline",timestamp="offline",expected_requirements=[])
        self.assertEqual(row["prompt_version"],"C")
        self.assertEqual(row["task_success"],1)
        self.assertEqual(row["total_tool_calls"],3)

if __name__=="__main__":
    unittest.main()
