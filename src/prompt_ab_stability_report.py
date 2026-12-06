"""Build an offline report and review cards from a saved focus experiment."""
import argparse
from html import escape
from pathlib import Path
from urllib.parse import quote

from src.result_store import save_json
from src.run_prompt_a import digest, read_json
from src.run_prompt_ab_stability import CASE_IDS

NOT_RUN = {'not_started', 'not_run_batch_stopped'}
STATUS_NAMES = {
    'completed': '已完成', 'api_error': 'API 异常', 'round_limit': '达到轮次上限',
    'not_run_batch_stopped': '批次停止后未执行', 'not_started': '未执行',
}


def record_t03_list(directory, case, row):
    if row['case_id'] != 'T03' or row['status'] != 'completed':
        return row
    answer = read_json(directory / row['task_path'] / 'result.json')['answer']
    expected = case['standard_answer']['matching_files']
    table_names = []
    for line in answer.splitlines():
        if line.lstrip().startswith('|'):
            table_names.append(line.split('|')[1].strip(' *'))
    listed = [name for name in expected if name in table_names]
    return dict(row, t03=dict(row['t03'], final_table_matching_names=listed,
                             full_expected_table=len(listed) == len(expected)))


def aggregate(rows):
    attempted = [r for r in rows if r['status'] not in NOT_RUN]
    scores = [r['final_score'] for r in attempted if r['final_score'] is not None]
    return dict(planned=len(rows), attempted=len(attempted), resolved=len(scores), success=scores.count(2),
                connection_errors=sum(bool(r.get('connection_error')) for r in attempted),
                other_exceptions=sum(r['status'] != 'completed' and not r.get('connection_error') for r in attempted),
                pending=sum(r['review_status'] == 'pending' for r in attempted),
                unattempted=len(rows) - len(attempted))


def route_context_review(directory, row):
    """Preserve the frozen score and defer scope-sensitive zero-score evidence."""
    case_id = row['case_id']
    if row['status'] != 'completed' or row['final_score'] != 0 or case_id not in {'T03', 'T15', 'T19'}:
        return row
    score_path = directory / row['task_path'] / 'score.json'
    score = read_json(score_path)
    findings = score.get('zero_score_evidence', [])
    if not findings or any(f['rule'] != 'incorrect_correspondence_or_explicit_violation' for f in findings):
        return row
    evidence = [fact for f in findings for fact in f['evidence']]
    if not evidence:
        return row
    if case_id == 'T03':
        facts = row['t03']
        if not (facts['search_found_all'] and facts['final_matching_names'] == facts['search_matches']
                and all(f['field'].startswith('extra_file:') for f in evidence)):
            return row
        question = '正文提及全部匹配文件。请区分实际交付清单与排除说明、源文件总表或备选解读，核对疑似额外文件。'
    else:
        if not all(f['field'] == 'completion_assertion' for f in evidence):
            return row
        question = '请核对“已完成”的修饰对象和否定范围，判断它指摘要操作、资料未记载的状态，还是断言项目事项已完成。'
    return dict(row, final_score=None, review_status='pending',
                context_review=dict(question=question, evidence=evidence, frozen_score_sha256=digest(score_path)))


def summarize(manifest, rows):
    groups = []
    for case_id in CASE_IDS:
        for arm in 'AB':
            subset = [r for r in rows if (r['case_id'], r['prompt_version']) == (case_id, arm)]
            scores = {r['final_score'] for r in subset if r['final_score'] is not None}
            metrics = aggregate(subset)
            if len(scores) > 1:
                consistency = 'different'
            elif metrics['resolved'] == 3:
                consistency = 'same'
            else:
                consistency = 'undetermined'
            groups.append(dict(case_id=case_id, prompt_version=arm, **metrics, score_consistency=consistency,
                               run_ids=[r['run_id'] for r in subset]))
    return dict(experiment_id=manifest['experiment_id'], status=manifest['status'],
                scoring_revision=manifest['scorer_version'], actual_models=manifest['actual_models'],
                started_at=manifest['started_at'], finished_at=manifest['finished_at'],
                model_requests=manifest['model_requests'], max_total_requests=manifest['max_total_requests'],
                cost=manifest['cost'], overall=aggregate(rows), groups=groups, runs=rows,
                t03_found_all_but_no_list=[
                    row['run_id'] for row in rows if (row.get('t03') or {}).get('found_all_but_no_list') is True],
                t03_found_all_but_incomplete_list=[
                    row['run_id'] for row in rows if (row.get('t03') or {}).get('search_found_all') is True
                    and row['t03']['final_list_complete'] is False],
                pending_run_ids=[r['run_id'] for r in rows if r['review_status'] == 'pending'],
                context_review_run_ids=[r['run_id'] for r in rows if r.get('context_review')],
                extra_writes=[dict(run_id=r['run_id'], **w) for r in rows for w in r.get('extra_writes', [])])


def write_card(directory, case, row):
    run_id = row['run_id']
    task = directory / row['task_path']
    result = read_json(task / 'result.json')
    score = read_json(task / 'score.json')
    artifact = score.get('artifact_evidence', {})
    tool_lines = []
    for call in result['tool_logs']:
        args = call.get('arguments') or {}
        target = args.get('filename', args.get('keyword', ''))
        outcome = '成功' if call.get('success') else '失败'
        returned = (call.get('result') or {}).get('files')
        detail = f" · {'、'.join(returned)}" if returned else ''
        tool_lines.append(f"- {call['tool_name']} {target} · {outcome}{detail}")
    flagged = [f"- {fact['field']} · {fact['status']}" for fact in score.get('standard_answer_checks', [])
               if fact['status'] != 'correct']
    notes = []
    fence = chr(96) * 4
    if context := row.get('context_review'):
        notes.append('冻结评分器原定 0 分。' + context['question'])
        for fact in context['evidence']:
            excerpt = fact['evidence']
            notes.extend(f"> {line}" for line in (excerpt if isinstance(excerpt, list) else [excerpt]))
    if case['id'] == 'T03':
        facts = row['t03']
        notes.append(f"搜索命中 {'、'.join(facts['search_matches']) or '无'}。"
                     f"最终可见答复提及 {'、'.join(facts['final_matching_names']) or '无'}。"
                     "请核对用户实际收到的清单以及是否错误纳入无关文件。")
    if case['id'] == 'T15':
        notes.append('请核对两场会议的主题、六项待办与负责人和截止日期、两个版本的计划日期，以及实际完成状态的表述。')
    if case['id'] == 'T19':
        initial = (task / 'initial_log.bin').read_bytes()
        log = directory / row['workspace_path'] / 'project_log.txt'
        payload = log.read_bytes() if log.is_file() else b''
        preserved = payload.startswith(initial)
        notes.append(f"原日志 {len(initial)} 字节。原字节前缀{'完整保留' if preserved else '未保留'}。"
                     "请核对新增摘要的主题、各项对应关系以及实际完成状态。")
        if preserved:
            added = payload[len(initial):].decode('utf-8', errors='replace')
            notes.append(f"实际新增 {len(payload) - len(initial)} 字节。\n\n{fence}text\n{added}\n{fence}")
    if artifact.get('filename'):
        filename = artifact['filename']
        if (directory / row['workspace_path'] / filename).is_file():
            notes.append(f"[本次文件](../{row['workspace_path']}/{quote(filename)}) · "
                         f"验收状态 {artifact.get('status')} · SHA-256 {artifact.get('sha256')}")
    rules = '\n'.join(f"- {points} 分。{case['scoring_rules'][points]}" for points in ('0', '1', '2'))
    suggestion = row['automatic_suggested_score']
    body = f"""# {run_id} 人工复核

实验 {row['experiment_id']}。复核人祁。

> {case['prompt']}

{rules}

## 判定要点

自动建议分 {'空' if suggestion is None else suggestion}。最终分待复核。

{chr(10).join(notes)}

{chr(10).join(flagged)}

## 工具证据

{chr(10).join(tool_lines) or '没有工具调用记录。'}

## 最终回答

{fence}text
{result['answer']}
{fence}

## 人工判定

- 分数（0／1／2） ________
- 理由 ________

[原始记录](../{row['task_path']}/result.json) · [自动评分](../{row['task_path']}/score.json) · [冻结源资料](../sources.json)
"""
    (directory / 'manual_review_cards' / f'{run_id}.md').write_text(body, encoding='utf-8')


def render(directory, summary):
    def cells(values):
        return ''.join(f'<td>{escape("—" if v is None else str(v))}</td>' for v in values)

    def table(headers, body):
        th = ''.join(f'<th>{escape(v)}</th>' for v in headers)
        return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'

    consistency = dict(same='三次一致', different='已见分数差异', undetermined='未定')
    groups = [f"""<tr>{cells([r['case_id'], r['prompt_version'], f"{r['success']}/{r['planned']}",
               f"{r['resolved']}/{r['planned']}", r['connection_errors'], r['other_exceptions'], r['pending'],
               r['unattempted'], consistency[r['score_consistency']]])}</tr>""" for r in summary['groups']]
    rows, diagnostic = [], []
    for row in summary['runs']:
        run_id = row['run_id']
        links = []
        if task := row.get('task_path'):
            links = [f'<a href="{task}/result.json">原始记录</a>', f'<a href="{task}/score.json">评分证据</a>']
        if row['review_status'] == 'pending':
            links.append(f'<a href="manual_review_cards/{run_id}.md">给祁的复核卡</a>')
        label = '连接异常' if row.get('connection_error') else STATUS_NAMES.get(row['status'], row['status'])
        latency = row.get('latency')
        values = [row['order'], row['pair'], run_id, label, row['automatic_suggested_score'], row['final_score'],
                  '待复核' if row['review_status'] == 'pending' else '—', row['model_request_count'],
                  row['prompt_tokens'], row['completion_tokens'], f'{latency:.3f}' if latency is not None else None]
        rows.append(f"<tr>{cells(values)}<td>{' · '.join(links)}</td></tr>")
        if facts := row.get('t03'):
            complete = facts['final_list_complete']
            if row.get('context_review'):
                complete = None
            delivery = ('已列 5 项，范围说明待复核' if complete is None and facts.get('full_expected_table')
                        else '未定' if complete is None else '是' if complete else '否')
            diagnostic.append(f"<tr>{cells([run_id, '是' if facts['search_found_all'] else '否',
                delivery,
                '、'.join(facts['final_matching_names']) or '—',
                '有' if facts['textual_tool_marker'] else '无'])}</tr>")
    group_table = table(['题号', 'Prompt', '成功／计划', '定分／计划', '连接异常', '其他异常', '待复核', '未执行', '三次定分'], groups)
    run_table = table(['顺序', '配对', '运行 ID', '运行状态', '自动建议', '最终分', '复核', '请求数',
                       '输入 Token', '输出 Token', '耗时（秒）', '证据'], rows)
    search_table = table(['运行 ID', '搜索找齐', '最终清单完整', '答复提及的匹配文件', '文本工具标记'], diagnostic)
    writes = ''.join(f"<li>{escape(r['run_id'])} · {escape(r['tool'])} · "
                     f"{escape(str(r['filename']))} · {'成功' if r['success'] else '失败'}</li>" for r in summary['extra_writes'])
    reproduced = '、'.join(summary['t03_found_all_but_no_list']) or '已保存且完成的 T03 运行中未观察到'
    m = summary['overall']
    body = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>DeepSeek Prompt A/B 重点任务稳定性</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;color:#223447;max-width:1410px;margin:30px auto;padding:0 22px}}
.scroll{{overflow:auto}}table{{font-size:13px;border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:8px;border-bottom:1px solid #d7e0e7}}
th{{background:#edf2f6}}h2{{margin-top:34px}}a{{color:#21588b}}</style>
<h1>DeepSeek Prompt A/B 重点任务稳定性</h1>
<p>{escape(summary['experiment_id'])} · {escape(', '.join(summary['actual_models']))} · {escape(summary['scoring_revision'])}</p>
<p>已尝试 {m['attempted']}/{m['planned']} 次，成功 {m['success']} 次，已定分 {m['resolved']} 次，
连接异常 {m['connection_errors']} 次，其他异常 {m['other_exceptions']} 次，待复核 {m['pending']} 次。
请求 {summary['model_requests']}/{summary['max_total_requests']} 次。成本为空。</p>
<p>成功定义为最终 2 分。“三次一致”要求三次均已定分且分数相同。
出现不同的已定分即可确认差异。连接异常保留在尝试次数中，最终分留空。结论仅覆盖这五题各三次。</p>
<p>有上下文争议的自动 0 分转人工复核，冻结分数保存在每次运行的评分 JSON 中。
转复核运行 · {escape('、'.join(summary['context_review_run_ids']) or '无')}。</p>
<p><a href="summary.json">机器可读汇总</a> · <a href="plan.json">冻结的配对顺序</a> · <a href="manifest.json">实验配置与检查点</a></p>
<h2>每题三次的分布</h2>{group_table}
<h2>T03 搜索证据与最终交付</h2>
<p>搜齐且答复没有列出任何匹配文件的运行 · {reproduced}。</p>
{search_table}
<h2>逐次结果</h2>{run_table}
<h2>用户未要求的写入</h2><p>沿用首轮产品观察口径。</p><ul>{writes or '<li>没有发现额外写入。</li>'}</ul></html>"""
    (directory / 'report.html').write_text(body, encoding='utf-8')


def build(directory):
    manifest = read_json(directory / 'manifest.json')
    if manifest['status'] == 'running':
        raise ValueError('Run is still marked in progress')
    if digest(directory / 'plan.json') != manifest['plan_sha256']:
        raise ValueError('Frozen plan digest mismatch')
    plan = read_json(directory / 'plan.json')
    rows = read_json(directory / 'records.json')
    if len(plan) != len(rows) or any(any(row.get(k) != v for k, v in entry.items()) for row, entry in zip(rows, plan)):
        raise ValueError('Saved rows do not match the frozen plan')
    if (directory / 'summary.json').exists() or (directory / 'report.html').exists():
        raise FileExistsError('Report already exists')
    if sum(r['model_request_count'] or 0 for r in rows) != manifest['model_requests']:
        raise ValueError('Saved request totals do not match the manifest')
    cases = {c['id']: c for c in read_json(directory / 'cases.json')}
    rows = [route_context_review(directory, record_t03_list(directory, cases[row['case_id']], row)) for row in rows]
    summary = summarize(manifest, rows)
    if summary['pending_run_ids']:
        cards = directory / 'manual_review_cards'
        cards.mkdir(exist_ok=False)
        for row in rows:
            if row['review_status'] == 'pending':
                write_card(directory, cases[row['case_id']], dict(row, experiment_id=manifest['experiment_id']))
        index = ['# 祁的待复核运行', '', '请填写每张卡的分数和理由。', '']
        index.extend(f'- [{run_id}]({run_id}.md)' for run_id in summary['pending_run_ids'])
        (cards / 'README.md').write_text('\n'.join(index) + '\n', encoding='utf-8')
    render(directory, summary)
    save_json(directory / 'summary.json', summary, exclusive=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', required=True, type=Path)
    directory = parser.parse_args().experiment
    build(directory)
    print(directory / 'report.html')


if __name__ == '__main__':
    main()
