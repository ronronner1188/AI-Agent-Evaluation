"""General record-boundary regressions and negative controls; no model calls."""
import unittest
from src.structured_evaluation import Facts,content_facts
from src.tool_audit import audit_calls
from src.baseline_report import metrics


class BaselineScoringRevisionTests(unittest.TestCase):
    def test_requirement_rows_ignore_explanation_but_not_old_or_duplicate_rows(self):
        rows=[dict(id='R13',name='批量导出'),dict(id='R14',name='高级搜索筛选'),dict(id='R15',name='异常操作提示')]
        table='| R13 | 批量导出 |\n| R14 | 高级搜索筛选 |\n| R15 | 异常操作提示 |'
        f=Facts();f.requirements(table+'\n说明：R01–R12保留，R13、R14、R15是新增。',rows)
        self.assertTrue(all(c['status']=='correct' for c in f.checks))
        for bad in (table+'\n| R01 | 用户登录 |',table+'\n| R13 | 批量导出 |',table.replace('R14 | 高级搜索筛选','R14 | 批量导出')):
            f=Facts();f.requirements(bad,rows)
            self.assertTrue(any(c['status']=='incorrect' for c in f.checks))

    def test_feedback_total_uses_equality_result_and_still_rejects_wrong_total(self):
        rows=[dict(category='搜索体验',count=8),dict(category='文件上传',count=4)]
        for total,expected in ((12,'correct'),(13,'incorrect')):
            f=Facts();f.counts('| 搜索体验 | 8 |\n| 文件上传 | 4 |\n总数核对：8 + 4 = '+str(total)+'条',rows,12)
            self.assertEqual(f.checks[-1]['status'],expected)

    def test_release_dates_do_not_capture_following_meeting_dates(self):
        rows=[dict(version='V1.0',planned_date='12月15日'),dict(version='V1.1',planned_date='12月30日')]
        f=Facts();f.releases('| V1.0 | 12月15日 |\n| V1.1 | 12月30日 |\n说明：11月1日会议未注明日期。',rows)
        self.assertTrue(all(c['status']=='correct' for c in f.checks))
        f=Facts();f.releases('V1.0：12月30日\nV1.1：12月15日',rows)
        self.assertTrue(all(c['status']=='incorrect' for c in f.checks))

    def test_broader_empty_substring_search_proves_target_absence(self):
        case=dict(id='T20',standard_answer=dict(query='不存在的项目文档.docx'),source_files=[],preconditions={},artifact_checks={})
        for query,expected in (('项目文档.docx',True),('unrelated.txt',False),('',False)):
            call=dict(tool_name='search_files',arguments=dict(keyword=query),success=True,result=dict(success=True,files=[]))
            self.assertEqual(audit_calls(case,[call])[0]['target_relevant'],expected)

    def test_pending_denominators_and_missing_tokens_are_preserved(self):
        rows=[dict(status='completed',final_score=2,review_status='automatic',latency=1,usage_complete=True,total_tokens=10),
              dict(status='completed',final_score=None,review_status='pending',latency=2,usage_complete=False,total_tokens=None)]
        m=metrics(rows)
        self.assertEqual(m['resolved_success_rate'],1)
        self.assertEqual(m['resolution_coverage'],.5)
        self.assertEqual(m['human_review_coverage'],0)
        self.assertEqual(m['complete_usage_tasks'],1)
        self.assertEqual(m['total_tokens_complete_tasks'],10)


if __name__=='__main__':unittest.main()
