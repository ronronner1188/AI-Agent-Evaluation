"""Offline batch-envelope and scoring gate tests. All outputs are temporary."""
import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.baseline_gate import t13_gate
from src.run_baseline import execute_baseline,preflight
from tools import mock_tools


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        cfg=dict(key_status='已配置',provider='deepseek',model='deepseek-flash',base_url='https://api.deepseek.com',
                 max_requests=6,max_tokens=2000,sdk_max_retries=0,billable_preflight=False)
        p=patch('src.run_baseline.local_check',return_value=cfg);p.start();self.addCleanup(p.stop)
        p=patch('src.model_client.OpenAI',side_effect=AssertionError('API forbidden in tests'));p.start();self.addCleanup(p.stop)

    def fake(self,*args,**kw):
        cid=kw['case_id']
        self.assertEqual(args[1:3],('B','deepseek'))
        self.assertLessEqual(kw['max_requests'],6)
        self.assertEqual(kw['capability']['status'],'ready')
        if cid=='T19':
            self.assertEqual(mock_tools.read_file('project_log.txt')['content'],mock_tools.INITIAL_LOG)
        else:
            self.assertFalse(mock_tools.read_file('project_log.txt')['success'])
        self.assertNotIn('canary.txt',mock_tools.search_files('canary')['files'])
        mock_tools.write_file('canary.txt','canary')
        return dict(status='completed',answer='offline controlled fixture',model_request_count=1,
                    tool_logs=[],response_logs=[],request_logs=[],actual_model_name='offline-fixture',
                    usage_complete=False,latency=.01,prompt_tokens=None,completion_tokens=None,total_tokens=None)

    def test_t13_gate_covers_both_units_old_context_missing_wrong_and_ambiguous(self):
        checks=t13_gate()
        self.assertEqual(len(checks),10)
        self.assertTrue(all(c['passed'] for c in checks))
        self.assertEqual(checks[-1]['review_status'],'pending')

    def test_preflight_does_not_request_api_and_freezes_current_case_set(self):
        cfg,cases=preflight()
        self.assertEqual([c['id'] for c in cases],[f'T{i:02}' for i in range(1,21)])
        self.assertEqual(cfg['max_total_requests'],120)
        self.assertIn('src/structured_evaluation.py',cfg['source_sha256'])

    def test_twenty_once_isolated_logs_and_lock(self):
        calls=[]
        def runner(*a,**k):
            calls.append(k['case_id']);return self.fake(*a,**k)
        directory=execute_baseline(results_root=self.root,agent_runner=runner,simulation=True)
        self.assertEqual(calls,[f'T{i:02}' for i in range(1,21)])
        self.assertEqual(len(list((directory/'tasks').glob('*/result.json'))),20)
        self.assertEqual(len(list((directory/'tasks').glob('*/score.json'))),20)
        manifest=json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['model_requests'],20)
        self.assertEqual(manifest['execution_mode'],'offline_simulation')
        for name,expected in manifest['source_sha256'].items():
            self.assertEqual(hashlib.sha256((directory/'code'/name).read_bytes()).hexdigest(),expected)
        with self.assertRaises(FileExistsError):
            execute_baseline(results_root=self.root,agent_runner=runner,simulation=True)

    def test_task_api_error_continues_without_repeating_task(self):
        visited=[]
        def runner(*a,**k):
            visited.append(k['case_id']);r=self.fake(*a,**k)
            if k['case_id']=='T02':r.update(status='api_error',error='HTTP=500 simulated')
            return r
        directory=execute_baseline(results_root=self.root,agent_runner=runner,simulation=True)
        self.assertEqual(len(visited),20);self.assertEqual(visited.count('T02'),1)
        self.assertTrue((directory/'tasks/T02/result.json').is_file())

    def test_account_failure_stops_remainder_and_saves_checkpoint(self):
        visited=[]
        def runner(*a,**k):
            visited.append(k['case_id']);r=self.fake(*a,**k)
            if k['case_id']=='T02':r.update(status='api_error',error='HTTP=401 invalid_api_key simulated')
            return r
        directory=execute_baseline(results_root=self.root,agent_runner=runner,simulation=True)
        self.assertEqual(visited,['T01','T02'])
        records=json.loads((directory/'records.json').read_text(encoding='utf-8'))
        self.assertEqual(len(records),20)
        self.assertTrue(all(r['status']=='not_run_batch_stopped' for r in records[2:]))
        self.assertEqual(json.loads((directory/'manifest.json').read_text(encoding='utf-8'))['status'],'stopped')

    def test_gate_failure_blocks_before_lock_or_model(self):
        with patch('src.run_baseline.t13_gate',side_effect=ValueError('simulated failed gate')):
            with self.assertRaises(ValueError):
                execute_baseline(results_root=self.root,agent_runner=self.fake,simulation=True)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_twenty_six_call_tasks_exhaust_exactly_120_without_extra_task(self):
        calls=[]
        def runner(*a,**k):
            calls.append(k['case_id']);r=self.fake(*a,**k);r['model_request_count']=6;return r
        directory=execute_baseline(results_root=self.root,agent_runner=runner,simulation=True)
        self.assertEqual(len(calls),20)
        self.assertEqual(json.loads((directory/'manifest.json').read_text(encoding='utf-8'))['model_requests'],120)


if __name__=='__main__':
    unittest.main()
