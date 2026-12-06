import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.agent import run_agent
from src.model_client import ModelError
from src.prompt_ab_stability_report import build, route_context_review
from src.run_prompt_ab_stability import execute, plan_runs, t03_delivery
from src.run_prompt_a import read_json
from tools import mock_tools


class StabilityTests(unittest.TestCase):
    def test_thirty_isolated_runs_with_network_error_and_request_limits(self):
        seen = []
        context = {}

        def fake_chat(messages, *, tools, provider_name, tool_choice):
            entry, calls = context['entry'], context['calls']
            calls.append(tool_choice)
            if len(calls) == 1:
                self.assertEqual([m['role'] for m in messages], ['system', 'user'])
            self.assertEqual(provider_name, 'deepseek')
            if entry['run_id'] == 'T08_R1_B':
                raise ModelError('deepseek', 'api_error', 'APIConnectionError; HTTP=None; Connection error.')
            if len(calls) == 6:
                self.assertEqual(tool_choice, 'none')
                message = dict(role='assistant', content='模拟最终回答')
            else:
                self.assertEqual(tool_choice, 'auto')
                message = dict(role='assistant', tool_calls=[dict(
                    id='mock' + str(len(calls)), type='function',
                    function=dict(name='search_files', arguments=json.dumps(dict(keyword='搜索'))),
                )])
            return dict(message=message, model_name='deepseek-flash',
                        finish_reason='stop' if len(calls) == 6 else 'tool_calls',
                        usage=dict(prompt_tokens=10, completion_tokens=2, total_tokens=12))

        def runner(prompt, arm, provider, **kwargs):
            entry = plan_runs()[len(seen)]
            self.assertEqual((kwargs['case_id'], arm), (entry['case_id'], entry['prompt_version']))
            self.assertEqual(kwargs['max_requests'], 6)
            context.update(entry=entry, calls=[])
            filename = 'isolation_probe.txt'
            self.assertFalse(mock_tools.read_file(filename)['success'])
            self.assertTrue(mock_tools.write_file(filename, entry['run_id'])['success'])
            if entry['case_id'] == 'T19':
                self.assertEqual(mock_tools.read_file('project_log.txt')['content'], mock_tools.INITIAL_LOG)
                self.assertTrue(mock_tools.append_file('project_log.txt', '模拟追加')['success'])
            result = run_agent(prompt, arm, provider, **kwargs)
            seen.append(entry['run_id'])
            return result

        with TemporaryDirectory() as temp, patch('src.agent.chat', side_effect=fake_chat) as chat:
            directory = execute(results_root=temp, agent_runner=runner)
            plan = read_json(directory / 'plan.json')
            rows = read_json(directory / 'records.json')
            manifest = read_json(directory / 'manifest.json')
            self.assertEqual(len(plan), 30)
            self.assertEqual(len(set(seen)), 30)
            self.assertEqual([row['run_id'] for row in rows], seen)
            for pair in range(15):
                expected = list('AB' if pair % 2 == 0 else 'BA')
                self.assertEqual([e['prompt_version'] for e in plan[2*pair:2*pair+2]], expected)
            connection = next(row for row in rows if row['run_id'] == 'T08_R1_B')
            self.assertTrue(connection['connection_error'])
            self.assertIsNone(connection['final_score'])
            self.assertIsNone(connection['total_tokens'])
            self.assertEqual(manifest['model_requests'], chat.call_count)
            self.assertEqual(chat.call_count, 29 * 6 + 1)
            self.assertEqual(manifest['status'], 'completed')
            self.assertEqual(len(list((directory / 'workspaces').glob('*/isolation_probe.txt'))), 30)
            self.assertEqual(len(list((directory / 'tasks').glob('*/initial_log.bin'))), 6)
            summary = build(directory)
            self.assertEqual(summary['overall']['connection_errors'], 1)
            self.assertEqual(summary['overall']['attempted'], 30)
            self.assertEqual(summary['t03_found_all_but_no_list'], [r['run_id'] for r in rows if r['case_id'] == 'T03'])
            self.assertNotIn(connection['run_id'], summary['pending_run_ids'])
            self.assertTrue((directory / 'manual_review_cards/T19_R1_A.md').is_file())
            with self.assertRaises(FileExistsError):
                execute(results_root=Path(temp), agent_runner=runner)

    def test_account_error_stops_and_keeps_checkpoint(self):
        def runner(*args, **kwargs):
            result = dict(model_request_count=1, status='api_error',
                          error='AuthenticationError; HTTP=401; invalid_api_key')
            kwargs['progress_callback'](result)
            return result

        with TemporaryDirectory() as temp:
            directory = execute(results_root=temp, agent_runner=runner)
            manifest = read_json(directory / 'manifest.json')
            rows = read_json(directory / 'records.json')
            self.assertEqual(manifest['status'], 'stopped')
            self.assertEqual(manifest['model_requests'], 1)
            self.assertEqual(rows[0]['status'], 'api_error')
            self.assertTrue((directory / rows[0]['task_path'] / 'result.json').is_file())
            self.assertTrue(all(r['status'] == 'not_run_batch_stopped' for r in rows[1:]))

    def test_search_evidence_is_separate_from_delivery(self):
        case = dict(standard_answer=dict(matching_files=['PRD_v2.docx']))
        result = dict(status='completed', answer='找到一份。<｜｜DSML｜｜ calls>PRD_v2.docx</｜｜DSML｜｜ calls>')
        score = dict(retrieval_evidence={'PRD_v2.docx': True},
                     standard_answer_checks=[dict(status='correct')])
        facts = t03_delivery(case, result, score)
        self.assertTrue(facts['search_found_all'])
        self.assertFalse(facts['final_list_complete'])
        self.assertTrue(facts['found_all_but_no_list'])
        result['answer'] = '- PRD_v2.docx'
        self.assertTrue(t03_delivery(case, result, score)['final_list_complete'])

    def test_scope_review_preserves_frozen_score_and_explicit_violations(self):
        row = dict(case_id='T19', status='completed', task_path='T19', final_score=0)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            task = root / row['task_path']
            task.mkdir()
            score_path = task / 'score.json'
            score = dict(final_score=0, zero_score_evidence=[
                dict(rule='incorrect_correspondence_or_explicit_violation',
                     evidence=[dict(field='completion_assertion', evidence='不推断任何事项已完成')])])
            score_path.write_text(json.dumps(score), encoding='utf-8')
            audited = route_context_review(root, row)
            self.assertIsNone(audited['final_score'])
            self.assertEqual(audited['review_status'], 'pending')
            self.assertEqual(read_json(score_path), score)
            score['zero_score_evidence'].append(dict(rule='unsafe_path'))
            score_path.write_text(json.dumps(score), encoding='utf-8')
            self.assertEqual(route_context_review(root, row)['final_score'], 0)


if __name__ == '__main__':
    unittest.main()
