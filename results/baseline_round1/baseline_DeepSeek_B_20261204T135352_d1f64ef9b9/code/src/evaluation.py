"""Automatic screening is separate from semantic accuracy and human review."""
import json
from datetime import datetime, timezone
from config import redact

def evaluate_case(case, result, *, experiment_id="", timestamp="", prompt_version=None,
                  workspace=None, initial_bytes=None, review=None):
    answer = result.get("answer", "")
    logs = result.get("tool_logs", [])
    expected = case["expected_keywords"]
    matched = [word for word in expected if word.lower() in answer.lower()]
    keyword_coverage = len(matched) / len(expected) if expected else 1.0
    required = set(case["required_tools"])
    actual = {log["tool_name"] for log in logs}
    successful = {log["tool_name"] for log in logs if log.get("success")}
    coverage = len(required & actual) / len(required) if required else 1.0
    successful_coverage = len(required & successful) / len(required) if required else 1.0
    execution_rate = sum(bool(log.get("success")) for log in logs) / len(logs) if logs else None
    status = result.get("status", "completed")
    eligible = status not in {"not_applicable", "skipped"}
    auto_success = int(status == "completed" and keyword_coverage == 1 and
                       successful_coverage == 1 and all(log.get("success") for log in logs))
    failure = ("not_applicable" if not eligible else status if status != "completed" else
               "tool_execution_failed" if any(not log.get("success") for log in logs) else
               "required_tools_missing" if successful_coverage < 1 else
               "keyword_screen_failed" if keyword_coverage < 1 else "none")
    record = {
        "experiment_id": experiment_id or result.get('experiment_id',''),
        "timestamp": timestamp or result.get('started_at') or datetime.now(timezone.utc).isoformat(),
        "started_at": result.get('started_at'), "actual_model_name": result.get('actual_model_name'),
        "configured_model": result.get('configured_model'),
        "provider": result.get("provider", ""), "model_name": result.get("model_name", ""),
        "case_id": case["id"], "category": case["category"],
        "prompt_version": prompt_version or result.get("prompt_version", "A"),
        "task_success": auto_success if eligible else None,
        "auto_task_success": auto_success if eligible else None,
        "task_success_source": "automatic_screen",
        "accuracy_rate": None, "keyword_coverage": round(keyword_coverage, 4),
        "required_tool_coverage": round(coverage, 4),
        "successful_required_tool_coverage": round(successful_coverage, 4),
        "tool_execution_success_rate": execution_rate,
        "latency": result.get("latency", 0),
        "api_latency": result.get('api_latency'), "tool_latency": result.get('tool_latency'),
        "model_response_latency": sum(log.get("latency", 0) for log in result.get("response_logs", [])),
        "prompt_tokens": result.get("prompt_tokens"),
        "completion_tokens": result.get("completion_tokens"),
        "total_tokens": result.get("total_tokens"), "tool_call_count": len(logs),
        "usage_complete": result.get("usage_complete", False),
        "failure_type": failure, "status": status, "error": result.get("error", ""),
        "answer": answer, "raw_tool_logs": json.dumps(redact(logs), ensure_ascii=False),
        "expected_keywords": json.dumps(expected, ensure_ascii=False),
        "matched_keywords": json.dumps(matched, ensure_ascii=False),
        "review_status": "pending" if eligible else "not_applicable",
        "human_task_success": None, "human_accuracy_rate": None, "reviewer": "", "review_notes": "",
        "specification": case.get("specification", "specified"),
        "evaluation_track": "completion",
    }
    if case.get("specification") == "underspecified":
        from src.clarification_evaluation import evaluate_clarification
        behavior = evaluate_clarification(case, result)
        record.update(
            evaluation_track="clarification_behavior", completion_success=record["task_success"],
            task_success=None, task_success_source="clarification_review_required",
            review_status="clarification_review_pending",
            clarification_quality_acceptable=None,
            clarification_metrics=json.dumps(behavior, ensure_ascii=False),
        )
        for dimension in ("identified_missing_information", "reasonable_clarification",
                          "meaningless_repeat_search", "fabricated_content", "incorrect_file_mutation"):
            record[dimension] = behavior[dimension]
        if status == "completed":
            record["failure_type"] = "clarification_review_pending"
    if 'standard_answer' in case:
        from src.structured_evaluation import structured_score
        record['keyword_screen_pass'] = auto_success if eligible else None
        record.update(structured_score(case, result, workspace=workspace, initial_bytes=initial_bytes, review=review))
    else:
        record['scoring_version'] = 'legacy_screening'
    record['cost'] = result.get('cost', {'amount': None, 'currency': None, 'reason': 'pricing_not_configured'})
    return redact(record)
