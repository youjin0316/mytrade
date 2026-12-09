from mytrade.holdings import Trade, build_holdings, summarize


def T(date, side, qty, price, ticker="A", name="종목A"):
    return Trade(date, name, ticker, side, qty, price, "국내ETF")


def test_buy_weighted_average():
    hs = build_holdings([T("2026-09-01", "매수", 5, 113089), T("2026-10-06", "매수", 2, 111885)])
    assert len(hs) == 1
    h = hs[0]
    assert h.qty == 7
    assert round(h.avg_price, 4) == round((5 * 113089 + 2 * 111885) / 7, 4)


def test_sell_keeps_avg_and_removes_at_zero():
    hs = build_holdings([T("2026-09-01", "매수", 10, 100), T("2026-09-02", "매수", 10, 200),
                         T("2026-09-03", "매도", 5, 999)])
    assert hs[0].qty == 15 and hs[0].avg_price == 150
    hs = build_holdings([T("2026-09-01", "매수", 3, 100), T("2026-09-03", "매도", 3, 120)])
    assert hs == []


def test_order_by_date_not_input_order():
    hs = build_holdings([T("2026-09-03", "매도", 3, 120), T("2026-09-01", "매수", 5, 100)])
    assert hs[0].qty == 2


def test_summary():
    hs = build_holdings([T("2026-09-01", "매수", 10, 100, "A"), T("2026-09-01", "매수", 5, 200, "B")])
    hs[0].cur_price, hs[1].cur_price = 110, 180
    s = summarize(hs)
    assert s["cost"] == 2000 and s["value"] == 2000 and s["profit"] == 0
    assert hs[0].profit == 100 and round(hs[0].profit_rate, 2) == 10.0
    assert hs[1].profit == -100 and round(hs[1].profit_rate, 2) == -10.0
