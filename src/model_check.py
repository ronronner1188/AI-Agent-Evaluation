"""Explicit, billable connection and tool protocol checks."""
import json
from config import get_provider_config, redact
from src.model_client import ModelError, chat

PROBE_TOOL = {
    "type": "function", "function": {
        "name": "connection_probe", "description": "Return the supplied nonce unchanged.",
        "parameters": {"type": "object", "properties": {"nonce": {"type": "string"}},
                       "required": ["nonce"]},
    },
}

def check_provider(provider_name):
    report = {"provider": provider_name, "status": "configuration_error", "error": "",
              "model_name": "", "responses": []}
    try:
        cfg = get_provider_config(provider_name)
        report.update(config=cfg.snapshot(), model_name=cfg.model, provider=cfg.provider)
        if cfg.missing():
            report.update(status="skipped", error="Missing: " + ", ".join(cfg.missing()))
            return report
        nonce = "probe-ok-701"
        messages = [{"role": "user", "content":
                     f"Call connection_probe with nonce {nonce}. After its result, reply with the nonce only."}]
        first = chat(messages, [PROBE_TOOL], cfg.provider)
        report["responses"].append(first)
        report["model_name"] = first["model_name"]
        calls = first["message"].get("tool_calls") or []
        if not calls:
            report.update(status="incompatible", error="Tool Calling probe returned no tool calls; support unverified")
            return redact(report)
        messages.append(first["message"])
        for call in calls:
            fn = call["function"]
            try:
                arguments = json.loads(fn["arguments"])
            except (ValueError, TypeError):
                arguments = None
            if fn["name"] != "connection_probe" or arguments != {"nonce": nonce}:
                report.update(status="incompatible", error="Tool probe returned unexpected function or arguments")
                return redact(report)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps({"nonce": nonce})})
        final = chat(messages, [PROBE_TOOL], cfg.provider, tool_choice="none")
        report["responses"].append(final)
        if (final["finish_reason"] != "stop" or final["message"].get("tool_calls")
                or nonce not in (final["message"].get("content") or "")):
            report.update(status="incompatible", error="Tool result round-trip was not confirmed")
        else:
            report.update(status="ready", model_name=final["model_name"])
    except ModelError as exc:
        report.update(status="incompatible" if exc.kind == "tool_incompatible" else "api_error",
                      error=str(exc))
    except Exception as exc:
        report.update(status="configuration_error", error=redact(str(exc)))
    return redact(report)
