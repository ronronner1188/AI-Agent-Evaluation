"""One authorized Prompt A run against the frozen, human-reviewed Prompt B baseline."""
import argparse
import hashlib
import json
from pathlib import Path

from config import ROOT, get_provider_config
from src.agent import TOOLS
from src.baseline_report import collect
from src.run_baseline import _execute, preflight, system_prompt
from src.structured_evaluation import SCORING_REVISION
from tools import mock_tools

B_ID = 'baseline_DeepSeek_B_20261204T135352_d1f64ef9b9'
B_DIRECTORY = ROOT / 'results/baseline_round1' / B_ID
A_ROOT = ROOT / 'results/prompt_ab'


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, name):
    if not condition:
        raise ValueError(f'Prompt A differs from the frozen B comparison conditions: {name}')


def check_comparability():
    config, cases = preflight()
    baseline = read_json(B_DIRECTORY / 'manifest.json')
    revision = read_json(B_DIRECTORY / 'regrade_v2/manifest.json')
    review_path = B_DIRECTORY / 'manual_review.json'
    review = read_json(review_path)
    b_report = B_DIRECTORY / 'report_human_reviewed/summary.json'
    b_results = collect(B_DIRECTORY, B_DIRECTORY / 'regrade_v2', manual_review=review_path)
    require(baseline['experiment_id'] == revision['experiment_id'] == review['experiment_id'] == B_ID, 'B identity')
    require(baseline['status'] == 'completed' and baseline['attempted_tasks'] == len(cases) == 20, 'B completion')
    require(b_results['metrics'] == read_json(b_report)['metrics'] and b_results['metrics']['resolved_count'] == 20,
            'B final human-reviewed results')
    require(all(digest(B_DIRECTORY / d['sources']['offline_regrade']) == d['sources']['offline_regrade_sha256']
                for d in review['decisions']), 'B review evidence')
    for name in ('provider', 'model', 'base_url', 'max_requests', 'max_tokens', 'sdk_max_retries', 'billable_preflight',
                 'thinking', 'temperature', 'case_ids', 'max_total_requests', 'tool_backend'):
        require(config[name] == baseline[name], name)
    require((config['max_requests'], config['max_tokens'], config['max_total_requests']) == (6, 2000, 120),
            'request limits')
    require(cases == read_json(B_DIRECTORY / 'cases.json'), 'case definitions and order')
    require(TOOLS == read_json(B_DIRECTORY / 'tools.json'), 'tool definitions')
    require(read_json(B_DIRECTORY / 'sources.json') == dict(files=mock_tools.FILES, initial_log=mock_tools.INITIAL_LOG),
            'source corpus')
    require((B_DIRECTORY / 'tasks/T19/initial_log.bin').read_bytes() == mock_tools.INITIAL_LOG.encode('utf-8'),
            'T19 initial bytes')
    require((B_DIRECTORY / 'prompt_B.txt').read_text(encoding='utf-8') == system_prompt('B'), 'B system prompt')
    require(system_prompt('A') != system_prompt('B'), 'distinct system prompts')
    require(SCORING_REVISION == revision['revision'] == review['base_scores_revision'], 'scoring revision')
    for name in ('config.py', 'src/agent.py', 'src/model_client.py', 'tools/mock_tools.py', 'data/test_cases.json'):
        require(config['source_sha256'][name] == baseline['source_sha256'][name], name)
    for name in ('src/evaluation.py', 'src/structured_evaluation.py', 'src/tool_audit.py'):
        require(config['source_sha256'][name] == revision['source_sha256'][name], name)
    effective = get_provider_config('deepseek').snapshot()
    require(baseline['actual_models'] == [effective['configured_model']], 'returned B model identifier')
    for case in cases:
        b = read_json(B_DIRECTORY / 'tasks' / case['id'] / 'result.json')
        require(b['effective_config'] == effective and b['max_requests'] == 6, f"{case['id']} effective settings")
        require(b['request_logs'][0]['messages'] == [
            {'role': 'system', 'content': system_prompt('B')}, {'role': 'user', 'content': case['prompt']}],
            f"{case['id']} initial B messages")
    config.pop('case_id', None)
    config.update(prompt_version='A', scorer_version=SCORING_REVISION, effective_config=effective,
                  comparison_baseline=B_ID, baseline_report_sha256=digest(b_report),
                  baseline_review_sha256=digest(review_path), baseline_manifest_sha256=digest(B_DIRECTORY/'manifest.json'))
    config['source_sha256']['src/run_prompt_a.py'] = digest(Path(__file__))
    return config, cases


def execute_prompt_a(*, results_root=None, agent_runner=None, simulation=False):
    config, cases = check_comparability()
    return _execute(config, cases, results_root=results_root, agent_runner=agent_runner, simulation=simulation,
                    default_root=A_ROOT, lock_name='step7_deepseek_A_once.lock')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if args.check:
        config, _ = check_comparability()
        print(json.dumps(config, ensure_ascii=False, indent=2))
    else:
        execute_prompt_a()


if __name__ == '__main__':
    main()
