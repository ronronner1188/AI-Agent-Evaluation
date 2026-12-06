
from pathlib import Path
import csv

ROOT = Path(__file__).parent
CORPUS = ROOT / "data" / "mock_corpus"
OUTPUT = ROOT / "results" / "mock_files"

CORPUS.mkdir(parents=True, exist_ok=True)
OUTPUT.mkdir(parents=True, exist_ok=True)

# 1. 产品需求文档 V1
prd_v1 = """CloudDrive 企业云盘产品需求 V1.0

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
"""

# 2. 产品需求文档 V2
prd_v2 = """CloudDrive 企业云盘产品需求 V2.0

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
"""

# 3. 会议纪要
meeting_1101 = """11月1日会议纪要

讨论主题：搜索功能、用户权限。

待办：
1. 梳理搜索需求，负责人：产品经理
2. 确认权限规则，负责人：开发工程师
"""

meeting_1105 = """11月5日会议纪要

待办：
1. 完成批量导出原型，负责人：产品经理，截止11月10日
2. 优化搜索筛选逻辑，负责人：开发工程师，截止11月12日
3. 完成异常提示文案，负责人：设计师，截止11月9日
4. 进行搜索功能测试，负责人：测试工程师，截止11月14日
"""

# 4. 产品路线图
roadmap = """产品路线图

V1.0：12月15日
V1.1：12月30日
"""

documents = {
    "PRD_v1.txt": prd_v1,
    "PRD_v2.txt": prd_v2,
    "会议纪要_1101.txt": meeting_1101,
    "会议纪要_1105.txt": meeting_1105,
    "产品路线图.txt": roadmap
}

for filename, content in documents.items():
    (CORPUS / filename).write_text(
        content, encoding="utf-8"
    )

# 5. 创建20条用户反馈
feedback = [
    ("F001", "搜索文件时经常找不到正确文件", "搜索体验"),
    ("F002", "希望搜索结果支持按时间筛选", "搜索体验"),
    ("F003", "文件名称相似时容易找错", "搜索体验"),
    ("F004", "搜索速度比较慢", "搜索体验"),
    ("F005", "希望支持按文件类型筛选", "搜索体验"),
    ("F006", "搜索结果排序不合理", "搜索体验"),
    ("F007", "输入关键词后没有相关提示", "搜索体验"),
    ("F008", "希望支持高级搜索", "搜索体验"),
    ("F009", "上传大文件时经常失败", "文件上传"),
    ("F010", "上传过程中没有进度提示", "文件上传"),
    ("F011", "希望支持批量上传", "文件上传"),
    ("F012", "上传失败后不知道原因", "文件上传"),
    ("F013", "下载文件速度较慢", "文件下载"),
    ("F014", "希望支持批量下载", "文件下载"),
    ("F015", "下载链接有时失效", "文件下载"),
    ("F016", "不同部门之间权限设置不清晰", "权限管理"),
    ("F017", "希望能够设置文件访问权限", "权限管理"),
    ("F018", "普通用户不应该看到管理员文件", "权限管理"),
    ("F019", "页面操作入口不够明显", "页面交互"),
    ("F020", "希望优化文件列表页面布局", "页面交互")
]

with open(
    CORPUS / "用户反馈.csv",
    "w",
    encoding="utf-8-sig",
    newline=""
) as f:
    writer = csv.writer(f)
    writer.writerow(["反馈ID", "用户反馈", "问题类型"])
    writer.writerows(feedback)

# 6. 预置项目日志，供追加测试使用
log_path = OUTPUT / "project_log.txt"

if not log_path.exists():
    log_path.write_text(
        "CloudDrive 项目日志\n原有记录：项目已启动。\n",
        encoding="utf-8"
    )

print("模拟企业数据生成成功！")
print(f"文件目录：{CORPUS}")
print(f"输出目录：{OUTPUT}")
print(f"共生成 {len(documents) + 1} 个测试文件。")
