"""Save reproducible offline checks and stage reports; never calls model APIs."""
import argparse, html, io, json, tempfile, unittest
from mcp_support.common import *

def run(stage):
    experiment_id, out = stage_directory(stage)
    baseline = json.loads((EXPERIMENTS / 'mcp_history_baseline.json').read_text(encoding='utf-8'))['files']
    save(out / 'history_before.json', baseline)
    assert_history(baseline)
    # Existing regression tests also use project-local temporary workspaces.
    local_temp=SANDBOX/'offline_legacy_tmp';local_temp.mkdir(parents=True,exist_ok=True)
    tempfile.tempdir=str(local_temp)
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_*.py')
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    (out / 'offline_tests.log').write_text(stream.getvalue(), encoding='utf-8')
    from test_mcp_server import MCPServerTests
    save(out / 'tools_schema.json', MCPServerTests.discovered_schema)
    save(out / 'server_protocol_logs.json', MCPServerTests.protocol_traces)
    import sys
    if 'test_mcp_agent' in sys.modules:
        save(out / 'agent_protocol_logs.json', sys.modules['test_mcp_agent'].MCPAgentTests.protocol_traces)
    audit = assert_history(baseline)
    summary = {'experiment_id': experiment_id, 'stage': stage, 'mode': 'offline', 'model_api_requests': 0,
               'tests_run': result.testsRun, 'failures': len(result.failures), 'errors': len(result.errors),
               'skipped': len(result.skipped), 'passed': result.wasSuccessful() and not result.skipped,
               'history': audit}
    save(out / 'validation.json', summary)
    body = ('<h1>MCP '+stage+' 实施报告</h1><p>真实本地stdio MCP协议测试；模型响应测试为脚本模拟，未调用模型API。</p>'
            '<p>工具业务复用原Python实现；MCP关闭内存资料源，只允许沙箱磁盘文件。'
            '验证路径穿越、目录联接、硬链接、覆盖保护和精确追加。符号链接分支另有合成lstat测试，不等于全面安全审计。</p>'
            '<pre>'+html.escape(json.dumps(summary, ensure_ascii=False, indent=2))+'</pre>'
            '<p><a href="offline_tests.log">完整离线日志</a> · <a href="tools_schema.json">真实tools/list Schema</a> · '
            '<a href="server_protocol_logs.json">真实MCP调用日志</a></p><pre>'+html.escape(stream.getvalue())+'</pre>')
    if stage in {'day3','day4'}:
        body += ('<h2>Agent接入边界</h2><p>Client使用标准ClientSession/stdio_client，动态读取Schema并转换为模型Function Calling定义。'
                 '模型请求经Agent转发到MCP，结果以对应tool_call_id回传；支持多工具、跨轮次与轮数上限。'
                 '本阶段DeepSeek/Qwen标签仅验证适配路由，不能证明真实模型完成任务；真实能力留给独立16任务实验。</p>'
                 '<p>异常覆盖：真实子进程启动失败；模拟tools/list与传输中断；空/冲突结果；错误JSON、类型、未知工具；'
                 '真实缺失文件和越权拒绝；模拟模型收到工具结果后API失败。<a href="agent_protocol_logs.json">离线Agent调用日志（脚本模型+真实MCP）</a></p>')
    (out / 'report.html').write_text('<!doctype html><meta charset="utf-8"><style>body{max-width:1000px;margin:40px auto;font:16px/1.7 sans-serif}pre{white-space:pre-wrap}</style>'+body, encoding='utf-8')
    save(EXPERIMENTS / ('mcp_'+stage) / 'latest.json', {'directory': str(out), **summary})
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if not summary['passed']: raise SystemExit(1)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--stage', choices=['day2', 'day3', 'day4'], required=True)
    run(parser.parse_args().stage)
