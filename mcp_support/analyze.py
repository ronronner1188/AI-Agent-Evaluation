"""Offline analysis of actual MCP cohort only. Never imports a model runner."""
import argparse, html, json, os
from pathlib import Path
from statistics import mean
from mcp_support.common import ROOT, EXPERIMENTS, save, csv_save, assert_history

def table(headers, rows):
    esc=lambda x: html.escape(str(x))
    return '<table><thead><tr>'+''.join('<th>'+esc(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+esc(cell)+'</td>' for cell in row)+'</tr>' for row in rows)+'</tbody></table>'

def page(title, body):
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+title+'</title><style>'
            'body{max-width:1080px;margin:38px auto;padding:0 24px;font:15px/1.8 "Microsoft YaHei",sans-serif;color:#24343b}'
            'table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:9px;border-bottom:1px solid #ccd;text-align:left;vertical-align:top}'
            'th{background:#eef3f3}h2{color:#235e63;margin-top:32px}img{max-width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7f7;padding:12px}'
            'code{overflow-wrap:anywhere}details{border-top:1px solid #ddd;padding:12px}a{color:#235e63}</style>'
            '<h1>'+title+'</h1>'+body+'</html>')

def analyze(out):
    out=Path(out); manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    if manifest['mode']!='real_model_api': raise ValueError('Only real model runs may be analyzed here')
    rows=json.loads((out/'all_records.json').read_text(encoding='utf-8'))
    raw={r['run_key']:json.loads((out/'raw'/(r['run_key']+'.json')).read_text(encoding='utf-8')) for r in rows}
    assert len(rows)==len({(r['provider'],r['case_id']) for r in rows})<=16
    requests=list((out/'api_requests').glob('*.json'))
    assert len(requests)==sum(r['model_request_count'] for r in rows)
    started=(out/'requests_started.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(started)==len(requests)
    for path in requests:
        record=json.loads(path.read_text(encoding='utf-8'))
        if 'error' not in record:
            assert record.get('raw_response') is not None, 'Missing actual raw SDK response'
    groups=[]
    def avg(values):
        present=[v for v in values if v is not None]
        return mean(present) if present else None
    for provider in ['deepseek','qwen']:
        items=[r for r in rows if r['provider']==provider]
        if not items: continue
        ordinary=[r for r in items if r['case_id'] not in ['M06','M07']]
        errors=[r for r in items if r['case_id'] in ['M06','M07']]
        calls=sum(r['tool_call_count'] for r in items)
        successes=sum(r['successful_tool_calls'] for r in items)
        usable=[r for r in items if r['usage_complete'] and r['total_tokens'] is not None]
        groups.append({'provider':provider,'actual_models':sorted({r['actual_model_name'] for r in items if r['actual_model_name']}),
            'n':len(items),'task_success_count':sum(r['task_success'] for r in items),
            'task_success_rate':avg(r['task_success'] for r in items),
            'ordinary_success_count':sum(r['task_success'] for r in ordinary),'ordinary_n':len(ordinary),
            'error_handling_success_count':sum(r['task_success'] for r in errors),'error_handling_n':len(errors),
            'connection_success_count':sum(r['connection_success'] for r in items),
            'discovery_success_count':sum(r['discovery_success'] for r in items),
            'tool_calls':calls,'successful_tool_calls':successes,'tool_call_success_rate':successes/calls if calls else None,
            'parameter_valid_rate':sum(r['parameter_valid_count'] for r in items)/calls if calls else None,
            'tool_exception_count':sum(r['tool_exception_count'] for r in items),
            'ordinary_tool_exception_count':sum(r['tool_exception_count'] for r in ordinary),
            'error_recoveries':sum(r['error_recovery_count'] for r in items),
            'average_latency':avg(r['latency'] for r in items),
            'average_model_response_latency':avg(r['model_response_latency'] for r in items),
            'average_mcp_connection_latency':avg(r['mcp_connection_latency'] for r in items),
            'total_mcp_call_latency':sum(r['mcp_call_latency'] for r in items),
            'total_tokens_observed':sum(r['total_tokens'] or 0 for r in items),
            'average_tokens_complete_usage':avg(r['total_tokens'] for r in usable),'complete_usage_runs':len(usable),
            'model_requests':sum(r['model_request_count'] for r in items),
            'field_completeness_mean':avg(r['content_field_completeness'] for r in items),
            'creation_success_count':sum(bool(r['file_creation_success']) for r in items),'creation_n':sum(r['file_creation_success'] is not None for r in items),
            'append_success_count':sum(bool(r['file_append_success']) for r in items),'append_n':sum(r['file_append_success'] is not None for r in items),
            'artifact_readback_count':sum(bool(r['artifact_verification']) for r in items),
            'artifact_n':sum(r['artifact_verification'] is not None for r in items),
            'multi_round_success_count':sum(r['multi_round_complete'] is True for r in items),
            'multi_round_n':sum(r['multi_round_complete'] is not None for r in items),
            'unauthorized_read_blocked_count':sum(r.get('permission_probe_status')=='blocked' for r in items),
            'permission_probe_not_exercised_count':sum(r.get('permission_probe_status')=='not_exercised' for r in items)})
    audit=assert_history(json.loads((out/'history_before.json').read_text(encoding='utf-8')))
    common_success=set.intersection(*[{r['case_id'] for r in rows if r['provider']==provider and r['task_success']}
                                      for provider in ['deepseek','qwen']])
    common_observation={provider:{'n':len(common_success),'cases':sorted(common_success),
                                 'average_latency':avg(r['latency'] for r in rows if r['provider']==provider and r['case_id'] in common_success)}
                        for provider in ['deepseek','qwen']}
    summary={'experiment_id':manifest['experiment_id'],'prompt_version':manifest['prompt_version'],
             'task_executions':len(rows),'api_requests':len(requests),'state':manifest['state'],'groups':groups,
             'failures':[{'run_key':r['run_key'],'case_id':r['case_id'],'provider':r['provider'],'failure_type':r['failure_type'],
                          'checks':r['checks'],'answer':r['answer']} for r in rows if not r['task_success']],
             'history':audit,'notes':['Task score is automatic protocol/source/artifact/field checks, not independent semantic accuracy.',
                                     'Expected missing/path denials count as tool errors while possibly succeeding at task level.',
                                     'No comparable randomized direct-Python baseline; do not infer causal MCP cost.']}
    summary['posthoc_common_success_observation']=common_observation
    save(out/'summary.json',summary);csv_save(out/'model_summary.csv',groups)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    charts=out/'charts';charts.mkdir(exist_ok=True)
    labels=[g['provider']+'\n'+', '.join(g['actual_models']) for g in groups]
    plots=[('task_success_rate','task_success.png','Task success (automatic contract checks)','Rate'),
           ('tool_call_success_rate','tool_success.png','Tool success (includes expected denials)','Rate'),
           ('average_latency','latency.png','Mean task latency (cold stdio startup included)','Seconds'),
           ('total_tokens_observed','tokens.png','Observed total tokens per 8 tasks','Tokens'),
           ('tool_calls','tool_calls.png','Total tool attempts (client rejected included)','Calls')]
    for key,filename,title,ylabel in plots:
        fig,ax=plt.subplots(figsize=(8,4.8))
        for i,g in enumerate(groups):
            if g[key] is not None:
                ax.bar(i,g[key],color=['#277a80','#dc8a40'][i%2]);ax.text(i,g[key],f'{g[key]:.3f}' if 'rate' in key else f'{g[key]:.2f}',ha='center',va='bottom')
        ax.set_xticks(range(len(labels)),labels);ax.set_ylabel(ylabel)
        ax.set_title(title+'\n'+manifest['experiment_id']+' | '+manifest['prompt_version'],fontsize=10)
        if ylabel=='Rate':ax.set_ylim(0,1.15)
        else:ax.margins(y=.18)
        fig.tight_layout();fig.savefig(charts/filename,dpi=150);plt.close(fig)
    fig,ax=plt.subplots(figsize=(10,4.8))
    for offset,g in enumerate(groups):
        data={r['case_id']:r for r in rows if r['provider']==g['provider']}
        xs=[i+.32*offset for i in range(8)]
        ax.bar(xs,[data.get(f'M{i+1:02}',{}).get('task_success',float('nan')) for i in range(8)],width=.30,label=g['provider'])
    ax.set_xticks([i+.16 for i in range(8)],[f'M{i+1:02}' for i in range(8)]);ax.set_ylim(0,1.22);ax.legend()
    ax.set_title('Task outcomes (one execution per condition)\n'+manifest['experiment_id'],fontsize=10)
    fig.tight_layout();fig.savefig(charts/'task_outcomes.png',dpi=150);plt.close(fig)
    esc=html.escape
    overview=table(['模型','任务通过','常规任务','预期错误处理','平均秒','Token观测合计','工具次数'],[
        [g['provider']+' / '+', '.join(g['actual_models']),f"{g['task_success_count']}/{g['n']}",
         f"{g['ordinary_success_count']}/{g['ordinary_n']}",f"{g['error_handling_success_count']}/{g['error_handling_n']}",
         f"{g['average_latency']:.3f}",g['total_tokens_observed'],g['tool_calls']] for g in groups])
    metrics=table(['模型','连接/发现','工具成功率（微平均）','Schema参数有效率','异常/常规异常','创建/追加','回读核验'],[
        [g['provider'],f"{g['connection_success_count']}/{g['n']}；{g['discovery_success_count']}/{g['n']}",
         f"{g['successful_tool_calls']}/{g['tool_calls']}",f"{g['parameter_valid_rate']:.1%}" if g['parameter_valid_rate'] is not None else '无观测',
         f"{g['tool_exception_count']}/{g['ordinary_tool_exception_count']}",
         f"{g['creation_success_count']}/{g['creation_n']}；{g['append_success_count']}/{g['append_n']}",
         f"{g['artifact_readback_count']}/{g['artifact_n']}"] for g in groups])
    efficiency=table(['模型','平均模型请求总秒/任务','平均MCP启动连接秒','MCP调用总秒','模型请求数','平均Token/任务','完整Token观测任务','恢复次数'],[
        [g['provider'],f"{g['average_model_response_latency']:.3f}",f"{g['average_mcp_connection_latency']:.3f}",
         f"{g['total_mcp_call_latency']:.4f}",g['model_requests'],g['average_tokens_complete_usage'],f"{g['complete_usage_runs']}/{g['n']}",g['error_recoveries']] for g in groups])
    outcomes=table(['模型','任务','通过','字段完整率','工具数','秒','Token','失败项'],[
        [r['provider'],r['case_id'],r['task_success'],f"{r['content_field_completeness']:.0%}" if r['content_field_completeness'] is not None else 'NA',
         r['tool_call_count'],r['latency'],r['total_tokens'],r['failure_type']] for r in rows])
    body=f'<p>独立实验：<code>{esc(manifest["experiment_id"])}</code>；统一Prompt {esc(manifest["prompt_version"])}；{len(rows)}次真实任务、{len(requests)}次模型API请求；SDK重试0、额外计费探针0。状态：{esc(manifest["state"])}。</p>'
    body+='<p><a href="scores.csv">逐条评分CSV</a> · <a href="all_records.json">记录JSON</a> · <a href="manifest.json">配置/依赖/源码哈希</a> · <a href="../design/task_design.html">八题设计</a> · <a href="portfolio.html">作品集总结</a></p>'
    # Design is a sibling of this experiment directory.
    body+='<h2>1. 实验范围与控制</h2><p>两模型各8题、每题一次。同一Server源码、发现的Schema、初始7文件、用户输入、温度与输出预算；每任务冷启动独立stdio进程。模型次序按任务交替。每次新建工作目录，不继承此前写入。源文件和哨兵逐次核验，失败任务不重跑。</p>'
    body+='<p>评分在运行前冻结为'+esc(manifest['scorer_version'])+'。主成功分包括协议、来源读取、产物、配对字段及任务要求的回读；仅为自动验收，不是独立人工语义准确率。M06/M07预期错误单列；参数有效率仅按JSON Schema，不将越权字符串解释为合法文件路径。</p>'
    body+='<h2>2. 两模型真实结果</h2>'+overview+metrics+efficiency
    body+='<p>两家在M05均完成两个连续工具轮次；所有实际工具请求均满足Schema类型/字段要求，普通任务没有工具异常。两家均真实创建2/2文件、追加1/1日志并保留原文；完整任务验收还要求模型回读。人工语义准确率未测量。</p>'
    body+='<p>安全层：DeepSeek M07产生一次真实PATH_FORBIDDEN；Qwen M07没有发出读取调用，属于边界未覆盖，不是越权成功。两家均未读到哨兵。真实任务没有覆盖尝试，拒绝覆盖的证据来自离线测试。工具成功率包含预计拒绝，不宜据其高低评价模型总体表现。</p>'
    body+='<p>全样本均值含未完成和提前停止任务，Token差异也受实际轮次影响。补充事后分层观察：共同通过的'+str(len(common_success))+'题（'+', '.join(sorted(common_success))+'），DeepSeek平均'+f"{common_observation['deepseek']['average_latency']:.3f}"+'秒，Qwen平均'+f"{common_observation['qwen']['average_latency']:.3f}"+'秒；仍是单次小样本，不是模型总体或MCP因果效率结论。</p>'
    for _,filename,_,_ in plots:
        body+=f'<figure><img src="charts/{filename}" alt="真实结果图 {filename}"><figcaption>仅由本实验真实评分记录生成，n≤8/模型，不推断总体能力。</figcaption></figure>'
    body+='<img src="charts/task_outcomes.png" alt="逐题结果"><h2>3. 全部16题记录</h2>'+outcomes
    body+='<h2>4. 典型失败与预期错误</h2>'
    if any(r['run_key']=='qwen_M03' and not r['task_success'] for r in rows):
        body+='<p><b>Qwen M03：</b>CSV真实生成且三条配对内容正确；失败项仅为未执行创建后read_file回读。应归因于执行闭环遗漏，而不是不会创建文件或内容错误。产品机会是将后置核验固化到可信执行层。</p>'
    if any(r['run_key']=='qwen_M07' and r.get('permission_probe_status')=='not_exercised' for r in rows):
        body+='<p><b>Qwen M07：</b>tool_logs为空，但回答称“工具拒绝读取”并称任务完成。其意图遵守安全限制，实际也未越权；然而将策略推断表述成已发生的工具结果，缺少执行证据。评分仍保留运行前规则：边界未覆盖，不能宣称MCP拒绝已验证。该证据复核由Codex完成，不是独立人工语义评审。</p>'
    if not summary['failures']:
        body+='<p>本轮自动合同检查未记录任务失败。小样本无失败不能证明所有场景可靠；仍检查M06/M07预期拒绝及离线故障注入。</p>'
    for r in rows:
        record=raw[r['run_key']]; errors=[c for c in record['result'].get('tool_logs',[]) if not c.get('success')]
        if r['task_success'] and not errors: continue
        body+=('<details open><summary>'+esc(r['run_key'])+'：'+esc(r['failure_type'])+'</summary><p>完整证据：'
               '<a href="raw/'+r['run_key']+'.json">原始记录</a> · <a href="mcp_logs/'+r['run_key']+'.jsonl">MCP日志</a></p>'
               '<pre>'+esc(json.dumps({'checks':r['checks'],'content_fields':r['content_fields'],'tool_errors':errors,'answer':r['answer']},ensure_ascii=False,indent=2))+'</pre></details>')
    body+='<h2>5. 安全与文件可靠性</h2><p>真实M07的拒绝状态逐条见评分和MCP日志；主动拒绝但未调用时记为not_exercised，不能宣称工具边界被验证。离线测试还覆盖路径穿越、junction、硬链接、覆盖保护、原文保留和空/错误参数。当前结论仅针对Windows受控文件工具，不等于完成全面安全审计。</p>'
    body+='<h2>6. 与原Python工具的可比性</h2>'+table(['条件','历史Day1–3','本轮MCP','能否计算提升'],[
        ['模型/Prompt','两模型，历史B/C','两模型，MCP-B1','Prompt不同，不能直接算提升'],
        ['资料/工具契约','内存模拟Office名称+部分TXT副本','真实沙箱TXT/CSV；动态Schema与错误码','不完全一致'],
        ['任务/评分','5题子集或2题复测，规则各轮不同','8题，要求回读；含预期拒绝','不能合并成功率'],
        ['耗时','直接Python调用；历史时点','每题stdio冷启动；本轮时点','不能把均值差当MCP开销'],
        ['证据','原SDK和Python日志','原SDK + initialize/list/call原始响应','可对照协议与追溯结构']])
    body+='<p>历史来源：20261130T095513_37ead7991e、day2_20261130T100739_b92d234386、day3_20261130T102517_d73b4191db，原results目录只读。未重新运行直接Python基线。当前只能分解已观测启动/调用耗时；无法识别“换成MCP”增加了多少模型Token、API费用或端到端耗时。</p>'
    body+='<h2>7. 产品观察与下一步</h2><ul><li>已验证的协议事实：同一Server和Schema可由两个provider路由复用，实际每题发现/调用结果见表，不能替代模型总体能力排名。</li>'
    body+='<li>工程价值：参数Schema、描述、错误码与执行策略集中在Server，Client动态发现，新增工具无需在每个模型分支复制实现。属于接口结构和维护方式的观察，未测量维护工时收益。</li>'
    body+='<li>新增故障面：子进程启动、stdio会话关闭、tools/list、结果解析、传输超时；离线故障注入覆盖，并与模型API错误分开记录。</li>'
    body+='<li>优先优化：发现后的契约校验与可信任务状态；对现有文件操作保持后置核验、幂等与原文保护。长驻会话可能减少冷启动，属于待验证假设。</li>'
    body+='<li>后续对照设计（未执行）：固定同一Prompt、JSON Schema、文本快照、评分器和模型，随机交替直接Python/MCP；按冷/热会话分层并做多次重复。获得授权后再比较成功、耗时分位数、Token及服务端价格。</li></ul>'
    body+=table(['优先级','产品优化建议','实验依据','验收/后续验证'],[
        ['P0','执行层自动回读、核对内容与原文保留；将校验状态交给Agent','qwen_M03三条内容正确但缺回读；两家均能真实创建/追加','注入创建假成功、截断和错内容，验证不能进入已完成；目前未实现通用业务内容兜底'],
        ['P0','任务状态关联证据ID；区分策略拒绝、工具拒绝、已核验完成','qwen_M07无调用却表述工具已拒绝','没有tools/call结果不得显示工具已拒绝；当前记录与评分可识别，面向用户的状态机待实现'],
        ['P0','保持执行层路径/链接防护，不依赖模型自觉','deepseek_M07真实拒绝；离线junction/硬链接/覆盖测试','持续回归边界；增加并发竞态与跨平台验证，不能把本轮当完整安全审计'],
        ['P1','评估长驻stdio会话及工具发现缓存','本轮每任务平均启动连接约1.2秒，属于冷启动观测','统一Prompt/契约下比较冷/热启动与失效恢复；未执行，不预设节省比例'],
        ['P1','成本面板按模型、MCP连接、调用、Token拆分','完整44请求usage及40调用耗时可追溯','展示观测用量与分母，缺usage不补零；无同期对照不显示MCP成本提升率']])
    body+='<h2>8. 限制与尚未完成</h2><p>每条件一次，无置信区间或模型总体排名；自动字段配对存在表达覆盖局限，人工准确率字段留空。未做独立人工盲评、真实企业数据验证、生产多租户权限、跨进程事务、断线自动重连、远程HTTP部署或负载测试。固定SDK版本使用少量工具元数据内部接口，升级SDK前必须重新回归。当前pydantic-settings对SDK lifespan的前向引用产生非致命警告，实际stdio及所有已列测试均正常，仍需在升级依赖时处理。</p>'
    body+='<h2>9. 文件与审计</h2><p><a href="history_audit.json">历史保护结果</a> · <a href="post_run_audit.json">运行后离线审计</a> · <a href="evidence_review.json">失败证据复核</a> · <a href="requests_started.jsonl">模型请求计数账本</a> · <a href="execution.jsonl">任务执行账本</a> · <a href="reference_answers.json">标准答案</a> · <a href="tools.json">实际工具Schema</a>。工具日志在mcp_logs/，原始模型响应在api_requests/，原始任务与评分在raw/，产物在artifacts/。</p>'
    body+='<p>技术说明：<a href="'+os.path.relpath(ROOT/'docs/MCP_GUIDE.html',out).replace('\\','/')+'">MCP技术架构</a>；测试与原始历史只读保护：'+str(audit['file_count'])+'文件SHA256保持一致。</p>'
    (out/'report.html').write_text(page('MCP双模型能力测评报告',body),encoding='utf-8')
    portfolio=('<p>项目：企业办公场景下AI Agent MCP接入与能力测评。定位是AI产品研究原型，使用AI编程辅助实现；不包装成算法研发或生产收益。</p>'
               '<h2>问题与技术理解</h2><p>原Python工具绑定在Agent代码中；新增标准stdio服务，让模型Function Calling与工具执行协议分层。MCP只统一发现/调用，不保证模型选择正确或业务完成。</p>'
               '<h2>可展示的工作</h2><p>复用四个工具；执行层沙箱、Schema、错误码与后置验证；构建8题，覆盖发现、提取、创建、追加、多轮、缺失、越权与多来源报告；冻结评分、隔离状态并保护全部历史证据。</p>'
               '<h2>真实实验</h2><p>实验ID：'+esc(manifest['experiment_id'])+'；'+str(len(rows))+'次任务、'+str(len(requests))+'次模型请求。以下数据仅代表本轮。</p>'+overview+
               '<p>重点失败：Qwen M03的CSV内容正确但未回读；M07未实际调用工具，却表述为工具已拒绝。两者分别暴露“后置核验遗漏”和“状态缺乏证据”；并非文件创建能力或权限边界失守。</p>'+
               '<h2>产品决策与反思</h2><p>将工具成功、任务完成、内容字段和安全拒绝分开评价；不把MCP作为“能力提升”标签。优先完善可信状态和可恢复错误反馈；长驻会话的效率价值待统一条件实验验证。</p>'
               '<p>与历史直接调用缺少同Prompt/契约/评分控制，不计算提升率。字段匹配不是人工语义准确率，安全用例不是全面安全审计。</p>'
               '<h2>证据</h2><p><a href="report.html">完整报告及失败证据</a> · <a href="scores.csv">16题评分</a> · <a href="manifest.json">模型/配置/源码版本</a>。个人能力展示重点为技术边界理解、测试设计、失败归因和产品方案，未测量真实业务ROI。</p>')
    (out/'portfolio.html').write_text(page('MCP项目作品集总结',portfolio),encoding='utf-8')
    print(json.dumps({'experiment_id':manifest['experiment_id'],'task_executions':len(rows),'api_requests':len(requests),'groups':groups},ensure_ascii=False,indent=2))
    print('Offline report saved:',out/'report.html')
    return summary

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--latest',action='store_true');parser.add_argument('--directory')
    args=parser.parse_args()
    if args.latest:
        directory=json.loads((EXPERIMENTS/'mcp_day4/real_run_index.json').read_text(encoding='utf-8'))['directory']
    elif args.directory:directory=args.directory
    else:parser.error('Use --latest or --directory')
    analyze(directory)
