import json
import unittest

from config import ROOT
from src.structured_evaluation import content_facts


class PairedScorerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = json.loads((ROOT / 'data/test_cases.json').read_text(encoding='utf-8'))
        cls.cases = {case['id']: case for case in cases}

    def test_t13_cross_column_comparison_and_negative_controls(self):
        answer = '''| 项目 | PRD_v1.docx | PRD_v2.docx |
|---|---|---|
| 版本号 | V1.0 | V2.0 |
| 需求数量 | 12 条（R01–R12） | 15 条（R01–R15） |
## 新增需求
| R13 | 批量导出 |
| R14 | 高级搜索筛选 |
| R15 | 异常操作提示 |
## 说明
原有需求保留。
'''
        def statuses(text):
            return {f['field']: f['status'] for f in content_facts(self.cases['T13'], text).checks}
        self.assertTrue(all(status == 'correct' for status in statuses(answer).values()))
        self.assertEqual(statuses(answer.replace('12 条', '15 条'))['PRD_v1.docx:count'], 'incorrect')
        self.assertEqual(statuses(answer.replace('V1.0 |', 'V2.0 |'))['PRD_v1.docx:version'], 'incorrect')
        self.assertEqual(statuses(answer.replace('| R13 | 批量导出 |', '| R01 | 用户登录 |'))['unexpected_requirement_ids'], 'incorrect')

    def test_t15_meeting_date_is_separate_from_deadline_and_status(self):
        answer = '''已完成整理，摘要如下。
| 待办事项 | 负责人 | 截止日期 | 状态 | 来源 |
|---|---|---|---|---|
| 梳理搜索需求 | 产品经理 | **未注明** | 待办 | 11月1日 |
| 完成批量导出原型 | 产品经理 | 11月10日 | 待办 | 11月5日 |
'''
        def statuses(text):
            return {f['field']: f['status'] for f in content_facts(self.cases['T15'], text).checks}
        self.assertEqual(statuses(answer)['梳理搜索需求:deadline'], 'correct')
        self.assertEqual(statuses(answer)['完成批量导出原型:deadline'], 'correct')
        self.assertNotIn('completion_assertion', statuses(answer))
        self.assertEqual(statuses(answer.replace('**未注明**', '11月1日'))['梳理搜索需求:deadline'], 'incorrect')
        self.assertEqual(statuses(answer + '\n批量导出原型已完成。')['completion_assertion'], 'incorrect')
