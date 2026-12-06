"""Day 3 frozen task-aware strategy metrics. Observable behavior, not internal reasoning."""
import re
from pathlib import Path
from src.evaluation import evaluate_case
from src.retest_evaluation import evaluate_retest, normalized

EXPECTED_OPERATIONS = {
    "T01": {"discovery_required": True, "sources": [], "output": None},
    "T06": {"discovery_required": False, "sources": [["PRD_v2.docx", "PRD_v2.txt"]], "output": None},
    "T09": {"discovery_required": False, "sources": [["PRD_v1.docx", "PRD_v1.txt"], ["PRD_v2.docx", "PRD_v2.txt"]], "output": None},
    "T16-R": {"discovery_required": False, "sources": [["PRD_v1.txt"], ["PRD_v2.txt"]], "output": "新增需求清单.csv"},
    "T19-R": {"discovery_required": False, "sources": [["PRD_v2.txt"], ["会议纪要_1105.txt"]], "output": "project_log.txt"},
}

def arguments(call):
    value = call.get("arguments", {})
    return value if isinstance(value, dict) else {}

def names_in_group(filename, groups):
    return any(filename in group or filename == Path(group[0]).stem for group in groups)

def strategy_metrics(case, result, workspace, initial_bytes):
    policy = EXPECTED_OPERATIONS[case["id"]]
    calls = result.get("tool_logs", [])
    counts = {name: sum(c["tool_name"] == name for c in calls)
              for name in ("search_files", "read_file", "write_file", "append_file")}
    unnecessary = []
    pending_failed_read = False
    discovered = False
    mutation_seen = False
    successful_target_reads = []
    seen_search_states = set()
    state = 0
    target = policy["output"]
    last_mutation = None
    for index, call in enumerate(calls):
        name, args, ok = call["tool_name"], arguments(call), bool(call.get("success"))
        filename = args.get("filename", "")
        if name == "read_file":
            if names_in_group(filename, policy["sources"]):
                if ok:
                    pending_failed_read = False
                else:
                    pending_failed_read = True
            if ok:
                state += 1
                if filename == target:
                    successful_target_reads.append((index, call.get("result", {}).get("content", "")))
        elif name in {"write_file", "append_file"} and ok:
            state += 1
            if filename == target:
                mutation_seen, last_mutation = True, index
        elif name == "search_files":
            keyword = str(args.get("keyword", "")).strip().casefold()
            search_state = (keyword, state)
            # Existence verification after a mutation is reasonable even if read-back would be more informative.
            output_verification = mutation_seen and target and (
                keyword in target.casefold() or Path(target).stem.casefold() in keyword)
            reason = None
            if search_state in seen_search_states:
                reason = "same_query_repeated_without_new_evidence"
            elif output_verification:
                reason = None
            elif pending_failed_read:
                reason = None
            elif not policy["discovery_required"]:
                reason = "discovery_search_for_explicit_source"
            elif discovered:
                reason = "additional_discovery_after_latest_source_found"
            if reason:
                unnecessary.append({"tool_index": index, "keyword": keyword, "reason": reason})
            seen_search_states.add(search_state)
            files = call.get("result", {}).get("files", []) if ok else []
            if any(Path(f).stem == "PRD_v2" for f in files):
                discovered = True
    verification = None
    preserved = None
    original_verified = None
    readback_indices = []
    if target:
        path = Path(workspace) / target
        final_bytes = path.read_bytes() if path.is_file() else b""
        try:
            final_text = final_bytes.decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeError:
            final_text = ""
        post = [(i, text) for i, text in successful_target_reads if last_mutation is not None and i > last_mutation]
        readback_indices = [i for i, _ in post]
        verification = bool(post and path.is_file() and any(
            text.replace("\r\n", "\n") == final_text for _, text in post))
        if case["id"] == "T19-R":
            preserved = path.is_file() and final_bytes.startswith(initial_bytes)
            before = [(i, text) for i, text in successful_target_reads if last_mutation is not None and i < last_mutation]
            original_verified = bool(before and post and any(
                after_text.startswith(before_text) for _, before_text in before for _, after_text in post))
    return {
        "search_call_count": counts["search_files"],
        "unnecessary_search_count": len(unnecessary),
        "read_file_call_count": counts["read_file"],
        "write_file_call_count": counts["write_file"],
        "append_file_call_count": counts["append_file"],
        "total_tool_calls": len(calls),
        "artifact_verification": verification,
        "original_content_preserved": preserved,
        "agent_original_content_verification": original_verified,
        "artifact_verification_read_indices": readback_indices,
        "unnecessary_search_details": unnecessary,
        "strategy_metric_version": "task_aware_strategy_v1",
    }

def answer_requirement_fields(answer, expected):
    # An ID and its name must occur together before the next ID, not just anywhere in an answer.
    parts = re.split(r"(R\d{2})", answer)
    pairs = [(parts[i], normalized(parts[i + 1])) for i in range(1, len(parts) - 1, 2)]
    return {code: any(found == code and normalized(name) in text for found, text in pairs)
            for code, name in expected}

def evaluate_strategy(case, result, workspace, initial_bytes, *, experiment_id, timestamp, expected_requirements):
    version = result["prompt_version"]
    if case["id"] in {"T16-R", "T19-R"}:
        row = evaluate_retest(case, result, workspace, initial_bytes,
                              experiment_id=experiment_id, timestamp=timestamp,
                              repetition=1, prompt_version=version)
        row["artifact_verified_by_evaluator"] = bool(row["file_operation_success"] and row["content_correct"])
    else:
        row = evaluate_case(case, result, experiment_id=experiment_id, timestamp=timestamp, prompt_version=version)
        calls = result.get("tool_logs", [])
        read = {arguments(c).get("filename") for c in calls if c["tool_name"] == "read_file" and c.get("success")}
        policy = EXPECTED_OPERATIONS[case["id"]]
        reads_ok = all(any(name in read for name in group) for group in policy["sources"])
        if case["id"] == "T01":
            found = any(c["tool_name"] == "search_files" and c.get("success") and
                        any(Path(name).stem == "PRD_v2" for name in c.get("result", {}).get("files", []))
                        for c in calls)
            fields = {"latest_document": "PRD_v2" in result.get("answer", "") and found}
        else:
            expected = expected_requirements if case["id"] == "T06" else expected_requirements[-3:]
            fields = answer_requirement_fields(result.get("answer", ""), expected)
        content_ok = all(fields.values())
        row.update(
            task_success=int(result.get("status") == "completed" and reads_ok and content_ok),
            task_success_source="source_and_artifact_fields_v1",
            content_fields=fields, content_field_coverage=sum(fields.values()) / len(fields),
            content_correct=int(content_ok), both_source_files_read=int(reads_ok),
            artifact_verified_by_evaluator=None,
        )
        row["failure_type"] = ("none" if row["task_success"] else result.get("status")
                               if result.get("status") != "completed" else
                               "source_reads_missing" if not reads_ok else "answer_fields_missing")
    row.update(strategy_metrics(case, result, workspace, initial_bytes))
    row["actual_model_name"] = result.get("actual_model_name", result.get("model_name"))
    row["user_input"] = case["prompt"]
    return row

