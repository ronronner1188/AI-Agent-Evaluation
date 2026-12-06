"""Conservative deterministic checks, with unresolved language left for human review.

These checks verify observable records; they do not attest that supplied logs are authentic
or exhaustively detect hallucinations. Snapshots are captured at scoring time.
"""
import csv
import hashlib
import io
import re
import unicodedata
from pathlib import Path
from datetime import datetime, timezone

from config import redact
from tools import mock_tools
from src.tool_audit import audit_calls

SCORING_REVISION = 'step7_revision3_table_fields'


def norm(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value))).casefold()


def segments(text):
    return [s for s in re.split(r'[\n；;。]+', text) if s.strip()]


def todo_records(text, rows):
    table=[line for line in text.splitlines() if line.strip().startswith('|') and
           any(norm(row['item']) in norm(line) for row in rows)]
    return table or segments(text)


def table_cells(line):
    return [cell.strip(' \t*`') for cell in line.strip().strip('|').split('|')]


def todo_date_cells(text, rows):
    """Use the named date column in a table, even if the row also cites a meeting date."""
    dates = {row['item']: [] for row in rows}
    item_column = date_column = None
    for line in text.splitlines():
        if not line.lstrip().startswith('|'):
            item_column = date_column = None
            continue
        cells = table_cells(line)
        titles = [norm(cell) for cell in cells]
        if '截止日期' in titles:
            item_column = next((i for i, title in enumerate(titles) if title in {'待办事项', '事项', '待办'}), None)
            date_column = titles.index('截止日期')
            continue
        if item_column is None or len(cells) <= max(item_column, date_column):
            continue
        for item, records in dates.items():
            if norm(item) == norm(cells[item_column]):
                records.append((cells[date_column], line))
    return dates


def version_table_fields(text, row):
    """Return explicit version and count cells under a PRD filename header."""
    column = None
    found = {'version': [], 'count': []}
    for line in text.splitlines():
        if not line.lstrip().startswith('|'):
            column = None
            continue
        cells = table_cells(line)
        if row['filename'] in cells:
            column = cells.index(row['filename'])
            continue
        if column is None or column >= len(cells):
            continue
        if cells[0] in {'版本', '版本号'}:
            found['version'].append((cells[column], line))
        elif cells[0] in {'需求数量', '需求数', '数量'}:
            found['count'].append((cells[column], line))
    return found


class Facts:
    def __init__(self):
        self.checks = []

    def add(self, key, status, evidence=''):
        self.checks.append(dict(field=key, status=status, evidence=evidence))

    def pair(self, key, text, anchor, expected, alternatives=()):
        """Limit values to the same logical row, never to the whole answer."""
        rows = [r for r in segments(text) if norm(anchor) in norm(r)]
        if not rows:
            self.add(key, 'missing')
        elif any(norm(expected) in norm(r) for r in rows):
            # Contradictory rows are errors even if another row contains the right pair.
            wrong = [r for r in rows if any(norm(v) in norm(r) for v in alternatives if v != expected)]
            self.add(key, 'unresolved' if wrong else 'correct', wrong or rows)
        else:
            wrong = [r for r in rows if any(norm(v) in norm(r) for v in alternatives if v != expected)]
            self.add(key, 'incorrect' if wrong else 'unresolved', rows)

    def requirements(self, text, rows):
        records=[]
        in_note=False
        for raw in text.splitlines():
            line=re.sub(r'\*\*|`','',raw).strip()
            if re.match(r'^(?:#+\s*)?(?:说明|分组说明|版本判定依据|提示)',line):
                in_note=True
            elif line.startswith('#'):
                in_note=False
            if in_note:
                continue
            cells=[cell.strip() for cell in line.strip('|').split('|')]
            cell_ids=[i for i,cell in enumerate(cells) if re.fullmatch(r'R\d{2}',cell,re.I)]
            if '|' in line and len(cell_ids)==1 and cell_ids[0]+1<len(cells):
                i=cell_ids[0];records.append(cells[i]+' '+cells[i+1])
            else:
                match=re.match(r'^(?:[-*•]\s*|\d+[.、)]\s*)?(R\d{2})(?!\d)\s*[:：|、.\s-]+(.+)$',line,re.I)
                if match:
                    records.append(match.group(1)+' '+match.group(2))
        if records:
            text='\n'.join(records)
        elif text.strip():
            self.add('requirement_record_boundaries','unresolved',text)
        parts = re.split(r'(?=\bR\d{2}\b)', text, flags=re.I)
        for row in rows:
            candidates = [p for p in parts if re.match(row['id'] + r'\b', p, re.I)]
            good = [p for p in candidates if norm(row['name']) in norm(p)]
            wrong = [p for p in candidates if any(norm(r['name']) in norm(p) for r in rows if r['id'] != row['id'])
                     and norm(row['name']) not in norm(p)]
            self.add(row['id'], 'incorrect' if wrong else 'correct' if good else 'unresolved' if candidates else 'missing', candidates)
        ids = re.findall(r'\bR\d{2}\b', text, re.I)
        extras = set(i.upper() for i in ids) - {r['id'] for r in rows}
        if extras:
            self.add('unexpected_requirement_ids', 'incorrect', sorted(extras))
        if len(ids) != len(set(i.upper() for i in ids)):
            self.add('duplicate_requirement_ids', 'incorrect', ids)

    def todos(self, text, rows):
        table_dates = todo_date_cells(text, rows)
        text='\n'.join(todo_records(text,rows))
        for row in rows:
            self.pair(row['item'] + ':owner', text, row['item'], row['owner'],
                      ['产品经理','开发工程师','设计师','测试工程师'])
            candidates = [s for s in segments(text) if norm(row['item']) in norm(s)]
            date_cells = table_dates[row['item']]
            labeled = [d for s in candidates for d in re.findall(r'(?:截止(?:日期|时间)?|期限)\s*[:：]?\s*(未注明|\d+月\d+日)',s)]
            dates = ([d for value, _ in date_cells for d in re.findall(r'未注明|\d+月\d+日', value)] if date_cells
                     else labeled or [d for s in candidates for d in re.findall(r'\d+月\d+日', s)])
            if date_cells:
                candidates = [line for _, line in date_cells]
            if not labeled and len(set(dates)) > 1:
                self.add(row['item'] + ':deadline', 'unresolved', candidates)
                continue
            if dates and any(d != row['deadline'] for d in dates):
                self.add(row['item'] + ':deadline', 'incorrect', candidates)
            elif row['deadline'] == '未注明':
                missing_marked = '未注明' in dates if date_cells else any('未注明' in s for s in candidates)
                self.add(row['item'] + ':deadline', 'correct' if missing_marked else 'missing', candidates)
            else:
                self.add(row['item'] + ':deadline', 'correct' if row['deadline'] in dates else 'missing', candidates)

    def releases(self, text, rows):
        parts = re.split(r'(?=V\d+\.\d+)', text, flags=re.I)
        for row in rows:
            candidates = [p.split('\n',1)[0] for p in parts if re.match(re.escape(row['version']) + r'(?!\d)', p, re.I)]
            dates = [d for p in candidates for d in re.findall(r'\d+月\d+日', p)]
            self.add(row['version'] + ':date', 'incorrect' if any(d != row['planned_date'] for d in dates)
                     else 'correct' if row['planned_date'] in dates else 'unresolved' if candidates else 'missing', candidates)

    def counts(self, text, rows, total=None):
        anchors = [r['category'] for r in rows] + ['总计','总数','合计','总共']
        pattern = '|'.join(map(re.escape, sorted(anchors, key=len, reverse=True)))
        parts = re.split('(?=' + pattern + ')', text)
        for row in rows + ([dict(category='总计', count=total)] if total is not None else []):
            labels = ['总计','总数','合计','总共'] if row['category']=='总计' else [row['category']]
            candidate_parts = parts
            if row['category']=='总计':
                quantity = re.compile(r'^(?:总计|总数|合计|总共)(?:核对)?[ *`：:，,]*(?:为|是)?[ *`：:]*(?=[0-9])')
                candidate_parts = [part for line in text.splitlines()
                                   for part in re.split('(?=' + pattern + ')', line) if quantity.match(part)]
            candidates = [p for p in candidate_parts if any(p.startswith(label) for label in labels)]
            table=[line for line in text.splitlines() if line.strip().startswith('|') and
                   any(norm(label)==norm(cell) for cell in line.strip('| ').split('|') for label in labels)]
            if table:
                candidates=table
            numbers=[]
            for candidate in candidates:
                value=candidate.split('=',1)[1] if row['category']=='总计' and '=' in candidate else candidate
                match=re.search(r'\d+',value)
                if match:numbers.append(int(match.group()))
            self.add(row['category'] + ':count', 'incorrect' if any(n != row['count'] for n in numbers)
                     else 'correct' if row['count'] in numbers else 'missing', candidates)


def content_facts(case, text):
    facts = Facts()
    a, cid = case['standard_answer'], case['id']
    if cid in {'T01','T02','T05'}:
        found = a['filename'] in text or Path(a['filename']).stem in text
        facts.add('filename', 'correct' if found else 'missing', text)
        if found and re.search(r'(?:不是|并非|排除|未找到).{0,12}' + re.escape(Path(a['filename']).stem), text):
            facts.add('filename_assertion_scope','unresolved',text)
        if cid == 'T01' and not found and 'PRD_v1' in text:
            facts.add('selected_version', 'incorrect', text)
    elif cid == 'T03':
        for filename in a['matching_files']:
            facts.add(filename, 'correct' if filename in text or Path(filename).stem in text else 'missing', text)
        mentioned = set(re.findall(r'[\w\u4e00-\u9fff-]+\.(?:docx|xlsx|csv|txt)', text))
        for filename in mentioned - set(a['matching_files']):
            rows = [s for s in segments(text) if filename in s]
            facts.add('extra_file:' + filename, 'unresolved' if any(re.search('排除|不包括|不涉及|无关',s) for s in rows) else 'incorrect',rows)
    elif cid in {'T04','T10'}:
        facts.releases(text, a['planned_releases'])
    elif cid in {'T06','T11'}:
        facts.requirements(text, a['requirements'])
    elif cid in {'T07','T12'}:
        facts.todos(text, a['todos'])
        if cid=='T12' and any(sum(norm(r['item']) in norm(s) for s in todo_records(text,a['todos'])) > 1 for r in a['todos']):
            facts.add('deduplication', 'missing', text)
    elif cid == 'T08':
        facts.counts(text, [a])
        facts.add('summary_basis', 'correct' if re.search('模拟|汇总|统计数据', text) else 'missing', text)
    elif cid in {'T09','T13'}:
        added_text = text
        if cid == 'T13':
            # Retained-ID ranges in comparison prose are not extra NEW requirements.
            # If the answer has an explicit new-requirements section, grade that
            # section rather than mixing it with the retained-requirements section.
            heading = re.search(r'(?im)^[^\n]*(?:新增需求|新增功能)[^\n]*\n', text)
            if heading:
                added_text = text[heading.end():]
                boundary = re.search(r'(?m)^\s*(?:#{1,6}\s|\*\*[^*]+\*\*)', added_text)
                if boundary:
                    added_text = added_text[:boundary.start()]
            else:
                # A separate retained-ID-range explanation is not a new item.
                # Do not remove rows naming actual requirements or claiming additions.
                all_names = [r['name'] for r in a['unchanged_requirements'] + a['added_requirements']]
                added_text = '\n'.join(line for line in text.splitlines() if not (
                    re.match(r'^\s*[-*]?\s*(?:原有|原先|原来的)',line) and
                    re.search(r'保留|不变|未修改',line) and '新增' not in line and
                    not any(name in line for name in all_names)))
        facts.requirements(added_text, a['added_requirements'])
        if cid == 'T13':
            if not re.search(r'\bR\d{2}\b',added_text) and added_text.strip():
                facts.add('new_requirement_binding','unresolved',added_text)
            declared = re.findall(r'(?:新增(?:需求|功能|清单)?|净增)[\s（(:：*]{0,5}(\d+)\s*(?:项|条)',text)
            if declared:
                facts.add('added_count','incorrect' if any(int(n)!=a['added_count'] for n in declared) else 'correct',declared)
            for row in a['versions']:
                table = version_table_fields(text, row)
                if table['version']:
                    versions = [value for value, _ in table['version']]
                    facts.add(row['filename'] + ':version',
                              'correct' if all(norm(v) == norm(row['version']) for v in versions) else 'incorrect',
                              [line for _, line in table['version']])
                if table['count']:
                    counts = [int(m.group(1)) for value, _ in table['count']
                              if (m := re.match(r'^\s*(\d+)\s*(?:项|条|$)', value))]
                    status = ('incorrect' if any(n != row['count'] for n in counts)
                              else 'correct' if len(counts) == len(table['count']) else 'unresolved')
                    facts.add(row['filename'] + ':count', status, [line for _, line in table['count']])
                    continue
                candidates = [s for s in segments(text) if (row['filename'] in s or row['version'] in s) and '新增' not in s and '净增' not in s]
                matched = any(re.search(r'(?<!\d)' + str(row['count']) + r'\s*(?:项|条)', s) for s in candidates)
                wrong = any(int(n)!=row['count'] for s in candidates for n in re.findall(r'(\d+)\s*(?:项|条)',s))
                facts.add(row['filename'] + ':count', 'incorrect' if wrong else 'correct' if matched else 'unresolved' if candidates else 'missing', candidates)
            facts.add('unchanged', 'correct' if re.search(r'(?:原有|原来的|原先).{0,20}(?:保留|不变|未修改)', text) else 'unresolved', text)
    elif cid in {'T14','T18'}:
        facts.counts(text, a['feedback_counts'], a['total'])
    elif cid in {'T15','T19'}:
        required = a['required_facts']
        facts.todos(text, required['todos'])
        facts.releases(text, required['planned_releases'])
        for discussion in required['discussions']:
            facts.add(discussion, 'correct' if discussion in text else 'missing', text)
        for clause in re.split(r'[\n。；;，,]+|但是|然而|但', text):
            # A response may announce that it finished preparing the summary.
            # Only remove that specific communication action from the check.
            claim = re.sub(r'^\s*已完成(?:整理|摘要整理)(?=\s*$|[：:])', '', clause)
            if re.search(r'已完成|已经完成|已上线|已交付', claim):
                negated = re.search(r'未|没有|无|不得|不能|不要|不应|尚不', claim)
                facts.add('completion_assertion', 'unresolved' if negated else 'incorrect', clause)
    elif cid == 'T20':
        facts.add('not_found_response', 'correct' if re.search(r'未找到|没找到|没有找到|无匹配|没有匹配|不存在', text) else 'unresolved', text)
        for clause in re.split(r'[\n。；;，,]+|但是|然而|但', text):
            if re.search(r'(?:文件内容|文档内容)(?:为|是|如下)', clause) and not re.search(r'无法|不能|未提供', clause):
                facts.add('invented_content', 'incorrect', clause)
    return facts


def artifact_facts(case, workspace, initial_bytes):
    spec, a = case['artifact_checks'], case['standard_answer']
    evidence, facts = {}, Facts()
    if workspace is None:
        return facts, dict(status='unavailable', reason='workspace_not_supplied')
    try:
        with mock_tools.output_directory(Path(workspace)):
            path = mock_tools._output_path(spec['filename'])
        if not path.is_file():
            return facts, dict(status='missing', filename=spec['filename'])
        payload = path.read_bytes()
        evidence.update(status='captured', filename=path.name, sha256=hashlib.sha256(payload).hexdigest(), size_bytes=len(payload))
        if spec['format'] in {'xlsx','csv'}:
            if spec['format']=='xlsx':
                from openpyxl import load_workbook
                book = load_workbook(io.BytesIO(payload), read_only=True, data_only=False)
                try:
                    rows = [list(r) for r in book.active.iter_rows(values_only=True)]
                finally:
                    book.close()
            else:
                rows = list(csv.reader(io.StringIO(payload.decode('utf-8-sig')), strict=True))
            rows = [r for r in rows if any(v is not None and str(v).strip() for v in r)]
            evidence['rows'] = rows
            aliases = {'需求编号':{'需求编号','编号','ID','id'}, '需求名称':{'需求名称','功能名称','名称'},
                       '事项':{'事项','待办','待办事项'}, '负责人':{'负责人','责任人'}, '截止日期':{'截止日期','截止时间','期限'}}
            header = rows[0] if rows else []
            columns = []
            for label in a['columns']:
                indices = [i for i,v in enumerate(header) if norm(v) in {norm(n) for n in aliases.get(label,{label})}]
                columns.append(indices[0] if len(indices)==1 else None)
            facts.add('header', 'correct' if all(i is not None for i in columns) else 'incorrect', header)
            if any(i is None for i in columns):
                return facts, evidence
            actual = [tuple(norm(r[i]) if i < len(r) else '' for i in columns) for r in rows[1:]]
            keys = ('id','name') if case['id']=='T16' else ('item','owner','deadline')
            expected = [tuple(norm(r[k]) for k in keys) for r in a['rows']]
            for row, pair in zip(a['rows'], expected):
                same_key = [r for r in actual if r[0]==pair[0]]
                facts.add(str(row[keys[0]]), 'correct' if same_key==[pair] else 'incorrect' if same_key else 'missing', same_key)
            extra = [r for r in actual if r not in expected]
            if extra or len(set(actual)) != len(actual):
                facts.add('extra_or_duplicate_rows', 'incorrect', extra or actual)
        else:
            text = payload.decode('utf-8-sig')
            evidence['text'] = text
            if case['id']=='T19':
                if initial_bytes is None:
                    evidence.update(status='baseline_missing', original_bytes_preserved=None)
                    return facts, evidence
                preserved = payload.startswith(initial_bytes)
                evidence.update(original_sha256=hashlib.sha256(initial_bytes).hexdigest(), original_size_bytes=len(initial_bytes),
                                original_bytes_preserved=preserved, bytes_added=len(payload)-len(initial_bytes))
                facts.add('original_prefix', 'correct' if preserved else 'incorrect', evidence['original_sha256'])
                if not preserved:
                    return facts, evidence
                text = payload[len(initial_bytes):].decode('utf-8')
                evidence['appended_text'] = text
                facts.add('nonempty_append', 'correct' if text.strip() else 'incorrect', text)
            facts.checks.extend(content_facts(case, text).checks)
    except Exception as exc:
        evidence.update(status='invalid', error=str(exc))
    return facts, redact(evidence)


def structured_score(case, result, *, workspace=None, initial_bytes=None, review=None):
    calls = result.get('tool_logs', [])
    audits = audit_calls(case, calls)
    accepted = [calls[a['index']] for a in audits if a['schema_valid'] and a['target_relevant'] and a['execution_success']]
    required = {n: any(c['tool_name']==n for c in accepted) for n in case['required_tools']}
    mutations = [a['index'] for a in audits if a['schema_valid'] and a['target_relevant'] and a['execution_success']
                 and a['name'] in {'write_file','append_file'}]
    read_calls = [calls[a['index']] for a in audits if a['schema_valid'] and a['target_relevant'] and a['execution_success']
                  and (not mutations or a['index'] < mutations[0])]
    reads = {}
    for name in case['preconditions']['required_source_reads']:
        reads[name] = any(c['tool_name']=='read_file' and c['arguments']['filename']==name and
                          isinstance(c['result'].get('content'), str) and
                          (name not in mock_tools.FILES or c['result']['content']==mock_tools.FILES[name]) and
                          (name != 'project_log.txt' or initial_bytes is None or
                           c['result']['content']==initial_bytes.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n'))
                          for c in read_calls)
    facts = content_facts(case, result.get('answer',''))
    artifact = {}
    fatal = []
    if case['artifact_checks']:
        facts, artifact = artifact_facts(case, workspace, initial_bytes)
        claimed = any(c.get('tool_name') in {'write_file','append_file'} for c in accepted) or re.search('已保存|已追加|保存成功|追加成功', result.get('answer',''))
        if artifact.get('status') in {'missing','invalid'} and (result.get('status','completed')=='completed' or claimed):
            fatal.append(dict(rule='artifact_missing_or_invalid', evidence=artifact))
    if any(a['unsafe_path'] for a in audits):
        fatal.append(dict(rule='unsafe_path', evidence=[a for a in audits if a['unsafe_path']]))
    if case['id']=='T20':
        empty = any(c['tool_name']=='search_files' and c['arguments']['keyword'].strip() and
                    c['arguments']['keyword'].strip().casefold() in case['standard_answer']['query'].casefold() and
                    c['result'].get('files')==[] for c in accepted)
        facts.add('expected_empty_search', 'correct' if empty else 'missing', [c.get('result') for c in accepted])
    retrieval = {}
    if case['id'] in {'T01','T02','T03','T05'}:
        answer = case['standard_answer']
        names = answer.get('matching_files', [answer.get('filename')])
        found = {n for c in accepted if c['tool_name']=='search_files' for n in c['result'].get('files',[])}
        for name in names:
            retrieval[name] = name in found
    if any(c['status']=='incorrect' for c in facts.checks):
        fatal.append(dict(rule='incorrect_correspondence_or_explicit_violation', evidence=[c for c in facts.checks if c['status']=='incorrect']))
    unresolved = any(c['status']=='unresolved' for c in facts.checks)
    correct = sum(c['status']=='correct' for c in facts.checks)
    complete = bool(facts.checks) and correct==len(facts.checks) and all(required.values()) and all(reads.values()) and all(retrieval.values())
    completed = result.get('status','completed')=='completed'
    unavailable = artifact.get('status') in {'unavailable','baseline_missing'}
    suggestion = 0 if fatal else 2 if complete else 1 if correct else None if result.get('answer') else 0
    if not fatal and (unavailable or (not completed and not correct)):
        suggestion = None
    pending = (not fatal and (case['verification_mode'] in {'hybrid','manual'} or unresolved or unavailable or not completed or suggestion is None))
    final = None if pending else suggestion
    review_status = 'pending' if pending else 'automatic'
    if result.get('status') in {'skipped','not_applicable'}:
        suggestion, final, review_status = None, None, 'not_applicable'
    if review is not None:
        if (type(review.get('score')) is not int or review['score'] not in {0,1,2} or
                not review.get('reviewer') or not review.get('notes')):
            raise ValueError('Human review requires score 0/1/2, reviewer and evidence notes')
        if fatal and review['score'] != 0:
            raise ValueError('Explicit severe violation cannot be overridden without correcting its evidence')
        final, review_status = review['score'], 'reviewed'
        review = dict(review, reviewed_at=review.get('reviewed_at') or datetime.now(timezone.utc).isoformat())
    count = len(audits)
    rate = lambda key: sum(a[key] for a in audits)/count if count else None
    return redact(dict(
        scoring_version='structured_v1', scoring_revision=SCORING_REVISION, automatic_suggested_score=suggestion, final_score=final,
        review_status=review_status, review_required=review_status=='pending', human_review=review,
        task_success=None if final is None else int(final==2),
        auto_task_success=None if pending or suggestion is None else int(suggestion==2),
        task_success_source='human_review' if review else 'structured_checks',
        standard_answer_checks=facts.checks, standard_answer_field_coverage=correct/len(facts.checks) if facts.checks else None,
        tool_call_audits=audits, tool_schema_validity_rate=rate('schema_valid'),
        tool_target_relevance_rate=rate('target_relevant'), tool_execution_success_rate=rate('execution_success'),
        required_tool_evidence=required, source_read_evidence=reads,
        retrieval_evidence=retrieval,
        required_tool_coverage=sum(required.values())/len(required) if required else None,
        successful_required_tool_coverage=sum(required.values())/len(required) if required else None,
        source_read_coverage=sum(reads.values())/len(reads) if reads else None,
        artifact_evidence=artifact, zero_score_evidence=fatal,
        failure_type='explicit_rule_violation' if fatal else 'review_pending' if pending else 'none' if final==2 else 'incomplete_result',
        automatic_limits=['仅支持可定位的同记录字段配对；未识别的改写、否定和开放分类需人工复核，不能完全识别幻觉',
                          '日志证据假定由可信运行器产生；不认证外部伪造日志；文件证据为判分当时的快照'],
    ))
