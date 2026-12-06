# 基于 MCP 的 AI Agent 工具调用测评与产品优化研究

这是一个个人模拟研究。项目用虚构的产品文档、需求清单、反馈和日志，观察 Agent 在检索、信息提取、多步骤任务和文件操作中的表现。重点是追踪失败发生在哪一步：模型是否选对工具、工具是否执行成功、Agent 是否交付了有证据支撑的答案，以及评分器是否准确判断了结果。标准测试集包含 T01–T20，覆盖四类任务。

## 两条执行路径

- **Python 直接调用**。Agent 通过 OpenAI-compatible Chat Completions 获取结构化工具调用，直接在同一 Python 进程执行搜索、读取、创建和追加操作。[Agent](src/agent.py) · [工具实现](tools/mock_tools.py)
- **真实 MCP stdio**。模型仍负责选工具。Agent 通过官方 MCP Python SDK 连接独立的 FastMCP 子进程，用 `tools/list` 获取定义，用 `tools/call` 执行，再把工具结果回传给模型。服务端校验工具参数和文件访问范围，复用同一套模拟资料和文件操作逻辑。[MCP Agent](src/mcp_agent.py) · [客户端](src/mcp_client.py) · [服务端](mcp_server/server.py) · [架构与运行说明](docs/MCP_GUIDE.html)

模拟资料在各任务之间固定。输出目录隔离，创建和追加会留下可复查的文件。模拟资料里的 DOCX/XLSX 名称对应内存文本；工具生成的 XLSX 是实际工作簿。MCP 本地验收还涵盖缺失文件、空搜索和写入边界。

## 已完成的实验与证据

- **DeepSeek Prompt B，Python 基线**。20 题各一次，共 68 次模型请求。原评分和统一离线复评均保留。离线复评时 17 题已确定、3 题待复核。后续复核报告记录了这 3 题的裁决。[实验说明](docs/baseline_round1.md) · [离线复评报告与图表](results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/report_final/report.html) · [后续复核报告](results/baseline_round1/baseline_DeepSeek_B_20261204T135352_d1f64ef9b9/report_human_reviewed/report.html)
- **DeepSeek Prompt A/B 对照与重复测试**。标准 20 题做配对比较，随后选取 5 个重点任务，每题每版各跑 3 次，共 30 个样本。报告记录了搜索已搜齐但答案未交付、附加事实缺乏证据等问题。[20 题配对报告](results/prompt_ab/baseline_DeepSeek_A_20261204T142705_ba1e769d56/paired_report_human_reviewed/report.html) · [重复测试报告](results/prompt_ab_stability/stability_DeepSeek_AB_20261204T150503_7446d0ce81/report_final.html)
- **DeepSeek T03 Prompt B/C 优化验证**。候选 C 要求交付已核实的清单，并明确覆盖范围。B/C 各跑 3 次，最终满分分别为 1/3 和 3/3。报告保留两组全部样本和证据定位。[实验计划](docs/prompt_bc_experiment_plan.md) · [最终报告](results/prompt_bc/validation_DeepSeek_T03_BC_20261205T092940_3b36b08231/report_final.html) · [六次运行记录](results/prompt_bc/validation_DeepSeek_T03_BC_20261205T092940_3b36b08231/records.json)
- **DeepSeek 真实 MCP stdio 基线**。Prompt B 跑标准 20 题，并与此前的 Python 基线按题配对。结果包含进程退出核验、MCP 调用审计、逐题 CSV 和复核说明。两次基线各只有一轮，耗时和 Token 差异应结合运行时间、模型波动和工具返回内容阅读。[本地 stdio 验收](experiments/mcp_step11/mcp_step11_20261205T094922_ef91d32e5f/validation.json) · [stdio 会话证据](experiments/mcp_step11/mcp_step11_20261205T094922_ef91d32e5f/session_events.json) · [基线对照报告](results/mcp_baseline_round1/baseline_DeepSeek_B_mcp_20261205T101343_8be4bf8b44/report_final.html) · [逐题 CSV](results/mcp_baseline_round1/baseline_DeepSeek_B_mcp_20261205T101343_8be4bf8b44/per_case_comparison_final.csv)

模型接入及覆盖范围：

- **DeepSeek** 有本文所列标准 20 题基线、Prompt 对照、重复测试和真实 stdio 记录。
- **千问（Qwen）** 已有兼容接口实现。较早的归档保留了 DeepSeek 和 Qwen 的小范围真实 [试跑](results/smoke_round1_20261130_01/comparison_report.html)、[针对性复测](results/day2_retest_20261130_01/experiments/day2_20261130T100739_b92d234386/report.html)、[早期 B/C 对照](results/day3_prompt_comparison_20261130_01/experiments/day3_20261130T102517_d73b4191db/report.html) 及 [8 题 MCP 专项](experiments/mcp_day4/mcp_day4_20261130T140209_17124be2a2/report.html)。这些批次各自的题集和提示词见对应报告。
- **OpenAI** 有兼容接口配置及离线测试。**Gemini** 有可选的兼容接口配置，另有使用 Google Gen AI SDK 的独立连通性脚本。本仓库暂无这两家的正式任务结果。四模型统一题集、统一条件的重复测评待完成。

## 安装与离线验收

在项目根目录的 PowerShell 执行。现有 Windows 验收使用 Python 3.13。下面的测试和 MCP 验收无需模型密钥，不会发起模型请求。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -X utf8 main.py --help
.\.venv\Scripts\python.exe -B -X utf8 -m mcp_support.run_step11_acceptance
```

MCP 验收自动启动和关闭子进程，创建独立任务目录，并保存协议交互、行为结果和产物哈希。日常离线验证也可使用 `python -m mcp_support.run_offline --stage day2`，将阶段参数改为 `day3` 或 `day4` 即可运行对应验收。

## 模型配置与运行

首次连接模型时，以 [.env.example](.env.example) 创建本机 `.env`，填写所选服务商的 `<PROVIDER>_API_KEY`。示例内的密钥值为空。DeepSeek 提供默认模型和地址，其他服务商需填写账号可用且支持工具调用的 `<PROVIDER>_MODEL`；按账号地区检查 `<PROVIDER>_BASE_URL`。系统环境变量优先。启动参数默认限制为每次最多 6 轮工具交互、2000 输出 Token 和 60 秒 API 超时，SDK 自动重试关闭。配置、温度和思考模式会影响可比性，具体以各批次配置快照为准。[配置实现](config.py)

以下命令会请求模型 API，**可能产生费用**。普通 `--run` 会先执行计费连接检查。正式批次的脚本使用独占执行锁，应通过各自的实验说明查看预算与范围。

```powershell
# 验证 DeepSeek 工具调用往返，可能产生费用
.\.venv\Scripts\python.exe -B -X utf8 main.py --check --providers deepseek
# Python 直接调用路径，单题试跑，可能产生费用
.\.venv\Scripts\python.exe -B -X utf8 main.py --run --providers deepseek --prompts B --cases T13
# 真实 MCP stdio，T13 单题入口，可能产生费用，受一次性锁约束
.\.venv\Scripts\python.exe -B -X utf8 -m src.run_single --provider deepseek --prompt-version B --case-id T13 --tool-backend mcp_stdio --live
```

根目录的 [test_gemini.py](test_gemini.py) 是手动联网脚本，需额外安装 `google-genai` 且可能产生费用。离线测试的发现范围限定为 [tests/](tests/)。

## 评分、复核与局限

标准题采用 0/1/2 分。判分同时参考工具调用、来源证据、字段关系和实际产物。需要语义判断、遇到规格含糊或证据冲突时，保留待复核。评分器修订以同批次全部原始证据离线回放，历史分数和复评记录同时保留。人工复核时逐题对照题面、回答、工具返回和真实文件，记录裁决依据与复核覆盖率。解读成功率时同时查看已确定结果、未决样本与分母。[评分口径](docs/scoring_and_recording.md) · [测试设计与评分规则](docs/test_case_design.md) · [20 条任务](data/test_cases.json)

模拟资料、单轮基线和少量重复样本限制了结果的适用范围。按轮次比较时需考虑题集、工具返回结构、模型版本及采样差异。连接异常、评分解析误判、无证据表述和实际工具失败分别归因。已有用量采用 API 返回的 Token；未配置可靠价格时，费用字段留空。[失败归因](docs/failure_cases.md) · [产品优化方案](docs/product_optimization.md)

[作品材料导航](deliverables/final_materials_20261130/index.html) · [MCP 实验导航](experiments/mcp_index.html) · [证据整理说明](docs/evidence_sharing.md)

GitHub 的文件页面可以查看 Markdown、CSV、JSON 和图表。要浏览 HTML 报告的版式、图表和相对链接，请先克隆仓库或下载仓库 ZIP，再从项目目录打开 HTML。

