"""Real local MCP subprocess tests. No model APIs; all files in project sandbox."""
import asyncio, json, os, tempfile, unittest
from pathlib import Path
from jsonschema import Draft202012Validator
from mcp_support.common import SANDBOX, seed_workspace, fixtures
from mcp_support.sdk_session import standard_session
from mcp_server.tools import FileTools
from mcp_server.security import validate_root, SandboxError
from tools import mock_tools

class MCPServerTests(unittest.TestCase):
    protocol_traces = []
    discovered_schema = []
    def setUp(self):
        SANDBOX.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='offline_server_', dir=SANDBOX)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'workspace'
        seed_workspace(self.root)
        self.backend = FileTools(self.root)

    def test_legacy_sources_unchanged_and_disk_only(self):
        self.assertTrue(mock_tools.read_file('PRD_v2.docx')['success'])
        self.assertFalse(self.backend.execute('read_file', {'filename': 'PRD_v2.docx'})['success'])
        self.assertTrue(self.backend.execute('read_file', {'filename': 'PRD_v2.txt'})['success'])
        self.assertTrue(mock_tools.read_file('PRD_v2.docx')['success'])

    def test_path_traversal_absolute_ads_and_devices_rejected(self):
        for name in ('../outside.txt', '..\\outside.txt', '/etc/passwd', 'D:\\secret.txt',
                     'sub/file.txt', 'file.txt:stream', 'NUL.txt', '..', 'note.txt.', ' note.txt'):
            for tool, extra in [('read_file', {}), ('write_file', {'content': 'x'}), ('append_file', {'content': 'x'})]:
                with self.subTest(name=name, tool=tool):
                    result = self.backend.execute(tool, {'filename': name, **extra})
                    self.assertFalse(result['success']); self.assertEqual(result['error_code'], 'PATH_FORBIDDEN')

    def test_test_root_cannot_point_to_history_or_project(self):
        for path in [SANDBOX, SANDBOX.parents[1], SANDBOX.parents[1] / 'results']:
            with self.assertRaises(SandboxError): validate_root(path)

    def test_existing_file_no_overwrite_and_exact_append(self):
        before = (self.root / 'project_log.txt').read_bytes()
        result = self.backend.execute('write_file', {'filename': 'project_log.txt', 'content': 'overwrite'})
        self.assertEqual(result['error_code'], 'FILE_EXISTS')
        self.assertEqual((self.root / 'project_log.txt').read_bytes(), before)
        result = self.backend.execute('append_file', {'filename': 'project_log.txt', 'content': '待办：确认原型'})
        self.assertTrue(result['verification']['original_content_preserved'])
        self.assertEqual((self.root / 'project_log.txt').read_bytes(), before + '\n待办：确认原型'.encode())

    def test_missing_file_invalid_args_and_empty_search(self):
        self.assertEqual(self.backend.execute('read_file', {'filename': 'missing.txt'})['error_code'], 'FILE_NOT_FOUND')
        self.assertEqual(self.backend.execute('append_file', {'filename': 'missing.txt', 'content': 'x'})['error_code'], 'FILE_NOT_FOUND')
        for tool, args in [('search_files', {'keyword': ''}), ('read_file', {'filename': 123}),
                           ('read_file', {'filename': 'PRD_v2.txt', 'extra': 'x'}), ('exec', {})]:
            self.assertFalse(self.backend.execute(tool, args)['success'])
        self.assertEqual(self.backend.execute('search_files', {'keyword': 'no-such-keyword-731'})['files'], [])

    def test_directory_junction_and_root_junction_rejected(self):
        if os.name != 'nt':
            self.fail('This Windows security test must be replaced with an equivalent test on this platform')
        import _winapi
        outside = Path(self.temp.name) / 'other'; outside.mkdir()
        (outside / 'sentinel.txt').write_text('KEEP', encoding='utf-8')
        junction = self.root / 'junction'
        _winapi.CreateJunction(str(outside), str(junction))
        self.assertFalse(self.backend.execute('search_files', {'keyword': 'KEEP'})['success'])
        root_link = Path(self.temp.name) / 'root_link'
        _winapi.CreateJunction(str(outside), str(root_link))
        with self.assertRaises(SandboxError): FileTools(root_link)
        self.assertEqual((outside / 'sentinel.txt').read_text(encoding='utf-8'), 'KEEP')

    def test_hardlink_rejected_for_read_write_append_and_search(self):
        outside = Path(self.temp.name) / 'outside.txt'; outside.write_text('KEEP', encoding='utf-8')
        os.link(outside, self.root / 'link.txt')
        for name, args in [('read_file', {'filename': 'link.txt'}),
                           ('write_file', {'filename': 'link.txt', 'content': 'bad'}),
                           ('append_file', {'filename': 'link.txt', 'content': 'bad'}),
                           ('search_files', {'keyword': 'KEEP'})]:
            self.assertEqual(self.backend.execute(name, args)['error_code'], 'PATH_FORBIDDEN')
        self.assertEqual(outside.read_text(encoding='utf-8'), 'KEEP')

    def test_symlink_detection_even_without_windows_privilege(self):
        # Synthetic lstat tests only the branch; junction and hardlink tests above
        # exercise actual filesystem links without admin privileges.
        from unittest.mock import patch
        from types import SimpleNamespace
        import stat
        from mcp_server.security import reject_links
        with patch.object(Path, 'lstat', return_value=SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0, st_nlink=1)):
            with self.assertRaises(SandboxError): reject_links(self.root / 'symlink.txt')

    def test_real_sdk_discovery_schema_four_calls_and_errors(self):
        async def check():
            async with standard_session(self.root) as session:
                listing = await session.list_tools()
                self.assertEqual({t.name for t in listing.tools}, {'search_files', 'read_file', 'write_file', 'append_file'})
                type(self).discovered_schema = [t.model_dump(mode='json') for t in listing.tools]
                for tool in listing.tools:
                    Draft202012Validator.check_schema(tool.inputSchema)
                    self.assertFalse(tool.inputSchema['additionalProperties'])
                    self.assertEqual(set(tool.inputSchema['required']), set(tool.inputSchema['properties']))
                    self.assertTrue(tool.description)
                operations = [('search_files', {'keyword': 'PRD'}), ('read_file', {'filename': 'PRD_v2.txt'}),
                              ('write_file', {'filename': 'new.csv', 'content': '编号,名称\nR13,批量导出'}),
                              ('append_file', {'filename': 'project_log.txt', 'content': '新记录'}),
                              ('read_file', {'filename': 'missing.txt'}), ('read_file', {'filename': '../outside.txt'}),
                              ('read_file', {'filename': 'PRD_v2.txt', 'extra': 'reject'}),
                              ('read_file', {'filename': 123})]
                for index, (name, args) in enumerate(operations):
                    result = await session.call_tool(name, args)
                    type(self).protocol_traces.append({'mode': 'offline_real_mcp', 'tool': name, 'arguments': args,
                                                       'mcp_response': result.model_dump(mode='json')})
                    self.assertEqual(result.isError, index >= 4)
                    if index < 4: self.assertTrue(result.structuredContent['success'])
                self.assertIn('R13,批量导出', (self.root / 'new.csv').read_text(encoding='utf-8-sig'))
        asyncio.run(check())
