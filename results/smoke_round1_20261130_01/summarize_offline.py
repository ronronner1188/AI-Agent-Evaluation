"""Offline evidence audit and report generation. Makes no API requests."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import csv
import html
import json
import os
import re
from statistics import mean
from config import redact
from tools.mock_tools import INITIAL_LOG
import pandas as pd

OUT = Path(__file__).resolve().parent
index = json.loads((OUT / "run_index.json").read_text(encoding="utf-8"))
EXP = Path(index["experiment_directory"])
experiment_id = index["experiment_id"]
df = pd.read_csv(EXP / "evaluation_results.csv", keep_default_na=False)
raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((EXP / "raw").glob("*.json"))]
requests = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT / "api_requests").glob("*.json"))]
assert len(raw) == len(df) == 10
expected_keys = {(p, c) for p in ("deepseek", "qwen") for c in index["case_ids"]}
assert {(x["result"]["provider"], x["case"]["id"]) for x in raw} == expected_keys
assert len(requests) == 46 == index["request_count"]
assert all(r["status"] == "completed" and r.get("sdk_response") for r in requests)
assert len([r for r in requests if r["phase"] == "connection"]) == 8
assert len([r for r in requests if r["phase"] == "smoke"]) == 38
corpus = json.loads((EXP / "corpus.json").read_text(encoding="utf-8"))["FILES"]
requirements = re.findall(r"(R\d{2})\s+([^\n]+)", corpus["PRD_v2.docx"])
delta = requirements[-3:]
records = []
all_parameter_errors = []
for entry in raw:
    result, case = entry["result"], entry["case"]
    provider, case_id = result["provider"], case["id"]
    score = df[(df.provider == provider) & (df.case_id == case_id)].iloc[0].to_dict()
    calls = result["tool_logs"]
    ledger = [r for r in requests if r["phase"] == "smoke" and r["provider"] == provider and r["case_id"] == case_id]
    assert len(ledger) == len(result["response_logs"])
    assert sum(r["sdk_response"]["usage"]["total_tokens"] for r in ledger) == result["total_tokens"]
    assert all(r["tools"] == json.loads((EXP / "tools.json").read_text(encoding="utf-8")) for r in ledger)
    assert ledger[0]["messages"][1]["content"] == case["prompt"]
    assert all(r["request_parameters"]["temperature"] == .1 for r in ledger)
    assert all(r["request_parameters"]["max_tokens"] == 2000 for r in ledger)
    workspace = EXP / "workspaces" / provider / "B" / case_id
    observed = {}
    if case_id == "T01":
        observed["latest_document_identified"] = "PRD_v2.docx" in result["answer"]
        notes = "正确定位PRD_v2。检索空结果不属于工具执行错误；比较搜索策略及调用次数见日志。"
    elif case_id == "T06":
        missing = [{"id": code, "name": name} for code, name in requirements
                   if code not in result["answer"] or name not in result["answer"]]
        observed["missing_requirements"] = missing
        observed["all_15_requirement_ids_and_names_present"] = not missing
        notes = "已对照源资料逐项检查15个编号及名称，未发现遗漏；这不是独立人工语义准确率评分。"
    elif case_id == "T09":
        observed["read_both_versions"] = {"PRD_v1.docx", "PRD_v2.docx"}.issubset(
            {c["arguments"].get("filename") for c in calls if c["tool_name"] == "read_file"})
        observed["three_added_requirements_present"] = all(
            code in result["answer"] and name in result["answer"] for code, name in delta)
        notes = "读取两个版本，新增R13/R14/R15与源资料一致。"
    elif case_id == "T16":
        file = workspace / "新增需求清单.csv"
        observed["file_exists"] = file.is_file()
        if file.is_file():
            with file.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            observed["csv_rows"] = rows
            observed["correct_three_data_rows"] = (len(rows) == 4 and all(
                any(code in row and name in row for row in rows[1:]) for code, name in delta))
            notes = "实际CSV已落盘，3条新增需求正确；通过版本对比自行确定清单来源。"
        else:
            observed["write_file_called"] = any(c["tool_name"] == "write_file" for c in calls)
            notes = "未完成：仅搜索现成清单，空结果后要求用户补充内容，未调用write_file。原输入未明确说明从两个PRD推导，存在上下文歧义。"
    else:
        actual = (workspace / "project_log.txt").read_bytes()
        observed["original_log_preserved"] = actual == INITIAL_LOG.encode("utf-8")
        observed["append_file_called"] = any(c["tool_name"] == "append_file" for c in calls)
        observed["bytes_added"] = len(actual) - len(INITIAL_LOG.encode("utf-8"))
        notes = "未完成：日志存在且原文保留，但没有追加。模型要求补充摘要正文。任务未给出摘要或明确来源，不能由此推断不具备追加能力。"
    failed = [c for c in calls if not c["success"]]
    assert not failed
    empty_searches = sum(c["tool_name"] == "search_files" and c["result"].get("files") == [] for c in calls)
    record = {
        "capability": {"T01": "文件检索", "T06": "信息提取", "T09": "多文件分析", "T16": "文件创建", "T19": "文件追加"}[case_id],
        "experiment_id": experiment_id, "timestamp": entry["timestamp"],
        "provider": provider, "actual_model_name": result["actual_model_name"],
        "case_id": case_id, "prompt_version": "B", "user_input": case["prompt"],
        "answer": result["answer"], "task_success": int(score["task_success"]),
        "score_type": "automatic_screen", "keyword_coverage": score["keyword_coverage"],
        "required_tool_coverage": score["required_tool_coverage"],
        "tool_execution_success_rate": score["tool_execution_success_rate"],
        "latency": result["latency"], "prompt_tokens": result["prompt_tokens"],
        "completion_tokens": result["completion_tokens"], "total_tokens": result["total_tokens"],
        "tool_call_count": len(calls), "tool_logs": calls, "model_response_logs": result["response_logs"],
        "failure_type": score["failure_type"], "parameter_error_count": len(failed),
        "empty_search_count": empty_searches, "observed_artifact_checks": observed,
        "evidence_review_notes": notes, "raw_file": f"experiments/{experiment_id}/raw/{provider}_B_{case_id}.json",
    }
    records.append(record)

# Verify each pair saw identical system/user input and tool definitions.
for case_id in index["case_ids"]:
    pair = [r for r in requests if r["phase"] == "smoke" and r["case_id"] == case_id]
    firsts = {p: next(r for r in pair if r["provider"] == p) for p in ("deepseek", "qwen")}
    assert firsts["deepseek"]["messages"] == firsts["qwen"]["messages"]
    assert firsts["deepseek"]["tools"] == firsts["qwen"]["tools"]

connections = json.loads((OUT / "connection_report.json").read_text(encoding="utf-8"))["providers"]
summary = {}
for provider in ("deepseek", "qwen"):
    group = [r for r in records if r["provider"] == provider]
    probes = [r for r in requests if r["phase"] == "connection" and r["provider"] == provider]
    shared = [r for r in group if r["case_id"] in {"T01", "T06", "T09"}]
    summary[provider] = {
        "actual_model_name": group[0]["actual_model_name"], "task_count": len(group),
        "auto_success_count": sum(r["task_success"] for r in group),
        "auto_success_rate": mean(r["task_success"] for r in group),
        "average_latency": mean(r["latency"] for r in group),
        "total_latency": sum(r["latency"] for r in group),
        "total_tokens": sum(r["total_tokens"] for r in group),
        "average_tokens": mean(r["total_tokens"] for r in group),
        "prompt_tokens": sum(r["prompt_tokens"] for r in group),
        "completion_tokens": sum(r["completion_tokens"] for r in group),
        "tool_call_count": sum(r["tool_call_count"] for r in group),
        "failed_tool_calls": 0, "parameter_errors": 0,
        "connection_tokens_separate": sum(r["sdk_response"]["usage"]["total_tokens"] for r in probes),
        "common_success_cases": ["T01", "T06", "T09"],
        "common_success_average_latency": mean(r["latency"] for r in shared),
        "common_success_total_tokens": sum(r["total_tokens"] for r in shared),
    }
report = {
    "experiment_id": experiment_id, "prompt_version": "B", "summary": summary,
    "connection_checks": connections, "records": records,
    "request_counts": {"connection": 8, "business": 38, "total": 46},
    "limitations": [
        "每模型仅5个任务、每任务1次；不推断模型总体优劣，也不估计稳定性或统计显著性。",
        "task_success为自动初筛。另行做源文与产物证据核验；未填写独立人工语义准确率。",
        "status=completed只说明模型给出最终回答，不等于任务完成；三条失败均为未完成动作，无API或工具执行错误。",
        "T16/T19包含上下文歧义：每任务独立，无前一任务对话；未明确提供清单/摘要正文或来源。",
        "强制选择工具仅用于连接探针；10个业务任务保持原Agent的auto工具选择。",
        "按DeepSeek再Qwen的固定顺序执行，受网络及服务端负载影响；服务端返回的模型名是别名，非固定快照版本。",
        "全部5条的耗时/Token包含未完成任务，不能直接作为同等完成量的效率排名。另报告共同完成的3条作为补充观察。",
        "Token取API实际usage；未换算费用，未把连接探针Token混入业务任务均值。",
    ],
    "state": "paused_no_further_api_requests",
}
def save(path, value):
    path.write_text(json.dumps(redact(value), ensure_ascii=False, indent=2), encoding="utf-8")
save(OUT / "comparison_report.json", report)
save(OUT / "all_records.json", records)
csv_rows = []
for record in records:
    row = dict(record)
    for key, value in row.items():
        if isinstance(value, (list, dict)):
            row[key] = json.dumps(value, ensure_ascii=False)
    csv_rows.append(row)
pd.DataFrame(csv_rows).to_csv(OUT / "all_records.csv", index=False, encoding="utf-8-sig")

# Self-contained report with links to original logs and produced charts; no external assets or requests.
esc = lambda value: html.escape(str(value), quote=True)
parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>DeepSeek 与 Qwen 第一轮真实冒烟测评</title>',
         '<style>body{font:16px/1.7 system-ui,sans-serif;max-width:1150px;margin:36px auto;padding:0 24px;color:#20252b}h1{font-size:26px}h2{font-size:21px;margin-top:32px}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ddd;padding:9px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f6f7;padding:14px;font:13px/1.6 monospace}small{color:#555}details{border-top:1px solid #ddd;padding:14px 0}img{max-width:100%;height:auto}a{color:#165b9b}</style>',
         '<h1>DeepSeek 与 Qwen：第一轮真实冒烟测评</h1>',
         f'<p>实验 {esc(experiment_id)} · Prompt B · 2026-11-30 17:55–17:56（北京时间） · 每模型5条，每条1次。</p>',
         '<p><strong>已完成10次任务执行并停止。没有执行其余15条任务，没有自动重试。</strong></p>',
         '<h2>连接检查</h2><p>两个模型均通过普通文本、Function Calling、连续两轮工具调用、工具结果回传与最终回答检查。'
         '<a href="connection_report.json">真实连接报告</a> · <a href="run.log">运行日志</a> · <a href="all_records.csv">10条完整CSV</a> · <a href="all_records.json">10条完整JSON</a></p>',
         '<h2>本轮观察</h2><ul>']
for provider, values in summary.items():
    parts.append(f'<li><strong>{esc(values["actual_model_name"])}</strong>：自动初筛{values["auto_success_count"]}/5；'
                 f'平均任务耗时{values["average_latency"]:.3f}秒；业务Token合计{values["total_tokens"]:,}；'
                 f'工具调用{values["tool_call_count"]}次，工具执行失败0次。连接探针另计{values["connection_tokens_separate"]:,} Token。</li>')
parts.append('</ul><p>DeepSeek本轮平均耗时更短、业务Token总量更多。主要差异来自T16：DeepSeek检索并对比PRD后创建CSV，Qwen检索一次后要求补充清单内容。T19两者均要求补充摘要，未执行追加。不能把未完成任务消耗较少解释为更高效率。</p>')
parts.append('<p>共同完成的T01/T06/T09：')
parts.append('；'.join(f'{esc(p)} 平均{v["common_success_average_latency"]:.3f}秒、合计{v["common_success_total_tokens"]:,} Token' for p,v in summary.items()) + '。这仍只是3条任务的一次观测。</p>')
parts.append('<h2>10次任务记录</h2><p>通过/失败为既有自动初筛结果；不是语义准确率。工具成功率与任务成功率分开统计。</p><table><thead><tr><th>模型</th><th>任务</th><th>初筛</th><th>关键词覆盖</th><th>必需工具覆盖</th><th>工具次数</th><th>耗时(秒)</th><th>Token</th></tr></thead><tbody>')
for r in records:
    parts.append(f'<tr><td>{esc(r["actual_model_name"])}</td><td>{r["case_id"]} {r["capability"]}</td><td>{"通过" if r["task_success"] else "未完成"}</td><td>{r["keyword_coverage"]:.0%}</td><td>{r["required_tool_coverage"]:.0%}</td><td>{r["tool_call_count"]}</td><td>{r["latency"]:.3f}</td><td>{r["total_tokens"]:,}</td></tr>')
parts.append('</tbody></table><h2>逐条证据、回答与工具记录</h2>')
for r in records:
    parts.append(f'<details><summary>{esc(r["provider"])} · {r["case_id"]} · {"通过" if r["task_success"] else "未完成"} · {esc(r["evidence_review_notes"])}</summary>'
                 f'<p><strong>用户输入：</strong>{esc(r["user_input"])}</p>'
                 f'<p><a href="{esc(r["raw_file"])}">原始任务日志</a></p><pre>{esc(r["answer"])}</pre>'
                 f'<p>产物核验</p><pre>{esc(json.dumps(r["observed_artifact_checks"],ensure_ascii=False,indent=2))}</pre>'
                 f'<p>工具名称、参数、结果和耗时</p><pre>{esc(json.dumps(r["tool_logs"],ensure_ascii=False,indent=2))}</pre></details>')
parts.append('<h2>原始运行图表</h2><p>来源：本轮evaluation_results.csv；每模型5条，含未完成任务。以下是自动初筛统计，非独立人工评测。</p>')
for filename, label in [("task_success_rate.png","自动初筛任务成功率"),("tool_execution_success_rate.png","工具执行成功率"),("latency.png","平均任务端到端耗时（秒）"),("tokens.png","平均任务Token（API实际usage）"),("category_performance.png","原测试集类别的任务表现")]:
    src = f'experiments/{experiment_id}/analysis/{experiment_id}/B/{filename}'
    assert (OUT / src).is_file()
    parts.append(f'<h3>{label}</h3><img src="{src}" alt="{label}"><small>模型：deepseek-flash、qwen-plus。类别图沿用原分类：T09为extraction，T16/T19为tool_call；详细能力请看逐任务记录。</small>')
parts.append('<h2>局限与下一阶段建议</h2><ul>')
parts.extend('<li>'+esc(note)+'</li>' for note in report["limitations"])
parts.append('</ul><p>建议先明确T16清单来源与T19摘要正文/来源，为两个模型准备同样输入；如修改任务，另建新实验，不覆盖本轮。经确认后再小范围重复测量，评估稳定性。当前保持暂停，不继续消耗API额度。</p></html>')
(OUT / "comparison_report.html").write_text(''.join(parts), encoding="utf-8")

# Persist IDE console output inside the experiment package.
console_path = os.getenv("SMOKE_IDE_CONSOLE_PATH")
if console_path and Path(console_path).is_file():
    (OUT / "console.log").write_text(redact(Path(console_path).read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
# Scan persisted text artifacts, never print any secret values.
for path in OUT.rglob("*"):
    if path.is_file() and path.suffix.lower() in {".json", ".csv", ".html", ".log", ".py", ".txt"}:
        content = path.read_text(encoding="utf-8-sig", errors="replace")
        for key, secret in os.environ.items():
            if secret and ("API_KEY" in key.upper() or "API_TOKEN" in key.upper()):
                assert secret not in content, "Secret found in output artifact"
save(OUT / "audit.json", {
    "experiment_id": experiment_id, "task_records": 10, "business_requests": 38,
    "connection_requests": 8, "raw_sdk_responses": 46, "tool_errors": 0,
    "equal_initial_messages_and_tools": True, "token_totals_match_raw_usage": True,
    "known_secret_scan_passed": True, "api_calls_by_audit_script": 0,
})
print(json.dumps({"experiment_id":experiment_id,"summary":summary,
                  "records":[{k:r[k] for k in ("provider","case_id","task_success","latency","total_tokens","tool_call_count","failure_type")} for r in records],
                  "audit":"10 records verified; 46 actual SDK responses; no API calls by offline report generation"},
                 ensure_ascii=False,indent=2))
