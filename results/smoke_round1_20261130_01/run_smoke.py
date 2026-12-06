"""One-shot authorized real smoke run. Core project sources are not modified."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import copy
import json
import os
import time
from datetime import datetime, timezone

import main as experiment
import src.agent as agent_module
import src.model_client as adapter
from config import get_provider_config, redact
from src.agent import TOOLS
from tools import mock_tools

OUT = Path(__file__).resolve().parent
PHASE = "connection"
CURRENT_CASE = ""
SEQUENCE = 0
SDK_RESPONSE = None
REQUEST_PARAMETERS = None
original_chat = adapter.chat
original_get_client = adapter.get_client
original_run_agent = experiment.run_agent
CASE_IDS = ["T01", "T06", "T09", "T16", "T19"]

def now():
    return datetime.now(timezone.utc).isoformat()

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(redact(value), ensure_ascii=False, indent=2), encoding="utf-8")

def log(message):
    line = now() + " " + redact(str(message))
    print(line, flush=True)
    with (OUT / "run.log").open("a", encoding="utf-8") as file:
        file.write(line + "\n")

def observed_client(provider_name=None):
    client = original_get_client(provider_name)
    original_create = client.chat.completions.create
    def create(**params):
        global SDK_RESPONSE, REQUEST_PARAMETERS
        REQUEST_PARAMETERS = redact(copy.deepcopy(params))
        response = original_create(**params)
        SDK_RESPONSE = redact(response.model_dump(exclude_none=True))
        return response
    client.chat.completions.create = create
    return client

def recorded_chat(messages, tools=None, provider_name="deepseek", *, tool_choice=None):
    global SEQUENCE, SDK_RESPONSE, REQUEST_PARAMETERS
    SEQUENCE += 1
    SDK_RESPONSE, REQUEST_PARAMETERS = None, None
    path = OUT / "api_requests" / f"{SEQUENCE:03}_{provider_name}_{PHASE}_{CURRENT_CASE or 'probe'}.json"
    entry = {"timestamp": now(), "provider": provider_name, "phase": PHASE, "case_id": CURRENT_CASE,
             "messages": copy.deepcopy(messages), "tools": copy.deepcopy(tools),
             "tool_choice": tool_choice or ("auto" if tools else None), "status": "started"}
    save(path, entry)
    started = time.perf_counter()
    try:
        reply = original_chat(messages, tools, provider_name, tool_choice=tool_choice)
        entry.update(status="completed", response=reply, sdk_response=SDK_RESPONSE,
                     actual_model_name=reply["model_name"])
        return reply
    except Exception as exc:
        entry.update(status="error", error=redact(str(exc)))
        raise
    finally:
        entry.update(elapsed=time.perf_counter() - started, request_parameters=REQUEST_PARAMETERS)
        save(path, entry)

def connection_check(provider):
    report = {"provider": provider, "status": "pending", "error": "", "model_name": "",
              "checks": {}, "responses": [], "tool_logs": [], "started_at": now()}
    path = OUT / "connections" / f"{provider}.json"
    started = time.perf_counter()
    try:
        cfg = get_provider_config(provider)
        report.update(config=cfg.snapshot(), model_name=cfg.model)
        if cfg.missing():
            report.update(status="skipped", error="Missing: " + ", ".join(cfg.missing()))
            return report
        save(path, report)
        log(f"{provider}: checking plain text")
        plain = recorded_chat([{"role": "user", "content": "Reply exactly TEXT_OK_701."}],
                              provider_name=provider)
        report["responses"].append(plain)
        report["model_name"] = plain["model_name"]
        if (plain["finish_reason"] != "stop" or plain["message"].get("tool_calls")
                or "TEXT_OK_701" not in (plain["message"].get("content") or "")):
            raise RuntimeError("Plain text probe did not return the expected final response")
        report["checks"]["plain_text"] = True
        save(path, report)
        messages = [{"role": "user", "content":
                     "请先用search_files搜索PRD_v2，收到结果后再用read_file读取搜索到的PRD_v2文件。"
                     "最后根据读取的内容列出R13、R14、R15三项需求编号及名称。必须先搜索后读取，分两轮调用工具。"}]
        with mock_tools.output_directory(OUT / "connection_workspaces" / provider):
            seeded = mock_tools.initialize_mock_files()
            if not seeded["success"]:
                raise RuntimeError(seeded["error"])
            for index, expected in enumerate(("search_files", "read_file"), 1):
                log(f"{provider}: checking tool round {index} ({expected})")
                reply = recorded_chat(messages, TOOLS, provider,
                                      tool_choice={"type": "function", "function": {"name": expected}})
                report["responses"].append(reply)
                report["model_name"] = reply["model_name"]
                calls = reply["message"].get("tool_calls") or []
                if not calls:
                    raise RuntimeError(f"Tool round {index} returned no Tool Calls")
                messages.append(reply["message"])
                for call in calls:
                    name = call["function"]["name"]
                    arguments = json.loads(call["function"]["arguments"])
                    if name != expected:
                        raise RuntimeError(f"Tool round {index} returned unexpected function: {name}")
                    tool_started = time.perf_counter()
                    result = mock_tools.execute_tool(name, arguments)
                    report["tool_logs"].append({
                        "round": index, "tool_call_id": call["id"], "tool_name": name,
                        "arguments": arguments, "result": result, "success": result.get("success", False),
                        "latency": time.perf_counter() - tool_started,
                    })
                    messages.append({"role": "tool", "tool_call_id": call["id"],
                                     "content": json.dumps(result, ensure_ascii=False)})
                    if not result.get("success"):
                        raise RuntimeError(f"Tool round {index} execution failed: {result}")
                report["checks"][f"tool_round_{index}"] = True
                save(path, report)
            log(f"{provider}: checking final answer after tool results")
            final = recorded_chat(messages, TOOLS, provider, tool_choice="none")
            report["responses"].append(final)
            answer = final["message"].get("content") or ""
            if final["finish_reason"] != "stop" or final["message"].get("tool_calls"):
                raise RuntimeError("Final answer was incomplete or still requested tools")
            for keyword in ("批量导出", "高级搜索筛选", "异常操作提示"):
                if keyword not in answer:
                    raise RuntimeError("Tool-result grounded answer missing: " + keyword)
            report["checks"].update(function_calling=True, consecutive_tool_rounds=True,
                                    tool_result_roundtrip=True, final_answer=True)
            report.update(status="ready", model_name=final["model_name"], final_answer=answer)
    except Exception as exc:
        report.update(status="api_error" if isinstance(exc, adapter.ModelError) else "probe_failed",
                      error=redact(str(exc)))
    finally:
        report.update(finished_at=now(), latency=time.perf_counter() - started)
        save(path, report)
        log(f"{provider}: connection {report['status']}; {report['error']}")
    return report

def run_once():
    global PHASE, CURRENT_CASE
    # Exclusive lock makes accidental reruns refuse before consuming any API credits.
    with (OUT / "execution.lock").open("x", encoding="utf-8") as file:
        file.write(now())
    adapter.get_client = observed_client
    agent_module.chat = recorded_chat
    reports = {}
    for provider in ("deepseek", "qwen"):
        PHASE, CURRENT_CASE = "connection", ""
        reports[provider] = connection_check(provider)
    save(OUT / "connection_report.json", {"timestamp": now(), "providers": reports})
    cases = json.loads((ROOT / "data/test_cases.json").read_text(encoding="utf-8"))
    cases = [case for case in cases if case["id"] in CASE_IDS]
    assert [case["id"] for case in cases] == CASE_IDS
    original_check = experiment.check_provider
    halted = {}
    def checked(provider):
        return reports[provider]
    def observed_agent(prompt, version, provider, **kwargs):
        global PHASE, CURRENT_CASE
        PHASE = "smoke"
        CURRENT_CASE = next(case["id"] for case in cases if case["prompt"] == prompt)
        if provider in halted:
            return {"provider": provider, "model_name": reports[provider]["model_name"],
                    "prompt_version": version, "status": "skipped", "latency": None,
                    "error": "Paused after API/protocol failure: " + halted[provider]}
        log(f"{provider} {CURRENT_CASE} Prompt {version}: START (one authorized task execution)")
        result = original_run_agent(prompt, version, provider, **kwargs)
        result["actual_model_name"] = result["model_name"]
        result["user_input"] = prompt
        if result["status"] in {"api_error", "not_applicable"}:
            halted[provider] = result["error"]
        log(f"{provider} {CURRENT_CASE}: {result['status']}; latency={result['latency']:.3f}s; "
            f"tokens={result['total_tokens']}; tools={len(result['tool_logs'])}")
        return result
    experiment.check_provider = checked
    experiment.run_agent = observed_agent
    try:
        directory = experiment.run_experiment(["deepseek", "qwen"], ["B"], cases=cases,
                                              results_root=OUT / "experiments")
        save(OUT / "run_index.json", {
            "experiment_id": directory.name, "experiment_directory": str(directory),
            "case_ids": CASE_IDS, "prompt_version": "B", "providers": ["deepseek", "qwen"],
            "request_count": SEQUENCE, "finished_at": now(), "paused": True,
            "next_action": "Wait for explicit user authorization before more API requests.",
        })
        log("FINISHED. Paused. No further API requests authorized.")
    finally:
        experiment.check_provider = original_check
        experiment.run_agent = original_run_agent
        adapter.get_client = original_get_client
        agent_module.chat = original_chat

if __name__ == "__main__":
    run_once()

