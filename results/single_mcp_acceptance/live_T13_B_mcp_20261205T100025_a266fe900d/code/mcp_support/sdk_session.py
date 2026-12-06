"""Minimal standard SDK session used for server conformance tests."""
from contextlib import asynccontextmanager
from datetime import timedelta
import os, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_support.common import ROOT

def server_parameters(root, *, include_mock_sources=False):
    # Do not send provider keys or the parent process's arbitrary env to server.
    env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP') if k in os.environ}
    env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
    args = ['-B', '-X', 'utf8', '-m', 'mcp_server.server', '--root', str(root)]
    if include_mock_sources:
        args.append('--mock-sources')
    return StdioServerParameters(command=sys.executable, args=args, cwd=str(ROOT), env=env)

@asynccontextmanager
async def standard_session(root, errlog=None):
    async with stdio_client(server_parameters(root), **({'errlog': errlog} if errlog else {})) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=12)) as session:
            await session.initialize()
            yield session
