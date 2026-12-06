"""Shared local helpers. Importing this module does not call model APIs."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, uuid, csv, io

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = ROOT / 'experiments'
SANDBOX = EXPERIMENTS / 'mcp_sandbox'
HISTORY_ROOTS = [ROOT / 'results', ROOT / 'deliverables']

def now():
    return datetime.now(timezone.utc).isoformat()

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def history_hashes():
    return {p.relative_to(ROOT).as_posix(): sha(p) for root in HISTORY_ROOTS
            for p in sorted(root.rglob('*')) if p.is_file()}

def save(path, value):
    from config import redact
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(redact(value), ensure_ascii=False, indent=2), encoding='utf-8')

def stage_directory(stage):
    experiment_id = f'mcp_{stage}_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '_' + uuid.uuid4().hex[:10]
    out = EXPERIMENTS / ('mcp_' + stage) / experiment_id
    out.mkdir(parents=True, exist_ok=False)
    return experiment_id, out

def assert_history(baseline):
    current = history_hashes()
    if current != baseline:
        raise RuntimeError('STOP: historical data hashes changed')
    return {'unchanged': True, 'file_count': len(current), 'checked_at': now()}

def fixtures():
    from tools.mock_tools import INITIAL_LOG
    files = {p.name: p.read_bytes() for p in sorted((ROOT / 'data/mock_corpus').iterdir()) if p.is_file()}
    files['project_log.txt'] = INITIAL_LOG.encode('utf-8')
    return files

def seed_workspace(path):
    from mcp_server.security import validate_root
    path = Path(path)
    # New directories instead of destructive resets; each task gets identical bytes.
    validate_root(path, must_exist=False)
    path.mkdir(parents=True, exist_ok=False)
    validate_root(path)
    for name, payload in fixtures().items():
        with (path / name).open('xb') as handle:
            handle.write(payload)
    return file_hashes(path)

def file_hashes(path):
    return {p.name: sha(p) for p in sorted(Path(path).iterdir()) if p.is_file()}

def csv_save(path, rows):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=keys); writer.writeheader()
        writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                         for k, v in row.items()} for row in rows)
