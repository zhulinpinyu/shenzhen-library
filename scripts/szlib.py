#!/usr/bin/env python3
"""Search the Shenzhen Library OPAC and inspect live book holdings.

This tool uses the library's public JSON endpoints. It needs no account,
Cookie, or API key, and only requires the Python standard library.
"""

from __future__ import annotations

import argparse
import html
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

__version__ = "1.0.0"

OPAC_BASE = "https://www.szlib.org.cn/api/opacservice"
LIBRARY_LIST_URL = "https://www.szlib.org.cn/m/peripheLibrary/getSelfLibList.jsp"
SEARCH_FIELDS = ("title", "author", "isbn", "publisher", "subject", "all")
SIT_TYPES = "1,2,3"

DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 100
DEFAULT_LIBRARY_LIMIT = 20
MAX_LIBRARY_LIMIT = 200
DEFAULT_SUGGEST_LIMIT = 10
MAX_SUGGEST_LIMIT = 50

TIMEOUT_SECONDS = 25
MAX_RETRIES = 2
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Safari/537.36"
)


class SzlibError(RuntimeError):
    """Raised when the public service cannot satisfy a request."""


def clean(value: Any) -> str:
    """Return a trimmed, HTML-unescaped string for an API field."""
    if value is None:
        return ""
    return html.unescape(str(value)).strip()


def as_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def parse_record_id(value: str) -> int:
    """Accept a numeric record id or a copied OPAC detail URL."""
    raw = str(value).strip()
    if raw.isdigit():
        record_id = int(raw)
    else:
        match = re.search(r"[?&]recordid=(\d+)", raw)
        if not match:
            raise ValueError(
                "record_id 必须是数字，或包含 recordid=... 的详情页 URL。"
            )
        record_id = int(match.group(1))
    if record_id <= 0:
        raise ValueError("record_id 必须是正整数。")
    return record_id


def detail_url(record_id: Optional[int]) -> str:
    if not record_id:
        return ""
    return (
        "https://www.szlib.org.cn/opac/searchDetail"
        f"?tablename=bibliosm&recordid={record_id}"
    )


def _request_json(
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    form: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Any:
    """GET (or POST a form) and decode one JSON response with brief retries."""
    target = url
    if params:
        target = url + "?" + urllib.parse.urlencode(
            {key: value for key, value in params.items() if value is not None}
        )

    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
        "User-Agent": USER_AGENT,
    }
    if extra_headers:
        headers.update(extra_headers)

    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    last_error = ""
    for attempt in range(MAX_RETRIES + 1):
        request = urllib.request.Request(
            target,
            data=body,
            headers=headers,
            method="POST" if body is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                snippet = raw[:200].decode("utf-8", "replace")
                raise SzlibError(f"接口返回了非 JSON 内容：{snippet!r}") from exc
        except urllib.error.HTTPError as exc:
            response_body = exc.read()[:300].decode("utf-8", "replace")
            last_error = f"HTTP {exc.code}: {response_body or exc.reason}"
            if exc.code not in {429, 500, 502, 503, 504} or attempt == MAX_RETRIES:
                raise SzlibError(f"请求失败（{last_error}）") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(getattr(exc, "reason", exc))
            if attempt == MAX_RETRIES:
                raise SzlibError(f"网络请求失败：{last_error}") from exc
        time.sleep(0.8 * (attempt + 1))

    raise SzlibError(f"网络请求失败：{last_error}")


def opac_get(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    payload = _request_json(
        f"{OPAC_BASE}/{endpoint}",
        params=params,
        extra_headers={"Referer": "https://www.szlib.org.cn/opac/"},
    )
    if not isinstance(payload, dict):
        raise SzlibError("接口响应结构异常：期望 JSON 对象。")
    if payload.get("success") in (False, "false"):
        raise SzlibError(clean(payload.get("message")) or "接口返回失败。")
    return payload


def _validate_common(field: str, library: str) -> None:
    if field not in SEARCH_FIELDS:
        raise ValueError(
            "field 只能是 " + "、".join(SEARCH_FIELDS) + "。"
        )
    if not clean(library):
        raise ValueError("library 不能为空；搜索全部馆用 all。")


def _validate_years(from_year: Optional[int], to_year: Optional[int]) -> None:
    for label, value in (("from_year", from_year), ("to_year", to_year)):
        if value is not None and not (1000 <= value <= 2999):
            raise ValueError(f"{label} 必须是四位年份。")
    if from_year is not None and to_year is not None and from_year > to_year:
        raise ValueError("from_year 不能晚于 to_year。")


def build_search_params(
    query: str,
    field: str,
    library: str,
    limit: int,
    page: int,
    from_year: Optional[int],
    to_year: Optional[int],
) -> Dict[str, Any]:
    if not clean(query):
        raise ValueError("搜索词不能为空。")
    _validate_common(field, library)
    if not (1 <= limit <= MAX_SEARCH_LIMIT):
        raise ValueError(f"limit 必须在 1 到 {MAX_SEARCH_LIMIT} 之间。")
    if page < 1:
        raise ValueError("page 必须大于等于 1。")
    _validate_years(from_year, to_year)

    params: Dict[str, Any] = {
        "v_index": field,
        "v_value": clean(query),
        "library": clean(library),
        "v_tablearray": "bibliosm",
        "sortfield": "ptitle",
        "sorttype": "desc",
        "pageNum": limit,
        "v_page": page,
    }
    if from_year is not None:
        params["v_startpubyear"] = from_year
    if to_year is not None:
        params["v_endpubyear"] = to_year
    return params


def normalize_search_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    record_id = as_int(doc.get("recordid"))
    title = clean(doc.get("ptitle")) or clean(doc.get("u_title"))
    full_title = clean(doc.get("u_title")) or title
    author = clean(doc.get("author"))
    if not author and isinstance(doc.get("f_author"), list):
        author = "；".join(
            item for item in (clean(part) for part in doc["f_author"]) if item
        )
    return {
        "record_id": record_id,
        "title": title,
        "full_title": full_title,
        "author": author,
        "publisher": clean(doc.get("publisher")),
        "year": clean(doc.get("publishyear")),
        "isbn": clean(doc.get("isbn")) or clean(doc.get("u_isbn")),
        "call_number": clean(doc.get("callno")),
        "cover_url": clean(doc.get("cover_path")),
        "detail_url": detail_url(record_id),
    }


def normalize_detail(raw: Dict[str, Any], record_id: int) -> Dict[str, Any]:
    title = clean(raw.get("title"))
    isbn = clean(raw.get("isbn"))
    if not title and not isbn:
        raise SzlibError(
            f"未找到 record_id={record_id} 的书目；"
            "请确认它是搜索结果中的 record_id（不是 id）。"
        )

    publication = clean(raw.get("publish"))
    year = parse_year(publication)
    if not year:
        fallback_year = clean(raw.get("publishyear"))
        if re.fullmatch(r"\d{4}", fallback_year):
            year = fallback_year

    return {
        "title": title,
        "author": clean(raw.get("author")),
        "publication": publication,
        "year": year,
        "isbn": isbn,
        "call_number": clean(raw.get("callno")),
        "class_number": clean(raw.get("classno")),
        "pages": clean(raw.get("page")),
        "price": clean(raw.get("price")),
        "series": clean(raw.get("series")),
        "subject": clean(raw.get("subject")),
        "summary": clean(raw.get("abstract")) or clean(raw.get("abstracts")),
        "cover_url": clean(raw.get("img")),
        "preloan": as_bool(raw.get("isPreloan")),
        "stz_preloan": as_bool(raw.get("isSTZPreloan")),
        "detail_url": detail_url(record_id),
    }


def parse_year(text: str) -> str:
    matches = re.findall(r"(?<!\d)((?:1\d{3}|20\d{2}))(?!\d)", text)
    return matches[-1] if matches else ""


def normalize_holdings(
    raw: Dict[str, Any],
    record_id: int,
    library_filter: str = "all",
) -> Dict[str, Any]:
    groups: List[Dict[str, Any]] = []
    status_sources: Sequence[Tuple[str, str]] = (
        ("CanLoanBook", "loanable"),
        ("OnlyReadBook", "reading_only"),
    )
    normalized_filter = clean(library_filter) or "all"

    for key, status in status_sources:
        for group in raw.get(key) or []:
            if not isinstance(group, dict):
                continue
            code = clean(group.get("serviceaddr")) or clean(group.get("name"))
            name = clean(group.get("serviceaddrnotes")) or clean(group.get("name"))
            if (
                normalized_filter.lower() != "all"
                and code.lower() != normalized_filter.lower()
            ):
                continue

            items = []
            for item in group.get("recordList") or []:
                if not isinstance(item, dict):
                    continue
                normalized_item = {
                    "barcode": clean(item.get("barcode")),
                    "call_number": clean(item.get("callno")),
                    "location": clean(item.get("local")),
                }
                if any(normalized_item.values()):
                    items.append(normalized_item)
            if not items:
                continue

            groups.append(
                {
                    "library_code": code,
                    "library_name": name,
                    "status": status,
                    "items": items,
                }
            )

    loanable_items = sum(
        len(group["items"]) for group in groups if group["status"] == "loanable"
    )
    reading_only_items = sum(
        len(group["items"]) for group in groups if group["status"] == "reading_only"
    )
    library_count = len(
        {
            group["library_code"] or group["library_name"]
            for group in groups
            if group["library_code"] or group["library_name"]
        }
    )

    result: Dict[str, Any] = {
        "ok": True,
        "record_id": record_id,
        "library_filter": normalized_filter,
        "summary": {
            "loanable_items": loanable_items,
            "reading_only_items": reading_only_items,
            "libraries": library_count,
        },
        "holdings": groups,
    }
    if not groups:
        result["note"] = (
            "馆藏接口未返回可外借或仅阅览副本；可能当前全部借出，"
            "也可能该记录没有馆藏。不要据此断言馆内从未收藏此书。"
        )
    return result


def normalize_library(raw: Dict[str, Any]) -> Dict[str, Any]:
    name = clean(raw.get("notes"))
    status = clean(raw.get("status"))
    return {
        "code": clean(raw.get("code")),
        "name": name,
        "district": clean(raw.get("district")),
        "address": clean(raw.get("addr")),
        "site_type": clean(raw.get("sitType")),
        "status": status,
        "active": status == "1",
        "phone": clean(raw.get("phone")),
        "hours": clean(raw.get("ServiceTime")),
        "coordinates": clean(raw.get("Coordinate")),
        "preloan": as_bool(raw.get("PreLoan")),
    }


def fetch_libraries() -> List[Dict[str, Any]]:
    payload = _request_json(
        LIBRARY_LIST_URL,
        form={
            "sitType": SIT_TYPES,
            "district": "",
            "rand": f"{random.random():.16f}",
            "keyword": "",
        },
        extra_headers={
            "Origin": "https://www.szlib.org.cn",
            "Referer": (
                "https://www.szlib.org.cn/m/peripheLibrary/"
                "index.html?backbutton=1"
            ),
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    if not isinstance(payload, dict):
        raise SzlibError("图书馆列表接口响应结构异常。")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise SzlibError("图书馆列表接口响应缺少 data。")
    raw_libraries = data.get("ServiceAddrList")
    if not isinstance(raw_libraries, list):
        raise SzlibError("图书馆列表接口响应缺少 ServiceAddrList。")
    return [
        normalize_library(item) for item in raw_libraries if isinstance(item, dict)
    ]


def filter_libraries(
    libraries: List[Dict[str, Any]],
    *,
    district: str,
    keyword: str,
    active_only: bool,
) -> List[Dict[str, Any]]:
    target_district = clean(district).casefold()
    target_keyword = clean(keyword).casefold()
    if target_district in {"深圳", "深圳市"}:
        target_district = ""

    filtered = []
    for library in libraries:
        if active_only and not library["active"]:
            continue
        if target_district:
            library_district = library["district"].casefold()
            if not library_district or not (
                target_district in library_district
                or library_district in target_district
            ):
                continue
        if target_keyword:
            haystack = " ".join(
                [
                    library["name"],
                    library["address"],
                    library["district"],
                    library["code"],
                    library["phone"],
                ]
            ).casefold()
            if target_keyword not in haystack:
                continue
        filtered.append(library)
    return filtered


def cmd_search(args: argparse.Namespace) -> Dict[str, Any]:
    params = build_search_params(
        args.query,
        args.field,
        args.library,
        args.limit,
        args.page,
        args.from_year,
        args.to_year,
    )
    payload = opac_get("getQueryResult", params)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise SzlibError("搜索结果响应缺少 data。")
    docs = data.get("docs") or []
    if not isinstance(docs, list):
        raise SzlibError("搜索结果响应缺少 docs 列表。")
    results = [
        normalize_search_doc(doc) for doc in docs if isinstance(doc, dict)
    ]
    total = as_int(data.get("numFound")) or 0
    return {
        "ok": True,
        "query": {
            "field": args.field,
            "value": clean(args.query),
            "library": clean(args.library),
            "page": args.page,
            "page_size": args.limit,
            "from_year": args.from_year,
            "to_year": args.to_year,
        },
        "total": total,
        "count": len(results),
        "has_more": args.page * args.limit < total,
        "results": results,
    }


def cmd_book(args: argparse.Namespace) -> Dict[str, Any]:
    record_id = parse_record_id(args.record)
    payload = opac_get(
        "getBookDetail",
        {"metaId": record_id, "metaTable": "bibliosm", "client_id": "t1"},
    )
    return {
        "ok": True,
        "record_id": record_id,
        "book": normalize_detail(payload, record_id),
    }


def cmd_holdings(args: argparse.Namespace) -> Dict[str, Any]:
    record_id = parse_record_id(args.record)
    library_filter = clean(args.library) or "all"
    payload = opac_get(
        "getpreholding",
        {
            "metaTable": "bibliosm",
            "metaId": record_id,
            "library": "all",
            "client_id": "t1",
        },
    )
    return normalize_holdings(payload, record_id, library_filter)


def cmd_libraries(args: argparse.Namespace) -> Dict[str, Any]:
    if not (1 <= args.limit <= MAX_LIBRARY_LIMIT):
        raise ValueError(f"limit 必须在 1 到 {MAX_LIBRARY_LIMIT} 之间。")
    libraries = fetch_libraries()
    filtered = filter_libraries(
        libraries,
        district=args.district,
        keyword=args.keyword,
        active_only=args.active_only,
    )
    total = len(filtered)
    return {
        "ok": True,
        "filters": {
            "district": clean(args.district),
            "keyword": clean(args.keyword),
            "active_only": args.active_only,
        },
        "total": total,
        "count": min(total, args.limit),
        "has_more": total > args.limit,
        "libraries": filtered[: args.limit],
    }


def cmd_suggest(args: argparse.Namespace) -> Dict[str, Any]:
    _validate_common(args.field, args.library)
    if not clean(args.prefix):
        raise ValueError("prefix 不能为空。")
    if not (1 <= args.limit <= MAX_SUGGEST_LIMIT):
        raise ValueError(f"limit 必须在 1 到 {MAX_SUGGEST_LIMIT} 之间。")
    payload = opac_get(
        "getAutoComplete",
        {
            "v_index": args.field,
            "v_value": clean(args.prefix),
            "library": clean(args.library),
            "v_tablearray": "bibliosm",
            "sortfield": "ptitle",
            "sorttype": "desc",
            "v_page": 1,
            "pageNum": args.limit,
        },
    )
    data = payload.get("data")
    if not isinstance(data, list):
        raise SzlibError("自动提示响应缺少 data 列表。")
    suggestions = [
        {
            "value": clean(item.get("value")),
            "title": clean(item.get("u_title")),
            "detail_url": clean(item.get("bookURL")),
            "cover_url": clean(item.get("cover_path")),
        }
        for item in data
        if isinstance(item, dict)
    ]
    return {
        "ok": True,
        "query": {
            "field": args.field,
            "value": clean(args.prefix),
            "library": clean(args.library),
        },
        "count": len(suggestions),
        "suggestions": suggestions,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="szlib.py",
        description="深圳图书馆 OPAC 图书检索与馆藏查询（输出 JSON，无需账号）。",
        epilog=(
            "示例：\n"
            '  python3 scripts/szlib.py search "三体" --field title --limit 5\n'
            "  python3 scripts/szlib.py book 7009485\n"
            "  python3 scripts/szlib.py holdings 7009485\n"
            "  python3 scripts/szlib.py libraries --district 南山区\n"
            '  python3 scripts/szlib.py suggest "模型" --limit 5\n'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    search = subparsers.add_parser("search", help="搜索书目")
    search.add_argument("query", help="搜索词")
    search.add_argument(
        "--field",
        choices=SEARCH_FIELDS,
        default="title",
        help="搜索字段，默认 title",
    )
    search.add_argument(
        "--library",
        default="all",
        help="馆代码（如 044005）或 all，默认 all",
    )
    search.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_SEARCH_LIMIT,
        help=f"每页条数（pageNum），默认 {DEFAULT_SEARCH_LIMIT}，最大 {MAX_SEARCH_LIMIT}",
    )
    search.add_argument(
        "--page", type=int, default=1, help="页码（v_page，从 1 开始），默认 1"
    )
    search.add_argument("--from-year", type=int, help="起始出版年，如 2020")
    search.add_argument("--to-year", type=int, help="结束出版年，如 2026")
    search.set_defaults(func=cmd_search)

    book = subparsers.add_parser("book", help="查看书目详情")
    book.add_argument("record", help="record_id 或详情页 URL")
    book.set_defaults(func=cmd_book)

    holdings = subparsers.add_parser("holdings", help="查看当前可借/仅阅览馆藏")
    holdings.add_argument("record", help="record_id 或详情页 URL")
    holdings.add_argument(
        "--library",
        default="all",
        help="按馆代码在本地过滤（如 044005），默认 all",
    )
    holdings.set_defaults(func=cmd_holdings)

    libraries = subparsers.add_parser("libraries", help="查询图书馆地址与开放时间")
    libraries.add_argument("--district", default="", help="行政区，如 南山区")
    libraries.add_argument(
        "--keyword", default="", help="按名称、地址、馆代码或电话过滤"
    )
    libraries.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIBRARY_LIMIT,
        help=f"返回条数，默认 {DEFAULT_LIBRARY_LIMIT}，最大 {MAX_LIBRARY_LIMIT}",
    )
    libraries.add_argument(
        "--active-only",
        action="store_true",
        help="只返回接口标记为启用（status=1）的馆点",
    )
    libraries.set_defaults(func=cmd_libraries)

    suggest = subparsers.add_parser("suggest", help="搜索自动提示")
    suggest.add_argument("prefix", help="输入前缀")
    suggest.add_argument(
        "--field",
        choices=SEARCH_FIELDS,
        default="title",
        help="提示字段，默认 title",
    )
    suggest.add_argument("--library", default="all", help="馆代码或 all")
    suggest.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_SUGGEST_LIMIT,
        help=f"返回条数，默认 {DEFAULT_SUGGEST_LIMIT}，最大 {MAX_SUGGEST_LIMIT}",
    )
    suggest.set_defaults(func=cmd_suggest)

    return parser


def _configure_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except (SzlibError, ValueError) as exc:
        error = {
            "ok": False,
            "error": {"type": type(exc).__name__, "message": str(exc)},
        }
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
