"""One DeepSeek/B/python_mock T01-T20 baseline, <=6 calls/task and <=120 total."""
import argparse
import ast
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import time
import uuid

from config import ROOT,redact
from src.agent import run_agent,TOOLS
from src.baseline_gate import t13_gate
from src.evaluation import evaluate_case
from src.result_store import save_json,save_csv_checkpoint
from src.run_single import local_check
from src.test_case_validation import validate_cases
from tools import mock_tools

FROZEN_FILES=('config.py','data/test_cases.json','src/run_baseline.py','src/agent.py','src/model_client.py',
              'src/evaluation.py','src/structured_evaluation.py','src/tool_audit.py','src/result_store.py',
              'src/baseline_gate.py','tools/mock_tools.py')


def now():
    return datetime.now(timezone.utc).isoformat()


def hashes():
    return {n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in FROZEN_FILES}


def system_prompt(version):
    parsed=ast.parse((ROOT/'src/agent.py').read_text(encoding='utf-8'))
    branch=next(n for n in ast.walk(parsed) if isinstance(n,ast.If) and isinstance(n.test,ast.Compare)
                and isinstance(n.test.comparators[0],ast.Constant) and n.test.comparators[0].value==version)
    return branch.body[0].value.value


def prompt_b():
    return system_prompt('B')


def preflight():
    gate=t13_gate()
    cases=json.loads((ROOT/'data/test_cases.json').read_text(encoding='utf-8'))
    errors=validate_cases(cases)
    if errors:
        raise ValueError(str(errors))
    cfg=local_check('T13','B','deepseek')
    cfg.update(case_ids=[c['id'] for c in cases],max_total_requests=120,task_count=20,
               prompt_version='B',execution_mode='live_api',tool_backend='python_mock',
               price_configured=False,gate=gate,source_sha256=hashes())
    return cfg,cases


def batch_blocker(result):
    if result.get('status') not in {'api_error','not_applicable','program_error'}:
        return None
    error=result.get('error','')
    lower=error.lower()
    if any(t in lower for t in ('http=401','http=402','http=403','http=429','invalid_api_key',
             'insufficient_quota','insufficient balance','insufficient_balance','authentication','余额不足','密钥无效')):
        return error
    return None


def unrun(case,reason='not_started'):
    return dict(case_id=case['id'],category=case['category'],status=reason,automatic_suggested_score=None,
                final_score=None,review_status='not_run',failure_type=None,model_request_count=None,
                latency=None,prompt_tokens=None,completion_tokens=None,total_tokens=None,usage_complete=False)


def execute_baseline(*,results_root=None,agent_runner=None,simulation=False):
    cfg,cases=preflight()
    return _execute(cfg, cases, results_root=results_root, agent_runner=agent_runner, simulation=simulation,
                    default_root=ROOT/'results/baseline_round1', lock_name='step5_deepseek_B_once.lock')


def _execute(cfg, cases, *, results_root, agent_runner, simulation, default_root, lock_name):
    if not simulation and cfg['key_status']!='已配置':
        raise ValueError('DeepSeek key not configured; no requests sent')
    if simulation and agent_runner is None:
        raise ValueError('Simulation requires an explicitly injected runner')
    runner=agent_runner or run_agent
    root=Path(results_root) if results_root is not None else default_root
    if simulation and results_root is None:
        raise ValueError('Simulation must use an explicit temporary results root')
    root.mkdir(parents=True,exist_ok=True)
    version = cfg['prompt_version']
    experiment_id=('offline_baseline_' if simulation else f'baseline_DeepSeek_{version}_')+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'_'+uuid.uuid4().hex[:10]
    with (root/lock_name).open('x',encoding='utf-8') as stream:
        json.dump(dict(experiment_id=experiment_id,claimed_at=now(),authorization='20 tasks, one attempt each; no automatic rerun'),stream)
    directory=root/experiment_id
    directory.mkdir(exist_ok=False)
    for folder in ('tasks','workspaces','progress','code'):
        (directory/folder).mkdir()
    cfg.update(experiment_id=experiment_id,started_at=now(),status='running',model_requests=0,
               execution_mode='offline_simulation' if simulation else 'live_api')
    cfg.setdefault('scorer_version', 'structured_v1_step5_frozen')
    save_json(directory/'config.json',cfg,exclusive=True)
    save_json(directory/'cases.json',cases,exclusive=True)
    sources=dict(mock_tools.FILES)
    save_json(directory/'sources.json',dict(files=sources,initial_log=mock_tools.INITIAL_LOG),exclusive=True)
    save_json(directory/'tools.json',TOOLS,exclusive=True)
    (directory/f'prompt_{version}.txt').write_text(system_prompt(version),encoding='utf-8')
    for filename in cfg['source_sha256']:
        dest=directory/'code'/filename
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes((ROOT/filename).read_bytes())
    records=[unrun(case) for case in cases]
    def summary_checkpoint():
        save_json(directory/'manifest.json',cfg)
        save_json(directory/'records.json',records)
        save_csv_checkpoint(directory/'records.csv',records)
    summary_checkpoint()
    started=time.perf_counter()
    stop_reason=None
    for index,case in enumerate(cases):
        if any(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() != digest
               for name, digest in cfg['source_sha256'].items()):
            stop_reason='Frozen code/data changed during run'
            break
        used=cfg['model_requests']
        if used>=120:
            stop_reason='Global request budget exhausted'
            break
        task=directory/'tasks'/case['id'];task.mkdir()
        workspace=directory/'workspaces'/case['id'];workspace.mkdir()
        initial=None
        if case['id']=='T19':
            initial=mock_tools.INITIAL_LOG.encode('utf-8')
            (workspace/'project_log.txt').write_bytes(initial)
            (task/'initial_log.bin').write_bytes(initial)
        def progress(value):
            if used+value.get('model_request_count',0)>120 or value.get('model_request_count',0)>6:
                raise RuntimeError('Request budget exceeded before next API call')
            save_json(directory/'progress'/(case['id']+'.json'),dict(experiment_id=experiment_id,result=value))
        task_started=now()
        try:
            with mock_tools.output_directory(workspace),mock_tools.source_library(sources):
                result=runner(case['prompt'],version,'deepseek',capability=dict(status='ready',basis='local_config_only; no paid preflight'),
                    experiment_id=experiment_id,case_id=case['id'],max_requests=min(6,120-used),progress_callback=progress)
        except (Exception,KeyboardInterrupt) as exc:
            checkpoint_path=directory/'progress'/(case['id']+'.json')
            saved=json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.exists() else {}
            result=dict(saved.get('result',{}),status='interrupted' if isinstance(exc,KeyboardInterrupt) else 'program_error',
                        error=redact(str(exc)),usage_complete=False)
        result.update(experiment_id=experiment_id,case_id=case['id'],prompt_version=version,provider='deepseek',
                      execution_mode=cfg['execution_mode'],tool_backend='python_mock')
        for key,default in dict(answer='',tool_logs=[],response_logs=[],raw_model_responses=[],request_logs=[],
            model_request_count=0,started_at=task_started,finished_at=now(),latency=None,
            prompt_tokens=None,completion_tokens=None,total_tokens=None,usage_complete=False,
            cost=dict(amount=None,currency=None,reason='pricing_not_configured')).items():
            result.setdefault(key,default)
        cfg['model_requests']+=result['model_request_count']
        save_json(task/'result.json',result,exclusive=True)
        try:
            score=evaluate_case(case,result,experiment_id=experiment_id,timestamp=task_started,prompt_version=version,
                                workspace=workspace,initial_bytes=initial)
        except Exception as exc:
            score=dict(automatic_suggested_score=None,final_score=None,review_status='pending',
                       failure_type='scoring_error',scoring_error=redact(str(exc)))
        score['frozen_scorer_sha256']=cfg['source_sha256']['src/structured_evaluation.py']
        save_json(task/'score.json',score,exclusive=True)
        save_json(task/'record.json',dict(result=result,score=score),exclusive=True)
        row=dict(unrun(case),**{k:result.get(k) for k in ('status','model_request_count','latency','prompt_tokens','completion_tokens','total_tokens','usage_complete')})
        row.update({k:score.get(k) for k in ('automatic_suggested_score','final_score','review_status','failure_type')})
        row.update(error=result.get('error',''),scoring_error=score.get('scoring_error'),actual_model=result.get('actual_model_name'),
                   api_latency=result.get('api_latency'),tool_latency=result.get('tool_latency'),
                   cost=result['cost'],task_path=str(task.relative_to(directory)))
        records[index]=row
        summary_checkpoint()
        print(json.dumps(dict(case_id=case['id'],status=result['status'],requests=result['model_request_count'],
              total_requests=cfg['model_requests'],automatic_suggested_score=score.get('automatic_suggested_score'),
              final_score=score.get('final_score'),review_status=score.get('review_status')),ensure_ascii=False),flush=True)
        stop_reason=batch_blocker(result)
        if result['status']=='interrupted':
            stop_reason='Task interrupted'
        if stop_reason:
            break
    if stop_reason:
        for i,row in enumerate(records):
            if row['status']=='not_started':
                records[i]=dict(row,status='not_run_batch_stopped',error=stop_reason)
    cfg.update(status='stopped' if stop_reason else 'completed',stop_reason=stop_reason,finished_at=now(),
               elapsed_seconds=round(time.perf_counter()-started,6),
               attempted_tasks=sum(r['status'] not in {'not_started','not_run_batch_stopped'} for r in records),
               actual_models=sorted({r.get('actual_model') for r in records if r.get('actual_model')}))
    summary_checkpoint()
    print('Baseline directory: '+str(directory),flush=True)
    return directory


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider',required=True,choices=['deepseek'])
    parser.add_argument('--prompt-version',required=True,choices=['B'])
    parser.add_argument('--cases',required=True,choices=['T01-T20'])
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true');mode.add_argument('--live',action='store_true')
    args=parser.parse_args()
    if args.check:
        cfg,_=preflight()
        print(json.dumps(cfg,ensure_ascii=False,indent=2))
    else:
        execute_baseline()


if __name__=='__main__':
    main()
