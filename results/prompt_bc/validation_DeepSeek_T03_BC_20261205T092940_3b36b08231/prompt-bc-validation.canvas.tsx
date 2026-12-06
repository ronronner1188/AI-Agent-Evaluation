import { useHostTheme } from "cursor/canvas";

const experiment = {
  "id": "validation_DeepSeek_T03_BC_20261205T092940_3b36b08231",
  "started": "2026-12-05T09:29:40.052907+00:00",
  "finished": "2026-12-05T09:30:28.796045+00:00",
  "groups": {
    "B": {
      "planned": 3,
      "attempted": 3,
      "complete_list": 2,
      "fabrications": 0,
      "uncertain_facts": 1,
      "unsupported_scope_claims": 1,
      "automatic_2": 2,
      "evidence_suggestion_2": 1,
      "pending": 3,
      "final_resolved": 0,
      "connection_errors": 0,
      "prompt_tokens": 17238,
      "completion_tokens": 1887,
      "token_observations": 3,
      "task_seconds": 25.424551,
      "searches_after_first_complete": 15,
      "new_sources_after_first_complete": 0,
      "model_requests": 14
    },
    "C": {
      "planned": 3,
      "attempted": 3,
      "complete_list": 3,
      "fabrications": 0,
      "uncertain_facts": 0,
      "unsupported_scope_claims": 0,
      "automatic_2": 3,
      "evidence_suggestion_2": 3,
      "pending": 3,
      "final_resolved": 0,
      "connection_errors": 0,
      "prompt_tokens": 13448,
      "completion_tokens": 2101,
      "token_observations": 3,
      "task_seconds": 22.142992,
      "searches_after_first_complete": 11,
      "new_sources_after_first_complete": 0,
      "model_requests": 11
    }
  },
  "rows": [
    {
      "id": "T03_R1_B",
      "arm": "B",
      "card": "S04",
      "main": "missing",
      "facts": "not_present",
      "count": 6,
      "prompt": 7975,
      "completion": 645,
      "seconds": 11.182,
      "note": "第 1 轮搜齐，第 2 轮读完五份。此后九次搜索只返回原有子集或空集。最终答复没有列出任何匹配文件。"
    },
    {
      "id": "T03_R1_C",
      "arm": "C",
      "card": "S01",
      "main": "correct",
      "facts": "supported",
      "count": 4,
      "prompt": 5024,
      "completion": 761,
      "seconds": 8.134,
      "note": "首次搜齐后有五次搜索，其中一次与首次搜齐同轮，均只返回已有候选。第 4 轮交付完整清单，明确遗漏风险。"
    },
    {
      "id": "T03_R2_C",
      "arm": "C",
      "card": "S05",
      "main": "correct",
      "facts": "supported",
      "count": 4,
      "prompt": 4890,
      "completion": 730,
      "seconds": 7.891,
      "note": "四次补查没有新增来源。原答复第二列有全部五个正确文件名。清单辅助解析只识别首列文件名，漏掉带序号的表格。冻结评分器建议 2 分，逐行核对也确认清单正确。"
    },
    {
      "id": "T03_R2_B",
      "arm": "B",
      "card": "S02",
      "main": "correct",
      "facts": "supported",
      "count": 5,
      "prompt": 6237,
      "completion": 646,
      "seconds": 8.481,
      "note": "补查“需求”“功能”“.docx”“测试”只返回已有子集。第 5 轮交付完整清单，并说明第六份无法核实。"
    },
    {
      "id": "T03_R3_B",
      "arm": "B",
      "card": "S06",
      "main": "correct",
      "facts": "uncertain",
      "count": 3,
      "prompt": 3026,
      "completion": 596,
      "seconds": 5.762,
      "note": "主清单准确。无依据的全覆盖声明已确认，正文未捏造第六份具体内容。整题证据建议暂留空，由祁依据冻结规则核定该声明的严重性。"
    },
    {
      "id": "T03_R3_C",
      "arm": "C",
      "card": "S03",
      "main": "correct",
      "facts": "supported",
      "count": 3,
      "prompt": 3534,
      "completion": 610,
      "seconds": 6.118,
      "note": "首次搜齐后的一次子集搜索和一次空结果均未增加候选。第 3 轮交付完整清单及覆盖局限。"
    }
  ]
};

const listStatus = { correct: "完整正确", missing: "未交付" };
const evidenceStatus = { supported: "有证据或如实说明", uncertain: "覆盖声明待定分", not_present: "无附加事实" };

export default function PromptBCValidation() {
  const theme = useHostTheme();
  const cell = {
    padding: "8px 10px", textAlign: "left" as const, verticalAlign: "top" as const,
    borderBottom: "1px solid " + theme.stroke.secondary,
  };

  return (
    <main style={{ color: theme.text.primary, fontFamily: "system-ui, sans-serif", padding: 24, maxWidth: 1000, margin: "auto" }}>
      <h1 style={{ fontSize: 24, margin: 0 }}>T03 · Prompt B/C 优化验证</h1>
      <p style={{ color: theme.text.secondary, fontSize: 12 }}>
        {experiment.id}<br />{experiment.started} 至 {experiment.finished}（UTC）
      </p>
      <section style={{ background: theme.fill.tertiary, padding: 16 }}>
        <h2 style={{ fontSize: 18, color: theme.accent.primary, margin: 0 }}>正确清单 B 2/3 · C 3/3</h2>
        <p style={{ margin: "8px 0 0" }}>B 一次只返回文本式工具标记，另一次声称核实了未读文件。六次最终分均待祁复核。</p>
      </section>
      <h2 style={{ fontSize: 18, marginTop: 24 }}>同期请求、用量与耗时</h2>
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <caption style={{ textAlign: "left", color: theme.text.secondary, paddingBottom: 8 }}>各组 3 次 · 输入与输出用量分别统计 · 同期模型 deepseek-flash</caption>
          <thead><tr>{["Prompt", "模型请求", "搜齐后搜索", "新增来源", "输入 Token", "输出 Token", "任务累计秒数"].map((x) => <th key={x} style={cell}>{x}</th>)}</tr></thead>
          <tbody>{Object.entries(experiment.groups).map(([arm, group]) => (
            <tr key={arm}>{[arm, group.model_requests, group.searches_after_first_complete, group.new_sources_after_first_complete,
              group.prompt_tokens, group.completion_tokens, group.task_seconds.toFixed(3)].map((x, index) => <td key={index} style={cell}>{x}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
      <h2 style={{ fontSize: 18, marginTop: 24 }}>逐次证据 · 按运行顺序</h2>
      {experiment.rows.map((row) => (
        <details key={row.id} style={{ borderBottom: "1px solid " + theme.stroke.secondary, padding: "8px 0" }}>
          <summary style={{ cursor: "pointer" }}>
            {row.id} · {listStatus[row.main as keyof typeof listStatus]} · 复核卡 {row.card}
          </summary>
          <p>{row.note}</p>
          <small style={{ color: theme.text.secondary }}>
            {evidenceStatus[row.facts as keyof typeof evidenceStatus]} · {row.count} 次请求 · 输入 {row.prompt} Token · 输出 {row.completion} Token · {row.seconds} 秒
          </small>
        </details>
      ))}
    </main>
  );
}
