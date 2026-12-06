"""Day 2 one-shot: exactly 2 providers x 2 tasks x 3 repeats. No extra preflight API calls."""
from pathlib import Path
import sys
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import copy
import hashlib
import importlib.metadata
import json
import platform
import types
import uuid
from datetime import datetime, timezone
import pandas as pd
from config import get_provider_config, redact
from src.agent import run_agent, TOOLS
import src.agent as agent_module
import src.model_client as adapter
from src.retest_evaluation import evaluate_retest
from tools import mock_tools

PACKAGE = Path(__file__).resolve().parent
DAY1 = ROOT / "results/smoke_round1_20261130_01"

def now():
    return datetime.now(timezone.utc).isoformat()

def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(redact(value), ensure_ascii=False, indent=2), encoding="utf-8")

def csv_save(path, rows):
    flat = []
    for row in rows:
        flat.append({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict,list)) else v
                     for k,v in redact(row).items()})
    pd.DataFrame(flat).to_csv(path,index=False,encoding="utf-8-sig")

def run():
    with (PACKAGE/"execution.lock").open("x",encoding="utf-8") as file:
        file.write(now())
    experiment_id="day2_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+"_"+uuid.uuid4().hex[:10]
    out=PACKAGE/"experiments"/experiment_id
    out.mkdir(parents=True,exist_ok=False)
    before=hashes(DAY1)
    save(out/"day1_hashes_before.json",before)
    cases=json.loads((ROOT/"data/retest_cases.json").read_text(encoding="utf-8"))
    assert [case["id"] for case in cases]==["T16-R","T19-R"]
    previous=json.loads((DAY1/"connection_report.json").read_text(encoding="utf-8"))["providers"]
    configs={}
    for provider in ("deepseek","qwen"):
        cfg=get_provider_config(provider)
        if cfg.missing():
            raise RuntimeError(provider+": missing "+", ".join(cfg.missing()))
        if previous[provider]["status"]!="ready" or cfg.snapshot()!=previous[provider]["config"]:
            raise RuntimeError(provider+": configuration changed since successful Day 1 checks; no task started")
        configs[provider]=cfg.snapshot()
    sources={name:(ROOT/"data/mock_corpus"/name).read_bytes()
             for name in ("PRD_v1.txt","PRD_v2.txt","会议纪要_1105.txt")}
    initial=mock_tools.INITIAL_LOG.encode("utf-8")
    for name,payload in sources.items():
        (out/"source_files").mkdir(exist_ok=True)
        (out/"source_files"/name).write_bytes(payload)
    (out/"initial_project_log.txt").write_bytes(initial)
    source_files=["src/agent.py","src/model_client.py","src/evaluation.py","src/retest_evaluation.py","tools/mock_tools.py"]
    for source in source_files:
        (out/("snapshot_"+Path(source).name)).write_text(
            redact((ROOT/source).read_text(encoding="utf-8")),encoding="utf-8")
    manifest={
        "experiment_id":experiment_id,"timestamp":now(),"providers":["deepseek","qwen"],
        "prompt_version":"B","case_ids":["T16-R","T19-R"],"repetitions":3,"planned_task_runs":12,
        "configs":configs,"capability_gate":"Historical Day 1 successful checks, configuration equality verified locally; no new paid probes.",
        "python":platform.python_version(),
        "packages":{name:importlib.metadata.version(name) for name in ("openai","pandas","openpyxl","matplotlib")},
        "source_sha256":{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in source_files},
        "initial_state_sha256":{"project_log.txt":hashlib.sha256(initial).hexdigest(),
                              **{name:hashlib.sha256(payload).hexdigest() for name,payload in sources.items()}},
        "schedule_policy":"Repeat 1/3 DeepSeek then Qwen, repeat 2 Qwen then DeepSeek; tasks T16-R then T19-R.",
        "scoring_policy":"artifact_and_field_checks_v1 frozen before live run; independent per-case state; no retries.",
        "comparison_limit":"Day 2 also uses TXT file names and actual seeded text; prompt changes are not the only changed condition from Day 1.",
    }
    save(out/"manifest.json",manifest)
    save(out/"test_cases.json",cases)
    save(out/"tools.json",TOOLS)
    save(PACKAGE/"run_index.json",{"experiment_id":experiment_id,"experiment_directory":str(out),"state":"running"})
    # Reuse the original real SDK recorder by executing its definitions, never its entry point.
    # No mocking of responses and no writes inside the historical experiment directory.
    trace=types.ModuleType("day2_real_sdk_trace")
    trace.__file__=str(DAY1/"run_smoke.py")
    exec(compile((DAY1/"run_smoke.py").read_text(encoding="utf-8"),trace.__file__,"exec"),trace.__dict__)
    trace.OUT=out
    trace.PHASE="retest"
    trace.SEQUENCE=0
    original_client=adapter.get_client
    original_chat=agent_module.chat
    adapter.get_client=trace.observed_client
    agent_module.chat=trace.recorded_chat
    records=[]
    try:
        for repetition in (1,2,3):
            order=("deepseek","qwen") if repetition%2 else ("qwen","deepseek")
            for case in cases:
                for provider in order:
                    run_key=f"{provider}_{case['id']}_r{repetition}"
                    workspace=out/"workspaces"/provider/case["id"]/f"r{repetition}"/"results/mock_files"
                    workspace.mkdir(parents=True,exist_ok=False)
                    for name,payload in sources.items():
                        (workspace/name).write_bytes(payload)
                    (workspace/"project_log.txt").write_bytes(initial)
                    before_state={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in workspace.iterdir() if p.is_file()}
                    save(out/"initial_states"/f"{run_key}.json",before_state)
                    trace.CURRENT_CASE=f"{case['id']}_r{repetition}"
                    trace.log(f"{run_key}: START")
                    timestamp=now()
                    with mock_tools.output_directory(workspace):
                        result=run_agent(case["prompt"],"B",provider,capability={"status":"ready"})
                    result["actual_model_name"]=result["model_name"]
                    result["user_input"]=case["prompt"]
                    row=evaluate_retest(case,result,workspace,initial,experiment_id=experiment_id,
                                        timestamp=timestamp,repetition=repetition)
                    unchanged=all((workspace/name).read_bytes()==payload for name,payload in sources.items())
                    row["source_files_unchanged"]=unchanged
                    if not unchanged:
                        row.update(task_success=0,failure_type="source_files_modified")
                    row["workspace"]=str(workspace.relative_to(out))
                    row["run_key"]=run_key
                    records.append(row)
                    save(out/"raw"/f"{run_key}.json",{
                        "experiment_id":experiment_id,"timestamp":timestamp,"provider":provider,
                        "actual_model_name":result["actual_model_name"],"case":case,"prompt_version":"B",
                        "repetition":repetition,"result":result,"evaluation":row,
                    })
                    save(out/"all_records.json",records)
                    csv_save(out/"evaluation_results.csv",records)
                    trace.log(f"{run_key}: task_success={row['task_success']}; fields={row['content_field_coverage']}; "
                              f"file_op={row['file_operation_success']}; latency={row['latency']:.3f}s; tokens={row['total_tokens']}")
        assert len(records)==12
        after=hashes(DAY1)
        assert before==after,"Day 1 artifacts changed"
        save(out/"day1_preservation.json",{"unchanged":True,"file_count":len(before),"hashes_before":before,"hashes_after":after})
        manifest.update(finished_at=now(),task_runs=len(records),api_request_count=trace.SEQUENCE,state="paused")
        save(out/"manifest.json",manifest)
        save(PACKAGE/"run_index.json",{"experiment_id":experiment_id,"experiment_directory":str(out),
                                      "state":"paused","task_runs":12,"api_request_count":trace.SEQUENCE})
        trace.log("FINISHED: 12 task runs. Paused. No additional API requests.")
    finally:
        adapter.get_client=original_client
        agent_module.chat=original_chat

if __name__=="__main__":
    run()

