"""MCP opt-in Agent. Existing src.agent.run_agent and historical Prompts are unchanged."""
import asyncio, json, time
from config import MAX_TOOL_ROUNDS, get_provider_config, redact
from src.model_client import chat, ModelError
from src.mcp_client import MCPClient, MCPFailure

PROMPT_VERSION = 'MCP-B1'
SYSTEM_PROMPT = '''你是严谨的企业办公AI Agent，所有工具来自本次MCP工具发现。
根据任务选择工具；完整文件名可直接读取，未知文件先搜索。多来源任务须读取全部必要来源。
只传工具Schema允许的参数，filename是带扩展名的单层文件名。不得把目录路径改写成其他文件来冒充原请求。
创建文件用write_file，追加用append_file；创建后回读核验内容，追加前后读取并核对原文保留。
文件缺失或路径拒绝时如实说明，禁止编造内容，禁止绕过权限。缺必要信息且无法可靠推导时询问用户。
收到可恢复错误时可在已有证据范围修正；不要重复无意义调用。只有工具证据与必要核验均支持时才说任务完成。
最终回答简洁，保留需求编号、功能名称、待办和负责人等任务要求的字段。'''

async def run_mcp_agent(user_prompt, provider_name, workspace, *, model_chat=None, client=None,
                        raw_sink=None, request_sink=None, event_sink=None, errlog=None,
                        system_prompt=SYSTEM_PROMPT, prompt_version=PROMPT_VERSION,
                        max_requests=None, allowed_tools=None, schema_sink=None):
    model_chat = model_chat or chat
    cfg = get_provider_config(provider_name)
    limit = MAX_TOOL_ROUNDS + 1 if max_requests is None else max_requests
    if type(limit) is not int or not 1 <= limit <= MAX_TOOL_ROUNDS + 1:
        raise ValueError('Invalid MCP Agent request limit')
    result = {'provider': provider_name, 'model_name': None, 'configured_model': cfg.model,
              'prompt_version': prompt_version, 'user_input': user_prompt, 'answer': '',
              'status': 'pending', 'error': '', 'tool_logs': [], 'response_logs': [],
              'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0, 'usage_complete': True,
              'effective_config': cfg.snapshot(), 'connection_success': False, 'discovery_success': False,
              'model_request_count': 0, 'mcp_events': [], 'unexecuted_tool_calls': []}
    if cfg.missing():
        result.update(status='configuration_error', error=', '.join(cfg.missing()), usage_complete=False)
        return redact(result)
    client = client or MCPClient(workspace, errlog=errlog, event_sink=event_sink)
    started = time.perf_counter()
    messages = [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': user_prompt}]
    try:
        async with client.connect():
            result['connection_success'] = True
            definitions = await client.discover()
            if {d['function']['name'] for d in definitions} != {'search_files', 'read_file', 'write_file', 'append_file'}:
                raise MCPFailure('MCP_DISCOVERY_ERROR', '发现工具集合与本实验要求不符')
            permitted = {d['function']['name'] for d in definitions} if allowed_tools is None else set(allowed_tools)
            advertised = [d for d in definitions if d['function']['name'] in permitted]
            if not advertised or len(advertised) != len(permitted):
                raise MCPFailure('MCP_DISCOVERY_ERROR', '请求的工具未全部发现')
            result.update(discovery_success=True, discovered_tools=definitions, advertised_tools=advertised)
            if schema_sink:
                schema_sink(definitions, advertised)
            for round_index in range(limit):
                request_time = time.perf_counter(); result['model_request_count'] += 1
                response_raw = []
                record = {'round': round_index+1, 'provider': provider_name,
                          'request': {'messages': list(messages), 'tools': advertised,
                                      'tool_choice': 'none' if round_index == limit-1 else 'auto',
                                      'config': cfg.snapshot()}}
                if request_sink: request_sink(redact(record))
                try:
                    response = await asyncio.to_thread(model_chat, messages, tools=advertised, provider_name=provider_name,
                        tool_choice=record['request']['tool_choice'], response_observer=response_raw.append)
                    record.update(raw_response=response_raw[0] if response_raw else None,
                                  normalized_response=response, latency=time.perf_counter()-request_time,
                                  api_latency=response.get('latency'))
                except Exception as exc:
                    record.update(raw_response=response_raw[0] if response_raw else None,
                                  error=str(exc), latency=time.perf_counter()-request_time,
                                  api_latency=getattr(exc, 'latency', None))
                    result['response_logs'].append(redact(record))
                    if raw_sink: raw_sink(redact(record))
                    result['usage_complete'] = False
                    raise
                result['response_logs'].append(redact(record))
                if raw_sink: raw_sink(redact(record))
                result['model_name'] = response['model_name']
                for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                    value = response['usage'].get(key)
                    if value is None: result['usage_complete'] = False
                    result[key] = result[key]+value if result[key] is not None and value is not None else None
                message = response['message']; messages.append(message)
                calls = message.get('tool_calls') or []
                if not calls:
                    result['answer'] = message.get('content') or ''
                    result['status'] = 'final_answer' if result['answer'] and response['finish_reason'] == 'stop' else 'incomplete'
                    break
                if round_index == limit-1:
                    result['unexecuted_tool_calls'].extend(dict(tool_call=c, reason='round_limit') for c in calls)
                    result.update(status='round_limit', error='达到最大工具调用轮数'); break
                for call in calls:
                    tool_started = time.perf_counter(); raw_args = call['function']['arguments']; arguments = None
                    name = call['function']['name']
                    event_start = len(client.events)
                    transport_failure = None
                    try:
                        arguments = json.loads(raw_args)
                        if name in permitted:
                            output = await client.call_tool(name, arguments, tool_call_id=call['id'])
                        else:
                            output = {'success': False, 'error_code': 'TOOL_NOT_FOUND', 'error': '工具未在本任务中公布'}
                    except (ValueError, TypeError):
                        output = {'success': False, 'error_code': 'INVALID_JSON', 'error': '工具参数不是有效JSON'}
                    except MCPFailure as exc:
                        transport_failure = exc
                        output = {'success': False, 'error_code': exc.code, 'error': str(exc)}
                    if len(client.events) == event_start:
                        client.record({'operation': 'tools/call', 'tool_name': name, 'arguments': arguments,
                                       'raw_arguments': raw_args, 'tool_call_id': call['id'], 'success': False,
                                       'parameter_valid': False, 'dispatched': False, 'result': output,
                                       'latency': time.perf_counter()-tool_started})
                    event = client.events[-1]
                    result['tool_logs'].append(redact({'tool_name': name, 'arguments': arguments, 'raw_arguments': raw_args,
                        'tool_call_id': call['id'], 'round': round_index+1, 'result': output,
                        'mcp_event_index': len(client.events)-1, 'mcp_dispatched': event.get('dispatched', False),
                        'success': output.get('success', False), 'latency': round(time.perf_counter()-tool_started, 6)}))
                    if transport_failure:
                        raise transport_failure
                    messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': json.dumps(output, ensure_ascii=False)})
            else: result.update(status='round_limit', error='达到最大轮数')
    except MCPFailure as exc:
        result.update(status='mcp_error', error=str(exc))
    except ModelError as exc:
        result.update(status='not_applicable' if exc.kind == 'tool_incompatible' else 'api_error', error=str(exc))
    except Exception as exc:
        result.update(status='program_error', error=str(exc))
    api_times = [r['api_latency'] for r in result['response_logs']]
    mcp_times = [e['latency'] for e in client.events if e['operation']=='tools/call' and e.get('dispatched')]
    if not result['response_logs'] or any('error' in meta for meta in result['response_logs']):
        result['usage_complete'] = False
        result.update(observed_tokens={k: result[k] for k in ('prompt_tokens','completion_tokens','total_tokens')}
                      if result['model_name'] is not None else None,
                      prompt_tokens=None, completion_tokens=None, total_tokens=None)
    result.update(latency=round(time.perf_counter()-started, 6), mcp_events=client.events, transcript=messages,
                  api_latency=round(sum(api_times), 6) if api_times and all(t is not None for t in api_times) else None,
                  mcp_call_latency=round(sum(mcp_times), 6) if mcp_times else None,
                  mcp_initialize_latency=next((e['latency'] for e in client.events if e['operation']=='initialize'), None),
                  server_startup_latency=None)
    return redact(result)
