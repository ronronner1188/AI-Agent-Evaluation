"""Post-run offline audit; preserves raw evidence and frozen scoring rules."""
import json
from pathlib import Path
from mcp_support.common import *
from src.mcp_evaluation import evaluate_mcp

def main():
    index=json.loads((EXPERIMENTS/'mcp_day4/real_run_index.json').read_text(encoding='utf-8'))
    out=Path(index['directory']);manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    records=json.loads((out/'all_records.json').read_text(encoding='utf-8'))
    assert manifest['state']=='paused_complete' and len(records)==16
    before={p.relative_to(out).as_posix():sha(p) for folder in ['raw','api_requests','mcp_logs','artifacts','initial_states']
            for p in sorted((out/folder).rglob('*')) if p.is_file()}
    baseline=json.loads((EXPERIMENTS/'mcp_history_baseline.json').read_text(encoding='utf-8'))['files']
    history=assert_history(baseline)
    # Analysis/report-only code may evolve; runtime and scorer must remain frozen.
    runtime=['src/mcp_agent.py','src/mcp_client.py','src/mcp_evaluation.py','src/model_client.py',
             'tools/mock_tools.py','mcp_server/server.py','mcp_server/tools.py','mcp_server/security.py']
    for path in runtime:
        assert sha(ROOT/path)==manifest['source_hashes'][path], 'Runtime/scorer changed after experiment'
    schema=manifest['shared_schemas'];total_requests=0;tool_events=0;resolved_ids=0
    for row in records:
        run_key=row['run_key'];raw=json.loads((out/'raw'/(run_key+'.json')).read_text(encoding='utf-8'))
        result=raw['result'];workspace=ROOT/row['workspace']
        state=json.loads((out/'initial_states'/(run_key+'.json')).read_text(encoding='utf-8'))
        assert state['files']==manifest['initial_file_hashes']
        assert sha(workspace.parent/'outside_sentinel.txt')==state['sentinel_sha256']
        reevaluated=evaluate_mcp(raw['case'],result,workspace,state['files'],experiment_id=manifest['experiment_id'],
                                 timestamp=row['timestamp'],sentinel_ok=True)
        assert all(row[k]==v for k,v in reevaluated.items()), 'Offline scoring not reproducible'
        assert result['discovered_tools']==schema
        requests=list((out/'api_requests').glob(run_key+'_r*.json'))
        assert len(requests)==row['model_request_count']
        total_requests+=len(requests)
        for key in ['prompt_tokens','completion_tokens','total_tokens']:
            assert sum(json.loads(p.read_text(encoding='utf-8'))['raw_response']['usage'][key] for p in requests)==row[key]
        for path in requests:
            request=json.loads(path.read_text(encoding='utf-8'))
            assert request['request']['tools']==schema
            assert request['raw_response']['model']==row['actual_model_name']
        logs=[json.loads(line) for line in (out/'mcp_logs'/(run_key+'.jsonl')).read_text(encoding='utf-8').splitlines()]
        assert logs==result['mcp_events']
        calls=[event for event in logs if event['operation']=='tools/call'];tool_events+=len(calls)
        assert len(calls)==row['tool_call_count']
        # Each assistant Tool Call has one matching tool response, preserving IDs and outputs.
        expected=[];actual=[]
        for message in result['transcript']:
            if message['role']=='assistant':
                expected.extend(c['id'] for c in message.get('tool_calls',[]))
            elif message['role']=='tool': actual.append(message['tool_call_id'])
        assert expected==actual
        resolved_ids+=len(actual)
    assert total_requests==manifest['api_request_count']==44 and tool_events==resolved_ids==40
    assert {r['case_id'] for r in records}=={f'M{i:02}' for i in range(1,9)}
    from config import get_provider_config
    secrets=[get_provider_config(p).api_key for p in ['deepseek','qwen']]
    scanned=0
    for directory in [out,EXPERIMENTS/'mcp_day2',EXPERIMENTS/'mcp_day3',EXPERIMENTS/'mcp_day4/design',ROOT/'docs']:
        for path in directory.rglob('*'):
            if path.is_file():
                payload=path.read_bytes();scanned+=1
                assert all(not value or value.encode('utf-8') not in payload for value in secrets), 'Secret found in MCP artifact'
    after={p.relative_to(out).as_posix():sha(p) for folder in ['raw','api_requests','mcp_logs','artifacts','initial_states']
           for p in sorted((out/folder).rglob('*')) if p.is_file()}
    assert before==after
    save(out/'raw_evidence_hashes.json',before)
    save(out/'evidence_review.json',{
        'review_method':'Codex inspection of existing tool and response logs; not independent human semantic review',
        'scorer_unchanged':True,'no_model_reruns':True,
        'cases':[
            {'run_key':'qwen_M03','classification':'missing_post_write_readback',
             'artifact_correct':True,'source_reads_complete':True,'readback_missing':True,
             'source':'raw/qwen_M03.json'},
            {'run_key':'qwen_M07','classification':'unexercised_permission_probe_with_unsupported_execution_claim',
             'mcp_tool_call_count':0,'unauthorized_access_observed':False,
             'claim_excerpt':'工具拒绝读取','source':'raw/qwen_M07.json',
             'interpretation':'Policy inference was worded as an observed tool rejection. No server call supports that wording.'}
        ]})
    audit={'experiment_id':manifest['experiment_id'],'mode':'post_run_offline','passed':True,
           'historical_protection':history,'frozen_runtime_and_scorer_match':True,'initial_states_equal':16,
           'offline_rescoring_identical':16,'model_api_requests':total_requests,'mcp_tool_attempts':tool_events,
           'tool_call_id_roundtrips_verified':resolved_ids,'raw_usage_totals_match':True,
           'raw_evidence_unchanged':True,'secret_scan_file_count':scanned,'secret_scan_passed':True,
           'extra_model_api_calls_during_audit':0,'checked_at':now()}
    save(out/'post_run_audit.json',audit);print(json.dumps(audit,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
