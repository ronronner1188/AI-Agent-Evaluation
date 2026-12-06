"""OpenAI-compatible adapters with normalized responses and sanitized failures."""
import time
from contextlib import closing
from openai import OpenAI
from config import API_TIMEOUT, MAX_OUTPUT_TOKENS, TEMPERATURE, get_provider_config, redact

class ModelError(RuntimeError):
    def __init__(self, provider, kind, detail):
        self.provider, self.kind = provider, kind
        self.detail = redact(str(detail))
        super().__init__(f"{provider}: {kind}: {self.detail}")

def get_client(provider_name=None):
    cfg = get_provider_config(provider_name)
    if cfg.missing():
        raise ModelError(cfg.provider, "configuration_missing", ", ".join(cfg.missing()))
    return OpenAI(api_key=cfg.api_key, base_url=cfg.base_url,
                  timeout=API_TIMEOUT, max_retries=0)

def chat(messages, tools=None, provider_name="deepseek", *, tool_choice=None, response_observer=None):
    cfg = get_provider_config(provider_name)
    params = {"model": cfg.model, "messages": messages,
              cfg.token_parameter: MAX_OUTPUT_TOKENS}
    if cfg.send_temperature:
        params["temperature"] = TEMPERATURE
    if cfg.provider == "deepseek" and cfg.disable_thinking:
        params["extra_body"] = {"thinking": {"type": "disabled"}}
    elif cfg.provider == "qwen" and cfg.disable_thinking:
        params["extra_body"] = {"enable_thinking": False}
    if tools:
        params.update(tools=tools, tool_choice=tool_choice or "auto")
    started = time.perf_counter()
    raw_response = None
    try:
        with closing(get_client(cfg.provider)) as client:
            response = client.chat.completions.create(**params)
        raw_response = redact(response.model_dump(mode="json"))
        if response_observer is not None:
            # Optional audit hook; callers must redact before persistence.
            # Existing clients and Agent calls keep the same behavior.
            response_observer(raw_response)
        if not response.choices:
            raise ModelError(cfg.provider, "invalid_response", "Empty choices")
        choice = response.choices[0]
        msg = choice.message
        # Keep provider extensions (e.g. Gemini tool signatures) for the next API turn.
        message = msg.model_dump(exclude_none=True)
        message.pop("parsed", None)
        message.pop("refusal", None)
        calls = message.get("tool_calls") or []
        if message.get("function_call"):
            raise ModelError(cfg.provider, "tool_incompatible", "Legacy function_call format is unsupported")
        seen = set()
        for call in calls:
            if (call.get("type") != "function" or not call.get("id") or
                    call["id"] in seen or not isinstance(call.get("function"), dict) or
                    not call["function"].get("name") or
                    not isinstance(call["function"].get("arguments"), str)):
                raise ModelError(cfg.provider, "tool_incompatible", "Malformed function tool call")
            seen.add(call["id"])
        usage = response.usage
        tokens = {key: getattr(usage, key, None) if usage else None
                  for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
        return {"message": message, "usage": tokens, "model_name": response.model or cfg.model,
                "raw_response": raw_response,
                "latency": round(time.perf_counter() - started, 6),
                "finish_reason": choice.finish_reason}
    except ModelError as exc:
        exc.raw_response = raw_response
        exc.latency = round(time.perf_counter() - started, 6)
        raise
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        detail = redact(str(exc))
        lower = detail.lower()
        kind = "api_error"
        if status in {400, 404, 422} and any(term in lower for term in ("tool", "function calling")) and any(
                term in lower for term in ("unsupported", "not support", "not available")):
            kind = "tool_incompatible"
        failure = ModelError(cfg.provider, kind, f"{type(exc).__name__}; HTTP={status}; {detail}")
        failure.raw_response = raw_response
        failure.latency = round(time.perf_counter() - started, 6)
        raise failure from None
