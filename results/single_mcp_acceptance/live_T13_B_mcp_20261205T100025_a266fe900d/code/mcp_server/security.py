"""Execution-layer allowlist. Model arguments can never select the test root."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import os, stat
from mcp_support.common import ROOT, SANDBOX
from tools.mock_tools import _validate_filename

class SandboxError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)

def reject_links(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise SandboxError('PATH_FORBIDDEN', '禁止符号链接、目录联接和重解析点')
    if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        raise SandboxError('PATH_FORBIDDEN', '禁止多重硬链接文件')

def validate_root(path, must_exist=True):
    path = Path(os.path.abspath(path))
    if path == SANDBOX or not path.is_relative_to(SANDBOX):
        raise SandboxError('ROOT_FORBIDDEN', '测试根目录必须是项目 experiments/mcp_sandbox 的子目录')
    for item in [path, *path.parents]:
        reject_links(item)
        if item == ROOT: break
    if path.resolve() != path:
        raise SandboxError('ROOT_FORBIDDEN', '测试根目录不能通过链接重定向')
    if must_exist and not path.is_dir():
        raise SandboxError('ROOT_MISSING', '测试根目录不存在')
    return path

def validate_filename(root, filename):
    try:
        _validate_filename(filename)
    except ValueError:
        raise SandboxError('PATH_FORBIDDEN', '仅允许单层文件名；拒绝绝对路径、目录、穿越、设备名和数据流') from None
    path = root / filename
    reject_links(path)
    if path.resolve().parent != root:
        raise SandboxError('PATH_FORBIDDEN', '目标超出授权目录')
    if path.exists() and not path.is_file():
        raise SandboxError('INVALID_PARAMETER', '目标不是普通文件')
    return path

def _pin_windows(path, stack):
    # Deny deletion/renaming while the legacy path-based backend operates.
    # Together with reparse and hardlink rejection this closes path-swap escapes
    # for the supported local Windows environment (not a process OS sandbox).
    import win32file, win32con
    handle = win32file.CreateFile(str(path), 0,
        win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE, None,
        win32con.OPEN_EXISTING,
        win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000, None)  # FILE_FLAG_OPEN_REPARSE_POINT
    stack.callback(handle.Close)
    info = win32file.GetFileInformationByHandle(handle)
    if info[0] & 0x400 or (not info[0] & win32con.FILE_ATTRIBUTE_DIRECTORY and info[7] != 1):
        raise SandboxError('PATH_FORBIDDEN', '禁止链接或重解析点')

@contextmanager
def guarded_files(root):
    root = validate_root(root)
    with ExitStack() as stack:
        if os.name == 'nt':
            for path in reversed([root, *list(root.parents)[:len(root.parts)-len(ROOT.parts)]]):
                _pin_windows(path, stack)
        validate_root(root)
        for path in root.iterdir():
            reject_links(path)
            if not path.is_file():
                raise SandboxError('PATH_FORBIDDEN', '测试根目录只允许普通文件，不允许子目录')
            if os.name == 'nt': _pin_windows(path, stack)
            reject_links(path)
        yield root
