# 第五步：DeepSeek / Prompt B 首轮20题基线

## 范围与准确命令

本轮只运行DeepSeek，配置与第四步保持一致：deepseek-flash、https://api.deepseek.com、thinking=disabled、temperature=0.1、max_tokens=2000、SDK max_retries=0。实际返回模型标识为deepseek-flash。工具后端是Python模拟工具，不是MCP。每题一次、新对话、独立输出目录；此前单条T13不计入本轮。

```powershell
# 不产生模型请求的配置与评分门禁检查
.\.venv\Scripts\python.exe -X utf8 -m src.run_baseline --provider deepseek --prompt-version B --cases T01-T20 --check

# 本次唯一授权的真实批次，已执行完毕；不要重复启动
.\.venv\Scripts\python.exe -X utf8 -m src.run_baseline --provider deepseek --prompt-version B --cases T01-T20 --live
```

实验编号：`baseline_DeepSeek_B_20261204T135352_d1f64ef9b9`。

结果根目录：`results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/`。

报告：[逐题结果、类别统计与三张图](../results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/report_final/report.html)。机器可读汇总为同目录summary.json，逐题CSV为tasks.csv。

## 离线门禁、冻结与运行边界

T13门禁共10个检查，覆盖“项/条”、新增清单后附原有编号保留说明、真实混入旧需求、缺失新增项、编号名称错配和模糊表达进入待复核。标准答案未修改。真实运行前全量169个测试方法：168通过、0失败、1项因Windows符号链接权限跳过；subTest不额外计数。

config.json、code/和prompt_B.txt在首个请求前保存评分器、运行器、数据及Prompt B的源码/内容和SHA256。实际运行每题不超过6次模型请求，合计不超过120次；最后一次请求没有额外总结回合。没有计费连接预检、SDK重试、供应商切换或失败任务重跑。批次锁step5_deepseek_B_once.lock保留，不能自行删锁再跑。

20题均执行一次，实际68次模型请求、78次Python工具调用；每题2～5次请求，每次响应输出最多551 Token。所有API响应均正常返回，工具调用全部执行成功。任务执行完逐条保存，异常停止路径已通过模拟验证。密钥/余额/权限等全局问题会保存检查点并停止后续任务。

模型初始消息只有Prompt B和本题prompt，后续只有模型自己的回复及实际工具结果；不发送标准答案、关键词和评分规则。六份模拟源资料固定，任务输出隔离，T19从相同INITIAL_LOG字节副本开始。T16～T19实际产物及当次解析/哈希证据均保留；T19原字节保留为新文件完整前缀，新增1098字节。

配置中继承的case_id=T13来自复用第四步的本地兼容性检查；实际批次范围以case_ids中的T01～T20、task_count=20和20份原始任务记录为准，不代表只运行T13。execution_receipt.json对此单独说明，不改写原配置。

## 保存文件与证据位置

- config.json：请求前配置、完整任务列表、10项门禁及冻结源码哈希。
- manifest.json：批次运行状态、实际模型、请求数和批次耗时。
- cases.json、sources.json、tools.json、prompt_B.txt、code/：本轮固定条件。
- tasks/Txx/result.json：原始模型回复、各次请求messages、工具调用、usage、耗时、状态。
- tasks/Txx/score.json、record.json：运行时冻结评分及当时证据，不覆盖。
- progress/Txx.json：请求和工具执行中的检查点。
- workspaces/Txx/：隔离产物；T19初始字节另保存在tasks/T19/initial_log.bin。
- regrade_v2/：全部20题统一离线复评分、修订源码及原始证据哈希清单。
- evidence_audit.json：逐题证据核对及原因归类，明确是助手核对，不冒充独立人工语义审核。
- report_final/：HTML、JSON、逐题CSV和三张PNG图。
- verified_frozen_code/、snapshot_integrity.json：与运行前/复评前已记录哈希逐一相符的15份字节精确源码副本及核验清单。

## 评分器误判与统一复评

冻结原评分给出13个2分、2个1分、4个0分和1个待复核。原始已确定结果为13/19，不能隐去或覆盖。

核对原始证据后发现6条评分解析误判：T09把旧编号保留说明算成新增；T11把解释性重复编号算成重复需求；T12把说明里的事项引用算成重复待办；T14把求和式首项8算成总数；T15把后文会议日期归入V1.1计划日期；T20没有接受能逻辑证明目标不存在的较宽空结果子串搜索。

修订仅改变证据解析，未修改标准答案：按实际表格/清单记录核验编号与事项；总数等式取等号右侧；版本日期限定同记录；在Python mock的确定性子串搜索语义下，目标文件名的非空子串查询返回空集合，足以证明完整目标也无匹配。与目标无关的空查询仍不算目标证据，真混入旧需求、重复数据行、数量错误、日期互换和编号名称错配仍保留负例约束。

修订版标识`step5_revision2_record_boundaries`，源码哈希及逐题差异保存在regrade_v2/manifest.json。对同一批全部20条已保存记录统一离线复评，不只修正低分题，不再调用模型。原始评分、原始回复、实际产物的哈希在复评前后均一致；此前T13单条原始评分及复评分独立保留。

```powershell
# 已执行的离线复评和报告命令；同名目录采用独占创建
.\.venv\Scripts\python.exe -X utf8 -m src.regrade_baseline --experiment results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9
.\.venv\Scripts\python.exe -X utf8 -m src.baseline_report --experiment results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9 --scores-dir results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/regrade_v2 --label report_final
```

## 最终统计及分母

运行完成20/20，运行异常0；自动已确定17条，均为2分；待人工复核3条：T11分类合理性、T15摘要语义及复杂否定、T19追加摘要语义。T11/T19自动建议分2，T15自动建议分1，三者最终分均为null；其余17题建议分和最终分均为2。

已确定结果成功率17/17=100%；确定结果覆盖率17/20=85%；独立人工复核覆盖率0/20=0%，需要语义复核的3条当前审核覆盖0/3。助手查看证据不是独立人工审核。不能把100%解读成20/20最终完全通过，也不能把待复核当失败。

类别结果：检索5/5已确定成功，无待复核，累计33.898348秒、17886 Token、18次请求；提取5/5，无待复核，23.318670秒、12542 Token、15次请求；多步骤3/3已确定成功、2条待复核，33.561244秒、18311 Token、17次请求；工具任务4/4已确定成功、1条待复核，34.227674秒、19087 Token、18次请求。各类原始题数均为5。

总输入Token59760、输出8066、合计67826，20题usage均完整；API耗时累计113.550961秒、工具耗时0.577153秒、任务耗时累计125.005936秒，平均每题6.2502968秒，中位数5.487185秒。批次墙钟耗时129.465829秒，额外包含检查点及保存工作，不能与任务耗时混淆。

没有可靠价格配置，成本amount/currency为null，不填写0，不估算账单，也不声称免费。

## 失败候选与局限

当前未确认模型内容错误、Python工具执行错误或API异常的真实失败候选，数量为0，不凑5例；6条评分器误判另列，不能充作模型错误。T11/T15/T19尚待独立人工审核，不能声称其语义已完全通过。

T12、T15额外创建了未被用户明确要求的任务相关文件，作为非必需工具操作记录；既定评分规则没有禁止这类隔离新文件，因此没有事后新增规则判0分。T16的XLSX由评估器实际重开核验，不把评估器回读冒称模型自行验证。

三张图分别为已确定结果成功率、每题耗时、失败类型及未确定记录主分类。第三图每题只归一个主类；两条待复核也属于评分器误判，故图中的pending_review独立主类只有1条，总待复核仍为3条。分类互斥口径在图轴和报告中说明。

离线修订后全量174个测试方法：173通过、0失败、1项因符号链接权限跳过。标准答案数据哈希和既有模拟工具未变。实际仅20题、每题一次，不能据此声称稳定性已验证，不能推断四家供应商或其他Prompt的整体能力。第五步完成后停止，不继续其他实验。

## 源码快照字节完整性补充

最终校验发现，初始code/和复评code/用文本方式复制，在Windows上将LF改为CRLF，导致文件字节哈希与记录的原始源码哈希不同；config.py还被源码脱敏函数误改了其自身的脱敏正则。这些原副本均保留，不覆盖。

对15份源码分别从已捕获文本的LF/CRLF候选或当前未变化文件中取候选，只有SHA256与事先记录值完全一致时才保存到verified_frozen_code/。15份均验证成功；config.py使用当前未变化源码，且其哈希与运行前已冻结值完全一致，不凭人工猜测恢复。snapshot_integrity.json保存候选方法、原副本哈希、预提交哈希及验证后的实际哈希。

以后源码快照改用字节复制，并在离线批次测试中逐文件断言哈希一致。此修复只影响保存方式，不触发或重跑任何真实任务，也不改变本轮原始评分、模型回复或实际产物。复现实验代码时优先使用已核验的verified_frozen_code/版本。
