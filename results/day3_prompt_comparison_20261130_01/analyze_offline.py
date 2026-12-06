"""Offline audit and measured B/C comparison; never calls model APIs."""
from pathlib import Path
import sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import hashlib
import html
import json
import os
from statistics import mean
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from config import redact

PACKAGE=Path(__file__).resolve().parent
index=json.loads((PACKAGE/"run_index.json").read_text(encoding="utf-8"))
assert index["state"]=="paused" and index["task_runs"]==20,"Live run not finished"
OUT=Path(index["experiment_directory"])
def save(path,value):
    path.write_text(json.dumps(redact(value),ensure_ascii=False,indent=2),encoding="utf-8")
def csv_save(path,records):
    pd.DataFrame([{k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()}
                  for row in records]).to_csv(path,index=False,encoding="utf-8-sig")
def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}
raw=[json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT/"raw").glob("*.json"))]
ledger=[json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT/"api_requests").glob("*.json"))]
assert len(raw)==20 and len(ledger)==index["api_request_count"]
assert all(r["status"]=="completed" and r.get("sdk_response") for r in ledger)
expected={(p,v,c) for p in ("deepseek","qwen") for v in ("B","C") for c in ("T01","T06","T09","T16-R","T19-R")}
assert {(x["provider"],x["prompt_version"],x["case"]["id"]) for x in raw}==expected
initial_states=[json.loads(p.read_text(encoding="utf-8")) for p in (OUT/"initial_states").glob("*.json")]
assert len(initial_states)==20 and all(s==initial_states[0] for s in initial_states)
rows=[]
for entry in raw:
    row=dict(entry["evaluation"])
    result=entry["result"]
    related=[r for r in ledger if r["provider"]==entry["provider"] and
             r["case_id"]==entry["case"]["id"]+"_"+entry["prompt_version"]]
    assert len(related)==len(result["response_logs"])
    assert sum(r["sdk_response"]["usage"]["total_tokens"] for r in related if r.get("sdk_response"))==result["total_tokens"]
    assert related[0]["messages"][1]["content"]==entry["case"]["prompt"]
    assert related[0]["messages"][0]["content"]==(OUT/f"prompt_{entry['prompt_version']}.txt").read_text(encoding="utf-8")
    assert all(r["tools"]==json.loads((OUT/"tools.json").read_text(encoding="utf-8")) for r in related)
    assert all(r.get("request_parameters",{}).get("temperature")==.1 for r in related)
    assert all(r.get("request_parameters",{}).get("max_tokens")==2000 for r in related)
    assert row["source_files_unchanged"]
    calls=result.get("tool_logs",[])
    row["tool_error_count"]=sum(not c["success"] for c in calls)
    row["tool_errors"]=[{"tool_name":c["tool_name"],"arguments":c["arguments"],"result":c["result"]}
                         for c in calls if not c["success"]]
    row["tool_chain"]=[c["tool_name"] for c in calls]
    # Sensitivity only: do not rewrite the frozen metric.
    # PRD_v1/v2 are stems, not complete tool handles, so upfront searches may legitimately resolve extensions.
    candidates=[d for d in row["unnecessary_search_details"] if row["case_id"] in {"T06","T09"} and
                d["reason"]=="discovery_search_for_explicit_source" and "prd" in d["keyword"]]
    row["possible_filename_resolution_search_count"]=len(candidates)
    row["conservative_unnecessary_search_count"]=row["unnecessary_search_count"]-len(candidates)
    row["conservative_metric_note"]="Sensitivity: exempt possible extension-resolution searches in T06/T09; frozen v1 metric remains unchanged."
    rows.append(row)
for case_id in ("T01","T06","T09","T16-R","T19-R"):
    for version in ("B","C"):
        pair=[r for r in ledger if r["case_id"]==case_id+"_"+version]
        first={p:next(r for r in pair if r["provider"]==p) for p in ("deepseek","qwen")}
        assert first["deepseek"]["messages"]==first["qwen"]["messages"]
    assert len({r["user_input"] for r in rows if r["case_id"]==case_id})==1
summary=[]
for provider in ("deepseek","qwen"):
    for version in ("B","C"):
        group=[r for r in rows if r["provider"]==provider and r["prompt_version"]==version]
        artifacts=[r for r in group if r["artifact_verification"] is not None]
        appends=[r for r in group if r["original_content_preserved"] is not None]
        summary.append({
            "provider":provider,"actual_model_name":group[0]["actual_model_name"],"prompt_version":version,
            "runs":5,"success_count":sum(r["task_success"] for r in group),
            "task_success_rate":mean(r["task_success"] for r in group),
            "content_field_coverage":mean(r["content_field_coverage"] for r in group),
            "search_calls":sum(r["search_call_count"] for r in group),
            "unnecessary_searches_frozen_v1":sum(r["unnecessary_search_count"] for r in group),
            "possible_filename_resolution_searches":sum(r["possible_filename_resolution_search_count"] for r in group),
            "unnecessary_searches_conservative":sum(r["conservative_unnecessary_search_count"] for r in group),
            "read_calls":sum(r["read_file_call_count"] for r in group),
            "write_calls":sum(r["write_file_call_count"] for r in group),
            "append_calls":sum(r["append_file_call_count"] for r in group),
            "total_tool_calls":sum(r["total_tool_calls"] for r in group),
            "average_latency":mean(r["latency"] for r in group),
            "total_tokens":sum(r["total_tokens"] for r in group),
            "average_tokens":mean(r["total_tokens"] for r in group),
            "agent_artifact_verifications":sum(r["artifact_verification"] for r in artifacts),
            "artifact_runs":len(artifacts),
            "evaluator_verified_artifacts":sum(bool(r["artifact_verified_by_evaluator"]) for r in artifacts),
            "original_content_preserved":sum(r["original_content_preserved"] for r in appends),
            "append_runs":len(appends),
            "tool_errors":sum(r["tool_error_count"] for r in group),
        })
paired=[]
for provider in ("deepseek","qwen"):
    for case_id in ("T01","T06","T09","T16-R","T19-R"):
        b=next(r for r in rows if r["provider"]==provider and r["prompt_version"]=="B" and r["case_id"]==case_id)
        c=next(r for r in rows if r["provider"]==provider and r["prompt_version"]=="C" and r["case_id"]==case_id)
        paired.append({"provider":provider,"case_id":case_id,
                       **{metric+"_B":b[metric] for metric in ("task_success","total_tool_calls","latency","total_tokens","unnecessary_search_count","artifact_verification")},
                       **{metric+"_C":c[metric] for metric in ("task_success","total_tool_calls","latency","total_tokens","unnecessary_search_count","artifact_verification")},
                       "tool_call_delta_C_minus_B":c["total_tool_calls"]-b["total_tool_calls"],
                       "latency_delta_C_minus_B":c["latency"]-b["latency"],
                       "token_delta_C_minus_B":c["total_tokens"]-b["total_tokens"]})
common=[]
for provider in ("deepseek","qwen"):
    ids=[r["case_id"] for r in paired if r["provider"]==provider and r["task_success_B"] and r["task_success_C"]]
    common.append({"provider":provider,"common_success_cases":ids,
                   **{f"average_latency_{v}":mean(r["latency"] for r in rows if r["provider"]==provider and r["prompt_version"]==v and r["case_id"] in ids) for v in ("B","C")},
                   **{f"total_tokens_{v}":sum(r["total_tokens"] for r in rows if r["provider"]==provider and r["prompt_version"]==v and r["case_id"] in ids) for v in ("B","C")}})
failures=[{"run_key":r["run_key"],"failure_type":r["failure_type"],"answer":r["answer"],"tool_chain":r["tool_chain"],
           "content_fields":r["content_fields"]} for r in rows if not r["task_success"]]
verification_gaps=[r["run_key"] for r in rows if r["prompt_version"]=="C" and r["artifact_verification"] is False]
save(OUT/"analysis_summary.json",{"experiment_id":index["experiment_id"],"groups":summary,"paired":paired,
                                 "common_success_comparison":common,"failures":failures,"C_verification_gaps":verification_gaps})
save(OUT/"analysis_records.json",rows)
csv_save(OUT/"comparison_enriched.csv",rows)
csv_save(OUT/"model_prompt_summary.csv",summary)
csv_save(OUT/"paired_deltas.csv",paired)

charts=OUT/"charts"; charts.mkdir(exist_ok=True)
for metric,title,ylabel,filename in [
    ("task_success_rate","Task success by model and prompt","Success rate (5 tasks per condition)","task_success.png"),
    ("total_tool_calls","Total tool calls by model and prompt","Tool calls across 5 tasks","tool_calls.png"),
    ("average_latency","Mean end-to-end task latency","Seconds per task (including unfinished tasks)","latency.png"),
    ("total_tokens","Token consumption by model and prompt","Tokens across 5 tasks (API usage)","tokens.png")]:
    frame=pd.DataFrame(summary).pivot(index="provider",columns="prompt_version",values=metric).reindex(["deepseek","qwen"])
    fig,ax=plt.subplots(figsize=(9,5))
    frame.plot.bar(ax=ax,rot=0)
    ax.set_title(title+" | one run per task/condition")
    ax.set_xlabel("Provider (actual models: deepseek-flash / qwen-plus)"); ax.set_ylabel(ylabel)
    if metric=="task_success_rate":ax.set_ylim(0,1.12)
    ax.legend(title="Prompt")
    fig.text(.01,.01,"Source: "+index["experiment_id"]+"; n=5/group, not a population estimate.",fontsize=8)
    fig.tight_layout(rect=(0,.04,1,1)); fig.savefig(charts/filename,dpi=150); plt.close(fig)

notes_path=PACKAGE/"analysis_notes.json"
notes=json.loads(notes_path.read_text(encoding="utf-8")) if notes_path.exists() else {}
if notes:
    save(OUT/"analysis_notes.json",notes)
esc=lambda value:html.escape(str(value),quote=True)
parts=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
       '<title>Day 3 Prompt B/C 真实对照实验</title>',
       '<style>body{font:16px/1.7 system-ui,sans-serif;max-width:1180px;margin:36px auto;padding:0 24px;color:#20252b}h1{font-size:26px}h2{font-size:21px;margin-top:30px}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ddd;padding:8px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f6f7;padding:12px;font:13px/1.6 monospace}details{border-top:1px solid #ddd;padding:12px 0}img{width:100%;height:auto}a{color:#165b9b}</style>',
       '<h1>Day 3：Prompt B / C 真实对照实验</h1>',
       f'<p>{esc(index["experiment_id"])} · 2模型×2Prompt×5任务 · 每条件每任务一次 · 已停止API调用。</p>',
       '<p><a href="comparison.csv">冻结指标原始CSV</a> · <a href="comparison_enriched.csv">附解释与敏感性指标CSV</a> · <a href="all_records.json">原始评分JSON</a> · <a href="paired_deltas.csv">逐任务配对差值</a> · <a href="run.log">运行日志</a></p>',
       '<h2>控制与指标口径</h2><p>Prompt B原文保留。20次执行使用相同工具定义、相同资料库、相同任务输入、相同评分规则和相同初始文件字节；独立目录，模型与Prompt顺序交错。没有额外连接探针或模型重跑。Prompt C的自检要求只作为策略指标，不改变B/C共有的产物成功标准。</p>',
       '<p>unnecessary_search_count是运行前固定的任务策略代理指标：已指定来源的初始搜索、无新证据重复查询、发现最新文档后继续发现搜索。T01初始发现、失败读取后的恢复搜索、变更后存在性验证不直接计无效。'
       '但T06/T09实际只给出PRD_v1/v2词干，工具要求含扩展名的精确名称，因此 upfront 搜索可能有必要。另给出排除这类文件名解析候选的保守口径；两种指标并列，不改写冻结结果，不将计数下降直接解释为效率改善。</p>',
       '<p>artifact_verification指Agent变更后实际回读且内容与最终文件一致；它不代表内部推理可观测。评分器核验另记artifact_verified_by_evaluator。original_content_preserved只对追加任务适用，按原始字节前缀检查。</p>',
       '<h2>四组结果</h2><table><thead><tr><th>模型/Prompt</th><th>成功</th><th>搜索</th><th>无效代理/保守</th><th>工具总数</th><th>平均秒</th><th>Token合计</th><th>Agent回读/产物任务</th></tr></thead><tbody>']
for s in summary:
    parts.append(f'<tr><td>{esc(s["provider"])} {s["prompt_version"]}</td><td>{s["success_count"]}/5</td><td>{s["search_calls"]}</td><td>{s["unnecessary_searches_frozen_v1"]}/{s["unnecessary_searches_conservative"]}</td><td>{s["total_tool_calls"]}</td><td>{s["average_latency"]:.3f}</td><td>{s["total_tokens"]:,}</td><td>{s["agent_artifact_verifications"]}/{s["artifact_runs"]}</td></tr>')
parts.append('</tbody></table>')
for filename,label in [("task_success.png","任务成功率"),("tool_calls.png","工具调用总次数"),("latency.png","平均任务端到端耗时"),("tokens.png","Token消耗")]:
    parts.append(f'<h3>{label}</h3><img src="charts/{filename}" alt="{label}">')
parts.append('<h2>相同完成量的补充比较</h2>')
for s in common:
    parts.append(f'<p>{esc(s["provider"])}：两种Prompt均成功的任务{esc(s["common_success_cases"])}；B/C平均耗时{s["average_latency_B"]:.3f}/{s["average_latency_C"]:.3f}秒，Token合计{s["total_tokens_B"]:,}/{s["total_tokens_C"]:,}。这是描述性补充，不能替代含失败任务的完整结果。</p>')
for section in ("questions","recommendations","limitations"):
    if notes.get(section):
        parts.append('<h2>'+{"questions":"七个实验问题","recommendations":"产品优化建议","limitations":"局限与结论边界"}[section]+'</h2>')
        for item in notes[section]:
            if isinstance(item,dict):
                parts.append('<h3>'+esc(item["question"])+'</h3><p>'+esc(item["answer"])+'</p>')
            else:parts.append('<p>'+esc(item)+'</p>')
parts.append('<h2>失败案例与策略不遵循</h2>')
if failures:
    for failure in failures:
        parts.append(f'<h3>{esc(failure["run_key"])}</h3><p>{esc(failure["failure_type"])}</p><pre>{esc(failure["answer"])}</pre><pre>{esc(failure["tool_chain"])}</pre>')
else:parts.append('<p>没有核心任务失败；仍需检查自检遵循与工具错误。</p>')
parts.append('<p>Prompt C未观察到变更后回读的产物任务：'+esc(verification_gaps)+'</p>')
parts.append('<h2>全部20条记录、回答与证据</h2>')
for r in rows:
    entry=next(x for x in raw if x["provider"]==r["provider"] and x["prompt_version"]==r["prompt_version"] and x["case"]["id"]==r["case_id"])
    parts.append(f'<details><summary>{esc(r["run_key"])} · {"通过" if r["task_success"] else "未完成"} · {r["latency"]:.3f}秒 · {r["total_tokens"]} Token</summary><p>{esc(r["user_input"])}</p><p><a href="raw/{r["run_key"]}.json">完整原始JSON（含工具参数、结果、响应耗时与Token）</a></p><pre>{esc(r["answer"])}</pre><pre>{esc(json.dumps(r["content_fields"],ensure_ascii=False,indent=2))}</pre><pre>{esc(json.dumps(r["unnecessary_search_details"],ensure_ascii=False,indent=2))}</pre><pre>{esc(json.dumps(entry["result"]["tool_logs"],ensure_ascii=False,indent=2))}</pre></details>')
parts.append('<h2>审计</h2><p>逐请求原始SDK响应在api_requests/，产物在workspaces/；每轮模型Token合计与SDK usage核对。历史Day 1/Day 2文件及Prompt B原文已核验，均未改变。报告生成不调用模型API。</p></html>')
(OUT/"report.html").write_text(''.join(parts),encoding="utf-8")

history=json.loads((OUT/"history_hashes_before.json").read_text(encoding="utf-8"))
assert hashes(ROOT/"results/smoke_round1_20261130_01")==history["day1"]
assert hashes(ROOT/"results/day2_retest_20261130_01")==history["day2"]
for path in OUT.rglob("*"):
    if path.is_file() and path.suffix.lower() in {".json",".csv",".txt",".py",".html",".log"}:
        content=path.read_text(encoding="utf-8-sig",errors="replace")
        for name,secret in os.environ.items():
            if secret and ("API_KEY" in name.upper() or "API_TOKEN" in name.upper()):
                assert secret not in content,"Known API secret in artifact"
save(OUT/"audit.json",{"task_runs":20,"actual_api_requests":len(ledger),
                       "all_initial_states_identical":True,"B_and_C_user_inputs_and_tools_equal":True,
                       "raw_usage_matches_token_totals":True,"history_unchanged":True,
                       "known_secret_scan_passed":True,"offline_analysis_api_requests":0,
                       "prompt_B_unchanged":True,"all_8_artifacts_verified_by_evaluator":all(
                           r["artifact_verified_by_evaluator"] for r in rows if r["artifact_verification"] is not None),
                       "all_4_original_logs_preserved":all(r["original_content_preserved"] for r in rows if r["original_content_preserved"] is not None),
                       "state":"paused"})
print(json.dumps({"experiment_id":index["experiment_id"],"groups":summary,"common":common,
                  "failures":failures,"C_verification_gaps":verification_gaps},ensure_ascii=False,indent=2))
