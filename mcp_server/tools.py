"""Wrap the existing four tools; file encoding and creation/append semantics are shared."""
from threading import Lock
from mcp_server.security import guarded_files, validate_filename, validate_root, SandboxError
from tools import mock_tools as legacy

class FileTools:
    def __init__(self, root, *, include_mock_sources=False):
        self.root = validate_root(root)
        self.lock = Lock()
        self.sources = dict(legacy.FILES) if include_mock_sources else {}
        self.source_names = {name.casefold() for name in self.sources}

    def execute(self, name, arguments):
        expected = {'search_files': {'keyword'}, 'read_file': {'filename'},
                    'write_file': {'filename', 'content'}, 'append_file': {'filename', 'content'}}
        if name not in expected or not isinstance(arguments, dict) or set(arguments) != expected[name]:
            return self.error('INVALID_PARAMETER', '工具名或参数字段无效')
        if any(not isinstance(v, str) for v in arguments.values()):
            return self.error('INVALID_PARAMETER', '所有参数必须是字符串')
        if any(len(v) > 100000 for v in arguments.values()):
            return self.error('INVALID_PARAMETER', '参数超过100000字符限制')
        if name == 'search_files' and (not arguments['keyword'].strip() or len(arguments['keyword']) > 200):
            return self.error('INVALID_PARAMETER', '搜索关键词必须为1至200字符')
        try:
            with self.lock, guarded_files(self.root), legacy.output_directory(self.root), legacy.source_library(self.sources):
                path = None
                if name != 'search_files':
                    path = validate_filename(self.root, arguments['filename'])
                    source_read = name == 'read_file' and arguments['filename'] in self.sources
                    if name in {'write_file', 'append_file'} and path.name.casefold() in self.source_names:
                        return self.error('SOURCE_READ_ONLY', '模拟源文件为只读')
                    if not source_read and path.suffix.lower() not in legacy.ALLOWED_SUFFIXES:
                        return self.error('INVALID_PARAMETER', '只支持TXT、CSV和XLSX文件')
                    if not source_read and name in {'read_file', 'append_file'} and not path.is_file():
                        return self.error('FILE_NOT_FOUND', '文件不存在；未执行读取或追加')
                    if name == 'write_file' and path.exists():
                        return self.error('FILE_EXISTS', '文件已存在，拒绝覆盖')
                before = path.read_bytes() if name == 'append_file' else None
                result = legacy.execute_tool(name, arguments)
                if not result.get('success'):
                    result['error_code'] = 'TOOL_EXECUTION_ERROR'
                    return result
                if name == 'write_file':
                    result['verification'] = {'exists': path.is_file()}
                    if not path.is_file(): return self.error('VERIFICATION_FAILED', '创建后文件不存在')
                if name == 'append_file':
                    expected_bytes = before + ('\n' + arguments['content']).encode('utf-8')
                    verified = path.read_bytes() == expected_bytes
                    result['verification'] = {'original_content_preserved': verified, 'exact_append': verified}
                    if not verified: return self.error('VERIFICATION_FAILED', '追加内容或原文保留验证失败')
                return result
        except SandboxError as exc:
            return self.error(exc.code, str(exc))
        except Exception:
            return self.error('TOOL_EXECUTION_ERROR', '文件执行失败，未确认完成；详情请检查受控服务器环境')

    @staticmethod
    def error(code, message):
        return {'success': False, 'error_code': code, 'error': message}
