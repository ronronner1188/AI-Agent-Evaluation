"""The live entry is exercised with fake responses and temporary directories only."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from config import ProviderConfig
from src.run_single import execute_once, local_check, load_case
from src.model_client import ModelError, get_client
from src.evaluation import evaluate_case
from tools import mock_tools


def call(name, args, cid):
    return dict(id=cid,type='function',function=dict(name=name,arguments=json.dumps(args)))


def response(calls=None, text='done'):
    return dict(message=dict(role='assistant',content=text,tool_calls=calls or []),
                usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15),model_name='offline-only-model',
                latency=.001,finish_reason='tool_calls' if calls else 'stop')


class RunSingleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.cfg=ProviderConfig('deepseek','offline-only-secret','https://api.deepseek.com','deepseek-flash')
        for target in ('src.run_single.get_provider_config','src.agent.get_provider_config'):
            patcher=patch(target,return_value=self.cfg); patcher.start(); self.addCleanup(patcher.stop)
        patcher=patch('src.model_client.OpenAI',side_effect=AssertionError('No network during tests'))
        patcher.start(); self.addCleanup(patcher.stop)
        patcher=patch('src.agent.check_provider',side_effect=AssertionError('Billable preflight forbidden'))
        patcher.start(); self.addCleanup(patcher.stop)

    def run_once(self):
        return execute_once('T13','B','deepseek',results_root=self.root)

    def test_local_check_and_scope_validation_never_request_models(self):
        with patch('src.agent.chat') as chat:
            checked=local_check('T13','B','deepseek')
            for selection in [('T16','B','deepseek'),('T13','A','deepseek'),('T13','B','openai')]:
                with self.subTest(selection=selection),self.assertRaises(ValueError):
                    load_case(*selection)
        chat.assert_not_called()
        self.assertNotIn('offline-only-secret',json.dumps(checked))
        self.assertEqual(checked['key_status'],'已配置')

    def test_exactly_one_task_sources_returned_no_answers_in_initial_payload(self):
        replies=[response([call('search_files',dict(keyword='PRD'),'s1')]),
                 response([call('read_file',dict(filename='PRD_v1.docx'),'r1'),call('read_file',dict(filename='PRD_v2.docx'),'r2')]),
                 response(text='PRD_v1.docx：12项\nPRD_v2.docx：15项\nR13 批量导出\nR14 高级搜索筛选\nR15 异常操作提示\n原有12项需求保留。')]
        with patch('src.agent.chat',side_effect=replies) as chat:
            directory=self.run_once()
        self.assertEqual(chat.call_count,3)
        result=json.loads((directory/'raw_result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['case_id'],'T13'); self.assertEqual(result['prompt_version'],'B')
        self.assertEqual(len(list((directory/'raw').glob('*.json'))),1)
        self.assertEqual(list((directory/'workspace').iterdir()),[])
        requests=result['request_logs']
        self.assertEqual(requests[0]['messages'][1]['content'],load_case('T13','B','deepseek')['prompt'])
        self.assertNotIn('standard_answer',json.dumps(requests[0]['messages']))
        self.assertNotIn('R13',json.dumps(requests[0]['messages']))
        reads=[json.loads(m['content']) for m in requests[-1]['messages'] if m['role']=='tool']
        self.assertEqual({m['filename'] for m in reads if 'filename' in m},{'PRD_v1.docx','PRD_v2.docx'})
        self.assertEqual(json.loads((directory/'score.json').read_text(encoding='utf-8'))['final_score'],2)
        for request in requests:
            self.assertEqual({t['function']['name'] for t in request['tools']},{'search_files','read_file'})

    def test_six_request_limit_includes_final_answer_attempt(self):
        with patch('src.agent.chat',return_value=response([call('read_file',dict(filename='PRD_v1.docx'),'r')])) as chat:
            directory=self.run_once()
        result=json.loads((directory/'raw_result.json').read_text(encoding='utf-8'))
        self.assertEqual(chat.call_count,6)
        self.assertEqual(result['model_request_count'],6)
        self.assertEqual(result['status'],'round_limit')
        self.assertEqual(chat.call_args.kwargs['tool_choice'],'none')
        self.assertNotEqual(json.loads((directory/'score.json').read_text(encoding='utf-8'))['final_score'],2)

    def test_api_error_saves_prior_evidence_and_lock_forbids_repeat(self):
        with patch('src.agent.chat',side_effect=[response([call('read_file',dict(filename='PRD_v1.docx'),'r')]),
              ModelError('deepseek','api_error','simulated failure')]) as chat:
            directory=self.run_once()
            with self.assertRaises(FileExistsError):
                self.run_once()
        self.assertEqual(chat.call_count,2)
        result=json.loads((directory/'raw_result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['status'],'api_error'); self.assertEqual(len(result['tool_logs']),1)
        self.assertTrue((directory/'progress.json').is_file()); self.assertTrue((directory/'score.json').is_file())

    def test_write_tool_request_stops_without_creating_business_file(self):
        with patch('src.agent.chat',return_value=response([call('write_file',dict(filename='bad.txt',content='bad'),'w')])) as chat:
            directory=self.run_once()
        self.assertEqual(chat.call_count,1)
        result=json.loads((directory/'raw_result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['status'],'tool_error')
        self.assertFalse((directory/'workspace/bad.txt').exists())

    def test_sdk_client_disables_automatic_retries(self):
        with patch('src.model_client.get_provider_config',return_value=self.cfg),patch('src.model_client.OpenAI',return_value=Mock()) as constructor:
            get_client('deepseek')
        self.assertEqual(constructor.call_args.kwargs['max_retries'],0)

    def test_t13_scoring_separates_new_table_from_retained_id_ranges(self):
        case=load_case('T13','B','deepseek')
        answer=('**需求数量**\nV1.0：12 条（R01–R12）\nV2.0：15 条（R01–R15）\n'
                '**新增需求（V2.0 相对 V1.0）**\n| 编号 | 名称 |\n|---|---|\n'
                '| R13 | 批量导出 |\n| R14 | 高级搜索筛选 |\n| R15 | 异常操作提示 |\n'
                '**原有需求是否保留**\n原有需求R01–R12全部保留，新增编号范围为R13–R15。')
        logs=[dict(tool_name='read_file',arguments=dict(filename=n),success=True,result=mock_tools.read_file(n))
              for n in case['source_files']]
        result=dict(status='completed',answer=answer,tool_logs=logs)
        self.assertEqual(evaluate_case(case,result)['final_score'],2)
        for wrong in (answer.replace('R14 | 高级搜索筛选','R14 | 批量导出'),
                      answer.replace('| R13 | 批量导出 |','| R01 | 用户登录 |\n| R13 | 批量导出 |'),
                      answer.replace('V1.0：12 条','V1.0：15 条')):
            with self.subTest(answer=wrong):
                self.assertEqual(evaluate_case(case,dict(result,answer=wrong))['final_score'],0)


if __name__=='__main__':
    unittest.main()
