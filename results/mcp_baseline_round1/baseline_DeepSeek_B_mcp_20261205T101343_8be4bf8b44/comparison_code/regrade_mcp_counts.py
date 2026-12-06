"""Offline T14/T18 correction, using the same line boundary on both paths."""
import argparse
from pathlib import Path
from types import ModuleType

from src.result_store import save_json
from src.run_mcp_baseline import B_DIRECTORY, PRIOR_SCORES
from src.run_prompt_a import digest, read_json

REVISION='step13_feedback_total_line_scope_v2'
SCOPE=('T14','T18')


def revised_scorer(original):
    old = """            candidates = [p for p in parts if any(p.startswith(label) for label in labels)]
            table="""
    new = """            candidate_parts = parts
            if row['category']=='总计':
                quantity = re.compile(r'^(?:总计|总数|合计|总共)(?:核对)?[ *`：:，,]*(?:为|是)?[ *`：:]*(?=[0-9])')
                candidate_parts = [part for line in text.splitlines()
                                   for part in re.split('(?=' + pattern + ')', line) if quantity.match(part)]
            candidates = [p for p in candidate_parts if any(p.startswith(label) for label in labels)]
            table="""
    if original.count(old)!=1:
        raise ValueError('Frozen scorer no longer matches the targeted evidence parser')
    text=original.replace(old,new,1)
    module=ModuleType(REVISION)
    exec(compile(text,'structured_evaluation_feedback_revision.py','exec'),module.__dict__)
    return module,text


def regrade(directory):
    cfg=read_json(directory/'manifest.json')
    if cfg['status']!='completed':
        raise ValueError('Expected the finished MCP baseline')
    frozen=directory/'code/src/structured_evaluation.py'
    if digest(frozen)!=cfg['source_sha256']['src/structured_evaluation.py'] or digest(frozen)!=read_json(
            PRIOR_SCORES/'manifest.json')['source_sha256']['src/structured_evaluation.py']:
        raise ValueError('The backends do not share the same frozen scorer')
    scorer,text=revised_scorer(frozen.read_text(encoding='utf-8'))
    labels=[dict(category='搜索体验',count=8),dict(category='文件上传',count=4)]
    for total,status in ((12,'correct'),(13,'incorrect')):
        facts=scorer.Facts()
        sample=f"## 总数核对\n- 分项合计：8 + 4 = **{total} 条**\n- 文件标注总计：**{total} 条**\n补充：为汇总数据，含 2 类问题和总计。"
        facts.counts(sample,labels,12)
        assert facts.checks[-1]['status']==status
    out=directory/'feedback_regrade_v2'
    out.mkdir(exist_ok=False)
    revised=out/'structured_evaluation_feedback_revision.py'
    revised.write_bytes(text.encode('utf-8'))
    cases={c['id']:c for c in read_json(directory/'cases.json')}
    sidecars={}
    for arm,base in [('python',B_DIRECTORY),('mcp',directory)]:
        sidecars[arm]={}
        for cid in SCOPE:
            task=base/'tasks'/cid
            original_result=task/('result.json' if arm=='python' else 'raw_result.json')
            old_score=PRIOR_SCORES/f'{cid}.json' if arm=='python' else task/'score.json'
            previous=read_json(old_score)
            result=read_json(original_result)
            if cid=='T18':
                if arm=='python':
                    workspace=base/'workspaces'/cid
                    artifact_path=workspace/previous['artifact_evidence']['filename']
                    if digest(artifact_path)!=previous['artifact_evidence']['sha256']:
                        raise ValueError('Original Python artifact hash mismatch')
                else:
                    sidecar=read_json(task/'artifact_snapshot.json')
                    entry=sidecar['files'][sidecar['expected_filename']]
                    artifact_path=task/entry['snapshot']
                    workspace=artifact_path.parent
                    if digest(artifact_path)!=entry['sha256'] or digest(artifact_path)!=previous['artifact_evidence']['sha256']:
                        raise ValueError('Original MCP artifact hash mismatch')
            else:
                workspace=None
                artifact_path=None
            new=scorer.structured_score(cases[cid],result,workspace=workspace)
            row=dict(arm=arm,case_id=cid,before={k:previous.get(k) for k in (
                         'automatic_suggested_score','final_score','review_status','standard_answer_checks')},
                     after=new, original_result_sha256=digest(original_result), original_score_sha256=digest(old_score))
            if artifact_path:
                row['artifact_sha256']=digest(artifact_path)
            save_json(out/f'{arm}_{cid}.json',row,exclusive=True)
            sidecars[arm][cid]=row
    result=dict(revision=REVISION, original_scorer_sha256=digest(frozen), revised_scorer_sha256=digest(revised),
                regrade_code_sha256=digest(Path(__file__)),scope=list(SCOPE),
                reason='合计值只在同一文本行绑定，且要求合计标签后直接声明数量。等号按右侧提取。标题、后续说明和“汇总数据”等词中的片段不提供总数证据。判分标准与源文件证据不变。',
                tested_with_correct_and_incorrect_totals=True,cases=sidecars)
    save_json(out/'revision.json',result,exclusive=True)
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment',required=True,type=Path)
    print(regrade(parser.parse_args().experiment)/'revision.json')
