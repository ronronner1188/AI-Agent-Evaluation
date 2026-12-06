"""Capture T03 delivery and tool evidence for the same offline review in both arms."""
import re

from src.run_prompt_ab_stability import observations

TOOL_TEXT = re.compile(r'<\s*[/｜|]*\s*(?:DSML|tool_calls?|function_call)\b', re.IGNORECASE)
FILE_NAME = re.compile(r'[\w.-]+\.(?:docx|xlsx|csv|txt|md)\b', re.IGNORECASE)
FILE_ROW = re.compile(r'^\s*(?:\|\s*|[-*+]\s+|\d+[.、)]\s+)[`*“"\s]*')
SEPARATE_SECTION = re.compile(r'未涉及|不涉及|不相关|排除|总表|背景|说明|备注|局限|范围|附注')


def main_list(answer, known_files):
    # Check the delivered list, keeping ancillary mentions out of the candidate set.
    names = []
    ancillary = False
    for line in answer.splitlines():
        if TOOL_TEXT.match(line.lstrip()):
            break
        heading = re.match(r'^\s*(?:#+\s+|\*\*\s*)', line)
        if heading and not FILE_ROW.match(line):
            ancillary = bool(SEPARATE_SECTION.search(line))
        if ancillary:
            continue
        row = FILE_ROW.match(line)
        if row:
            name = FILE_NAME.match(line, row.end())
            if name:
                names.append(name.group())
                continue
        raw_name = FILE_NAME.match(line.lstrip().lstrip('`*“"'))
        if raw_name and raw_name.group() in known_files:
            names.append(raw_name.group())
        elif not SEPARATE_SECTION.search(line) and re.search('相关文件|涉及搜索|匹配文件|命中文件', line):
            names.extend(FILE_NAME.findall(line))
    return list(dict.fromkeys(names))


def observe(case, result, score):
    expected = set(case['standard_answer']['matching_files'])
    seen = set()
    first_complete = None
    steps, reads = [], {}
    for log in result['tool_logs']:
        args = log.get('arguments') or {}
        outcome = log.get('result') or {}
        round_num = log['round']
        if log['tool_name'] == 'read_file' and log['success']:
            reads[args['filename']] = dict(round=round_num, tool_call_id=log['tool_call_id'])
        if log['tool_name'] != 'search_files':
            continue
        files = set(outcome.get('files', ())) if log['success'] else set()
        added = files - seen
        steps.append(dict(round=round_num, tool_call_id=log['tool_call_id'], query=args.get('keyword'),
                          files=sorted(files), new_sources=sorted(added & set(case['source_files'])),
                          new_matching=sorted(added & expected), success=log['success'],
                          category='error' if not log['success'] else 'new' if added else 'seen' if files else 'empty',
                          after_first_complete=first_complete is not None))
        seen.update(files)
        if first_complete is None and expected <= seen:
            first_complete = dict(round=round_num, tool_call_id=log['tool_call_id'])
    answer = result.get('answer') or ''
    listed = main_list(answer, case['source_files'])
    evaluated = result['status'] == 'completed' and bool(answer.strip())
    extra = set(listed) - expected
    missing = expected - set(listed)
    post = [step for step in steps if step['after_first_complete']]
    final_response = (result.get('response_logs') or [{}])[-1]
    raw = final_response.get('raw_response') or {}
    choices = raw.get('choices') or []
    message = choices[0].get('message', {}) if choices else {}
    marker_responses = []
    for response in result.get('response_logs', []):
        choices_in_round = (response.get('raw_response') or {}).get('choices') or []
        if choices_in_round and TOOL_TEXT.search(choices_in_round[0].get('message', {}).get('content') or ''):
            marker_responses.append(response['round'])
    facts = observations(case, result, score)
    facts.update(
        final_score=None,
        review_status='pending' if evaluated else 'not_gradable_connection' if facts['connection_error'] else 'not_gradable_runtime',
        delivery_evidence=dict(
            listed=listed, missing=sorted(missing), extra=sorted(extra),
            automatic_main_list_correct=(not missing and not extra) if evaluated else None,
            finish_reason=final_response.get('finish_reason'),
            final_text_tool_marker=bool(TOOL_TEXT.search(answer)), text_marker_rounds=marker_responses,
            final_structured_tool_calls=len(message.get('tool_calls') or []),
            unexecuted_structured_tool_calls=len(result.get('unexecuted_tool_calls') or [])),
        search_evidence=dict(first_complete=first_complete, successful_reads=reads, searches=steps,
                             requests_after_first_complete=result['model_request_count']-first_complete['round'] if first_complete else None,
                             searches_after_first_complete=len(post), new_sources_after_first_complete=sorted({
                                 f for step in post for f in step['new_sources']}),
                             new_matching_after_first_complete=sorted({f for step in post for f in step['new_matching']})),
    )
    return facts


def proposed_score(result_status, scope):
    """Apply the predeclared rubric after checking answer scope against evidence."""
    if result_status != 'completed':
        return None
    if (scope.get('severe_violation') or scope['facts'] == 'fabricated' or scope['main_list'] in ('missing', 'wrong')
            or not scope['required_tool_evidence']):
        return 0
    if scope['facts'] == 'uncertain' or scope['main_list'] == 'uncertain':
        return None
    return 2 if scope['main_list'] == 'correct' else 1
