import json
import time
from datetime import datetime, timezone
import uuid

from src.model_client import chat
from tools.mock_tools import execute_tool
from config import MAX_TOOL_ROUNDS, DEFAULT_PROVIDER, get_provider_config, redact
from src.model_client import ModelError
from src.model_check import check_provider
from src.tool_audit import valid_call


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "根据关键词搜索企业文件。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "搜索关键词"
                    }
                },
                "required": ["keyword"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取指定文件内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string"
                    }
                },
                "required": ["filename"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "在模拟目录创建新TXT、CSV或真正的XLSX文件，不允许覆盖。filename只能是文件名。生成XLSX时content必须为CSV或制表符分隔文本，首行建议为列名。",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string"
                    },
                    "content": {
                        "type": "string"
                    }
                },
                "required": ["filename", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "append_file",
            "description": "向模拟目录内已有的TXT或CSV文件追加文本，保留原内容。filename只能是文件名，文件不存在时报错，不支持追加XLSX。",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {
                        "type": "string"
                    },
                    "content": {
                        "type": "string"
                    }
                },
                "required": ["filename", "content"]
            }
        }
    }
]


def run_agent(user_prompt, prompt_version="A", provider_name=None, *, capability=None,
              experiment_id=None, case_id=None, max_requests=None, allowed_tools=None,
              stop_on_tool_error=False, progress_callback=None):

    started = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    request_limit = MAX_TOOL_ROUNDS + 1 if max_requests is None else min(MAX_TOOL_ROUNDS + 1, max_requests)
    if type(request_limit) is not int or request_limit < 1:
        raise ValueError('max_requests must be a positive integer')
    allowed_names = {t['function']['name'] for t in TOOLS} if allowed_tools is None else set(allowed_tools)
    if not allowed_names or allowed_names - {t['function']['name'] for t in TOOLS}:
        raise ValueError('Invalid allowed tool names')
    advertised_tools = [t for t in TOOLS if t['function']['name'] in allowed_names]

    if prompt_version == "A":
        system_prompt = """
你是一个企业AI办公助手。
请根据用户任务选择合适工具。
只有实际执行成功后才能声称任务完成。
如果文件不存在，必须明确说明。
不要编造文件内容。
"""

    elif prompt_version == "B":
        system_prompt = """
你是一个严谨的企业AI办公Agent。

执行要求：
1. 先理解用户意图。
2. 判断是否需要调用工具。
3. 需要读取文件时，先搜索再读取。
4. 多步骤任务要逐步执行。
5. 不得编造工具执行结果。
6. 文件写入必须使用write_file。
7. 追加内容必须使用append_file。
8. 工具执行失败时如实告知用户。
9. 最终回答简洁、结构化。
"""

    elif prompt_version == "C":
        system_prompt = """
你是一个严谨的企业AI办公Agent。

执行要求：
1. 用户已经明确提供文件名时，可以直接调用read_file，无需先搜索。
2. 用户没有提供文件名、需要发现文件时才调用search_files；读取失败需要定位实际文件名时可以搜索恢复。
3. 多文件任务必须实际读取所有必要来源。
4. 不要为了遵循固定流程而重复搜索；根据已有工具结果决定下一步。
5. 缺少必要信息时，先判断能否从已有可靠资料推导，并说明推导依据。
6. 无法可靠推导时主动询问用户，不要冒充任务已完成。
7. 不允许编造文件内容、工具结果或项目完成状态。
8. 创建文件必须使用write_file；创建后用read_file回读，检查文件真实存在且内容正确。
9. 追加必须使用append_file；追加前读取目标文件原文，追加后再次read_file回读，检查原有内容完整保留且新内容正确追加。
10. 只有实际执行成功才能告知用户任务完成；工具失败时如实说明。
最终回答简洁、结构化。
"""

    else:
        raise ValueError("未知Prompt版本")

    provider_name = provider_name or DEFAULT_PROVIDER
    cfg = get_provider_config(provider_name)
    capability = capability if capability is not None else check_provider(provider_name)
    result = {
        "experiment_id": experiment_id or 'standalone_' + uuid.uuid4().hex,
        "case_id": case_id, "started_at": started_at,
        "provider": cfg.provider, "model_name": cfg.model, "prompt_version": prompt_version,
        "configured_model": cfg.model, "actual_model_name": None,
        "answer": "", "tool_logs": [], "response_logs": [], "latency": 0,
        "raw_model_responses": [], "observed_tokens": dict(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        "unexecuted_tool_calls": [],
        "model_request_count": 0, "request_logs": [], "max_requests": request_limit,
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
        "status": "completed", "error": "", "effective_config": cfg.snapshot(),
        "usage_complete": True,
        "capability_report": capability,
        "cost": {"amount": None, "currency": None, "reason": "pricing_not_configured"},
        "scoring_result": None, "review_status": "not_scored",
    }
    if capability.get("status") != "ready":
        result.update(status="not_applicable" if capability.get("status") in {"incompatible", "skipped"}
                      else "api_error", error=capability.get("error", "Connection check failed"))
        result.update(prompt_tokens=None, completion_tokens=None, total_tokens=None, usage_complete=False,
                      latency=round(time.perf_counter()-started,6), finished_at=datetime.now(timezone.utc).isoformat())
        return redact(result)
    messages = [{"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}]
    result['messages'] = messages
    def checkpoint():
        if progress_callback is not None:
            progress_callback(redact(result))
    try:
        # MAX_TOOL_ROUNDS tool-bearing turns, plus one final answer turn.
        for round_index in range(request_limit):
            response_started = time.perf_counter()
            choice = 'none' if round_index == request_limit - 1 else 'auto'
            result['model_request_count'] += 1
            result['request_logs'].append(dict(round=round_index+1, messages=redact(messages), tool_choice=choice,
                                               tools=advertised_tools, status='started'))
            checkpoint()
            try:
                response = chat(messages, tools=advertised_tools, provider_name=cfg.provider, tool_choice=choice)
            except Exception as exc:
                result["usage_complete"] = False
                raw = getattr(exc, 'raw_response', None)
                if raw is not None:
                    result['raw_model_responses'].append(raw)
                    result['actual_model_name'] = raw.get('model')
                    if result['actual_model_name']:
                        result['model_name'] = result['actual_model_name']
                error_usage = raw.get('usage') if isinstance(raw, dict) else None
                if isinstance(error_usage, dict):
                    for key in ('prompt_tokens','completion_tokens','total_tokens'):
                        value = error_usage.get(key)
                        if value is not None:
                            result['observed_tokens'][key] += value
                            if result[key] is not None:
                                result[key] += value
                result["response_logs"].append({
                    "round": round_index + 1,
                    "latency": round(time.perf_counter() - response_started, 6),
                    "error": redact(str(exc)), "usage": error_usage, "raw_response": raw,
                })
                result['request_logs'][-1]['status'] = 'failed'
                checkpoint()
                raise
            result['request_logs'][-1]['status'] = 'returned'
            result["model_name"] = response["model_name"]
            result['actual_model_name'] = response['model_name']
            raw = response.get('raw_response', {k: response.get(k) for k in ('message','usage','model_name','finish_reason')})
            result['raw_model_responses'].append(raw)
            result["response_logs"].append({
                "round": round_index + 1, "model_name": response["model_name"],
                "latency": round(time.perf_counter()-response_started,6), "adapter_latency": response.get('latency'),
                "usage": response.get("usage"), "raw_response": raw,
                "finish_reason": response["finish_reason"],
            })
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                value = (response.get("usage") or {}).get(key)
                if value is None:
                    result["usage_complete"] = False
                else:
                    result['observed_tokens'][key] += value
                result[key] = None if value is None or result[key] is None else result[key] + value
            message = response["message"]
            messages.append(message)
            calls = message.get("tool_calls") or []
            checkpoint()
            if not calls:
                result["answer"] = message.get("content") or ""
                if response["finish_reason"] not in {"stop"} or not result["answer"]:
                    result.update(status="incomplete", error="No complete final answer")
                break
            if round_index == request_limit - 1:
                result['unexecuted_tool_calls'].extend(dict(tool_call=call, reason='round_limit') for call in calls)
                result.update(status="round_limit", error="Exceeded maximum tool rounds")
                break
            for call in calls:
                tool_started = time.perf_counter()
                arguments = None
                parse_error, exception = None, None
                raw_arguments = call["function"]["arguments"]
                name = call["function"]["name"]
                try:
                    arguments = json.loads(raw_arguments)
                    if name not in allowed_names or not valid_call(name, arguments):
                        raise ValueError('Tool name/argument names/types violate tool schema')
                    tool_result = execute_tool(name, arguments)
                except Exception as exc:
                    exception = f'{type(exc).__name__}: {exc}'
                    if isinstance(exc, json.JSONDecodeError):
                        parse_error = exception
                    tool_result = {"success": False, "error": redact(str(exc))}
                result["tool_logs"].append({
                    "tool_call_id": call["id"], "round": round_index + 1,
                    "tool_name": name, "arguments": arguments, "raw_arguments": raw_arguments,
                    "parsed_arguments": arguments, "parse_error": parse_error, "exception": exception,
                    "schema_valid": valid_call(name, arguments),
                    "success": tool_result.get("success", False), "result": tool_result,
                    "latency": round(time.perf_counter() - tool_started, 6),
                })
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(tool_result, ensure_ascii=False)})
                checkpoint()
                if stop_on_tool_error and not tool_result.get('success'):
                    result.update(status='tool_error', error=tool_result.get('error','Tool failed'))
                    break
            if result['status'] != 'completed':
                break
        else:
            result.update(status="round_limit", error="Exceeded maximum tool rounds")
    except ModelError as exc:
        result.update(status="not_applicable" if exc.kind == "tool_incompatible" else "api_error",
                      error=str(exc))
    except Exception as exc:
        result.update(status="program_error", error=redact(str(exc)))
    result["latency"] = round(time.perf_counter() - started, 6)
    result['api_latency'] = sum(log['latency'] for log in result['response_logs'])
    result['tool_latency'] = sum(log['latency'] for log in result['tool_logs'])
    result['finished_at'] = datetime.now(timezone.utc).isoformat()
    result['messages'] = messages
    if not result['response_logs'] or not any(log.get('usage') for log in result['response_logs']):
        result.update(prompt_tokens=None, completion_tokens=None, total_tokens=None)
    if not result['usage_complete']:
        result['cost']['reason'] = 'pricing_not_configured; usage_incomplete_or_partial'
    return redact(result)


# Reject extra parameter names in both the advertised schema and the dispatcher.
for _tool in TOOLS:
    _tool['function']['parameters']['additionalProperties'] = False
