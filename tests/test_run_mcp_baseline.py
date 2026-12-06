"""Scripted responses through real stdio sessions for the B/MCP batch."""
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp_support.common import SANDBOX
from mcp_support.sdk_session import server_parameters
from src.mcp_client import MCPClient
from src.model_client import ModelError
from src.run_mcp_baseline import CASE_IDS, execute
from src.run_prompt_a import B_DIRECTORY, digest, read_json


def call(name, i, **args):
    return dict(id=f'offline-{i}',type='function',function=dict(name=name,arguments=json.dumps(args,ensure_ascii=False)))


def answer(step, observer, calls=()):
    message=dict(role='assistant',content='离线验证',tool_calls=list(calls))
    observer({'model':'offline-step13','choices':[{'message':message}]})
    return dict(message=message,model_name='offline-step13',finish_reason='tool_calls' if calls else 'stop',
                usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15),latency=.01)


class MCPBaselineTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory(prefix='test_step13_',dir=SANDBOX)
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for name in ('src.model_client.OpenAI','tools.mock_tools.execute_tool'):
            guard=patch(name,side_effect=AssertionError('Parent process must stay offline and use MCP'))
            guard.start()
            self.addCleanup(guard.stop)

    def test_twenty_isolated_sessions_request_ceiling_and_artifacts(self):
        seen=[]
        expected_prompts=[c['prompt'] for c in read_json(B_DIRECTORY/'cases.json')]

        def model(messages, *, tool_choice, response_observer, **kwargs):
            i, turn=divmod(len(seen),6)
            cid=CASE_IDS[i]
            self.assertEqual(messages[1]['content'],expected_prompts[i])
            self.assertEqual(tool_choice,'none' if turn==5 else 'auto')
            if turn==0:
                self.assertEqual([m['role'] for m in messages],['system','user'])
                self.assertNotIn('standard_answer',json.dumps(messages))
            seen.append(cid)
            if turn==5:
                if cid=='T01':
                    raise ModelError('deepseek','api_error','APIConnectionError; HTTP=None; offline fixture')
                return answer(turn,response_observer)
            tasks={'T16':('write_file','新增需求清单.xlsx','需求编号,需求名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示'),
                   'T17':('write_file','会议待办.csv','事项,负责人,截止日期\n梳理搜索需求,产品经理,未注明'),
                   'T18':('write_file','feedback_summary.txt','搜索体验：8\n文件上传：4\n文件下载：3\n权限管理：3\n页面交互：2\n总计：20'),
                   'T19':('append_file','project_log.txt','离线文件前缀验证')}
            if cid in tasks and turn==1:
                tool,filename,content=tasks[cid]
                return answer(turn,response_observer,[call(tool,turn,filename=filename,content=content)])
            if cid=='T19' and turn==0:
                return answer(turn,response_observer,[call('read_file',turn,filename='project_log.txt')])
            return answer(turn,response_observer,[call('search_files',turn,keyword='搜索')])

        directory=execute(offline_root=self.root,model_chat=model)
        rows=read_json(directory/'records.json')
        self.assertEqual(seen,[cid for cid in CASE_IDS for _ in range(6)])
        self.assertEqual([r['case_id'] for r in rows],list(CASE_IDS))
        self.assertEqual(read_json(directory/'manifest.json')['model_requests'],120)
        self.assertEqual(rows[0]['status'],'api_error')
        self.assertEqual(rows[-1]['status'],'completed')
        self.assertTrue(all(r['process']['exit_verified'] and r['process']['server_stopping_event'] for r in rows))
        self.assertEqual(len({r['process']['pid'] for r in rows}),20)
        self.assertEqual(len({r['workspace'] for r in rows}),20)
        self.assertTrue(all(r['mcp_calls']==5 and r['matched_calls']==5 for r in rows))
        self.assertTrue(all(r['direct_tool_execution_count']==0 for r in rows))
        for row in rows[15:19]:
            a=row['artifact_snapshot']
            observed=a['files'][a['expected_filename']]
            self.assertEqual(digest(directory/row['task_path']/observed['snapshot']),observed['sha256'])
            self.assertTrue(a['after_session_exit_verified'])
        self.assertTrue(rows[18]['artifact_snapshot']['initial_bytes_preserved'])
        self.assertEqual((directory/'tasks/T19/initial_log.bin').read_bytes(),
                         (B_DIRECTORY/'tasks/T19/initial_log.bin').read_bytes())
        with self.assertRaises(FileExistsError):
            execute(offline_root=self.root,model_chat=model)

    def test_write_timeout_keeps_post_shutdown_artifact_and_account_stop(self):
        class DelayedWriteClient(MCPClient):
            def __init__(self,workspace,**kwargs):
                if workspace.name=='T01':
                    params=server_parameters(workspace,include_mock_sources=True)
                    script = """import runpy
import time
from mcp_server.tools import FileTools

original = FileTools.execute
def delayed(self, name, args):
    result = original(self, name, args)
    if name == 'write_file':
        time.sleep(1)
    return result

FileTools.execute = delayed
runpy.run_module('mcp_server.server', run_name='__main__')
"""
                    kwargs['parameters']=params.model_copy(update={'args':[
                        '-B','-X','utf8','-c',script,'--root',str(workspace),'--mock-sources']})
                super().__init__(workspace,**kwargs)
                self.delay=workspace.name=='T01'

            async def discover(self):
                definitions=await super().discover()
                if self.delay:
                    self.session._session_read_timeout_seconds=timedelta(seconds=.3)
                return definitions

        requests=[]

        def model(messages, *, response_observer, **kwargs):
            requests.append(messages[1]['content'])
            if len(requests)==2:
                raise ModelError('deepseek','api_error','AuthenticationError; HTTP=401; invalid_api_key')
            return answer(0,response_observer,[call('write_file',0,filename='delayed.txt',content='一次写入')])

        directory=execute(offline_root=self.root,model_chat=model,client_factory=DelayedWriteClient)
        rows=read_json(directory/'records.json')
        first=rows[0]
        self.assertEqual(first['status'],'mcp_error')
        self.assertEqual(first['review_status'],'pending')
        self.assertIsNone(first['final_score'])
        self.assertTrue(first['process']['exit_verified'])
        detail,=first['artifact_snapshot']['uncertain_writes']
        self.assertEqual(detail['state'],'completion_unknown')
        self.assertFalse(detail['auto_retried'])
        self.assertIsNotNone(detail['actual_snapshot'])
        self.assertEqual((directory/'tasks/T01/artifacts/delayed.txt').read_text(encoding='utf-8'),'一次写入')
        self.assertEqual(rows[1]['status'],'api_error')
        self.assertTrue(all(r['status']=='not_run_batch_stopped' for r in rows[2:]))
        self.assertEqual(read_json(directory/'manifest.json')['model_requests'],2)
