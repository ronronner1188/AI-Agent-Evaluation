"""Read-only extraction of historical evidence. No model clients, APIs or experiments."""
from pathlib import Path
import csv, hashlib, json, shutil
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
D1=ROOT/"results/smoke_round1_20261130_01"
D2=ROOT/"results/day2_retest_20261130_01/experiments/day2_20261130T100739_b92d234386"
D3=ROOT/"results/day3_prompt_comparison_20261130_01/experiments/day3_20261130T102517_d73b4191db"
HISTORIES=[D1,ROOT/"results/day2_retest_20261130_01",ROOT/"results/day3_prompt_comparison_20261130_01"]
def load(path):return json.loads(path.read_text(encoding="utf-8"))
def hashes(root):return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}
baseline={str(p.relative_to(ROOT)):hashes(p) for p in HISTORIES}
(OUT/"history_before.json").write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding="utf-8")
s1=load(D1/"comparison_report.json");s2=load(D2/"summary.json");s3=load(D3/"analysis_summary.json")
raw1=list((D1/"experiments/20261130T095513_37ead7991e/raw").glob("*.json"))
raw2=list((D2/"raw").glob("*.json"));raw3=list((D3/"raw").glob("*.json"))
assert [len(raw1),len(raw2),len(raw3)]==[10,12,20]
requests=[len(list((p/"api_requests").glob("*.json"))) for p in (D1,D2,D3)]
assert requests==[46,37,69]
groups=[]
for p,s in s1["summary"].items():
    groups.append({"phase":"Day 1","experiment_id":s1["experiment_id"],"provider":p,"model":s["actual_model_name"],
                   "prompt":"B","n":5,"success":s["auto_success_count"],"score":"automatic_screen",
                   "latency":s["average_latency"],"tokens":s["total_tokens"],"tool_calls":s["tool_call_count"]})
for s in s2["providers"]:
    groups.append({"phase":"Day 2","experiment_id":s2["experiment_id"],"provider":s["provider"],"model":s["actual_model_name"],
                   "prompt":"B","n":6,"success":s["success_count"],"score":"artifact_and_field_checks_v1_1",
                   "latency":s["average_latency"],"tokens":s["total_tokens"],"tool_calls":s["tool_calls"]})
for s in s3["groups"]:
    groups.append({"phase":"Day 3","experiment_id":s3["experiment_id"],"provider":s["provider"],"model":s["actual_model_name"],
                   "prompt":s["prompt_version"],"n":5,"success":s["success_count"],"score":"source_and_artifact_fields_v1",
                   "latency":s["average_latency"],"tokens":s["total_tokens"],"tool_calls":s["total_tool_calls"]})
registry={}
def register(key,title,paths,claim):
    entries=[]
    for index,path in enumerate(paths,1):
        rel=path.relative_to(ROOT).as_posix()
        destination=OUT/"evidence"/(key+"_"+str(index)+"_"+path.name)
        destination.parent.mkdir(exist_ok=True)
        shutil.copy2(path,destination)
        entries.append({"original_path":rel,"copy":destination.relative_to(OUT).as_posix(),
                        "sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    registry[key]={"title":title,"claim_scope":claim,"files":entries}
register("E01","Day 1 五任务基线",[D1/"comparison_report.json",D1/"all_records.csv",D1/"run_index.json"],"仅用于本轮自动初筛与观测耗时、Token；不代表语义准确率。")
register("E02","原T16的两种处理策略",[p for p in raw1 if "_T16" in p.name],"DeepSeek依据两版PRD生成CSV；Qwen要求补充内容。")
register("E03","原T19的合理澄清",[p for p in raw1 if "_T19" in p.name],"日志存在，两者未追加且请求摘要正文或来源。")
register("E04","Day 2 复测与三次重复",[D2/"summary.json",D2/"rescored_v1_1.csv",D2/"repeat_stability.csv",D2/"manifest.json"],"修正评分后各6/6；每模型每任务3次。")
register("E05","否定句假阴性修正",[D2/"scoring_correction_v1_1.json",D2/"raw/deepseek_T19-R_r1.json",D2/"raw/deepseek_T19-R_r2.json"],"两条评分假阴性，统一离线修正；不重跑模型。")
register("E06","信息不足行为分轨",[D2/"clarification_review.json"],"Codex依据既有日志的证据复核，非独立人工盲评。")
register("E07","T19-R来源仍有版本歧义",[D2/"raw/deepseek_T19-R_r2.json",D2/"raw/qwen_T19-R_r1.json",D2/"source_files/PRD_v2.txt"],"仅V2及会议纪要无法直接证明版本增量；字段正确不等于所有断言有来源。")
register("E08","Day 3 四组汇总与配对差异",[D3/"analysis_summary.json",D3/"comparison_enriched.csv",D3/"paired_deltas.csv",D3/"manifest.json"],"每条件每任务一次；包含失败任务的均值与共同成功任务均值分列。")
register("E09","Qwen C T01过早澄清",[D3/"raw/qwen_C_T01.json"],"一个空搜索后停止；未完成发现任务，没有编造检索成功。")
register("E10","无扩展名读取与恢复",[D3/"raw/deepseek_C_T06.json",D3/"raw/deepseek_C_T09.json",D3/"raw/qwen_C_T06.json"],"直接读取词干失败，不代表模型不支持工具调用。")
register("E11","路径参数契约错误",[D3/"raw/qwen_C_T19-R.json"],"传入目录路径被拒绝，随后以basename恢复；未做变更后回读。")
register("E12","Agent自检与评分器核验分离",[D3/"raw/deepseek_C_T16-R.json",D3/"raw/deepseek_C_T19-R.json",D3/"raw/qwen_C_T16-R.json"],"DeepSeek C回读2/2，Qwen C回读0/2；八个产物被外部评分器核验正确。")
register("E13","搜索指标口径与敏感性",[D3/"analysis_notes.json",D3/"model_prompt_summary.csv"],"冻结代理指标与豁免扩展名解析的保守指标不可混淆。")
register("E14","测试集及原型范围",[ROOT/"data/test_cases.json",ROOT/"data/retest_cases.json",ROOT/"data/day3_cases.json",D3/"tools.json",D3/"memory_corpus.json"],"20标准任务+2修订任务；实际实验使用7种任务文本的子集。")
register("E15","隔离与历史保护审计",[D1/"audit.json",D2/"final_audit.json",D3/"audit.json",D3/"validation.json"],"隔离、Token核对及历史未改动；测试增长至74项，不是独立人工审查。")
charts=[
("day1_success.png",D1/"experiments/20261130T095513_37ead7991e/analysis/20261130T095513_37ead7991e/B/task_success_rate.png","Day 1 自动初筛成功率，n=5/模型","20261130T095513_37ead7991e"),
("day2_latency.png",D2/"charts/latency_repeats.png","Day 2 每任务三次实际耗时，单位秒","day2_20261130T100739_b92d234386"),
("day3_success.png",D3/"charts/task_success.png","Day 3 任务成功率，n=5/模型/Prompt","day3_20261130T102517_d73b4191db"),
("day3_tool_calls.png",D3/"charts/tool_calls.png","Day 3 五任务工具调用总次数","day3_20261130T102517_d73b4191db"),
("day3_latency.png",D3/"charts/latency.png","Day 3 平均耗时，包含未完成任务，单位秒","day3_20261130T102517_d73b4191db"),
("day3_tokens.png",D3/"charts/tokens.png","Day 3 五任务实际Token合计","day3_20261130T102517_d73b4191db"),
]
chart_registry=[]
(OUT/"charts").mkdir(exist_ok=True)
for filename,source,caption,experiment in charts:
    target=OUT/"charts"/filename;shutil.copy2(source,target)
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    assert hashlib.sha256(target.read_bytes()).hexdigest()==digest
    chart_registry.append({"file":"charts/"+filename,"source":source.relative_to(ROOT).as_posix(),"sha256":digest,
                           "caption":caption,"experiment_id":experiment})
evidence={"groups":groups,"registry":registry,"charts":chart_registry,
          "counts":{"task_executions":[10,12,20],"api_requests":[46,37,69],"total_task_executions":42,
                    "total_packaged_api_requests":152,"probe_requests_in_day1":8},
          "day2_correction":load(D2/"scoring_correction_v1_1.json"),"day3":s3}
(OUT/"verified_evidence.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf-8")
with (OUT/"metrics_by_round.csv").open("w",encoding="utf-8-sig",newline="") as handle:
    writer=csv.DictWriter(handle,fieldnames=list(groups[0]));writer.writeheader();writer.writerows(groups)
print(json.dumps({"groups":groups,"counts":evidence["counts"],"sources":len(registry),"reused_charts":len(charts)},ensure_ascii=False,indent=2))

