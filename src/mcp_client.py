"""Standard MCP SDK stdio client and discovered-schema Function Calling mapping."""
from contextlib import asynccontextmanager
from datetime import timedelta
import json, time
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from jsonschema import Draft202012Validator, ValidationError
from config import redact
from mcp_support.common import now
from mcp_support.sdk_session import server_parameters

class MCPFailure(RuntimeError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(redact(f'{code}: {detail}'))

def exception_details(exc):
    if isinstance(exc, BaseExceptionGroup):
        return [item for sub in exc.exceptions for item in exception_details(sub)]
    return [{'type': type(exc).__name__, 'message': str(exc)}]


class MCPClient:
    def __init__(self, root, *, errlog=None, parameters=None, event_sink=None, timeout=12, include_mock_sources=False):
        self.parameters = parameters or server_parameters(root, include_mock_sources=include_mock_sources)
        self.errlog, self.event_sink, self.timeout = errlog, event_sink, timeout
        self.events, self.definitions, self.schemas = [], [], {}
        self.session = None

    def record(self, event):
        event = redact({'timestamp': now(), **event})
        self.events.append(event)
        if self.event_sink: self.event_sink(event)

    @asynccontextmanager
    async def connect(self):
        started = time.perf_counter()
        body_error = None
        phase = 'spawn'
        try:
            async with stdio_client(self.parameters, **({'errlog': self.errlog} if self.errlog else {})) as streams:
                phase = 'initialize'
                async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=self.timeout)) as session:
                    info = await session.initialize()
                    self.session = session
                    self.schemas, self.definitions = {}, []
                    self.record({'operation': 'initialize', 'success': True, 'latency': time.perf_counter()-started,
                                 'response': info.model_dump(mode='json')})
                    phase = 'session'
                    try:
                        yield self
                    except Exception as exc:
                        body_error = exc
                        raise
                    finally:
                        self.session = None
            self.record({'operation': 'close', 'success': True, 'latency': time.perf_counter()-started})
        except MCPFailure:
            raise
        except Exception as exc:
            self.session = None
            # anyio task groups may wrap caller exceptions on context exit.
            # Preserve the caller's model/API error instead of relabeling it MCP.
            if body_error is not None:
                raise body_error
            self.record({'operation': 'connection_error', 'success': False, 'phase': phase,
                         'error_code': 'MCP_CONNECTION_ERROR', 'exception_type': type(exc).__name__,
                         'exception_details': exception_details(exc), 'error': str(exc),
                         'latency': time.perf_counter()-started})
            raise MCPFailure('MCP_CONNECTION_ERROR', str(exc)) from None

    async def discover(self):
        if self.session is None: raise MCPFailure('MCP_NOT_CONNECTED', '尚未连接服务器')
        started = time.perf_counter(); tools = []; cursor = None
        try:
            seen_cursors = set()
            while True:
                result = await self.session.list_tools(cursor=cursor)
                self.record({'operation': 'tools/list', 'success': True, 'response': result.model_dump(mode='json'),
                             'latency': time.perf_counter()-started})
                tools.extend(result.tools)
                cursor = result.nextCursor
                if not cursor: break
                if cursor in seen_cursors: raise ValueError('Repeated pagination cursor')
                seen_cursors.add(cursor)
                if len(seen_cursors) > 10: raise ValueError('Excessive discovery pages')
            if not tools: raise ValueError('Empty tool list')
            self.schemas = {}; self.definitions = []
            for tool in tools:
                if tool.name in self.schemas: raise ValueError('Duplicate tool name')
                if not tool.description: raise ValueError('Missing tool description')
                Draft202012Validator.check_schema(tool.inputSchema)
                self.schemas[tool.name] = tool.inputSchema
                self.definitions.append({'type': 'function', 'function': {
                    'name': tool.name, 'description': tool.description, 'parameters': tool.inputSchema}})
            return self.definitions
        except Exception as exc:
            self.record({'operation': 'discovery_error', 'success': False, 'error': str(exc)})
            raise MCPFailure('MCP_DISCOVERY_ERROR', str(exc)) from None

    @staticmethod
    def parse_result(result):
        value = result.structuredContent
        if not isinstance(value, dict):
            text = '\n'.join(block.text for block in result.content if getattr(block, 'type', None) == 'text')
            if not text.strip():
                return {'success': False, 'error_code': 'MCP_EMPTY_RESULT', 'error': 'MCP返回空结果，未确认完成'}
            try: value = json.loads(text)
            except (ValueError, TypeError):
                return {'success': False, 'error_code': 'MCP_TOOL_ERROR', 'error': text}
        if not isinstance(value, dict) or not isinstance(value.get('success'), bool):
            return {'success': False, 'error_code': 'MCP_INVALID_RESULT', 'error': 'MCP返回结构缺少success布尔字段'}
        if result.isError and value['success']:
            return {'success': False, 'error_code': 'MCP_INVALID_RESULT', 'error': 'MCP错误标志与业务结果冲突'}
        return value

    async def call_tool(self, name, arguments, *, tool_call_id=None):
        started = time.perf_counter(); valid = True; dispatched = False; raw = None
        if self.session is None:
            self.record({'operation': 'tools/call', 'tool_name': name, 'arguments': arguments,
                         'tool_call_id': tool_call_id, 'success': False, 'dispatched': False,
                         'parameter_valid': None, 'error_code': 'MCP_NOT_CONNECTED',
                         'error': '尚未连接服务器', 'latency': time.perf_counter()-started})
            raise MCPFailure('MCP_NOT_CONNECTED', '尚未连接服务器')
        if name not in self.schemas:
            valid = False; output = {'success': False, 'error_code': 'TOOL_NOT_FOUND', 'error': '工具未被发现，拒绝执行'}
        else:
            try: Draft202012Validator(self.schemas[name]).validate(arguments)
            except ValidationError:
                valid = False
            if not valid:
                output = {'success': False, 'error_code': 'INVALID_PARAMETER', 'error': '参数不符合已发现的MCP工具Schema'}
            else:
                try:
                    dispatched = True
                    response = await self.session.call_tool(name, arguments)
                    raw = response.model_dump(mode='json'); output = self.parse_result(response)
                except Exception as exc:
                    self.record({'operation': 'tools/call', 'tool_name': name, 'arguments': arguments,
                                 'tool_call_id': tool_call_id, 'success': False, 'dispatched': dispatched,
                                 'parameter_valid': valid, 'error_code': 'MCP_TRANSPORT_ERROR',
                                 'exception_type': type(exc).__name__, 'error': str(exc),
                                 'latency': time.perf_counter()-started})
                    raise MCPFailure('MCP_TRANSPORT_ERROR', str(exc)) from None
        output = redact(output)
        self.record({'operation': 'tools/call', 'tool_name': name, 'arguments': arguments,
                     'tool_call_id': tool_call_id, 'parameter_valid': valid, 'dispatched': dispatched,
                     'success': output.get('success', False), 'result': output, 'raw_mcp_response': raw,
                     'mcp_is_error': raw.get('isError') if raw is not None else None,
                     'latency': round(time.perf_counter()-started, 6)})
        return output
