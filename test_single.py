from src.agent import run_agent
from tools.mock_tools import initialize_mock_files

initialization = initialize_mock_files()
if not initialization["success"]:
    raise RuntimeError(initialization["error"])

result = run_agent(
    "找到最新版本的产品需求文档，并读取其中的新增需求。",
    prompt_version="B"
)

print("AI回答：")
print(result["answer"])

print("\n工具调用记录：")

for log in result["tool_logs"]:
    print(log)

print("\n耗时：", result["latency"])

print("\nToken：", result["total_tokens"])
