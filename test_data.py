from tools.mock_tools import search_files, read_file

# 测试一：搜索最新PRD
print("测试1：")
print(search_files("PRD_v2"))

# 测试二：读取PRD
print("\n测试2：")
print(read_file("PRD_v2.docx"))

# 测试三：搜索用户反馈
print("\n测试3：")
print(search_files("用户反馈"))