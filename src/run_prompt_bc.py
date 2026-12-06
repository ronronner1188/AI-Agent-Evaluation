"""Run the single authorized DeepSeek T03 B/C batch, with an offline setup check."""
import argparse
import ast
from difflib import unified_diff
from hashlib import sha256
from importlib.metadata import distributions, version
import json
from pathlib import Path
import re
import sys
from types import ModuleType

from config import ROOT, get_provider_config
from src.agent import TOOLS
from src.prompt_bc_evidence import observe
from src.run_baseline import hashes
from src.run_prompt_a import B_DIRECTORY, digest, read_json
from src.run_prompt_ab_stability import execute_plan, PER_RUN_LIMIT
from src.structured_evaluation import SCORING_REVISION
from tools import mock_tools

REFERENCE = ROOT / 'results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81'
RESULTS_ROOT = ROOT / 'results/prompt_bc'
PLAN_FILE = 'docs/prompt_bc_experiment_plan.md'
C_FILE = 'docs/prompt_c_delivery_evidence.txt'
DESIGN = 'docs/test_case_design.md'
LOCK = 'step10_deepseek_T03_BC_once.lock'
TOTAL_LIMIT = 36


def plan_runs():
    return [dict(order=2*(pair-1)+position, pair=pair, repeat=pair, position=position,
                 run_id=f'T03_R{pair}_{arm}', case_id='T03', prompt_version=arm)
            for pair, arms in enumerate(('BC', 'CB', 'BC'), 1)
            for position, arm in enumerate(arms, 1)]


def _require(correct, label):
    if not correct:
        raise ValueError(f'T03 B/C offline check failed: {label}')


def replace_candidate(source, candidate):
    """Make a private Agent snapshot whose sole input change is its C prompt literal."""
    text = source.decode('utf-8')
    branch = next(node for node in ast.walk(ast.parse(text))
                  if isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
                  and ast.unparse(node.test) == "prompt_version == 'C'")
    literal = ast.get_source_segment(text, branch.body[0].value)
    _require(text.count(literal) == 1, 'unique C prompt branch')
    return text.replace(literal, repr(candidate), 1).encode('utf-8')


def preflight():
    prior = read_json(REFERENCE / 'manifest.json')
    final_prior = read_json(REFERENCE / 'summary_final.json')
    historical_baseline = read_json(B_DIRECTORY / 'manifest.json')
    provider = get_provider_config('deepseek')
    effective = provider.snapshot()
    _require(effective == prior['effective_config'], 'same DeepSeek settings as the prior experiment')
    _require((effective['provider'], effective['configured_model'], effective['temperature'],
              effective['max_output_tokens'], effective['max_retries'], effective['token_parameter'],
              effective['extra_body'], prior['billable_preflight'], prior['max_requests']) ==
             ('deepseek', 'deepseek-flash', .1, 2000, 0, 'max_tokens',
              {'thinking': {'type': 'disabled'}}, False, PER_RUN_LIMIT), 'fixed sampling and budget')
    _require(prior['actual_models'] == ['deepseek-flash'], 'historical actual model')
    files = hashes()
    for filename in (PLAN_FILE, C_FILE, DESIGN, 'requirements.txt', 'src/run_prompt_bc.py',
                     'src/run_prompt_ab_stability.py', 'src/run_prompt_a.py', 'src/prompt_bc_evidence.py'):
        files[filename] = digest(ROOT / filename)
    _require(prior['scorer_version'] == SCORING_REVISION, 'historical scorer revision')
    for name in ('config.py', 'src/agent.py', 'src/model_client.py', 'src/evaluation.py',
                 'src/structured_evaluation.py', 'src/tool_audit.py', 'tools/mock_tools.py', 'data/test_cases.json'):
        _require(files[name] == prior['source_sha256'][name], name)
    sources = read_json(REFERENCE / 'sources.json')
    tools = read_json(REFERENCE / 'tools.json')
    _require(TOOLS == tools, 'same ordered tool schema')
    _require(sources == dict(files=mock_tools.FILES, initial_log=mock_tools.INITIAL_LOG), 'same source bytes')
    cases = [c for c in read_json(REFERENCE / 'cases.json') if c['id'] == 'T03']
    _require(cases == [c for c in read_json(ROOT / 'data/test_cases.json') if c['id'] == 'T03']
             and len(cases) == 1, 'exactly one frozen T03 definition')

    base = (REFERENCE / 'prompt_B.txt').read_bytes()
    candidate = (ROOT / C_FILE).read_bytes()
    _require(base == (B_DIRECTORY / 'prompt_B.txt').read_bytes(), 'historical B bytes')
    plan_text = (ROOT / PLAN_FILE).read_text(encoding='utf-8')
    additions = plan_text.split('```diff\n', 1)[1].split('\n```', 1)[0].splitlines()
    _require(len(additions) == 4 and all(x.startswith('+') for x in additions)
             and candidate.startswith(base)
             and candidate[len(base):].decode('utf-8').splitlines() == [x[1:] for x in additions],
             'C adds exactly the four planned lines')
    _require(all(sha256(text).hexdigest() in plan_text for text in (base, candidate)), 'prompt fingerprints')
    _require(all(item in plan_text for item in ('B1 → C1', 'C2 → B2', 'B3 → C3')), 'predeclared order')
    for text in (base.decode('utf-8'), candidate.decode('utf-8')):
        _require(all(name not in text and Path(name).stem not in text for name in sources['files'])
                 and not re.search(r'(?:[五六]|[56])\s*(?:个|份|项|条)|T03|PRD_v', text, flags=re.IGNORECASE),
                 'no filenames, scope/match totals or answer markers in system prompt')
    agent_snapshot = (REFERENCE / 'code/src/agent.py').read_bytes()
    _require(sha256(agent_snapshot).hexdigest() == files['src/agent.py'], 'original Agent snapshot')
    # The archived text files use CRLF; the historical Python literal sent LF.
    # Preserve both original files and the exact message text for the two arms.
    wire = {arm: data.decode('utf-8').replace('\r\n', '\n') for arm, data in [('B', base), ('C', candidate)]}
    historical_request = read_json(REFERENCE / 'tasks/T03_R1_B/result.json')['request_logs'][0]
    _require(historical_request['messages'] == [
        dict(role='system', content=wire['B']), dict(role='user', content=cases[0]['prompt']),
    ], 'match previously transmitted B message exactly')
    prior_b = next(x for x in final_prior['groups'] if x['case_id'] == 'T03' and x['prompt_version'] == 'B')
    config = dict(
        key_status='已配置' if provider.api_key.strip() else '未配置', provider='deepseek',
        model=effective['configured_model'], effective_config=effective, sdk_max_retries=0, billable_preflight=False,
        max_requests=PER_RUN_LIMIT, max_total_requests=TOTAL_LIMIT, max_tokens=effective['max_output_tokens'],
        prompt_version='BC', prompt_variants={'B': 'frozen_step8_B', 'C': 'C_delivery_evidence_v1'},
        case_ids=['T03'], task_count=6, repeats=3, tool_backend='python_mock',
        scorer_version=SCORING_REVISION, source_sha256=files,
        historical_B=[dict(experiment_id=historical_baseline['experiment_id'], successes=1, resolved=1),
                      dict(experiment_id=prior['experiment_id'], successes=prior_b['success'], resolved=prior_b['resolved'])],
        cost=dict(amount=None, currency=None, reason='pricing_not_configured'),
    )
    extras = {
        'prompt_B_to_C.diff': ''.join(unified_diff(base.decode('utf-8').splitlines(keepends=True),
                                                   candidate.decode('utf-8').splitlines(keepends=True),
                                                   fromfile='prompt_B.txt', tofile='prompt_C.txt')).encode('utf-8'),
        'code/agent_bc.py': replace_candidate(agent_snapshot, wire['C']),
        'system_messages.json': json.dumps(wire, ensure_ascii=False, indent=2).encode('utf-8'),
        'dependency_versions.json': json.dumps(dict(python=sys.version, sdk_openai=version('openai'),
            installed={p.metadata['Name']: p.version for p in distributions()}), sort_keys=True, indent=2).encode('utf-8'),
    }
    return config, cases, sources, {'B': base, 'C': candidate}, extras


def execute(*, offline_root=None):
    config, cases, sources, prompts, extras = preflight()
    wire = json.loads(extras['system_messages.json'])
    module = ModuleType('agent_bc')
    exec(compile(extras['code/agent_bc.py'], 'code/agent_bc.py', 'exec'), module.__dict__)
    _require(module.TOOLS == TOOLS, 'compiled Agent uses frozen tool schema')

    def runner(user_prompt, arm, provider, *, progress_callback, **kwargs):
        def verified_progress(result):
            request = result['request_logs'][0]
            _require(request['messages'] == [
                dict(role='system', content=wire[arm]),
                dict(role='user', content=cases[0]['prompt']),
            ] and request['tools'] == TOOLS, 'actual initial request and tools')
            progress_callback(result)
        return module.run_agent(user_prompt, arm, provider, progress_callback=verified_progress, **kwargs)

    return execute_plan(config, cases, sources, prompts, None, plan=plan_runs(),
                        root=RESULTS_ROOT if offline_root is None else offline_root,
                        simulation=offline_root is not None, runner=runner, observe=observe,
                        live_prefix='validation_DeepSeek_T03_BC', lock_name=LOCK, extra_snapshots=extras)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--live', action='store_true')
    if parser.parse_args().check:
        config, _, _, prompts, _ = preflight()
        print(json.dumps(dict(config=config, plan=plan_runs(),
                              prompt_sha256={arm: sha256(data).hexdigest() for arm, data in prompts.items()}),
                         ensure_ascii=False, indent=2))
    else:
        execute()


if __name__ == '__main__':
    main()
