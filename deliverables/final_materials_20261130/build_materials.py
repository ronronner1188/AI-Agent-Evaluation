"""Build final artifacts from verified local evidence. No model API imports or calls."""
from pathlib import Path
import html,json,re
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
ev=json.loads((OUT/"verified_evidence.json").read_text(encoding="utf-8"))
docs=json.loads((OUT/"content.json").read_text(encoding="utf-8"))
esc=lambda x:html.escape(str(x),quote=True)
def table(headers,rows):
    return '<table><thead><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'
def metric_table(phase,compact=False):
    groups=[r for r in ev["groups"] if r["phase"]==phase]
    if compact:
        head=["模型/Prompt","任务通过","工具次数","平均秒","Token"]
        rows=[[r["model"]+" / "+r["prompt"],str(r["success"])+"/"+str(r["n"]),
               r["tool_calls"],f'{r["latency"]:.2f}',f'{r["tokens"]:,}'] for r in groups]
    else:
        head=["模型/Prompt","通过/样本","平均耗时(秒)","Token合计","工具次数"]
        rows=[[r["model"]+" / "+r["prompt"],str(r["success"])+"/"+str(r["n"]),
               f'{r["latency"]:.2f}',f'{r["tokens"]:,}',r["tool_calls"]] for r in groups]
    caption=("<p class='caption'>来源："+esc(groups[0]["experiment_id"])+"；"
             +{"Day 1":"自动初筛，每模型5题。","Day 2":"v1.1产物与字段校验，每模型2任务×3次。","Day 3":"共有来源/产物标准，每模型每Prompt5题、每题一次；均值包含未完成任务。"}[phase]
             +"不同轮次不合并计分。</p>")
    return table(head,rows)+caption
def figure(filename):
    item=next(x for x in ev["charts"] if x["file"].endswith(filename))
    return '<figure><img src="'+esc(item["file"])+'" alt="'+esc(item["caption"])+'"><figcaption>'+esc(item["caption"])+'。原图复用，来源实验 '+esc(item["experiment_id"])+'；未重绘或填入假数据。</figcaption></figure>'
design=table(["阶段","设计与数量","主要变量","主评分口径"],[
    ["Day 1","2模型×5任务=10次；另8次连接请求","同Prompt B横向观察","关键词与必需工具自动初筛"],
    ["Day 2","2模型×2任务×3次=12次","明确来源；每次独立状态","实际产物与字段v1.1"],
    ["Day 3","2模型×2Prompt×5任务=20次","B保留，新增C；同用户输入/工具/状态","共同来源/产物规则，策略指标单列"]])
replacements={
    "{EXPERIMENT_DESIGN}":design,
    "{TABLE_DAY1}":metric_table("Day 1"),"{TABLE_DAY2}":metric_table("Day 2"),
    "{TABLE_DAY3}":metric_table("Day 3"),"{TABLE_DAY3_COMPACT}":metric_table("Day 3",True),
    "{FIG_DAY1}":figure("day1_success.png"),"{FIG_DAY2}":figure("day2_latency.png"),
    "{FIG_DAY3_TOOLS}":figure("day3_tool_calls.png")
}
CSS="""
:root{--ink:#202a31;--muted:#58666e;--accent:#235e63;--rule:#d9e0e2;--paper:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.8 "Microsoft YaHei","Noto Sans CJK SC",sans-serif}
main{max-width:1040px;margin:36px auto;padding:0 32px 50px}nav{font-size:14px;border-bottom:1px solid var(--rule);padding-bottom:14px}
nav a{margin-right:16px}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
header{padding:26px 0 18px;border-bottom:2px solid var(--accent);margin-bottom:24px}
.eyebrow{font-size:12px;letter-spacing:1.4px;color:var(--muted)}h1{font-size:30px;line-height:1.4;margin:10px 0}h2{font-size:21px;line-height:1.5;margin:32px 0 12px}h3{font-size:17px;margin:22px 0 8px}p{margin:10px 0}
.subtitle,.caption,figcaption{color:var(--muted);font-size:13px}.caption{line-height:1.55}
.refs{display:block;font-size:12px;line-height:1.6;margin:8px 0}.refs a{margin-right:8px}
table{width:100%;border-collapse:collapse;margin:14px 0;font-size:14px;line-height:1.65}
th{text-align:left;background:#eef3f3;font-weight:600}th,td{border-bottom:1px solid var(--rule);padding:9px 10px;vertical-align:top}
ul,ol{padding-left:24px;margin:10px 0}li{margin:7px 0}
figure{margin:22px 0}figure img{max-width:100%;height:auto;display:block}figcaption{margin-top:8px;line-height:1.5}
.badge{display:inline-block;font-size:12px;padding:1px 6px;border:1px solid var(--rule);margin-right:6px}
.evidence{color:#235e63}.hypothesis{color:#785821}.design{color:#555}
code{font:12px/1.5 Consolas,monospace;overflow-wrap:anywhere}details{border-top:1px solid var(--rule);padding:12px 0}
footer{margin-top:32px;border-top:1px solid var(--rule);padding-top:14px;color:var(--muted);font-size:12px}
.doclinks{display:grid;grid-template-columns:1fr 1fr;gap:24px}.doclinks article{border-top:2px solid var(--accent);padding:10px 0}
.source-entry{overflow-wrap:anywhere}.source-entry li{font-size:13px}hr{border:0;border-top:1px solid var(--rule);margin:25px 0}
@page{size:A4;margin:15mm 15mm 18mm;@bottom-center{content:"AI Agent 产品研究材料 · " counter(page);font-family:"Microsoft YaHei",sans-serif;font-size:8pt;color:#68757b}}
@media print{
 body{font-size:10.5pt;line-height:1.65}main{max-width:none;margin:0;padding:0}nav,.screen-only{display:none}
 header{padding:0 0 6mm;margin:0 0 6mm}h1{font-size:22pt}h2{font-size:15pt;margin:7mm 0 3mm;break-after:avoid}
 h3{font-size:11.5pt;break-after:avoid}p,li{orphans:3;widows:3}table{font-size:9pt;line-height:1.5}
 th,td{padding:2.1mm 2mm}thead{display:table-header-group}tr{break-inside:avoid}
 .caption,figcaption{font-size:8.5pt}.refs{font-size:8pt}.badge{font-size:8.5pt}
 figure{break-inside:avoid;margin:4mm 0}figure img{max-height:88mm;width:auto;max-width:100%;margin:auto}
 footer{display:none}a{color:inherit}.portfolio section+section{break-before:page}
 .research section:last-of-type{break-inside:avoid}
 .interview section:nth-of-type(2),.interview section:nth-of-type(3){break-before:page}
 .portfolio h2{margin-top:0}.portfolio figure img{max-height:74mm}
 .portfolio .source-note{font-size:8pt}.doclinks{display:block}
}
"""
NAV='<nav><a href="index.html">材料导航</a><a href="03_portfolio_case.html">作品集</a><a href="02_product_prd.html">产品PRD</a><a href="01_research_summary.html">实验总结</a><a href="04_interview_materials.html">面试材料</a><a href="evidence.html">证据索引</a></nav>'
def wrap(title,subtitle,body,cls=""):
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(title)+'</title><style>'+CSS+'</style></head><body><main class="'+cls+'">'+NAV+'<header><div class="eyebrow">AI AGENT EVALUATION · FINAL MATERIALS · 2026-11-30</div><h1>'+esc(title)+'</h1><p class="subtitle">'+esc(subtitle)+'</p></header>'+body+'<footer>个人研究原型；实现使用AI编程辅助。实验观察、待验证假设与设计建议分开呈现。数据依据见同包证据索引；本次整理未发起模型API请求。</footer></main></body></html>'
source_note=('<aside class="source-note"><p><strong>实验来源：</strong>Day 1：20261130T095513_37ead7991e，'
             '<code>results/smoke_round1_20261130_01/comparison_report.json</code>；'
             'Day 2：day2_20261130T100739_b92d234386，实验目录内<code>rescored_v1_1.csv</code>；'
             'Day 3：day3_20261130T102517_d73b4191db，实验目录内<code>analysis_summary.json</code>。'
             '具体原始任务与评分修正见本包<code>evidence.html</code>中的E01-E15和证据副本。</p></aside>')
for doc in docs:
    sections=[]
    for section in doc["sections"]:
        body=section["body"]
        for token,value in replacements.items():body=body.replace(token,value)
        assert not re.search(r"\{(?:TABLE|FIG|EXPERIMENT)_",body)
        sections.append('<section><h2>'+esc(section["title"])+'</h2>'+body+'</section>')
    if doc.get("paged"):
        sections[-1]=sections[-1].replace("</section>",source_note+"</section>")
    else:sections.append(source_note)
    style_class=("portfolio" if doc.get("paged") else "interview" if doc["filename"].startswith("04_") else "research" if doc["filename"].startswith("01_") else "")
    (OUT/(doc["filename"]+".html")).write_text(wrap(doc["title"],doc["subtitle"],''.join(sections),style_class),encoding="utf-8")
entries=[]
for key,item in ev["registry"].items():
    files=''.join('<li><a href="'+esc(f["copy"])+'">'+esc(Path(f["original_path"]).name)+'</a><br><code>'+esc(f["original_path"])+'</code><br><code>SHA256 '+f["sha256"]+'</code></li>' for f in item["files"])
    entries.append('<section class="source-entry" id="'+key+'"><h2>'+key+' '+esc(item["title"])+'</h2><p>'+esc(item["claim_scope"])+'</p><ul>'+files+'</ul></section>')
external=('<h2>官方文档来源与范围</h2><p>2026-11-30案头查阅；仅支持工具调用协议边界，不支持竞品效果、成本或用户体验排名。</p><ul>'
          '<li><a href="https://api-docs.deepseek.com/guides/tool_calls/">DeepSeek Tool Calls</a></li>'
          '<li><a href="https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling">Qwen Function Calling</a></li>'
          '<li><a href="https://developers.openai.com/api/docs/guides/function-calling">OpenAI Function calling</a></li></ul>')
(OUT/"evidence.html").write_text(wrap("实验数据与证据索引","E01-E15 · 原始路径、只读副本及SHA256",'<p>本包复制证据，不改动原件。图表文件与原图字节哈希一致。不同实验、不同评分版本不混合计算。</p>'+''.join(entries)+external),encoding="utf-8")
cards=[]
for doc in [docs[2],docs[1],docs[0],docs[3]]:
    desc={"03_portfolio_case":"六页阅读路径，突出问题、测试、反证与产品决策，适合招聘方先读。",
          "02_product_prd":"4个P0与1个P1模块，含交互、异常、验收、埋点、优先级与证据对应。",
          "01_research_summary":"完整方法、指标、三轮结果、典型失败与评分修正，供深入追问。",
          "04_interview_materials":"90秒/3分钟稿、10个面试问答、边界解释与简历摘要。"}[doc["filename"]]
    cards.append('<article><h2>'+esc(doc["title"])+'</h2><p>'+desc+'</p><p><a href="'+doc["filename"]+'.html">本地HTML</a> · <a href="'+doc["filename"]+'.pdf">PDF投递版</a></p></article>')
body=('<p><strong>关键判断：整版Prompt C未显示整体提效，产品优化应优先解决执行机制。</strong></p>'
      '<p>本包仅基于既有真实记录整理：3轮阶段、42次选取子集任务执行、20条标准任务和2条修订任务。'
      '没有新增模型实验，没有把字段校验称为独立人工语义准确率，也没有将小样本推广为模型总体结论。</p>'
      '<div class="doclinks">'+''.join(cards)+'</div><h2>证据与使用</h2>'
      '<p><a href="evidence.html">证据索引</a> · <a href="metrics_by_round.csv">按轮次指标CSV</a> · <a href="verified_evidence.json">核对后数据JSON</a></p>'
      '<p>建议先发送作品集PDF，按岗位需要补充PRD；研究总结与证据包用于追问。HTML可离线打开和编辑；所有图表来自原实验文件。'
      '不需要运行任何Python实验脚本，也不要为演示重新消耗API额度。</p>'
      '<p>实验标签：Day 1自动初筛；Day 2以v1.1修正后的产物/字段校验为准；Day 3同轮B/C对照。'
      '没有计算跨轮次“总体提升率”。待验证产品假设与设计建议在PRD中逐项标注。</p>')
(OUT/"index.html").write_text(wrap("AI Agent 产品研究与求职材料","招聘方阅读入口 · 仅整理既有证据，不运行模型",body),encoding="utf-8")
print("Generated HTML documents:",4,"; evidence entries:",len(entries),"; reused charts:",len(ev["charts"]))
