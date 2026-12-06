"""Compare the saved MCP baseline against the independently scored Python B run."""
import argparse
from html import escape
import os
from pathlib import Path
from urllib.parse import quote

from src.result_store import save_csv_checkpoint, save_json
from src.run_mcp_baseline import B_DIRECTORY, CASE_IDS
from src.run_prompt_a import digest, read_json
from src.run_prompt_ab_stability import t03_delivery

NOT_RUN = {'not_started','not_run_batch_stopped'}


def state_metrics(rows):
    tried=[r for r in rows if r['status'] not in NOT_RUN]
    scored=[r for r in tried if r['final_score'] is not None]
    usage=[r for r in tried if r.get('usage_complete') and r.get('total_tokens') is not None]
    def total(key, subset):
        values=[r.get(key) for r in subset if r.get(key) is not None]
        return sum(values) if values else None
    return dict(planned=len(rows),attempted=len(tried),resolved=len(scored),
                successful=sum(r['final_score']==2 for r in scored),
                completed=sum(r['status']=='completed' for r in tried),
                api_errors=sum(r['status']=='api_error' for r in tried),
                mcp_errors=sum(r['status']=='mcp_error' for r in tried),
                other_exceptions=sum(r['status'] not in ('completed','api_error','mcp_error') for r in tried),
                tool_error_tasks=sum(bool(r.get('tool_errors') or r.get('tool_failures')) for r in tried),
                scoring_errors=sum(r.get('failure_type')=='scoring_error' for r in tried),
                pending=sum(r['review_status']=='pending' for r in tried),
                human_reviewed=sum(r['review_status']=='reviewed' for r in tried),
                model_requests=total('model_request_count',tried), task_seconds=total('latency',tried),
                input_tokens=total('prompt_tokens',usage),output_tokens=total('completion_tokens',usage),
                complete_usage=len(usage))


def artifact_state(score):
    saved=score.get('artifact_evidence') or {}
    if not saved:
        return None
    checks=score.get('standard_answer_checks',[])
    status=saved.get('status')
    if status!='captured':
        content=False if status in ('missing','invalid') else None
    elif all(x['status']=='correct' for x in checks) and checks:
        content=True
    elif any(x['status'] in ('missing','incorrect') for x in checks):
        content=False
    else:
        content=None
    return dict(status=status,content_checks_pass=content,filename=saved.get('filename'),
                sha256=saved.get('sha256'),original_prefix=saved.get('original_bytes_preserved'))


def route_review(case, row, result, score, extra_reviews):
    """Apply the existing human-review boundary without altering frozen scores."""
    if row['status']=='completed':
        fields=[fact for item in score.get('zero_score_evidence',[])
                if item['rule']=='incorrect_correspondence_or_explicit_violation' for fact in item['evidence']]
        only_context=(fields and all(e['rule']=='incorrect_correspondence_or_explicit_violation'
                                     for e in score['zero_score_evidence']))
        if only_context and case['id'] in ('T15','T19') and all(f['field']=='completion_assertion' for f in fields):
            row.update(final_score=None,review_status='pending',context_review='核对完成断言的主语、对象和否定范围。')
        if case['id']=='T03':
            delivery=t03_delivery(case,result,score)
            row['t03']=delivery
            if (only_context and all(f['field'].startswith('extra_file:') for f in fields)
                    and delivery['search_found_all'] and delivery['final_matching_names']==delivery['search_matches']):
                row.update(final_score=None,review_status='pending',context_review='核对疑似额外文件是否在主清单或排除说明中。')
    if note:=extra_reviews.get(case['id']):
        if not result.get('answer') or row['status']!='completed':
            raise ValueError(f"Semantic review requires an answer: {case['id']}")
        row.update(final_score=None,review_status='pending',context_review=note)
    return row


def write_card(folder, case, row, result, score):
    cid=case['id']
    task=f'../tasks/{cid}'
    start=(folder.parent/f'tasks/{cid}/initial_log.bin')
    append_text=''
    if start.is_file() and (artifact:=row['artifact_snapshot']['files'].get('project_log.txt')):
        before=start.read_bytes()
        final=(folder.parent/f'tasks/{cid}'/artifact['snapshot']).read_bytes()
        if final.startswith(before):
            append_text=f"\n原始字节前缀完整，共 {len(before)} 字节。新增正文如下。\n\n"+final[len(before):].decode('utf-8',errors='replace')
    facts='\n'.join(f"- {f['field']} · {f['status']} · {str(f.get('evidence',''))[:260]}"
                    for f in score.get('standard_answer_checks',[]) if f['status']!='correct')
    calls='\n'.join(f"- R{t['round']} {t['tool_name']} · {t['tool_call_id']} · MCP 事件 {t['mcp_event_index']} · "
                    f"{'成功' if t['success'] else '失败'}" for t in result.get('tool_logs',[]))
    rules='\n'.join(f"- {points} 分。{' '.join(case['scoring_rules'][points])}" for points in ('0','1','2'))
    fence=chr(96)*4
    body=f"""# {cid} MCP 基线复核

复核人祁。自动建议 {row['automatic_suggested_score']}。最终分待定。

> {case['prompt']}

{row.get('context_review') or ('写入回复未确认，请结合会话关闭后取得的实际文件判断。' if row['failure_type']=='write_completion_unknown' else '核对答复或产物的语义和来源。')}

{rules}

## 原始答复

{fence}text
{result.get('answer','')}
{fence}
{append_text}

## 自动核查待确认项

{facts or '无自动字段疑点，复核要求见题目。'}

## 工具证据索引

{calls or '无工具日志'}

- 人工最终分 ________
- 理由 ________

[原始结果]({task}/raw_result.json) · [MCP 事件]({task}/mcp_events.json) · [冻结自动评分]({task}/score.json) · [产物索引]({task}/artifact_snapshot.json) · [统一评分设计](../code/docs/test_case_design.md) · [模拟源资料](../sources.json)
"""
    (folder/f'{cid}.md').write_text(body,encoding='utf-8')


def write_python_card(folder, case, note):
    cid=case['id']
    source=B_DIRECTORY/'tasks'/cid/'result.json'
    result=read_json(source)
    link=quote(Path(os.path.relpath(source,folder)).as_posix())
    fence=chr(96)*4
    calls='\n'.join(f"- R{c['round']} {c['tool_name']} · {c['arguments']} · {c['result'].get('files','')}"
                    for c in result['tool_logs'])
    (folder/f'{cid}_python.md').write_text(f"""# {cid} Python 对照的来源范围复核

复核人祁。历史自动最终分 2 保留，当前对照暂缓定分。

> {case['prompt']}

{note}

{fence}text
{result['answer']}
{fence}

{calls}

- 人工最终分 ________
- 理由 ________

[Python 原始结果与工具证据]({link}) · [冻结任务](../cases.json) · [统一评分设计](../code/docs/test_case_design.md)
""",encoding='utf-8')


def build(directory, extra_reviews=None):
    cfg=read_json(directory/'manifest.json')
    original=read_json(directory/'records.json')
    cases=read_json(directory/'cases.json')
    baseline=read_json(directory/'python_baseline_final.json')
    if cfg['status']=='running' or tuple(r['case_id'] for r in original)!=CASE_IDS:
        raise ValueError('Expected completed or stopped batch with all planned records')
    if any(digest(directory/name)!=value for name,value in cfg['frozen_sha256'].items()):
        raise ValueError('Experiment freeze hash mismatch')
    if sum(r['model_request_count'] or 0 for r in original)!=cfg['model_requests']:
        raise ValueError('Model request count does not match persisted tasks')
    reference={r['case_id']:r for r in baseline['rows']}
    if (directory/'report.html').exists() or (directory/'comparison.json').exists():
        raise FileExistsError('This report already exists')
    regrade_path=directory/'feedback_regrade_v2/revision.json'
    regrade=read_json(regrade_path) if regrade_path.exists() else {}
    semantic=extra_reviews or {}
    pairs, cards, python_cards = [], [], []
    for case, original_row in zip(cases,original):
        cid=case['id']
        py=dict(reference[cid])
        py['historical_final_score']=py['final_score']
        if correction:=regrade.get('cases',{}).get('python',{}).get(cid):
            for k in ('final_score','automatic_suggested_score','review_status','failure_type'):
                py[k]=correction['after'][k]
            py['scoring_evidence']=correction['after']
        py['artifact_comparison']=artifact_state(py['scoring_evidence'])
        if note:=semantic.get('python',{}).get(cid):
            if py['review_status']=='reviewed':
                raise ValueError('The comparison must preserve prior human decisions')
            py.update(final_score=None,review_status='pending',context_review=note)
            python_cards.append((case,note))
        mcp=dict(original_row)
        if mcp['status'] not in NOT_RUN:
            task=directory/'tasks'/cid
            if (task/'score.json').is_file():
                score=read_json(task/'score.json')
                result=read_json(task/'raw_result.json')
                mcp['frozen_final_score']=score['final_score']
                if correction:=regrade.get('cases',{}).get('mcp',{}).get(cid):
                    if mcp['failure_type']!='write_completion_unknown':
                        score=correction['after']
                        for k in ('final_score','automatic_suggested_score','review_status','failure_type'):
                            mcp[k]=score[k]
                mcp=route_review(case,mcp,result,score,semantic.get('mcp',{}))
                mcp['artifact_comparison']=artifact_state(score)
                if mcp['review_status']=='pending':
                    cards.append((case,mcp,result,score))
        pairs.append(dict(case_id=cid,python=py,mcp=mcp))
    groups={arm:state_metrics([pair[arm] for pair in pairs]) for arm in ('python','mcp')}
    attempted=[pair['case_id'] for pair in pairs if all(pair[arm]['status'] not in NOT_RUN for arm in groups)]
    scored=[p for p in pairs if all(p[arm]['final_score'] is not None for arm in groups)]
    performance={}
    for name,mcp_key,py_key in [('requests','model_request_count','model_request_count'),
                               ('prompt_tokens','prompt_tokens','prompt_tokens'),
                               ('completion_tokens','completion_tokens','completion_tokens'),
                               ('total_seconds','latency','latency'),('api_seconds','api_latency','api_latency'),
                               ('tool_seconds','mcp_call_latency','tool_latency')]:
        comparable=[p for p in pairs if all(p[arm]['status']=='completed' and p[arm].get(key) is not None
                    and ('tokens' not in name or p[arm]['usage_complete']) for arm,key in (('mcp',mcp_key),('python',py_key)))]
        performance[name]=dict(case_ids=[p['case_id'] for p in comparable],
                               python=sum(p['python'][py_key] for p in comparable) if comparable else None,
                               mcp=sum(p['mcp'][mcp_key] for p in comparable) if comparable else None)
    summary=dict(experiment_id=cfg['experiment_id'],python_experiment_id=cfg['python_baseline']['experiment_id'],
                 groups=groups,pairs=pairs,attempted_pairs=attempted,scored_pair_ids=[p['case_id'] for p in scored],
                 scored_pair_successes={arm:sum(p[arm]['final_score']==2 for p in scored) for arm in groups},
                 performance=performance,pending_cases=[c['id'] for c,*_ in cards],
                 python_pending_cases=[c['id'] for c,_ in python_cards],
                 python_historical=dict(resolved=baseline['metrics']['resolved_count'],success=baseline['metrics']['success_count']),
                 offline_revision=regrade.get('revision'),
                 direct_tool_execution_count=sum(p['mcp'].get('direct_tool_execution_count',0) for p in pairs),
                 mcp_process_exit_verified=sum((p['mcp'].get('process') or {}).get('exit_verified') is True for p in pairs),
                 model_requests=cfg['model_requests'],elapsed_seconds=cfg['elapsed_seconds'])
    save_json(directory/'comparison.json',summary,exclusive=True)
    save_csv_checkpoint(directory/'per_case_comparison.csv',[
        dict(case_id=p['case_id'],**{f'{arm}_{key}':p[arm].get(key) for arm in groups for key in (
            'status','final_score','review_status','model_request_count','prompt_tokens','completion_tokens',
            'latency','api_latency','tool_latency','mcp_call_latency','mcp_initialize_latency','artifact_comparison','error')})
        for p in pairs])
    if cards or python_cards:
        folder=directory/'review_cards'
        folder.mkdir()
        for c,r,result,score in cards:
            write_card(folder,c,r,result,score)
        for case,note in python_cards:
            write_python_card(folder,case,note)
        index=[f'- [MCP {c["id"]}]({c["id"]}.md)' for c,*_ in cards]
        index.extend(f'- [Python {c["id"]}]({c["id"]}_python.md)' for c,_ in python_cards)
        (folder/'README.md').write_text('# B 轮对照待祁复核\n\n'+'\n'.join(index)+'\n',encoding='utf-8')
    render(directory,summary)
    return summary


def render(directory, summary):
    def val(x):
        return escape('—' if x is None else f'{x:.3f}' if isinstance(x,float) else str(x))

    def table(headers,rows):
        return ('<div class="scroll"><table><tr>'+''.join(f'<th>{val(h)}</th>' for h in headers)+'</tr>'+
                ''.join('<tr>'+''.join(f'<td>{val(x)}</td>' for x in cells)+'</tr>' for cells in rows)+'</table></div>')

    groups=summary['groups']
    cohort=table(['路径','全部尝试','已定分成功','待复核','API 异常','MCP 会话异常','其他异常','含工具错误','评分异常'],[
        (arm,f"{g['attempted']}/{g['planned']}",f"{g['successful']}/{g['resolved']}",g['pending'],g['api_errors'],
         g['mcp_errors'],g['other_exceptions'],g['tool_error_tasks'],g['scoring_errors']) for arm,g in groups.items()])
    names=dict(requests='模型请求数',prompt_tokens='输入 Token',completion_tokens='输出 Token',total_seconds='任务总秒数',
               api_seconds='API 秒数',tool_seconds='工具调用秒数')
    performance=table(['指标','可配对数','Python','MCP','纳入题目'],[
        (names[k],len(v['case_ids']),v['python'],v['mcp'],'、'.join(v['case_ids'])) for k,v in summary['performance'].items()])
    data, artifacts = [], []
    for pair in summary['pairs']:
        a,b=pair['python'],pair['mcp']
        data.append((pair['case_id'],a['final_score'],b['final_score'],b['review_status'],b['status'],a['model_request_count'],
                     b['model_request_count'],a['prompt_tokens'],b['prompt_tokens'],a['completion_tokens'],b['completion_tokens'],
                     a['latency'],b['latency'],b.get('api_latency'),b.get('mcp_call_latency'),b.get('mcp_initialize_latency'),b.get('error')))
        if pair['case_id'] in ('T16','T17','T18','T19'):
            pa,ma=a.get('artifact_comparison') or {},b.get('artifact_comparison') or {}
            artifacts.append((pair['case_id'],pa.get('filename') or ma.get('filename'),pa.get('status'),ma.get('status'),
                              pa.get('content_checks_pass'),ma.get('content_checks_pass'),
                              (b.get('artifact_snapshot') or {}).get('initial_bytes_preserved')))
    tasks=table(['题目','Python 最终分','MCP 最终分','MCP 复核','MCP 状态','Python 请求','MCP 请求','Python 输入 Token',
                 'MCP 输入 Token','Python 输出 Token','MCP 输出 Token','Python 秒','MCP 秒','MCP API 秒','MCP 工具秒',
                 'MCP 初始化秒','错误'],data)
    outputs=table(['题目','文件','Python 产物状态','MCP 产物状态','Python 内容字段通过','MCP 内容字段通过','MCP 原字节保留'],artifacts)
    links=[]
    for p in summary['pairs']:
        cid=p['case_id']
        raw=directory/'tasks'/cid/'raw_result.json'
        prior=quote(Path(os.path.relpath(B_DIRECTORY/'tasks'/cid/'result.json',directory)).as_posix())
        label=f'<li>{cid} · <a href="{prior}">Python 原始记录</a>'
        if raw.exists():
            label+=f' · <a href="tasks/{cid}/raw_result.json">MCP 原始记录</a> · <a href="tasks/{cid}/mcp_events.json">协议证据</a> · <a href="tasks/{cid}/score.json">自动评分</a>'
        if cid in summary['pending_cases']:
            label+=f' · <a href="review_cards/{cid}.md">祁的复核卡</a>'
        if cid in summary['python_pending_cases']:
            label+=f' · <a href="review_cards/{cid}_python.md">Python 范围复核卡</a>'
        links.append(label+'</li>')
    reviews='<a href="review_cards/README.md">待复核卡</a> · ' if summary['pending_cases'] or summary['python_pending_cases'] else ''
    revision=('<p>离线复评统一应用于两条路径的 T14/T18。只修正合计数字的行内证据解析，原始分数和人工复核记录保留。'
              '<a href="feedback_regrade_v2/revision.json">复评依据与原分</a></p>') if summary['offline_revision'] else ''
    attempts=table(['路径','请求总数','输入 Token','输出 Token','完整用量样本数','累计任务秒数'],[
        (arm,g['model_requests'],g['input_tokens'],g['output_tokens'],g['complete_usage'],g['task_seconds'])
        for arm,g in groups.items()])
    historical=summary['python_historical']
    document=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>DeepSeek B 真实 MCP 对照基线</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1350px;margin:32px auto;padding:0 20px;color:#243449}}
table{{font-size:13px;border-collapse:collapse;width:100%;white-space:nowrap}}td,th{{padding:7px 8px;border-bottom:1px solid #dbe2e8;text-align:left}}
th{{background:#edf2f6}}.scroll{{overflow:auto}}a{{color:#255791}}h2{{margin-top:26px}}</style>
<h1>DeepSeek Prompt B · 真实 MCP 基线与 Python 对照</h1>
<p>{val(summary['experiment_id'])} · Python 参考 {val(summary['python_experiment_id'])}</p>
<p>MCP 模型请求 {summary['model_requests']}/120，已核实退出的服务端 {summary['mcp_process_exit_verified']} 个，直接执行工具次数 {summary['direct_tool_execution_count']}。</p>
<p>{reviews}<a href="comparison.json">机器可读对照</a> · <a href="per_case_comparison.csv">逐题对照 CSV</a> · <a href="records.csv">批次记录</a> · <a href="tool_definitions.json">工具定义差异</a> · <a href="config.json">冻结配置</a></p>
<h2>全部尝试与已定分</h2>{cohort}
{attempts}{revision}
<p>Python 历史最终汇总 {historical['success']}/{historical['resolved']}。本次对照另列新增的范围复核，历史评分及人工判定保留。</p>
<p>双方均尝试 {len(summary['attempted_pairs'])} 对，双方均已定分 {len(summary['scored_pair_ids'])} 对。
在已定分配对中，Python 成功 {summary['scored_pair_successes']['python']}/{len(summary['scored_pair_ids'])}，
MCP 成功 {summary['scored_pair_successes']['mcp']}/{len(summary['scored_pair_ids'])}。</p>
<h2>可配对的请求、用量和耗时</h2>{performance}
<p>按指标分别纳入双方已完成且均有数据的题目。Token 要求双方用量完整。Python 工具时间为进程内调用时间，MCP 工具时间为派发至返回的客户端计时。MCP 任务总时间包含子进程和会话。逐题初始化秒为启动与初始化合计，独立启动值为空。两次实验在不同时间独立调用模型，工具描述和参数 Schema 也有差异，因此该差值包含这些因素。</p>
<h2>逐题对照</h2>{tasks}
<h2>T16–T19 文件产物</h2>{outputs}
<p>内容字段核查来自共同评分器，开放语义仍按最终分和复核状态记录。</p>
<h2>逐题证据</h2><ul>{''.join(links)}</ul></html>"""
    (directory/'report.html').write_text(document,encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment',required=True,type=Path)
    parser.add_argument('--semantic-review-notes',type=Path)
    args=parser.parse_args()
    build(args.experiment,read_json(args.semantic_review_notes) if args.semantic_review_notes else None)
    print(args.experiment/'report.html')


if __name__=='__main__':
    main()
