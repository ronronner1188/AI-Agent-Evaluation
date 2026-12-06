import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.model_client import ModelError
from src.prompt_bc_evidence import observe, proposed_score
from src.run_prompt_a import A_ROOT, digest, read_json
from src.run_prompt_bc import execute, plan_runs, preflight, REFERENCE
from tools import mock_tools


class PromptBCOfflineTests(unittest.TestCase):
    def test_exact_batch_ceiling_prompt_isolation_and_freeze(self):
        _, cases, _, _, extras = preflight()
        prompts = json.loads(extras['system_messages.json'])
        case = cases[0]
        expected = case['standard_answer']['matching_files']
        options = []

        def fake_chat(messages, *, tools, provider_name, tool_choice):
            task_num, round_num = divmod(len(options), 6)
            rid = plan_runs()[task_num]['run_id']
            self.assertEqual(provider_name, 'deepseek')
            self.assertEqual(messages[:2], [
                dict(role='system', content=prompts[rid[-1]]),
                dict(role='user', content=case['prompt']),
            ])
            self.assertEqual(tool_choice, 'none' if round_num == 5 else 'auto')
            options.append(tool_choice)
            if round_num == 0:
                self.assertFalse(mock_tools.read_file('isolation.txt')['success'])
                self.assertTrue(mock_tools.write_file('isolation.txt', rid)['success'])
            message = dict(role='assistant')
            if round_num == 5:
                message['content'] = '\n'.join('- ' + f for f in expected)
            else:
                message['tool_calls'] = [dict(id=f'mock{round_num}', type='function',
                    function=dict(name='search_files', arguments=json.dumps(dict(keyword='搜索'))))]
            return dict(message=message, model_name='deepseek-flash',
                        finish_reason='stop' if round_num == 5 else 'tool_calls',
                        usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15))

        with TemporaryDirectory() as temp, patch('src.model_client.chat', side_effect=fake_chat) as api:
            out = execute(offline_root=temp)
            records = read_json(out/'records.json')
            self.assertEqual([r['run_id'] for r in records],
                             ['T03_R1_B','T03_R1_C','T03_R2_C','T03_R2_B','T03_R3_B','T03_R3_C'])
            self.assertEqual(api.call_count, read_json(out/'manifest.json')['model_requests'])
            self.assertEqual(api.call_count, 36)
            self.assertTrue(all(r['final_score'] is None and r['review_status'] == 'pending' for r in records))
            self.assertEqual(len(list((out/'workspaces').glob('*/isolation.txt'))), 6)
            hashes = read_json(out/'frozen_sha256.json')
            self.assertIn('code/docs/test_case_design.md', hashes)
            self.assertTrue(all(digest(out/path)==h for path, h in hashes.items()))
            with self.assertRaises(FileExistsError):
                execute(offline_root=temp)
            self.assertEqual(api.call_count, 36)

    def test_connection_continues_and_account_error_stops(self):
        with TemporaryDirectory() as temp, patch('src.model_client.chat', side_effect=[
                ModelError('deepseek','api_error','APIConnectionError; HTTP=None; Connection error.'),
                ModelError('deepseek','api_error','AuthenticationError; HTTP=401; invalid_api_key')]) as api:
            out = execute(offline_root=temp)
            records = read_json(out/'records.json')
            self.assertEqual(api.call_count, 2)
            self.assertEqual(read_json(out/'manifest.json')['status'], 'stopped')
            self.assertTrue(records[0]['connection_error'])
            self.assertIsNone(records[0]['prompt_tokens'])
            self.assertEqual(records[1]['status'], 'api_error')
            self.assertTrue(all(r['status']=='not_run_batch_stopped' for r in records[2:]))
            for r in records[:2]:
                self.assertTrue((out/r['task_path']/'result.json').exists())
                self.assertTrue((out/r['task_path']/'score.json').exists())

    def test_historical_delivery_scope_replay(self):
        _, cases, _, _, _ = preflight()
        initial_a = A_ROOT / 'baseline_DeepSeek_A_20261204T142705_ba1e769d56'
        for parent, name, listed, fabricated in [
                (initial_a, 'T03', False, False),
                (REFERENCE, 'T03_R1_A', False, False), (REFERENCE, 'T03_R3_A', False, False),
                (REFERENCE, 'T03_R2_A', True, False), (REFERENCE, 'T03_R2_B', True, False),
                (REFERENCE, 'T03_R1_B', True, True)]:
            with self.subTest(name=name):
                task = parent/'tasks'/name
                result = read_json(task/'result.json')
                facts = observe(cases[0], result, read_json(task/'score.json'))
                evidence = facts['delivery_evidence']
                self.assertEqual(facts['search_evidence']['first_complete']['round'], 1)
                self.assertEqual(evidence['automatic_main_list_correct'], listed)
                scope = dict(facts='fabricated' if fabricated else 'supported',
                             main_list='correct' if listed else 'missing', required_tool_evidence=True)
                self.assertEqual(proposed_score(result['status'],scope), 2 if listed and not fabricated else 0)
        connection_task = initial_a/'tasks/T08'
        result = read_json(connection_task/'result.json')
        facts = observe(cases[0], result, read_json(connection_task/'score.json'))
        self.assertIsNone(facts['final_score'])
        self.assertEqual(facts['review_status'], 'not_gradable_connection')
