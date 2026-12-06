"""离线工具验收：使用临时目录，不读取密钥、不调用 API。"""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from openpyxl import load_workbook

from tools import mock_tools as tools


class MockToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "mock_files"
        self.patcher = patch.object(tools, "OUTPUT_DIR", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_search_and_read_sources(self) -> None:
        self.assertIn("PRD_v2.docx", tools.search_files("PRD")["files"])
        self.assertIn("R15 异常操作提示", tools.read_file("PRD_v2.docx")["content"])

    def test_path_escape_is_rejected(self) -> None:
        for filename in ("../escape.txt", "..\\escape.txt", "/escape.txt", "C:\\escape.txt",
                         "sub/file.txt", "file.txt:stream", "..", "CON.txt", "bad.txt."):
            with self.subTest(filename=filename):
                self.assertFalse(tools.write_file(filename, "bad")["success"])
                self.assertFalse(tools.append_file(filename, "bad")["success"])
                self.assertFalse(tools.read_file(filename)["success"])
        self.assertFalse((Path(self.temporary.name) / "escape.txt").exists())

    def test_write_refuses_overwrite_and_preserves_bytes(self) -> None:
        self.assertTrue(tools.write_file("note.txt", "原始内容")["success"])
        before = (self.root / "note.txt").read_bytes()
        self.assertFalse(tools.write_file("note.txt", "替换内容")["success"])
        self.assertEqual((self.root / "note.txt").read_bytes(), before)

    def test_append_preserves_original_bytes(self) -> None:
        tools.write_file("note.txt", "原始内容\r\n")
        before = (self.root / "note.txt").read_bytes()
        self.assertTrue(tools.append_file("note.txt", "进度更新")["success"])
        self.assertEqual((self.root / "note.txt").read_bytes(), before + "\n进度更新".encode())

    def test_append_does_not_create_missing_file(self) -> None:
        self.root.mkdir()
        self.assertFalse(tools.append_file("missing.txt", "内容")["success"])
        self.assertFalse((self.root / "missing.txt").exists())

    def test_initialize_preserves_existing_log(self) -> None:
        self.assertIn("模拟", tools.INITIAL_LOG)
        self.assertTrue(tools.initialize_mock_files()["created"])
        self.assertEqual(tools.read_file("project_log.txt")["content"], tools.INITIAL_LOG)
        tools.append_file("project_log.txt", "后续进度")
        before = (self.root / "project_log.txt").read_bytes()
        self.assertFalse(tools.initialize_mock_files()["created"])
        self.assertEqual((self.root / "project_log.txt").read_bytes(), before)

    def test_xlsx_is_real_workbook_with_correct_cells(self) -> None:
        content = "需求编号,需求名称\nR13,批量导出\nR14,高级搜索筛选\nR15,异常操作提示"
        self.assertTrue(tools.write_file("requirements.xlsx", content)["success"])
        path = self.root / "requirements.xlsx"
        self.assertTrue(zipfile.is_zipfile(path))
        workbook = load_workbook(path)
        try:
            self.assertEqual(list(workbook.active.values), [
                ("需求编号", "需求名称"), ("R13", "批量导出"),
                ("R14", "高级搜索筛选"), ("R15", "异常操作提示"),
            ])
        finally:
            workbook.close()
        self.assertIn("高级搜索筛选", tools.read_file(path.name)["content"])
        self.assertFalse(tools.write_file(path.name, "overwrite")["success"])

    def test_xlsx_formula_like_content_is_literal_text(self) -> None:
        self.assertTrue(tools.write_file("literal.xlsx", "内容\n=1+1")["success"])
        workbook = load_workbook(self.root / "literal.xlsx")
        try:
            self.assertEqual(workbook.active["A2"].value, "=1+1")
            self.assertEqual(workbook.active["A2"].data_type, "s")
        finally:
            workbook.close()

    def test_append_xlsx_is_rejected_without_damage(self) -> None:
        tools.write_file("table.xlsx", "列名\n值")
        before = (self.root / "table.xlsx").read_bytes()
        self.assertFalse(tools.append_file("table.xlsx", "bad")["success"])
        self.assertEqual((self.root / "table.xlsx").read_bytes(), before)

    def test_csv_roundtrip_and_generated_file_search(self) -> None:
        self.assertTrue(tools.write_file("todo.csv", "事项,负责人\n原型,产品经理")["success"])
        self.assertEqual(tools.read_file("todo.csv")["content"], "事项,负责人\n原型,产品经理")
        self.assertIn("todo.csv", tools.search_files("原型")["files"])

    def test_arguments_and_tool_whitelist(self) -> None:
        for name, arguments in (
            ("run_code", {}), ("read_file", {}), ("read_file", []),
            ("read_file", {"filename": "PRD_v2.docx", "extra": True}),
            ("write_file", {"filename": "note.txt", "content": 123}),
            ("search_files", {"keyword": None}),
        ):
            with self.subTest(name=name, arguments=arguments):
                self.assertFalse(tools.execute_tool(name, arguments)["success"])

    def test_missing_file_is_reported(self) -> None:
        self.assertEqual(tools.search_files("不存在的项目文档.docx")["files"], [])
        self.assertFalse(tools.read_file("不存在的项目文档.docx")["success"])

    def test_source_names_and_unsupported_extensions_are_rejected(self) -> None:
        self.assertFalse(tools.write_file("用户反馈.xlsx", "bad")["success"])
        self.assertFalse(tools.write_file("script.py", "bad")["success"])

    def test_output_works_from_another_working_directory(self) -> None:
        previous = Path.cwd()
        try:
            os.chdir(self.temporary.name)
            self.assertTrue(tools.write_file("note.txt", "内容")["success"])
            self.assertTrue((self.root / "note.txt").exists())
        finally:
            os.chdir(previous)

    def test_existing_symlink_is_rejected(self) -> None:
        self.root.mkdir()
        outside = Path(self.temporary.name) / "outside.txt"
        outside.write_text("原始内容", encoding="utf-8")
        try:
            (self.root / "link.txt").symlink_to(outside)
        except OSError:
            self.skipTest("当前 Windows 用户没有创建符号链接的权限")
        self.assertFalse(tools.append_file("link.txt", "bad")["success"])
        self.assertFalse(tools.read_file("link.txt")["success"])
        self.assertEqual(outside.read_text(encoding="utf-8"), "原始内容")

    def test_hardlink_is_rejected_without_changing_outside_file(self) -> None:
        self.root.mkdir()
        outside = Path(self.temporary.name) / "outside.txt"
        outside.write_text("原始内容", encoding="utf-8")
        os.link(outside, self.root / "link.txt")
        for name, arguments in (
            ("read_file", {"filename": "link.txt"}),
            ("write_file", {"filename": "link.txt", "content": "bad"}),
            ("append_file", {"filename": "link.txt", "content": "bad"}),
        ):
            with self.subTest(name=name):
                self.assertFalse(tools.execute_tool(name, arguments)["success"])
        self.assertNotIn("link.txt", tools.search_files("原始内容")["files"])
        self.assertEqual(outside.read_text(encoding="utf-8"), "原始内容")

    @unittest.skipUnless(os.name == "nt", "Windows 目录联接测试")
    def test_junction_and_output_root_junction_are_rejected(self) -> None:
        import _winapi

        self.root.mkdir()
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        sentinel = outside / "sentinel.txt"
        sentinel.write_text("KEEP", encoding="utf-8")
        junction = self.root / "link.txt"
        _winapi.CreateJunction(str(outside), str(junction))
        self.addCleanup(junction.rmdir)
        for name, arguments in (
            ("read_file", {"filename": "link.txt"}),
            ("write_file", {"filename": "link.txt", "content": "bad"}),
            ("append_file", {"filename": "link.txt", "content": "bad"}),
        ):
            self.assertFalse(tools.execute_tool(name, arguments)["success"])
        root_link = Path(self.temporary.name) / "root_link"
        _winapi.CreateJunction(str(outside), str(root_link))
        self.addCleanup(root_link.rmdir)
        with tools.output_directory(root_link):
            self.assertFalse(tools.write_file("sentinel.txt", "bad")["success"])
            self.assertFalse(tools.append_file("sentinel.txt", "bad")["success"])
            self.assertFalse(tools.read_file("sentinel.txt")["success"])
            self.assertFalse(tools.initialize_mock_files()["success"])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP")
        self.assertFalse((outside / "project_log.txt").exists())

    def test_default_output_is_anchored_to_project(self) -> None:
        default = self.patcher.temp_original
        self.assertEqual(default, Path(tools.__file__).resolve().parents[1] / "results" / "mock_files")
        previous = Path.cwd()
        try:
            os.chdir(self.temporary.name)
            with patch.object(tools, "OUTPUT_DIR", default):
                self.assertEqual(tools._output_root(), default)
        finally:
            os.chdir(previous)

    def test_append_missing_file_does_not_create_directory(self) -> None:
        self.assertFalse(tools.append_file("missing.csv", "bad")["success"])
        self.assertFalse(self.root.exists())

    def test_append_csv_preserves_original_bytes(self) -> None:
        self.assertTrue(tools.write_file("table.csv", "编号,名称\nR13,批量导出")["success"])
        path = self.root / "table.csv"
        before = path.read_bytes()
        self.assertTrue(tools.append_file("table.csv", "R14,高级搜索筛选")["success"])
        self.assertEqual(path.read_bytes(), before + "\nR14,高级搜索筛选".encode("utf-8"))

    def test_xlsx_tab_separated_cells(self) -> None:
        self.assertTrue(tools.write_file("tab.xlsx", "编号\t名称\nR13\t批量导出")["success"])
        workbook = load_workbook(self.root / "tab.xlsx")
        try:
            self.assertEqual(list(workbook.active.values), [("编号", "名称"), ("R13", "批量导出")])
        finally:
            workbook.close()

    def test_all_argument_types_are_checked_without_writing(self) -> None:
        for invalid in (None, 123, True, [], {}):
            for name, arguments in (
                ("search_files", {"keyword": invalid}),
                ("read_file", {"filename": invalid}),
                ("write_file", {"filename": invalid, "content": "bad"}),
                ("append_file", {"filename": invalid, "content": "bad"}),
                ("write_file", {"filename": "note.txt", "content": invalid}),
                ("append_file", {"filename": "note.txt", "content": invalid}),
            ):
                with self.subTest(name=name, arguments=arguments):
                    self.assertFalse(tools.execute_tool(name, arguments)["success"])
            self.assertFalse(tools.execute_tool(invalid, {})["success"])
            self.assertFalse(tools.execute_tool("read_file", invalid)["success"])
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
