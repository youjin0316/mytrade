"""기말 프로젝트 추가 블록 계산·노션 반영 테스트 (가짜 가격, 네트워크 없음)."""
from datetime import date

import pandas as pd

from mytrade import analysis as A
from mytrade import sync
from mytrade.holdings import Trade

DAYS = pd.bdate_range("2026-04-01", "2026-12-15")
FLAT = {"AAA": 100, "BBB": 200, "102110": 1000, "360750": 1000, "367380": 1000, "KS200": 500,
        "USD/KRW": 1400, "AUDKRW=X": 1000}


def loader(px):
    def f(sym, start):
        if sym not in px:
            raise ValueError(sym)
        v = px[sym]
        return pd.Series(v if isinstance(v, list) else [v] * len(DAYS), index=DAYS)
    return f


def trades():
    return [Trade("2026-04-14", "에이", "AAA", "매수", 2, 100, "국내종목"),
            Trade("2026-04-20", "에이", "AAA", "매도", 1, 150, "국내종목"),
            Trade("2026-05-07", "비", "BBB", "매도", 1, 210, "국내종목"),   # 당일 매매: 입력 순서가 거꾸로여도
            Trade("2026-05-07", "비", "BBB", "매수", 1, 200, "국내종목")]


def test_reports_realized_unrealized_and_after_sell():
    px = dict(FLAT, AAA=80)
    a = A.analyze(trades(), A.PriceBook(date(2026, 4, 14), loader(px)), today=date(2026, 12, 16))
    r = {x.ticker: x for x in a["reports"]}
    assert r["AAA"].realized == 50 and r["AAA"].held_qty == 1
    assert r["AAA"].unrealized == -20 and r["AAA"].total == 30
    assert r["AAA"].after_sell == 80 - 150          # 판 뒤 70원 떨어짐
    assert r["BBB"].held_qty == 0 and r["BBB"].realized == 10   # 매수 먼저 처리
    assert r["AAA"].if_held == 80 * 2 - 200


def test_equity_matches_seed_plus_pnl():
    px = dict(FLAT, AAA=80)
    a = A.analyze(trades(), A.PriceBook(date(2026, 4, 14), loader(px)), today=date(2026, 12, 16))
    pnl = sum(x.total for x in a["reports"])
    assert round(a["mine"][-1]) == A.SEED + pnl


def test_professor_monthly_433():
    a = A.analyze(trades(), A.PriceBook(date(2026, 4, 14), loader(FLAT)), today=date(2026, 12, 16))
    assert [x["times"] for x in a["plan"]] == [9, 9, 9]            # 4월~12월 매달
    assert [round(x["qty"]) for x in a["plan"]] == [400, 300, 300]  # 가격 1000원 고정 → 4:3:3
    assert round(a["prof"][-1]) == A.SEED   # 가격이 그대로면 원금 그대로


def test_rules_and_views():
    a = A.analyze(trades(), A.PriceBook(date(2026, 4, 14), loader(dict(FLAT, AAA=80))), today=date(2026, 12, 16))
    rules = {r[0]: r for r in a["rules"]}
    assert rules["수익 실현 매도 금지"][3] == "수익 실현 매도 2번" and rules["수익 실현 매도 금지"][4] == "❌"
    assert rules["수익 실현 매도 금지"][5]            # 못 지킨 규칙엔 이유가 붙는다
    assert A.flex_level(1_600_000).startswith("💎") and A.flex_level(600_000).startswith("fl…ex")
    assert rules["3대 지수 ETF 중심 (4:3:3)"][2] == "지수 ETF 100%" and rules["3대 지수 ETF 중심 (4:3:3)"][4] == "❌"
    for _, view, chart, _ in A.SECTIONS:
        summary, tables = view(a)
        assert summary and all(len(r) == len(head) for head, rows in tables for r in rows)
        assert chart(a)[:4] == b"\x89PNG"


def test_sync_analysis_updates_sections(monkeypatch):
    from tests.test_sync import FakeNotion, blk
    P = sync.PAGE_ID
    page = [blk("heading_2", "✈️ 호주 여행 목표"), blk("paragraph", "왜 만들었나"), blk("heading_3", "옛 요약"),
            {"id": "t1", "type": "table", "table": {"table_width": 3}},
            blk("heading_2", "📊 내 매매 성적표"), blk("heading_3", "옛 요약"),
            {"id": "t2", "type": "table", "table": {"table_width": 9}},
            blk("heading_2", "📚 교수님 말대로 했다면?"), blk("heading_3", "옛 요약"),
            {"id": "t3", "type": "table", "table": {"table_width": 4}},   # 예전 4열 → 새 표로 교체돼야 함
            {"id": "db", "type": "child_database", "child_database": {"title": "매매일기"}}]
    fake = FakeNotion({"children": {P: page, "t1": [], "t2": [], "t3": []}, "schema": {}, "rows": {}})
    real = A.analyze
    monkeypatch.setattr(A, "analyze", lambda tr, log=print: real(
        tr, A.PriceBook(date(2026, 4, 14), loader(dict(FLAT, AAA=80))), today=date(2026, 12, 16)))
    monkeypatch.setenv("GH_CHART_TOKEN", "x")
    monkeypatch.setattr(sync, "upload_png", lambda png, tok, path: f"https://raw/{path}")
    for _ in range(2):   # 두 번 돌려도 이미지·표가 늘어나지 않아야 함
        sync.sync_analysis(fake, trades(), log=lambda *a: None)
    types = [b["type"] for b in fake.st["children"][P]]
    assert types.count("image") == 3 and types.count("table") == 5   # 호주 2개 + 성적표 1개 + 교수님 2개
    trip = [b for b in fake.st["children"][P] if b["type"] == "table"][1]
    assert len(fake.st["children"][trip["id"]]) == 1 + len(A.WISHLIST)
    pins = [b for b in fake.st["children"][P] if b["type"] == "callout"]
    assert len(pins) == 3 and not any(b["type"] == "heading_3" for b in fake.st["children"][P])
    assert "D-57" in "".join(r["plain_text"] for r in pins[0]["callout"]["rich_text"])
    assert len(fake.st["children"]["t2"]) == 1 + 2 + 1   # 헤더 + 종목 2 + 합계


def test_diagnose_leader_conditions():
    days = pd.bdate_range("2025-10-01", "2026-12-15")
    n = len(days)
    up = [100 + i for i in range(n)]                     # 꾸준히 오른 종목 → 4조건 모두 통과
    down = [400 - i for i in range(n)]                   # 꾸준히 내린 종목 → 모두 탈락
    flat_idx = [500.0] * n

    def ld(sym, start):
        data = {"UP1": up, "DN1": down, "KS200": flat_idx}
        if sym not in data:
            raise ValueError(sym)
        return pd.Series(data[sym], index=days)

    tr = [Trade("2026-04-14", "오름", "UP1", "매수", 1, 200, "국내종목"),
          Trade("2026-04-14", "내림", "DN1", "매수", 1, 300, "국내종목")]
    reps = A.stock_reports(tr, A.PriceBook(date(2026, 4, 14), ld))
    ds = {x["name"]: x for x in A.diagnose(reps, date(2026, 12, 16), loader=ld)}
    assert all(ds["오름"][c] for c in ("c1", "c2", "c3", "c4"))
    assert not any(ds["내림"][c] for c in ("c1", "c2", "c3", "c4"))
    assert A.stop_label(ds["내림"]["gap"]).startswith("🔴")      # 지수는 그대로인데 -10% 넘게 하락
    assert A.stop_label(ds["오름"]["gap"]).startswith("🟢")
    summary, tables = A.diag_view({"diag": list(ds.values())})
    head, rows = tables[0]
    assert head[2:] == ["오름", "내림"] and all(len(r) == 4 for r in rows)
    assert "정리 대상 내림" in "".join(t for t, _ in summary) and "4/4" in rows[5][2] and "손절" in rows[0][0]
