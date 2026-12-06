"""One T13/B/DeepSeek acceptance over the real stdio MCP backend."""
import asyncio
from datetime import datetime, timezone
from importlib.metadata import version
import json
import os
from pathlib import Path
import time
import uuid

from config import ROOT, get_provider_config, redact
from mcp_support.common import SANDBOX
from mcp_support.run_step11_acceptance import server_pid
from src.evaluation import evaluate_case
from src.mcp_agent import run_mcp_agent
from src.mcp_client import MCPClient
from src.result_store import save_json
from src.run_prompt_a import digest, read_json
from src.run_single import load_case, local_check
from src.structured_evaluation import SCORING_REVISION
from tools.mock_tools import FILES

DIRECT = ROOT/'results/single_acceptance/live_T13_B_20261204T134008_30b4bf73b2'
PROMPT = ROOT/'results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/prompt_B.txt'
LOCAL_ACCEPTANCE = ROOT/'experiments/mcp_step11/mcp_step11_20261205T094922_ef91d32e5f'
RESULTS_ROOT = ROOT/'results/single_mcp_acceptance'
LOCK = 'step12_T13_B_deepseek_mcp_once.lock'
ALLOWED = ('search_files', 'read_file')
SOURCE_FILES = ('config.py', 'data/test_cases.json', 'docs/test_case_design.md', 'requirements.txt',
                'src/run_single.py', 'src/run_single_mcp.py', 'src/mcp_agent.py', 'src/mcp_client.py',
                'src/model_client.py', 'src/evaluation.py', 'src/structured_evaluation.py', 'src/tool_audit.py',
                'src/result_store.py', 'mcp_support/sdk_session.py', 'mcp_support/run_step11_acceptance.py', 'mcp_server/server.py',
                'mcp_server/security.py', 'mcp_server/tools.py', 'tools/mock_tools.py')


def preflight(case_id, prompt_version, provider):
    config = local_check(case_id, prompt_version, provider)
    case = load_case(case_id, prompt_version, provider)
    background = read_json(DIRECT/'raw_result.json')
    archived_prompt = PROMPT.read_bytes()
    system = archived_prompt.decode('utf-8').replace('\r\n', '\n')
    effective = get_provider_config(provider).snapshot()
    if (case != read_json(DIRECT/'case_snapshot.json') or
            background['request_logs'][0]['messages'] != [
                dict(role='system', content=system), dict(role='user', content=case['prompt'])] or
            effective != background['effective_config'] or effective['max_retries'] != 0):
        raise ValueError('T13, transmitted Prompt B or DeepSeek settings differ from the prior acceptance')
    checks = read_json(LOCAL_ACCEPTANCE/'validation.json')
    actual_reads = {event['arguments']['filename']: event['result']['content']
                    for event in read_json(LOCAL_ACCEPTANCE/'session_events.json')['tools']
                    if event.get('tool_name') == 'read_file' and event.get('success')
                    and event['arguments']['filename'] in FILES}
    if (not all(c['passed'] for c in checks['checks']) or actual_reads != FILES
            or version('mcp') != checks['dependencies']['mcp'] or checks['tool_timeout_seconds'] != 12):
        raise ValueError('Current MCP settings or mock source content differ from step 11')
    config.update(tool_backend='mcp_stdio', source_profile='mock_sources', mcp_timeout_seconds=12,
                  effective_config=effective, scorer_revision=SCORING_REVISION, mcp_sdk=version('mcp'),
                  source_sha256={name: digest(ROOT/name) for name in SOURCE_FILES},
                  archived_prompt_sha256=digest(PROMPT), original_direct_experiment=DIRECT.name,
                  step11_acceptance=checks['acceptance_id'])
    return config, case, system, archived_prompt, background['request_logs'][0]['tools']


def evidence_checks(case, result, responses, score, lifecycle, sources, workspace):
    events = result.get('mcp_events', [])
    logs = result.get('tool_logs', [])
    model_calls = {(r['round'], c['id']): c for r in responses
                   for choice in (r.get('raw_response') or {}).get('choices', [])
                   for c in choice['message'].get('tool_calls') or []}
    dispatched_events = {index for index, event in enumerate(events)
                         if event.get('operation') == 'tools/call' and event.get('dispatched')}
    checked_events, read_evidence = set(), {}
    for log in logs:
        matching = model_calls.get((log['round'], log['tool_call_id']))
        index = log['mcp_event_index']
        if matching is None or index not in dispatched_events:
            continue
        event = events[index]
        if (matching['function']['name'] == log['tool_name'] == event['tool_name'] and
                matching['function']['arguments'] == log['raw_arguments'] and
                event['tool_call_id'] == log['tool_call_id'] and event['arguments'] == log['arguments']):
            checked_events.add(index)
        if (index not in checked_events or log['tool_name'] != 'read_file' or not log['success'] or
                not isinstance(event.get('raw_mcp_response'), dict)):
            continue
        filename = log['arguments']['filename']
        protocol = event['raw_mcp_response']
        if protocol.get('isError') or protocol.get('structuredContent') != log['result']:
            continue
        sent = [r['round'] for r in responses if r['round'] > log['round'] and not r.get('error')
                and any(m['role'] == 'tool' and m['tool_call_id'] == log['tool_call_id'] and
                        json.loads(m['content']) == log['result'] for m in r['request']['messages'])]
        if filename in sources and log['result'].get('content') == sources[filename]:
            read_evidence[filename] = dict(tool_call_id=log['tool_call_id'], mcp_event_index=index,
                                           executed_in_round=log['round'], returned_to_model_in_rounds=sent)
    both = all(read_evidence.get(name, {}).get('returned_to_model_in_rounds')
               for name in case['preconditions']['required_source_reads'])
    no_bypass = bool(logs) and len(logs) == len(model_calls) == len(dispatched_events) == len(checked_events)
    no_files = not any(workspace.iterdir())
    passed = all((bool(model_calls), both, no_bypass, no_files, lifecycle.get('exit_verified') is True,
                  result['status']=='completed', score.get('final_score')==2))
    return dict(passed=passed, structured_model_tool_calls=len(model_calls), mcp_model_call_pairs=len(checked_events),
                reads=read_evidence, both_reads_returned=both, all_calls_via_mcp=no_bypass,
                direct_tool_execution_count=0, non_dispatched_tool_log_count=sum(not log.get('mcp_dispatched') for log in logs),
                workspace_has_no_business_files=no_files, process=lifecycle,
                automatic_final_score=score.get('final_score'), review_status=score.get('review_status'))


def execute_once(case_id, prompt_version, provider, *, model_chat=None, offline_root=None, client_factory=MCPClient):
    config, case, system, archived_prompt, direct_tools = preflight(case_id, prompt_version, provider)
    offline = model_chat is not None
    if offline != (offline_root is not None):
        raise ValueError('Offline run requires an injected model and a temporary root')
    root = Path(offline_root).resolve() if offline else RESULTS_ROOT
    if offline and root.is_relative_to(ROOT/'results'):
        raise ValueError('Offline tests must use temporary paths')
    if not offline and config['key_status'] != '已配置':
        raise ValueError('DeepSeek key not configured. No requests sent.')
    root.mkdir(parents=True, exist_ok=True)
    experiment = f"{'offline' if offline else 'live'}_T13_B_mcp_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:10]}"
    save_json(root/LOCK, dict(experiment_id=experiment, max_requests=6), exclusive=True)
    out = root/experiment
    out.mkdir()
    workspace = out/'workspace' if offline and out.is_relative_to(SANDBOX) else SANDBOX/experiment/'workspace'
    workspace.mkdir(parents=True, exist_ok=False)
    started_at = datetime.now(timezone.utc).isoformat()
    config.update(experiment_id=experiment, started_at=started_at,
                  execution_mode='offline_scripted_model_real_mcp' if offline else 'live_api_real_mcp',
                  status='running', workspace=str(workspace))
    (out/'prompt_B_archived.txt').write_bytes(archived_prompt)
    (out/'prompt_B_sent.txt').write_bytes(system.encode('utf-8'))
    save_json(out/'case_snapshot.json', case, exclusive=True)
    save_json(out/'source_snapshot.json', FILES, exclusive=True)
    for name, expected in config['source_sha256'].items():
        target = out/'code'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT/name).read_bytes())
        if digest(target) != expected:
            raise RuntimeError(f'Changed while copying: {name}')
    config['prompt_sent_sha256'] = digest(out/'prompt_B_sent.txt')
    config['frozen_sha256'] = {p.relative_to(out).as_posix(): digest(p) for p in out.rglob('*') if p.is_file()}
    result, score = execute_case(out, workspace, config, case, system, direct_tools, model_chat=model_chat,
                                 client_factory=client_factory, allowed_tools=ALLOWED)
    verdict = evidence_checks(case, result, result['response_logs'], score, result['process'], FILES, workspace)
    save_json(out/'acceptance.json', verdict, exclusive=True)
    config['acceptance_passed'] = verdict['passed']
    save_json(out/'config.json', config)
    return out


def execute_case(out, workspace, config, case, system, direct_tools, *, model_chat=None,
                 client_factory=MCPClient, allowed_tools=ALLOWED, max_requests=6,
                 initial_bytes=None, request_gate=None, frozen_discovery=None):
    """Execute one task in an already isolated workspace and save all protocol evidence."""
    started_at = config['started_at']
    provider = config['provider']
    prompt_version = config['prompt_version']
    experiment = config['experiment_id']
    case_id = case['id']
    save_json(out/'config.json', config, exclusive=True)
    events, requests, responses = [], [], []
    lifecycle = dict(pid=None, exit_verified=None, server_stopping_event=False)
    stderr = out/'server.stderr.log'
    process_handle = None

    def event_sink(event):
        nonlocal process_handle
        events.append(event)
        save_json(out/'mcp_events.json', events)
        if event['operation'] == 'initialize':
            lifecycle['pid'] = server_pid(stderr)
            if os.name == 'nt':
                import win32api, win32con
                process_handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, lifecycle['pid'])

    def schema_sink(discovered, advertised):
        raw_tools = [tool for e in events if e['operation']=='tools/list' for tool in e['response']['tools']]
        raw_by_name = {tool['name']:tool for tool in raw_tools}
        if (tuple(d['function']['name'] for d in advertised) != allowed_tools or
                (frozen_discovery is not None and raw_tools != frozen_discovery) or any(
                d['function']['parameters'] != raw_by_name[d['function']['name']]['inputSchema']
                or d['function']['description'] != raw_by_name[d['function']['name']]['description']
                for d in discovered)):
            raise ValueError('Invalid MCP tool mapping')
        differing = {}
        for mcp_tool, direct in zip(advertised, direct_tools):
            new, old = mcp_tool['function'], direct['function']
            differing[new['name']] = dict(mcp_parameters=new['parameters'], python_parameters=old['parameters'],
                                          mcp_description=new['description'], python_description=old['description'])
        save_json(out/'tool_definitions.json', dict(
            mcp_tools_list=raw_tools, mapped=discovered, actually_sent=advertised,
            differences_from_prior_python=differing, transformation='inputSchema to parameters without stripping constraints',
            selection=list(allowed_tools),
        ), exclusive=True)

    def request_sink(request):
        if request['round'] != len(requests) + 1 or len(requests) >= max_requests:
            raise ValueError('Request ceiling would be exceeded')
        if not requests and request['request']['messages'] != [
                dict(role='system', content=system), dict(role='user', content=case['prompt'])]:
            raise ValueError('Unexpected initial model messages')
        if request_gate:
            request_gate(request)
        requests.append(request)
        save_json(out/'model_requests.json', requests)

    def raw_sink(response):
        responses.append(response)
        save_json(out/'model_responses.json', responses)

    started = time.perf_counter()
    try:
        with stderr.open('w', encoding='utf-8') as errlog:
            client = client_factory(workspace, errlog=errlog, event_sink=event_sink,
                                    timeout=config['mcp_timeout_seconds'], include_mock_sources=True)
            config['mcp_child_command'] = [client.parameters.command, *client.parameters.args]
            save_json(out/'config.json', config)
            result = asyncio.run(run_mcp_agent(case['prompt'], provider, workspace, model_chat=model_chat, client=client,
                                 system_prompt=system, prompt_version=prompt_version, max_requests=max_requests, allowed_tools=allowed_tools,
                                 request_sink=request_sink, raw_sink=raw_sink, schema_sink=schema_sink))
    except (Exception, KeyboardInterrupt) as exc:
        result = dict(status='interrupted' if isinstance(exc, KeyboardInterrupt) else 'program_error',
                      error=redact(str(exc)), answer='', latency=round(time.perf_counter()-started, 6),
                      usage_complete=False, model_request_count=len(requests), tool_logs=[])
    finally:
        if process_handle is not None:
            import win32event
            try:
                lifecycle['exit_verified'] = win32event.WaitForSingleObject(process_handle, 0) == win32event.WAIT_OBJECT_0
            finally:
                process_handle.Close()
        elif lifecycle['pid'] is not None and os.name != 'nt':
            try:
                os.kill(lifecycle['pid'], 0)
            except ProcessLookupError:
                lifecycle['exit_verified'] = True
            else:
                lifecycle['exit_verified'] = False
        lifecycle['server_stopping_event'] = '"mcp_server_stopping"' in stderr.read_text(encoding='utf-8', errors='replace')
        lifecycle['stdio_context_closed'] = any(e['operation']=='close' for e in events)
    agent_status = result['status']
    actual_models = sorted({response['raw_response']['model'] for response in responses
                            if isinstance(response.get('raw_response'), dict) and response['raw_response'].get('model')})
    result.update(agent_status=agent_status, status='completed' if agent_status=='final_answer' else agent_status,
                  experiment_id=experiment, case_id=case_id, prompt_version=prompt_version, provider=provider,
                  actual_model_name=actual_models[-1] if len(actual_models)==1 else None, returned_models=actual_models,
                  started_at=started_at, tool_backend='mcp_stdio', execution_mode=config['execution_mode'],
                  response_logs=responses, request_logs=requests, mcp_events=events, process=lifecycle,
                  tool_latency=result.get('mcp_call_latency'), cost=dict(amount=None,currency=None,reason='pricing_not_configured'))
    for name, payload in [('mcp_events', events), ('model_requests', requests), ('model_responses', responses)]:
        if not (out/f'{name}.json').exists():
            save_json(out/f'{name}.json', payload, exclusive=True)
    save_json(out/'raw_result.json', result, exclusive=True)
    try:
        score = evaluate_case(case, result, experiment_id=experiment, timestamp=started_at,
                              prompt_version=prompt_version, workspace=workspace, initial_bytes=initial_bytes)
    except Exception as exc:
        score = dict(final_score=None, review_status='pending', failure_type='scoring_error', error=redact(str(exc)))
    save_json(out/'score.json', score, exclusive=True)
    config.update(status=result['status'], actual_model=result['actual_model_name'],
                  model_request_count=len(requests),
                  finished_at=datetime.now(timezone.utc).isoformat())
    save_json(out/'config.json', config)
    return result, score
