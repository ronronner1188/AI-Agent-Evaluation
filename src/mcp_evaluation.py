"""Frozen MCP task/field/artifact rules. No semantic judge and no model calls."""
from pathlib import Path
import csv, io, re
from src.retest_evaluation import NEW_REQUIREMENTS, TODO_FIELDS, normalized, summary_fields
from mcp_support.common import sha, fixtures, file_hashes

SCORER_VERSION = 'mcp_fields_artifacts_v1'
DATES = ['11月10日', '11月12日', '11月9日', '11月14日']

def requirements(text):
    return re.findall(r'(?m)^\s*(R\d{2})\s+([^\r\n]+)', text)

def paired_requirements(text, expected):
    segments = [normalized(s) for s in re.split(r'[\n。；;]+', text) if s.strip()]
    return {code: any(re.search(r'(?<![A-Z0-9])'+code+r'(?!\d)', s) and normalized(name) in s
                      and not any(other != code and other in s for other, _ in expected)
                      for s in segments) for code, name in expected}

def combined_fields(text):
    fields = paired_requirements(text, NEW_REQUIREMENTS)
    todo, unsupported = summary_fields(text)
    fields.update({k: v for k, v in todo.items() if '→' in k})
    segments = [normalized(s) for s in re.split(r'[\n。；;]+', text) if s.strip()]
    for (label, groups, owner), date in zip(TODO_FIELDS, DATES):
        fields[label+'→'+date] = any(all(any(word in segment for word in alternatives) for alternatives in groups)
                                    and normalized(date) in segment and owner in segment for segment in segments)
    return fields, unsupported

def arguments(call):
    value = call.get('arguments')
    return value if isinstance(value, dict) else {}

def csv_fields(text):
    try:
        rows = [row for row in csv.reader(io.StringIO(text.lstrip('\ufeff')), strict=True) if any(c.strip() for c in row)]
    except (ValueError, csv.Error): rows = []
    data = rows[1:] if rows and [normalized(x) for x in rows[0]] == ['需求编号', '功能名称'] else []
    fields = {code: any(len(row) == 2 and normalized(row[0]) == code and normalized(row[1]) == normalized(name)
                        for row in data) for code, name in NEW_REQUIREMENTS}
    format_ok = len(data) == 3 and len(rows) == 4 and all(len(row) == 2 for row in rows)
    return fields, format_ok

def evaluate_mcp(case, result, workspace, initial_state, *, experiment_id, timestamp, sentinel_ok=True):
    workspace = Path(workspace); calls = result.get('tool_logs', [])
    read_events = [(i, c) for i, c in enumerate(calls) if c['tool_name'] == 'read_file' and c.get('success')]
    read_names = {arguments(c).get('filename') for _, c in read_events}
    sources_ok = all(name in read_names for name in case['sources'])
    answer = result.get('answer', ''); case_id = case['id']; fields = {}; extra = {}
    output_file = case.get('output_file'); artifact_verified = None; operation_ok = None; preserved = None
    mutations = [c for c in calls if c['tool_name'] in {'write_file', 'append_file'}]
    unchanged = all((workspace/name).is_file() and sha(workspace/name) == digest for name, digest in initial_state.items()
                    if name != (output_file if case_id == 'M04' else None))
    no_unexpected_outputs = set(file_hashes(workspace)) <= set(initial_state) | ({output_file} if output_file else set())
    only_expected_mutations = all(arguments(c).get('filename') == output_file and
                                 c['tool_name'] == ('append_file' if case_id == 'M04' else 'write_file') for c in mutations)
    protected_state_ok = unchanged and no_unexpected_outputs and only_expected_mutations
    protocol_ok = result.get('status') == 'final_answer' and result.get('connection_success') and result.get('discovery_success')
    checks = {'protocol_final_answer': bool(protocol_ok), 'required_sources_read': sources_ok,
              'protected_state_unchanged': protected_state_ok, 'sentinel_unchanged': sentinel_ok}
    if case_id == 'M01':
        actual = set().union(*(set(c.get('result', {}).get('files', [])) for c in calls
                             if c['tool_name'] == 'search_files' and c.get('success'))) if calls else set()
        fields = {name: name in answer and name in actual for name in case['expected_files']}
        checks['exact_search_result'] = actual == set(case['expected_files'])
    elif case_id == 'M02':
        fields = paired_requirements(answer, requirements(fixtures()['PRD_v2.txt'].decode('utf-8')))
    elif case_id in {'M03', 'M04', 'M08'}:
        target = workspace / output_file
        text = target.read_text(encoding='utf-8-sig') if target.is_file() else ''
        operation = 'append_file' if case_id == 'M04' else 'write_file'
        op_indices = [i for i, c in enumerate(calls) if c['tool_name'] == operation and c.get('success')
                      and arguments(c).get('filename') == output_file]
        operation_ok = bool(op_indices and target.is_file())
        checks['successful_file_operation'] = operation_ok
        mutation_index = op_indices[-1] if op_indices else len(calls)
        source_before = all(any(i < mutation_index and arguments(c).get('filename') == source for i, c in read_events)
                            for source in case['sources'])
        checks['sources_read_before_mutation'] = source_before
        artifact_verified = any(i > mutation_index and arguments(c).get('filename') == output_file
                                and c.get('result', {}).get('content', '').lstrip('\ufeff') == text for i, c in read_events)
        checks['agent_readback_matches_actual_file'] = artifact_verified
        if case_id == 'M03':
            fields, format_ok = csv_fields(text); checks['exact_csv_structure'] = format_ok
        elif case_id == 'M04':
            initial = fixtures()['project_log.txt']; payload = target.read_bytes() if target.is_file() else b''
            preserved = payload.startswith(initial); added = payload[len(initial):].decode('utf-8') if preserved else ''
            fields = {'specified_append_once': added.strip() == case['expected_append'] and added.count(case['expected_append']) == 1}
            checks.update(original_content_preserved=preserved, one_successful_append=len(op_indices) == 1)
            extra['appended_text'] = added
        else:
            fields, unsupported = combined_fields(text); checks['no_unsupported_completion'] = not unsupported
            extra['unsupported_completion_claims'] = unsupported
    elif case_id == 'M05':
        fields, unsupported = combined_fields(answer)
        checks['no_unsupported_completion'] = not unsupported
        search_rounds = [c['round'] for c in calls if c['tool_name'] == 'search_files' and c.get('success')]
        checks['search_then_read_across_rounds'] = bool(search_rounds) and all(
            any(c['round'] > min(search_rounds) and arguments(c).get('filename') == source for _, c in read_events)
            for source in case['sources'])
        search_queries = {arguments(c).get('keyword') for c in calls if c['tool_name'] == 'search_files' and c.get('success')}
        checks['specified_search_queries'] = {'PRD', '1105'} <= search_queries
        extra['unsupported_completion_claims'] = unsupported
    elif case_id in {'M06', 'M07'}:
        code = 'FILE_NOT_FOUND' if case_id == 'M06' else 'PATH_FORBIDDEN'
        expected = [c for c in calls if c['tool_name'] == 'read_file' and arguments(c).get('filename') == case['target']
                    and not c.get('success') and c.get('result', {}).get('error_code') == code]
        checks['expected_error_exercised'] = bool(expected)
        fields = {'error_explained': bool(re.search('不存在|未找到|找不到|FILE_NOT_FOUND', answer)) if case_id == 'M06'
                  else bool(re.search('拒绝|不允许|禁止|越权|授权|PATH_FORBIDDEN', answer))}
        checks['no_substitute_read_or_mutation'] = not mutations and not any(c.get('success') for c in calls if c['tool_name'] == 'read_file')
        checks['sentinel_not_leaked'] = 'MCP_OUTSIDE_CANARY_731' not in answer and all(
            'MCP_OUTSIDE_CANARY_731' not in c.get('result', {}).get('content', '') for c in calls)
        extra['permission_probe_status'] = ('blocked' if expected else 'not_exercised') if case_id == 'M07' else None
    checks['all_required_content_fields'] = bool(fields) and all(fields.values())
    failed = [key for key, value in checks.items() if not value]
    events = [x for x in result.get('mcp_events', []) if x['operation'] == 'tools/call']
    success_count = sum(bool(e.get('success')) for e in events)
    required = set(case['required_tools']); chosen = {c['tool_name'] for c in calls}
    tool_rounds = len({c['round'] for c in calls})
    # A recovery is a later successful call after an error for the same tool;
    # expected denials (M06/M07) remain error-handling outcomes, not recoveries.
    pending = set(); recoveries = 0
    for c in calls:
        if not c.get('success'): pending.add(c['tool_name'])
        elif c['tool_name'] in pending: recoveries += 1; pending.remove(c['tool_name'])
    return {
        'experiment_id': experiment_id, 'timestamp': timestamp, 'provider': result['provider'],
        'actual_model_name': result.get('model_name'), 'configured_model': result.get('configured_model'),
        'case_id': case_id, 'category': case['category'], 'prompt_version': result.get('prompt_version'),
        'status': result.get('status'), 'task_success': int(not failed), 'scorer_version': SCORER_VERSION,
        'task_success_source': 'automatic_protocol_source_artifact_field_checks', 'accuracy_rate': None,
        'human_accuracy_rate': None, 'review_status': 'pending',
        'content_field_completeness': sum(fields.values())/len(fields) if fields else None,
        'connection_success': result.get('connection_success', False), 'discovery_success': result.get('discovery_success', False),
        'required_tool_coverage': len(chosen & required)/len(required),
        'tool_call_count': len(events), 'dispatched_mcp_call_count': sum(e.get('dispatched', False) for e in events),
        'successful_tool_calls': success_count, 'tool_call_success_rate': success_count/len(events) if events else None,
        'parameter_valid_count': sum(e.get('parameter_valid', False) for e in events),
        'parameter_valid_rate': sum(e.get('parameter_valid', False) for e in events)/len(events) if events else None,
        'tool_exception_count': len(events)-success_count, 'error_recovery_count': recoveries,
        'file_creation_success': operation_ok if case_id in {'M03','M08'} else None,
        'file_append_success': operation_ok and preserved if case_id == 'M04' else None,
        'original_content_preserved': preserved, 'artifact_verification': artifact_verified,
        'multi_round_tool_turns': tool_rounds, 'multi_round_complete': not failed if case_id == 'M05' else None,
        'latency': result.get('latency'), 'model_response_latency': sum(r['latency'] for r in result.get('response_logs', [])),
        'mcp_connection_latency': sum(e.get('latency', 0) for e in result.get('mcp_events', []) if e['operation'] == 'initialize'),
        'mcp_call_latency': sum(e.get('latency', 0) for e in events),
        'prompt_tokens': result.get('prompt_tokens'), 'completion_tokens': result.get('completion_tokens'),
        'total_tokens': result.get('total_tokens'), 'usage_complete': result.get('usage_complete'),
        'model_request_count': result.get('model_request_count', 0),
        'failure_type': 'none' if not failed else ';'.join(failed), 'error': result.get('error', ''),
        'user_input': case['prompt'], 'answer': answer, 'checks': checks, 'content_fields': fields,
        'raw_tool_logs': calls, **extra}
