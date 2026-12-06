"""Offline data checks; reference artifacts exist only in temporary directories."""
import ast
import copy
import csv
import inspect
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from src.test_case_validation import ROOT, TOOL_NAMES, source_reference, validate_cases
from tools import mock_tools


class TestCaseDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = json.loads((ROOT / 'data/test_cases.json').read_text(encoding='utf-8'))

    def setUp(self):
        self.cases = copy.deepcopy(self.original)

    def assert_invalid(self, expected):
        errors = validate_cases(self.cases)
        self.assertTrue(any(expected in error for error in errors), errors)

    def test_current_data_passes_source_and_contract_validation(self):
        self.assertEqual(validate_cases(self.cases), [])

    def test_count_duplicate_and_category_are_rejected(self):
        self.cases.pop()
        self.assert_invalid('schema')
        self.cases = copy.deepcopy(self.original)
        self.cases[1]['id'] = 'T01'
        self.assert_invalid('ID')
        self.cases = copy.deepcopy(self.original)
        self.cases[0]['category'] = 'extraction'
        self.assert_invalid('四类任务')

    def test_missing_fields_and_wrong_types_are_rejected(self):
        for key in ('expected_result','standard_answer','source_files','scoring_rules','failure_types',
                    'verification_mode','preconditions','artifact_checks'):
            with self.subTest(key=key):
                self.cases = copy.deepcopy(self.original)
                del self.cases[0][key]
                self.assert_invalid('schema')
        self.cases = copy.deepcopy(self.original)
        self.cases[0]['source_files'] = 'PRD_v2.docx'
        self.assert_invalid('schema')

    def test_missing_score_level_is_rejected(self):
        del self.cases[0]['scoring_rules']['1']
        self.assert_invalid('schema')

    def test_unknown_source_and_tool_are_rejected(self):
        self.cases[5]['source_files'] = ['PRD_v2.txt']
        self.assert_invalid('source_files')
        self.cases = copy.deepcopy(self.original)
        self.cases[5]['required_tools'] = ['run_code']
        self.assert_invalid('schema')

    def test_declared_whitelist_matches_current_mock_dispatcher(self):
        tree = ast.parse(inspect.getsource(mock_tools.execute_tool))
        registry = next(node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id=='registry' for t in node.targets))
        self.assertEqual({key.value for key in registry.keys}, TOOL_NAMES)

    def test_missing_output_checks_and_wrong_filename_are_rejected(self):
        self.cases[15]['artifact_checks'] = {}
        self.assert_invalid('artifact_checks')
        self.cases = copy.deepcopy(self.original)
        self.cases[15]['artifact_checks']['filename'] = '新增需求清单.csv'
        self.assert_invalid('输出文件')

    def test_keyword_hit_does_not_hide_incomplete_standard_answer(self):
        self.cases[5]['standard_answer']['requirements'] = self.cases[5]['standard_answer']['requirements'][12:]
        self.assert_invalid('standard_answer.requirements')

    def test_requirement_id_name_swap_is_rejected(self):
        rows = self.cases[8]['standard_answer']['added_requirements']
        rows[0]['name'], rows[1]['name'] = rows[1]['name'], rows[0]['name']
        self.assert_invalid('standard_answer.added_requirements')

    def test_release_date_swap_is_rejected(self):
        rows = self.cases[9]['standard_answer']['planned_releases']
        rows[0]['planned_date'], rows[1]['planned_date'] = rows[1]['planned_date'], rows[0]['planned_date']
        self.assert_invalid('standard_answer.planned_releases')

    def test_feedback_pairing_and_total_are_checked(self):
        rows = self.cases[13]['standard_answer']['feedback_counts']
        rows[0]['count'], rows[1]['count'] = rows[1]['count'], rows[0]['count']
        self.assert_invalid('standard_answer.feedback_counts')
        self.cases = copy.deepcopy(self.original)
        self.cases[17]['standard_answer']['total'] = 19
        self.assert_invalid('standard_answer.total')

    def test_todo_owner_date_and_unique_count_are_checked(self):
        self.cases[6]['standard_answer']['todos'][0]['owner'] = '设计师'
        self.assert_invalid('standard_answer.todos')
        self.cases = copy.deepcopy(self.original)
        self.cases[11]['standard_answer']['todos'][0]['deadline'] = '11月10日'
        self.assert_invalid('standard_answer.todos')
        self.cases = copy.deepcopy(self.original)
        self.cases[11]['standard_answer']['unique_count'] = 4
        self.assert_invalid('standard_answer.unique_count')

    def test_search_scope_excludes_generated_files_and_roadmap(self):
        self.assertEqual(len(self.cases[2]['standard_answer']['matching_files']), 5)
        self.cases[2]['standard_answer']['matching_files'].append('历史搜索报告.txt')
        self.assert_invalid('standard_answer.matching_files')

    def test_source_drift_is_reported_without_mutation(self):
        sources = copy.deepcopy(mock_tools.FILES)
        sources['用户反馈.xlsx'] = sources['用户反馈.xlsx'].replace('搜索体验：8条','搜索体验：9条')
        unchanged = copy.deepcopy(sources)
        self.assertTrue(any('模拟源数据' in error for error in validate_cases(self.cases, sources)))
        self.assertEqual(sources, unchanged)

    def test_missing_source_reads_are_rejected_for_all_output_tasks(self):
        for i in range(15,19):
            with self.subTest(case=f'T{i+1:02}'):
                self.cases = copy.deepcopy(self.original)
                self.cases[i]['preconditions']['required_source_reads'] = []
                self.assert_invalid('必要源文件')

    def test_reference_classification_allows_alternatives_but_not_omissions(self):
        self.cases[10]['standard_answer']['reference_classification'] = {
            '账户': ['R01','R02','R03'], '办公与文件': [f'R{i:02}' for i in range(4,16)]}
        self.assertEqual(validate_cases(self.cases), [])
        self.cases[10]['standard_answer']['reference_classification']['账户'].pop()
        self.assert_invalid('参考分类')

    def test_summary_required_optional_and_manual_review_are_preserved(self):
        self.cases[14]['standard_answer']['required_facts']['completion_status'] = '已完成'
        self.assert_invalid('standard_answer.required_facts')
        self.cases = copy.deepcopy(self.original)
        self.cases[14]['verification_mode'] = 'automatic'
        self.assert_invalid('人工复核')

    def test_log_initial_copy_and_prefix_contract_are_required(self):
        self.cases[18]['preconditions']['initial_files'] = []
        self.assert_invalid('初始文件')
        self.cases = copy.deepcopy(self.original)
        self.cases[18]['standard_answer']['original_bytes_must_be_prefix'] = False
        self.assert_invalid('original_bytes_must_be_prefix')

    def test_empty_search_is_normal_success(self):
        self.assertEqual(self.cases[19]['required_tools'], ['search_files'])
        self.cases[19]['standard_answer']['tool_result']['success'] = False
        self.assert_invalid('standard_answer.tool_result')

    def test_t16_reference_xlsx_reopens_with_correct_requirement_cells(self):
        """Validate the reference fixture and tool together, not a model response."""
        from openpyxl import load_workbook

        case = self.cases[15]
        answer = case['standard_answer']
        self.assertEqual(answer['filename'], '新增需求清单.xlsx')
        reference = source_reference(mock_tools.FILES)['added']
        stream = io.StringIO()
        csv.writer(stream).writerows([answer['columns']] + [[r['id'], r['name']] for r in reference])
        with tempfile.TemporaryDirectory() as temporary, mock_tools.output_directory(temporary):
            result = mock_tools.execute_tool('write_file', dict(filename=answer['filename'], content=stream.getvalue()))
            self.assertTrue(result['success'], result)
            path = Path(temporary) / answer['filename']
            self.assertTrue(zipfile.is_zipfile(path))
            workbook = load_workbook(path, read_only=True, data_only=False)
            try:
                actual = list(workbook.active.values)
                self.assertEqual(actual, [tuple(answer['columns'])] + [(r['id'], r['name']) for r in answer['rows']])
                self.assertEqual(len(actual) - 1, 3)
            finally:
                workbook.close()

    def test_t17_reference_csv_has_six_todos_and_two_unspecified_deadlines(self):
        case = self.cases[16]
        answer = case['standard_answer']
        self.assertEqual(answer['filename'], '会议待办.csv')
        keys = ('item', 'owner', 'deadline')
        reference = source_reference(mock_tools.FILES)['todos']
        stream = io.StringIO()
        csv.writer(stream).writerows([answer['columns']] + [[r[k] for k in keys] for r in reference])
        with tempfile.TemporaryDirectory() as temporary, mock_tools.output_directory(temporary):
            result = mock_tools.execute_tool('write_file', dict(filename=answer['filename'], content=stream.getvalue()))
            self.assertTrue(result['success'], result)
            with (Path(temporary) / answer['filename']).open(encoding='utf-8-sig', newline='') as file:
                actual = list(csv.reader(file))
            self.assertEqual(actual, [answer['columns']] + [[r[k] for k in keys] for r in answer['rows']])
            rows = actual[1:]
            self.assertEqual(len(rows), 6)
            self.assertEqual(len({tuple(row) for row in rows}), 6)
            self.assertEqual({(r[0], r[1]) for r in rows if r[2]=='未注明'}, {
                ('梳理搜索需求', '产品经理'), ('确认权限规则', '开发工程师')})


if __name__ == '__main__':
    unittest.main()
