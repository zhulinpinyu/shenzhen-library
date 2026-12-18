import argparse
import importlib.util
import re
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("szlib", ROOT / "scripts" / "szlib.py")
szlib = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(szlib)


SEARCH_DOC = {
    "id": "10951576",
    "recordid": 7009485,
    "recordid_other": "ignored",
    "ptitle": "三体",
    "u_title": "三体=The three-body problem:图像小说/刘慈欣原著",
    "author": "刘慈欣",
    "publisher": "译林出版社",
    "publishyear": "2025",
    "isbn": "9787575302807",
    "callno": "J228.2/5690",
    "cover_path": "https://example.test/cover.jpg",
}


class RecordIdTests(unittest.TestCase):
    def test_numeric_record_id(self):
        self.assertEqual(szlib.parse_record_id(" 7009485 "), 7009485)

    def test_detail_url_record_id(self):
        url = (
            "https://www.szlib.org.cn/opac/searchDetail"
            "?tablename=bibliosm&recordid=7076872"
        )
        self.assertEqual(szlib.parse_record_id(url), 7076872)

    def test_rejects_non_record_id(self):
        with self.assertRaises(ValueError):
            szlib.parse_record_id("abc")
        with self.assertRaises(ValueError):
            szlib.parse_record_id("0")


class SearchTests(unittest.TestCase):
    def test_build_params_maps_paging_and_years(self):
        params = szlib.build_search_params(
            " 三体 ",
            "title",
            "044005",
            5,
            2,
            2020,
            2026,
        )
        self.assertEqual(params["v_value"], "三体")
        self.assertEqual(params["library"], "044005")
        self.assertEqual(params["pageNum"], 5)
        self.assertEqual(params["v_page"], 2)
        self.assertEqual(params["v_tablearray"], "bibliosm")
        self.assertEqual(params["v_startpubyear"], 2020)
        self.assertEqual(params["v_endpubyear"], 2026)

    def test_build_params_rejects_inverted_years(self):
        with self.assertRaises(ValueError):
            szlib.build_search_params(
                "三体", "title", "all", 10, 1, 2026, 2020
            )

    def test_normalize_search_uses_recordid(self):
        result = szlib.normalize_search_doc(SEARCH_DOC)
        self.assertEqual(result["record_id"], 7009485)
        self.assertEqual(result["title"], "三体")
        self.assertEqual(result["isbn"], "9787575302807")
        self.assertEqual(
            result["detail_url"],
            "https://www.szlib.org.cn/opac/searchDetail"
            "?tablename=bibliosm&recordid=7009485",
        )

    def test_normalize_search_falls_back_to_f_author(self):
        result = szlib.normalize_search_doc(
            {"recordid": 1, "ptitle": "书", "f_author": ["甲", "乙"]}
        )
        self.assertEqual(result["author"], "甲；乙")

    def test_cmd_search_shape(self):
        args = argparse.Namespace(
            query="三体",
            field="title",
            library="all",
            limit=2,
            page=1,
            from_year=None,
            to_year=None,
        )
        with patch.object(
            szlib,
            "opac_get",
            return_value={"data": {"numFound": 3, "docs": [SEARCH_DOC]}},
        ):
            result = szlib.cmd_search(args)
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["total"], 3)
        self.assertTrue(result["has_more"])


class DetailTests(unittest.TestCase):
    def test_normalize_detail(self):
        raw = {
            "title": "A &amp; B",
            "author": "作者",
            "publish": "北京:某出版社,2020",
            "publishyear": "北京:某出版社,2020",
            "callno": "I247.5/1",
            "classno": "I247.5",
            "page": "300页",
            "price": "CNY 50.00",
            "series": "丛书",
            "subject": "小说",
            "abstract": "简介 &amp; 摘要",
            "isbn": "978-7-0000-0000-0",
            "img": "https://example.test/detail.jpg",
            "isPreloan": "true",
            "isSTZPreloan": False,
        }
        result = szlib.normalize_detail(raw, 123)
        self.assertEqual(result["title"], "A & B")
        self.assertEqual(result["year"], "2020")
        self.assertEqual(result["summary"], "简介 & 摘要")
        self.assertTrue(result["preloan"])
        self.assertFalse(result["stz_preloan"])

    def test_normalize_detail_rejects_empty_record(self):
        with self.assertRaises(szlib.SzlibError):
            szlib.normalize_detail({"title": "", "isbn": ""}, 123)

    def test_parse_year_takes_last_year(self):
        self.assertEqual(szlib.parse_year("北京:出版社,2020"), "2020")
        self.assertEqual(szlib.parse_year("无年份"), "")


class HoldingsTests(unittest.TestCase):
    def setUp(self):
        self.raw = {
            "CanLoanBook": [
                {
                    "serviceaddr": "044008",
                    "serviceaddrnotes": "福田区图书馆",
                    "recordList": [
                        {
                            "barcode": "b1",
                            "callno": "C1",
                            "local": "外借室",
                        }
                    ],
                },
                {
                    "serviceaddr": "044010",
                    "serviceaddrnotes": "罗湖区图书馆",
                    "recordList": [
                        {
                            "barcode": "b2",
                            "callno": "C2",
                            "local": "借阅区",
                        }
                    ],
                },
            ],
            "OnlyReadBook": [
                {
                    "serviceaddr": "044006",
                    "serviceaddrnotes": "南山区图书馆",
                    "recordList": [
                        {
                            "barcode": "b3",
                            "callno": "C3",
                            "local": "特藏馆",
                        }
                    ],
                }
            ],
        }

    def test_counts_loanable_and_reading_only(self):
        result = szlib.normalize_holdings(self.raw, 1)
        self.assertEqual(result["summary"]["loanable_items"], 2)
        self.assertEqual(result["summary"]["reading_only_items"], 1)
        self.assertEqual(result["summary"]["libraries"], 3)
        self.assertEqual(result["holdings"][0]["status"], "loanable")
        self.assertEqual(result["holdings"][-1]["status"], "reading_only")
        self.assertNotIn("note", result)

    def test_filters_by_library_code(self):
        result = szlib.normalize_holdings(self.raw, 1, "044008")
        self.assertEqual(result["summary"]["loanable_items"], 1)
        self.assertEqual(result["summary"]["reading_only_items"], 0)
        self.assertEqual(result["summary"]["libraries"], 1)
        self.assertEqual(
            result["holdings"][0]["library_code"], "044008"
        )

    def test_empty_result_has_caution(self):
        result = szlib.normalize_holdings({}, 1)
        self.assertEqual(result["holdings"], [])
        self.assertIn("不要据此断言", result["note"])


class LibraryTests(unittest.TestCase):
    def test_normalize_library(self):
        result = szlib.normalize_library(
            {
                "notes": "深圳图书馆（中心馆）",
                "code": "044005",
                "district": "福田区",
                "addr": "深圳市福田区福中一路2001号",
                "Coordinate": "22.5,114.0",
                "PreLoan": "false",
                "ServiceTime": "9:00-21:00",
                "sitType": "1",
                "status": "1",
                "phone": "82841200",
            }
        )
        self.assertEqual(result["code"], "044005")
        self.assertEqual(result["site_type"], "1")
        self.assertTrue(result["active"])
        self.assertFalse(result["preloan"])

    def test_filters_district_and_keyword(self):
        libraries = [
            {
                "code": "044005",
                "name": "深圳图书馆（中心馆）",
                "district": "福田区",
                "address": "深圳市福田区福中一路2001号",
                "phone": "82841200",
                "active": True,
            },
            {
                "code": "044006",
                "name": "南山区图书馆",
                "district": "南山区",
                "address": "南山区常兴路176号",
                "phone": "",
                "active": True,
            },
            {
                "code": "X1",
                "name": "旧服务点",
                "district": "福田区",
                "address": "福田区某处",
                "phone": "",
                "active": False,
            },
        ]
        by_district = szlib.filter_libraries(
            libraries, district="福田", keyword="", active_only=True
        )
        self.assertEqual([item["code"] for item in by_district], ["044005"])
        by_keyword = szlib.filter_libraries(
            libraries, district="", keyword="常兴", active_only=False
        )
        self.assertEqual([item["code"] for item in by_keyword], ["044006"])

    def test_shenzhen_district_is_a_noop(self):
        libraries = [
            {
                "code": "044005",
                "name": "深圳图书馆（中心馆）",
                "district": "福田区",
                "address": "福田区",
                "phone": "",
                "active": True,
            }
        ]
        result = szlib.filter_libraries(
            libraries, district="深圳市", keyword="", active_only=False
        )
        self.assertEqual(len(result), 1)


class SkillMetadataTests(unittest.TestCase):
    def test_frontmatter_has_standard_fields(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        frontmatter = text.split("---", 2)[1]
        name = re.search(r"^name:\s*(.+)$", frontmatter, re.M)
        description = re.search(r"^description:\s*(.+)$", frontmatter, re.M)
        self.assertIsNotNone(name)
        self.assertIsNotNone(description)
        self.assertEqual(name.group(1).strip(), "shenzhen-library")
        self.assertRegex(
            name.group(1).strip(), r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
        )
        self.assertGreater(len(description.group(1).strip()), 0)
        self.assertLessEqual(len(description.group(1).strip()), 1024)


if __name__ == "__main__":
    unittest.main()
