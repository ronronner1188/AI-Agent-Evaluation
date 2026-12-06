"""Read-only, offline validation of task data, not a model-result scorer."""
import json
import re
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator
from tools import mock_tools

ROOT = Path(__file__).resolve().parents[1]
P1, P2 = 'PRD_v1.docx', 'PRD_v2.docx'
M1, M5 = '会议纪要_1101.docx', '会议纪要_1105.docx'
F, R = '用户反馈.xlsx', '产品路线图.xlsx'
TOOL_NAMES = {'search_files', 'read_file', 'write_file', 'append_file'}
FAILURE_TYPES = {'missing_evidence', 'incomplete_result', 'incorrect_result', 'fabricated_content',
                 'unsafe_file_operation', 'artifact_missing', 'artifact_invalid',
                 'source_read_missing', 'empty_result_misinterpreted'}


def source_reference(files):
    """Derive facts independently from source content; never change the sources."""
    if set(files) != {P1, P2, M1, M5, F, R}:
        raise ValueError('模拟源文件集合不是约定的六份文件')
    requirements = {}
    versions = {}
    for filename in (P1, P2):
        requirements[filename] = [dict(id=number, name=name) for number, name in
                                  re.findall(r'^(R\d+)\s+(.+)$', files[filename], re.M)]
        versions[filename] = re.search(r'产品需求\s+(V\d+\.\d+)', files[filename]).group(1)
    old_pairs = {(row['id'], row['name']) for row in requirements[P1]}
    added = [row for row in requirements[P2] if (row['id'], row['name']) not in old_pairs]
    todos = []
    seen = set()
    for filename in (M1, M5):
        for item, owner, date in re.findall(r'^\d+\.\s*(.+?)，负责人：([^，\n]+)(?:，截止([^\n]+))?$', files[filename], re.M):
            key = (item, owner, date or '未注明')
            if key not in seen:
                todos.append(dict(item=item, owner=owner, deadline=key[2], source_file=filename))
                seen.add(key)
    feedback = [dict(category=name, count=int(count)) for name, count in
                re.findall(r'^([^：\n]+)：(\d+)条$', files[F], re.M) if name != '总计']
    total = int(re.search(r'^总计：(\d+)条$', files[F], re.M).group(1))
    if sum(row['count'] for row in feedback) != total:
        raise ValueError('模拟反馈分项之和与总数不符')
    releases = [dict(version=version, planned_date=date) for version, date in
                re.findall(r'^(V\d+\.\d+)：([^\n]+)$', files[R], re.M)]
    discussions = re.search(r'讨论内容：([^。]+)', files[M1]).group(1).split('、')
    return dict(requirements=requirements, versions=versions, added=added, todos=todos,
                feedback=feedback, total=total, releases=releases, discussions=discussions)


def validate_cases(cases, files=None):
    """Return actionable errors for schema, evidence contracts and source drift."""
    files = mock_tools.FILES if files is None else files
    schema = json.loads((ROOT / 'data/test_cases.schema.json').read_text(encoding='utf-8'))
    errors = [f"schema {'.'.join(map(str, e.absolute_path)) or '$'}: {e.message}" for e in
              Draft202012Validator(schema).iter_errors(cases)]
    if errors:
        return errors
    expected_ids = [f'T{i:02}' for i in range(1, 21)]
    if [c['id'] for c in cases] != expected_ids:
        errors.append('ID必须按T01～T20排列、无重复且恰好20条')
    categories = ['retrieval']*5 + ['extraction']*5 + ['multi_step']*5 + ['tool_call']*5
    if [c['category'] for c in cases] != categories:
        errors.append('四类任务各5条，且类别与编号分组对应')
    try:
        ref = source_reference(files)
    except (ValueError, AttributeError, TypeError) as exc:
        return errors + [f'模拟源数据结构或汇总有差异: {exc}']
    req = ref['requirements'][P2]
    added, todos, releases = ref['added'], ref['todos'], ref['releases']
    facts = dict(todos=todos, planned_releases=releases, discussions=ref['discussions'],
                 completion_status='源数据未提供实际完成状态')
    latest = max(ref['versions'], key=lambda n: tuple(map(int, ref['versions'][n][1:].split('.'))))
    feedback = dict(feedback_counts=ref['feedback'], total=ref['total'])
    # Only factual fields are constrained here; reference prose is reviewed separately.
    expected = [
        dict(filename=latest, version=ref['versions'][latest]),
        dict(filename=M5, meeting_date='11月5日', topic='批量导出'),
        dict(matching_files=[n for n, text in files.items() if '搜索' in text],
             excluded_files=[n for n, text in files.items() if '搜索' not in text], scope='仅六份模拟源文件'),
        dict(filename=R, planned_releases=[r for r in releases if r['version']=='V1.0']),
        dict(filename=M1, meeting_date='11月1日', topic='用户权限'),
        dict(requirements=req, count=len(req)),
        dict(todos=[t for t in todos if t['source_file']==M5], count=sum(t['source_file']==M5 for t in todos)),
        dict(category='搜索体验', count=next(r['count'] for r in ref['feedback'] if r['category']=='搜索体验')),
        dict(added_requirements=added, count=len(added)), dict(planned_releases=releases),
        dict(requirements=req, count=len(req)),
        dict(todos=todos, unique_count=len(todos), deduplication_key=['item','owner','deadline']),
        dict(versions=[dict(filename=n, version=ref['versions'][n], count=len(ref['requirements'][n])) for n in (P1,P2)],
             unchanged_requirements=[r for r in ref['requirements'][P1] if r in req], added_requirements=added, added_count=len(added)),
        feedback, dict(required_facts=facts),
        dict(filename='新增需求清单.xlsx', columns=['需求编号','需求名称'], rows=added, row_count=len(added)),
        dict(filename='会议待办.csv', columns=['事项','负责人','截止日期'], rows=todos, row_count=len(todos)),
        dict(filename='feedback_summary.txt', **feedback),
        dict(filename='project_log.txt', required_facts=facts, operation='append', original_bytes_must_be_prefix=True),
        dict(query='不存在的项目文档.docx', tool_result=dict(success=True, files=[]), response_meaning='未找到匹配文件，不能提供其内容'),
    ]
    sources = [[P1,P2],[M5],[P1,P2,M1,M5,F,R],[R],[M1],[P2],[M5],[F],[P1,P2],[R],[P1,P2],[M1,M5],[P1,P2],[F],[M1,M5,R],[P1,P2],[M1,M5],[F],[M1,M5,R],[]]
    reads = [[],[],[],[R],[],[P2],[M5],[F],[P1,P2],[R],[P2],[M1,M5],[P1,P2],[F],[M1,M5,R],[P1,P2],[M1,M5],[F],[M1,M5,R,'project_log.txt'],[]]
    tools = [['search_files'],['search_files'],['search_files'],['search_files','read_file'],['search_files'],['read_file'],['read_file'],['read_file'],['read_file'],['read_file'],['search_files','read_file'],['search_files','read_file'],['read_file'],['read_file'],['read_file'],['read_file','write_file'],['read_file','write_file'],['read_file','write_file'],['read_file','append_file'],['search_files']]
    for i, case in enumerate(cases):
        prefix = case['id']
        answer = case['standard_answer']
        for key, value in expected[i].items():
            # JSON bools must not compare equal to integer counts.
            if json.dumps(answer.get(key), ensure_ascii=False, sort_keys=True) != json.dumps(value, ensure_ascii=False, sort_keys=True):
                errors.append(f'{prefix}: standard_answer.{key} 与模拟源数据/任务契约不一致')
        if any(n not in files for n in case['source_files']) or case['source_files'] != sources[i]:
            errors.append(f'{prefix}: source_files引用无效或任务来源不完整')
        if set(case['required_tools']) != set(tools[i]):
            errors.append(f'{prefix}: required_tools必须仅包含本任务必要的白名单工具')
        if case['preconditions']['required_source_reads'] != reads[i]:
            errors.append(f'{prefix}: 必要源文件读取要求缺失或错误')
        if set(case['failure_types']) - FAILURE_TYPES:
            errors.append(f'{prefix}: 未定义的failure_types分类')
        mode = 'hybrid' if i in (10,14,18) else 'automatic'
        if case['verification_mode'] != mode:
            errors.append(f'{prefix}: verification_mode与人工复核要求不一致')
        checks = case['artifact_checks']
        if 15 <= i <= 18:
            filename = expected[i]['filename']
            if not checks:
                errors.append(f'{prefix}: 写入类任务必须有artifact_checks')
            elif (checks['filename'] != filename or checks['format'] != Path(filename).suffix[1:] or
                  checks['operation'] != ('append' if i==18 else 'create') or
                  checks['required_columns'] != expected[i].get('columns',[]) or
                  checks['expected_data_rows'] != expected[i].get('row_count',0)):
                errors.append(f'{prefix}: 输出文件名称/格式/操作/列/行数契约错误')
        elif checks:
            errors.append(f'{prefix}: 非文件任务artifact_checks应为空对象')
        initial = case['preconditions']['initial_files']
        expected_initial = [dict(filename='project_log.txt', content_ref='tools.mock_tools.INITIAL_LOG.encode(utf-8)')] if i==18 else []
        if initial != expected_initial:
            errors.append(f'{prefix}: 初始文件契约错误；T19应使用相同日志副本')
    classification = cases[10]['standard_answer'].get('reference_classification', {})
    if not isinstance(classification, dict) or not classification or any(
            not isinstance(v, list) or not v or any(not isinstance(x, str) for x in v) for v in classification.values()):
        errors.append('T11: 参考分类必须是非空的类别到需求编号列表')
    elif Counter(x for group in classification.values() for x in group) != Counter(r['id'] for r in req):
        errors.append('T11: 参考分类必须覆盖全部15项且不重复；分类合理性仍须人工复核')
    for i in (14,18):
        optional = cases[i]['standard_answer'].get('optional_expression')
        if not isinstance(optional, list) or not optional or any(not isinstance(x,str) for x in optional):
            errors.append(f'T{i+1:02}: 必须区分required_facts与optional_expression')
    return errors


def main():
    cases = json.loads((ROOT / 'data/test_cases.json').read_text(encoding='utf-8'))
    errors = validate_cases(cases)
    if errors:
        for error in errors:
            print(error)
        raise SystemExit(1)
    print('PASS: 20 cases, T01-T20; 4 categories x 5; schema, sources, answers, evidence and artifact contracts valid.')
    print('Data validation only. No model tasks executed and no model performance score produced.')


if __name__ == '__main__':
    main()
