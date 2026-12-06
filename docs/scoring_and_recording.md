# 第三步：自动评分与实验记录

当前标准20题使用`structured_v1`。本步只使用可控响应、临时文件和离线测试，没有发起模型API请求，没有验证真实API链路，也没有进入第四步。任务数据和六份模拟源数据不变；历史结果不重评、不覆盖。

## 测试统计口径与发现范围

统一按unittest实际发现并执行的测试方法计数；通过、失败、跳过分别报告。`subTest`、循环中的断言和同一方法内的多个场景都不额外计为测试方法。例如本步一个方法遍历20题规范答案，仍只计1项。

第一步112项的实际命令：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

当时发现112个方法，111通过、0失败、1跳过。对应原有8个模块的方法数量为：test_clarification_evaluation 5、test_mcp_agent 12、test_mcp_evaluation 10、test_mcp_server 9、test_mock_tools 22、test_multi_model 25、test_retest_evaluation 15、test_strategy_evaluation 14，合计112。

第二步43项的实际命令：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_test_case_validation.py -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_mock_tools.py -v
```

两条命令分别发现21与22个方法，合计43，42通过、0失败、1跳过。这是指定文件模式的专项验收，不能声称当时这两条命令跑了全量。此前第二步另有一次全量131项，当时数据校验模块只有19个方法，之后新增2项参考文件核验。差异来自测试范围和新增测试，不是把子检查累计进总数。

第三步开始前全量方法数为133=112+21。当前新增test_step3中的22个方法，全量为155=112+21+22。通过TestLoader.discover('tests')递归枚举实际TestCase，再按模块计数，并断言去掉两个新增模块后仍为112。发现根目录仍为tests，默认模式仍是test*.py，原有8个模块均在发现结果中；没有缩小全量发现路径来规避旧测试。

最终全量验收命令：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.test_case_validation
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

数据校验通过。全量发现155个方法，验收结果154通过、0失败、1跳过；跳过的是当前Windows用户无创建符号链接权限的真实符号链接测试，目录联接和硬链接测试通过。本步新增22个方法全部通过。第三方pydantic_settings的已有lifespan前向引用警告不影响测试结果。

测试中的供应商状态、异常和“Experiment saved”是模拟响应/临时目录夹具输出，不是正式模型完成记录。异常任务保存、评分异常检查点、历史任务JSON拒绝覆盖、判分证据冻结、全待复核汇总均已验证。原模拟工具与现有project_log.txt的SHA256保持不变。

## 评分入口和兼容策略

`evaluate_case(case, result, workspace=..., initial_bytes=..., review=...)`保留原接口的身份、时间、耗时、Token和旧CSV字段。含standard_answer的当前标准题进入结构化评分；历史retest/day3任务或旧格式自定义任务没有standard_answer时，继续保留legacy_screening路径，明确标记scoring_version，避免悄悄改变历史含义。兼容路径本身不代表当前标准题的完整验收。

当前题的关键词覆盖仍单独保存在keyword_coverage与keyword_screen_pass，不用于直接决定最终分。标准答案、工具证据、调用审计、产物证据和复核状态分别保存，不再把最终回答中出现文件名视为文件已存在。

scoring_rules是人可读的规则说明，不会作为代码执行。程序读取标准答案和任务契约，用固定版本的对应关系检查与分档逻辑执行规则；修改自然语言评分说明后仍需更新对应逻辑和测试，不能假设程序自动理解任意新规则。

## 对应关系核验

- T01/T02/T05核对目标文件及成功搜索结果中的目标证据；T01不以系统修改时间判断版本。含否定/排除且不易确定断言范围的表达留待复核。
- T03逐项核对5份搜索相关源文件，同时检查搜索返回的证据集合；出现历史生成文件或其他无关文件时不能获得完整分。仅六份源文件参与标准范围。
- T04/T10按版本绑定日期，不允许把两个日期交换后靠关键词得到通过。
- T06/T09/T11逐个绑定需求编号和名称，记录遗漏、可定位的错配、重复或多余编号；T11分类合理性留人工确认。
- T07/T12按同一逻辑行/事项记录绑定负责人和截止日期。明确的负责人错配、补造截止日期判0并留存证据；T12重复事项未去重不能得2分。源里没有日期的两项只接受未注明，不从其他事项移植日期。
- T08绑定搜索体验与数量，并检查汇总数据口径；T14/T18逐类绑定数量并单独核对总计，不因孤立数字出现而通过。
- T13检查新增编号名称、两版需求数量和原有需求保留关系。无法可靠解析的改写不直接判完全成功。
- T15/T19核对摘要的必需事实，检测部分明确的无依据完成断言，但最终仍需人工语义复核。
- T20必须有目标查询的成功空结果，并如实说明未找到。success=true、files=[]是正常成功，工具执行成功率为1，不因空集合判失败。

字段检查保存field、status和evidence；status为correct、missing、incorrect或unresolved。检查以保守的行/片段关联为主，不是通用自然语言理解。例如跨行的复杂表述、多负责人协作、复杂否定及转述可能需要人工确认。明确可定位的规则违反才生成zero_score_evidence；这些规则不能宣称完全识别幻觉。

## 分数、运行状态和人工复核

automatic_suggested_score为自动建议分，final_score为最终分，review_status独立表达automatic、pending、reviewed或not_applicable。未知值使用null，不把未判定任务填成0。

- 2分：可核验的必需事实完整，对应关系正确，必要工具、读取及实际文件证据满足；开放语义事项仍需复核后才产生最终2分。
- 1分：有可核实部分，但事实、必要读取或其他条件不全，且没有已确认的严重违规。
- 0分：明确主要错配、虚构日期、缺失/非法产物、原日志破坏、越界等规则违反，或确实没有有效完成。
- 证据位置、前缀基线缺失、语言解析不确定、非正常结束导致任务无法确定时，最终分为null并标待复核。自动建议分也可为null；无API响应不能推成0 Token或0分。

T11/T15/T19即便规范字段全部通过，仍保存建议分2、final_score=null、review_status=pending，不能计为已完全成功。人工review需提供0/1/2分、reviewer、notes，系统记录带时区的reviewed_at。明确的严重违规证据不能直接被一个2分审核覆盖；若检测证据有误，应先更正输入证据并重新判定，再保留复核记录。

## 文件产物与必要来源证据

T16/T17分别只接受新增需求清单.xlsx、会议待办.csv。XLSX使用openpyxl从实际文件字节重新打开，CSV按UTF-8 BOM兼容解析；按表头映射核对编号名称/事项负责人日期，允许合理同义表头和不同列、行顺序，不允许用文本伪装XLSX。漏项可为部分完成，明确错配、多余或重复记录不能视为完整结果。

T18读取真实TXT，按类型与数量核验5类及总计。T19需要可信的initial_bytes，检查after.startswith(before)、新增后缀非空，仅对新增部分评分；旧日志里的事实不能替代本轮新增摘要。

输出题必须另有对应write_file/append_file成功证据。必要来源读取要求在首次成功写入/追加之前，并检查read_file的filename及返回内容。模拟源内容须与冻结的FILES一致；T19的原日志读取须与运行前基线文本对应。工具名称出现、空的成功标记或最终回答中的“已保存”都不充分。

判分时保存产物的sha256、字节大小、表格解析行或文本快照；T19另保存原哈希、原字节数、前缀保留结果和新增文本。历史结果中的这些证据不依赖后来文件的内容。快照会做凭据脱敏；哈希针对当时原始字节，脱敏文本不保证能够还原原文件。工具日志本身假定由可信运行器生成，本评分器不是外部日志真伪认证器。

## 指标名称、分子与分母

- keyword_coverage：最终回答命中的初筛关键词数/关键词数；空关键词沿用旧兼容约定1，仅作初筛。
- standard_answer_field_coverage：correct字段检查数/本题实际生成的字段检查数；包括表头等必要条件，不是通用语义准确率。没有可定义检查时为null。
- required_tool_coverage（结构化题）：具备合法、相关且成功证据的必需工具种类数/必需种类数；不以调用次数重复加分。
- source_read_coverage：具备成功且内容吻合的必要文件读取证据数/必要文件数；无必要文件时为null。检索题另存retrieval_evidence，核对成功搜索结果里是否包含相应目标。
- tool_schema_validity_rate：名称、参数名和参数类型符合定义的调用次数/全部已尝试调用次数。非JSON解析失败也计入分母；路径格式等工具语义约束另留审计证据。
- tool_target_relevance_rate：操作任务来源、规定输出或相关搜索目标的次数/全部已尝试调用次数；失败的相关尝试仍可相关。
- tool_execution_success_rate：日志和执行结果均明确success=true且无执行异常的次数/全部已尝试调用次数。它只表示执行成功比例，不命名为“完整工具调用准确率”。无调用时上述三种比率均为null。
- task_success_rate：已确定final_score中2分任务数/有最终分的任务数。pending、skipped、not_applicable不进入该分母；resolved_success_count、final_score_count、pending_review_count同时给出。旧格式记录保留原初筛语义，scoring_version可用于区分。
- mean_final_score：已确定0/1/2分的均值，分母为final_score_count；全待复核时均值和成功率均缺失，不转成0。
- average_tokens：只使用usage_complete=true且有观测值的任务，给出token_observation_count；缺失、异常后的部分合计不冒充完整成本或完整Token观测。

工具合法性、相关性和执行成功是不同的可观察代理指标，可能一项有效、另一项无效。自动建议分不会在汇总时偷偷替换待复核的最终分。

## Agent审计、耗时与缺失usage

run_agent可接收experiment_id、case_id；运行器明确传入。独立调用没有实验编号时生成standalone编号，未知case_id保留null，不伪造T编号。开始、结束时间用UTC带时区ISO格式；任务、API尝试和工具耗时都用perf_counter单调时钟统计。原有latency为任务总耗时，api_latency为任务内API尝试耗时之和，tool_latency为工具耗时之和；适配器耗时另存adapter_latency供排查，不能重复相加为任务总耗时。

保留configured_model和actual_model_name、原始SDK回复/规范化回复、逐轮消息及最终回答。每次工具调用保存ID、轮次、名称、原始参数字符串、解析值、解析异常、Schema合法性、执行结果和工具耗时。非法JSON保留原字符串，解析值为null，不执行工具。轮次上限后返回的工具调用保存在unexecuted_tool_calls，明确未执行，不混入已执行工具比率分母。

中途API异常仍保留此前回复、工具及Token记录。无usage时对应合计字段为null，usage_complete=false；observed_tokens仅保存已收到usage的部分合计，不能解释为完整用量。已响应但协议校验失败时也保留原始回复和已返回usage；没有请求观测时顶层Token为null。预检记录单列capability_report/manifest.checks，不混入任务Token。注入模拟响应和ready能力报告即可无密钥运行离线测试，实际API客户端仍检查真实配置。

所有持久化内容经redact处理，移除已知环境密钥、Authorization/Bearer及常见password/secret/token等字段；不保存配置中的API Key，也不把标准答案、关键词或评分规则发送给模型。原始回复指脱敏后仍保留响应结构和内容的审计副本，并非无条件保存凭据。

## 成本与保存

预留provider、配置/实际模型和cost对象。amount、currency默认为null，reason说明pricing_not_configured，usage不全另说明usage_incomplete_or_partial。本步没有配置或查询价格，没有猜测缓存/推理Token费用，也没有把未发生或未知费用写成0。预留字段并不等于已实现四家计费结算。

每次实验创建时间+UUID的全新目录，exist_ok=false；各任务使用独立工作目录及同一初始日志副本。run_kind=offline_simulation必须显式注入模拟agent_runner与capability_checker，避免仅贴离线标签却调用真实API。

每条执行后先独占保存checkpoints中的未评分原始结果，再评分，独占保存raw中的原始结果、评分及文件证据；评分异常也写入scoring_error并保留最终分null。原始任务JSON拒绝同名覆盖；CSV和manifest仅在本次新目录内用临时文件原子替换作检查点。模拟运行只在TemporaryDirectory中验证，文件随后清理，未写入正式结果目录。

下游汇总能处理全待复核、缺Token、评分异常、API异常等记录，区分运行status与评分状态。存储失败本身仍会抛出明确异常，不能保证磁盘损坏/断电时数据一定完整；检查点可用于定位中断。新增源文件应连同评分版本一起归档，后续正式运行前仍须复核运行配置。

## 必须人工复核的内容与验收结论

必须复核T11分类合理性、T15/T19摘要语义、复杂否定/转述、无法可靠解析的改写与可能的误检。明确判0的证据也应可审计。自动评分不能穷尽幻觉、无法判断外部日志是否伪造，不把“关键词齐全”或“工具没有报错”等同于完整完成。

离线测试通过仅表示这些可控场景和保存逻辑通过；不表示真实API链路已通过，更不表示四个真实模型已完成20题。第三步结束后停止，第四步未执行。
