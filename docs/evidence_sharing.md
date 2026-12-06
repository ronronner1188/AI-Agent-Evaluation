# 仓库证据整理说明

- `results/` 和 `experiments/` 收录已整理的实验目录，保留成功、失败、异常、待复核记录和原评分。报告使用仓库相对链接。运行时记录中的历史本机路径是证据字段，可按实验 ID、题号和文件名在相应目录定位。
- 四份打包 ZIP 留在本机。展开后的作品材料、MCP 报告、Day 2 和 Day 3 实验记录已按原目录纳入仓库。独立执行锁也随证据保留。
- `experiments/mcp_index.html` 的分享版将 ZIP 入口链接到对应的展开报告。早期试跑的 `results/smoke_round1_20261130_01/summarize_offline.py` 分享版从可选环境变量 `SMOKE_IDE_CONSOLE_PATH` 读取补充日志位置，去掉了固定的本机 IDE 路径。两个原文件按相同目录结构保存在本机 `tmp/github-upload-originals/`。
- 实验目录里的 `code/docs/` 保存评测时冻结的原始文档，其历史相对链接按原目录结构解释。可从仓库的 [测试设计](test_case_design.md) 和 [B/C 实验计划](prompt_bc_experiment_plan.md) 打开对应证据。
- 本机 `.env`、虚拟环境、IDE 缓存、通用运行日志目录、临时 MCP 调试工作区都由 `.gitignore` 排除。已整理实验目录下的原始日志仍随证据提交。

- ?? Day 2?4 ????? `experiments/mcp_history_baseline.json` ?????????????????????????????????????? stdio ???????????????????
