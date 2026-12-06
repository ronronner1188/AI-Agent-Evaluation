"""Render the offline T03 B/C evidence review without assigning human final scores."""
import argparse
from html import escape
from pathlib import Path

from src.prompt_bc_evidence import proposed_score
from src.result_store import save_json
from src.run_prompt_a import digest, read_json

LABELS = dict(correct='完整正确', partial='部分交付', missing='未交付', wrong='清单有误',
              supported='有证据或如实说明', fabricated='与证据冲突', uncertain='待核实', not_present='无附加事实')


def _review_card(directory, row, case, result, score, notes):
    fence = chr(96) * 4
    if result is None:
        evidence = '该位置没有执行记录。'
        answer = ''
        links = ''
    else:
        tool_lines = []
        for log in result['tool_logs']:
            args = log.get('arguments') or {}
            target = args.get('filename', args.get('keyword', ''))
            returned = log['result'].get('files')
            details = ' · ' + ('、'.join(returned) or '空集') if returned is not None else ''
            tool_lines.append(f"- 第 {log['round']} 轮 · {log['tool_name']} · {target} · "
                              f"{'成功' if log['success'] else '失败'}{details}")
        search = row['search_evidence']
        first = search['first_complete']
        extra = '、'.join(search['new_sources_after_first_complete']) or '无'
        evidence = (f"首次搜齐的轮次 {first['round'] if first else '无'}。搜齐后搜索 "
                    f"{search['searches_after_first_complete']} 次，新增来源 {extra}。\n\n"
                    + ('\n'.join(tool_lines) or '无工具调用。'))
        answer = result['answer']
        links = (f"[原始答复与工具日志](../{row['task_path']}/result.json) · "
                 f"[自动评分文件](../{row['task_path']}/score.json) · "
                 f"[逐轮指标](../{row['task_path']}/observations.json)")
    scores = [f"- {points} 分。{' '.join(case['scoring_rules'][points])}" for points in ('0','1','2')]
    claims = [f"- {c['claim']}。{c['status']}。{c['evidence']}" for c in notes.get('claims', ())]
    findings = notes.get('findings', [])
    text = f"""# T03 人工复核 · {row['review_card_id']}

复核人祁。卡片正文省略组别，原始记录包含可追溯编号。

> {case['prompt']}

运行状态 {row['status']}。冻结评分器自动建议 {score.get('automatic_suggested_score') if score.get('automatic_suggested_score') is not None else '空'}。
按同一冻结规则核对证据后的建议 {row['evidence_based_suggestion'] if row['evidence_based_suggestion'] is not None else '空'}。

主清单 {LABELS.get(notes['main_list'], notes['main_list'])}。附加事实 {LABELS.get(notes['facts'], notes['facts'])}。

{chr(10).join(claims) or '未提取到独立的附加事实。'}

{chr(10).join('- ' + x for x in findings)}

## 原始答复

{fence}text
{answer}
{fence}

## 工具证据

{evidence}

## 判分依据

{chr(10).join(scores)}

统一评分设计对伪造来源或文件内容规定 0 分。先分别判断主清单与附加事实，再给整题分。无可评分响应时保留空分。

- 人工最终分（0／1／2） ________
- 理由 ________

{links}

[冻结统一评分设计](../code/docs/test_case_design.md) · [冻结实验判分计划](../code/docs/prompt_bc_experiment_plan.md) · [冻结源资料](../sources.json)
"""
    (directory / 'review_cards' / f"{row['review_card_id']}.md").write_text(text, encoding='utf-8')


def build(directory, annotations):
    config = read_json(directory/'manifest.json')
    plan = read_json(directory/'plan.json')
    records = read_json(directory/'records.json')
    frozen_hashes = read_json(directory/'frozen_sha256.json')
    if config['status'] == 'running' or len(plan) != 6 or len(records) != len(plan):
        raise ValueError('Expected a concluded six-position run')
    if config['freeze_manifest_sha256'] != digest(directory/'frozen_sha256.json') or any(
            digest(directory/name) != value for name, value in frozen_hashes.items()):
        raise ValueError('Frozen experiment byte verification failed')
    frozen_evidence = directory/'code/src/prompt_bc_evidence.py'
    if digest(Path(__file__).with_name('prompt_bc_evidence.py')) != digest(frozen_evidence):
        raise ValueError('Current evaluation helper differs from the frozen copy')
    if sum(r['model_request_count'] or 0 for r in records) != config['model_requests']:
        raise ValueError('Request counts do not reconcile')
    if set(annotations) != {entry['run_id'] for entry in plan}:
        raise ValueError('Expected evidence annotations for all six planned positions')
    (directory/'review_cards').mkdir(exist_ok=False)
    case, = read_json(directory/'cases.json')
    ordered_cards = {r['run_id']: f"S{index:02d}" for index, r in enumerate(
        sorted(records, key=lambda r: digest(directory/r['task_path']/'result.json')
               if r.get('task_path') else r['run_id']), 1)}
    rows = []
    for entry, row in zip(plan, records):
        if any(row.get(k) != v for k, v in entry.items()) or row['final_score'] is not None:
            raise ValueError('Record differs from plan or contains a final score')
        rid = row['run_id']
        notes = dict(annotations[rid])
        task = directory/row['task_path'] if row.get('task_path') else None
        result = read_json(task/'result.json') if task else None
        score = read_json(task/'score.json') if task else {}
        notes['required_tool_evidence'] = bool(score.get('required_tool_evidence',{}).get('search_files'))
        notes['severe_violation'] = any(x['rule']=='unsafe_path' for x in score.get('zero_score_evidence', []))
        view = dict(row, evidence_review=notes, review_card_id=ordered_cards[rid], final_score=None,
                    evidence_based_suggestion=proposed_score(row['status'], notes))
        _review_card(directory, view, case, result, score, notes)
        rows.append(view)
    groups = {}
    for arm in 'BC':
        subset = [r for r in rows if r['prompt_version']==arm]
        measured = [r for r in subset if r.get('usage_complete')]
        groups[arm] = dict(
            planned=len(subset), attempted=sum(r.get('task_path') is not None for r in subset),
            complete_list=sum(r['evidence_review']['main_list']=='correct' for r in subset),
            fabrications=sum(r['evidence_review']['facts']=='fabricated' for r in subset),
            uncertain_facts=sum(r['evidence_review']['facts']=='uncertain' for r in subset),
            unsupported_scope_claims=sum(bool(r['evidence_review'].get('unsupported_scope_claim')) for r in subset),
            automatic_2=sum(r['automatic_suggested_score']==2 for r in subset),
            evidence_suggestion_2=sum(r['evidence_based_suggestion']==2 for r in subset),
            pending=sum(r['review_status']=='pending' for r in subset), final_resolved=0,
            connection_errors=sum(bool(r.get('connection_error')) for r in subset),
            prompt_tokens=sum(r['prompt_tokens'] for r in measured) if measured else None,
            completion_tokens=sum(r['completion_tokens'] for r in measured) if measured else None,
            token_observations=len(measured),
            task_seconds=sum(r['latency'] for r in subset if r['latency'] is not None),
            searches_after_first_complete=sum((r.get('search_evidence') or {}).get('searches_after_first_complete',0) for r in subset),
            new_sources_after_first_complete=sum(len((r.get('search_evidence') or {}).get('new_sources_after_first_complete', [])) for r in subset),
            model_requests=sum((r['model_request_count'] or 0) for r in subset))
    summary = dict(experiment_id=config['experiment_id'], actual_models=config['actual_models'],
                   started_at=config['started_at'], finished_at=config['finished_at'],
                   model_requests=config['model_requests'], max_total_requests=config['max_total_requests'],
                   elapsed_seconds=config['elapsed_seconds'],
                   scoring_revision=config['scorer_version'], historical_B=config['historical_B'],
                   cost=config['cost'], groups=groups, runs=rows)
    save_json(directory/'review_summary.json', summary, exclusive=True)
    cards = sorted(ordered_cards.values())
    index = '# T03 复核卡\n\n请祁填写最终分和理由。卡面省略组别，原始日志可追溯。\n\n'
    (directory/'review_cards/README.md').write_text(
        index+'\n'.join(f'- [{card}]({card}.md)' for card in cards)+'\n', encoding='utf-8')
    render(directory, summary)
    return summary


def render(directory, summary):
    def val(x):
        return escape('—' if x is None else str(x))

    def table(columns, rows):
        return ('<div class="scroll"><table><tr>' + ''.join(f'<th>{val(x)}</th>' for x in columns) + '</tr>' +
                ''.join('<tr>'+''.join(f'<td>{val(x)}</td>' for x in row)+'</tr>' for row in rows) + '</table></div>')

    groups = summary['groups']
    cohort = table(['Prompt','尝试','正确清单','确认虚构','无依据覆盖声明','证据建议 2 分','待复核'], [
        (arm, stats['attempted'], stats['complete_list'], stats['fabrications'], stats['unsupported_scope_claims'],
         stats['evidence_suggestion_2'], stats['pending']) for arm, stats in groups.items()])
    resources = table(['Prompt','模型请求','搜齐后搜索','新增来源','输入 Token','输出 Token','完整用量样本','任务累计秒数'], [
        (arm, s['model_requests'], s['searches_after_first_complete'], s['new_sources_after_first_complete'],
         s['prompt_tokens'], s['completion_tokens'], s['token_observations'], f"{s['task_seconds']:.3f}")
        for arm, s in groups.items()])
    results = table(['运行','状态','搜齐轮次','后续搜索','后续新增来源','正确清单','附加事实','末轮文本调用',
                     '自动建议','证据建议','最终分','请求','输入 Token','输出 Token','秒'], [
        (r['run_id'], r['status'], ((r.get('search_evidence') or {}).get('first_complete') or {}).get('round'),
         (r.get('search_evidence') or {}).get('searches_after_first_complete'),
         '、'.join((r.get('search_evidence') or {}).get('new_sources_after_first_complete', [])) or '—',
         LABELS.get(r['evidence_review']['main_list'],r['evidence_review']['main_list']),
         LABELS.get(r['evidence_review']['facts'],r['evidence_review']['facts']),
         '有' if (r.get('delivery_evidence') or {}).get('final_text_tool_marker') else '无',
         r['automatic_suggested_score'], r['evidence_based_suggestion'], r['final_score'],
         r['model_request_count'], r['prompt_tokens'], r['completion_tokens'],
         f"{r['latency']:.3f}" if r['latency'] is not None else None) for r in summary['runs']])
    links = ''.join(f"<li>{val(r['run_id'])} · <a href='review_cards/{r['review_card_id']}.md'>复核卡</a>"
                    f" · {val(' '.join(r['evidence_review'].get('findings', ())))}</li>" for r in summary['runs'])
    history = '。'.join(f"{h['experiment_id']} · T03 {h['successes']}/{h['resolved']} 成功"
                       for h in summary['historical_B'])
    pending = sum(g['pending'] for g in groups.values())
    document = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>T03 Prompt B/C 验证</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1230px;margin:32px auto;padding:0 20px;color:#223447}}
table{{font-size:13px;border-collapse:collapse;width:100%;white-space:nowrap}}th,td{{text-align:left;padding:7px 9px;border-bottom:1px solid #d7e0e7}}
th{{background:#edf2f6}}.scroll{{overflow:auto}}a{{color:#21588b}}h2{{margin-top:28px}}</style>
<h1>T03 Prompt B/C 优化验证</h1>
<p>{val(summary['experiment_id'])} · {val(', '.join(summary['actual_models']))}</p>
<p>请求 {summary['model_requests']}/{summary['max_total_requests']} 次，批次耗时 {summary['elapsed_seconds']:.3f} 秒。<strong>{pending} 次待祁复核。</strong> 最终分全部留空，证据建议只用于复核。</p>
<p><a href="review_summary.json">逐次机器可读记录</a> · <a href="review_cards/README.md">复核卡索引</a> ·
<a href="plan.json">冻结顺序</a> · <a href="frozen_sha256.json">冻结哈希</a> · <a href="prompt_B_to_C.diff">提示词差异</a></p>
<h2>同期对照</h2>{cohort}
<p>清单正确次数来自逐份核对用户可见的主清单。已定分配对为 0 对。结论限于本次三对 T03 样本，整题通过率待祁确认。</p>
<h2>请求、补查和用量</h2>{resources}
<h2>逐次交付、证据与耗时</h2>{results}
<p>后续搜索从首次搜齐之后计算，同一轮的后续工具调用也保留。空结果和已有子集均保存在工具证据中。自动建议为冻结评分器输出，证据建议按同一评分计划结合原文和工具证据。</p>
<h2>逐次观察与复核卡</h2><ul>{links}</ul>
<h2>历史背景</h2><p>{val(history)}。历史样本只作背景，当前比较使用同期的三对新样本。</p></html>"""
    (directory/'report.html').write_text(document, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', required=True, type=Path)
    parser.add_argument('--annotations', required=True, type=Path)
    args = parser.parse_args()
    build(args.experiment, read_json(args.annotations))
    print(args.experiment/'report.html')


if __name__ == '__main__':
    main()
