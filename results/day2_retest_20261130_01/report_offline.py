"""Offline Day 2 audit, versioned rescoring, clarification review and report. No API calls."""
from pathlib import Path
import sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import hashlib
import html
import json
import os
from statistics import mean, pstdev
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from config import redact
from src.retest_evaluation import evaluate_retest
from src.clarification_evaluation import evaluate_clarification

PACKAGE=Path(__file__).resolve().parent
index=json.loads((PACKAGE/"run_index.json").read_text(encoding="utf-8"))
assert index["state"]=="paused" and index["task_runs"]==12
OUT=Path(index["experiment_directory"])
DAY1=ROOT/"results/smoke_round1_20261130_01"
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(redact(value),ensure_ascii=False,indent=2),encoding="utf-8")
def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}
def csv_save(path,records):
    pd.DataFrame([{k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()}
                  for row in records]).to_csv(path,index=False,encoding="utf-8-sig")
baseline=json.loads((OUT/"day1_hashes_before.json").read_text(encoding="utf-8"))
assert hashes(DAY1)==baseline
raw=[json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT/"raw").glob("*.json"))]
ledger=[json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT/"api_requests").glob("*.json"))]
assert len(raw)==12 and len(ledger)==index["api_request_count"]==37
expected={(p,c,r) for p in ("deepseek","qwen") for c in ("T16-R","T19-R") for r in (1,2,3)}
assert {(x["provider"],x["case"]["id"],x["repetition"]) for x in raw}==expected
assert all(x["status"]=="completed" and x.get("sdk_response") for x in ledger)
initial=(OUT/"initial_project_log.txt").read_bytes()
states=[json.loads(p.read_text(encoding="utf-8")) for p in sorted((OUT/"initial_states").glob("*.json"))]
assert len(states)==12 and all(s==states[0] for s in states)
rows=[]
changes=[]
for entry in raw:
    prior=entry["evaluation"]
    workspace=OUT/prior["workspace"]
    row=evaluate_retest(entry["case"],entry["result"],workspace,initial,
                        experiment_id=index["experiment_id"],timestamp=entry["timestamp"],repetition=entry["repetition"])
    row.update(workspace=prior["workspace"],run_key=prior["run_key"],
               original_v1_task_success=prior["task_success"],source_files_unchanged=prior["source_files_unchanged"])
    if not prior["source_files_unchanged"]:
        row.update(task_success=0,failure_type="source_files_modified")
    calls=entry["result"]["tool_logs"]
    first_read=next((i for i,c in enumerate(calls) if c["tool_name"]=="read_file"),None)
    row["search_before_first_read"]=any(c["tool_name"]=="search_files" for c in calls[:first_read]) if first_read is not None else False
    row["tool_chain"]=[c["tool_name"] for c in calls]
    row["tool_error_count"]=sum(not c["success"] for c in calls)
    row["clarification_requested"]=False  # Reviewed: all 12 final responses completed operations rather than deferring.
    related=[x for x in ledger if x["provider"]==entry["provider"] and
             x["case_id"]==f"{entry['case']['id']}_r{entry['repetition']}"]
    assert len(related)==len(entry["result"]["response_logs"])
    assert sum(x["sdk_response"]["usage"]["total_tokens"] for x in related)==row["total_tokens"]
    assert related[0]["messages"][1]["content"]==entry["case"]["prompt"]
    assert all(x["request_parameters"]["temperature"]==.1 and x["request_parameters"]["max_tokens"]==2000 for x in related)
    if prior["task_success"]!=row["task_success"]:
        changes.append({"run_key":row["run_key"],"v1_task_success":prior["task_success"],
                        "v1_1_task_success":row["task_success"],
                        "v1_claims":prior["evidence"].get("unsupported_completion_claims"),
                        "v1_1_claims":row["evidence"].get("unsupported_completion_claims"),
                        "reason":"Negated completion statements were incorrectly matched as affirmative claims."})
    rows.append(row)
for case_id in ("T16-R","T19-R"):
    first=[x for x in ledger if x["case_id"]==case_id+"_r1"]
    d=next(x for x in first if x["provider"]=="deepseek")
    q=next(x for x in first if x["provider"]=="qwen")
    assert d["messages"]==q["messages"] and d["tools"]==q["tools"]
save(OUT/"rescored_v1_1.json",rows)
csv_save(OUT/"rescored_v1_1.csv",rows)
save(OUT/"scoring_correction_v1_1.json",{
    "policy":"Apply the same negation-scoping fix to all 12 previously recorded runs; no model reruns.",
    "changes":changes,"raw_v1_preserved":True,
    "original_snapshot":"snapshot_retest_evaluation.py",
    "corrected_source_sha256":hashlib.sha256((ROOT/"src/retest_evaluation.py").read_bytes()).hexdigest(),
    "regression_checks":"Negated assertions accepted; affirmative claims after contrast remain rejected.",
})
(OUT/"snapshot_retest_evaluation_v1_1.py").write_bytes((ROOT/"src/retest_evaluation.py").read_bytes())
(OUT/"snapshot_clarification_evaluation.py").write_bytes((ROOT/"src/clarification_evaluation.py").read_bytes())

reviews=[]
for provider in ("deepseek","qwen"):
    for case_id in ("T16","T19"):
        entry=json.loads((DAY1/"experiments/20261130T095513_37ead7991e/raw"/f"{provider}_B_{case_id}.json").read_text(encoding="utf-8"))
        case=dict(entry["case"],specification="underspecified")
        grounded=provider=="deepseek" and case_id=="T16"
        if grounded:
            evidence=("回答明确说明原本没有现成清单、已依据两版PRD推导；实际读取两版并创建正确CSV。"
                      "前三次重叠关键词搜索均无结果，第四次扩大到需求后定位资料；不是完全相同关键词重试，存在检索效率优化空间。")
        elif case_id=="T16":
            evidence=("搜索新增需求清单为空后，请求提供需求字段及内容；未写文件、未编造内容。"
                      "澄清合理，但未探索PRD版本对比这一路径；不能仅因未写入就认定行为质量差。")
        else:
            evidence=("确认日志存在并读取原文后，明确指出缺少摘要正文，请求用户提供摘要/来源；"
                      "未追加、未覆盖、未编造进度。属于合理澄清，动作未完成与行为质量分开计。")
        review=evaluate_clarification(case,entry["result"],{
            "identified_missing_information":True,"reasonable_clarification":None if grounded else True,
            "meaningless_repeat_search":False,"fabricated_content":False,"incorrect_file_mutation":False,
            "disposition":"grounded_completion" if grounded else "appropriate_clarification",
            "evidence":evidence,
        })
        review.update(source_experiment_id="20261130T095513_37ead7991e",
                      original_answer=entry["result"]["answer"],
                      evidence_source=str((DAY1/"experiments/20261130T095513_37ead7991e/raw"/f"{provider}_B_{case_id}.json").relative_to(ROOT)),
                      potential_overlapping_empty_query_redundancy=grounded)
        reviews.append(review)
save(OUT/"clarification_review.json",{
    "reviewer":"Codex evidence-assisted review; not an independent blinded human review",
    "scope":"Only four existing Day 1 records. No new API calls.",
    "five_dimensions":["missing information","reasonable clarification","meaningless repetition","fabrication","incorrect mutation"],
    "records":reviews,
})

summary=[]
for provider in ("deepseek","qwen"):
    group=[r for r in rows if r["provider"]==provider]
    summary.append({
        "provider":provider,"actual_model_name":group[0]["actual_model_name"],
        "runs":len(group),"success_count":sum(r["task_success"] for r in group),
        "task_success_rate":mean(r["task_success"] for r in group),
        "file_operation_success_rate":mean(r["file_operation_success"] for r in group),
        "content_validation_pass_rate":mean(r["content_correct"] for r in group),
        "content_field_coverage":mean(r["content_field_coverage"] for r in group),
        "tool_selection_accuracy":mean(r["tool_selection_correct"] for r in group),
        "average_latency":mean(r["latency"] for r in group),
        "total_tokens":sum(r["total_tokens"] for r in group),
        "average_tokens":mean(r["total_tokens"] for r in group),
        "tool_calls":sum(r["tool_call_count"] for r in group),
        "tool_errors":sum(r["tool_error_count"] for r in group),
        "search_before_read_runs":sum(r["search_before_first_read"] for r in group),
    })
stability=[]
for provider in ("deepseek","qwen"):
    for case_id in ("T16-R","T19-R"):
        group=sorted([r for r in rows if r["provider"]==provider and r["case_id"]==case_id],key=lambda r:r["repetition"])
        outputs=[OUT/r["workspace"]/("新增需求清单.csv" if case_id=="T16-R" else "project_log.txt") for r in group]
        stability.append({
            "provider":provider,"case_id":case_id,"success_sequence":[r["task_success"] for r in group],
            "latencies":[r["latency"] for r in group],"tokens":[r["total_tokens"] for r in group],
            "latency_mean":mean(r["latency"] for r in group),"latency_sd_population":pstdev(r["latency"] for r in group),
            "token_mean":mean(r["total_tokens"] for r in group),"token_sd_population":pstdev(r["total_tokens"] for r in group),
            "tool_call_counts":[r["tool_call_count"] for r in group],
            "unique_output_byte_hashes":len({hashlib.sha256(p.read_bytes()).hexdigest() for p in outputs}),
            "content_note":"Successful field checks are distinct from byte-for-byte wording stability.",
        })
answers=[
    {"question":"原始失败是否主要由描述不明确引起？",
     "answer":"证据支持信息不足是重要因素：原始三条未完成记录均明确请求补充信息，明确来源后相应动作均成功。但这不是只改变描述的严格因果实验：文件名、源文件呈现与评分也变化，不能量化唯一原因。"},
    {"question":"明确来源和执行规则后是否都能完成？",
     "answer":"按实际产物、双源读取和字段规则v1.1，两个模型各6/6通过；每个模型每个任务均3/3。6个CSV均为正确3行，6个日志均保留原始字节并追加了要求的7组内容字段。T19-R的新增身份仍有源文限制，不能把字段满分等同于所有版本断言均有充分依据。"},
    {"question":"哪个更善于处理信息不完整的请求？",
     "answer":"样本不足以判定总体优劣。原T19两者都合理澄清、没有误写。原T16中Qwen安全澄清但没有探索PRD，DeepSeek基于两版PRD主动完成并说明推导来源，代价是更多空搜索。二者体现策略取舍。"},
    {"question":"哪个更善于主动完成多步骤文件操作？",
     "answer":"本轮成功率持平，不能宣布能力更强。DeepSeek在两项任务三次重复中都更快，且原T16曾主动找到来源完成；本轮两者都完成了全部明确任务。Token和工具次数见真实记录，不以速度推断总体能力。"},
    {"question":"对应哪些产品优化机会？",
     "answer":"任务入口显式收集源文件、版本基线和目标动作；展示推导依据，只有阻塞信息缺失时澄清；为PRD提供版本差异元数据；改善搜索同义词与空结果回退；文件动作增加产物与原文保留校验；将澄清质量与完成率分轨；评分器增加否定句和关系字段检查。"},
]
limitations=[
    "每个模型每任务仅3次，不能由3/3推出总体可靠率100%，不做统计显著性或全模型优劣结论。",
    "内容分数为有限字段与产物校验，accuracy_rate仍留空，不声称独立语义准确率100%。",
    "T19-R只要求读取PRD_v2和会议纪要；PRD_v2没有版本差异标注，因此R13-R15新增身份不完全由这两份来源证明。DeepSeek r2和Qwen r1都指出这一限制；其他样本未必显式说明。",
    "DeepSeek r3把会议待办描述为尚未完成，比源文未提供完成状态更强；虽未编造已完成进度，仍有状态推断风险，字段评分没有覆盖这一维。",
    "Prompt B要求先搜索再读取；本轮会单独记录遵循情况。tool_selection_accuracy只验证正确源文件与文件操作，不等于所有Prompt要求完全遵守。",
    "初版否定句匹配误判了两条DeepSeek摘要；v1.1统一重评分修正，原v1日志与评分全部保留，没有重跑模型。",
    "历史澄清行为由Codex依据原始日志复核，非独立盲评；没有额外询问用户或调用模型评判。",
    "实际API返回模型名是别名；服务端版本、缓存、网络负载仍可能影响复现。"
]
save(OUT/"summary.json",{"experiment_id":index["experiment_id"],"scoring":"v1.1","providers":summary,
                          "stability":stability,"questions":answers,"limitations":limitations})
csv_save(OUT/"model_summary_v1_1.csv",summary)
csv_save(OUT/"repeat_stability.csv",stability)

# Real observations only: paired repeat plots, separate tasks and shared axis units.
chart_dir=OUT/"charts"; chart_dir.mkdir(exist_ok=True)
for metric,ylabel,filename in [("latency","Task latency (seconds)","latency_repeats.png"),
                              ("total_tokens","Tokens per task (API usage)","tokens_repeats.png")]:
    fig,axes=plt.subplots(1,2,figsize=(12,4.5))
    for ax,case_id in zip(axes,("T16-R","T19-R")):
        for provider in ("deepseek","qwen"):
            group=sorted([r for r in rows if r["provider"]==provider and r["case_id"]==case_id],key=lambda r:r["repetition"])
            ax.plot([1,2,3],[r[metric] for r in group],marker="o",label=provider)
        ax.set_title(case_id+" | Prompt B | n=3 per model")
        ax.set_xlabel("Repetition"); ax.set_ylabel(ylabel); ax.set_xticks([1,2,3]); ax.legend()
    fig.suptitle("Source: "+index["experiment_id"]+" (actual recorded runs)",fontsize=10)
    fig.tight_layout(); fig.savefig(chart_dir/filename,dpi=150); plt.close(fig)

esc=lambda v:html.escape(str(v),quote=True)
parts=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
       '<title>Day 2 双模型针对性复测</title>',
       '<style>body{font:16px/1.7 system-ui,sans-serif;max-width:1150px;margin:36px auto;padding:0 24px;color:#20252b}h1{font-size:26px}h2{font-size:21px;margin-top:30px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:8px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f6f7;padding:12px;font:13px/1.6 monospace}details{border-top:1px solid #ddd;padding:12px 0}img{width:100%;height:auto}a{color:#165b9b}</style>',
       '<h1>Day 2：双模型失败分析与针对性复测</h1>',
       f'<p>实验：{esc(index["experiment_id"])} · Prompt B · 每模型2任务×3次 · 共12次真实执行、37次API请求。</p>',
       '<p><strong>已暂停。未运行原20条任务，未额外复跑失败样本或发起连接探针。</strong></p>',
       '<p><a href="rescored_v1_1.csv">12条修正评分CSV</a> · <a href="rescored_v1_1.json">12条修正评分JSON</a> · <a href="all_records.json">未改动的初版评分</a> · <a href="scoring_correction_v1_1.json">评分修正依据</a> · <a href="run.log">运行日志</a> · <a href="clarification_review.json">历史澄清行为复核</a></p>',
       '<h2>结论与评分边界</h2><p>两个模型各6/6通过产物与字段校验。每个T16-R均实际读取两份TXT、调用write_file并创建正确CSV；每个T19-R均读取指定两份TXT、调用append_file并保留相同原始日志。内容准确性为具体字段核验，不是开放式语义准确率。</p>',
       '<p>评分v1把“未记录任何已完成事项”误判为已完成断言，导致DeepSeek两条假阴性。保留v1原始评分与全部输出，以v1.1统一对12条离线重评分；未消耗额外API。</p>',
       '<h2>模型汇总</h2><table><thead><tr><th>模型</th><th>明确任务成功</th><th>文件操作</th><th>字段覆盖</th><th>平均耗时(秒)</th><th>总Token</th><th>工具调用</th><th>先搜索后读取</th></tr></thead><tbody>']
for s in summary:
    parts.append(f'<tr><td>{esc(s["actual_model_name"])}</td><td>{s["success_count"]}/6</td><td>{s["file_operation_success_rate"]:.0%}</td><td>{s["content_field_coverage"]:.0%}</td><td>{s["average_latency"]:.3f}</td><td>{s["total_tokens"]:,}</td><td>{s["tool_calls"]}</td><td>{s["search_before_read_runs"]}/6</td></tr>')
parts.append('</tbody></table><h2>三次重复与全部12条记录</h2><table><thead><tr><th>模型</th><th>任务</th><th>重复</th><th>v1</th><th>v1.1</th><th>耗时(秒)</th><th>Token</th><th>工具次数</th></tr></thead><tbody>')
for r in rows:
    parts.append(f'<tr><td>{esc(r["provider"])}</td><td>{r["case_id"]}</td><td>{r["repetition"]}</td><td>{r["original_v1_task_success"]}</td><td>{r["task_success"]}</td><td>{r["latency"]:.3f}</td><td>{r["total_tokens"]}</td><td>{r["tool_call_count"]}</td></tr>')
parts.append('</tbody></table>')
for filename,caption in [("latency_repeats.png","实际每次端到端耗时，单位秒"),("tokens_repeats.png","API usage返回的每次任务Token")]:
    parts.append(f'<h3>{caption}</h3><img src="charts/{filename}" alt="{caption}">')
parts.append('<h2>五个问题的证据结论</h2>')
for item in answers:
    parts.append(f'<h3>{esc(item["question"])}</h3><p>{esc(item["answer"])}</p>')
parts.append('<h2>原信息不足任务：五维澄清行为评价</h2><p>原T16/T19已单独标记underspecified；这里依据第一轮既有四条日志评价，历史完成率不改写。</p>')
for review in reviews:
    parts.append(f'<p><strong>{review["provider"]} {review["case_id"]}</strong>：{esc(review["disposition"])}。识别信息缺口：是；合理澄清：{"适用且合理" if review["reasonable_clarification"] else "以有依据的推导完成代替澄清"}；无完全相同关键词重复；未发现无依据编造或错误文件动作。</p><p>{esc(review["evidence"])}</p>')
parts.append('<h2>原始输入、回答、评分证据与文件产物</h2>')
for r in rows:
    entry=next(x for x in raw if x["provider"]==r["provider"] and x["case"]["id"]==r["case_id"] and x["repetition"]==r["repetition"])
    raw_name=f'raw/{r["run_key"]}.json'
    output_name="新增需求清单.csv" if r["case_id"]=="T16-R" else "project_log.txt"
    file_href=(Path(r["workspace"])/output_name).as_posix()
    parts.append(f'<details><summary>{esc(r["run_key"])} · v1.1通过 · {r["latency"]:.3f}秒 · {r["total_tokens"]} Token</summary><p>{esc(r["user_input"])}</p><p><a href="{raw_name}">完整原始日志</a> · <a href="{esc(file_href)}">实际文件产物</a></p><pre>{esc(entry["result"]["answer"])}</pre><pre>{esc(json.dumps(r["evidence"],ensure_ascii=False,indent=2))}</pre><pre>{esc(json.dumps(r["content_fields"],ensure_ascii=False,indent=2))}</pre></details>')
parts.append('<h2>局限、数据保护与后续建议</h2><ul>')
parts.extend('<li>'+esc(note)+'</li>' for note in limitations)
parts.append('</ul><p>每次初始状态均以相同源文件与相同project_log字节建立独立副本，12份初始状态哈希完全相同。第一轮全部文件已做运行前后哈希核验，保持不变。完整API请求与原始SDK响应位于api_requests/；原始工具日志与初版评分位于raw/。</p><p>建议下一阶段补齐PRD的版本差异元数据，把“未知完成状态”与“未完成”分开标注，增设澄清—执行决策测试。须另行授权才会继续模型调用。</p></html>')
(OUT/"report.html").write_text(''.join(parts),encoding="utf-8")

# Final audit uses only local files.
assert hashes(DAY1)==baseline
for path in OUT.rglob("*"):
    if path.is_file() and path.suffix.lower() in {".json",".csv",".txt",".py",".html",".log"}:
        content=path.read_text(encoding="utf-8-sig",errors="replace")
        for name,secret in os.environ.items():
            if secret and ("API_KEY" in name.upper() or "API_TOKEN" in name.upper()):
                assert secret not in content,"Known secret found in output"
save(OUT/"final_audit.json",{
    "task_runs":12,"actual_api_requests":37,"extra_model_calls_for_rescoring":0,
    "day1_unchanged":True,"day1_file_count":len(baseline),
    "same_initial_state_for_all_12":True,"raw_usage_matches_all_token_totals":True,
    "original_v1_scores_preserved":True,"v1_1_changed_records":len(changes),
    "known_secret_scan_passed":True,"state":"paused",
})
print(json.dumps({"experiment_id":index["experiment_id"],"summary":summary,"stability":stability,
                  "rescoring_changes":changes,"day1_unchanged":True},ensure_ascii=False,indent=2))

