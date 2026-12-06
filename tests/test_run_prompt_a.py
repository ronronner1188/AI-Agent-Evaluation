"""Simulated SDK responses exercise the A-only protocol and batch envelope."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.agent import run_agent
from src.model_client import ModelError
from src.run_baseline import preflight, system_prompt
from src.run_prompt_a import B_DIRECTORY, execute_prompt_a, read_json
from tools import mock_tools


class PromptATests(unittest.TestCase):
    @contextmanager
    def simulated_config(self):
        # Exercise the request envelope independently of later offline score revisions.
        configuration, cases = preflight()
        configuration['prompt_version'] = 'A'
        with patch('src.run_prompt_a.check_comparability', return_value=(configuration, cases)):
            yield cases

    def test_twenty_fresh_a_contexts_use_the_same_protocol_and_budget(self):
        initial_messages = []
        choices = []
        answer = {'message': {'role': 'assistant', 'content': 'Offline fixture'}, 'finish_reason': 'stop',
                  'model_name': 'offline', 'latency': 0,
                  'usage': {'prompt_tokens': 5, 'completion_tokens': 1, 'total_tokens': 6}}
        tool_call = {'id': 'fixture', 'function': {'name': 'search_files', 'arguments': '{"keyword":"fixture"}'}}

        def chat(messages, *, tools, provider_name, tool_choice):
            self.assertEqual(provider_name, 'deepseek')
            self.assertEqual(tools, read_json(B_DIRECTORY / 'tools.json'))
            self.assertEqual(messages[0]['content'], system_prompt('A'))
            choices.append(tool_choice)
            if len(messages) == 2:
                case = cases[len(initial_messages)]
                self.assertEqual(messages[1], {'role': 'user', 'content': case['prompt']})
                initial_messages.append(messages[1]['content'])
                log = mock_tools.read_file('project_log.txt')
                self.assertEqual(log['success'], case['id'] == 'T19')
                self.assertEqual(mock_tools.search_files('fixture')['files'], [])
                mock_tools.write_file('fixture.txt', 'fixture')
            if tool_choice == 'none':
                return answer
            return dict(answer, message={'role': 'assistant', 'tool_calls': [tool_call]}, finish_reason='tool_calls')

        with (tempfile.TemporaryDirectory() as root, self.simulated_config() as cases,
              patch('src.agent.chat', side_effect=chat), patch('src.agent.check_provider') as probe):
            run = execute_prompt_a(results_root=root, agent_runner=run_agent, simulation=True)
            probe.assert_not_called()
            self.assertEqual(choices, (['auto'] * 5 + ['none']) * 20)
            self.assertEqual(len(initial_messages), 20)
            self.assertEqual(read_json(run / 'manifest.json')['model_requests'], 120)
            self.assertEqual(len(list((run / 'tasks').glob('*/result.json'))), 20)
            self.assertEqual((run / 'tasks/T19/initial_log.bin').read_bytes(),
                             (B_DIRECTORY / 'tasks/T19/initial_log.bin').read_bytes())
            self.assertTrue((Path(root) / 'step7_deepseek_A_once.lock').is_file())
            with self.assertRaises(FileExistsError):
                execute_prompt_a(results_root=root, agent_runner=run_agent, simulation=True)

    def test_account_failure_checkpoints_and_stops_a(self):
        def chat(*args, **kwargs):
            raise ModelError('deepseek', 'api_error', 'HTTP=402 fixture')

        with tempfile.TemporaryDirectory() as root, self.simulated_config(), patch('src.agent.chat', side_effect=chat) as send:
            run = execute_prompt_a(results_root=root, agent_runner=run_agent, simulation=True)
            send.assert_called_once()
            self.assertEqual(read_json(run / 'tasks/T01/result.json')['status'], 'api_error')
            self.assertEqual(read_json(run / 'manifest.json')['status'], 'stopped')
            self.assertTrue(all(r['status'] == 'not_run_batch_stopped' for r in read_json(run / 'records.json')[1:]))
