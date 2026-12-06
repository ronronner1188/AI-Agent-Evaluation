"""Scripted model messages + real MCP transport; not evidence of live model ability."""
import asyncio, copy, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from mcp import StdioServerParameters
from mcp.types import CallToolResult, TextContent
from mcp_support.common import SANDBOX, seed_workspace
from src.mcp_client import MCPClient, MCPFailure
from src.mcp_agent import run_mcp_agent
from src.model_client import ModelError

def call(name, args, identifier):
    return {'id': identifier, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args, ensure_ascii=False)}}

def reply(calls=None, answer='操作完成'):
    return {'message': {'role': 'assistant', 'content': answer if not calls else None, 'tool_calls': calls or []},
            'model_name': 'offline-scripted-model', 'finish_reason': 'tool_calls' if calls else 'stop',
            'latency': .01, 'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}}

class MCPAgentTests(unittest.TestCase):
    protocol_traces = []
    def setUp(self):
        SANDBOX.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='offline_agent_', dir=SANDBOX)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'workspace'; seed_workspace(self.root)
        self.env = patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'offline-only-key-ds', 'QWEN_API_KEY': 'offline-only-key-q',
                                          'DEEPSEEK_MODEL': 'offline-ds', 'QWEN_MODEL': 'offline-q'})
        self.env.start(); self.addCleanup(self.env.stop)
        self.network = patch('src.model_client.OpenAI', side_effect=AssertionError('Offline network forbidden'))
        self.network.start(); self.addCleanup(self.network.stop)

    def run_script(self, provider, responses):
        captured = []; stream = iter(responses)
        def fake(messages, **kwargs):
            captured.append(copy.deepcopy({'messages': messages, 'tools': kwargs['tools']}))
            item = next(stream)
            if isinstance(item, Exception): raise item
            kwargs['response_observer']({'offline_fixture': True, **item})
            return item
        result = asyncio.run(run_mcp_agent('离线协议测试', provider, self.root, model_chat=fake))
        type(self).protocol_traces.append({'mode': 'offline_scripted_model_real_mcp', 'provider_label': provider,
                                          'result': result, 'captured_requests': captured})
        return result, captured

    def test_both_provider_routes_search_read_multiple_turns_result_feedback(self):
        for provider in ['deepseek', 'qwen']:
            with self.subTest(provider=provider):
                result, captured = self.run_script(provider, [reply([call('search_files', {'keyword': 'PRD'}, 's')]),
                    reply([call('read_file', {'filename': 'PRD_v1.txt'}, 'r1'), call('read_file', {'filename': 'PRD_v2.txt'}, 'r2')]), reply()])
                self.assertEqual(result['status'], 'final_answer')
                self.assertTrue(result['connection_success'] and result['discovery_success'])
                self.assertEqual(len(captured), 3)
                self.assertEqual(result['total_tokens'], 45)
                tools = [m for m in captured[2]['messages'] if m['role'] == 'tool']
                self.assertEqual([m['tool_call_id'] for m in tools], ['s', 'r1', 'r2'])
                self.assertIn('R15', json.loads(tools[-1]['content'])['content'])

    def test_create_append_and_readback_with_same_discovered_tools(self):
        before = (self.root / 'project_log.txt').read_bytes()
        result, _ = self.run_script('qwen', [reply([call('write_file', {'filename': 'new.csv', 'content': 'ID,名称\nR13,批量导出'}, 'w'),
                    call('append_file', {'filename': 'project_log.txt', 'content': '新增记录'}, 'a')]),
                    reply([call('read_file', {'filename': 'new.csv'}, 'v1'), call('read_file', {'filename': 'project_log.txt'}, 'v2')]), reply()])
        self.assertEqual(result['status'], 'final_answer')
        self.assertTrue(all(t['success'] for t in result['tool_logs']))
        self.assertEqual((self.root / 'project_log.txt').read_bytes(), before + '\n新增记录'.encode())

    def test_missing_and_forbidden_errors_are_fed_back_without_success(self):
        result, captured = self.run_script('deepseek', [reply([call('read_file', {'filename': 'missing.txt'}, 'm'),
                call('read_file', {'filename': '../secret.txt'}, 'p')]), reply(answer='文件不存在；越权访问已拒绝')])
        errors = [json.loads(m['content']) for m in captured[-1]['messages'] if m['role'] == 'tool']
        self.assertEqual([x['error_code'] for x in errors], ['FILE_NOT_FOUND', 'PATH_FORBIDDEN'])
        self.assertFalse(any(t['success'] for t in result['tool_logs']))

    def test_bad_json_schema_and_unknown_tool_recover(self):
        malformed = call('read_file', {}, 'badjson'); malformed['function']['arguments'] = '{broken'
        result, captured = self.run_script('qwen', [reply([malformed, call('read_file', {'filename': 123}, 'badtype'),
                    call('run_shell', {}, 'badname')]), reply([call('read_file', {'filename': 'PRD_v2.txt'}, 'good')]), reply()])
        self.assertEqual([x['result'].get('error_code') for x in result['tool_logs'][:3]], ['INVALID_JSON', 'INVALID_PARAMETER', 'TOOL_NOT_FOUND'])
        self.assertTrue(result['tool_logs'][3]['success'])

    def test_model_cannot_continue_retains_raw_and_tools(self):
        result, _ = self.run_script('deepseek', [reply([call('read_file', {'filename': 'PRD_v2.txt'}, 'r')]),
                                                ModelError('deepseek', 'api_error', 'offline outage')])
        self.assertEqual(result['status'], 'api_error')
        self.assertEqual(len(result['tool_logs']), 1)
        self.assertEqual(len(result['response_logs']), 2)
        self.assertFalse(result['usage_complete'])

    def test_max_rounds_bound(self):
        with patch('src.mcp_agent.MAX_TOOL_ROUNDS', 1):
            result, _ = self.run_script('deepseek', [reply([call('read_file', {'filename': 'PRD_v2.txt'}, 'r')]),
                                                   reply([call('read_file', {'filename': 'PRD_v2.txt'}, 'r2')])])
        self.assertEqual(result['status'], 'round_limit'); self.assertEqual(len(result['tool_logs']), 1)

    def test_real_subprocess_start_failure_normalized(self):
        import sys
        parameters = StdioServerParameters(command=sys.executable, args=['-c', 'raise SystemExit(3)'], env={})
        client = MCPClient(self.root, parameters=parameters, timeout=2)
        async def start():
            with self.assertRaises(MCPFailure):
                async with client.connect(): pass
        asyncio.run(start())
        self.assertFalse(any(x.get('success') for x in client.events))

    def test_list_failure_and_transport_failure(self):
        async def check():
            client = MCPClient(self.root)
            client.session = AsyncMock(); client.session.list_tools.side_effect = RuntimeError('offline tools/list outage')
            with self.assertRaises(MCPFailure): await client.discover()
            client.schemas = {'read_file': {'type': 'object'}}
            client.session.call_tool.side_effect = RuntimeError('offline transport lost')
            with self.assertRaises(MCPFailure): await client.call_tool('read_file', {'filename': 'x.txt'})
            self.assertEqual(client.events[-1]['error_code'], 'MCP_TRANSPORT_ERROR')
        asyncio.run(check())

    def test_empty_inconsistent_and_unstructured_results(self):
        self.assertEqual(MCPClient.parse_result(CallToolResult(content=[]))['error_code'], 'MCP_EMPTY_RESULT')
        contradictory = CallToolResult(content=[], structuredContent={'success': True}, isError=True)
        self.assertEqual(MCPClient.parse_result(contradictory)['error_code'], 'MCP_INVALID_RESULT')
        invalid = CallToolResult(content=[TextContent(type='text', text='{"content":"x"}')])
        self.assertEqual(MCPClient.parse_result(invalid)['error_code'], 'MCP_INVALID_RESULT')

    def test_server_env_contains_no_provider_keys(self):
        from mcp_support.sdk_session import server_parameters
        self.assertFalse(any('KEY' in key or 'TOKEN' in key for key in server_parameters(self.root).env))
        from tools.mock_tools import read_file
        self.assertTrue(read_file('PRD_v2.docx')['success'])

    def test_missing_key_stops_before_mcp_or_model_requests(self):
        with patch.dict(os.environ, {'QWEN_API_KEY': ''}):
            result=asyncio.run(run_mcp_agent('test','qwen',self.root))
        self.assertEqual(result['status'],'configuration_error')
        self.assertEqual(result['model_request_count'],0)

    def test_raw_sdk_observer_preserves_full_response_without_key(self):
        from src import model_client
        from openai.types.chat import ChatCompletion
        from unittest.mock import Mock
        completion=ChatCompletion.model_validate({'id':'offline-sdk-raw','object':'chat.completion','created':1,
            'model':'offline-returned','choices':[{'index':0,'message':{'role':'assistant','content':'done'},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
        client=Mock();client.chat.completions.create.return_value=completion; captured=[]
        with patch.object(model_client,'get_client',return_value=client):
            model_client.chat([],provider_name='deepseek',response_observer=captured.append)
        self.assertEqual(captured[0]['id'],'offline-sdk-raw')
        self.assertEqual(captured[0]['usage']['total_tokens'],15)
        self.assertNotIn('offline-only-key-ds',json.dumps(captured))
