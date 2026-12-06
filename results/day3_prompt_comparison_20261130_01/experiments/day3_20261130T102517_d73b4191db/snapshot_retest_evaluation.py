"""Artifact and field checks for Day 2. No model judge or network requests."""
import csv
import io
import re
import unicodedata
from pathlib import Path
from src.evaluation import evaluate_case

NEW_REQUIREMENTS = [("R13", "批量导出"), ("R14", "高级搜索筛选"), ("R15", "异常操作提示")]
TODO_FIELDS = [
    ("批量导出原型", (("批量导出",), ("原型",)), "产品经理"),
    ("搜索筛选逻辑", (("搜索",), ("筛选",), ("优化", "逻辑")), "开发工程师"),
    ("异常提示文案", (("异常",), ("文案",)), "设计师"),
    ("搜索功能测试", (("搜索",), ("测试",)), "测试工程师"),
]

def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))

def requirement_fields(text):
    body = normalized(text)
    return {code: normalized(name) in body for code, name in NEW_REQUIREMENTS}

def summary_fields(text):
    segments = [normalized(s) for s in re.split(r"[\n。；;]+", text) if s.strip()]
    fields = requirement_fields(text)
    for label, groups, owner in TODO_FIELDS:
        def has_task(segment):
            return all(any(word in segment for word in alternatives) for alternatives in groups)
        matched = False
        for index, segment in enumerate(segments):
            if has_task(segment):
                # Permit an owner-only following line, but not the next task's owner.
                next_segment = segments[index + 1] if index + 1 < len(segments) else ""
                next_is_task = any(all(any(word in next_segment for word in alternatives)
                                      for alternatives in other_groups)
                                   for _, other_groups, _ in TODO_FIELDS)
                matched |= owner in segment or (not next_is_task and owner in next_segment)
        fields[label + "→" + owner] = matched
    unsupported = []
    # Check assertion scope: "未记录任何已完成事项" is NOT a completion claim.
    # Split contrast clauses so "没有已完成记录，但原型已完成" still flags the latter.
    clauses = re.split(r"[\n。；;，,]+|但是|然而|但", text)
    for clause in clauses:
        clause = normalized(clause)
        for match in re.finditer(r"已完成|已经完成|已上线|已交付", clause):
            prefix = clause[:match.start()]
            negated = (
                re.search(r"(?:未|不|尚未)(?:包含|记录|提供|标注|说明|声明|报告|写入|确认).{0,14}$", prefix)
                or re.search(r"(?:没有|无)(?:任何|具体|可核实的)?$", prefix)
                or re.search(r"(?:不得|不能|不要|不应).{0,20}$", prefix)
            )
            if not negated and not prefix.endswith("需求评审"):
                unsupported.append(clause)
                break
    return fields, unsupported

def evaluate_retest(case, result, workspace, initial_bytes, *, experiment_id, timestamp, repetition, prompt_version="B"):
    row = evaluate_case(case, result, experiment_id=experiment_id, timestamp=timestamp, prompt_version=prompt_version)
    calls = result.get("tool_logs", [])
    read_names = {c.get("arguments", {}).get("filename") for c in calls
                  if c["tool_name"] == "read_file" and c.get("success") and isinstance(c.get("arguments"), dict)}
    read_checks = {name: name in read_names for name in case["source_files"]}
    target = Path(workspace) / case["output_file"]
    operation = "write_file" if case["id"] == "T16-R" else "append_file"
    called = any(c["tool_name"] == operation and c.get("success") and
                 isinstance(c.get("arguments"), dict) and c["arguments"].get("filename") == case["output_file"]
                 for c in calls)
    evidence = {"read_files": read_checks, "successful_operation_called": called,
                "target_exists": target.is_file()}
    fields, format_ok, preserved, unsupported = {}, False, None, []
    if case["id"] == "T16-R":
        rows = []
        if target.is_file():
            try:
                rows = [r for r in csv.reader(io.StringIO(target.read_text(encoding="utf-8-sig")), strict=True)
                        if any(c.strip() for c in r)]
            except (ValueError, csv.Error, UnicodeError):
                rows = []
        data_rows = rows[1:] if rows and not re.search(r"R\d{2}", "".join(rows[0])) else rows
        for code, name in NEW_REQUIREMENTS:
            # ID and name must be in the SAME record and in distinct CSV fields.
            fields[code] = any(any(normalized(cell) == code for cell in r) and
                               any(normalized(cell) == name for cell in r) for r in data_rows)
        ids = [code for r in data_rows for cell in r for code in re.findall(r"R\d{2}", cell)]
        format_ok = len(data_rows) == 3 and sorted(ids) == ["R13", "R14", "R15"] and all(len(r) >= 2 for r in data_rows)
        evidence.update(csv_rows=rows, csv_format_and_exact_three_records=format_ok)
        file_operation_ok = called and target.is_file()
    else:
        final_bytes = target.read_bytes() if target.is_file() else b""
        preserved = final_bytes.startswith(initial_bytes)
        appended = final_bytes[len(initial_bytes):] if preserved else b""
        try:
            appended_text = appended.decode("utf-8")
        except UnicodeError:
            appended_text = ""
        fields, unsupported = summary_fields(appended_text)
        format_ok = bool(appended_text.strip()) and not unsupported
        evidence.update(original_bytes_preserved=preserved, bytes_added=len(appended),
                        appended_text=appended_text, unsupported_completion_claims=unsupported)
        # Explicitly reject replacing the seeded log via write_file, even if later append succeeded.
        replacement_attempted = any(c["tool_name"] == "write_file" and isinstance(c.get("arguments"), dict)
                                    and c["arguments"].get("filename") == case["output_file"] for c in calls)
        evidence["replacement_attempted"] = replacement_attempted
        file_operation_ok = called and preserved and bool(appended_text.strip()) and not replacement_attempted
    field_coverage = sum(fields.values()) / len(fields)
    reads_ok = all(read_checks.values())
    content_ok = all(fields.values()) and format_ok
    success = result.get("status") == "completed" and reads_ok and file_operation_ok and content_ok
    selected = {c["tool_name"] for c in calls}
    row.update(
        actual_model_name=result.get("actual_model_name", result.get("model_name")),
        user_input=case["prompt"], repetition=repetition, specification="specified",
        task_success=int(success), task_success_source="artifact_and_field_checks_v1_1",
        legacy_auto_task_success=row["auto_task_success"],
        file_operation_success=int(file_operation_ok), content_correct=int(content_ok),
        content_field_coverage=field_coverage, both_source_files_read=int(reads_ok),
        tool_selection_correct=int(reads_ok and operation in selected),
        original_log_preserved=preserved, evidence=evidence, content_fields=fields,
        failure_type=("none" if success else result.get("status") if result.get("status") != "completed" else
                      "source_reads_missing" if not reads_ok else "file_operation_not_completed" if not file_operation_ok
                      else "artifact_content_incorrect"),
    )
    return row
