"""Build a paired A/B report from saved runs and explicit score revisions."""
import argparse
from html import escape
import json
import os
from pathlib import Path
from urllib.parse import quote

from src.baseline_report import collect
from src.result_store import save_json


def paired_metrics(pairs):
    comparisons = {}
    for name in ('model_request_count', 'prompt_tokens', 'completion_tokens', 'latency'):
        eligible = [
            pair for pair in pairs
            if all(pair[arm]['status'] == 'completed' and pair[arm][name] is not None
                   and ('tokens' not in name or pair[arm]['usage_complete']) for arm in ('A', 'B'))
        ]
        comparison = {
            'case_ids': [pair['case_id'] for pair in eligible],
            'excluded_case_ids': [pair['case_id'] for pair in pairs if pair not in eligible],
        }
        for arm in ('A', 'B'):
            comparison[arm] = sum(pair[arm][name] for pair in eligible) if eligible else None
        comparison['A_minus_B'] = comparison['A'] - comparison['B'] if eligible else None
        comparisons[name] = comparison
    return comparisons


def extra_writes(directory, cases):
    operations = []
    for case in cases:
        path = directory / 'tasks' / case['id'] / 'result.json'
        if not path.is_file():
            continue
        result = json.loads(path.read_text(encoding='utf-8'))
        artifact = case.get('artifact_checks') or {}
        for call in result['tool_logs']:
            name = call['tool_name']
            if name not in {'write_file', 'append_file'}:
                continue
            filename = (call.get('arguments') or {}).get('filename')
            expected_tool = 'append_file' if case['id'] == 'T19' else 'write_file'
            if artifact and (name, filename) == (expected_tool, artifact.get('filename')):
                continue
            operations.append(dict(case_id=case['id'], tool=name, filename=filename,
                                   executed_successfully=call['success'], tool_call_id=call['tool_call_id']))
    return operations


def build(a, b, a_scores, b_scores, *, a_review=None, b_review=None, label='paired_report'):
    a, b = Path(a), Path(b)
    a_data = collect(a, a_scores, manual_review=a_review)
    b_data = collect(b, b_scores, manual_review=b_review)
    cases = json.loads((a / 'cases.json').read_text(encoding='utf-8'))
    b_cases = json.loads((b / 'cases.json').read_text(encoding='utf-8'))
    if cases != b_cases or (a_data['config']['prompt_version'], b_data['config']['prompt_version']) != ('A', 'B'):
        raise ValueError('Expected identical case definitions for saved A and B runs')
    by_id = {
        arm: {row['case_id']: row for row in data['rows']}
        for arm, data in [('A', a_data), ('B', b_data)]
    }
    columns = ('status', 'original_automatic_suggested_score', 'automatic_suggested_score', 'final_score',
               'review_status', 'failure_type', 'error', 'model_request_count', 'prompt_tokens',
               'completion_tokens', 'usage_complete', 'latency', 'human_review', 'technical_disposition')
    pairs = [
        dict(case_id=case['id'], **{
            arm: {key: by_id[arm][case['id']].get(key) for key in columns} for arm in ('A', 'B')
        }) for case in cases
    ]
    paired_scores = [p for p in pairs if all(p[arm]['final_score'] is not None and
                     p[arm]['status'] == 'completed' for arm in ('A', 'B'))]
    summaries = {}
    for arm, data in [('A', a_data), ('B', b_data)]:
        rows = data['rows']
        semantic_pending = [r['case_id'] for r in rows if r['status'] == 'completed' and r['review_status'] == 'pending']
        unresolved = [r['case_id'] for r in rows if r['final_score'] is None and r['case_id'] not in semantic_pending]
        outcomes = dict(
            successful_case_ids=[r['case_id'] for r in rows if r['final_score'] == 2],
            scored_non_success_case_ids=[r['case_id'] for r in rows if r['final_score'] in (0, 1)],
            unscored_connection_error_case_ids=[r['case_id'] for r in rows
                                                if r.get('technical_disposition', {}).get('kind') == 'connection_error'],
        )
        summaries[arm] = dict(data['metrics'], experiment_id=data['config']['experiment_id'],
                              actual_models=data['config'].get('actual_models'), semantic_pending_case_ids=semantic_pending,
                              other_unresolved_case_ids=unresolved, attempt_outcomes=outcomes)
    data = dict(
        runs=summaries, pairs=pairs, paired_metrics=paired_metrics(pairs),
        paired_final_score_case_ids=[p['case_id'] for p in paired_scores],
        paired_success={arm: dict(success_count=sum(p[arm]['final_score'] == 2 for p in paired_scores),
                                  denominator=len(paired_scores)) for arm in ('A', 'B')},
        paired_final_score_excluded=[p['case_id'] for p in pairs if p not in paired_scores],
        paired_final_score_changes=[p['case_id'] for p in paired_scores if p['A']['final_score'] != p['B']['final_score']],
        extra_writes={'A': extra_writes(a, cases), 'B': extra_writes(b, cases)},
        costs={'A': None, 'B': None},
    )
    if not label.isidentifier():
        raise ValueError('Invalid output label')
    destination = a / label
    destination.mkdir(exist_ok=False)
    save_json(destination / 'comparison.json', data, exclusive=True)
    render_html(destination, a, b, data, a_scores, b_scores, a_review=a_review, b_review=b_review)
    return data


def render_html(destination, a, b, data, a_scores, b_scores, *, a_review=None, b_review=None):
    def href(path):
        return quote(Path(os.path.relpath(Path(path).resolve(), destination.resolve())).as_posix())

    def val(value):
        if value is None:
            return '—'
        return escape(f'{value:.3f}' if isinstance(value, float) else str(value))

    def ids(values):
        return '、'.join(values) if values else '无'

    def cells(values):
        return ''.join(f'<td>{val(value)}</td>' for value in values)

    rows = []
    review_notes = []
    review_status = {'reviewed': '人工已确认', 'pending': '待人工复核', 'not_gradable': '连接异常，未定分'}
    run_status = {'completed': '已完成', 'api_error': 'API 异常'}
    for pair in data['pairs']:
        cid = pair['case_id']
        links = []
        for arm, run, scores in [('A', a, a_scores), ('B', b, b_scores)]:
            raw = run / 'tasks' / cid / 'result.json'
            if raw.exists():
                links.extend([f"<a href='{href(raw)}'>{arm} 原始</a>",
                              f"<a href='{href(raw.with_name('score.json'))}'>{arm} 冻结评分</a>",
                              f"<a href='{href(Path(scores) / (cid + '.json'))}'>{arm} 复评</a>"])
            r = pair[arm]
            review = r['human_review'] or r['technical_disposition']
            if review:
                judgment = f"{r['final_score']} 分" if r['human_review'] else '连接异常，未定分'
                review_notes.append(f"<li>{arm} {cid} · {judgment}。{val(review['reason'])}</li>")
        def observations(arm):
            r = pair[arm]
            return [run_status.get(r['status'], r['status']), r['automatic_suggested_score'], r['final_score'],
                    review_status.get(r['review_status'], r['review_status']),
                    r['model_request_count'], r['prompt_tokens'], r['completion_tokens'], r['latency']]
        rows.append(f'<tr>{cells([cid] + observations("A") + observations("B"))}<td>{" · ".join(links)}</td></tr>')
    header = ''.join(f'<th>{field}</th>' for field in ('状态', '自动建议', '最终分', '复核', '请求', '输入 Token', '输出 Token', '秒'))
    groups = []
    for arm, stats in data['runs'].items():
        groups.append(f"<li>{arm}（{val(stats['experiment_id'])}）已确定成功 {stats['success_count']}/{stats['resolved_count']}，"
                      f"完成 {stats['runtime_completed']}/{stats['task_count']}，人工待复核 {len(stats['semantic_pending_case_ids'])} 题"
                      f"（{ids(stats['semantic_pending_case_ids'])}），其他未定分 {ids(stats['other_unresolved_case_ids'])}。"
                      f"人工复核覆盖 {stats['human_reviewed_count']}/{stats['task_count']}"
                      f"（{stats['human_review_coverage']:.0%}）。"
                      f"全轮记录 {val(stats['model_requests'])} 次请求。</li>")
    metrics = []
    names = dict(model_request_count='模型请求数', prompt_tokens='输入 Token', completion_tokens='输出 Token', latency='任务耗时（秒）')
    for key, values in data['paired_metrics'].items():
        metrics.append(f"<tr>{cells([names[key], len(values['case_ids']), values['A'], values['B'], values['A_minus_B'], ids(values['excluded_case_ids'])])}</tr>")
    writes = []
    for arm, operations in data['extra_writes'].items():
        for operation in operations:
            writes.append(f"<li>{arm} {val(operation['case_id'])} · {val(operation['tool'])} · "
                          f"{val(operation['filename'])} · {'成功' if operation['executed_successfully'] else '失败'}</li>")
    pending = any(s['semantic_pending_case_ids'] for s in data['runs'].values())
    review_link = destination.parent / 'manual_review_cards'
    review_items = ''.join(
        f"<li><a href='{href(card)}'>{escape(card.stem)} 复核卡</a></li>"
        for card in sorted(review_link.glob('T*.md'))
    )
    for arm, review_file in [('A', a_review), ('B', b_review)]:
        if review_file:
            review_items += f"<li><a href='{href(review_file)}'>{arm} 人工复核记录</a></li>"
    paired_success = '，'.join(f"{arm} {v['success_count']}/{v['denominator']}"
                              for arm, v in data['paired_success'].items())
    score_changes = '、'.join(f"{p['case_id']}（A {p['A']['final_score']} 分，B {p['B']['final_score']} 分）"
                             for p in data['pairs'] if p['case_id'] in data['paired_final_score_changes'])
    a_stats = data['runs']['A']
    a_outcomes = a_stats['attempt_outcomes']
    connection_errors = a_outcomes['unscored_connection_error_case_ids']
    attempt_note = (f"<p>全部尝试口径。A 轮尝试 {a_stats['attempted_tasks']} 题，"
                    f"成功 {a_stats['success_count']} 题，已定分未成功 {len(a_outcomes['scored_non_success_case_ids'])} 题"
                    f"（{ids(a_outcomes['scored_non_success_case_ids'])}），"
                    f"连接异常且未定分 {len(connection_errors)} 题（{ids(connection_errors)}）。</p>") if connection_errors else ''
    document = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>DeepSeek Prompt A/B 逐题对照</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1430px;margin:30px auto;padding:0 24px;color:#213343}}
table{{border-collapse:collapse;width:100%;white-space:nowrap;font-size:13px}}th,td{{padding:8px;border-bottom:1px solid #dce3e7;text-align:left}}th{{background:#edf2f5}}.scroll{{overflow:auto}}a{{color:#245890}}</style>
<h1>DeepSeek Prompt A/B 逐题对照{'（待复核）' if pending else ''}</h1>
<ul>{''.join(groups)}</ul><ul>{review_items}</ul>
<p>按 Case ID 配对。成功定义为最终 2 分。双方已完成并定分的配对数为 {len(data['paired_final_score_case_ids'])}，
排除 {ids(data['paired_final_score_excluded'])}。配对成功数为 {paired_success}。分数有变化的题目为 {score_changes or '无'}。</p>
{attempt_note}
<p>两轮成本字段均为空。每题每轮仅运行一次。<a href="comparison.json">机器可读汇总</a></p>
<h2>请求、用量与耗时</h2>
<p>仅统计双方均完成且该指标有记录的题目。Token 指标另要求两边用量均完整。语义待复核的已完成题仍可计入运行指标。</p>
<table><tr><th>指标</th><th>配对数</th><th>A</th><th>B</th><th>A−B</th><th>排除题目</th></tr>{''.join(metrics)}</table>
<h2>逐题状态、评分及用量</h2><div class="scroll"><table>
<thead><tr><th rowspan="2">Case ID</th><th colspan="8">Prompt A</th><th colspan="8">Prompt B</th><th rowspan="2">证据</th></tr>
<tr>{header}{header}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
{'<h2>人工判定与连接异常处置</h2><ul>' + ''.join(review_notes) + '</ul>' if review_notes else ''}
<h2>未要求的文件写入</h2><p>按冻结规则作为产品观察记录，记录本身不扣分。</p>
<ul>{''.join(writes) or '<li>未发现额外写入。</li>'}</ul></html>"""
    (destination / 'report.html').write_text(document, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('a', 'b', 'a-scores', 'b-scores', 'a-review', 'b-review'):
        parser.add_argument('--' + flag, type=Path, required=not flag.endswith('review'))
    parser.add_argument('--label', default='paired_report')
    options = parser.parse_args()
    build(options.a, options.b, options.a_scores, options.b_scores, a_review=options.a_review,
          b_review=options.b_review, label=options.label)
    print(options.a / options.label / 'report.html')


if __name__ == '__main__':
    main()
