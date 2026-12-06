"""Checkpoint new runs; task JSON files include frozen evidence and refuse replacement."""
import json
import os
from pathlib import Path
import tempfile
from config import redact


def save_json(path, value, *, exclusive=False):
    path = Path(path)
    payload = json.dumps(redact(value), ensure_ascii=False, indent=2, allow_nan=False)
    if exclusive:
        with path.open('x', encoding='utf-8') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        return
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_task(directory, stem, *, case, result, scoring, timestamp, experiment_id, check_status):
    if not stem or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for ch in stem):
        raise ValueError('Unsafe task record name')
    raw = Path(directory) / 'raw'
    raw.mkdir(exist_ok=True)
    result = dict(result, scoring_result=scoring, review_status=scoring.get('review_status'))
    save_json(raw / (stem + '.json'), dict(
        experiment_id=experiment_id, timestamp=timestamp, case=case, prompt_version=result.get('prompt_version'),
        result=result, scoring=scoring, check_status=check_status), exclusive=True)


def save_unscored_checkpoint(directory, stem, result):
    if not stem or any(ch not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for ch in stem):
        raise ValueError('Unsafe task record name')
    checkpoint = Path(directory) / 'checkpoints'
    checkpoint.mkdir(exist_ok=True)
    save_json(checkpoint / (stem + '.json'), dict(result=result, review_status='not_scored'), exclusive=True)


def save_csv_checkpoint(path, records):
    import pandas as pd
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    os.close(descriptor)
    try:
        rows = [{k: json.dumps(redact(v), ensure_ascii=False) if isinstance(v,(dict,list)) else v
                 for k,v in record.items()} for record in records]
        pd.DataFrame(rows).to_csv(temporary, index=False, encoding='utf-8-sig')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
