"""Run with python -B -m mcp_server.server --root <authorized sandbox>."""
from typing import Annotated
from importlib import import_module
import argparse, json, os, sys
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from mcp_server.tools import FileTools

Filename = Annotated[str, Field(strict=True, min_length=1, max_length=240, description='完整单层文件名（含扩展名），不得包含目录或绝对路径')]
Content = Annotated[str, Field(strict=True, max_length=100000, description='需要写入的文本；CSV使用逗号分隔，XLSX传CSV文本')]
Keyword = Annotated[str, Field(strict=True, min_length=1, max_length=200, description='匹配文件名或正文的关键词；不递归目录')]

def create_server(root, *, include_mock_sources=False):
    backend = FileTools(root, include_mock_sources=include_mock_sources)
    server = FastMCP('enterprise-office-files', log_level='ERROR')
    def call(name, args):
        result = backend.execute(name, args)
        return CallToolResult(content=[TextContent(type='text', text=json.dumps(result, ensure_ascii=False))],
                              structuredContent=result, isError=not result['success'])

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def search_files(keyword: Keyword) -> CallToolResult:
        """搜索启用的模拟源资料及授权目录内TXT/CSV/XLSX文件，返回success和files；无匹配时files为空。"""
        return call('search_files', {'keyword': keyword})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def read_file(filename: Filename) -> CallToolResult:
        """按完整单层文件名读取启用的模拟源资料或授权目录文件；缺失或越权时返回错误。"""
        return call('read_file', {'filename': filename})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def write_file(filename: Filename, content: Content) -> CallToolResult:
        """创建授权目录内TXT/CSV/真正XLSX文件。默认拒绝覆盖；返回执行及存在性检查结果，失败含error_code。"""
        return call('write_file', {'filename': filename, 'content': content})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def append_file(filename: Filename, content: Content) -> CallToolResult:
        """向已有TXT/CSV追加换行和文本，不创建缺失文件，不允许XLSX；逐字节核验原文保留与追加内容。"""
        return call('append_file', {'filename': filename, 'content': content})

    # FastMCP schema generation omits this strictness by default. Enforce both
    # schema and runtime model so unknown parameters cannot be silently ignored.
    for tool in server._tool_manager.list_tools():
        tool.parameters['additionalProperties'] = False
        tool.fn_metadata.arg_model.model_config['extra'] = 'forbid'
        tool.fn_metadata.arg_model.model_rebuild(force=True)
    return server

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--mock-sources', action='store_true', help='Include the six original Python mock sources as read-only')
    args = parser.parse_args()
    server = create_server(args.root, include_mock_sources=args.mock_sources)
    # Initialize Excel dependencies before the SDK starts reading the Windows stdin pipe.
    import_module('openpyxl')
    print(json.dumps({'event': 'mcp_server_ready', 'pid': os.getpid(), 'mock_sources': args.mock_sources}),
          file=sys.stderr, flush=True)
    try:
        server.run(transport='stdio')
    finally:
        print(json.dumps({'event': 'mcp_server_stopping', 'pid': os.getpid()}), file=sys.stderr, flush=True)

if __name__ == '__main__':
    main()
