"""My Trading Log 페이지를 매매일기·매매일지 DB 기준으로 동기화한다.

읽기 전용: 매매일기·매매일지 DB와 그 행 (Notion.protect로 쓰기 차단)
갱신 대상: 상단 요약 2줄, 최신 매매일기 섹션, 보유주식 표 블록, 보유주식 DB
"""
from __future__ import annotations

import os

from . import analysis
from .chart import category_totals, render_png, render_ratio, upload_png
from .holdings import Holding, Trade, build_holdings, summarize
from .notion import Notion, copy_rich, norm, plain, prop_num, prop_text, rt
from .prices import fetch_prices
from .timeutil import stamp

PAGE_ID = os.environ.get("NOTION_PAGE_ID") or "43140197388b8145bf21de6dbd68259e"
DIARY_DB = "매매일기"
TRADE_DB = "매매일지"
HOLD_DB = "보유주식"

TRADE_HEADER = ["날짜", "종목이름", "티커", "매수/매도", "수량", "단가", "분류", "사유"]
HOLD_HEADER = ["종목이름", "티커", "평가금액", "수익", "수익률", "보유수량", "매입가", "평가단가", "분류"]
CATEGORIES = ["국내종목", "국내ETF", "해외종목", "국내ETF-해외", "해외ETF"]
CAT_COLORS = ["blue", "green", "purple", "orange", "pink"]

HOLD_SCHEMA = {
    "티커": {"rich_text": {}},
    "평가금액": {"number": {"format": "won"}},
    "수익": {"number": {"format": "won"}},
    "수익률": {"number": {"format": "percent"}},
    "보유수량": {"number": {"format": "number"}},
    "매입가": {"number": {"format": "won"}},
    "평가단가": {"number": {"format": "won"}},
    "분류": {"select": {"options": [{"name": c, "color": k} for c, k in zip(CATEGORIES, CAT_COLORS)]}},
}


# ---------------- 포맷 ----------------
def won(x: float) -> str:
    return f"{x:,.0f}"


def signed_won(x: float) -> str:
    return f"{x:+,.0f}"


def qty(x: float) -> str:
    return f"{int(x)}" if float(x).is_integer() else f"{x:g}"


def text_of(block: dict) -> str:
    return plain(block.get(block["type"], {}).get("rich_text", []))


# ---------------- 페이지 구조 파악 ----------------
class Layout:
    def __init__(self, blocks: list[dict]):
        self.blocks = blocks
        self.dbs = {b["child_database"]["title"].strip(): b["id"]
                    for b in blocks if b["type"] == "child_database"}
        self.date_line = self._find("heading_3", "작성일자")
        self.total_line = self._find("heading_3", "총평가금액")
        self.diary_heading = self._find("heading_2", "매매일기")
        self.diary_table = self._table_after(self.diary_heading)
        self.hold_heading = self._find("heading_2", "보유주식")
        self.hold_table = self._table_after(self.hold_heading)
        self.ratio_heading = self._find("heading_2", "분류별 비율")
        self.ratio_image = self._after(self.ratio_heading, "image")

    def _find(self, typ: str, word: str):
        return next((b for b in self.blocks if b["type"] == typ and word in text_of(b)), None)

    def _idx(self, block) -> int:
        return next(i for i, b in enumerate(self.blocks) if b["id"] == block["id"])

    def _table_after(self, heading):
        return self._after(heading, "table")

    def _after(self, heading, typ: str):
        """제목 바로 아래 섹션에서 typ 블록을 찾는다."""
        if not heading:
            return None
        for b in self.blocks[self._idx(heading) + 1:]:
            if b["type"] == typ:
                return b
            if b["type"].startswith("heading") or b["type"] == "child_database":
                return None
        return None

    def diary_body(self) -> list[dict]:
        """매매일기 제목과 매매일지 표 사이의 본문 블록."""
        if not (self.diary_heading and self.diary_table):
            return []
        i, j = self._idx(self.diary_heading), self._idx(self.diary_table)
        return self.blocks[i + 1:j]

    def last_content_block(self):
        """데이터베이스들보다 위에 있는 마지막 블록."""
        last = None
        for b in self.blocks:
            if b["type"] == "child_database":
                break
            last = b
        return last


# ---------------- 표 블록 ----------------
def row_block(cells: list[str]) -> dict:
    return {"type": "table_row", "table_row": {"cells": [[rt(c)] if c else [] for c in cells]}}


def table_block(header: list[str], rows: list[list[str]]) -> dict:
    return {"type": "table", "table": {
        "table_width": len(header), "has_column_header": True, "has_row_header": False,
        "children": [row_block(header)] + [row_block(r) for r in rows]}}


def sync_table(n: Notion, table: dict, header: list[str], rows: list[list[str]], log=print) -> None:
    """표 블록은 그대로 두고 행 내용만 갱신(부족하면 행 추가, 남으면 행 삭제)."""
    width = table["table"]["table_width"]
    if width != len(header):
        raise RuntimeError(f"표 열 개수가 다릅니다({width}≠{len(header)}). 표를 직접 확인해 주세요.")
    existing = n.children(table["id"])
    desired = [header] + rows
    for i, cells in enumerate(desired[:len(existing)]):
        cur = [plain(c) for c in existing[i]["table_row"]["cells"]]
        if cur != cells:
            n.update_block(existing[i]["id"], row_block(cells))
    if len(desired) > len(existing):
        n.append(table["id"], [row_block(r) for r in desired[len(existing):]],
                 after=existing[-1]["id"] if existing else None)
    for extra in existing[len(desired):]:
        n.delete_block(extra["id"])
    log(f"  표 행 {len(desired) - 1}개 반영")


# ---------------- 데이터 읽기 ----------------
def read_trades(rows: list[dict]) -> list[Trade]:
    out = []
    for r in rows:
        p = r["properties"]
        out.append(Trade(
            date=prop_text(p.get("날짜")), name=prop_text(p.get("종목이름")),
            ticker=prop_text(p.get("티커")), side=prop_text(p.get("매수/매도")),
            qty=prop_num(p.get("수량")), price=prop_num(p.get("단가")),
            category=prop_text(p.get("분류")), reason=prop_text(p.get("사유")),
            created_time=r.get("created_time", ""),
            diary_ids=[norm(x["id"]) for x in (p.get("매매일기") or {}).get("relation", [])],
        ))
    return out


def latest_diary(rows: list[dict]):
    def key(r):
        p = r["properties"]
        return (prop_text(p.get("작성일")), r.get("created_time", ""))
    return max(rows, key=key) if rows else None


# ---------------- 보유주식 DB ----------------
def ensure_hold_db(n: Notion, layout: Layout, log=print) -> str:
    db_id = layout.dbs.get(HOLD_DB)
    if not db_id:
        log("보유주식 DB가 없어 새로 만듭니다.")
        db_id = n.create_db(PAGE_ID, HOLD_DB, {"Name": {"title": {}}})["id"]
    # 만든 직후(또는 매 실행) 실제 열을 확인하고 빠진 열을 채운다.
    for _ in range(2):
        props = n.get_db(db_id)["properties"]
        title_name = next(k for k, v in props.items() if v["type"] == "title")
        patch = {}
        if title_name != "종목이름":
            patch[title_name] = {"name": "종목이름"}   # 기본 제목 열 이름 변경
        for name, spec in HOLD_SCHEMA.items():
            if name not in props:
                patch[name] = spec
        if not patch:
            return db_id
        log(f"  보유주식 DB 열 보정: {', '.join(patch)}")
        n.update_db(db_id, patch)
    props = n.get_db(db_id)["properties"]
    missing = [c for c in HOLD_HEADER if c not in props]
    if missing:
        raise RuntimeError(f"보유주식 DB 열 생성 실패: {missing}")
    return db_id


def hold_props(h: Holding) -> dict:
    return {
        "종목이름": {"title": [rt(h.name)]},
        "티커": {"rich_text": [rt(h.ticker)]},
        "평가금액": {"number": round(h.value)},
        "수익": {"number": round(h.profit)},
        "수익률": {"number": round(h.profit_rate / 100, 6)},
        "보유수량": {"number": h.qty},
        "매입가": {"number": round(h.avg_price, 2)},
        "평가단가": {"number": round(h.cur_price if h.cur_price is not None else h.avg_price, 2)},
        "분류": {"select": {"name": h.category} if h.category else None},
    }


def sync_hold_db(n: Notion, db_id: str, holdings: list[Holding], log=print) -> None:
    rows = n.query_db(db_id)
    by_ticker: dict[str, dict] = {}
    for r in rows:
        t = prop_text(r["properties"].get("티커"))
        if t in by_ticker or t not in {h.ticker for h in holdings}:
            n.archive_page(r["id"])          # 매도 완료·중복 행 제거
        else:
            by_ticker[t] = r
    for h in holdings:
        if h.ticker in by_ticker:
            n.update_page(by_ticker[h.ticker]["id"], hold_props(h))
        else:
            n.create_page(db_id, hold_props(h))
    log(f"  보유주식 DB {len(holdings)}종목 반영")


# ---------------- 메인 ----------------
def run(token: str, dry_run: bool = False, log=print) -> None:
    n = Notion(token)
    layout = Layout(n.children(PAGE_ID))

    diary_db, trade_db = layout.dbs.get(DIARY_DB), layout.dbs.get(TRADE_DB)
    if not (diary_db and trade_db):
        raise RuntimeError(f"페이지에서 '{DIARY_DB}'/'{TRADE_DB}' 데이터베이스를 찾지 못했습니다: {list(layout.dbs)}")
    n.protect(diary_db, trade_db)

    diary_rows, trade_rows = n.query_db(diary_db), n.query_db(trade_db)
    n.protect(*(r["id"] for r in diary_rows + trade_rows))   # 기존 기록 수정·삭제 차단

    trades = read_trades(trade_rows)
    holdings = build_holdings(trades, log=log)
    fetch_prices(holdings, log=log)
    holdings.sort(key=lambda h: h.value, reverse=True)
    s = summarize(holdings)

    hold_rows = [[h.name, h.ticker, won(h.value), signed_won(h.profit), f"{h.profit_rate:+.2f}%",
                  qty(h.qty), won(h.avg_price),
                  won(h.cur_price if h.cur_price is not None else h.avg_price), h.category]
                 for h in holdings]
    date_text = f"🗓️ 작성일자: {stamp()}"
    total_text = (f"💰 총평가금액: {won(s['value'])}원  |  📊 총수익: {signed_won(s['profit'])}원  |  "
                  f"🚀 총수익률: {s['rate']:+.2f}%")

    diary = latest_diary(diary_rows)
    diary_trades = []
    if diary:
        did = norm(diary["id"])
        diary_trades = sorted([t for t in trades if did in t.diary_ids],
                              key=lambda t: (t.date, t.created_time))
    trade_rows_txt = [[t.date, t.name, t.ticker, t.side, qty(t.qty), won(t.price), t.category, t.reason]
                      for t in diary_trades]

    log(date_text)
    log(total_text)
    for r in hold_rows:
        log("  " + " | ".join(r))
    if dry_run:
        a = analysis.analyze(trades, log=log)
        for _, view, _, _ in analysis.SECTIONS:
            summary, tables = view(a)
            log(summary)
            for _, rows in tables:
                for r in rows:
                    log("  " + " | ".join(r))
        log("[dry-run] Notion에는 쓰지 않았습니다.")
        return

    # 1) 상단 요약 2줄
    for blk, txt in ((layout.date_line, date_text), (layout.total_line, total_text)):
        if blk:
            n.update_block(blk["id"], {"heading_3": {"rich_text": [rt(txt)]}})
        else:
            log(f"[warn] 상단 요약 줄을 찾지 못했습니다: {txt[:10]}")

    # 2) 최신 매매일기 섹션 (제목 + 본문 + 매매일지 표)
    if diary:
        sync_diary_section(n, layout, diary, trade_rows_txt, diary_db, log)
        layout = Layout(n.children(PAGE_ID))   # 블록 변경 후 다시 읽기

    # 3) 보유주식 표 블록 (기록 섹션 아래, DB들 위)
    if layout.hold_table:
        sync_table(n, layout.hold_table, HOLD_HEADER, hold_rows, log)
    else:
        log("보유주식 표 블록이 없어 새로 만듭니다.")
        new = [table_block(HOLD_HEADER, hold_rows)]
        if not layout.hold_heading:
            new.insert(0, {"type": "heading_2", "heading_2": {"rich_text": [rt("💼 보유주식")]}})
            anchor = layout.diary_table or layout.last_content_block()
        else:
            anchor = layout.hold_heading
        n.append(PAGE_ID, new, after=anchor["id"] if anchor else None)

    # 4) 분류별 비율 (보유주식 표 아래)
    sync_ratio_section(n, holdings, log, trades)

    # 5) 보유주식 DB
    hold_db = ensure_hold_db(n, layout, log)
    sync_hold_db(n, hold_db, holdings, log)

    # 6) 기말 프로젝트 추가 블록 3개 (실패해도 위 결과는 유지)
    try:
        sync_analysis(n, trades, log)
    except Exception as e:
        log(f"[warn] 추가 블록 갱신 실패: {e}")
    log("완료")


def sync_ratio_section(n: Notion, holdings: list[Holding], log=print, trades: list[Trade] | None = None) -> None:
    """차트 이미지를 mychart에 덮어쓰고, Notion 이미지 블록 링크만 바꾼다."""
    token = os.environ.get("GH_CHART_TOKEN")
    if not token:
        log("[warn] GH_CHART_TOKEN이 없어 분류별 비율 차트를 건너뜁니다.")
        return
    totals = category_totals(holdings)
    for c, v in totals:
        log(f"  {c}: {won(v)}원")
    try:
        png = render_ratio(holdings, trades) if trades else render_png(totals)
        url = upload_png(png, token)
    except Exception as e:
        log(f"[warn] 분류별 비율 차트 업로드 실패: {e}")
        return
    layout = Layout(n.children(PAGE_ID))
    image = {"type": "external", "external": {"url": url}}
    if layout.ratio_image:
        n.update_block(layout.ratio_image["id"], {"image": {"external": {"url": url}}})
        log("  분류별 비율 이미지 링크 갱신")
        return
    new = [{"type": "image", "image": image}]
    if layout.ratio_heading:
        anchor = layout.ratio_heading
    else:
        new.insert(0, {"type": "heading_2", "heading_2": {"rich_text": [rt("🥧 분류별 비율")]}})
        anchor = layout.hold_table or layout.last_content_block()
    n.append(PAGE_ID, new, after=anchor["id"] if anchor else None)
    log("  분류별 비율 섹션 새로 생성")


def sync_diary_section(n: Notion, layout: Layout, diary: dict, rows: list[list[str]],
                       diary_db: str, log=print) -> None:
    p = diary["properties"]
    date = prop_text(p.get("작성일")) or prop_text(p.get("제목"))
    # 매매일기 본문(읽기만)
    src = [b for b in n.children(diary["id"])
           if b["type"] in ("paragraph", "bulleted_list_item", "numbered_list_item", "quote")
           and plain(b[b["type"]]["rich_text"]).strip()]
    new_body = [{"type": b["type"], b["type"]: {"rich_text": copy_rich(b[b["type"]]["rich_text"])}}
                for b in src]

    heading = layout.diary_heading
    more = None
    if heading:
        more = next((r.get("href") for r in heading["heading_2"]["rich_text"] if r.get("href")), None)
    more = more or f"https://www.notion.so/{norm(diary_db)}"
    heading_rt = [rt(f"📝 매매일기 ({date})   "), rt("more", link=more)]

    if not heading:
        anchor = layout.total_line or layout.date_line
        n.append(PAGE_ID, [{"type": "heading_2", "heading_2": {"rich_text": heading_rt}}] + new_body
                 + [table_block(TRADE_HEADER, rows)], after=anchor["id"] if anchor else None)
        log("  매매일기 섹션 새로 생성")
        return

    if plain(heading["heading_2"]["rich_text"]) != plain(heading_rt) or not any(
            r.get("href") for r in heading["heading_2"]["rich_text"]):
        n.update_block(heading["id"], {"heading_2": {"rich_text": heading_rt}})

    if not layout.diary_table:
        # 표가 없으면 제목 바로 아래에 본문 + 표를 새로 만든다.
        n.append(PAGE_ID, new_body + [table_block(TRADE_HEADER, rows)], after=heading["id"])
        log("  매매일기 본문·매매일지 표 새로 생성")
        return

    old_body = layout.diary_body()
    sig = lambda bs: [(b["type"], plain(b[b["type"]].get("rich_text", []))) for b in bs]
    if sig(old_body) != [(b["type"], plain_new(b)) for b in new_body]:
        for b in old_body:
            n.delete_block(b["id"])
        if new_body:
            n.append(PAGE_ID, new_body, after=heading["id"])
        log("  매매일기 본문 갱신")

    sync_table(n, layout.diary_table, TRADE_HEADER, rows, log)


def plain_new(b: dict) -> str:
    return "".join(r["text"]["content"] for r in b[b["type"]]["rich_text"])


# ---------------- 기말 프로젝트 추가 블록 ----------------
def section_blocks(blocks: list[dict], keyword: str):
    """keyword가 들어간 heading_2부터 다음 heading_2/DB 전까지."""
    for i, b in enumerate(blocks):
        if b["type"] == "heading_2" and keyword in text_of(b):
            out = []
            for x in blocks[i + 1:]:
                if x["type"] == "heading_2" or x["type"] == "child_database":
                    break
                out.append(x)
            return b, out
    return None, []


SUMMARY_COLORS = {"호주 여행 목표": "blue_background", "내 매매 성적표": "orange_background",
                  "교수님 말대로 했다면": "green_background", "종목 진단": "purple_background"}


def summary_rich(parts) -> list[dict]:
    """[(글자, 굵게?)] → Notion rich_text. 문자열이면 그대로."""
    if isinstance(parts, str):
        return [rt(parts)]
    return [rt(t, bold=b) for t, b in parts if t]


def summary_plain(parts) -> str:
    return parts if isinstance(parts, str) else "".join(t for t, _ in parts)


def is_summary(b: dict) -> bool:
    return b["type"] == "callout" and (b["callout"].get("icon") or {}).get("emoji") == "📌"


def sync_analysis(n: Notion, trades: list[Trade], log=print) -> None:
    """블록마다: 📌 요약 콜아웃 · 차트 이미지 · 표를 갱신한다. 직접 쓴 설명 글과 토글은 건드리지 않는다."""
    a = analysis.analyze(trades, log=log)
    token = os.environ.get("GH_CHART_TOKEN")
    for keyword, view, chart, fname in analysis.SECTIONS:
        summary, tables = view(a)
        log(summary_plain(summary))
        heading, body = section_blocks(n.children(PAGE_ID), keyword)
        if not heading:
            log(f"[warn] '{keyword}' 블록 제목을 찾지 못해 건너뜁니다.")
            continue
        if not isinstance(summary, str):   # 몇 시 가격 기준인지 요약마다 표시
            summary = list(summary) + [(f"\n⏱ {stamp()} 가격 기준 · 매시 30분 자동 갱신", False)]
        payload = {"rich_text": summary_rich(summary), "icon": {"type": "emoji", "emoji": "📌"},
                   "color": SUMMARY_COLORS.get(keyword, "gray_background")}
        line = next((b for b in body if is_summary(b)), None)
        old_h3 = next((b for b in body if b["type"] == "heading_3"), None)   # 예전 한 줄 요약
        if line:
            n.update_block(line["id"], {"callout": payload})
        else:
            anchor = old_h3 or next((b for b in body if b["type"] == "callout"), None) or heading
            line = n.append(PAGE_ID, [{"type": "callout", "callout": payload}], after=anchor["id"])[0]
        if old_h3:
            n.delete_block(old_h3["id"])
        existing = [b for b in body if b["type"] == "table"]
        image0 = next((b for b in body if b["type"] == "image"), None)
        prev = image0["id"] if image0 else line["id"]   # 표는 요약 → 차트 다음에 온다
        for i, (head, rows) in enumerate(tables):   # 표가 여러 개면 순서대로, 없으면 이전 표 뒤에 추가
            if i < len(existing) and existing[i]["table"]["table_width"] == len(head):
                sync_table(n, existing[i], head, rows, log)
                prev = existing[i]["id"]
                continue
            if i < len(existing):                      # 열 구성이 바뀐 표는 새로 만든다
                n.delete_block(existing[i]["id"])
            prev = n.append(PAGE_ID, [table_block(head, rows)], after=prev)[0]["id"]
        if not token:
            log("[warn] GH_CHART_TOKEN이 없어 차트는 건너뜁니다.")
            continue
        try:
            url = upload_png(chart(a), token, fname)
        except Exception as e:
            log(f"[warn] {fname} 업로드 실패: {e}")
            continue
        image = next((b for b in body if b["type"] == "image"), None)
        if image:
            n.update_block(image["id"], {"image": {"external": {"url": url}}})
        else:
            n.append(PAGE_ID, [{"type": "image", "image": {"type": "external", "external": {"url": url}}}],
                     after=line["id"])
        log(f"  {fname} 반영")
