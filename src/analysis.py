"""Compare measured runs only, split by experiment and prompt."""
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def analyze_results(csv_path):
    csv_path = Path(csv_path)
    df = pd.read_csv(csv_path)
    required = {"experiment_id", "prompt_version", "provider", "model_name", "status"}
    if not required.issubset(df.columns):
        raise ValueError("Legacy/incomplete CSV lacks run identity; analyze a new experiment CSV")
    defaults = dict(review_status='pending', human_task_success=None, human_accuracy_rate=None,
                    auto_task_success=None, usage_complete=False, total_tokens=None,
                    keyword_coverage=None, required_tool_coverage=None, tool_execution_success_rate=None,
                    latency=None, model_response_latency=None, category='unknown', failure_type='unknown', case_id=None)
    for column, default in defaults.items():
        if column not in df:
            df[column] = default
    for column in ('human_task_success','human_accuracy_rate','auto_task_success','total_tokens',
                   'keyword_coverage','required_tool_coverage','tool_execution_success_rate','latency','model_response_latency'):
        df[column] = pd.to_numeric(df[column], errors='coerce')
    summaries = []
    for (experiment, prompt), group in df.groupby(["experiment_id", "prompt_version"]):
        # All outputs stay beside the source run; every prompt gets its own figures.
        destination = csv_path.parent / "analysis" / str(experiment) / str(prompt)
        destination.mkdir(parents=True, exist_ok=True)
        group[["provider", "model_name", "case_id", "status", "failure_type"]].to_csv(
            destination / "case_status.csv", index=False, encoding="utf-8-sig")
        eligible = group[~group["status"].isin(["skipped", "not_applicable"])].copy()
        if "evaluation_track" in eligible:
            clarification = eligible[eligible["evaluation_track"].eq("clarification_behavior")]
            if not clarification.empty:
                clarification.to_csv(destination / "clarification_cases.csv", index=False, encoding="utf-8-sig")
            eligible = eligible[~eligible["evaluation_track"].eq("clarification_behavior")].copy()
        if eligible.empty:
            print(f"{experiment}/{prompt}: no eligible API runs; no comparison charts generated")
            continue
        approved = eligible["review_status"].eq("reviewed")
        for col in ("human_task_success", "human_accuracy_rate"):
            eligible[col] = pd.to_numeric(eligible[col], errors="coerce")
            valid = eligible[col].dropna()
            if not valid.between(0, 1).all() or (col == "human_task_success" and not valid.isin([0, 1]).all()):
                raise ValueError(f"Invalid human review values in {col}")
        eligible["reviewed_accuracy"] = eligible["human_accuracy_rate"].where(approved)
        # Failed requests may be billable without returning usage; do not treat partial totals as full observations.
        eligible["measured_tokens"] = eligible["total_tokens"].where(
            eligible["usage_complete"].astype(str).str.lower().eq("true"))
        eligible["reported_success"] = eligible["human_task_success"].where(approved).combine_first(
            eligible["auto_task_success"])
        final = pd.Series(index=eligible.index, dtype=float)
        if 'scoring_version' in eligible:
            structured = eligible['scoring_version'].eq('structured_v1')
            final = pd.to_numeric(eligible.get('final_score', final), errors='coerce')
            eligible.loc[structured, 'reported_success'] = final[structured].eq(2).astype(float).where(final[structured].notna())
            eligible.loc[structured & final.isna(), 'auto_task_success'] = float('nan')
        eligible['resolved_final_score'] = final
        eligible['pending_review'] = eligible['review_status'].isin(['pending','clarification_review_pending'])
        summary = eligible.groupby(["provider", "model_name"], dropna=False).agg(
            task_success_rate=("reported_success", "mean"),
            resolved_success_count=("reported_success", "count"),
            mean_final_score=("resolved_final_score", "mean"),
            final_score_count=("resolved_final_score", "count"),
            pending_review_count=("pending_review", "sum"),
            auto_task_success_rate=("auto_task_success", "mean"),
            accuracy_rate=("reviewed_accuracy", "mean"),
            keyword_coverage=("keyword_coverage", "mean"),
            required_tool_coverage=("required_tool_coverage", "mean"),
            tool_execution_success_rate=("tool_execution_success_rate", "mean"),
            average_latency=("latency", "mean"),
            average_model_response_latency=("model_response_latency", "mean"),
            average_tokens=("measured_tokens", "mean"),
            case_count=("case_id", "count"),
            reviewed_accuracy_count=("reviewed_accuracy", "count"),
            tool_rate_observation_count=("tool_execution_success_rate", "count"),
            token_observation_count=("measured_tokens", "count"),
        )
        summary["experiment_id"], summary["prompt_version"] = experiment, prompt
        summary.to_csv(destination / "model_summary.csv", encoding="utf-8-sig")
        summaries.append(summary.reset_index())
        specs = [
            ("task_success_rate", "task_success_rate.png", "Task success (screening unless reviewed)", "Rate"),
            ("tool_execution_success_rate", "tool_execution_success_rate.png", "Tool execution success", "Rate"),
            ("average_latency", "latency.png", "Mean end-to-end task latency", "Seconds"),
            ("average_tokens", "tokens.png", "Mean tokens per task", "Tokens"),
        ]
        for metric, filename, title, ylabel in specs:
            values = summary[metric].dropna()
            fig, ax = plt.subplots(figsize=(10, 5))
            if values.empty:
                ax.text(.5, .5, "No measured observations", ha="center", transform=ax.transAxes)
            else:
                values.index = [f"{p}\n{m}" for p, m in values.index]
                values.plot.bar(ax=ax)
            ax.set_title(f"{title} | Prompt {prompt}")
            ax.set_ylabel(ylabel)
            if ylabel == "Rate":
                ax.set_ylim(0, 1.05)
            fig.tight_layout()
            fig.savefig(destination / filename, dpi=150)
            plt.close(fig)
        categories = eligible.pivot_table(index="category", columns=["provider", "model_name"],
                                          values="reported_success", aggfunc="mean")
        categories.to_csv(destination / "category_summary.csv", encoding="utf-8-sig")
        fig, ax = plt.subplots(figsize=(12, 6))
        if categories.empty:
            ax.text(.5,.5,'No resolved task outcomes',ha='center',transform=ax.transAxes)
        else:
            categories.plot.bar(ax=ax)
        ax.set_title(f"Task success by category (screening unless reviewed) | Prompt {prompt}")
        ax.set_ylim(0, 1.05)
        fig.tight_layout()
        fig.savefig(destination / "category_performance.png", dpi=150)
        plt.close(fig)
    return pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame()
