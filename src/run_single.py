"""One authorized live T13/B/DeepSeek task. Import and --check never call APIs."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
import uuid

from config import ROOT, MAX_OUTPUT_TOKENS, get_provider_config, redact
from src.agent import run_agent
from src.evaluation import evaluate_case
from src.result_store import save_json, save_task
from tools import mock_tools

OFFICIAL_DOCS = ['https://api-docs.deepseek.com/guides/tool_calls/',
                 'https://api-docs.deepseek.com/api/create-chat-completion/']


def load_case(case_id, prompt_version, provider):
    if (case_id,prompt_version,provider) != ('T13','B','deepseek'):
        raise ValueError('This authorization permits only T13 / Prompt B / DeepSeek')
    cases = json.loads((ROOT/'data/test_cases.json').read_text(encoding='utf-8'))
    selected = [case for case in cases if case['id']==case_id]
    if len(selected)!=1:
        raise ValueError('Expected exactly one T13 definition')
    return selected[0]


def local_check(case_id, prompt_version, provider):
    load_case(case_id,prompt_version,provider)
    cfg = get_provider_config(provider)
    if cfg.base_url.rstrip('/') not in {'https://api.deepseek.com','https://api.deepseek.com/v1'}:
        raise ValueError('Endpoint differs from the verified official DeepSeek endpoint')
    if cfg.model != 'deepseek-flash' or cfg.token_parameter != 'max_tokens' or not cfg.disable_thinking:
        raise ValueError('Configuration differs from the verified non-thinking deepseek-flash tool-call setup')
    if MAX_OUTPUT_TOKENS != 2000:
        raise ValueError('This acceptance requires max_tokens=2000; change local config before any request')
    return dict(key_status='已配置' if cfg.api_key.strip() else '未配置', provider=provider,
                model=cfg.model, base_url=cfg.base_url, max_requests=6, max_tokens=2000,
                sdk_max_retries=0, billable_preflight=False, thinking='disabled',
                temperature=cfg.snapshot()['temperature'], case_id=case_id,prompt_version=prompt_version,
                execution_mode='live_api', tool_backend='python_mock', official_docs=OFFICIAL_DOCS)


def execute_once(case_id, prompt_version, provider, *, results_root=None):
    config = local_check(case_id,prompt_version,provider)
    if config['key_status']!='已配置':
        raise ValueError('DeepSeek API密钥未配置；没有发送请求')
    case = load_case(case_id,prompt_version,provider)
    root = Path(results_root) if results_root is not None else ROOT/'results/single_acceptance'
    root.mkdir(parents=True,exist_ok=True)
    # This lock is never removed automatically, including after failure or interruption.
    lock = root/'step4_T13_B_deepseek_once.lock'
    experiment_id = 'live_T13_B_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'_'+uuid.uuid4().hex[:10]
    with lock.open('x',encoding='utf-8') as stream:
        json.dump(dict(experiment_id=experiment_id,claimed_at=datetime.now(timezone.utc).isoformat(),
                       authorization='one T13 task, at most six model requests; no retry'),stream)
    directory = root/experiment_id
    directory.mkdir(exist_ok=False)
    workspace = directory/'workspace'
    workspace.mkdir()
    config.update(experiment_id=experiment_id, started_at=datetime.now(timezone.utc).isoformat(),
                  user_prompt=case['prompt'], status='running')
    save_json(directory/'config.json',config,exclusive=True)
    save_json(directory/'case_snapshot.json',case,exclusive=True)
    save_json(directory/'source_snapshot.json',mock_tools.FILES,exclusive=True)
    snapshot = directory/'code'
    snapshot.mkdir()
    for filename in ('src/run_single.py','src/agent.py','src/model_client.py','src/evaluation.py',
                     'src/structured_evaluation.py','src/tool_audit.py','config.py','tools/mock_tools.py'):
        save_json(snapshot/(Path(filename).name+'.json'),dict(path=filename,
            sha256=hashlib.sha256((ROOT/filename).read_bytes()).hexdigest(),
            content=(ROOT/filename).read_text(encoding='utf-8')),exclusive=True)
    started = time.perf_counter()
    def checkpoint(value):
        save_json(directory/'progress.json',dict(execution_mode='live_api',tool_backend='python_mock',result=value))
    try:
        with mock_tools.output_directory(workspace):
            result = run_agent(case['prompt'],prompt_version,provider,
                capability={'status':'ready','basis':'local_configuration_only; no billable connection probe'},
                experiment_id=experiment_id,case_id=case_id,max_requests=6,
                allowed_tools={'search_files','read_file'},stop_on_tool_error=True,progress_callback=checkpoint)
    except (Exception, KeyboardInterrupt) as exc:
        progress = json.loads((directory/'progress.json').read_text(encoding='utf-8')) if (directory/'progress.json').exists() else {}
        result = dict(progress.get('result',{}),status='interrupted' if isinstance(exc,KeyboardInterrupt) else 'program_error',
                      error=redact(str(exc)),usage_complete=False)
    result.update(experiment_id=experiment_id,case_id=case_id,prompt_version=prompt_version,
                  execution_mode='live_api',tool_backend='python_mock',provider=provider)
    result.setdefault('answer','')
    result.setdefault('latency',round(time.perf_counter()-started,6))
    result.setdefault('cost',dict(amount=None,currency=None,reason='pricing_not_configured'))
    save_json(directory/'raw_result.json',result,exclusive=True)
    try:
        score = evaluate_case(case,result,experiment_id=experiment_id,timestamp=config['started_at'],
                              prompt_version=prompt_version,workspace=workspace)
    except Exception as exc:
        score = dict(final_score=None,review_status='pending',failure_type='scoring_error',error=redact(str(exc)))
    save_json(directory/'score.json',score,exclusive=True)
    save_task(directory,'deepseek_B_T13',case=case,result=result,scoring=score,
              timestamp=config['started_at'],experiment_id=experiment_id,check_status='local_config_only')
    config.update(status=result['status'],finished_at=datetime.now(timezone.utc).isoformat(),
                  model_request_count=result.get('model_request_count'),actual_model=result.get('actual_model_name'))
    save_json(directory/'config.json',config)
    return directory


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case-id',required=True,choices=['T13'])
    parser.add_argument('--prompt-version',required=True,choices=['B'])
    parser.add_argument('--provider',required=True,choices=['deepseek'])
    parser.add_argument('--tool-backend',choices=['python_mock','mcp_stdio'],default='python_mock')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true')
    mode.add_argument('--live',action='store_true')
    args=parser.parse_args(argv)
    if args.tool_backend == 'mcp_stdio':
        from src.run_single_mcp import execute_once as execute_mcp, preflight
        if args.check:
            config, _, _, _, _ = preflight(args.case_id,args.prompt_version,args.provider)
            print(json.dumps(config,ensure_ascii=False,indent=2))
            return
        path=execute_mcp(args.case_id,args.prompt_version,args.provider)
        print(f'Result directory: {path}')
        return
    if args.check:
        print(json.dumps(local_check(args.case_id,args.prompt_version,args.provider),ensure_ascii=False,indent=2))
    else:
        path=execute_once(args.case_id,args.prompt_version,args.provider)
        print(f'Result directory: {path}')
        result=json.loads((path/'raw_result.json').read_text(encoding='utf-8'))
        score=json.loads((path/'score.json').read_text(encoding='utf-8'))
        print(json.dumps(dict(experiment_id=result['experiment_id'],status=result['status'],
              actual_model=result.get('actual_model_name'),requests=result.get('model_request_count'),
              total_tokens=result.get('total_tokens'),final_score=score.get('final_score'),
              review_status=score.get('review_status')),ensure_ascii=False))


if __name__=='__main__':
    main()
