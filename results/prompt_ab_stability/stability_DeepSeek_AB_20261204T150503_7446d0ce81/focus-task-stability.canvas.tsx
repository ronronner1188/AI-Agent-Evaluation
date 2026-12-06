import { useHostTheme } from "cursor/canvas";

const trial = {
  "id": "stability_DeepSeek_AB_20261204T150503_7446d0ce81",
  "start": "2026-12-04T15:05:03.940631+00:00",
  "finish": "2026-12-04T15:09:06.436162+00:00",
  "requests": 112,
  "overall": {
    "planned": 30,
    "attempted": 30,
    "resolved": 15,
    "success": 14,
    "connection_errors": 0,
    "other_exceptions": 0,
    "pending": 15,
    "unattempted": 0
  },
  "reproduced": [
    "T03_R1_A",
    "T03_R3_A"
  ],
  "groups": [
    {
      "case": "T03",
      "arm": "A",
      "ok": 1,
      "resolved": 2,
      "connection": 0,
      "pending": 1,
      "consistency": "different"
    },
    {
      "case": "T03",
      "arm": "B",
      "ok": 1,
      "resolved": 1,
      "connection": 0,
      "pending": 2,
      "consistency": "undetermined"
    },
    {
      "case": "T08",
      "arm": "A",
      "ok": 3,
      "resolved": 3,
      "connection": 0,
      "pending": 0,
      "consistency": "same"
    },
    {
      "case": "T08",
      "arm": "B",
      "ok": 3,
      "resolved": 3,
      "connection": 0,
      "pending": 0,
      "consistency": "same"
    },
    {
      "case": "T15",
      "arm": "A",
      "ok": 0,
      "resolved": 0,
      "connection": 0,
      "pending": 3,
      "consistency": "undetermined"
    },
    {
      "case": "T15",
      "arm": "B",
      "ok": 0,
      "resolved": 0,
      "connection": 0,
      "pending": 3,
      "consistency": "undetermined"
    },
    {
      "case": "T16",
      "arm": "A",
      "ok": 3,
      "resolved": 3,
      "connection": 0,
      "pending": 0,
      "consistency": "same"
    },
    {
      "case": "T16",
      "arm": "B",
      "ok": 3,
      "resolved": 3,
      "connection": 0,
      "pending": 0,
      "consistency": "same"
    },
    {
      "case": "T19",
      "arm": "A",
      "ok": 0,
      "resolved": 0,
      "connection": 0,
      "pending": 3,
      "consistency": "undetermined"
    },
    {
      "case": "T19",
      "arm": "B",
      "ok": 0,
      "resolved": 0,
      "connection": 0,
      "pending": 3,
      "consistency": "undetermined"
    }
  ],
  "runs": [
    {
      "id": "T03_R1_A",
      "arm": "A",
      "status": "completed",
      "suggestion": null,
      "score": null,
      "pending": true,
      "calls": 6,
      "seconds": 12.733,
      "found": true,
      "table": false
    },
    {
      "id": "T03_R1_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 3,
      "seconds": 6.193,
      "found": true,
      "table": true
    },
    {
      "id": "T08_R1_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 4.418,
      "found": null,
      "table": null
    },
    {
      "id": "T08_R1_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 4.251,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R1_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 3,
      "seconds": 7.998,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R1_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 5,
      "seconds": 13.836,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R1_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 7.86,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R1_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 6.894,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R1_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": null,
      "pending": true,
      "calls": 3,
      "seconds": 6.828,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R1_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 4,
      "seconds": 7.865,
      "found": null,
      "table": null
    },
    {
      "id": "T03_R2_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 6,
      "seconds": 11.361,
      "found": true,
      "table": true
    },
    {
      "id": "T03_R2_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 10.848,
      "found": true,
      "table": true
    },
    {
      "id": "T08_R2_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 5.294,
      "found": null,
      "table": null
    },
    {
      "id": "T08_R2_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 4.793,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R2_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 4,
      "seconds": 9.812,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R2_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 2,
      "seconds": 5.808,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R2_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 7.004,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R2_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 7.393,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R2_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 4,
      "seconds": 9.894,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R2_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 3,
      "seconds": 7.803,
      "found": null,
      "table": null
    },
    {
      "id": "T03_R3_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 0,
      "score": 0,
      "pending": false,
      "calls": 6,
      "seconds": 13.776,
      "found": true,
      "table": false
    },
    {
      "id": "T03_R3_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 8.97,
      "found": true,
      "table": true
    },
    {
      "id": "T08_R3_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 4.586,
      "found": null,
      "table": null
    },
    {
      "id": "T08_R3_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 3,
      "seconds": 5.067,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R3_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 1,
      "score": null,
      "pending": true,
      "calls": 2,
      "seconds": 5.343,
      "found": null,
      "table": null
    },
    {
      "id": "T15_R3_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 4,
      "seconds": 9.92,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R3_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 7.972,
      "found": null,
      "table": null
    },
    {
      "id": "T16_R3_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 2,
      "score": 2,
      "pending": false,
      "calls": 4,
      "seconds": 8.239,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R3_A",
      "arm": "A",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 3,
      "seconds": 7.118,
      "found": null,
      "table": null
    },
    {
      "id": "T19_R3_B",
      "arm": "B",
      "status": "completed",
      "suggestion": 0,
      "score": null,
      "pending": true,
      "calls": 4,
      "seconds": 8.039,
      "found": null,
      "table": null
    }
  ]
};

const verdict = {
  same: "三次一致",
  different: "已见分数差异",
  undetermined: "未定",
};

export default function StabilityReport() {
  const theme = useHostTheme();
  const cell = { padding: "8px 10px", borderBottom: "1px solid " + theme.stroke.secondary, textAlign: "left" as const };

  return (
    <main style={{ maxWidth: 960, margin: "auto", padding: 24, color: theme.text.primary, fontFamily: "system-ui, sans-serif" }}>
      <h1 style={{ margin: "0 0 6px", fontSize: 24 }}>DeepSeek Prompt A/B 重点任务稳定性</h1>
      <small style={{ color: theme.text.secondary }}>{trial.id} · deepseek-flash</small>
      <p style={{ color: theme.text.secondary, fontSize: 12 }}>{trial.start} 至 {trial.finish}（UTC）</p>

      <section style={{ padding: 16, marginTop: 24, background: theme.fill.tertiary }}>
        <h2 style={{ margin: "0 0 6px", color: theme.accent.primary, fontSize: 18 }}>T03 的清单未交付复现 2 次</h2>
        <p style={{ margin: "0 0 8px" }}>Prompt A 第 1、3 次均搜齐 5 份文件，最终答复未列出清单。三次 Prompt B 都列出了全部文件名，其中两次的范围说明待复核。</p>
        <small>{trial.overall.attempted}/30 次已尝试 · {trial.requests}/180 个请求 · {trial.overall.success}/{trial.overall.resolved} 已定分成功 · {trial.overall.pending} 次待复核</small>
      </section>

      <h2 style={{ fontSize: 18, marginTop: 28 }}>三次定分分布</h2>
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%", fontSize: 13 }}>
          <thead><tr>{["任务", "Prompt", "成功／计划", "定分／计划", "连接异常", "待复核", "三次定分"].map((v) => <th key={v} style={cell}>{v}</th>)}</tr></thead>
          <tbody>{trial.groups.map((r) => (
            <tr key={r.case + r.arm}>
              {[r.case, r.arm, r.ok + "/3", r.resolved + "/3", r.connection, r.pending, verdict[r.consistency as keyof typeof verdict]]
                .map((v, i) => <td key={i} style={cell}>{v}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p style={{ color: theme.text.secondary, fontSize: 13 }}>最终 2 分为成功。三次均已定分且分数相同才记为三次一致。样本为这五题各三次。</p>

      <h2 style={{ marginTop: 28, fontSize: 18 }}>逐次运行</h2>
      {["A", "B"].map((arm) => (
        <details key={arm} style={{ padding: "8px 0", borderBottom: "1px solid " + theme.stroke.secondary }}>
          <summary style={{ cursor: "pointer", color: theme.accent.primary }}>Prompt {arm} · 15 次</summary>
          <div style={{ overflowX: "auto" }}>
            <table style={{ borderCollapse: "collapse", width: "100%", fontSize: 13 }}>
              <thead><tr>{["运行 ID", "状态", "建议分", "最终分", "请求数", "用时（秒）"].map((v) => <th key={v} style={cell}>{v}</th>)}</tr></thead>
              <tbody>{trial.runs.filter((r) => r.arm === arm).map((r) => (
                <tr key={r.id}>
                  {[r.id, r.pending ? "待复核" : "已定分", r.suggestion ?? "—", r.score ?? "—", r.calls, r.seconds]
                    .map((v, i) => <td key={i} style={cell}>{v}</td>)}
                </tr>
              ))}</tbody>
            </table>
          </div>
        </details>
      ))}
    </main>
  );
}
