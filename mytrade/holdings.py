"""매매일지 → 보유주식 계산 (순수 로직, 외부 의존성 없음)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass
class Trade:
    date: str            # YYYY-MM-DD
    name: str
    ticker: str
    side: str            # "매수" | "매도"
    qty: float
    price: float
    category: str = ""
    reason: str = ""
    created_time: str = ""   # 같은 날짜 내 정렬용
    diary_ids: list[str] = field(default_factory=list)


@dataclass
class Holding:
    name: str
    ticker: str
    qty: float
    avg_price: float     # 매입가 (1주당, 수량 가중평균)
    category: str = ""
    cur_price: float | None = None   # 평가단가

    @property
    def cost(self) -> float:
        return self.avg_price * self.qty

    @property
    def value(self) -> float:
        p = self.cur_price if self.cur_price is not None else self.avg_price
        return p * self.qty

    @property
    def profit(self) -> float:
        return self.value - self.cost

    @property
    def profit_rate(self) -> float:
        return self.profit / self.cost * 100 if self.cost else 0.0


def order_trades(trades: Iterable[Trade]) -> list[Trade]:
    """날짜순 정렬. 같은 날짜에 사고판 경우(당일 매매)는 매수를 먼저 둔다."""
    return sorted(trades, key=lambda t: (t.date or "", 0 if t.side == "매수" else 1, t.created_time or ""))


def build_holdings(trades: Iterable[Trade], log=print) -> list[Holding]:
    """매매일지 전체를 날짜순으로 재생해 보유주식을 계산한다.

    - 매수: 기존 종목이면 수량 합산 + 매입가 수량 가중평균, 신규면 추가
    - 매도: 수량만 차감(매입가 불변), 0 이하가 되면 제거
    """
    book: dict[str, Holding] = {}
    ordered = order_trades(trades)
    for t in ordered:
        key = (t.ticker or t.name).strip()
        if not key or t.qty <= 0:
            log(f"[skip] 수량/티커 없음: {t}")
            continue
        h = book.get(key)
        if t.side == "매수":
            if h is None:
                book[key] = Holding(t.name, t.ticker, t.qty, t.price, t.category)
            else:
                total = h.qty + t.qty
                h.avg_price = (h.avg_price * h.qty + t.price * t.qty) / total
                h.qty = total
                h.name = t.name or h.name
                h.category = t.category or h.category
        elif t.side == "매도":
            if h is None:
                log(f"[warn] 보유하지 않은 종목 매도 무시: {t.name} {t.date}")
                continue
            if t.qty > h.qty + 1e-9:
                log(f"[warn] 보유수량 초과 매도({t.name} {t.date}): {t.qty} > {h.qty}")
            h.qty -= t.qty
            if h.qty <= 1e-9:
                del book[key]
        else:
            log(f"[skip] 매수/매도 구분 없음: {t}")
    return list(book.values())


def summarize(holdings: list[Holding]) -> dict:
    value = sum(h.value for h in holdings)
    cost = sum(h.cost for h in holdings)
    profit = value - cost
    rate = profit / cost * 100 if cost else 0.0
    return {"value": value, "cost": cost, "profit": profit, "rate": rate}
