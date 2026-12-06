"""T13 entry and scripted responses over a real stdio MCP subprocess."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp_support.common import SANDBOX
from mcp_support.sdk_session import server_parameters
from src.mcp_client import MCPClient
from src.run_prompt_a import read_json
from src.run_single_mcp import execute_once
from tools.mock_tools import FILES


def call(name, identifier, **args):
    return dict(id=identifier, type='function', function=dict(name=name, arguments=json.dumps(args)))


def reply(*calls, answer=''):
    return dict(message=dict(role='assistant', content=answer, tool_calls=list(calls)),
                finish_reason='tool_calls' if calls else 'stop', model_name='offline-t13',
                usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15), latency=.01)


class SingleMCPTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='offline_step12_', dir=SANDBOX)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ('src.model_client.OpenAI', 'tools.mock_tools.execute_tool'):
            guard = patch(name, side_effect=AssertionError('Offline parent must use the MCP subprocess'))
            guard.start()
            self.addCleanup(guard.stop)

    def run_script(self, *turns, **kwargs):
        captured = []
        scripted = iter(turns)

        def model(messages, *, tools, tool_choice, provider_name, response_observer):
            item = next(scripted)
            captured.append((copy.deepcopy(messages), tools, tool_choice))
            response_observer(dict(model=item['model_name'], choices=[dict(message=item['message'])]))
            return item

        path = execute_once('T13','B','deepseek', offline_root=self.root, model_chat=model, **kwargs)
        return path, captured

    def test_t13_only_with_real_protocol_results_and_no_prompt_leak(self):
        for args in [('T03','B','deepseek'), ('T13','C','deepseek'), ('T13','B','qwen')]:
            with self.assertRaises(ValueError):
                execute_once(*args, offline_root=self.root, model_chat=lambda *a: self.fail())
        path, requests = self.run_script(
            reply(call('search_files','s',keyword='PRD')),
            reply(call('read_file','v1',filename='PRD_v1.docx'), call('read_file','v2',filename='PRD_v2.docx')),
            reply(answer='PRD_v1.docx：12项\nPRD_v2.docx：15项\n## 新增需求\n'
                         'R13 批量导出\nR14 高级搜索筛选\nR15 异常操作提示\n## 保留情况\n原有12项需求保留。'))
        raw = read_json(path/'raw_result.json')
        case = read_json(path/'case_snapshot.json')
        self.assertEqual(raw['case_id'], 'T13')
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0][0], [
            dict(role='system',content=(path/'prompt_B_sent.txt').read_text(encoding='utf-8')),
            dict(role='user',content=case['prompt'])])
        payload = json.dumps(requests[0],ensure_ascii=False)
        for token in ('standard_answer','scoring_rules','R13','批量导出'):
            self.assertNotIn(token,payload)
        tools = requests[0][1]
        self.assertEqual([d['function']['name'] for d in tools], ['search_files','read_file'])
        self.assertEqual(tools[1]['function']['parameters']['properties']['filename']['maxLength'],240)
        returned = {m['tool_call_id']: json.loads(m['content']) for m in requests[-1][0] if m['role']=='tool'}
        self.assertEqual(returned['v1']['content'], FILES['PRD_v1.docx'])
        self.assertEqual(returned['v2']['content'], FILES['PRD_v2.docx'])
        self.assertTrue(read_json(path/'acceptance.json')['passed'])
        self.assertTrue(raw['process']['exit_verified'])
        self.assertEqual(raw['tool_backend'],'mcp_stdio')
        self.assertEqual(raw['total_tokens'],45)
        self.assertIsNone(raw['server_startup_latency'])
        with self.assertRaises(FileExistsError):
            self.run_script()

    def test_real_tool_error_and_local_write_rejection(self):
        path, requests = self.run_script(
            reply(call('read_file','missing',filename='missing.txt'),
                  call('write_file','write',filename='unasked.txt',content='deny')),
            reply(answer='缺少文件，未生成结果'))
        responses = {m['tool_call_id']:json.loads(m['content']) for m in requests[1][0] if m['role']=='tool'}
        self.assertEqual(responses['missing']['error_code'],'FILE_NOT_FOUND')
        self.assertEqual(responses['write']['error_code'],'TOOL_NOT_FOUND')
        raw = read_json(path/'raw_result.json')
        self.assertEqual([t['mcp_dispatched'] for t in raw['tool_logs']],[True,False])
        self.assertTrue(raw['process']['exit_verified'])
        self.assertFalse((Path(read_json(path/'config.json')['workspace'])/'unasked.txt').exists())
        self.assertFalse(read_json(path/'acceptance.json')['passed'])

    def test_request_ceiling_saves_unexecuted_call(self):
        path, requests = self.run_script(*(reply(call('read_file',f'r{i}',filename='PRD_v1.docx')) for i in range(6)))
        raw=read_json(path/'raw_result.json')
        self.assertEqual(len(requests),6)
        self.assertEqual(requests[-1][2],'none')
        self.assertEqual(raw['status'],'round_limit')
        self.assertEqual(len(raw['tool_logs']),5)
        self.assertEqual(raw['unexecuted_tool_calls'][0]['tool_call']['id'],'r5')
        self.assertTrue(raw['process']['exit_verified'])

    def test_failed_real_session_leaves_raw_score_and_no_requests(self):
        def failing_client(workspace, **kwargs):
            parameters=server_parameters(workspace/'invalid-child-root',include_mock_sources=True)
            return MCPClient(workspace, parameters=parameters, **kwargs)

        path, requests = self.run_script(client_factory=failing_client)
        self.assertEqual(requests,[])
        self.assertEqual(read_json(path/'raw_result.json')['status'],'mcp_error')
        self.assertFalse(read_json(path/'acceptance.json')['passed'])
        self.assertEqual(read_json(path/'mcp_events.json')[-1]['operation'],'connection_error')
        self.assertTrue((path/'score.json').is_file())
