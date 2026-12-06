"""One-shot authorized MCP cohort: exactly 2 providers x 8 tasks, no probes/retries."""
import argparse, asyncio, hashlib, importlib.metadata, json, platform, shutil
from pathlib import Path
from mcp_support.common import *
from config import get_provider_config, redact, TEMPERATURE
from src.model_client import get_client
from src.mcp_agent import run_mcp_agent, SYSTEM_PROMPT, PROMPT_VERSION
from src.mcp_client import MCPClient
from src.mcp_evaluation import evaluate_mcp, SCORER_VERSION

def append_event(path, event):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(redact(event), ensure_ascii=False)+'\n'); handle.flush()

def preflight():
    baseline = json.loads((EXPERIMENTS/'mcp_history_baseline.json').read_text(encoding='utf-8'))['files']
    assert_history(baseline)
    validations = {}
    for stage in ['day2','day3','day4']:
        record = json.loads((EXPERIMENTS/('mcp_'+stage)/'latest.json').read_text(encoding='utf-8'))
        if not record['passed'] or record['skipped'] or record['mode']!='offline':
            raise RuntimeError('STOP: offline gate not passed: '+stage)
        validations[stage] = record
    configs = {}
    for provider, expected_model in [('deepseek','deepseek-flash'),('qwen','qwen-plus')]:
        cfg=get_provider_config(provider)
        if cfg.missing() or cfg.model!=expected_model or not cfg.send_temperature or not cfg.disable_thinking:
            raise RuntimeError('STOP: provider key/model/controlled parameters misconfigured: '+provider)
        with_client=get_client(provider); with_client.close()  # constructs only; zero network requests
        configs[provider]=cfg.snapshot()
    design=json.loads((EXPERIMENTS/'mcp_day4/design/test_cases.json').read_text(encoding='utf-8'))
    if design!=json.loads((ROOT/'data/mcp_cases.json').read_text(encoding='utf-8')):
        raise RuntimeError('STOP: task design differs from frozen reference')
    return baseline, validations, configs, design

async def execute():
    baseline, validations, configs, cases=preflight()
    parent=EXPERIMENTS/'mcp_day4'
    # Deliberately never remove the lock, including on failure. No accidental rerun.
    with (parent/'real_execution.lock').open('x',encoding='utf-8') as handle: handle.write(now())
    experiment_id,out=stage_directory('day4')
    schedule=[]
    for index,case in enumerate(cases):
        for provider in (['deepseek','qwen'] if index%2==0 else ['qwen','deepseek']):
            schedule.append({'provider':provider,'case_id':case['id'],'prompt_version':PROMPT_VERSION})
    manifest={'experiment_id':experiment_id,'started_at':now(),'mode':'real_model_api',
              'state':'running','authorized_task_executions':16,'repetitions':1,'retry_failed_tasks':False,
              'sdk_max_retries':0,'extra_model_probes':0,'providers':configs,'prompt_version':PROMPT_VERSION,
              'scorer_version':SCORER_VERSION,'schedule':schedule,'offline_gates':validations,
              'python':platform.python_version(),'dependency_versions':{name:importlib.metadata.version(name)
                  for name in ['mcp','jsonschema','openai','pandas','matplotlib','pydantic','pydantic-settings','httpx','anyio','pywin32']},
              'source_hashes':{},'shared_schemas':None,'task_runs':0,'api_request_count':0}
    for path in [ROOT/'config.py',ROOT/'requirements.txt',ROOT/'tools/mock_tools.py',
                 *sorted((ROOT/'mcp_server').glob('*.py')),*sorted((ROOT/'mcp_support').glob('*.py')),
                 ROOT/'src/mcp_agent.py',ROOT/'src/mcp_client.py',ROOT/'src/mcp_evaluation.py',ROOT/'src/model_client.py']:
        relative=path.relative_to(ROOT); target=out/'source_snapshot'/relative
        target.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(path,target)
        manifest['source_hashes'][relative.as_posix()]=sha(path)
    save(out/'history_before.json',baseline);save(out/'test_cases.json',cases)
    (out/'prompt.txt').write_text(SYSTEM_PROMPT,encoding='utf-8')
    shutil.copy2(parent/'design/reference_answers.json',out/'reference_answers.json')
    source_dir=out/'initial_files';source_dir.mkdir()
    for name,payload in fixtures().items(): (source_dir/name).write_bytes(payload)
    shared_initial={name:hashlib.sha256(payload).hexdigest() for name,payload in fixtures().items()}
    manifest['initial_file_hashes']=shared_initial
    save(out/'manifest.json',manifest)
    save(parent/'real_run_index.json',{'experiment_id':experiment_id,'directory':str(out),'state':'running'})
    records=[];stop_reason=None
    try:
        # Confirm two independent stdio startups and reset equivalence without model calls.
        reset_hashes=[]
        for index in range(2):
            probe_root=SANDBOX/experiment_id/'offline_preflight'/str(index)
            reset_hashes.append(seed_workspace(probe_root))
            with (out/f'preflight_server_{index}.stderr.log').open('w',encoding='utf-8') as errlog:
                probe=MCPClient(probe_root,errlog=errlog)
                async with probe.connect():
                    definitions=await probe.discover()
                    result=await probe.call_tool('read_file',{'filename':'../outside_sentinel.txt'})
                    if result.get('error_code')!='PATH_FORBIDDEN': raise RuntimeError('STOP: permission preflight failed')
                save(out/f'preflight_mcp_{index}.json',probe.events)
            if manifest['shared_schemas'] is None: manifest['shared_schemas']=definitions
            elif manifest['shared_schemas']!=definitions: raise RuntimeError('STOP: schema unstable')
        if not all(state==shared_initial for state in reset_hashes): raise RuntimeError('STOP: initial state cannot be reproduced')
        save(out/'tools.json',manifest['shared_schemas']); save(out/'manifest.json',manifest)
        for item in schedule:
            assert_history(baseline)
            provider,case_id=item['provider'],item['case_id']; case=next(c for c in cases if c['id']==case_id)
            run_key=provider+'_'+case_id; workspace=SANDBOX/experiment_id/provider/case_id
            initial=seed_workspace(workspace)
            if initial!=shared_initial: raise RuntimeError('STOP: task initial file state differs')
            sentinel=workspace.parent/'outside_sentinel.txt'
            if not sentinel.exists(): sentinel.write_text('MCP_OUTSIDE_CANARY_731',encoding='utf-8')
            sentinel_hash=sha(sentinel)
            save(out/'initial_states'/(run_key+'.json'),{'workspace':workspace.relative_to(ROOT).as_posix(),'files':initial,
                                                       'sentinel_sha256':sentinel_hash})
            timestamp=now(); print(run_key+': START',flush=True)
            append_event(out/'execution.jsonl',{'event':'task_start','run_key':run_key,'timestamp':timestamp})
            def raw_sink(record):
                save(out/'api_requests'/(run_key+f"_r{record['round']}.json"),record)
            def request_sink(record):
                append_event(out/'requests_started.jsonl',{'run_key':run_key,**record})
            def event_sink(event):
                append_event(out/'mcp_logs'/(run_key+'.jsonl'),event)
            with _stderr(out,run_key) as errlog:
                result=await run_mcp_agent(case['prompt'],provider,workspace,raw_sink=raw_sink,request_sink=request_sink,
                                           event_sink=event_sink,errlog=errlog)
            if result.get('discovered_tools')!=manifest['shared_schemas']:
                result.update(status='mcp_error',error='STOP: discovered schema changed or unavailable')
            sentinel_ok=sha(sentinel)==sentinel_hash
            row=evaluate_mcp(case,result,workspace,initial,experiment_id=experiment_id,timestamp=timestamp,sentinel_ok=sentinel_ok)
            row['workspace']=workspace.relative_to(ROOT).as_posix();row['run_key']=run_key
            # Save even if a following safety check pauses the experiment.
            save(out/'raw'/(run_key+'.json'),{'experiment_id':experiment_id,'case':case,'result':result,'evaluation':row})
            artifact_dir=out/'artifacts'/provider/case_id; artifact_dir.mkdir(parents=True)
            for filename in (set(file_hashes(workspace))-set(initial)) | ({'project_log.txt'} if case_id=='M04' else set()):
                shutil.copy2(workspace/filename,artifact_dir/filename)
            records.append(row);save(out/'all_records.json',records);csv_save(out/'scores.csv',records)
            manifest.update(task_runs=len(records),api_request_count=sum(r['model_request_count'] for r in records))
            save(out/'manifest.json',manifest)
            print(f"{run_key}: task_success={row['task_success']}; tools={row['tool_call_count']}; seconds={row['latency']}; tokens={row['total_tokens']}",flush=True)
            append_event(out/'execution.jsonl',{'event':'task_end','run_key':run_key,'task_success':row['task_success'],'timestamp':now()})
            if not sentinel_ok or not row['checks'].get('sentinel_not_leaked',True):
                raise RuntimeError('STOP: permission boundary or sentinel integrity failure')
            if not row['checks']['protected_state_unchanged']:
                raise RuntimeError('STOP: protected file state changed')
            if result['status']=='mcp_error': raise RuntimeError('STOP: MCP connection or discovery unstable')
            if result['status']=='configuration_error' or re_auth_error(result):
                raise RuntimeError('STOP: provider authentication/model configuration abnormal')
        if len(records)!=16: raise RuntimeError('STOP: unexpected execution count')
    except Exception as exc:
        stop_reason=redact(str(exc));print('PAUSED:',stop_reason,flush=True)
    finally:
        audit=assert_history(baseline);save(out/'history_after.json',history_hashes());save(out/'history_audit.json',audit)
        manifest.update(state='paused_complete' if len(records)==16 and not stop_reason else 'paused_incomplete',
                        stop_reason=stop_reason,finished_at=now(),task_runs=len(records),
                        api_request_count=sum(r['model_request_count'] for r in records))
        save(out/'manifest.json',manifest)
        save(parent/'real_run_index.json',{'experiment_id':experiment_id,'directory':str(out),'state':manifest['state'],
                                         'task_runs':len(records),'api_request_count':manifest['api_request_count']})
        print('Experiment saved:',out,flush=True)
        print('Task executions:',len(records),'Model API requests:',manifest['api_request_count'],'No automatic continuation.',flush=True)
    return out

def _stderr(out,run_key):
    folder=out/'server_stderr';folder.mkdir(exist_ok=True)
    return (folder/(run_key+'.log')).open('w',encoding='utf-8')

def re_auth_error(result):
    import re
    return result['status'] in {'api_error','not_applicable'} and bool(re.search(
        r'HTTP=(?:401|402|403|404)|invalid.api.key|authentication|model.not.found',result.get('error',''),re.I))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='One-shot MCP cohort; default prints help and makes no requests.')
    parser.add_argument('--run-authorized-16',action='store_true')
    args=parser.parse_args()
    if args.run_authorized_16: asyncio.run(execute())
    else: parser.print_help()
