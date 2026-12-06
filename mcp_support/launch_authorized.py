"""IDE run entry for the authorized one-shot cohort. The driver enforces its permanent lock."""
import sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import asyncio
from mcp_support.run_experiment import execute

if __name__=='__main__':
    asyncio.run(execute())
