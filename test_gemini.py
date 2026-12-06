from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
import os
from google import genai

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise RuntimeError("没有找到 GEMINI_API_KEY")

client = genai.Client(api_key=api_key)

# 使用 AI Studio 中实际可用的模型 ID
model = os.getenv("GEMINI_MODEL")

if not model:
    raise RuntimeError("请先设置 GEMINI_MODEL")

response = client.models.generate_content(
    model=model,
    contents="请用中文介绍一下 MCP，以及它如何帮助 AI Agent 调用工具。"
)

print("模型连接成功！")
print("实际模型：", model)
print("回答：", response.text)
