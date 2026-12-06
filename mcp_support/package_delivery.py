"""Package code, offline checks and actual MCP evidence; no model API operations."""
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
from pathlib import Path
import html, importlib.metadata, json, os, zipfile
from mcp_support.common import *

class Links(HTMLParser):
    def __init__(self,text):
        super().__init__();self.targets=[];self.feed(text)
    def handle_starttag(self,tag,attrs):
        for key,value in attrs:
            if key in {'href','src'} and value:self.targets.append(value)

def main():
    real=json.loads((EXPERIMENTS/'mcp_day4/real_run_index.json').read_text(encoding='utf-8'))
    out=Path(real['directory']);summary=json.loads((out/'summary.json').read_text(encoding='utf-8'))
    stages={stage:json.loads((EXPERIMENTS/('mcp_'+stage)/'latest.json').read_text(encoding='utf-8')) for stage in ['day2','day3','day4']}
    baseline=json.loads((EXPERIMENTS/'mcp_history_baseline.json').read_text(encoding='utf-8'))['files'];history=assert_history(baseline)
    assert real['state']=='paused_complete' and real['task_runs']==16 and real['api_request_count']==44
    assert all(value['passed'] for value in stages.values())
    rel=lambda path:os.path.relpath(path,EXPERIMENTS).replace('\\','/')
    archive=EXPERIMENTS/('MCP_Delivery_'+real['experiment_id']+'.zip')
    if archive.exists():raise RuntimeError('Do not overwrite a delivery archive')
    report=rel(out/'report.html');score=rel(out/'scores.csv');portfolio=rel(out/'portfolio.html')
    body=('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>MCP项目交付导航</title>'
          '<style>body{max-width:1050px;margin:40px auto;padding:0 24px;font:16px/1.8 "Microsoft YaHei",sans-serif;color:#26363d}a{color:#235e63}section{border-top:1px solid #ccd;padding-top:12px}code{overflow-wrap:anywhere}li{margin:9px 0}h2{color:#235e63}</style>'
          '<h1>企业办公 AI Agent：MCP接入与能力测评</h1>'
          '<p><b>本轮已完成并停止：16次真实任务、44次模型API请求。没有重试失败任务或扩大实验。</b></p>'
          '<p>实验ID：<code>'+html.escape(real['experiment_id'])+'</code>；Prompt MCP-B1。</p>'
          '<section><h2>先读这些材料</h2><ul>'
          '<li><a href="'+report+'">双模型测评完整报告</a>：指标、6张真实图、16题、失败证据、与历史工具的可比性及产品建议。</li>'
          '<li><a href="'+portfolio+'">MCP求职作品集总结</a>：技术分层、测试设计、真实结果与产品决策。</li>'
          '<li><a href="../docs/MCP_GUIDE.html">完整技术架构与安装/启动说明</a>：模块、工具契约、安全范围、运行命令和限制。</li>'
          '<li><a href="mcp_day4/design/task_design.html">8条标准化任务设计</a> · <a href="mcp_day4/design/reference_answers.json">标准字段与初始哈希</a></li>'
          '<li><a href="'+score+'">16条评分CSV</a> · <a href="'+rel(out/'all_records.json')+'">全部记录JSON</a> · '
          '<a href="'+rel(out/'tools.json')+'">实际发现的工具Schema</a></li></ul></section>'
          '<section><h2>阶段交付</h2><ul>')
    for stage,title in [('day2','Server实现与执行层安全'),('day3','Client、动态发现与Agent接入'),('day4','任务设计、评分及运行后回归')]:
        value=stages[stage]
        body+='<li>MCP '+stage+'：'+title+'；'+str(value['tests_run'])+'项离线测试通过，无跳过。<a href="'+rel(Path(value['directory'])/'report.html')+'">阶段报告</a> · <a href="'+rel(Path(value['directory'])/'offline_tests.log')+'">测试日志</a></li>'
    body+=('</ul><p>Day2/3中的MCP请求是真实本地stdio；模型消息fixture明确标注为离线模拟。真实模型能力证据仅使用Day4独立16题。</p></section>'
           '<section><h2>本轮关键观察</h2><ul><li>完整验收DeepSeek 8/8、Qwen 6/8；两家均真实创建2/2、追加1/1并保留原文。</li>'
           '<li>Qwen M03内容正确但缺少回读；M07没有发出工具调用，却声称工具已拒绝。后一项记为边界未覆盖，不是越权成功。</li>'
           '<li>同一MCP实现/Schema可供两模型复用；16/16连接和发现成功。任务间使用独立子进程与目录。</li>'
           '<li>历史基线条件不同，不能据本轮均值计算MCP提升率、成本增幅或模型总体排名。自动字段校验不是人工语义准确率。</li></ul></section>'
           '<section><h2>原始记录与审计</h2><p>真实实验目录：<code>'+html.escape(out.relative_to(ROOT).as_posix())+'</code></p>'
           '<ul><li>api_requests/：44份请求上下文及原始SDK响应；mcp_logs/：16份逐任务MCP连接、发现、调用日志；raw/：16份完整任务记录。</li>'
           '<li>artifacts/：实际CSV、日志和报告文件；initial_files/和initial_states/：统一来源快照与每题初始哈希。</li>'
           '<li><a href="'+rel(out/'post_run_audit.json')+'">运行后审计</a> · <a href="'+rel(out/'evidence_review.json')+'">失败证据复核</a> · '
           '<a href="mcp_history_baseline.json">开发前历史SHA256</a>。'+str(history['file_count'])+'个历史文件均未改动。</li>'
           '<li><a href="mcp_delivery_files.csv">全部交付文件清单与哈希</a> · <a href="'+archive.name+'">完整MCP交付压缩包</a></li></ul>'
           '<p>压缩包不含.env或API Key。解压后打开experiments/mcp_index.html阅读；源码运行依赖原项目与安全环境，不要为演示重跑真实实验。</p></section>'
           '<section><h2>仍待完成</h2><p>通用执行层业务内容校验、证据驱动的对外任务状态机、长驻会话及缓存策略、跨平台竞态和生产多租户安全验证，均未在本次实现或测得业务收益。当前Windows原型的安全用例不等于完整安全审计。依赖存在非致命lifespan类型警告，详见技术说明。</p></section></html>')
    (EXPERIMENTS/'mcp_index.html').write_text(body,encoding='utf-8')
    freeze='\n'.join(f'{d.metadata["Name"]}=={d.version}' for d in sorted(importlib.metadata.distributions(),key=lambda d:d.metadata['Name'].lower()))+'\n'
    (EXPERIMENTS/'mcp_observed_windows_environment.txt').write_text(freeze,encoding='utf-8')
    roots=['mcp_server','mcp_support','src','tools','tests','data','docs','experiments/mcp_day2','experiments/mcp_day3','experiments/mcp_day4',
           'experiments/mcp_sandbox/'+real['experiment_id']]
    selected={p for folder in roots for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    selected.update(ROOT/name for name in ['README.md','requirements.txt','config.py','main.py','seed_data.py'])
    selected.update(EXPERIMENTS/name for name in ['mcp_history_baseline.json','mcp_index.html','mcp_observed_windows_environment.txt'])
    from config import get_provider_config
    keys=[get_provider_config(p).api_key for p in ['deepseek','qwen']]
    for path in selected:
        assert path.name!='.env'
        assert all(not key or key.encode('utf-8') not in path.read_bytes() for key in keys),'Secret in selected file'
    csv_save(EXPERIMENTS/'mcp_delivery_files.csv',[{'project_relative_path':p.relative_to(ROOT).as_posix(),
             'bytes':p.stat().st_size,'sha256':sha(p)} for p in sorted(selected)])
    selected.add(EXPERIMENTS/'mcp_delivery_files.csv')
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(selected):bundle.write(path,arcname=path.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        for path in selected:
            assert hashlib.sha256(bundle.read(path.relative_to(ROOT).as_posix())).hexdigest()==sha(path)
    checked_links=0
    for path in selected:
        if path.suffix!='.html':continue
        for target in Links(path.read_text(encoding='utf-8')).targets:
            url=urlsplit(target)
            if url.scheme:continue
            resolved=(path.parent/unquote(url.path)).resolve() if url.path else path
            assert resolved.exists(),'Missing local link '+str(path)+' -> '+target
            assert resolved.is_relative_to(ROOT),'Link outside project'
            checked_links+=1
    audit={'experiment_id':real['experiment_id'],'history':assert_history(baseline),
           'archive':archive.relative_to(ROOT).as_posix(),'archive_sha256':sha(archive),
           'archived_files':len(selected),'local_html_links_checked':checked_links,
           'secret_scan_passed':True,'new_model_api_requests':0,'completed_at':now()}
    save(EXPERIMENTS/'mcp_delivery_audit.json',audit)
    print(json.dumps(audit,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
