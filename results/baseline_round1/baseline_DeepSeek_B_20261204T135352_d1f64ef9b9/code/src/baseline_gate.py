"""Mandatory, zero-API T13 scoring gate before the first-round baseline."""
import json
from config import ROOT
from src.evaluation import evaluate_case
from tools import mock_tools


def t13_gate():
    case=next(c for c in json.loads((ROOT/'data/test_cases.json').read_text(encoding='utf-8')) if c['id']=='T13')
    logs=[dict(tool_name='read_file',arguments=dict(filename=n),success=True,result=mock_tools.read_file(n))
          for n in case['source_files']]
    rows='R13 批量导出\nR14 高级搜索筛选\nR15 异常操作提示'
    outcomes=[]
    def check(label,text,expected):
        score=evaluate_case(case,dict(status='completed',answer=text,tool_logs=logs))
        valid=(score['final_score']==expected) if expected in (0,1,2) else (score['final_score'] is None and score['review_status']=='pending')
        outcomes.append(dict(check=label,passed=valid,automatic_suggested_score=score['automatic_suggested_score'],
                             final_score=score['final_score'],review_status=score['review_status']))
    for unit in ('项','条'):
        prefix=f'PRD_v1.docx：12{unit}\nPRD_v2.docx：15{unit}\n新增需求（3{unit}）\n'
        check('correct_'+unit,prefix+rows+'\n原有R01～R12保留。',2)
        check('old_item_in_new_'+unit,prefix+'R01 用户登录\n'+rows+'\n原有需求保留。',0)
        check('missing_new_'+unit,prefix+rows.replace('\nR15 异常操作提示','')+'\n原有需求保留。',1)
        check('swapped_names_'+unit,prefix+rows.replace('R14 高级搜索筛选','R14 批量导出')+'\n原有需求保留。',0)
    check('no_heading_retained_range','PRD_v1.docx：12项\nPRD_v2.docx：15项\n'+rows+'\n原有R01～R12保留。',2)
    check('ambiguous_language','PRD_v1.docx：12项\nPRD_v2.docx：15项\n新增能力为导出、筛选和提示，编号映射未说明。\n原有需求保留。',None)
    if not all(o['passed'] for o in outcomes):
        raise ValueError('T13 offline scoring gate failed: '+json.dumps(outcomes,ensure_ascii=False))
    return outcomes
