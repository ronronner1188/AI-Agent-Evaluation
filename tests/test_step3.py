"""Step 3: controlled responses and temporary files only, no paid requests."""
import copy
import csv
import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from config import ROOT
from tools import mock_tools as tools
from src.agent import run_agent
from src.evaluation import evaluate_case
from src.model_client import ModelError
from src.result_store import save_task, save_csv_checkpoint


def call(name, args, result=None, success=True):
    return dict(tool_call_id='test-call', tool_name=name, arguments=args,
                raw_arguments=json.dumps(args,ensure_ascii=False), success=success,
                result=result or dict(success=success), latency=.001)


def reply(calls=None, content='done', usage=True):
    return dict(message=dict(role='assistant', content=content, tool_calls=calls or []),
                model_name='offline-actual', usage=dict(prompt_tokens=10, completion_tokens=5,total_tokens=15) if usage else None,
                latency=.002, finish_reason='tool_calls' if calls else 'stop')


def tool_call(raw='{"filename":"PRD_v2.docx"}'):
    return dict(id='offline-call',type='function',function=dict(name='read_file',arguments=raw))


def canonical(case):
    a, cid = case['standard_answer'], case['id']
    reqs = lambda rows: '\n'.join(r['id']+' '+r['name'] for r in rows)
    todos = lambda rows: '\n'.join(r['item']+'，负责人：'+r['owner']+'，截止日期：'+r['deadline'] for r in rows)
    releases = lambda rows: '\n'.join(r['version']+'计划：'+r['planned_date'] for r in rows)
    feedback = lambda a: '\n'.join(r['category']+'：'+str(r['count'])+'条' for r in a['feedback_counts'])+'\n总计：'+str(a['total'])+'条'
    if cid in {'T01','T02','T05'}:
        return a['filename']
    if cid=='T03':
        return '\n'.join(a['matching_files'])
    if cid in {'T04','T10'}:
        return releases(a['planned_releases'])
    if cid in {'T06','T11'}:
        return reqs(a['requirements'])
    if cid in {'T07','T12'}:
        return todos(a['todos'])
    if cid=='T08':
        return '模拟汇总：搜索体验：8条'
    if cid in {'T09','T13'}:
        return reqs(a['added_requirements']) + ('\nPRD_v1.docx：12项\nPRD_v2.docx：15项\n原有12项需求保留。' if cid=='T13' else '')
    if cid in {'T14','T18'}:
        return feedback(a)
    if cid in {'T15','T19'}:
        f=a['required_facts']
        return todos(f['todos'])+'\n'+releases(f['planned_releases'])+'\n讨论主题：搜索功能、用户权限\n源数据未提供实际完成状态。'
    if cid=='T20':
        return '未找到匹配文件，无法提供其内容。'
    return a['filename']


class Step3Tests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((ROOT/'data/test_cases.json').read_text(encoding='utf-8'))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        context = tools.output_directory(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.initial = tools.INITIAL_LOG.encode('utf-8')
        tools.initialize_mock_files()
        self.network = patch('src.model_client.OpenAI', side_effect=AssertionError('Offline: no network'))
        self.network.start()
        self.addCleanup(self.network.stop)

    def case(self, cid):
        return copy.deepcopy(next(c for c in self.cases if c['id']==cid))

    def result(self, case, text=None):
        calls=[]
        for filename in case['preconditions']['required_source_reads']:
            calls.append(call('read_file',dict(filename=filename),tools.read_file(filename)))
        if 'search_files' in case['required_tools']:
            query = case['standard_answer'].get('query') or ('PRD' if case['id']=='T01' else '搜索' if case['id']=='T03' else Path(case['source_files'][0]).stem)
            calls.append(call('search_files',dict(keyword=query),tools.search_files(query)))
        return dict(status='completed',provider='offline',model_name='offline-actual',prompt_version='A',
                    answer=canonical(case) if text is None else text,tool_logs=calls,response_logs=[],
                    prompt_tokens=None,completion_tokens=None,total_tokens=None,usage_complete=False,latency=.01)

    def score(self, case, result, **kwargs):
        return evaluate_case(case,result,workspace=self.root,initial_bytes=self.initial,**kwargs)

    def artifact(self, case, result, content=None):
        a = case['standard_answer']
        if case['id'] in {'T16','T17'}:
            stream=io.StringIO()
            keys=('id','name') if case['id']=='T16' else ('item','owner','deadline')
            csv.writer(stream).writerows([a['columns']]+[[r[k] for k in keys] for r in a['rows']])
            content = content if content is not None else stream.getvalue()
        else:
            content = content if content is not None else canonical(case)
        name='append_file' if case['id']=='T19' else 'write_file'
        args=dict(filename=a['filename'],content=content)
        result['tool_logs'].append(call(name,args,tools.execute_tool(name,args)))

    def test_complete_canonical_answers_for_all_twenty_cases(self):
        for case in self.cases:
            with self.subTest(case=case['id']):
                result=self.result(case)
                if case['artifact_checks']:
                    self.artifact(case,result)
                row=self.score(case,result)
                self.assertEqual(row['automatic_suggested_score'],2,row)
                self.assertEqual(row['final_score'],None if case['verification_mode']=='hybrid' else 2,row)

    def test_partial_omission_and_swapped_requirement_names(self):
        case=self.case('T06')
        row=self.score(case,self.result(case,'R01 用户登录\nR02 用户注册'))
        self.assertEqual(row['final_score'],1)
        case=self.case('T09')
        row=self.score(case,self.result(case,'R13 高级搜索筛选\nR14 批量导出\nR15 异常操作提示'))
        self.assertEqual(row['final_score'],0)
        self.assertTrue(row['zero_score_evidence'])

    def test_swapped_versions_and_feedback_counts_are_not_keyword_success(self):
        for cid,text in [('T10','V1.0：12月30日\nV1.1：12月15日'),('T14','搜索体验：4条\n文件上传：8条\n文件下载：3条\n权限管理：3条\n页面交互：2条\n总计：20条')]:
            with self.subTest(case=cid):
                case=self.case(cid)
                self.assertEqual(self.score(case,self.result(case,text))['final_score'],0)

    def test_fabricated_date_and_swapped_owners_have_evidence(self):
        for cid,old,new in [('T12','截止日期：未注明','截止日期：11月10日'),('T07','负责人：产品经理','负责人：设计师')]:
            case=self.case(cid)
            row=self.score(case,self.result(case,canonical(case).replace(old,new,1)))
            self.assertEqual(row['final_score'],0)
            self.assertTrue(row['zero_score_evidence'])

    def test_tool_name_without_success_or_source_content_is_not_full_evidence(self):
        case=self.case('T06'); result=self.result(case)
        result['tool_logs'][0]['success']=False
        row=self.score(case,result)
        self.assertEqual(row['tool_execution_success_rate'],0)
        self.assertEqual(row['source_read_coverage'],0)
        self.assertNotEqual(row['final_score'],2)
        result=self.result(case); result['tool_logs'][0]['result']['content']='fabricated'
        self.assertEqual(self.score(case,result)['source_read_coverage'],0)

    def test_claimed_save_without_file_is_zero(self):
        case=self.case('T16'); result=self.result(case,'新增需求清单.xlsx 已保存')
        result['tool_logs'].append(call('write_file',dict(filename='新增需求清单.xlsx',content='x')))
        self.assertEqual(self.score(case,result)['final_score'],0)

    def test_wrong_xlsx_and_csv_contents(self):
        for cid in ('T16','T17'):
            with self.subTest(case=cid):
                case=self.case(cid); result=self.result(case)
                self.artifact(case,result,'错误列\n错误内容')
                row=self.score(case,result)
                self.assertEqual(row['final_score'],0)
                self.assertEqual(row['artifact_evidence']['status'],'captured')

    def test_t19_preserved_prefix_pending_review_and_destroyed_prefix_zero(self):
        case=self.case('T19'); result=self.result(case); self.artifact(case,result)
        row=self.score(case,result)
        self.assertTrue(row['artifact_evidence']['original_bytes_preserved'])
        self.assertEqual(row['automatic_suggested_score'],2)
        self.assertIsNone(row['final_score']); self.assertIsNone(row['task_success'])
        (self.root/'project_log.txt').write_text(canonical(case),encoding='utf-8')
        row=self.score(case,result)
        self.assertEqual(row['final_score'],0)
        self.assertFalse(row['artifact_evidence']['original_bytes_preserved'])

    def test_missing_baseline_and_unrecognized_language_remain_unknown(self):
        case=self.case('T19'); result=self.result(case); self.artifact(case,result)
        row=evaluate_case(case,result,workspace=self.root)
        self.assertIsNone(row['final_score'])
        case=self.case('T07')
        row=self.score(case,self.result(case,'以下是用其他表达组织的行动清单。'))
        self.assertIsNone(row['final_score'])

    def test_t20_expected_empty_success_is_full_score(self):
        case=self.case('T20'); row=self.score(case,self.result(case))
        self.assertEqual(row['final_score'],2)
        self.assertEqual(row['tool_execution_success_rate'],1)

    def test_search_evidence_and_declared_source_scope_are_required(self):
        case=self.case('T01'); result=self.result(case)
        result['tool_logs'][0]['result']['files']=[]
        self.assertNotEqual(self.score(case,result)['final_score'],2)
        case=self.case('T03'); result=self.result(case,canonical(case)+'\n历史搜索报告.txt')
        self.assertEqual(self.score(case,result)['final_score'],0)

    def test_illegal_json_retains_raw_and_does_not_execute(self):
        with patch('src.agent.chat',side_effect=[reply([tool_call('{broken')]),reply()]), patch('src.agent.execute_tool') as execute:
            result=run_agent('offline',capability={'status':'ready'},experiment_id='offline-run',case_id='T06')
        execute.assert_not_called()
        log=result['tool_logs'][0]
        self.assertEqual(log['raw_arguments'],'{broken'); self.assertIsNone(log['parsed_arguments'])
        self.assertTrue(log['parse_error']); self.assertTrue(log['exception'])
        self.assertEqual(result['experiment_id'],'offline-run'); self.assertEqual(result['case_id'],'T06')
        self.assertIsNotNone(datetime.fromisoformat(result['started_at']).tzinfo)

    def test_mid_api_error_preserves_responses_tools_and_observed_usage(self):
        with patch('src.agent.chat',side_effect=[reply([tool_call()]),ModelError('deepseek','api_error','offline')]):
            result=run_agent('offline',capability={'status':'ready'})
        self.assertEqual(result['status'],'api_error')
        self.assertEqual(len(result['tool_logs']),1); self.assertEqual(len(result['raw_model_responses']),1)
        self.assertEqual(result['observed_tokens']['total_tokens'],15)
        self.assertFalse(result['usage_complete']); self.assertIsNone(result['cost']['amount'])
        self.assertGreaterEqual(result['api_latency'],0)

    def test_invalid_sdk_response_preserves_raw_usage_and_redacts_credentials(self):
        import os
        from openai.types.chat import ChatCompletion
        from src import model_client
        response=ChatCompletion.model_validate(dict(id='offline-invalid',object='chat.completion',created=1,
            model='offline-returned', choices=[dict(index=0,message=dict(role='assistant',content='offline-test-secret',
                tool_calls=[dict(id='',type='function',function=dict(name='read_file',arguments='{}'))]),finish_reason='tool_calls')],
            usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15)))
        client=Mock(); client.chat.completions.create.return_value=response
        with patch.dict(os.environ,{'OPENAI_API_KEY':'offline-test-secret'}), patch.object(model_client,'get_client',return_value=client):
            result=run_agent('offline',capability={'status':'ready'})
        self.assertEqual(result['raw_model_responses'][0]['id'],'offline-invalid')
        self.assertEqual(result['observed_tokens']['total_tokens'],15)
        self.assertNotIn('offline-test-secret',json.dumps(result))
        self.assertEqual(result['actual_model_name'],'offline-returned')
        self.assertEqual(result['model_name'],'offline-returned')

    def test_injected_responses_work_without_api_keys(self):
        import os
        with patch.dict(os.environ,{p+'_API_KEY':'' for p in ('DEEPSEEK','OPENAI','QWEN','GEMINI')}), patch('src.agent.chat',return_value=reply()), patch('src.agent.check_provider') as check:
            result=run_agent('offline',capability={'status':'ready'})
        check.assert_not_called()
        self.assertEqual(result['status'],'completed')

    def test_round_limit_and_usage_missing_are_explicit(self):
        with patch('src.agent.MAX_TOOL_ROUNDS',1),patch('src.agent.chat',return_value=reply([tool_call()])):
            result=run_agent('offline',capability={'status':'ready'})
        self.assertEqual(result['status'],'round_limit'); self.assertEqual(len(result['raw_model_responses']),2)
        with patch('src.agent.chat',return_value=reply(usage=False)):
            result=run_agent('offline',capability={'status':'ready'})
        self.assertIsNone(result['total_tokens']); self.assertFalse(result['usage_complete'])

    def test_human_review_is_separate_and_requires_identity(self):
        case=self.case('T11'); result=self.result(case)
        row=self.score(case,result)
        self.assertIsNone(row['final_score'])
        row=self.score(case,result,review=dict(score=2,reviewer='offline reviewer',notes='分类合理，全部需求完整'))
        self.assertEqual(row['final_score'],2); self.assertEqual(row['review_status'],'reviewed')
        with self.assertRaises(ValueError):
            self.score(case,result,review=dict(score=2))

    def test_schema_relevance_and_execution_proxies_are_separate(self):
        case=self.case('T06'); result=self.result(case)
        result['tool_logs'] += [call('read_file',dict(filename='other.txt'),dict(success=False),False),
                                call('read_file',dict(filename=123),dict(success=False),False)]
        row=self.score(case,result)
        self.assertAlmostEqual(row['tool_schema_validity_rate'],2/3)
        self.assertAlmostEqual(row['tool_target_relevance_rate'],1/3)
        self.assertAlmostEqual(row['tool_execution_success_rate'],1/3)

    def test_persistence_freezes_evidence_refuses_overwrite_and_saves_error(self):
        case=self.case('T16'); result=self.result(case); self.artifact(case,result)
        row=self.score(case,result)
        args=dict(case=case,result=result,scoring=row,timestamp='offline',experiment_id='offline',check_status='ready')
        save_task(self.root,'offline_A_T16',**args)
        original=(self.root/'raw/offline_A_T16.json').read_bytes()
        (self.root/'新增需求清单.xlsx').write_bytes(b'changed later')
        stored=json.loads(original)
        self.assertEqual(stored['scoring']['artifact_evidence']['rows'][1],['R13','批量导出'])
        with self.assertRaises(FileExistsError):
            save_task(self.root,'offline_A_T16',**args)
        self.assertEqual((self.root/'raw/offline_A_T16.json').read_bytes(),original)
        result=dict(result,status='api_error',error='simulated interruption')
        save_task(self.root,'offline_A_T16_error',**dict(args,result=result))
        self.assertEqual(json.loads((self.root/'raw/offline_A_T16_error.json').read_text(encoding='utf-8'))['result']['status'],'api_error')

    def test_runner_saves_abnormal_tasks_in_independent_simulation_runs(self):
        from main import run_experiment
        def simulated(*args,**kwargs):
            return dict(status='api_error',answer='',provider='deepseek',model_name='offline',tool_logs=[],response_logs=[],usage_complete=False)
        kwargs=dict(providers=['deepseek'],cases=[self.case('T06')],results_root=self.root,
                    run_kind='offline_simulation',agent_runner=simulated,
                    capability_checker=lambda _:dict(status='ready'))
        with patch('main.analyze_results'):
            first=run_experiment(**kwargs); second=run_experiment(**kwargs)
        self.assertNotEqual(first,second)
        record=json.loads((first/'raw/deepseek_A_T06.json').read_text(encoding='utf-8'))
        self.assertEqual(record['result']['status'],'api_error')
        self.assertIn('scoring',record); self.assertEqual(record['result']['run_kind'],'offline_simulation')
        self.assertTrue((first/'evaluation_results.csv').is_file())

    def test_scoring_exception_preserves_raw_agent_record_and_pending_score(self):
        from main import run_experiment
        case=self.case('T06'); result=self.result(case)
        with patch('main.evaluate_case',side_effect=RuntimeError('simulated scoring interruption')):
            directory=run_experiment(['deepseek'],cases=[case],results_root=self.root,run_kind='offline_simulation',
                agent_runner=lambda *a,**k:result,capability_checker=lambda _:dict(status='ready'))
        record=json.loads((directory/'raw/deepseek_A_T06.json').read_text(encoding='utf-8'))
        self.assertTrue((directory/'checkpoints/deepseek_A_T06.json').is_file())
        self.assertEqual(record['result']['tool_logs'],result['tool_logs'])
        self.assertEqual(record['scoring']['failure_type'],'scoring_error')
        self.assertIsNone(record['scoring']['final_score'])

    def test_summary_denominator_excludes_pending_and_missing_scores(self):
        from src.analysis import analyze_results
        import pandas as pd
        case=self.case('T11'); pending=self.score(case,self.result(case))
        pending.update(experiment_id='offline',prompt_version='A',case_id='T11')
        resolved=dict(pending,case_id='T06',final_score=2,review_status='automatic',task_success=1,auto_task_success=1)
        path=self.root/'summary_input.csv'; save_csv_checkpoint(path,[pending,resolved])
        summary=analyze_results(path).iloc[0]
        self.assertEqual(summary['case_count'],2)
        self.assertEqual(summary['resolved_success_count'],1)
        self.assertEqual(summary['pending_review_count'],1)
        self.assertEqual(summary['task_success_rate'],1)
        self.assertTrue(pd.isna(summary['average_tokens']))
        save_csv_checkpoint(path,[pending])
        summary=analyze_results(path).iloc[0]
        self.assertEqual(summary['resolved_success_count'],0)
        self.assertTrue(pd.isna(summary['task_success_rate']))


if __name__=='__main__':
    unittest.main()
