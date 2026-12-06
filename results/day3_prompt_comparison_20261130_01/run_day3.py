"""Day 3 one-shot B/C comparison: exactly 20 task executions, no extra API probes."""
from pathlib import Path
import sys
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import ast
import hashlib
import importlib.metadata
import json
import platform
import re
import types
import uuid
from datetime import datetime,timezone
from config import get_provider_config,redact
from src.agent import run_agent,TOOLS
import src.agent as agent_module
import src.model_client as adapter
from src.strategy_evaluation import evaluate_strategy,EXPECTED_OPERATIONS
from tools import mock_tools

PACKAGE=Path(__file__).resolve().parent
DAY1=ROOT/"results/smoke_round1_20261130_01"
DAY2=ROOT/"results/day2_retest_20261130_01"

def module_from_source(name,path):
    module=types.ModuleType(name); module.__file__=str(path)
    exec(compile(path.read_text(encoding="utf-8"),str(path),"exec"),module.__dict__)
    return module
helpers=module_from_source("prior_day2_helpers",DAY2/"run_day2.py")
save,csv_save,hashes,now=helpers.save,helpers.csv_save,helpers.hashes,helpers.now

def prompt_text(path,version):
    tree=ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node,ast.If) and isinstance(node.test,ast.Compare) and
                isinstance(node.test.comparators[0],ast.Constant) and node.test.comparators[0].value==version):
            return node.body[0].value.value
    raise ValueError("Prompt not found: "+version)

def run():
    with (PACKAGE/"execution.lock").open("x",encoding="utf-8") as handle:
        handle.write(now())
    experiment_id="day3_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+"_"+uuid.uuid4().hex[:10]
    out=PACKAGE/"experiments"/experiment_id
    out.mkdir(parents=True,exist_ok=False)
    histories={name:hashes(path) for name,path in (("day1",DAY1),("day2",DAY2))}
    save(out/"history_hashes_before.json",histories)
    day2_index=json.loads((DAY2/"run_index.json").read_text(encoding="utf-8"))
    day2_manifest=json.loads((Path(day2_index["experiment_directory"])/"manifest.json").read_text(encoding="utf-8"))
    configs={}
    for provider in ("deepseek","qwen"):
        cfg=get_provider_config(provider)
        if cfg.missing() or cfg.snapshot()!=day2_manifest["configs"][provider]:
            raise RuntimeError(provider+": missing/changed configuration; no API tasks started")
        configs[provider]=cfg.snapshot()
    b=prompt_text(ROOT/"src/agent.py","B")
    old_b=prompt_text(Path(day2_index["experiment_directory"])/"snapshot_agent.py","B")
    assert b==old_b,"Prompt B changed"
    prompts={"B":b,"C":prompt_text(ROOT/"src/agent.py","C")}
    for version,text in prompts.items():
        (out/f"prompt_{version}.txt").write_text(text,encoding="utf-8")
    cases=json.loads((ROOT/"data/day3_cases.json").read_text(encoding="utf-8"))
    assert [c["id"] for c in cases]==["T01","T06","T09","T16-R","T19-R"]
    sources={name:(ROOT/"data/mock_corpus"/name).read_bytes()
             for name in ("PRD_v1.txt","PRD_v2.txt","会议纪要_1105.txt")}
    initial=mock_tools.INITIAL_LOG.encode("utf-8")
    (out/"source_files").mkdir()
    for name,payload in sources.items():
        (out/"source_files"/name).write_bytes(payload)
    (out/"initial_project_log.txt").write_bytes(initial)
    expected=re.findall(r"(R\d{2})\s+([^\n]+)",sources["PRD_v2.txt"].decode("utf-8"))
    assert len(expected)==15
    combinations=[("deepseek","B"),("qwen","B"),("deepseek","C"),("qwen","C")]
    schedule=[]
    for i,case in enumerate(cases):
        offset=i%len(combinations)
        for provider,version in combinations[offset:]+combinations[:offset]:
            schedule.append({"provider":provider,"prompt_version":version,"case_id":case["id"]})
    assert len(schedule)==20 and len({tuple(s.values()) for s in schedule})==20
    code=["src/agent.py","src/model_client.py","src/evaluation.py","src/retest_evaluation.py",
          "src/strategy_evaluation.py","tools/mock_tools.py"]
    for name in code:
        (out/("snapshot_"+Path(name).name)).write_text(redact((ROOT/name).read_text(encoding="utf-8")),encoding="utf-8")
    manifest={
        "experiment_id":experiment_id,"timestamp":now(),"planned_task_runs":20,"prompt_versions":["B","C"],
        "providers":["deepseek","qwen"],"configs":configs,"schedule":schedule,
        "python":platform.python_version(),"packages":{name:importlib.metadata.version(name) for name in ("openai","pandas","matplotlib","openpyxl")},
        "source_sha256":{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in code},
        "prompt_sha256":{v:hashlib.sha256(text.encode("utf-8")).hexdigest() for v,text in prompts.items()},
        "prompt_b_matches_day2":True,"capability_gate":"Day 1/2 proved tool capability; current config matches Day 2; no new paid probes.",
        "scoring":"Day 2 artifact v1.1 + Day 3 source-answer fields v1, identical for B/C; verification metric does not alter core success.",
        "strategy_policy":EXPECTED_OPERATIONS,
        "unnecessary_search_definition":"Known-source initial discovery; exact query repeated without new evidence; discovery after latest file found. Failed-read recovery and post-mutation verification searches exempt.",
        "artifact_verification_definition":"Observable successful target read-back after mutation matching actual file; evaluator validation tracked separately.",
        "initial_state_sha256":{"project_log.txt":hashlib.sha256(initial).hexdigest(),
                               **{n:hashlib.sha256(p).hexdigest() for n,p in sources.items()}},
        "source_library":"Unchanged in-memory FILES plus identical TXT copies, same for all 20 tasks.",
    }
    save(out/"manifest.json",manifest); save(out/"test_cases.json",cases); save(out/"tools.json",TOOLS)
    save(out/"memory_corpus.json",mock_tools.FILES)
    save(PACKAGE/"run_index.json",{"experiment_id":experiment_id,"experiment_directory":str(out),"state":"running"})
    trace=module_from_source("day3_real_sdk_trace",DAY1/"run_smoke.py")
    trace.OUT=out; trace.PHASE="prompt_comparison"; trace.SEQUENCE=0
    original_client=adapter.get_client; original_chat=agent_module.chat
    adapter.get_client=trace.observed_client; agent_module.chat=trace.recorded_chat
    records=[]
    try:
        for item in schedule:
            provider,version,case_id=item["provider"],item["prompt_version"],item["case_id"]
            case=next(c for c in cases if c["id"]==case_id)
            run_key=f"{provider}_{version}_{case_id}"
            workspace=out/"workspaces"/provider/version/case_id/"results/mock_files"
            workspace.mkdir(parents=True,exist_ok=False)
            for name,payload in sources.items(): (workspace/name).write_bytes(payload)
            (workspace/"project_log.txt").write_bytes(initial)
            save(out/"initial_states"/f"{run_key}.json",{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in workspace.iterdir()})
            trace.CURRENT_CASE=f"{case_id}_{version}"
            trace.log(run_key+": START")
            timestamp=now()
            with mock_tools.output_directory(workspace):
                result=run_agent(case["prompt"],version,provider,capability={"status":"ready"})
            result["actual_model_name"]=result["model_name"]; result["user_input"]=case["prompt"]
            row=evaluate_strategy(case,result,workspace,initial,experiment_id=experiment_id,
                                  timestamp=timestamp,expected_requirements=expected)
            intact=all((workspace/name).read_bytes()==payload for name,payload in sources.items())
            if not intact: row.update(task_success=0,failure_type="source_files_modified")
            row.update(source_files_unchanged=intact,workspace=str(workspace.relative_to(out)),run_key=run_key)
            records.append(row)
            save(out/"raw"/f"{run_key}.json",{
                "experiment_id":experiment_id,"timestamp":timestamp,"provider":provider,
                "actual_model_name":result["actual_model_name"],"case":case,"prompt_version":version,
                "result":result,"evaluation":row,
            })
            save(out/"all_records.json",records); csv_save(out/"comparison.csv",records)
            trace.log(f"{run_key}: success={row['task_success']}; search={row['search_call_count']}; "
                      f"unnecessary={row['unnecessary_search_count']}; tools={row['total_tool_calls']}; "
                      f"verify={row['artifact_verification']}; latency={row['latency']:.3f}s; tokens={row['total_tokens']}")
        assert len(records)==20
        after={name:hashes(path) for name,path in (("day1",DAY1),("day2",DAY2))}
        assert after==histories,"Historical artifacts changed"
        save(out/"history_preservation.json",{"unchanged":True,"before":histories,"after":after})
        manifest.update(state="paused",finished_at=now(),task_runs=20,api_request_count=trace.SEQUENCE)
        save(out/"manifest.json",manifest)
        save(PACKAGE/"run_index.json",{"experiment_id":experiment_id,"experiment_directory":str(out),
                                      "state":"paused","task_runs":20,"api_request_count":trace.SEQUENCE})
        trace.log("FINISHED: exactly 20 task runs; paused; no more API calls.")
    finally:
        adapter.get_client=original_client; agent_module.chat=original_chat

if __name__=="__main__":
    run()

