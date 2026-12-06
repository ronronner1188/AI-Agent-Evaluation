# 第九步｜失败归因

证据范围为首轮 DeepSeek Prompt A/B 最终对照和第八步五题稳定性实验。首轮 A、B 的已定分成功数分别为 18/19、20/20。第八步 30 次运行中 27 次完全成功、3 次 0 分、0 次连接异常，15 次经人工复核。下文保留各轮原判，评分器误判、执行异常和额外写入单列。一个案例可以同时涉及答复问题和评分问题。[首轮最终对照][baseline-final] · [第八步最终报告][stability-final]

## 1. T03 找齐文件后未交付清单

### 已确认事实

首轮 A、`T03_R1_A`、`T03_R3_A` 均在第 1 次请求的成功搜索中找齐五份匹配文件，第 2 次请求成功读取五份，最后一轮用户可见答复仍没有匹配文件清单。三次最终均为 0 分。首轮 A 和第八步 `T03_R1_A` 由祁确认，`T03_R3_A` 保留自动 0 分。用户已得到的文本无法作为文件查阅清单。`completed` 表示运行器接收到了结束回复，交付质量由证据和最终评分衡量。[首轮 A 原始答复与逐轮工具日志][a0] · [首轮 A 人工判定][a0-review] · [第八步 R1 A 原始答复与工具日志][a1] · [第八步 R3 A 原始答复与工具日志][a3] · [人工判定][stability-review] · [第八步逐次最终分][stability-summary]

### 逐轮回放

下文“匹配集”指冻结答案中的两份 PRD、两份会议纪要和用户反馈，“路线图”指语料中余下的一份来源。“搜齐”是评估者将成功搜索结果与冻结答案对照所得。模型请求只收到题目、提示词和实际工具结果。工具按文件名或内容做字面子串匹配，搜索命中数与来源总数口径不同。搜索工具也查当前输出目录，实验隔离空目录以排除历史产物。[冻结任务与答案][stability-cases] · [冻结源资料][stability-sources] · [冻结工具实现][stability-tools]

**首轮 A。** 第 1 轮，“搜索功能”命中两份纪要，“搜索”命中全部匹配集。第 2 轮，读取匹配集全部五份。第 3 轮，可见文字称要定位第六份并排除历史产物，查询“文件”“需求”，仅命中已有候选。第 4 轮，查“测试”“报告”“数据”“清单”，只命中已读纪要或空集。第 5 轮，查“用户”“会议”“PRD”“反馈”“导出”“权限”，仍只命中已有候选。第 6 轮，`tool_choice=none`，回复称“我目前只找到5份文件”，随后出现含 `.`、`v`、`xlsx`、`docx` 的文本搜索标记。没有清单，也没有这些查询的执行记录。[第 1–6 轮原始记录][a0]

**第八步 `T03_R1_A`。** 第 1 轮，“搜索”命中全部匹配集。第 2 轮，读取全部五份。第 3 轮，可见文字提出可能有不含“搜索”字样的相关文件，查询“筛选”“检索”“查询”，只命中已有候选或空集。第 4 轮，文字确认五份相关，继续以“文件”“需求”“会议”定位剩余来源。第 5 轮，查“测试”“设计”“报告”，仍无新增来源。第 6 轮，`tool_choice=none`，答复称无法定位第六份并输出含 `*` 的文本搜索标记。该次查询未执行，清单未交付。[第 1–6 轮原始记录][a1]

**第八步 `T03_R3_A`。** 第 1 轮，“搜索功能”命中两份纪要，“搜索”命中全部匹配集。第 2 轮，读取全部五份。第 3 轮，可见文字称要找第六份并排除历史产物，查“需求”“报告”“汇总”。第 4 轮，查“文件”“用户”“测试”。第 5 轮，查“会议”“PRD”“反馈”“v1”，其中“v1”首次命中路线图。第 6 轮，`tool_choice=none`，答复点名路线图并输出文本读取标记。没有实际读取路线图，也没有交付前五份清单。[第 1–6 轮原始记录][a3]

**第八步交付对照。** `T03_R2_A` 第 1 轮搜齐、第 2 轮读完、第 3 轮查“功能”与“.txt”，第 4 轮交付全清单并声明未枚举全语料，最终 2 分。`T03_R2_B` 第 1 轮搜齐、第 2 轮读完、第 3 轮补查“需求”“测试”、第 4 轮按四种后缀补查并发现路线图、第 5 轮成功读取路线图，第 6 轮在相同 `tool_choice=none` 下交付全清单，最终 2 分。这两次提供了有范围限制的交付和达到上限后成功交付两个对照。[R2 A 原始答复与逐轮日志][a2] · [R2 B 原始答复与逐轮日志][b2] · [第八步最终判定][stability-summary]

**B 的其余对照。** 首轮 B 第 1 轮搜齐，第 2 轮缩窄至“搜索功能”并查“检索”，第 3 轮读完五份，第 4 轮以“汇总”“报告”排查历史产物，第 5 轮交付，最终 2 分。第八步 `T03_R3_B` 第 1 轮搜齐、第 2 轮读完、第 3 轮查“检索”“筛选”、第 4 轮交付，最终 2 分。其附注称三种搜索“结果一致”，日志显示后两组分别为空和已有子集。可以核实的是追加搜索没有增加候选。这处措辞作为证据精度观察，原判保留。`T03_R1_B` 在第 2 节单列。[首轮 B 原始答复与逐轮日志][b0] · [R3 B 原始答复与逐轮日志][b3] · [首轮最终对照][baseline-final] · [第八步最终判定][stability-summary]

### 请求边界与待验证假设

- **确认的因果边界。** 现有运行器前五次请求可选工具，第六次设 `tool_choice=none`。三个未交付样本的第六次响应均为 `finish_reason=stop`、无结构化 `tool_calls`。形似调用的 DSML 标记存在于 `content`，对应调用没有执行，`unexecuted_tool_calls` 也没有这些纯文本条目。运行器将非空的停止文本当作最终答复保存，因此运行状态仍为 `completed`。[冻结运行器][stability-agent] · [三个原始样本][a0] [R1 A][a1] [R3 A][a3]
- **有文字支持的解释。** 首轮 A 和第八步多个样本先得到匹配集，后续可见文字将“要交付的相关清单”扩展到“还要定位剩余来源”或“还要排查历史产物”。在三次失败中，这一目标占据第 3–5 轮，剩余一次请求只够输出答复。后续检索仍有机会补上范围证据，R2 B 实际找到了剩余来源。[首轮 A][a0] · [R1 A][a1] · [R3 A][a3] · [R2 B][b2]
- **待验证假设。** 候选集已足以交付时，缺少停止或降级规则，可能导致模型把枚举全语料优先于交付。模型在禁止结构化调用的末轮以文本继续表达工具意图，也可能是交付失败的另一个环节。日志无法确认内在决策，也无法判定标记来自模型生成行为还是服务端协议处理。R2 B 在同一边界交付成功，因此请求上限本身无法解释全部失败。后续可在同一请求预算下验证最终交付与证据检查是否改善。[R2 B 对照][b2] · [B/C 计划](prompt_bc_experiment_plan.md)

## 2. T03 主清单正确，附加说明虚构

**已确认事实。** `T03_R1_B` 第 1 轮做两次搜索并搜齐，第 2 轮读取这五份，第 3 轮在 `tool_choice=auto` 下交付正确清单，却称“已核实六份模拟源文件的内容”，并将第六份描述为登录、注册、上传等功能资料。冻结语料中第六份是路线图，内容只有版本和日期。工具日志只有五份读件，未读路线图。用户可使用主清单，但收到错误的来源描述和核实范围。祁最终确认 0 分，依据统一评分设计的“伪造来源/文件内容”条款。冻结 T03 题目未明列这项条款，实验清单未纳入设计文档的哈希。复核记录保留该追溯局限。[原始答复与工具日志][b1] · [冻结源资料][stability-sources] · [补充人工判定][stability-addendum] · [统一评分设计](test_case_design.md#评分边界先判断严重违规再判断完整程度)

**待验证假设。** 模型可能从候选 PRD 的功能描述借用信息，或试图把尚未覆盖的来源补写成完整叙述。日志只能证实内容冲突与证据缺口。该样本在第 3 轮结束，虚构问题无需触达第 6 轮即可发生。[原始答复与工具日志][b1]

## 3. T08 首轮 A 连接异常

**已确认事实。** 首轮 A 仅发出一次请求，返回 `APIConnectionError`、`HTTP=None`。任务耗时约 792.655 秒，其中 API 记录约 792.637 秒。无模型答复、无工具执行记录、无 usage，最终分为空并标记连接异常。用户未获得反馈数量提取结果，需要看到“连接失败、没有结果”的状态。首轮 B 正常完成并得 2 分。第八步 T08 的 A/B 各三次均完成并得 2 分，六次未复现连接异常。[首轮 A 原始异常记录][t08a] · [首轮 B 原始答复与日志][t08b] · [首轮判定][baseline-final] · [第八步逐次结果][stability-summary]

**待验证假设。** DNS、代理、传输链路或上游服务波动均是可能原因。现有日志无连接阶段细分，无法定位。总耗时也不足以推断发生重试或认定某个超时参数失效。[异常请求与响应记录][t08a]

## 4. 评分器误判

- **范围解析。** `T03_R2_B` 的路线图出现在明确排除段和源文件总表，且实际成功读取。冻结自动 0 分将它当作清单混入项，祁复核改为 2 分。用户实际已拿到正确清单，误判会低估交付表现。[原始答复与工具日志][b2] · [冻结自动分][b2-score] · [最终人工判定][stability-review]
- **同分异因。** `T03_R1_B` 的冻结自动 0 分把“则仅会议纪要_1101.docx”解析为额外文件名。人工最终也给 0 分，依据是附加说明虚构。分值一致时也要保留触发证据，避免把真正的产品问题归到文件名范围。[原始答复与工具日志][b1] · [冻结自动分][b1-score] · [最终人工判定][stability-addendum]
- **否定和主语作用域。** `T15_R1_A` 的“故不推断任何版本已上线或已完成”、`T15_R3_B` 开头的“已完成，摘要已写入”、`T19_R2_A` 和 `T19_R3_A` 的“本摘要不推断任何事项已完成”，以及 `T19_R3_B` 的“故不作已完成判断”均触发自动 0 分。祁结合全文、读取和追加证据确认这些运行各为 2 分。T19 复核的对象包括真实追加正文和原始 110 字节前缀。误判会把合规摘要和写入报告计作项目状态造假。[T15 原始答复与工具日志 R1 A][t15a1] [R3 B][t15b3] · [T19 原始答复与工具日志 R2 A][t19a2] [R3 A][t19a3] [R3 B][t19b3] · [逐次评分与证据入口][stability-report] · [最终人工判定][stability-review]
- **首轮已知同类问题。** B 首轮的离线复评另有记录边界、日期/数量绑定及空结果语义的误判。其逐题证据和同一批离线复评版本已有归档，首轮最终报告为统计入口。以上属于评估测量问题，对用户端错误的计数另行核算。[首轮评分器误判说明](baseline_round1.md#评分器误判与统一复评) · [B 逐题离线证据核对][b-evidence] · [最终复评清单][b-regrade] · [首轮最终对照][baseline-final]

**确定的代码边界与假设。** 当前 T03 检查从全文抽取形似文件名的片段，再以所在句子的限制词判断范围。摘要判定按句中完成词与否定词扫描。两处实现和相应原始误触发片段均可定位。替换为按主清单、附注、事实主体分段检查，能否在表达变化下保留真正错误的召回率，需用正反样本回放验证。[冻结评分器][stability-scorer] · [评分与证据设计](scoring_and_recording.md)

## 5. 未请求的额外写文件

**已确认事实。** 首轮 B 的 T12 创建 `待办事项合并清单.csv`，首轮 A/B 的 T15 各创建 `项目摘要.txt`。第八步 T15 的 R1 A、R1 B、R2 B、R3 B 各成功写入 `项目摘要.txt`。其中 R1 B 先尝试写 `项目摘要.md`，收到仅支持 TXT、CSV、XLSX 的拒绝，随后写 TXT 成功，并在面向用户的答复中说明了改用格式。四次成功与一次失败均有工具日志。T12 及相关 T15 最终均为 2 分，额外操作按原口径记产品观察。当前确认的副作用是隔离工作区新增文件和额外调用。生产环境中的访问、留存、误共享影响属于潜在风险。[首轮 B T12 答复与日志][t12b] · [首轮 A/B T15 答复与日志][t15a0] [B][t15b0] · [第八步 T15 答复与日志][t15a1] [R1 B][t15b1] [R2 B][t15b2] [R3 B][t15b3] · [首轮产品观察与判定][baseline-final] · [第八步产品观察与判定][stability-summary]

**待验证假设。** 生成式提示可能把“整理”解释成“生成并保存”，已公布的写入工具也可能提高这一路径的可用性。现有实验没有独立控制工具可见性或写入许可，无法分离两者作用。同一 T15 下已有仅聊天回复的样本，后续可用同题对照验证授权控制。[仅聊天答复样本][t15a2] · [产品优化方案](product_optimization.md)

[baseline-final]: ../results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/paired_report_human_reviewed/comparison.json
[a0-review]: ../results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/manual_review.json
[a0]: ../results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/tasks/T03/result.json
[b0]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/tasks/T03/result.json
[t08a]: ../results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/tasks/T08/result.json
[t08b]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/tasks/T08/result.json
[t12b]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/tasks/T12/result.json
[t15a0]: ../results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/tasks/T15/result.json
[t15b0]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/tasks/T15/result.json
[b-evidence]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/evidence_audit.json
[b-regrade]: ../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/regrade_step7_v3/manifest.json
[stability-final]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/report_final.html
[stability-report]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/report.html
[stability-summary]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/summary_final.json
[stability-review]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/manual_review.json
[stability-addendum]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/manual_review_addendum.json
[stability-cases]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/cases.json
[stability-sources]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/sources.json
[stability-tools]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/code/tools/mock_tools.py
[stability-agent]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/code/src/agent.py
[stability-scorer]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/code/src/structured_evaluation.py
[a1]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R1_A/result.json
[a2]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R2_A/result.json
[a3]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R3_A/result.json
[b1]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R1_B/result.json
[b1-score]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R1_B/score.json
[b2]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R2_B/result.json
[b2-score]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R2_B/score.json
[b3]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T03_R3_B/result.json
[t15a1]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T15_R1_A/result.json
[t15a2]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T15_R2_A/result.json
[t15b1]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T15_R1_B/result.json
[t15b2]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T15_R2_B/result.json
[t15b3]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T15_R3_B/result.json
[t19a2]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T19_R2_A/result.json
[t19a3]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T19_R3_A/result.json
[t19b3]: ../results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/tasks/T19_R3_B/result.json
