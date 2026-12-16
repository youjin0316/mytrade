"""가짜 Notion으로 전체 동기화 흐름을 검증한다 (네트워크 없음)."""
import itertools

import pytest

from mytrade import sync
from mytrade.notion import Notion, ReadOnlyViolation, norm

_ids = (f"id{i:04d}" for i in itertools.count())


def txt(s, href=None):
    return {"type": "text", "plain_text": s, "href": href, "annotations": {}}


def blk(typ, text=None, **extra):
    b = {"id": next(_ids), "type": typ}
    b[typ] = {"rich_text": [txt(text)]} if text is not None else {}
    b[typ].update(extra)
    return b


def to_read(b):
    """쓰기 요청 블록 → 읽기 응답 형태."""
    typ = b["type"]
    nb = {"id": next(_ids), "type": typ, typ: dict(b[typ])}
    if "rich_text" in b[typ]:
        nb[typ]["rich_text"] = [txt(r["text"]["content"], (r["text"].get("link") or {}).get("url"))
                                for r in b[typ]["rich_text"]]
    if typ == "table_row":
        nb[typ]["cells"] = [[txt(c[0]["text"]["content"])] if c else [] for c in b[typ]["cells"]]
    return nb


class FakeNotion(Notion):
    def __init__(self, store):
        self.protected = set()
        self.st = store
        self.writes = []

    def children(self, bid):
        return list(self.st["children"].get(bid, []))

    def query_db(self, db):
        return list(self.st["rows"].get(db, []))

    def get_db(self, db):
        return {"properties": self.st["schema"][db]}

    def append(self, parent, blocks, after=None):
        self._guard(parent)
        lst = self.st["children"].setdefault(parent, [])
        pos = len(lst) if after is None else next(i for i, b in enumerate(lst) if b["id"] == after) + 1
        out = []
        for b in blocks:
            nb = to_read(b)
            if b["type"] == "table":
                self.st["children"][nb["id"]] = [to_read(r) for r in b["table"]["children"]]
                del nb["table"]["children"]
            out.append(nb)
        lst[pos:pos] = out
        return out

    def _find(self, bid):
        for lst in self.st["children"].values():
            for i, b in enumerate(lst):
                if b["id"] == bid:
                    return lst, i
        raise KeyError(bid)

    def update_block(self, bid, payload):
        self._guard(bid)
        lst, i = self._find(bid)
        typ = lst[i]["type"]
        nb = to_read({"type": typ, typ: payload[typ]})
        nb["id"] = bid
        lst[i] = nb
        self.writes.append(("update_block", bid))

    def delete_block(self, bid):
        self._guard(bid)
        lst, i = self._find(bid)
        del lst[i]

    def create_db(self, parent, title, props):
        self._guard(parent)
        b = {"id": "holddb", "type": "child_database", "child_database": {"title": title}}
        self.st["children"][parent].append(b)
        self.st["schema"]["holddb"] = {k: {"type": list(v)[0]} for k, v in props.items()}
        return {"id": "holddb"}

    def update_db(self, db, patch):
        self._guard(db)
        sc = self.st["schema"][db]
        for k, v in patch.items():
            if "name" in v:
                sc[v["name"]] = sc.pop(k)
            else:
                sc[k] = {"type": list(v)[0]}

    def create_page(self, db, props):
        self._guard(db)
        self.st["rows"].setdefault(db, []).append({"id": next(_ids), "properties": _read_props(props)})

    def update_page(self, pid, props):
        self._guard(pid)
        for rows in self.st["rows"].values():
            for r in rows:
                if r["id"] == pid:
                    r["properties"] = _read_props(props)

    def archive_page(self, pid):
        self._guard(pid)
        for db, rows in self.st["rows"].items():
            self.st["rows"][db] = [r for r in rows if r["id"] != pid]


def _read_props(props):
    out = {}
    for k, v in props.items():
        typ = list(v)[0]
        val = v[typ]
        if typ in ("title", "rich_text"):
            out[k] = {"type": typ, typ: [txt(r["text"]["content"]) for r in val]}
        else:
            out[k] = {"type": typ, typ: val}
    return out


def trade(date, name, ticker, side, qty, price, cat, diary):
    return {"id": next(_ids), "created_time": date, "properties": {
        "날짜": {"type": "date", "date": {"start": date}},
        "종목이름": {"type": "title", "title": [txt(name)]},
        "티커": {"type": "rich_text", "rich_text": [txt(ticker)]},
        "매수/매도": {"type": "select", "select": {"name": side}},
        "수량": {"type": "number", "number": qty},
        "단가": {"type": "number", "number": price},
        "분류": {"type": "select", "select": {"name": cat}},
        "사유": {"type": "rich_text", "rich_text": [txt("월 정기 적립식 매수")]},
        "매매일기": {"type": "relation", "relation": [{"id": diary}]},
    }}


@pytest.fixture
def store(monkeypatch):
    P = sync.PAGE_ID
    d1, d2 = "diary0915", "diary1006"
    page = [
        blk("heading_3", "🗓️ 작성일자: 2026-12-09"),
        blk("heading_3", "💰 총평가금액: 1원  |  📊 총수익: +0원  |  🚀 총수익률: +0.00%"),
        blk("divider"),
        {"id": "dh", "type": "heading_2", "heading_2": {"rich_text": [
            txt("📝 매매일기 (2026-10-06)   "), txt("more", "https://example/more")]}},
        blk("paragraph", "옛 본문"),
        {"id": "dtable", "type": "table", "table": {"table_width": 8}},
        {"id": "diarydb", "type": "child_database", "child_database": {"title": "매매일기"}},
        {"id": "tradedb", "type": "child_database", "child_database": {"title": "매매일지"}},
    ]
    st = {"children": {P: page, "dtable": [], d2: [blk("paragraph", "10월 본문")]},
          "schema": {}, "rows": {
              "diarydb": [
                  {"id": d1, "created_time": "1", "properties": {"작성일": {"type": "date", "date": {"start": "2026-09-15"}}}},
                  {"id": d2, "created_time": "2", "properties": {"작성일": {"type": "date", "date": {"start": "2026-10-06"}}}},
              ],
              "tradedb": [
                  trade("2026-09-01", "TIGER 200", "102110", "매수", 5, 113089, "국내ETF", d1),
                  trade("2026-09-01", "삼성전자우", "005935", "매수", 5, 194980, "국내종목", d1),
                  trade("2026-10-06", "TIGER 200", "102110", "매수", 2, 111885, "국내ETF", d2),
              ]}}
    fake = FakeNotion(st)
    monkeypatch.setattr(sync, "Notion", lambda token: fake)

    def prices(hs, log=print):
        for h in hs:
            h.cur_price = {"102110": 120000, "005935": 190000}[h.ticker]
    monkeypatch.setattr(sync, "fetch_prices", prices)
    monkeypatch.setenv("GH_CHART_TOKEN", "x")
    counter = itertools.count()
    monkeypatch.setattr(sync, "upload_png", lambda png, tok, path="c.png": f"https://raw/{path}?t={next(counter)}")
    monkeypatch.setattr(sync, "render_png", lambda totals: b"png")
    return st, fake


def page_texts(st):
    out = []
    for b in st["children"][sync.PAGE_ID]:
        if b["type"] == "child_database":
            out.append("DB:" + b["child_database"]["title"])
        elif b["type"] == "table":
            out.append(f"TABLE{b['table']['table_width']}")
        elif b["type"] == "image":
            out.append("IMAGE:" + b["image"]["external"]["url"])
        elif "rich_text" in b[b["type"]]:
            out.append("".join(r["plain_text"] for r in b[b["type"]]["rich_text"]))
        else:
            out.append(b["type"])
    return out


def test_full_sync_and_idempotent(store):
    st, fake = store
    sync.run("tok", log=lambda *a: None)
    t = page_texts(st)
    assert t[0].startswith("🗓️ 작성일자: ") and "(KST)" in t[0]
    # 102110: 7주 × 120,000 = 840,000 / 매입 788,215 ; 005935: 950,000 / 974,900
    assert "총평가금액: 1,790,000원" in t[1] and "총수익: +25,885원" in t[1]
    assert t[3] == "📝 매매일기 (2026-10-06)   more"
    assert t[4] == "10월 본문"
    assert t[5:] == ["TABLE8", "💼 보유주식", "TABLE9", "🥧 분류별 비율", "IMAGE:https://raw/c.png?t=0",
                     "DB:매매일기", "DB:매매일지", "DB:보유주식"]
    hold_table = next(b for b in st["children"][sync.PAGE_ID] if b["type"] == "table" and b["table"]["table_width"] == 9)
    rows = [[c[0]["plain_text"] if c else "" for c in r["table_row"]["cells"]]
            for r in st["children"][hold_table["id"]]]
    assert rows[0] == sync.HOLD_HEADER
    assert rows[1][:2] == ["삼성전자우", "005935"] and rows[2][5] == "7"
    # 보유주식 DB: 제목 열이 종목이름으로 바뀌고 열 전부 존재
    assert set(sync.HOLD_HEADER) <= set(st["schema"]["holddb"]) and "Name" not in st["schema"]["holddb"]
    assert len(st["rows"]["holddb"]) == 2

    # 두 번째 실행: 표 블록 id 유지(행만 갱신)
    tid = hold_table["id"]
    st["rows"]["tradedb"].append(trade("2026-11-01", "삼성전자우", "005935", "매도", 5, 200000, "국내종목", "diary1006"))
    sync.run("tok", log=lambda *a: None)
    assert any(b["id"] == tid for b in st["children"][sync.PAGE_ID])
    assert len(st["children"][tid]) == 2          # 헤더 + TIGER 200
    assert len(st["rows"]["holddb"]) == 1
    t2 = page_texts(st)
    assert t2.count("💼 보유주식") == 1 and t2.count("🥧 분류별 비율") == 1
    assert "IMAGE:https://raw/c.png?t=1" in t2 and len([x for x in t2 if x.startswith("IMAGE")]) == 1


def test_protected_records_cannot_be_written(store):
    st, fake = store
    sync.run("tok", log=lambda *a: None)
    for target in ["tradedb", "diarydb", st["rows"]["tradedb"][0]["id"], "diary1006"]:
        with pytest.raises(ReadOnlyViolation):
            fake.update_page(target, {})


def test_category_totals_excludes_zero():
    from mytrade.chart import category_totals
    from mytrade.holdings import Holding
    hs = [Holding("A", "1", 2, 100, "국내ETF", 150), Holding("B", "2", 1, 100, "국내ETF", 50),
          Holding("C", "3", 3, 10, "해외ETF", 0)]
    assert category_totals(hs) == [("국내ETF", 350)]
