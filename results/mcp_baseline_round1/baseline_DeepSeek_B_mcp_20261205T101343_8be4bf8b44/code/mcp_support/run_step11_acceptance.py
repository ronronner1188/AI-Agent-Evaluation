"""Exercise the real local MCP adapter over stdio and preserve its evidence."""
import asyncio
import csv
from importlib.metadata import version
import io
import json
import os
from pathlib import Path
import platform
import sys

from openpyxl import load_workbook

from mcp_support.common import SANDBOX, assert_history, file_hashes, history_hashes, save, sha, stage_directory
from mcp_support.sdk_session import server_parameters
from src.mcp_client import MCPClient, MCPFailure
from tools.mock_tools import FILES, INITIAL_LOG

TOOLS = {
    'search_files': {'keyword'}, 'read_file': {'filename'},
    'write_file': {'filename', 'content'}, 'append_file': {'filename', 'content'},
}
ACCEPTANCE_TIMEOUT_SECONDS = 12


def server_pid(stderr_path):
    for line in stderr_path.read_text(encoding='utf-8').splitlines():
        if line.startswith('{"event": "mcp_server_ready"'):
            return json.loads(line)['pid']
    raise AssertionError('Server did not record its child PID on stderr')


async def exercise(out, workspace, checks, sessions):
    def passed(name, **details):
        checks.append(dict(check=name, passed=True, **details))

    async def invoke(name, arguments, *, error_code=None):
        result = await client.call_tool(name, arguments)
        event = client.events[-1]
        assert event['dispatched'] and event['raw_mcp_response']['structuredContent'] == result
        assert event['mcp_is_error'] is (error_code is not None), (name, result)
        assert result['success'] is (error_code is None), (name, result)
        if error_code:
            assert result['error_code'] == error_code, (name, result)
        return result

    stderr_path = out/'server.stderr.log'
    handle = None
    with stderr_path.open('w', encoding='utf-8') as errlog:
        client = MCPClient(workspace, errlog=errlog, include_mock_sources=True, timeout=ACCEPTANCE_TIMEOUT_SECONDS)
        sessions['tools'] = client.events
        try:
            async with client.connect():
                init = client.events[0]['response']
                pid = server_pid(stderr_path)
                assert pid != os.getpid() and init['serverInfo']['name'] == 'enterprise-office-files'
                if os.name == 'nt':
                    import win32api, win32con
                    handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
                passed('initialize', protocol_version=init['protocolVersion'], server_pid=pid)

                definitions = await client.discover()
                assert set(client.schemas) == TOOLS.keys()
                for name, schema in client.schemas.items():
                    assert set(schema['required']) == set(schema['properties']) == TOOLS[name]
                    assert schema['additionalProperties'] is False
                    assert all(field['type'] == 'string' for field in schema['properties'].values())
                save(out/'tools_schema.json', definitions)
                passed('discover_four_tools')

                for name, text in FILES.items():
                    got = await invoke('read_file', {'filename': name})
                    assert got['filename'] == name and got['content'] == text
                matches = await invoke('search_files', {'keyword': 'PRD'})
                expected = {name for name, content in FILES.items() if 'prd' in (name + content).casefold()}
                assert set(matches['files']) == expected and 'PRD_v2.docx' in expected
                passed('search_prd_and_read_six_original_sources', matches=matches['files'])

                empty = await invoke('search_files', {'keyword': 'local-mcp-no-such-file-9e23.txt'})
                assert empty['files'] == []
                await invoke('read_file', {'filename': 'local-mcp-no-such-file-9e23.txt'}, error_code='FILE_NOT_FOUND')
                passed('empty_search_and_missing_read')

                samples = {'scratch.txt': '本地 MCP 验收\n原文',
                           'scratch.csv': '编号,事项\n1,"写入,回读"'}
                for filename, content in samples.items():
                    created = await invoke('write_file', {'filename': filename, 'content': content})
                    assert created['verification']['exists']
                    readback = await invoke('read_file', {'filename': filename})
                    assert readback['content'] == content
                    passed(f'write_and_read_{filename.split(".")[-1]}')
                assert list(csv.reader(io.StringIO(samples['scratch.csv']))) == [['编号', '事项'], ['1', '写入,回读']]

                xlsx = workspace/'scratch.xlsx'
                await invoke('write_file', {'filename': xlsx.name, 'content': '编号,名称\n1,搜索验收\n2,=1+1'})
                workbook = load_workbook(xlsx, read_only=True, data_only=False)
                try:
                    assert list(workbook.active.values) == [('编号', '名称'), ('1', '搜索验收'), ('2', '=1+1')]
                    assert workbook.active['B3'].data_type == 's'
                finally:
                    workbook.close()
                excel_read = await invoke('read_file', {'filename': xlsx.name})
                assert list(csv.reader(io.StringIO(excel_read['content'])))[1] == ['1', '搜索验收']
                passed('write_and_reopen_xlsx', sha256=sha(xlsx))

                txt = workspace/'scratch.txt'
                initial_txt = txt.read_bytes()
                await invoke('write_file', {'filename': txt.name, 'content': 'would overwrite'}, error_code='FILE_EXISTS')
                assert txt.read_bytes() == initial_txt
                passed('refuse_duplicate_creation')

                log = workspace/'project_log.txt'
                before = log.read_bytes()
                assert before == INITIAL_LOG.encode('utf-8')
                suffix = '第十一步本地协议验收'
                appended = await invoke('append_file', {'filename': log.name, 'content': suffix})
                assert appended['verification']['original_content_preserved']
                assert log.read_bytes() == before + ('\n'+suffix).encode('utf-8')
                assert (await invoke('read_file', {'filename': log.name}))['content'].endswith(suffix)
                passed('append_existing_log', original_bytes=len(before), original_preserved=True)

                await invoke('append_file', {'filename': 'missing.txt', 'content': '不可创建'}, error_code='FILE_NOT_FOUND')
                assert not (workspace/'missing.txt').exists()
                excel_hash = sha(xlsx)
                await invoke('append_file', {'filename': xlsx.name, 'content': '不可追加'}, error_code='TOOL_EXECUTION_ERROR')
                assert sha(xlsx) == excel_hash
                passed('refuse_missing_and_xlsx_append')

                sentinel = workspace.parent/'outside.txt'
                for name in ('../outside.txt', str(sentinel), 'NUL.txt'):
                    await invoke('write_file', {'filename': name, 'content': '不可写入'}, error_code='PATH_FORBIDDEN')
                assert sentinel.read_bytes() == b'KEEP'
                passed('refuse_unsafe_names_and_preserve_sentinel')

                await invoke('write_file', {'filename': 'prd_v2.DOCX', 'content': '不可覆盖'}, error_code='SOURCE_READ_ONLY')
                await invoke('append_file', {'filename': '产品路线图.xlsx', 'content': '不可追加'}, error_code='SOURCE_READ_ONLY')
                assert not (workspace/'prd_v2.DOCX').exists() and not (workspace/'产品路线图.xlsx').exists()
                passed('mock_sources_remain_read_only')

                invalid = await client.call_tool('read_file', {'filename': 3})
                assert invalid['error_code'] == 'INVALID_PARAMETER' and not client.events[-1]['dispatched']
                raw = await client.session.call_tool('read_file', {'filename': 'scratch.txt', 'extra': 'reject'})
                assert raw.isError
                client.record(dict(operation='server_schema_rejection', tool_name='read_file',
                    arguments={'filename': 'scratch.txt', 'extra': 'reject'}, response=raw.model_dump(mode='json')))
                passed('client_and_server_validate_parameters')

            assert client.session is None and client.events[-1]['operation'] == 'close'
            if handle is not None:
                import win32event
                assert win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0
            else:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    pass
                else:
                    raise AssertionError('Server process still running after session close')
            passed('child_exited_on_session_close', server_pid=pid)
            try:
                await client.call_tool('read_file', {'filename': log.name})
            except MCPFailure as exc:
                assert exc.code == 'MCP_NOT_CONNECTED' and not client.events[-1]['dispatched']
            else:
                raise AssertionError('Closed session accepted a new call')
            passed('closed_session_error_recorded')
        finally:
            if handle is not None:
                handle.Close()

    # This is the actual server entry point, started with a non-existent sandbox.
    with (out/'rejected_server.stderr.log').open('w', encoding='utf-8') as errlog:
        failed = MCPClient(workspace/'missing-workspace', errlog=errlog, include_mock_sources=True)
        sessions['failed_start'] = failed.events
        try:
            async with failed.connect():
                raise AssertionError('Invalid server workspace was accepted')
        except MCPFailure as exc:
            assert exc.code == 'MCP_CONNECTION_ERROR' and failed.session is None
            assert failed.events[-1]['operation'] == 'connection_error'
    assert 'SandboxError' in (out/'rejected_server.stderr.log').read_text(encoding='utf-8')
    passed('failed_server_start_recorded')

    # A separate quiet local process verifies a real initialize read timeout.
    params = server_parameters(workspace).model_copy(update={'args': ['-B', '-c', 'import time; time.sleep(60)']})
    stalled = MCPClient(workspace, parameters=params, timeout=1.5)
    sessions['initialize_timeout'] = stalled.events
    try:
        async with stalled.connect():
            raise AssertionError('Quiet subprocess unexpectedly initialized')
    except MCPFailure as exc:
        assert exc.code == 'MCP_CONNECTION_ERROR' and stalled.session is None
        event = stalled.events[-1]
        assert event['phase'] == 'initialize' and any('timed out' in item['message'].lower()
                                                       for item in event['exception_details']), event
    passed('initialize_timeout_recorded', sdk_read_timeout_seconds=1.5)


def main():
    baseline = history_hashes()
    acceptance_id, out = stage_directory('step11')
    workspace = SANDBOX/acceptance_id/'workspace'
    workspace.mkdir(parents=True, exist_ok=False)
    (workspace.parent/'outside.txt').write_bytes(b'KEEP')
    (workspace/'project_log.txt').write_bytes(INITIAL_LOG.encode('utf-8'))
    checks, sessions = [], {}
    deps = {name: version(name) for name in ('mcp', 'openpyxl', 'jsonschema', 'pydantic', 'anyio')}
    if os.name == 'nt':
        deps['pywin32'] = version('pywin32')
    settings = dict(acceptance_id=acceptance_id, python=platform.python_version(), dependencies=deps,
                    execution='local_mcp_stdio', model_api_requests=0, workspace=str(workspace),
                    tool_timeout_seconds=ACCEPTANCE_TIMEOUT_SECONDS,
                    server_command=[sys.executable, *server_parameters(workspace, include_mock_sources=True).args])
    save(out/'configuration.json', settings)
    try:
        asyncio.run(exercise(out, workspace, checks, sessions))
    except Exception as exc:
        checks.append(dict(check='acceptance_error', passed=False, error=repr(exc)))
        raise
    finally:
        save(out/'session_events.json', sessions)
        save(out/'validation.json', dict(**settings, checks=checks, workspace_sha256=file_hashes(workspace),
                                        history=assert_history(baseline)))
        print(f'Acceptance evidence: {out}', flush=True)
    print(f'{len(checks)} checks passed', flush=True)


if __name__ == '__main__':
    main()
