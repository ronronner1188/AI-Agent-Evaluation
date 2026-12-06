"""Uniform offline regrade of every saved task; original scores never overwritten."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path

from config import ROOT
from src.evaluation import evaluate_case
from src.structured_evaluation import SCORING_REVISION
from src.result_store import save_json
from tools import mock_tools


def evidence_hashes(directory):
    files=list((directory/'tasks').glob('*/result.json'))+list((directory/'tasks').glob('*/score.json'))
    files+=list((directory/'workspaces').rglob('*'))
    return {str(p.relative_to(directory)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}


def regrade(directory,label='regrade_v2'):
    directory=Path(directory)
    if not label.replace('_','').isalnum():raise ValueError('Invalid revision label')
    cases=json.loads((directory/'cases.json').read_text(encoding='utf-8'))
    config=json.loads((directory/'config.json').read_text(encoding='utf-8'))
    frozen_sources=json.loads((directory/'sources.json').read_text(encoding='utf-8'))
    if frozen_sources['files']!=mock_tools.FILES:
        raise ValueError('Current source corpus differs from frozen corpus; cannot silently regrade')
    before=evidence_hashes(directory)
    out=directory/label;out.mkdir(exist_ok=False)
    source_dir=out/'code';source_dir.mkdir()
    sources={}
    for name in ('src/structured_evaluation.py','src/tool_audit.py','src/evaluation.py','src/regrade_baseline.py'):
        sources[name]=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
        (source_dir/Path(name).name).write_text((ROOT/name).read_text(encoding='utf-8'),encoding='utf-8')
    changes=[]
    for case in cases:
        task=directory/'tasks'/case['id']
        if not (task/'result.json').exists():
            score=dict(final_score=None,automatic_suggested_score=None,review_status='not_run',failure_type='not_run')
        else:
            result=json.loads((task/'result.json').read_text(encoding='utf-8'))
            initial=(task/'initial_log.bin').read_bytes() if (task/'initial_log.bin').exists() else None
            score=evaluate_case(case,result,experiment_id=config['experiment_id'],timestamp=result.get('started_at',''),
                                prompt_version='B',workspace=directory/'workspaces'/case['id'],initial_bytes=initial)
            original=json.loads((task/'score.json').read_text(encoding='utf-8'))
            if any(score.get(k)!=original.get(k) for k in ('final_score','automatic_suggested_score','review_status')):
                changes.append(dict(case_id=case['id'],before={k:original.get(k) for k in ('final_score','automatic_suggested_score','review_status')},
                                    after={k:score.get(k) for k in ('final_score','automatic_suggested_score','review_status')}))
        score.update(offline_only=True,scoring_revision=SCORING_REVISION,revision_source_sha256=sources,
                     original_score_path='tasks/'+case['id']+'/score.json')
        save_json(out/(case['id']+'.json'),score,exclusive=True)
    assert before==evidence_hashes(directory),'Original run evidence changed during regrade'
    manifest=dict(experiment_id=config['experiment_id'],revision=SCORING_REVISION,created_at=datetime.now(timezone.utc).isoformat(),
                  scope='all T01-T20, same saved responses and artifacts, zero additional model requests',
                  original_scorer_sha256=config['source_sha256']['src/structured_evaluation.py'],source_sha256=sources,
                  changes=changes,original_evidence_sha256=before,
                  reason='Use actual data-record boundaries for requirements/todos, equality result for totals, same-line version dates, and logically sufficient broader empty substring searches. Standard answers unchanged.')
    save_json(out/'manifest.json',manifest,exclusive=True)
    return out,changes


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',type=Path,required=True)
    parser.add_argument('--label',default='regrade_v2');args=parser.parse_args()
    out,changes=regrade(args.experiment,args.label)
    print(out);print(json.dumps(changes,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
