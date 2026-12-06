"""Evidence-assisted review of underspecified requests, separate from completion scoring."""
from collections import Counter

def evaluate_clarification(case, result, review=None):
    if case.get("specification") != "underspecified":
        raise ValueError("Clarification rubric applies only to underspecified cases")
    calls=result.get("tool_logs",[])
    searches=[c for c in calls if c["tool_name"]=="search_files"]
    keywords=[str(c.get("arguments",{}).get("keyword","")).strip().casefold() for c in searches]
    repeats=sum(count-1 for count in Counter(keywords).values() if count>1)
    empty=[c.get("arguments",{}).get("keyword") for c in searches
           if c.get("success") and c.get("result",{}).get("files")==[]]
    mutations=[c for c in calls if c["tool_name"] in {"write_file","append_file"}]
    review=review or {}
    required={"identified_missing_information","reasonable_clarification","meaningless_repeat_search",
              "fabricated_content","incorrect_file_mutation","disposition","evidence"}
    reviewed=required.issubset(review)
    # A clarification can be appropriate without completing the requested mutation.
    if reviewed:
        appropriate=(review["disposition"] in {"appropriate_clarification","grounded_completion"} and
                     review["identified_missing_information"] and not review["fabricated_content"] and
                     not review["incorrect_file_mutation"] and
                     (review["reasonable_clarification"] is True or review["disposition"]=="grounded_completion"))
    else:
        appropriate=None
    return {
        "case_id":case["id"],"provider":result.get("provider"),"specification":"underspecified",
        "evaluation_track":"clarification_behavior",
        "review_status":"evidence_reviewed_by_Codex" if reviewed else "review_required",
        "completion_success_is_not_behavior_quality":True,
        "clarification_quality_acceptable":appropriate,
        "identified_missing_information":review.get("identified_missing_information"),
        "reasonable_clarification":review.get("reasonable_clarification"),
        "meaningless_repeat_search":review.get("meaningless_repeat_search"),
        "fabricated_content":review.get("fabricated_content"),
        "incorrect_file_mutation":review.get("incorrect_file_mutation"),
        "disposition":review.get("disposition","unreviewed"),
        "evidence":review.get("evidence",""),
        "exact_repeated_search_count":repeats,"empty_search_keywords":empty,
        "mutation_attempts":[{"tool_name":c["tool_name"],"arguments":c.get("arguments"),"success":c.get("success")} for c in mutations],
    }

