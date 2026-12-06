"""Create the initial immutable baseline before MCP development."""
from mcp_support.common import *

def main():
    target = EXPERIMENTS / 'mcp_history_baseline.json'
    target.parent.mkdir(exist_ok=True)
    with target.open('x', encoding='utf-8') as handle:
        json.dump({'created_at': now(), 'files': history_hashes()}, handle, ensure_ascii=False, indent=2)
    print('Historical baseline created:', target)

if __name__ == '__main__':
    main()
