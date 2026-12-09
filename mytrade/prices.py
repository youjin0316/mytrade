"""FinanceDataReader로 최신 가격 조회."""
from __future__ import annotations

from datetime import timedelta

from .timeutil import now_kst

OVERSEAS = {"해외종목", "해외ETF"}


def _last_close(symbol: str) -> float | None:
    import FinanceDataReader as fdr  # pip: finance-datareader

    start = (now_kst() - timedelta(days=14)).strftime("%Y-%m-%d")
    df = fdr.DataReader(symbol, start)
    if df is None or df.empty or "Close" not in df:
        return None
    close = df["Close"].dropna()
    return float(close.iloc[-1]) if not close.empty else None


def fetch_prices(holdings, log=print) -> None:
    """각 Holding.cur_price(원화 기준 평가단가)를 채운다.

    해외종목/해외ETF는 달러 가격 × USD/KRW 환율로 원화 환산한다.
    조회 실패 시 cur_price는 None으로 두고(→ 매입가로 평가) 경고만 남긴다.
    """
    usdkrw = None
    for h in holdings:
        try:
            price = _last_close(h.ticker)
            if price is not None and h.category in OVERSEAS:
                if usdkrw is None:
                    usdkrw = _last_close("USD/KRW")
                price = price * usdkrw if usdkrw else None
            h.cur_price = price
            if price is None:
                log(f"[warn] 가격 없음: {h.name}({h.ticker}) → 매입가로 평가")
        except Exception as e:  # 네트워크/심볼 오류
            log(f"[warn] 가격 조회 실패: {h.name}({h.ticker}): {e} → 매입가로 평가")
            h.cur_price = None
