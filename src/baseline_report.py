"""Read-only model evidence analysis and standalone report/plots. Never calls APIs."""
import argparse
from collections import Counter
import html
import json
from pathlib import Path
import statistics

from src.result_store import save_json,save_csv_checkpoint


def total(values):
    values=[v for v in values if isinstance(v,(int,float))]
    return sum(values) if values else None


def metrics(rows):
    resolved=[r for r in rows if r.get('final_score') in (0,1,2)]
    success=sum(r['final_score']==2 for r in resolved)
    latency=[r['latency'] for r in rows if isinstance(r.get('latency'),(int,float))]
    complete_usage=[r for r in rows if r.get('usage_complete') and r.get('total_tokens') is not None]
    pending=sum(r.get('review_status')=='pending' for r in rows)
    reviewed=sum(r.get('review_status')=='reviewed' for r in rows)
    attempted=sum(r.get('status') not in {'not_started','not_run_batch_stopped'} for r in rows)
    return dict(task_count=len(rows),attempted_tasks=attempted,
        runtime_completed=sum(r.get('status')=='completed' for r in rows),
        runtime_exceptions=sum(r.get('status') not in {'completed','not_started','not_run_batch_stopped'} for r in rows),
        pending_review=pending,resolved_count=len(resolved),success_count=success,
        resolved_success_rate=success/len(resolved) if resolved else None,
        resolution_coverage=len(resolved)/len(rows) if rows else None,
        human_reviewed_count=reviewed,human_review_coverage=reviewed/len(rows) if rows else None,
        human_review_required=sum(r.get('verification_mode') in {'hybrid','manual'} for r in rows),
        latency_seconds_total=sum(latency) if latency else None,
        latency_seconds_mean=statistics.mean(latency) if latency else None,
        latency_seconds_median=statistics.median(latency) if latency else None,
        model_requests=total(r.get('model_request_count') for r in rows),
        api_seconds_total=total(r.get('api_latency') for r in rows),
        tool_seconds_total=total(r.get('tool_latency') for r in rows),
        prompt_tokens_complete_tasks=total(r.get('prompt_tokens') for r in complete_usage),
        completion_tokens_complete_tasks=total(r.get('completion_tokens') for r in complete_usage),
        total_tokens_complete_tasks=total(r.get('total_tokens') for r in complete_usage),
        complete_usage_tasks=len(complete_usage),missing_or_partial_usage_tasks=attempted-len(complete_usage),
        observed_tokens_partial_included=total(r.get('observed_total_tokens') for r in rows),
        cost=dict(amount=None,currency=None,reason='pricing_not_configured; not an estimated invoice'))


def collect(directory,scores_dir=None,*,manual_review=None):
    directory=Path(directory)
    config=json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    cases=json.loads((directory/'cases.json').read_text(encoding='utf-8'))
    saved=json.loads((directory/'records.json').read_text(encoding='utf-8'))
    audit_path=directory/'evidence_audit.json'
    audit=json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.exists() else {}
    audit=audit.get('cases',{})
    decisions = {}
    technical_dispositions = {}
    if manual_review is not None:
        manual_review = Path(manual_review)
        review = json.loads(manual_review.read_text(encoding='utf-8'))
        if review['experiment_id'] != config['experiment_id'] or Path(scores_dir or '').name != review['base_scores_directory']:
            raise ValueError('Manual review does not match the selected experiment and score revision')
        case_ids = {case['id'] for case in cases}
        for decision in review['decisions']:
            case_id = decision['case_id']
            if (case_id not in case_ids or case_id in decisions or type(decision['score']) is not int
                    or decision['score'] not in (0, 1, 2) or not decision['reason'].strip()):
                raise ValueError(f'Invalid manual decision for {case_id}')
            decisions[case_id] = dict(decision, reviewer=review['reviewer'], assistance=review['assistance'])
        for disposition in review.get('technical_dispositions', []):
            case_id = disposition['case_id']
            if (case_id not in case_ids or case_id in decisions or case_id in technical_dispositions
                    or disposition['kind'] != 'connection_error' or not disposition['reason'].strip()):
                raise ValueError(f'Invalid technical disposition for {case_id}')
            technical_dispositions[case_id] = dict(
                disposition, reviewer=review['reviewer'], assistance=review['assistance'])
    rows=[]
    for case in cases:
        row=dict(next(r for r in saved if r['case_id']==case['id']))
        row['verification_mode']=case['verification_mode']
        task=directory/'tasks'/case['id']
        result=json.loads((task/'result.json').read_text(encoding='utf-8')) if (task/'result.json').exists() else {}
        original=json.loads((task/'score.json').read_text(encoding='utf-8')) if (task/'score.json').exists() else {}
        score=json.loads((Path(scores_dir)/(case['id']+'.json')).read_text(encoding='utf-8')) if scores_dir and result else original
        row.update({k:score.get(k) for k in ('automatic_suggested_score','final_score','review_status','failure_type')})
        row.update(original_automatic_suggested_score=original.get('automatic_suggested_score'),
                   original_final_score=original.get('final_score'),answer=result.get('answer',''),
                   observed_total_tokens=result.get('observed_tokens',{}).get('total_tokens'),
                   source_read_coverage=score.get('source_read_coverage'),
                   standard_answer_field_coverage=score.get('standard_answer_field_coverage'),
                   tool_failures=[dict(tool=c.get('tool_name'),arguments=c.get('arguments'),error=c.get('result',{}).get('error'))
                                  for c in result.get('tool_logs',[]) if not c.get('success')],
                   evidence_audit=audit.get(case['id'],{}),scoring_evidence=score)
        if row.get('evidence_audit',{}).get('primary_type'):
            row['primary_type']=row['evidence_audit']['primary_type']
        elif row.get('status') in {'api_error','not_applicable'}:
            row['primary_type']='api_exception'
        elif row.get('status') not in {'completed','not_started','not_run_batch_stopped'}:
            row['primary_type']='runtime_exception'
        elif row.get('review_status')=='pending':
            row['primary_type']='pending_review'
        elif row.get('final_score') in (0,1):
            row['primary_type']='unverified_failure_candidate'
        else:
            row['primary_type']='no_confirmed_failure'
        if case['id'] in decisions:
            if score.get('review_status') != 'pending' or score.get('final_score') is not None:
                raise ValueError(f"Expected a pending score for {case['id']}")
            decision = decisions[case['id']]
            row.update(final_score=decision['score'], review_status='reviewed', human_review=decision,
                       failure_type='none' if decision['score'] == 2 else 'human_review_not_full_credit')
            if decision['score'] < 2:
                row['primary_type'] = 'human_review_not_full_credit'
            elif row['primary_type'] == 'pending_review':
                row['primary_type'] = 'no_confirmed_failure'
        if case['id'] in technical_dispositions:
            if (row['status'] != 'api_error' or result.get('status') != 'api_error'
                    or 'APIConnectionError' not in (result.get('error') or '')
                    or result.get('answer') or result.get('raw_model_responses')
                    or score.get('review_status') != 'pending' or score.get('final_score') is not None):
                raise ValueError(f"Expected an ungraded connection error with no response for {case['id']}")
            row.update(review_status='not_gradable', failure_type='connection_error',
                       technical_disposition=technical_dispositions[case['id']])
        rows.append(row)
    groups={category:metrics([r for r in rows if r['category']==category]) for category in sorted({r['category'] for r in rows})}
    failures=[dict(case_id=r['case_id'],type=r['primary_type'],reason=r['evidence_audit'].get('reason',r.get('error') or r.get('failure_type')),
                   final_score=r.get('final_score'),review_status=r.get('review_status'),evidence_path='tasks/'+r['case_id']+'/result.json')
              for r in rows if r['primary_type'] in {'model_error','tool_execution_error','api_exception','runtime_exception','unverified_failure_candidate','human_review_not_full_credit'}]
    for failure in failures:
        if failure['case_id'] in decisions:
            failure['reason'] = decisions[failure['case_id']]['reason']
    return dict(config=config,metrics=metrics(rows),categories=groups,rows=rows,
                primary_type_distribution=dict(Counter(r['primary_type'] for r in rows)),failure_candidates=failures,
                scoring_misjudgments=[r['case_id'] for r in rows if r['primary_type']=='scorer_misjudgment'],
                scores_revision=str(scores_dir) if scores_dir else 'frozen_initial',
                **({'manual_review_file': manual_review.name} if manual_review is not None else {}),
                caveats=['20 tasks, one attempt each; no stability claim',
                         'Resolved success excludes pending outcomes; resolution and human review coverage reported separately',
                         'Evidence audit by the assistant is not an independent human semantic review',
                         'Python mock tools; not MCP; no provider or prompt comparisons'])


def make_report(directory,*,scores_dir=None,label='report',manual_review=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    directory=Path(directory)
    if not label.replace('_','').isalnum():
        raise ValueError('Invalid report label')
    data=collect(directory,scores_dir,manual_review=manual_review)
    dest=directory/label;dest.mkdir(exist_ok=False)
    save_json(dest/'summary.json',data,exclusive=True)
    save_csv_checkpoint(dest/'tasks.csv',data['rows'])
    m=data['metrics'];groups=data['categories']
    labels=['Overall']+list(groups)
    entries=[m]+list(groups.values())
    fig,ax=plt.subplots(figsize=(10,5))
    for i,e in enumerate(entries):
        rate=e['resolved_success_rate']
        if rate is not None:
            ax.bar(i,rate,color='#315675')
            ax.text(i,min(rate+.04,1.1),f"{e['success_count']}/{e['resolved_count']}\npending {e['pending_review']}",ha='center',fontsize=9)
        else:
            ax.text(i,.04,'N/A: no resolved scores',rotation=45,ha='center',fontsize=8)
    ax.set_xticks(range(len(labels)),labels,rotation=12)
    ax.set_ylim(0,1.2);ax.set_ylabel('Success / resolved tasks (fraction)');ax.set_xlabel('Task category')
    ax.set_title('Task success rate: final score 2 / resolved scores')
    fig.text(.02,.01,f"Source: {data['config']['experiment_id']} | {data['config']['started_at']} | pending not treated as failures",fontsize=8)
    fig.tight_layout(rect=(0,.05,1,1));fig.savefig(dest/'success_rate.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(12,5))
    values=[r.get('latency') for r in data['rows']]
    for i,v in enumerate(values):
        if v is not None:ax.bar(i,v,color='#315675')
        else:ax.text(i,0,'N/A',rotation=90,fontsize=8)
    ax.set_xticks(range(len(values)),[r['case_id'] for r in data['rows']],rotation=45)
    ax.set_ylabel('Task elapsed time (seconds)');ax.set_xlabel('Task ID')
    ax.set_title('Task latency: one attempt per task')
    fig.text(.02,.01,f"Source: {data['config']['experiment_id']} | {data['config']['started_at']} | monotonic clock",fontsize=8)
    fig.tight_layout(rect=(0,.05,1,1));fig.savefig(dest/'latency.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(11,5))
    dist={k:v for k,v in data['primary_type_distribution'].items() if k!='no_confirmed_failure'}
    if dist:
        ax.barh(list(dist),list(dist.values()),color='#7c6060')
        for i,n in enumerate(dist.values()):ax.text(n+.05,i,str(n),va='center')
    else:ax.text(.5,.5,'No confirmed failures or unresolved categories',ha='center',transform=ax.transAxes)
    ax.set_xlabel('Tasks (count; one primary category per task)');ax.set_ylabel('Evidence classification')
    ax.set_title('Failure types and unresolved records (pending is not a failure)')
    fig.text(.02,.01,f"Source: {data['config']['experiment_id']} | scorer misjudgments separated from model failures",fontsize=8)
    fig.tight_layout(rect=(0,.05,1,1));fig.savefig(dest/'failure_types.png',dpi=160);plt.close(fig)
    esc=lambda v:html.escape(str(v)) if v is not None else '待确定'
    percent=lambda v:'未确定' if v is None else f'{v:.1%}'
    table=''
    for r in data['rows']:
        human = r.get('human_review')
        reason = (f"{human['reviewer']}确认。{human['reason']}" if human else
                  r['evidence_audit'].get('reason') or r.get('error') or r.get('failure_type') or '')
        cells=[r['case_id'],r['category'],r['status'],r.get('original_automatic_suggested_score'),r.get('automatic_suggested_score'),
               r.get('final_score'),r.get('review_status'),r.get('primary_type'),reason,r.get('model_request_count'),r.get('latency'),r.get('total_tokens')]
        table+='<tr>'+''.join('<td>'+esc(v)+'</td>' for v in cells)+'</tr>'
    details=''.join(f"<details><summary>{esc(r['case_id'])}：原始回答及证据</summary><pre>{esc(r['answer'])}</pre>"
                    f"<p><a href='../tasks/{r['case_id']}/result.json'>原始运行</a> · <a href='../tasks/{r['case_id']}/score.json'>冻结评分</a></p></details>" for r in data['rows'])
    category_table=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [name,e['runtime_completed'],e['runtime_exceptions'],e['pending_review'],
                         f"{e['success_count']}/{e['resolved_count']}",e['latency_seconds_total'],e['total_tokens_complete_tasks'],e['model_requests']])+'</tr>' for name,e in groups.items())
    failure_text=''.join('<li>'+esc(f['case_id']+' '+f['type']+'：'+str(f['reason']))+'</li>' for f in data['failure_candidates']) or '<li>未确认模型/工具/API失败候选，不凑足5例。</li>'
    review_note = ''
    score_note = '初始建议分来自冻结评分器；当前建议分/最终分来自所选评分版本。空值表示未确定。原评分始终保留。'
    if manual_review is not None:
        from urllib.parse import quote
        import os
        review_link = quote(Path(os.path.relpath(Path(manual_review).resolve(), dest.resolve())).as_posix())
        review_note = (f"<p>本报告已登记人工判定。<a href='{review_link}'>人工复核记录</a> · "
                       "<a href='../manual_review_cards/product_observations.md'>T12、T15 额外写文件记录</a></p>")
        score_note = '初始建议分取自冻结评分，当前建议分取自离线复评。已人工复核题目的最终分取自人工复核记录。'
    body=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>DeepSeek B 首轮基线</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1400px;margin:32px auto;padding:0 24px;color:#202b33}}h1{{font-size:26px}}h2{{margin-top:32px;font-size:20px}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:9px;border-bottom:1px solid #d8dce0;text-align:left;vertical-align:top}}th{{background:#f3f5f6}}.scroll{{overflow:auto}}pre{{white-space:pre-wrap;background:#f4f6f8;padding:16px}}img{{max-width:100%;height:auto}}details{{border-bottom:1px solid #d8dce0;padding:12px 0}}.lead{{font-size:19px}}small{{color:#52606b}}</style>
<h1>DeepSeek / Prompt B / Python模拟工具：20条任务首轮基线</h1>
<p>{esc(data['config']['experiment_id'])} · {esc(data['config']['started_at'])}</p>
<p class="lead">运行完成 {m['runtime_completed']}/{m['task_count']}；运行异常 {m['runtime_exceptions']}；待复核 {m['pending_review']}。</p>
<p>已确定结果成功率 <b>{percent(m['resolved_success_rate'])}（{m['success_count']}/{m['resolved_count']}）</b>；确定结果覆盖率 {percent(m['resolution_coverage'])}；人工复核覆盖率 {percent(m['human_review_coverage'])}（{m['human_reviewed_count']}/{m['task_count']}）。未复核不冒充成功或失败。</p>
<p>实际模型：{esc(data['config'].get('actual_models'))}；模型请求 {m['model_requests']}/120；完整usage任务 {m['complete_usage_tasks']}/{m['attempted_tasks']}；输入Token {m['prompt_tokens_complete_tasks']}、输出Token {m['completion_tokens_complete_tasks']}、合计 {m['total_tokens_complete_tasks']}；累计任务耗时 {m['latency_seconds_total']} 秒。</p>
<p>成本：null（未配置可靠价格，不估算账单）；每条至多6次请求，每次至多2000输出Token，无SDK重试或计费预检。T13为本轮新运行一次，不计入此前单条验收。</p>
<p><b>只有20条、每条一次，不能声称稳定性已经验证。本轮不比较供应商或Prompt，不是真实MCP实验。</b></p>
<p>评分版本：{esc(data['scores_revision'])}。<a href='../config.json'>配置与冻结哈希</a> · <a href='summary.json'>完整汇总JSON</a> · <a href='tasks.csv'>逐题CSV</a></p>
<h2>三张图</h2><img src='success_rate.png' alt='已确定结果成功率'><img src='latency.png' alt='每题耗时'><img src='failure_types.png' alt='失败类型与待复核分布'>
{review_note}
<h2>逐题状态和评分</h2><p>{score_note}</p><div class='scroll'><table><thead><tr>{''.join('<th>'+s+'</th>' for s in ['任务','类别','运行状态','初始建议分','当前建议分','最终分','复核状态','主分类','原因/证据说明','请求数','耗时秒','Token'])}</tr></thead><tbody>{table}</tbody></table></div>
<h2>类别统计</h2><table><tr>{''.join('<th>'+s+'</th>' for s in ['类别','运行完成','运行异常','待复核','成功/已确定','累计秒','完整Token','请求数'])}</tr>{category_table}</table>
<h2>真实失败候选</h2><p>共 {len(data['failure_candidates'])} 个候选；评分器误判单列：{esc(data['scoring_misjudgments'])}。待复核不是已确认失败。</p><ul>{failure_text}</ul>
<h2>原始回答与证据入口</h2>{details}</html>'''
    (dest/'report.html').write_text(body,encoding='utf-8')
    return dest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment',type=Path,required=True)
    parser.add_argument('--scores-dir',type=Path)
    parser.add_argument('--label',default='report')
    parser.add_argument('--manual-review',type=Path)
    args=parser.parse_args()
    print(make_report(args.experiment,scores_dir=args.scores_dir,label=args.label,manual_review=args.manual_review))


if __name__=='__main__':main()
