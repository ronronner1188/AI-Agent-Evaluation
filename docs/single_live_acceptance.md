# 第四步：一次真实T13端到端验收

本入口只允许T13、Prompt B、DeepSeek，用户输入从当前data/test_cases.json读取，不自行缩写为旧输入。当前后端为python_mock，不是真实MCP。真实调用可能产生API费用。

## 不计费配置核对

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.run_single --case-id T13 --prompt-version B --provider deepseek --check
```

仅报告密钥已配置/未配置，不显示密钥或片段。读取本地配置不请求模型，也不调用连接预检。2026-12-04核对的官方文档：

- https://api-docs.deepseek.com/guides/tool_calls/：OpenAI兼容客户端、deepseek-flash、官方base_url、thinking.type=disabled及函数工具调用流程。
- https://api-docs.deepseek.com/api/create-chat-completion/：当前模型名、max_tokens、temperature、tools、tool_choice及工具结果回传格式。

当前配置deepseek-flash、https://api.deepseek.com、max_tokens=2000、thinking=disabled、temperature=0.1与上述文档相容，不更改模型或档位；文档兼容不等于账户权限已由试调用验证。

## 唯一真实运行命令

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.run_single --case-id T13 --prompt-version B --provider deepseek --live
```

该命令只在用户授权本次任务后运行一次。总模型请求最多6次，包含最终回答请求；每次最多2000输出Token。SDK max_retries=0；不做计费预检、不自动切换供应商、不循环重复实验。最后一次请求使用tool_choice=none，未完成或仍请求工具时标记不完整/轮次上限，不冒充成功。

Prompt B保留；只广告并执行search_files/read_file，不开放write_file/append_file，不执行T16或生成业务文件。模型消息仅有系统Prompt B、T13用户输入及它自己实际调用产生的工具结果；标准答案和评分规则只留在本地快照，用于事后评分。

## 独占与记录

新目录为results/single_acceptance/live_T13_B_<UTC时间>_<UUID>/。其父目录中的step4_T13_B_deepseek_once.lock采用独占创建，成功、失败或中断后都不自动删除。重复命令被拒绝；需要再次真实调用时必须先报告原因、取得新的用户授权，不能自行删锁重跑。

config.json包含execution_mode=live_api、tool_backend=python_mock、T13/B、配置及实际模型标识。保存case_snapshot.json、source_snapshot.json和源码快照；progress.json在请求前、响应后及每次工具执行后及时检查点。request_logs冻结每次实际发送的messages，便于核对两份PRD工具内容是否已经回传模型。

任务结束无论成功或失败，保存raw_result.json、score.json、raw/deepseek_B_T13.json；缺失usage和未知价格保持null，失败后不自动重试。后续核对说明另存新文件，不覆盖原始证据。

## 离线验证

新增tests/test_run_single.py：模拟响应和临时目录验证仅执行T13、初始消息无答案泄漏、两份PRD回传、6次请求总上限、API异常后保存、持久化锁拒绝重跑、拒绝写文件工具、SDK关闭重试及配置检查不触发模型请求。测试中的live_api字段仅用于验证生产入口的序列化逻辑，临时输出不会放入正式实验目录，也不代表真实API已验收。

真实调用前：新增6个方法全部通过；全量161项，160通过、0失败、1项因Windows符号链接权限跳过，原有155项均保留。subTest不额外计数。

## 本次唯一真实结果与离线评分修复

实验编号：live_T13_B_20261204T134008_30b4bf73b2。

目录：results/single_acceptance/live_T13_B_20261204T134008_30b4bf73b2/。

API正常返回3次，实际返回模型标识deepseek-flash。第1次回复发出两次search_files，第2次回复发出两次read_file，Python均实际成功执行；第3次请求的messages含两份PRD的完整读取结果及相应tool_call_id。最终回答的新增需求表恰好为R13批量导出、R14高级搜索筛选、R15异常操作提示；原有R01–R12仅出现在数量/保留说明中，没有混入新增表。

Token为输入1959、输出375、总计2334，usage_complete=true；任务耗时6.320430秒，API耗时5.762684秒，工具耗时0.003747秒。cost.amount/currency保持null，原因pricing_not_configured，不声称本次调用免费。

初次自动评分为0，存在评分器误判：它扫描全文，把原有编号范围及解释性重复范围误当成新增项/重复项，且仅接受数量单位“项”，未识别“条”。真实API与工具链已成功，这一评分结果与原始证据不一致，不能隐藏。

修复仅限离线评分：T13存在明确新增需求章节时，仅在该章节核对新增清单，后续保留说明不参与新增项判定；数量接受“项/条”。新增回归场景验证正确表格得2分，而新增表中真的混入旧需求、编号名称错配或数量错误仍得0分。

对已保存的同一次raw_result.json离线复评分为2/2，未重新调用模型。score.json及raw/deepseek_B_T13.json中的原始0分均保持原样；修复后评分另存score_rechecked.json，修复源码另存offline_regrade_source.json，核对结论及原始文件哈希保存acceptance.json。config.json记录原始配置；raw_result.json、progress.json保存原始回复/工具日志/请求消息/用量/耗时；源码、任务和来源快照均已保存。

调用锁保留，未重跑T13、未调用其他供应商、未执行其他正式任务，workspace为空，没有业务文件输出。本次仍是live_api + python_mock，不是真实MCP实验。真实链路成功与原评分误判分别如实记录。

离线修复后：tests/test_run_single.py共7项全部通过；全量162项，161通过、0失败、1项因符号链接权限跳过。原始回复和原始评分的SHA256在离线复评分前后不变；保存的JSON未包含配置中的API Key；既有模拟工具及project_log.txt哈希不变。
