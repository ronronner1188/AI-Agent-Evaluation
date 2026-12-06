"""Offline regression tests. SDK network construction is prohibited; artifacts are temporary."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from openai.types.chat import ChatCompletion

from config import ROOT, ProviderConfig, get_provider_config, redact
from src import model_client, model_check
from src.agent import run_agent
from src.evaluation import evaluate_case
from src.analysis import analyze_results
from tools import mock_tools
from main import run_experiment

def tool_call(name="read_file", arguments=None, call_id="call_1"):
    return {"id": call_id, "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments or {"filename": "PRD_v2.docx"})}}

def response(calls=None, content="PRD_v2.docx", finish=None, model="actual-model"):
    return {"message": {"role": "assistant", "content": content, "tool_calls": calls or []},
            "model_name": model, "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "latency": .01, "finish_reason": finish or ("tool_calls" if calls else "stop")}

def sdk_response(calls=None, content="done", model="actual-model"):
    return ChatCompletion.model_validate({
        "id": "test", "object": "chat.completion", "created": 1, "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content,
                                           "tool_calls": calls or []},
                     "finish_reason": "tool_calls" if calls else "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })

CASE = {"id": "T01", "category": "retrieval", "prompt": "Find PRD",
        "expected_keywords": ["PRD_v2"], "required_tools": ["read_file"]}

class MultiModelTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "offline-secret-deepseek", "DEEPSEEK_MODEL": "offline-deepseek",
            "OPENAI_API_KEY": "offline-secret-openai", "OPENAI_MODEL": "offline-openai",
            "QWEN_API_KEY": "offline-secret-qwen", "QWEN_MODEL": "offline-qwen",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.network = patch("src.model_client.OpenAI", side_effect=AssertionError("Network forbidden"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def test_independent_configuration_and_missing_provider(self):
        self.assertEqual(get_provider_config("qwen").model, "offline-qwen")
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            report = model_check.check_provider("openai")
        self.assertEqual(report["status"], "skipped")
        self.assertEqual(get_provider_config("deepseek").model, "offline-deepseek")

    def test_secret_not_in_repr_or_snapshot(self):
        cfg = get_provider_config("deepseek")
        self.assertNotIn(cfg.api_key, repr(cfg))
        self.assertNotIn(cfg.api_key, json.dumps(cfg.snapshot()))
        self.assertEqual(redact("offline-secret-deepseek"), "[REDACTED]")

    def test_reject_credentials_in_base_url(self):
        with patch.dict(os.environ, {"QWEN_BASE_URL": "https://user:pass@example.org/v1"}):
            with self.assertRaises(ValueError):
                get_provider_config("qwen")

    def test_provider_specific_parameters_and_actual_model(self):
        for provider in ("deepseek", "openai", "qwen", "gemini"):
            with self.subTest(provider=provider):
                cfg = ProviderConfig(provider, "test-key", "https://example.org/v1", "configured")
                client = Mock()
                client.chat.completions.create.return_value = sdk_response()
                with patch.object(model_client, "get_provider_config", return_value=cfg), patch.object(
                        model_client, "get_client", return_value=client):
                    result = model_client.chat([{"role": "user", "content": "hello"}], provider_name=provider)
                kwargs = client.chat.completions.create.call_args.kwargs
                self.assertEqual(result["model_name"], "actual-model")
                self.assertEqual(result["usage"]["total_tokens"], 15)
                self.assertEqual("extra_body" in kwargs, provider in {"deepseek", "qwen"})
                if provider == "qwen":
                    self.assertEqual(kwargs["extra_body"], {"enable_thinking": False})

    def test_explicit_parameter_omission(self):
        cfg = ProviderConfig("openai", "test-key", "https://example.org/v1", "configured",
                             send_temperature=False, token_parameter="max_completion_tokens")
        client = Mock()
        client.chat.completions.create.return_value = sdk_response()
        with patch.object(model_client, "get_provider_config", return_value=cfg), patch.object(
                model_client, "get_client", return_value=client):
            model_client.chat([], provider_name="openai")
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs)
        self.assertIn("max_completion_tokens", kwargs)
        self.assertTrue(cfg.snapshot()["parameter_handling"])

    def test_api_error_redacted(self):
        client = Mock()
        client.chat.completions.create.side_effect = RuntimeError("Bad key offline-secret-deepseek")
        with patch.object(model_client, "get_client", return_value=client):
            with self.assertRaises(model_client.ModelError) as caught:
                model_client.chat([], provider_name="deepseek")
        self.assertNotIn("offline-secret-deepseek", str(caught.exception))
        self.assertIn("api_error", str(caught.exception))

    def test_malformed_tool_protocol_rejected(self):
        client = Mock()
        client.chat.completions.create.return_value = sdk_response([tool_call(call_id="")])
        with patch.object(model_client, "get_client", return_value=client):
            with self.assertRaises(model_client.ModelError) as caught:
                model_client.chat([], provider_name="deepseek")
        self.assertEqual(caught.exception.kind, "tool_incompatible")

    def test_connection_probe_round_trip(self):
        call = tool_call("connection_probe", {"nonce": "probe-ok-701"})
        with patch.object(model_check, "chat", side_effect=[
                response([call]), response(content="probe-ok-701")]) as chat:
            report = model_check.check_provider("deepseek")
        self.assertEqual(report["status"], "ready")
        second_messages = chat.call_args_list[1].args[0]
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "call_1")

    def test_connection_without_tools_not_applicable(self):
        with patch.object(model_check, "chat", return_value=response()):
            report = model_check.check_provider("deepseek")
        self.assertEqual(report["status"], "incompatible")
        with patch("src.agent.chat") as chat:
            result = run_agent("test", capability=report)
        chat.assert_not_called()
        self.assertEqual(result["status"], "not_applicable")

    def test_multiple_tool_calls_and_error_feedback(self):
        calls = [tool_call(), tool_call("read_file", {"filename": "missing.txt"}, "call_2")]
        captured = []
        replies = iter([response(calls), response()])
        def fake_chat(messages, **kwargs):
            captured.append(copy.deepcopy(messages))
            return next(replies)
        with patch("src.agent.chat", side_effect=fake_chat):
            result = run_agent("test", provider_name="qwen", capability={"status": "ready"})
        self.assertEqual(len(result["tool_logs"]), 2)
        self.assertTrue(result["tool_logs"][0]["success"])
        self.assertFalse(result["tool_logs"][1]["success"])
        self.assertIn("latency", result["tool_logs"][0])
        self.assertEqual([m["tool_call_id"] for m in captured[1] if m["role"] == "tool"],
                         ["call_1", "call_2"])
        self.assertEqual(result["total_tokens"], 30)
        row = evaluate_case(CASE, result)
        self.assertEqual(row["task_success"], 0)
        self.assertEqual(row["required_tool_coverage"], 1)
        self.assertEqual(row["tool_execution_success_rate"], .5)
        self.assertIsNone(row["accuracy_rate"])

    def test_invalid_json_is_returned_to_model(self):
        call = tool_call()
        call["function"]["arguments"] = "{broken"
        with patch("src.agent.chat", side_effect=[response([call]), response()]):
            result = run_agent("test", capability={"status": "ready"})
        self.assertFalse(result["tool_logs"][0]["success"])
        self.assertEqual(result["tool_logs"][0]["raw_arguments"], "{broken")

    def test_api_failure_retains_prior_tools(self):
        with patch("src.agent.chat", side_effect=[
                response([tool_call()]), model_client.ModelError("deepseek", "api_error", "offline")]):
            result = run_agent("test", capability={"status": "ready"})
        self.assertEqual(result["status"], "api_error")
        self.assertEqual(len(result["tool_logs"]), 1)
        self.assertEqual(len(result["response_logs"]), 2)
        self.assertFalse(result["usage_complete"])

    def test_round_limit(self):
        with patch("src.agent.MAX_TOOL_ROUNDS", 1), patch(
                "src.agent.chat", return_value=response([tool_call()])) as chat:
            result = run_agent("test", capability={"status": "ready"})
        self.assertEqual(result["status"], "round_limit")
        self.assertEqual(len(result["tool_logs"]), 1)
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(chat.call_args.kwargs["tool_choice"], "none")

    def test_absent_usage_remains_unknown(self):
        reply = response()
        reply["usage"] = dict.fromkeys(["prompt_tokens", "completion_tokens", "total_tokens"])
        with patch("src.agent.chat", return_value=reply):
            result = run_agent("test", capability={"status": "ready"})
        self.assertIsNone(result["total_tokens"])
        self.assertFalse(result["usage_complete"])

    def test_keyword_match_and_failed_tool_cannot_pass(self):
        result = {"answer": "PRD_v2", "tool_logs": [{"tool_name": "read_file", "success": False}]}
        row = evaluate_case(CASE, result)
        self.assertEqual(row["keyword_coverage"], 1)
        self.assertEqual(row["task_success"], 0)
        self.assertIsNone(row["accuracy_rate"])
        self.assertEqual(row["review_status"], "pending")

    def test_incompatible_is_excluded_not_failure(self):
        row = evaluate_case(CASE, {"status": "not_applicable"})
        self.assertIsNone(row["task_success"])
        self.assertEqual(row["review_status"], "not_applicable")

    def test_context_isolation_and_restore(self):
        original = mock_tools.OUTPUT_DIR
        with tempfile.TemporaryDirectory() as temp:
            first, second = Path(temp) / "one", Path(temp) / "two"
            for path in (first, second):
                with mock_tools.output_directory(path):
                    self.assertTrue(mock_tools.initialize_mock_files()["success"])
                    self.assertTrue(mock_tools.write_file("same.csv", "x\n1")["success"])
            self.assertEqual((first / "project_log.txt").read_bytes(),
                             (second / "project_log.txt").read_bytes())
        self.assertEqual(mock_tools.OUTPUT_DIR, original)

    def test_runner_isolation_continuation_and_analysis(self):
        import pandas as pd
        cases = [dict(CASE, id="T01"), dict(CASE, id="T02")]
        def check(provider):
            return {"provider": provider, "model_name": provider + "-actual",
                    "status": "skipped" if provider == "qwen" else "ready", "error": ""}
        def run(prompt, version, provider, **kwargs):
            if provider == "deepseek":
                raise RuntimeError("Simulated provider outage")
            seeded = mock_tools.read_file("project_log.txt")
            self.assertEqual(seeded["content"], mock_tools.INITIAL_LOG)
            written = mock_tools.write_file("same.csv", "column\nvalue")
            self.assertTrue(written["success"])
            return {"provider": provider, "model_name": provider + "-actual", "prompt_version": version,
                    "status": "completed", "answer": "PRD_v2", "latency": .1, "usage_complete": True,
                    "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
                    "tool_logs": [{"tool_name": "read_file", "success": True, "arguments": {},
                                   "result": {"success": True}, "latency": .01}]}
        with tempfile.TemporaryDirectory() as temp, patch("main.check_provider", side_effect=check), patch(
                "main.run_agent", side_effect=run):
            directory = run_experiment(["deepseek", "openai", "qwen"], ["A", "B"],
                                       cases=cases, results_root=temp)
            df = pd.read_csv(directory / "evaluation_results.csv")
            self.assertEqual(len(df), 12)
            self.assertEqual(df["experiment_id"].nunique(), 1)
            self.assertEqual(len(list((directory / "raw").glob("*.json"))), 12)
            self.assertEqual(len(list((directory / "analysis").rglob("*.png"))), 10)
            self.assertTrue(df[df.provider.eq("deepseek")]["status"].eq("program_error").all())
            self.assertTrue(df[df.provider.eq("qwen")]["task_success"].isna().all())
            self.assertEqual(len(list((directory / "workspaces/openai").rglob("same.csv"))), 4)
            self.assertNotIn("offline-secret", (directory / "manifest.json").read_text(encoding="utf-8"))
            # Human review affects semantic accuracy only when explicitly marked reviewed.
            df.loc[df.provider.eq("openai"), "review_status"] = "reviewed"
            df.loc[df.provider.eq("openai"), "human_accuracy_rate"] = .75
            df.to_csv(directory / "review.csv", index=False)
            summary = analyze_results(directory / "review.csv")
            self.assertTrue(summary[summary.provider.eq("openai")]["accuracy_rate"].eq(.75).all())

    def test_connection_failure_does_not_abort_remaining_providers(self):
        def check(provider):
            return {"provider": provider, "model_name": provider,
                    "status": "api_error" if provider == "deepseek" else "skipped", "error": "offline"}
        with tempfile.TemporaryDirectory() as temp, patch("main.check_provider", side_effect=check), patch(
                "main.run_agent") as agent:
            directory = run_experiment(["deepseek", "openai"], cases=[CASE], results_root=temp)
            self.assertTrue((directory / "manifest.json").exists())
            agent.assert_not_called()

    def test_test_set_preserved(self):
        cases = json.loads((ROOT / "data/test_cases.json").read_text(encoding="utf-8"))
        self.assertEqual([c["id"] for c in cases], [f"T{i:02}" for i in range(1, 21)])
        self.assertEqual(cases[15]["expected_keywords"], ["新增需求清单.xlsx"])

    def test_explicit_tool_incompatibility_not_task_failure(self):
        error = model_client.ModelError("deepseek", "tool_incompatible", "unsupported tools")
        with patch("src.agent.chat", side_effect=error):
            result = run_agent("test", capability={"status": "ready"})
        self.assertEqual(result["status"], "not_applicable")
        self.assertIsNone(evaluate_case(CASE, result)["task_success"])

    def test_connection_failure_still_executes_next_ready_provider(self):
        def check(provider):
            return {"status": "api_error" if provider == "deepseek" else "ready",
                    "model_name": provider, "error": "offline"}
        reply = {"provider": "openai", "model_name": "openai", "status": "completed",
                 "answer": "PRD_v2", "tool_logs": [], "latency": .1}
        with tempfile.TemporaryDirectory() as temp, patch("main.check_provider", side_effect=check), patch(
                "main.run_agent", return_value=reply) as agent, patch("main.analyze_results"):
            directory = run_experiment(["deepseek", "openai"], cases=[CASE], results_root=temp)
            self.assertEqual(agent.call_count, 1)
            self.assertEqual(agent.call_args.args[2], "openai")
            self.assertTrue((directory / "raw/openai_A_T01.json").exists())

    def test_provider_extensions_preserved(self):
        client = Mock()
        completion = sdk_response([tool_call()])
        completion.choices[0].message.tool_calls[0].__pydantic_extra__ = {
            "extra_content": {"google": {"thought_signature": "test-signature"}}}
        client.chat.completions.create.return_value = completion
        with patch.object(model_client, "get_client", return_value=client):
            reply = model_client.chat([], provider_name="deepseek")
        self.assertEqual(reply["message"]["tool_calls"][0]["extra_content"]["google"]["thought_signature"],
                         "test-signature")
        client.close.assert_called_once()

    def test_truncated_probe_is_not_ready(self):
        call = tool_call("connection_probe", {"nonce": "probe-ok-701"})
        with patch.object(model_check, "chat", side_effect=[
                response([call]), response(content="probe-ok-701", finish="length")]):
            self.assertEqual(model_check.check_provider("deepseek")["status"], "incompatible")

    def test_defaults_respect_configured_provider(self):
        with patch("src.agent.DEFAULT_PROVIDER", "qwen"), patch(
                "src.agent.chat", return_value=response()) as chat:
            result = run_agent("test", capability={"status": "ready"})
        self.assertEqual(result["provider"], "qwen")
        self.assertEqual(chat.call_args.kwargs["provider_name"], "qwen")

if __name__ == "__main__":
    unittest.main()
