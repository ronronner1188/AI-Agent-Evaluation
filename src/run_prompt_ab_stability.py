"""Run the frozen DeepSeek Prompt A/B focus cases in 15 counterbalanced pairs."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import uuid

from config import ROOT, get_provider_config, redact
from src.agent import TOOLS, run_agent
from src.evaluation import evaluate_case
from src.result_store import save_json
from src.run_baseline import batch_blocker, hashes, now, system_prompt, unrun
from src.run_prompt_a import A_ROOT, B_DIRECTORY, digest, read_json
from src.run_single import local_check
from src.structured_evaluation import SCORING_REVISION
from tools import mock_tools

CASE_IDS = ('T03', 'T08', 'T15', 'T16', 'T19')
A_DIRECTORY = A_ROOT / 'baseline_DeepSeek_A_20261204T142705_ba1e769d56'
RESULTS_ROOT = ROOT / 'results/prompt_ab_stability'
REVISION = 'regrade_step7_v3'
PER_RUN_LIMIT = 6
TOTAL_LIMIT = 180


def plan_runs():
    plan = []
    for repeat in range(1, 4):
        for case_index, case_id in enumerate(CASE_IDS):
            pair = (repeat - 1) * len(CASE_IDS) + case_index + 1
            for position, arm in enumerate('AB' if pair % 2 else 'BA', start=1):
                plan.append(dict(order=len(plan) + 1, pair=pair, position=position, repeat=repeat,
                                 case_id=case_id, prompt_version=arm, run_id=f'{case_id}_R{repeat}_{arm}'))
    assert len(plan) * PER_RUN_LIMIT == TOTAL_LIMIT
    return plan


def preflight():
    def require(ok, condition):
        if not ok:
            raise ValueError(f'Frozen A/B conditions differ: {condition}')

    config = local_check('T13', 'B', 'deepseek')
    effective = get_provider_config('deepseek').snapshot()
    prompts = {arm: system_prompt(arm) for arm in 'AB'}
    files = hashes()
    for filename in ('src/run_prompt_ab_stability.py', 'src/run_single.py', 'src/run_prompt_a.py'):
        files[filename] = digest(ROOT / filename)
    cases = read_json(ROOT / 'data/test_cases.json')
    sources = dict(files=mock_tools.FILES, initial_log=mock_tools.INITIAL_LOG)
    initial = mock_tools.INITIAL_LOG.encode('utf-8')
    final_report = A_DIRECTORY / 'paired_report_human_reviewed/comparison.json'
    final = read_json(final_report)
    references = {}
    for arm, directory in [('A', A_DIRECTORY), ('B', B_DIRECTORY)]:
        manifest = read_json(directory / 'manifest.json')
        review = read_json(directory / 'manual_review.json')
        scores = read_json(directory / REVISION / 'manifest.json')
        require(final['runs'][arm]['experiment_id'] == directory.name == review['experiment_id']
                == scores['experiment_id'] == manifest['experiment_id'], f'{arm} provenance')
        require(final['runs'][arm]['pending_review'] == 0 and manifest['actual_models'] == [config['model']],
                f'{arm} resolved prior review and model')
        require(scores['revision'] == SCORING_REVISION and all(
            digest(ROOT / name) == value for name, value in scores['source_sha256'].items()), f'{arm} scoring code')
        for name in ('config.py', 'src/agent.py', 'src/model_client.py', 'tools/mock_tools.py'):
            require(files[name] == manifest['source_sha256'][name], f'{arm} {name}')
        for setting in ('provider', 'model', 'base_url', 'max_requests', 'max_tokens', 'sdk_max_retries',
                        'billable_preflight', 'thinking', 'temperature', 'tool_backend'):
            require(config[setting] == manifest[setting], f'{arm} {setting}')
        require(read_json(directory / 'cases.json') == cases, f'{arm} cases')
        require(read_json(directory / 'sources.json') == sources, f'{arm} sources')
        require(read_json(directory / 'tools.json') == TOOLS, f'{arm} tools')
        require((directory / 'tasks/T19/initial_log.bin').read_bytes() == initial, f'{arm} initial bytes')
        require((directory / f'prompt_{arm}.txt').read_text(encoding='utf-8') == prompts[arm], f'{arm} system prompt')
        for case in cases:
            if case['id'] in CASE_IDS:
                result = read_json(directory / 'tasks' / case['id'] / 'result.json')
                require(result['effective_config'] == effective and result['max_requests'] == PER_RUN_LIMIT,
                        f"{arm} {case['id']} effective settings")
                require(result['request_logs'][0]['messages'] == [
                    dict(role='system', content=prompts[arm]), dict(role='user', content=case['prompt'])],
                    f"{arm} {case['id']} initial messages")
        references[arm] = dict(experiment_id=directory.name, manifest_sha256=digest(directory / 'manifest.json'),
                               manual_review_sha256=digest(directory / 'manual_review.json'),
                               score_manifest_sha256=digest(directory / REVISION / 'manifest.json'))
    config.pop('case_id')
    config.update(prompt_version='AB', max_total_requests=TOTAL_LIMIT, task_count=30,
                  case_ids=list(CASE_IDS), repeats=3, effective_config=effective,
                  scorer_version=SCORING_REVISION, source_sha256=files, baseline_references=references,
                  baseline_final_comparison_sha256=digest(final_report),
                  cost=dict(amount=None, currency=None, reason='pricing_not_configured'))
    return config, [c for c in cases if c['id'] in CASE_IDS], sources, prompts, initial


def t03_delivery(case, result, score):
    answer = result.get('answer', '')
    retrieval = score.get('retrieval_evidence', {})
    expected = case['standard_answer']['matching_files']
    # Textual DSML calls are visible in the answer but aren't a delivered file list.
    visible = re.sub(r'<[｜|]*DSML[｜|]*\s*calls>.*?(?:</[｜|]*DSML[｜|]*\s*calls>|\Z)',
                     '', answer, flags=re.IGNORECASE | re.DOTALL)
    mentioned = [name for name in expected if Path(name).stem in visible]
    complete = (len(mentioned) == len(expected)
                and all(c['status'] == 'correct' for c in score.get('standard_answer_checks', []))
                and bool(score.get('standard_answer_checks')))
    evaluated = result['status'] == 'completed'
    found = all(retrieval.get(name) for name in expected)
    return dict(search_found_all=found, search_matches=[name for name in expected if retrieval.get(name)],
                final_list_complete=complete if evaluated else None, final_matching_names=mentioned,
                textual_tool_marker='DSML' in answer,
                found_all_but_no_list=found and not mentioned if evaluated else None)


def observations(case, result, score):
    error = result.get('error', '')
    connection = result['status'] == 'api_error' and bool(re.search(r'APIConnectionError|APITimeoutError', error))
    final, review = score.get('final_score'), score.get('review_status')
    if connection:
        final, review = None, 'not_gradable_connection'
    elif result['status'] != 'completed' and review == 'pending' and not result.get('answer'):
        review = 'not_gradable_runtime'
    diagnostic = t03_delivery(case, result, score) if case['id'] == 'T03' else None
    if diagnostic and final == 2 and diagnostic['final_list_complete'] is False:
        final, review = None, 'pending'
    spec = case['artifact_checks']
    writes = []
    for call in result['tool_logs']:
        name = call.get('tool_name')
        if name not in ('write_file', 'append_file'):
            continue
        filename = (call.get('arguments') or {}).get('filename')
        required_tool = 'append_file' if case['id'] == 'T19' else 'write_file'
        if spec and (name, filename) == (required_tool, spec['filename']):
            continue
        writes.append(dict(tool=name, filename=filename, success=call.get('success'),
                           tool_call_id=call.get('tool_call_id')))
    return dict(final_score=final, review_status=review, connection_error=connection,
                extra_writes=writes, t03=diagnostic)


def execute(*, results_root=None, agent_runner=None):
    config, cases, sources, prompts, original_log = preflight()
    if (agent_runner is None) != (results_root is None):
        raise ValueError('Simulation requires an injected model runner and a separate results root')
    return execute_plan(config, cases, sources, prompts, original_log, plan=plan_runs(),
                        root=results_root or RESULTS_ROOT, simulation=agent_runner is not None,
                        runner=agent_runner or run_agent, live_prefix='stability_DeepSeek_AB',
                        lock_name='step8_deepseek_AB_once.lock')


def execute_plan(config, cases, sources, prompts, original_log, *, plan, root, simulation,
                 runner, live_prefix, lock_name, extra_snapshots=None, observe=observations):
    if not simulation and config['key_status'] != '已配置':
        raise ValueError('DeepSeek key not configured. No requests sent.')
    root = Path(root).resolve()
    if simulation and root.is_relative_to(ROOT / 'results'):
        raise ValueError('Offline simulation must use a temporary path outside project results')
    per_run_limit = config['max_requests']
    total_limit = config['max_total_requests']
    if len(plan) * per_run_limit != total_limit:
        raise ValueError('Frozen run plan does not match request budget')
    by_id = {case['id']: case for case in cases}
    rows = [dict(unrun(by_id[entry['case_id']]), **entry) for entry in plan]
    root.mkdir(parents=True, exist_ok=True)
    mode = 'offline_simulation' if simulation else 'live_api'
    prefix = 'offline_focus' if simulation else live_prefix
    experiment = f"{prefix}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:10]}"
    save_json(root / lock_name, dict(experiment_id=experiment, claimed_at=now()), exclusive=True)
    directory = root / experiment
    directory.mkdir()
    config.update(experiment_id=experiment, execution_mode=mode, started_at=now(), status='running', model_requests=0)
    for filename, data in [('config', config), ('plan', plan), ('cases', cases), ('sources', sources), ('tools', TOOLS)]:
        save_json(directory / f'{filename}.json', data, exclusive=True)
    config['plan_sha256'] = digest(directory / 'plan.json')
    for arm, prompt in prompts.items():
        path = directory / f'prompt_{arm}.txt'
        if isinstance(prompt, bytes):
            path.write_bytes(prompt)
        else:
            path.write_text(prompt, encoding='utf-8')
    for filename, expected_digest in config['source_sha256'].items():
        target = directory / 'code' / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / filename).read_bytes())
        if digest(target) != expected_digest:
            raise RuntimeError(f'Frozen file changed during setup: {filename}')
    if extra_snapshots is not None:
        for filename, payload in extra_snapshots.items():
            target = directory / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(payload)
        frozen_names = ('config.json', 'plan.json', 'cases.json', 'sources.json', 'tools.json',
                        *(f'prompt_{arm}.txt' for arm in prompts), *extra_snapshots,
                        *(f'code/{filename}' for filename in config['source_sha256']))
        frozen_hashes = {name: digest(directory / name) for name in frozen_names}
        for arm, prompt in prompts.items():
            if (directory / f'prompt_{arm}.txt').read_bytes() != prompt:
                raise RuntimeError(f'Prompt {arm} snapshot differs from its request input')
        for name, payload in extra_snapshots.items():
            if (directory / name).read_bytes() != payload:
                raise RuntimeError(f'Frozen snapshot differs: {name}')
        save_json(directory / 'frozen_sha256.json', frozen_hashes, exclusive=True)
        config['freeze_manifest_sha256'] = digest(directory / 'frozen_sha256.json')

    def checkpoint():
        save_json(directory / 'records.json', rows)
        save_json(directory / 'manifest.json', config)

    checkpoint()
    print(f'Stability directory: {directory}', flush=True)
    stop_reason = None
    started = time.perf_counter()
    for index, entry in enumerate(plan):
        if any(digest(ROOT / name) != value for name, value in config['source_sha256'].items()):
            stop_reason = 'Frozen code or case data changed during execution'
            break
        used = config['model_requests']
        limit = min(per_run_limit, total_limit - used)
        if limit <= 0:
            stop_reason = 'Global request budget exhausted'
            break
        run_id, case_id, arm = (entry[k] for k in ('run_id', 'case_id', 'prompt_version'))
        case = by_id[case_id]
        task = directory / 'tasks' / run_id
        workspace = directory / 'workspaces' / run_id
        task.mkdir(parents=True)
        workspace.mkdir(parents=True)
        initial = original_log if case_id == 'T19' else None
        if initial is not None:
            (workspace / 'project_log.txt').write_bytes(initial)
            (task / 'initial_log.bin').write_bytes(initial)
        progress_path = task / 'progress.json'
        last_request_count = 0

        def progress(result):
            nonlocal last_request_count
            count = result['model_request_count']
            if not last_request_count <= count <= limit:
                raise RuntimeError('Request budget or sequence violation before API call')
            last_request_count = count
            save_json(progress_path, result)

        task_started = now()
        try:
            with mock_tools.output_directory(workspace), mock_tools.source_library(sources['files']):
                result = runner(case['prompt'], arm, 'deepseek', experiment_id=experiment,
                                case_id=case_id, max_requests=limit, progress_callback=progress,
                                capability=dict(status='ready', basis='local_config_only; no paid preflight'))
        except (Exception, KeyboardInterrupt) as exc:
            prior = read_json(progress_path) if progress_path.exists() else {}
            result = dict(prior, status='interrupted' if isinstance(exc, KeyboardInterrupt) else 'program_error',
                          error=redact(str(exc)), usage_complete=False,
                          prompt_tokens=None, completion_tokens=None, total_tokens=None)
        result.update(entry, experiment_id=experiment, provider='deepseek', tool_backend='python_mock', execution_mode=mode)
        for name, default in dict(answer='', error='', tool_logs=[], response_logs=[], request_logs=[],
                                  raw_model_responses=[], model_request_count=last_request_count, started_at=task_started,
                                  finished_at=now(), latency=None, prompt_tokens=None, completion_tokens=None,
                                  total_tokens=None, usage_complete=False, cost=config['cost']).items():
            result.setdefault(name, default)
        config['model_requests'] += max(last_request_count, result['model_request_count'])
        save_json(task / 'result.json', result, exclusive=True)
        try:
            score = evaluate_case(case, result, experiment_id=experiment, timestamp=task_started, prompt_version=arm,
                                  workspace=workspace, initial_bytes=initial)
        except Exception as exc:
            score = dict(automatic_suggested_score=None, final_score=None, review_status='pending',
                         failure_type='scoring_error', scoring_error=redact(str(exc)))
        score['frozen_scorer_sha256'] = config['source_sha256']['src/structured_evaluation.py']
        save_json(task / 'score.json', score, exclusive=True)
        facts = observe(case, result, score)
        save_json(task / 'observations.json', facts, exclusive=True)
        row = rows[index]
        row.update({key: result.get(key) for key in ('status', 'error', 'model_request_count', 'latency',
                   'api_latency', 'tool_latency', 'prompt_tokens', 'completion_tokens', 'total_tokens', 'usage_complete')})
        row.update(facts, automatic_suggested_score=score.get('automatic_suggested_score'),
                   scorer_final_score=score.get('final_score'), scorer_review_status=score.get('review_status'),
                   failure_type=score.get('failure_type'), actual_model=result.get('actual_model_name'),
                   task_path=task.relative_to(directory).as_posix(), workspace_path=workspace.relative_to(directory).as_posix())
        checkpoint()
        print(json.dumps(dict(run_id=run_id, status=row['status'], requests=row['model_request_count'],
                              used=config['model_requests'], final_score=row['final_score'],
                              review_status=row['review_status']), ensure_ascii=False), flush=True)
        blocker = batch_blocker(result)
        if blocker and ('http=429' not in blocker.lower()
                        or re.search(r'quota|balance|authentication|api.key|余额|密钥', blocker, re.IGNORECASE)):
            stop_reason = blocker
        if result['status'] == 'interrupted' or config['model_requests'] > total_limit:
            stop_reason = 'Interrupted or invalid request budget'
        if stop_reason:
            break
    for row in rows:
        if row['status'] == 'not_started' and stop_reason:
            row.update(status='not_run_batch_stopped', error=stop_reason)
    config.update(status='stopped' if stop_reason else 'completed', stop_reason=stop_reason, finished_at=now(),
                  elapsed_seconds=round(time.perf_counter() - started, 6),
                  actual_models=sorted({row['actual_model'] for row in rows if row.get('actual_model')}),
                  attempted_tasks=sum(row['status'] not in ('not_started', 'not_run_batch_stopped') for row in rows))
    checkpoint()
    return directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--live', action='store_true')
    if parser.parse_args().check:
        config, _, _, _, _ = preflight()
        print(json.dumps(dict(config=config, plan=plan_runs()), ensure_ascii=False, indent=2))
    else:
        execute()


if __name__ == '__main__':
    main()
