"""第一阶段的模拟工具；源文件为内存文本，输出文件实际落盘。"""

import csv
import io
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any


FILES = {
    "PRD_v1.docx": """
产品需求 V1.0

R01 用户登录
R02 用户注册
R03 个人资料管理
R04 文件上传
R05 文件下载
R06 文件搜索
R07 文件预览
R08 权限管理
R09 文件分类
R10 文件删除
R11 操作日志
R12 用户反馈
""",

    "PRD_v2.docx": """
产品需求 V2.0

R01 用户登录
R02 用户注册
R03 个人资料管理
R04 文件上传
R05 文件下载
R06 文件搜索
R07 文件预览
R08 权限管理
R09 文件分类
R10 文件删除
R11 操作日志
R12 用户反馈
R13 批量导出
R14 高级搜索筛选
R15 异常操作提示
""",

    "会议纪要_1101.docx": """
11月1日会议纪要

讨论内容：搜索功能、用户权限。

待办：
1. 梳理搜索需求，负责人：产品经理
2. 确认权限规则，负责人：开发工程师
""",

    "会议纪要_1105.docx": """
11月5日会议纪要

待办：
1. 完成批量导出原型，负责人：产品经理，截止11月10日
2. 优化搜索筛选逻辑，负责人：开发工程师，截止11月12日
3. 完成异常提示文案，负责人：设计师，截止11月9日
4. 进行搜索功能测试，负责人：测试工程师，截止11月14日
""",

    "用户反馈.xlsx": """
用户反馈统计：

搜索体验：8条
文件上传：4条
文件下载：3条
权限管理：3条
页面交互：2条

总计：20条
""",

    "产品路线图.xlsx": """
产品路线图：

V1.0：12月15日
V1.1：12月30日
"""
}


OUTPUT_DIR = Path(__file__).resolve().parents[1] / "results" / "mock_files"
_experiment_output = ContextVar("experiment_output", default=None)
_experiment_sources = ContextVar("experiment_sources", default=None)


@contextmanager
def source_library(files):
    """Optional isolated sources; MCP uses {} to read only sandbox files on disk."""
    token = _experiment_sources.set(files)
    try:
        yield
    finally:
        _experiment_sources.reset(token)


def _source_files():
    override = _experiment_sources.get()
    return FILES if override is None else override


@contextmanager
def output_directory(path):
    """Isolate one case without changing the original output files or global default."""
    token = _experiment_output.set(Path(path))
    try:
        yield
    finally:
        _experiment_output.reset(token)

INITIAL_LOG = "项目日志（模拟实验数据）\n初始状态：需求评审已完成，待继续跟进开发与测试。\n"
ALLOWED_SUFFIXES = {".txt", ".csv", ".xlsx"}


def _output_root() -> Path:
    intended = Path(os.path.abspath(_experiment_output.get() or OUTPUT_DIR))
    resolved = intended.resolve()
    if resolved != intended:
        raise ValueError("输出目录不得通过符号链接或目录联接跳转")
    return resolved


def _validate_filename(filename: str) -> None:
    """只接受单层文件名，兼容 Windows 的路径及特殊文件名规则。"""
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("filename 必须为非空字符串")
    if filename != filename.strip() or filename.endswith("."):
        raise ValueError("文件名不能以空格或句点结尾，也不能以空格开头")
    if any(ord(char) < 32 or char in '/\\:<>"|?*' for char in filename):
        raise ValueError("只允许文件名，不允许路径或特殊字符")
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10))
    if filename in {".", ".."} or filename.split(".")[0].upper() in reserved:
        raise ValueError("不允许使用系统保留文件名")


def _output_path(filename: str) -> Path:
    _validate_filename(filename)
    root = _output_root()
    path = root / filename
    is_junction = getattr(path, "is_junction", lambda: False)
    if path.is_symlink() or is_junction() or path.resolve().parent != root:
        raise ValueError("文件路径越界或包含链接")
    if path.exists() and path.stat().st_nlink > 1:
        raise ValueError("文件不得包含硬链接")
    return path


def _validate_content(content: str) -> None:
    if not isinstance(content, str):
        raise ValueError("content 必须为字符串")


def initialize_mock_files() -> dict[str, Any]:
    """创建初始日志；重复运行保留原文件及后续追加内容。"""
    try:
        path = _output_path("project_log.txt")
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8", newline="") as file:
                file.write(INITIAL_LOG)
        except FileExistsError:
            if not path.is_file():
                raise ValueError("project_log.txt 已存在但不是普通文件")
            return {"success": True, "created": False, "filename": path.name}
        return {"success": True, "created": True, "filename": path.name}
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


def search_files(keyword: str) -> dict[str, Any]:
    """根据关键词搜索模拟文件。"""

    if not isinstance(keyword, str) or not keyword.strip():
        return {"success": False, "error": "keyword 必须为非空字符串"}
    keyword = keyword.strip().lower()

    result = []

    for filename, content in _source_files().items():

        if (
            keyword in filename.lower()
            or keyword in content.lower()
        ):
            result.append(filename)

    # 已生成文件同样可以被搜索和读取。
    try:
        root = _output_root()
        if root.exists():
            for path in sorted(root.iterdir()):
                if not path.is_file() or path.suffix.lower() not in ALLOWED_SUFFIXES:
                    continue
                file_result = read_file(path.name)
                if file_result["success"] and (
                    keyword in path.name.lower()
                    or keyword in file_result["content"].lower()
                ) and path.name not in result:
                    result.append(path.name)
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    return {
        "success": True,
        "files": result
    }


def read_file(filename: str) -> dict[str, Any]:
    """读取指定模拟文件。"""

    try:
        _validate_filename(filename)
        if filename in _source_files():
            content = _source_files()[filename]
        else:
            path = _output_path(filename)
            if not path.is_file():
                return {"success": False, "error": "文件不存在"}
            if path.suffix.lower() not in ALLOWED_SUFFIXES:
                raise ValueError("仅支持读取生成的 TXT、CSV、XLSX 文件")
            if path.suffix.lower() == ".xlsx":
                from openpyxl import load_workbook

                workbook = load_workbook(path, read_only=True, data_only=False)
                try:
                    stream = io.StringIO()
                    csv.writer(stream).writerows(workbook.active.iter_rows(values_only=True))
                    content = stream.getvalue()
                finally:
                    workbook.close()
            else:
                content = path.read_text(encoding="utf-8-sig")
        return {"success": True, "filename": filename, "content": content}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def write_file(filename: str, content: str) -> dict[str, Any]:
    """创建 TXT/CSV/XLSX；XLSX 的 content 使用 CSV 或制表符分隔文本。"""
    try:
        path = _output_path(filename)
        _validate_content(content)
        if filename.casefold() in {name.casefold() for name in _source_files()}:
            raise ValueError("不得创建与模拟源文件同名的文件")
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise ValueError("仅支持创建 .txt、.csv、.xlsx 文件")
        if path.exists():
            return {"success": False, "error": "文件已存在，拒绝覆盖"}
        if path.suffix.lower() == ".xlsx":
            from openpyxl import Workbook

            workbook = Workbook()
            try:
                sheet = workbook.active
                sheet.title = "数据"
                delimiter = "\t" if "\t" in content else ","
                for row_index, row in enumerate(csv.reader(io.StringIO(content), delimiter=delimiter), 1):
                    for col_index, value in enumerate(row, 1):
                        if len(value) > 32767:
                            raise ValueError("Excel 单元格内容超过32767个字符")
                        cell = sheet.cell(row_index, col_index, value)
                        # 模型提供的字符串按文本保存，避免被解释成 Excel 公式。
                        cell.data_type = "s"
                buffer = io.BytesIO()
                workbook.save(buffer)
                payload = buffer.getvalue()
            finally:
                workbook.close()
        else:
            encoding = "utf-8-sig" if path.suffix.lower() == ".csv" else "utf-8"
            payload = content.encode(encoding)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 独占创建消除“检查后再覆盖”的窗口。
        with path.open("xb") as file:
            file.write(payload)
        return {"success": True, "filename": filename, "message": "文件创建成功"}
    except FileExistsError:
        return {"success": False, "error": "文件已存在，拒绝覆盖"}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


def append_file(filename: str, content: str) -> dict[str, Any]:
    """仅向已有文本文件追加；不创建文件，不支持对 XLSX 追加原始字节。"""
    try:
        path = _output_path(filename)
        _validate_content(content)
        if path.suffix.lower() not in {".txt", ".csv"}:
            raise ValueError("仅支持向已有 .txt 或 .csv 文件追加文本")
        # 不设置 O_CREAT；即使文件在检查后消失，也不会悄悄新建。
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0))
        with os.fdopen(descriptor, "ab") as file:
            file.write(("\n" + content).encode("utf-8"))
        return {"success": True, "filename": filename, "message": "内容追加成功"}
    except FileNotFoundError:
        return {"success": False, "error": "文件不存在，追加操作不会创建文件"}
    except (OSError, ValueError) as exc:
        return {"success": False, "error": str(exc)}


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """工具白名单及严格参数名校验；不执行模型生成的代码。"""
    registry = {
        "search_files": (search_files, {"keyword"}),
        "read_file": (read_file, {"filename"}),
        "write_file": (write_file, {"filename", "content"}),
        "append_file": (append_file, {"filename", "content"}),
    }
    if not isinstance(name, str) or name not in registry:
        return {"success": False, "error": f"不支持的工具：{name}"}
    function, required = registry[name]
    if not isinstance(arguments, dict) or set(arguments) != required:
        return {"success": False, "error": f"参数必须且只能包含：{', '.join(sorted(required))}"}
    try:
        return function(**arguments)
    except Exception as exc:
        return {"success": False, "error": str(exc)}
