"""Verify and package offline portfolio artifacts; never runs experiments."""
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
import csv, hashlib, json, re, sys, zipfile

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
sys.path.insert(0, str(ROOT / 'tmp/final_pdf_renderer'))
import pymupdf

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class Links(HTMLParser):
    def __init__(self, text):
        super().__init__(); self.links = []; self.ids = set(); self.feed(text)
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values: self.ids.add(values['id'])
        for key in ('href', 'src'):
            if key in values: self.links.append(values[key])

def main():
    evidence = json.loads((OUT / 'verified_evidence.json').read_text(encoding='utf-8'))
    before = json.loads((OUT / 'history_before.json').read_text(encoding='utf-8'))
    history_count = 0
    for relative, previous in before.items():
        folder = ROOT / relative
        current = {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob('*')) if p.is_file()}
        assert previous == current, 'Historical files changed: ' + relative
        history_count += len(current)
    source_count = 0
    for entry in evidence['registry'].values():
        for item in entry['files']:
            assert digest(ROOT / item['original_path']) == item['sha256']
            assert digest(OUT / item['copy']) == item['sha256']
            source_count += 1
    for item in evidence['charts']:
        assert digest(ROOT / item['source']) == digest(OUT / item['file']) == item['sha256']
    htmls = {p.resolve(): Links(p.read_text(encoding='utf-8')) for p in OUT.glob('*.html')}
    link_count = 0
    for path, parsed in htmls.items():
        assert not re.search(r'\{(?:TABLE|FIG|EXPERIMENT)_', path.read_text(encoding='utf-8'))
        for link in parsed.links:
            url = urlsplit(link)
            if url.scheme: continue
            target = (path.parent / unquote(url.path)).resolve() if url.path else path
            assert target.exists(), 'Missing local link: ' + link
            assert target.is_relative_to(OUT), 'Link outside portable package'
            if url.fragment and target in htmls:
                assert unquote(url.fragment) in htmls[target].ids, 'Missing anchor: ' + link
            link_count += 1
    docs = json.loads((OUT / 'content.json').read_text(encoding='utf-8'))
    qa = json.loads((OUT / 'pdf_qa.json').read_text(encoding='utf-8'))
    assert len(qa) == 4 and all(x['sections_present'] and not x['text_outside_page'] for x in qa)
    assert [x['pages'] for x in qa] == [7, 6, 6, 5]
    pdf_texts = []
    for item in docs:
        with pymupdf.open(OUT / (item['filename'] + '.pdf')) as pdf:
            pdf_texts.append(''.join(p.get_text() for p in pdf))
    assert '原型Agent返回status=completed' in ''.join(pdf_texts).replace(' ', '').replace('\n', '')
    # Check actual configured secrets in memory only, without logging values.
    from dotenv import dotenv_values
    secrets = [v for k, v in dotenv_values(ROOT / '.env').items() if 'KEY' in k.upper() and v and len(v) >= 12]
    for path in OUT.rglob('*'):
        if path.is_file():
            data = path.read_bytes()
            assert all(secret.encode('utf-8') not in data for secret in secrets), 'Secret found in output'
    assert all(secret not in text for secret in secrets for text in pdf_texts)
    assert not list(OUT.rglob('.env'))
    assert evidence['counts']['task_executions'] == [10, 12, 20]
    instructions = '''AI Agent 产品研究与求职材料｜2026-11-30

打开 index.html，可离线阅读全部材料；不需要运行 Python 或模型 API。
推荐阅读顺序：03作品集 → 02产品PRD → 01实验总结 → 04面试材料。
四份文档同时提供 HTML 与 PDF。PDF可独立投递；核对来源时保留整个文件夹。
evidence.html 提供 E01-E15 证据入口、原始项目相对路径与文件哈希。
charts/ 的6张图直接复制既有实验图，没有生成模拟图表。
metrics_by_round.csv / verified_evidence.json 是按原评分口径整理的数据。
content.json 保存可编辑的文档正文；各 Python 脚本仅用于本地整理与导出。
prepare_evidence.py 会重新建立整理基线，日常阅读无需运行。
delivery_manifest.json 保存本次核验结论；file_index.csv 是全文件清单。

本次新增模型请求为0。Day1/2/3是同日实验阶段，不能表述为三天纵向追踪。
字段/产物校验不是独立人工语义准确率；各轮结果不合并计算提升率。
PRD属于设计方案，未实施或验证的机制均已标明，不代表生产收益。
口述稿为参考时长，面试前应按个人语速试读并调整。
'''
    (OUT / 'HOW_TO_USE.txt').write_text(instructions, encoding='utf-8')
    manifest = {
        'created_on': '2026-11-30', 'new_model_api_calls': 0,
        'historical_files_unchanged': True, 'historical_files_checked': history_count,
        'evidence_groups': len(evidence['registry']), 'evidence_copies_checked': source_count,
        'original_charts_reused_byte_identical': len(evidence['charts']),
        'local_links_and_anchors_checked': link_count, 'secret_scan_passed': True,
        'pdfs': [{'file': x['file'], 'pages': x['pages'], 'searchable': True,
                  'all_section_headings_present': True, 'text_outside_page': False} for x in qa],
        'visual_review': 'All 24 pages inspected via contact sheets; portfolio p4 and PRD p5 inspected at full size. No clipping, overlaps or blank pages observed.',
        'scope': 'Existing 42 task executions across three separate experiments; no additional experiments.',
        'experiment_ids': list(dict.fromkeys(g['experiment_id'] for g in evidence['groups'])),
        'exclusions': 'No .env, API keys, virtual environment or temporary renderer files included.',
        'sha256_files': {p.relative_to(OUT).as_posix(): digest(p) for p in sorted(OUT.rglob('*'))
                         if p.is_file() and '__pycache__' not in p.parts
                         and p.name not in ('delivery_manifest.json', 'file_index.csv')}
    }
    (OUT / 'delivery_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    files = [p for p in sorted(OUT.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.name != 'file_index.csv']
    with (OUT / 'file_index.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle); writer.writerow(['relative_path', 'bytes', 'sha256'])
        for path in files: writer.writerow([path.relative_to(OUT).as_posix(), path.stat().st_size, digest(path)])
    files.append(OUT / 'file_index.csv')
    archive = OUT.parent / 'AI_Agent_Product_Portfolio_20261130.zip'
    assert not archive.exists(), 'Do not overwrite an existing delivery archive'
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in files: bundle.write(path, arcname=OUT.name + '/' + path.relative_to(OUT).as_posix())
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert len(bundle.infolist()) == len(files)
        for path in files:
            assert hashlib.sha256(bundle.read(OUT.name + '/' + path.relative_to(OUT).as_posix())).hexdigest() == digest(path)
    print(json.dumps({k: manifest[k] for k in ('historical_files_checked', 'evidence_copies_checked',
                                             'original_charts_reused_byte_identical', 'local_links_and_anchors_checked')}, indent=2))
    print('Verified package files:', len(files), '; ZIP bytes:', archive.stat().st_size)
    print('Final audit passed; new model API calls: 0')

if __name__ == '__main__':
    main()
