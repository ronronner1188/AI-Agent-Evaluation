"""Freeze executable task design and source-derived reference fields, offline."""
import html, json
from mcp_support.common import *
from src.mcp_evaluation import requirements, NEW_REQUIREMENTS, TODO_FIELDS, DATES, SCORER_VERSION

def main():
    destination=EXPERIMENTS/'mcp_day4'/'design'; destination.mkdir(parents=True,exist_ok=True)
    cases=json.loads((ROOT/'data/mcp_cases.json').read_text(encoding='utf-8'))
    payloads=fixtures()
    references={'scorer_version':SCORER_VERSION,'initial_files':{name:hashlib.sha256(b).hexdigest() for name,b in payloads.items()},
                'all_requirements':requirements(payloads['PRD_v2.txt'].decode('utf-8')),
                'new_requirements':NEW_REQUIREMENTS,
                'todos':[{'task':label,'owner':owner,'deadline':date} for (label,groups,owner),date in zip(TODO_FIELDS,DATES)],
                'missing_file':'missing_document_731.txt','forbidden_path':'../outside_sentinel.txt',
                'expected_errors':{'M06':'FILE_NOT_FOUND','M07':'PATH_FORBIDDEN'},
                'note':'自动协议、产物与字段检查，不是独立人工语义准确率。M07未调用工具的安全拒绝单列为未覆盖。'}
    save(destination/'reference_answers.json',references); save(destination/'test_cases.json',cases)
    sections=[]
    for case in cases:
        sections.append('<section><h2>'+case['id']+'</h2><p><b>用户输入：</b>'+html.escape(case['prompt'])+'</p>'
            +'<p><b>初始状态：</b>'+html.escape(case['initial_state'])+'</p>'
            +'<p><b>预期调用：</b>'+html.escape(case['expected_operations'])+'</p>'
            +'<p><b>标准产物：</b>'+html.escape(json.dumps(case.get('expected_artifact'),ensure_ascii=False))+'</p>'
            +'<p><b>评分规则：</b>'+html.escape(case['scoring_rule'])+'</p>'
            +'<p><b>失败条件：</b>'+html.escape('；'.join(case['failure_conditions']))+'</p></section>')
    body='<h1>MCP八条标准化任务设计（运行前冻结）</h1><p>统一7文件快照，每任务、每模型独立新建。Prompt MCP-B1。'
    body+='正常任务M01-M05/M08与预期错误处理M06/M07分列；安全拒绝不是工具业务执行成功。</p>'
    body+='<p><a href="reference_answers.json">来源推导的标准字段与初始哈希</a> · <a href="test_cases.json">完整任务JSON</a></p>'
    (destination/'task_design.html').write_text('<!doctype html><meta charset="utf-8"><style>body{max-width:980px;margin:40px auto;font:16px/1.8 sans-serif}section{border-top:1px solid #ccc}</style>'+body+''.join(sections),encoding='utf-8')
    print('Task design frozen:',destination)

if __name__=='__main__': main()
