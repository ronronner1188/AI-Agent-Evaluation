"""One DeepSeek/B T01–T20 batch over true MCP stdio."""
import argparse
import asyncio
from datetime import datetime, timezone
from importlib.metadata import distributions
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
import uuid

from config import ROOT, redact
from mcp_server.security import validate_filename
from mcp_support.common import SANDBOX
from src.baseline_report import collect
from src.mcp_client import MCPClient
from src.result_store import save_csv_checkpoint, save_json
from src.run_baseline import batch_blocker, now, unrun
from src.run_prompt_a import A_ROOT, B_DIRECTORY, digest, read_json
from src.run_single_mcp import SOURCE_FILES, execute_case, preflight as single_preflight
from tools.mock_tools import FILES, INITIAL_LOG

RESULTS_ROOT = ROOT/'results/mcp_baseline_round1'
LOCK = 'step13_DeepSeek_B_mcp_once.lock'
CASE_IDS = tuple(f'T{i:02}' for i in range(1,21))
TOOLS = ('search_files','read_file','write_file','append_file')
PRIOR_REVIEW = A_ROOT/'baseline_DeepSeek_A_20261204T142705_ba1e769d56/b_review_carry_forward.json'
PRIOR_SCORES = B_DIRECTORY/'regrade_step7_v3'
PYTHON_REVIEW = B_DIRECTORY/'manual_review.json'
FILES_TO_FREEZE = (*SOURCE_FILES, 'src/run_mcp_baseline.py','src/baseline_report.py',
                   'src/run_baseline.py','src/run_prompt_a.py','src/prompt_ab_stability_report.py',
                   'src/run_prompt_ab_stability.py','src/mcp_baseline_report.py','mcp_support/common.py')


async def discover(workspace, stderr):
    with stderr.open('w', encoding='utf-8') as log:
        client = MCPClient(workspace, include_mock_sources=True, errlog=log)
        async with client.connect():
            tools = await client.discover()
        raw = [t for e in client.events if e['operation']=='tools/list' for t in e['response']['tools']]
        protocol = next(e['response']['protocolVersion'] for e in client.events if e['operation']=='initialize')
        return tools, raw, protocol, client.events


def preflight():
    cfg, _, system, archived, _ = single_preflight('T13','B','deepseek')
    prior = read_json(B_DIRECTORY/'manifest.json')
    compare = collect(B_DIRECTORY, PRIOR_SCORES, manual_review=PRIOR_REVIEW)
    if (compare['metrics']['resolved_count'], compare['metrics']['success_count']) != (20,20):
        raise ValueError('Python baseline must include the confirmed human decisions')
    regrade = read_json(PRIOR_SCORES/'manifest.json')
    carried = read_json(PRIOR_REVIEW)
    original = read_json(PYTHON_REVIEW)
    if (regrade['revision'] != cfg['scorer_revision'] or
            any(digest(ROOT/name) != sha for name, sha in regrade['source_sha256'].items()) or
            [(d['case_id'],d['score'],d['reason']) for d in carried['decisions']] !=
            [(d['case_id'],d['score'],d['reason']) for d in original['decisions']] or
            carried['original_review_sha256'] != digest(PYTHON_REVIEW)):
        raise ValueError('Python scorer or human decisions differ from the shared baseline')
    cases = read_json(ROOT/'data/test_cases.json')
    sources = dict(files=FILES, initial_log=INITIAL_LOG)
    initial = (B_DIRECTORY/'tasks/T19/initial_log.bin').read_bytes()
    if (tuple(c['id'] for c in cases) != CASE_IDS or
            cases != read_json(B_DIRECTORY/'cases.json') or sources != read_json(B_DIRECTORY/'sources.json') or
            initial != INITIAL_LOG.encode('utf-8') or archived != (B_DIRECTORY/'prompt_B.txt').read_bytes()):
        raise ValueError('Cases, prompt or corpus differs from the Python B baseline')
    direct_tools = read_json(B_DIRECTORY/'tools.json')
    for case in cases:
        ref = read_json(B_DIRECTORY/'tasks'/case['id']/'result.json')
        first = ref['request_logs'][0]
        if (ref['effective_config'] != cfg['effective_config'] or ref['max_requests'] != 6 or
                first['messages'] != [dict(role='system',content=system),dict(role='user',content=case['prompt'])] or
                any(q['tools'] != direct_tools for q in ref['request_logs'])):
            raise ValueError(f"Python baseline input mismatch: {case['id']}")
    SANDBOX.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='step13_discovery_',dir=SANDBOX) as temp:
        folder = Path(temp)
        workspace = folder/'workspace'
        workspace.mkdir()
        discovered, raw, protocol, events = asyncio.run(discover(workspace,folder/'server.stderr.log'))
    if tuple(t['function']['name'] for t in discovered) != TOOLS:
        raise ValueError('Unexpected discovery tool order or missing tools')
    differences = dict(
        python_sender_tools=direct_tools, mcp_sender_tools=discovered, raw_mcp_discovery=raw,
        by_tool={d['function']['name']: dict(python=d['function'], mcp=m['function'],
                                             description_changed=d['function']['description']!=m['function']['description'],
                                             schema_changed=d['function']['parameters']!=m['function']['parameters'])
                 for d,m in zip(direct_tools,discovered)},
        environment=dict(system_prompt_matches=True,user_prompts_match=True,extra_model_messages=[],
                         python='in-process mock sources and per-case outputs',mcp='stdio --mock-sources and per-case outputs'),
        discovery_events=events, protocol_version=protocol)
    cfg.pop('case_id',None)
    cfg.update(max_total_requests=120,task_count=20,case_ids=list(CASE_IDS),artifact_policy='snapshot_after_session_shutdown',
               score_policy='step7 common scorer; ambiguous semantics and uncertain writes await review',
               source_sha256={name:digest(ROOT/name) for name in FILES_TO_FREEZE},
               python_baseline=dict(experiment_id=prior['experiment_id'], original_review_sha256=digest(PYTHON_REVIEW),
                                    applied_review_sha256=digest(PRIOR_REVIEW), regrade_manifest_sha256=digest(PRIOR_SCORES/'manifest.json')),
               python=sys.version, dependency_versions={p.metadata['Name']:p.version for p in distributions()})
    return cfg,cases,sources,system,archived,initial,differences,compare


def capture_artifacts(task, workspace, case, initial, result):
    files, unresolved = {}, []
    for path in workspace.iterdir():
        try:
            candidate = validate_filename(workspace,path.name)
            if not candidate.is_file():
                continue
            folder = task/'artifacts'
            folder.mkdir(exist_ok=True)
            snapshot = folder/path.name
            snapshot.write_bytes(candidate.read_bytes())
            files[path.name] = dict(snapshot=snapshot.relative_to(task).as_posix(),
                                    sha256=digest(snapshot), size_bytes=snapshot.stat().st_size)
        except (OSError,ValueError) as exc:
            unresolved.append(dict(filename=path.name,error=redact(str(exc))))
    uncertain_writes = []
    for log in result.get('tool_logs',[]):
        error = log['result'].get('error_code')
        if log['tool_name'] in ('write_file','append_file') and log.get('mcp_dispatched') and error=='MCP_TRANSPORT_ERROR':
            name = log['arguments']['filename']
            uncertain_writes.append(dict(tool_call_id=log['tool_call_id'], filename=name,
                                         state='completion_unknown', auto_retried=False,
                                         actual_snapshot=files.get(name), error=log['result'].get('error')))
    target = case['artifact_checks'].get('filename')
    prefix = None
    if initial is not None and target in files:
        prefix = (task/files[target]['snapshot']).read_bytes().startswith(initial)
    index = dict(files=files, snapshot_errors=unresolved, expected_filename=target, initial_bytes_preserved=prefix,
                 after_session_exit_verified=result.get('process',{}).get('exit_verified'), uncertain_writes=uncertain_writes)
    save_json(task/'artifact_snapshot.json',index,exclusive=True)
    return index


def protocol_audit(result):
    events = result.get('mcp_events',[])
    calls = {(entry['round'],c['id']): c['function'] for entry in result.get('response_logs',[])
             for choice in (entry.get('raw_response') or {}).get('choices',[])
             for c in choice['message'].get('tool_calls') or []}
    audit=[]
    for log in result.get('tool_logs',[]):
        event = events[log['mcp_event_index']]
        function = calls.get((log['round'],log['tool_call_id']))
        matched = bool(function and event.get('dispatched') and
                       function['name']==log['tool_name']==event['tool_name'] and
                       log['tool_call_id']==event['tool_call_id'] and
                       log['arguments']==event['arguments'] and function['arguments']==log['raw_arguments'])
        audit.append(dict(tool_call_id=log['tool_call_id'],event_index=log['mcp_event_index'], matched=matched,
                          dispatched=bool(event.get('dispatched')), successful=log['success']))
    return dict(structured_model_calls=len(calls), mcp_calls=sum(x['dispatched'] for x in audit),
                matched_calls=sum(x['matched'] for x in audit),
                direct_tool_execution_count=sum(x['successful'] and not x['dispatched'] for x in audit),
                unmapped_dispatched_calls=sum(x['dispatched'] and not x['matched'] for x in audit), calls=audit)


def execute(*, model_chat=None, offline_root=None, client_factory=MCPClient):
    cfg,cases,sources,system,archived,initial,difference,baseline = preflight()
    offline = model_chat is not None
    if offline != (offline_root is not None):
        raise ValueError('Simulation requires an injected model and a temporary result root')
    root = Path(offline_root).resolve() if offline else RESULTS_ROOT
    if offline and not root.is_relative_to(SANDBOX):
        raise ValueError('Offline task workspaces must be temporary MCP sandbox directories')
    if not offline and cfg['key_status']!='已配置':
        raise ValueError('DeepSeek key not configured. No model requests sent.')
    root.mkdir(parents=True,exist_ok=True)
    exp = f"{'offline_mcp' if offline else 'baseline_DeepSeek_B_mcp'}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:10]}"
    save_json(root/LOCK,dict(experiment_id=exp,max_total_requests=120,case_ids=list(CASE_IDS)),exclusive=True)
    out = root/exp
    out.mkdir()
    (out/'prompt_B_archived.txt').write_bytes(archived)
    (out/'prompt_B.txt').write_bytes(system.encode('utf-8'))
    (out/'initial_T19.bin').write_bytes(initial)
    for name, sha in cfg['source_sha256'].items():
        target = out/'code'/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((ROOT/name).read_bytes())
        if digest(target)!=sha:
            raise RuntimeError(f'Snapshot mismatch: {name}')
    for filename, value in [('cases',cases),('sources',sources),('tool_definitions',difference),
                            ('python_baseline_final',baseline)]:
        save_json(out/f'{filename}.json',value,exclusive=True)
    mode = 'offline_scripted_model_real_mcp' if offline else 'live_api_real_mcp'
    cfg.update(experiment_id=exp,status='running',execution_mode=mode,started_at=now(),
               model_requests=0,frozen_sha256={p.relative_to(out).as_posix():digest(p) for p in out.rglob('*') if p.is_file()})
    save_json(out/'config.json',cfg,exclusive=True)
    rows=[unrun(case) for case in cases]
    stop_reason=None

    def checkpoint():
        save_json(out/'manifest.json',cfg)
        save_json(out/'records.json',rows)
        save_csv_checkpoint(out/'records.csv',rows)

    checkpoint()
    print(f'MCP baseline directory: {out}',flush=True)
    start = time.perf_counter()
    for i,case in enumerate(cases):
        if any(digest(ROOT/name)!=sha for name,sha in cfg['source_sha256'].items()):
            stop_reason='Frozen source changed'
            break
        cid=case['id']
        task=out/'tasks'/cid
        task.mkdir(parents=True)
        base = out if offline else SANDBOX/exp
        workspace=base/'workspaces'/cid
        workspace.mkdir(parents=True)
        before = initial if cid=='T19' else None
        if before is not None:
            (workspace/'project_log.txt').write_bytes(before)
            (task/'initial_log.bin').write_bytes(before)
        config=dict(experiment_id=exp,case_id=cid,prompt_version='B',provider='deepseek',
                    execution_mode=mode,tool_backend='mcp_stdio',source_profile='mock_sources',
                    source_sha256=cfg['source_sha256'],mcp_timeout_seconds=cfg['mcp_timeout_seconds'],
                    workspace=str(workspace),started_at=now(),status='running',max_requests=6)

        def request_gate(request):
            if cfg['model_requests']>=120 or request['round']>6:
                raise RuntimeError('Frozen request budget would be exceeded')
            cfg['model_requests']+=1

        try:
            result, score = execute_case(task,workspace,config,case,system,difference['python_sender_tools'],
                model_chat=model_chat,client_factory=client_factory,allowed_tools=TOOLS,initial_bytes=before,
                request_gate=request_gate,frozen_discovery=difference['raw_mcp_discovery'])
            artifacts=capture_artifacts(task,workspace,case,before,result)
            audit=protocol_audit(result)
            save_json(task/'protocol_audit.json',audit,exclusive=True)
            row=dict(rows[i],**{k:result.get(k) for k in ('status','error','model_request_count','latency','api_latency',
                    'mcp_call_latency','mcp_initialize_latency','server_startup_latency','usage_complete','prompt_tokens',
                    'completion_tokens','total_tokens','returned_models','process')})
            row.update({k:score.get(k) for k in ('automatic_suggested_score','final_score','review_status','failure_type',
                                                   'artifact_evidence','standard_answer_field_coverage')})
            row.update(audit,task_path=f'tasks/{cid}',workspace=str(workspace),
                       artifact_snapshot=artifacts,tool_errors=[l['result'].get('error_code') for l in result['tool_logs'] if not l['success']])
            if artifacts['uncertain_writes']:
                row.update(final_score=None,review_status='pending',failure_type='write_completion_unknown')
            elif result['status']!='completed' and not result.get('answer'):
                row.update(final_score=None,review_status='not_gradable')
            blocker=batch_blocker(result)
            if blocker and ('http=429' not in blocker.lower() or
                            re.search(r'quota|balance|authentication|api.key|余额|密钥',blocker,re.IGNORECASE)):
                stop_reason=blocker
            if result['status']=='interrupted':
                stop_reason='Task interrupted'
        except (Exception,KeyboardInterrupt) as exc:
            row=dict(rows[i],status='interrupted' if isinstance(exc,KeyboardInterrupt) else 'program_error',
                     error=redact(str(exc)),review_status='not_gradable',task_path=f'tasks/{cid}',workspace=str(workspace),
                     model_request_count=len(read_json(task/'model_requests.json')) if (task/'model_requests.json').exists() else 0)
            save_json(task/'batch_error.json',row,exclusive=True)
            if isinstance(exc,KeyboardInterrupt):
                stop_reason='Task interrupted'
        rows[i]=row
        checkpoint()
        print(json.dumps(dict(case_id=cid,status=row['status'],requests=row['model_request_count'],
                              used=cfg['model_requests'],suggestion=row['automatic_suggested_score'],
                              review=row['review_status']),ensure_ascii=False),flush=True)
        if stop_reason:
            break
    if stop_reason:
        for row in rows:
            if row['status']=='not_started':
                row.update(status='not_run_batch_stopped',error=stop_reason)
    cfg.update(status='stopped' if stop_reason else 'completed',stop_reason=stop_reason,finished_at=now(),
               elapsed_seconds=round(time.perf_counter()-start,6),
               attempted_tasks=sum(row['status'] not in ('not_started','not_run_batch_stopped') for row in rows),
               actual_models=sorted({m for row in rows for m in (row.get('returned_models') or [])}))
    checkpoint()
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check',action='store_true')
    modes.add_argument('--live',action='store_true')
    if parser.parse_args().check:
        cfg, _, _, _, _, _, difference, _ = preflight()
        print(json.dumps(dict(config=cfg, schema_changes={name: row['schema_changed']
                         for name,row in difference['by_tool'].items()}),ensure_ascii=False))
    else:
        execute()


if __name__=='__main__':
    main()
