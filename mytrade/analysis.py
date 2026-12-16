"""기말 프로젝트 추가 블록 3개 — 계산 · 차트 · Notion 반영.

  ① ✈️ 호주 여행 목표     : 목표 금액 대비 지금 내 돈, D-day, 교수님 방식이었다면?
  ② 📊 내 매매 성적표     : 종목별 실현/평가 손익, 보유일수, "내가 팔면 오른다" 검증
  ③ 📚 교수님 말대로 했다면? : 같은 날 같은 돈을 3대 지수 ETF(4:3:3)에 넣고 안 팔았다면 + 규칙 체크

계산은 매매일지 DB(읽기 전용)와 FinanceDataReader 가격만 사용한다.
수수료·세금은 빼고 계산한다(토스 화면 금액과 몇 만 원 차이가 날 수 있음).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .holdings import Trade, order_trades
from .timeutil import now_kst, stamp

# ---------------- 나의 설정 ----------------
SEED = 1_000_000                    # 처음 넣은 돈(시드)
TRIP_GOAL = 1_500_000               # 호주 가서 '놀 돈' 목표 (항공·숙소는 이미 결제 완료)
TRIP_START = date(2027, 2, 11)      # 호주 출발
TRIP_END = date(2027, 2, 18)
TRIP_DAYS = (TRIP_END - TRIP_START).days + 1
AUD_SYMBOLS = ["AUDKRW=X", "AUD/KRW"]   # 호주달러 환율 (야후 기호 먼저 시도)
# 호주에서 하고 싶은 것 (호주달러, 2026년 12월 기준 평균·정가. 실제 가격은 가게·날짜마다 다름)
WISHLIST = [("☕ 매일 아침 플랫화이트", 5, "잔"),            # 시드니 평균 약 A$4.95 (SmallFlatWhite, 2026.11)
            ("🍫 팀탐 한 봉지 (200g)", 6, "봉지"),           # 울워스 정가 A$6
            ("🥑 카페 브런치", 28, "번"),                    # 시드니 브런치 보통 A$28
            ("🐨 코알라 보고 캥거루 밥 주기", 63, "번"),       # 론파인 코알라 보호구역 성인 A$63
            ("🐾 쿼카랑 셀카 찍으러 섬 가기", 87.5, "번")]     # 로트네스트 섬 왕복 배+입장료 A$87.50

# FLEX 등급 (놀 돈 기준)
FLEX_LEVELS = [(1_500_000, "💎 F L E X 💎"), (1_200_000, "✨ Flex ✨"), (900_000, "flex"), (0, "fl…ex 🥲")]


def flex_level(krw: float) -> str:
    return next(name for floor, name in FLEX_LEVELS if krw >= floor)


# 교수님 규칙을 못 지킨 이유 (내 한 학기)
REASONS = [
    "랩실에서 들리는 건 반도체 얘기뿐. 지루한 지수 ETF보다 아는 이름에 손이 갔다",
    "시험기간엔 지하 과방에서 밤샘, 방학엔 창문 없는 회로설계 랩실. 오늘이 며칠인지도 몰랐다",
    "시뮬 돌려놓고 토스 열면 +2%. 커피값 벌었다고 바로 팔았다",
    "파란불 보기 싫어서 앱을 안 열었다. 안 보면 안 떨어진 거니까",
    "'반도체 대장주니까 괜찮겠지.' 전공 버프를 너무 믿었다",
    "호주 하나만 보고 버텼다. 숫자는 무서워서 안 봤다",
]
DEPOSIT_RATE = 0.03                 # 비교용 예금 금리(연)

# 교수님 포트폴리오 (11주차 4.4: 코스피200 40%, S&P500 30%, 나스닥100 30%)
PROF = [("TIGER 200", "102110", 0.40),
        ("TIGER 미국S&P500", "360750", 0.30),
        ("ACE 미국나스닥100", "367380", 0.30)]
SHORT = {"102110": "코스피200", "360750": "S&P500", "367380": "나스닥100"}
# 3대 지수를 따라가는 ETF (S&P500 환헤지형 포함)
INDEX_ETFS = {"102110", "069500", "360750", "448290", "367380", "133690", "379800"}
KOSPI200 = "KS200"
OVERSEAS = {"해외종목", "해외ETF"}

C_UP, C_DOWN, C_ME, C_PROF, C_DEP, C_GOAL = "#E5484D", "#3E63DD", "#F76B15", "#30A46C", "#8B8D98", "#1C2024"


def d(s: str) -> date:
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


# ---------------- 가격 ----------------
class PriceBook:
    """종목별 일별 종가(원화). 해외 종목은 달러 가격 × 환율."""

    def __init__(self, start: date, loader=None, log=print):
        self.start, self.log = start, log
        self.loader = loader or self._fdr
        self.cache: dict[str, object] = {}
        self._fx = None

    @staticmethod
    def _fdr(symbol: str, start: date):
        import FinanceDataReader as fdr
        df = fdr.DataReader(symbol, start.strftime("%Y-%m-%d"))
        return None if df is None or df.empty else df["Close"].dropna()

    def _load(self, symbol: str):
        if symbol not in self.cache:
            try:
                s = self.loader(symbol, self.start - timedelta(days=10))
                if s is not None:
                    s.index = [x.date() if hasattr(x, "date") else x for x in s.index]
                self.cache[symbol] = s
            except Exception as e:
                self.log(f"[warn] 가격 기록 조회 실패 {symbol}: {e}")
                self.cache[symbol] = None
        return self.cache[symbol]

    def series(self, ticker: str, category: str = ""):
        s = self._load(ticker)
        if s is None or category not in OVERSEAS:
            return s
        fx = self._load("USD/KRW")
        if fx is None:
            return None
        fx = fx.reindex(sorted(set(fx.index) | set(s.index))).ffill()
        return (s * fx.reindex(s.index)).dropna()

    def on(self, ticker: str, day: date, category: str = "") -> float | None:
        """day 당일(없으면 그 전 마지막 거래일) 종가."""
        s = self.series(ticker, category)
        if s is None:
            return None
        s = s[[i <= day for i in s.index]]
        return float(s.iloc[-1]) if len(s) else None

    def last(self, ticker: str, category: str = "") -> float | None:
        s = self.series(ticker, category)
        return float(s.iloc[-1]) if s is not None and len(s) else None


# ---------------- ② 종목별 성적표 ----------------
@dataclass
class StockReport:
    name: str
    ticker: str
    category: str
    first_buy: date
    last_sell: date | None
    buy_qty: float = 0
    buy_amount: float = 0          # 산 돈 합계
    sold_qty: float = 0
    sell_amount: float = 0         # 판 돈 합계
    realized: float = 0            # 실현손익 (평균단가 기준)
    held_qty: float = 0
    avg_price: float = 0
    cur_price: float | None = None
    after_sell: float | None = None   # 판 뒤 지금까지 가격 변화 × 판 수량 (+면 판 뒤 오름)

    @property
    def unrealized(self) -> float:
        p = self.cur_price if self.cur_price is not None else self.avg_price
        return (p - self.avg_price) * self.held_qty

    @property
    def total(self) -> float:
        return self.realized + self.unrealized

    @property
    def rate(self) -> float:
        return self.total / self.buy_amount * 100 if self.buy_amount else 0.0

    @property
    def status(self) -> str:
        return "보유 중" if self.held_qty > 0 else "매도 완료"

    def hold_days(self, today: date) -> int:
        return ((self.last_sell if self.held_qty == 0 and self.last_sell else today) - self.first_buy).days

    @property
    def if_held(self) -> float | None:
        """하나도 안 팔고 지금까지 들고 있었다면 손익."""
        if self.cur_price is None:
            return None
        return self.cur_price * self.buy_qty - self.buy_amount


def stock_reports(trades: list[Trade], prices: PriceBook) -> list[StockReport]:
    book: dict[str, StockReport] = {}
    for t in order_trades(trades):
        key = t.ticker or t.name
        r = book.get(key)
        if r is None:
            r = book[key] = StockReport(t.name, t.ticker, t.category, d(t.date), None)
        if t.side == "매수":
            r.avg_price = (r.avg_price * r.held_qty + t.price * t.qty) / (r.held_qty + t.qty)
            r.held_qty += t.qty
            r.buy_qty += t.qty
            r.buy_amount += t.price * t.qty
        elif t.side == "매도":
            q = min(t.qty, r.held_qty)
            r.realized += (t.price - r.avg_price) * q
            r.held_qty -= q
            r.sold_qty += q
            r.sell_amount += t.price * q
            r.last_sell = d(t.date)
    for r in book.values():
        r.cur_price = prices.last(r.ticker, r.category)
        if r.cur_price is not None and r.sold_qty:
            r.after_sell = r.cur_price * r.sold_qty - r.sell_amount
    return sorted(book.values(), key=lambda r: r.first_buy)


# ---------------- ③ 내 계좌 vs 교수님 방식 (일별) ----------------
def trading_days(prices: PriceBook, start: date, end: date) -> list[date]:
    s = prices.series(PROF[0][1])
    if s is None:
        s = prices.series(KOSPI200)
    days = [x for x in (s.index if s is not None else []) if start <= x <= end]
    return days or [start, end]


def my_equity(trades: list[Trade], prices: PriceBook, days: list[date]) -> list[float]:
    """매일 (시드 - 산 돈 + 판 돈) + 들고 있는 주식 평가금액."""
    ordered = order_trades(trades)
    out = []
    for day in days:
        cash, pos, last_px, cat = SEED, {}, {}, {}
        for t in ordered:
            if d(t.date) > day:
                break
            k = t.ticker or t.name
            sign = 1 if t.side == "매수" else -1
            pos[k] = pos.get(k, 0) + sign * t.qty
            cash -= sign * t.qty * t.price
            last_px[k], cat[k] = t.price, t.category
        value = 0.0
        for k, q in pos.items():
            if q > 0:
                p = prices.on(k, day, cat[k])
                value += q * (p if p is not None else last_px[k])
        out.append(cash + value)
    return out


def buy_days(prices: PriceBook, start: date, today: date) -> list[date]:
    """첫 매매일부터 매달 첫 거래일 (교수님 방식의 '매달 같은 때 매수')."""
    days = trading_days(prices, start, today)
    out, seen = [], set()
    for x in days:
        if (x.year, x.month) not in seen:
            seen.add((x.year, x.month))
            out.append(x)
    return out


def professor_plan(prices: PriceBook, start: date, today: date | None = None) -> list[dict]:
    """시드 100만 원을 첫 매매일부터 매달 똑같이 나눠 4:3:3으로 적립식 매수, 안 팔기.
    토스처럼 소수점(0.01주)까지 살 수 있다고 보고 남는 돈 없이 계산한다."""
    today = today or now_kst().date()
    months = buy_days(prices, start, today)
    monthly = SEED / len(months)
    plan = []
    for name, tk, w in PROF:
        lots = []
        for day in months:
            p = prices.on(tk, day)
            if p:
                lots.append((day, monthly * w / p, p))
        qty = sum(q for _, q, _ in lots)
        cost = monthly * w * len(lots)
        plan.append({"name": name, "ticker": tk, "weight": w, "lots": lots, "qty": qty, "cost": cost,
                     "avg_price": cost / qty if qty else None, "cur_price": prices.last(tk),
                     "monthly": monthly * w, "times": len(lots)})
    return plan


def professor_equity(plan: list[dict], prices: PriceBook, days: list[date]) -> list[float]:
    """매일 (아직 안 넣은 시드) + 지금까지 산 ETF 평가금액."""
    out = []
    for day in days:
        invested = value = 0.0
        for x in plan:
            for bday, q, p in x["lots"]:
                if bday <= day:
                    invested += q * p
                    value += q * (prices.on(x["ticker"], day) or p)
        out.append(SEED - invested + value)
    return out


def deposit_equity(days: list[date]) -> list[float]:
    return [SEED * (1 + DEPOSIT_RATE * (x - days[0]).days / 365) for x in days]


# ---------------- ③ 교수님 규칙 체크 ----------------
def rule_checks(trades: list[Trade], reports: list[StockReport], prices: PriceBook,
                today: date, my_now: float, plan: list[dict] | None = None,
                prof_now: float | None = None) -> list[list[str]]:
    """[규칙, 강의, 교수님 방식, 내 기록, 나 ✅/❌]"""
    buys = [t for t in trades if t.side == "매수"]
    sells = [t for t in trades if t.side == "매도"]
    total_buy = sum(t.qty * t.price for t in buys) or 1
    idx_ratio = sum(t.qty * t.price for t in buys if t.ticker in INDEX_ETFS) / total_buy * 100

    first = min(d(t.date) for t in trades)
    months_all = (today.year - first.year) * 12 + today.month - first.month + 1
    months_buy = len({t.date[:7] for t in buys})
    profit_sells = sum(1 for t in sells if t.price > _avg_before(trades, t))

    k_now = prices.last(KOSPI200)
    cut_targets = []
    for r in reports:
        if r.held_qty > 0 and r.cur_price:
            k0 = prices.on(KOSPI200, r.first_buy)
            idx_ret = (k_now / k0 - 1) * 100 if (k_now and k0) else 0.0
            gap = round((r.cur_price / r.avg_price - 1) * 100 - idx_ret, 1)
            if gap <= -10:
                cut_targets.append(f"{r.name} 지수대비 {gap:+.1f}%p")

    held = [r for r in reports if r.held_qty > 0]
    held_value = sum((r.cur_price or r.avg_price) * r.held_qty for r in held) or 1
    top = max(held, key=lambda r: (r.cur_price or r.avg_price) * r.held_qty, default=None)
    top_w = ((top.cur_price or top.avg_price) * top.held_qty / held_value * 100) if top else 0

    months_held = max((today - first).days, 1) / 30.4
    target = ((1.10) ** (months_held / 12) - 1) * 100          # 연 10%를 이 기간으로 환산한 목표
    my_ret = (my_now / SEED - 1) * 100
    plan = plan or []
    pv = [x["qty"] * (x["cur_price"] or x["avg_price"] or 0) for x in plan]
    p_top = max(pv) / sum(pv) * 100 if pv and sum(pv) else 0
    p_ret = (prof_now / SEED - 1) * 100 if prof_now else None
    times = plan[0]["times"] if plan else 0
    ok = lambda b: "✅" if b else "❌"
    rows = [
        ["3대 지수 ETF 중심 (4:3:3)", "11·14주차", "지수 ETF 100%", f"산 돈 중 지수 ETF {idx_ratio:.1f}%", ok(idx_ratio >= 50)],
        ["매달 꾸준히 적립식", "10주차", f"{months_all}개월 동안 매달 {won(SEED / max(times, 1))}원씩 {times}번",
         f"{months_all}개월 중 {months_buy}개월만 매수",
         ok(months_buy >= months_all * 0.8)],
        ["수익 실현 매도 금지", "14주차", "매도 0번", f"수익 실현 매도 {profit_sells}번", ok(profit_sells == 0)],
        ["종목은 지수대비 -10%면 손절", "14주차", "지수 ETF라 손절 없음",
         ", ".join(cut_targets) + " 보유 중" if cut_targets else "해당 없음", ok(not cut_targets)],
        ["한 상품 50% 초과 금지", "11주차", f"가장 큰 상품 {p_top:.0f}%",
         f"{top.name if top else '-'} {top_w:.0f}%", ok(top_w <= 50)],
        [f"목표 수익률 연 10% (이 기간이면 {target:+.1f}%)", "14주차",
         f"지금까지 {p_ret:+.1f}%" if p_ret is not None else "-", f"지금까지 {my_ret:+.1f}%", ok(my_ret >= target)],
    ]
    for r, why in zip(rows, REASONS):   # 못 지킨 규칙에는 이유를 붙인다
        r.append(why if r[4] == "❌" else "지켰다!")
    return rows


def _avg_before(trades: list[Trade], target: Trade) -> float:
    q = avg = 0.0
    for t in order_trades(trades):
        if t is target:
            return avg
        if (t.ticker or t.name) != (target.ticker or target.name):
            continue
        if t.side == "매수":
            avg = (avg * q + t.price * t.qty) / (q + t.qty)
            q += t.qty
        else:
            q -= t.qty
    return avg


# ---------------- 전체 계산 ----------------
def analyze(trades: list[Trade], prices: PriceBook | None = None, today: date | None = None, log=print) -> dict:
    today = today or now_kst().date()
    start = min(d(t.date) for t in trades)
    prices = prices or PriceBook(start, log=log)
    reports = stock_reports(trades, prices)
    days = trading_days(prices, start, today)
    mine = my_equity(trades, prices, days)
    plan = professor_plan(prices, start, today)
    prof = professor_equity(plan, prices, days)
    dep = deposit_equity(days)
    rules = rule_checks(trades, reports, prices, today, mine[-1], plan, prof[-1])
    return {"today": today, "start": start, "reports": reports, "days": days, "mine": mine,
            "prof": prof, "dep": dep, "plan": plan, "rules": rules, "aud": next((v for v in (prices.last(x) for x in AUD_SYMBOLS) if v), None),
            "px": prices.on, "diag": diagnose(reports, today, loader=prices.loader, log=log)}


# ---------------- 표 행 + 요약 문장 ----------------
def won(x: float) -> str:
    return f"{x:,.0f}"


def sw(x: float) -> str:
    return f"{x:+,.0f}"


def trip_view(a: dict):
    dday = (TRIP_START - a["today"]).days
    me, pf, aud = a["mine"][-1], a["prof"][-1], a.get("aud")
    lost = max(SEED - me, 0)
    ad = lambda krw: f"A${krw / aud:,.0f}" if aud else "-"
    head1 = ["항목", "내 실제 계좌", "교수님 방식이었다면"]
    rows1 = [
        ["FLEX 등급", flex_level(me), flex_level(pf)],
        ["지금 놀 돈", f"{won(me)}원", f"{won(pf)}원"],
        ["호주달러로", ad(me), ad(pf)],
        [f"하루에 쓸 수 있는 돈 ({TRIP_DAYS}일)", f"{ad(me / TRIP_DAYS)} (≈{won(me / TRIP_DAYS)}원)",
         f"{ad(pf / TRIP_DAYS)} (≈{won(pf / TRIP_DAYS)}원)"],
        ["목표 150만 원 (💎FLEX) 달성률", f"{me / TRIP_GOAL * 100:.1f}%", f"{pf / TRIP_GOAL * 100:.1f}%"],
        ["시드 100만 원 대비", f"{(me / SEED - 1) * 100:+.1f}%", f"{(pf / SEED - 1) * 100:+.1f}%"],
    ]
    head2 = ["호주에서 하고 싶은 것", "가격", "지금 내 돈으로", "교수님 방식이었다면", "😭 잃은 돈이면"]
    rows2 = []
    for name, p, unit in WISHLIST:
        krw = p * aud if aud else None
        cnt = lambda x: f"{x / krw:,.0f}{unit}" if krw else "-"
        rows2.append([name, f"A${p:g} (≈{won(krw)}원)" if krw else f"A${p:g}", cnt(me), cnt(pf), cnt(lost)])
    dtxt = f"D-{dday}" if dday > 0 else ("여행 중!" if a["today"] <= TRIP_END else "다녀옴")
    brunch = next((p for n, p, _ in WISHLIST if "브런치" in n), 28)
    lost_txt = f"잃은 돈 = 브런치 {lost / (brunch * aud):.0f}번" if aud else ""
    summary = [(f"✈️ 호주까지 {dtxt}   지금 FLEX 등급: {flex_level(me)}\n", True),
               ("놀 돈 ", False), (f"{won(me)}원 = {ad(me)}", True), (" → 하루 ", False),
               (f"{ad(me / TRIP_DAYS)}", True), (f" ({TRIP_DAYS}일)\n", False),
               ("😭 ", False), (lost_txt, True),
               (f"   (교수님 방식이었다면 하루 {ad(pf / TRIP_DAYS)})", False)]
    return summary, [(head1, rows1), (head2, rows2)]


def report_view(a: dict):
    rs, today = a["reports"], a["today"]
    head = ["종목", "처음 산 날", "판 날", "보유일", "산 돈", "손익", "수익률", "상태", "판 뒤 주가"]
    rows = []
    for r in rs:
        after = "-" if r.after_sell is None else (
            ("📈 " if r.after_sell > 0 else "📉 ") + f"{sw(r.after_sell)}원")
        rows.append([r.name, r.first_buy.strftime("%m-%d"),
                     r.last_sell.strftime("%m-%d") if r.last_sell and r.held_qty == 0 else "-",
                     f"{r.hold_days(today)}일", won(r.buy_amount), sw(r.total), f"{r.rate:+.1f}%",
                     r.status, after if r.sold_qty else "-"])
    realized = sum(r.realized for r in rs)
    unreal = sum(r.unrealized for r in rs)
    sold = [r for r in rs if r.sold_qty and r.after_sell is not None]
    up = sum(1 for r in sold if r.after_sell > 0)
    rows.append(["합계", "-", "-", "-", won(sum(r.buy_amount for r in rs)), sw(realized + unreal),
                 "-", f"{sum(1 for r in rs if r.held_qty == 0)}개 매도", f"📉 {len(sold) - up}개 / 📈 {up}개"])
    n_sold = sum(1 for r in rs if r.held_qty == 0)
    summary = [(f"📊 {len(rs)}종목 사서 {n_sold}종목 팔고, {len(rs) - n_sold}종목 남김\n", True),
               ("💰 팔아서 번 돈 ", False), (f"{sw(realized)}원", True), ("   💸 끝까지 들고 있다가 잃은 돈 ", False),
               (f"{sw(unreal)}원", True), ("\n", False),
               ("🔍 친구들 피셜 \"너가 팔면 오른다\" → 판 뒤에 오른 건 ", False), (f"{len(sold)}종목 중 {up}종목", True),
               ("\n", False),
               ("🙅 친구들이 틀렸다. 똥손은 '팔 때'가 아니라 '안 팔 때'였다." if up == 0 else
                "🤔 대부분은 판 뒤에 떨어졌다. 똥손은 '안 팔 때'였다." if up <= len(sold) / 2
                else "😱 친구들 말이 맞았다. 너무 일찍 팔았다.", up <= len(sold) / 2)]
    return summary, [(head, rows)]


def prof_view(a: dict):
    me, pf, plan = a["mine"][-1], a["prof"][-1], a["plan"]
    head1 = ["교수님 포트폴리오", "비중", "매달 넣은 돈", "산 횟수", "넣은 돈 합계", "모은 수량",
             "평균 매수가", "지금 가격", "지금 금액", "수익률"]
    rows1, parts = [], []
    for x in plan:
        now = (x["cur_price"] or x["avg_price"] or 0) * x["qty"]
        r = (now / x["cost"] - 1) * 100 if x["cost"] else 0
        parts.append(f"{SHORT.get(x['ticker'], x['name'])} {r:+.0f}%")
        rows1.append([x["name"], f"{x['weight'] * 100:.0f}%", f"{won(x['monthly'])}원", f"{x['times']}번",
                      won(x["cost"]), f"{x['qty']:.2f}주", won(x["avg_price"] or 0), won(x["cur_price"] or 0),
                      won(now), f"{r:+.1f}%"])
    rows1.append(["📚 합계: 교수님 방식", "100%", f"{won(sum(x['monthly'] for x in plan))}원", f"{plan[0]['times']}번",
                  won(SEED), "ETF 3종", "-", "-", won(pf), f"{(pf / SEED - 1) * 100:+.1f}%"])
    rows1.append(["🙋 비교: 내 실제 계좌", "-", "-", "27번 사고팜", won(SEED), "12종목", "-", "-",
                  won(me), f"{(me / SEED - 1) * 100:+.1f}%"])
    head2 = ["교수님 규칙", "강의", "교수님 방식", "내 기록", "나", "왜 이렇게 됐나 (올해의 나)"]
    passed = sum(1 for r in a["rules"] if r[4] == "✅")
    callout = [("📚 같은 100만 원, 교수님 방식이었다면\n", True),
               ("교수님 방식 ", False), (f"{(pf / SEED - 1) * 100:+.1f}%", True), (f"  ({', '.join(parts)})\n", False),
               ("내 계좌 ", False), (f"{(me / SEED - 1) * 100:+.1f}%", True), ("\n", False),
               ("👉 교수님 말만 들었어도 ", False), (f"{won(pf - me)}원", True),
               (f" 더 남았다. 내가 지킨 규칙은 {passed}/{len(a['rules'])}개.", False)]
    return callout, [(head1, rows1), (head2, a["rules"])]


# ---------------- 차트 ----------------
def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    try:
        import koreanize_matplotlib  # noqa: F401
    except ImportError:
        pass
    plt.rcParams["axes.spines.top"] = plt.rcParams["axes.spines.right"] = False
    return plt


def _png(fig) -> bytes:
    import io
    fig.text(0.99, 0.01, f"갱신 {stamp()}", ha="right", fontsize=8, color="#888888")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    fig.clf()
    return buf.getvalue()


def chart_trip(a: dict) -> bytes:
    plt = _plt()
    me, pf = a["mine"][-1], a["prof"][-1]
    dday = (TRIP_START - a["today"]).days
    fig, ax = plt.subplots(figsize=(10, 3.6), dpi=150)
    labels, vals, cols = ["교수님 방식이었다면", "내 실제 계좌"], [pf, me], [C_PROF, C_ME]
    ax.barh(labels, [TRIP_GOAL] * 2, color="#EEEEF0", height=0.55)
    bars = ax.barh(labels, vals, color=cols, height=0.55)
    aud = a.get("aud")
    for b, v in zip(bars, vals):
        extra = f"  ·  하루 A\\${v / aud / TRIP_DAYS:,.0f}" if aud else ""
        extra += f"  ·  {flex_level(v).replace('💎', '').replace('✨', '').replace('🥲', '').strip()}"
        ax.text(v + TRIP_GOAL * 0.01, b.get_y() + b.get_height() / 2,
                f"{v:,.0f}원 ({v / TRIP_GOAL * 100:.0f}%){extra}", va="center", fontsize=10.5, weight="bold")
    ax.axvline(SEED, color=C_DEP, ls=":", lw=1.5)
    ax.text(SEED, 1.42, " 시드 100만", ha="left", fontsize=9, color=C_DEP)
    ax.axvline(TRIP_GOAL, color=C_GOAL, ls="--", lw=1.5)
    ax.text(TRIP_GOAL, 1.42, f" 목표 {TRIP_GOAL / 10000:.0f}만", ha="left", fontsize=9)
    ax.set_xlim(0, TRIP_GOAL * 1.25)
    ax.set_ylim(-0.6, 1.6)
    ax.xaxis.set_major_formatter(lambda x, _: f"{x / 10000:.0f}만")
    ax.set_title(f"호주 가서 놀 돈 ({TRIP_START:%m/%d} 출발, D-{max(dday, 0)})",
                 fontsize=14, weight="bold", loc="left")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return _png(fig)


def chart_report(a: dict) -> bytes:
    plt = _plt()
    rs = sorted(a["reports"], key=lambda r: r.total)
    fig, ax = plt.subplots(figsize=(10, 0.48 * len(rs) + 1.6), dpi=150)
    names = [f"{r.name}{' ★' if r.held_qty else ''}" for r in rs]
    tot = [r.total for r in rs]
    ax.barh(names, tot, color=[C_UP if v >= 0 else C_DOWN for v in tot], height=0.6, label="내 손익")
    held = [(i, r.if_held) for i, r in enumerate(rs) if r.sold_qty and r.if_held is not None]
    if held:
        ax.scatter([v for _, v in held], [i for i, _ in held], marker="D", s=40, color="#1C2024",
                   zorder=3, label="안 팔고 지금까지 들고 있었다면")
    hd = dict(held)
    for i, v in enumerate(tot):
        edge = max(v, hd.get(i) or v, 0) if v >= 0 else min(v, hd.get(i) or v)
        ax.text(edge, i, f"  {v:+,.0f}  ", va="center", ha="left" if v >= 0 else "right", fontsize=9)
    ax.axvline(0, color="#999999", lw=1)
    ax.xaxis.set_major_formatter(lambda x, _: f"{x / 10000:+.0f}만")
    ax.set_title("종목별 손익 (★ = 지금도 보유 중)", fontsize=14, weight="bold", loc="left")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.06 - 0.3 / len(rs)), ncol=2, fontsize=9, frameon=False)
    lo, hi = min(tot + [v for _, v in held] + [0]), max(tot + [v for _, v in held] + [0])
    pad = (hi - lo) * 0.18 or 10000
    ax.set_xlim(lo - pad, hi + pad)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    return _png(fig)


def chart_prof(a: dict) -> bytes:
    plt = _plt()
    days = a["days"]
    pct = lambda xs: [(x / SEED - 1) * 100 for x in xs]
    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=150)
    for ys, lab, c, w in ((a["prof"], "교수님 방식 (매달 지수 ETF 4:3:3, 안 팔기)", C_PROF, 2.2),
                          (a["dep"], f"예금 연 {DEPOSIT_RATE * 100:.0f}% (9주차 요구수익)", C_DEP, 1.4),
                          (a["mine"], "내 실제 계좌", C_ME, 2.2)):
        p = pct(ys)
        ax.plot(days, p, color=c, lw=w, label=lab)
        ax.annotate(f"{p[-1]:+.1f}%", (days[-1], p[-1]), xytext=(6, 0), textcoords="offset points",
                    color=c, fontsize=10, weight="bold", va="center")
    etf_colors = ["#86EAD4", "#A5D8FF", "#C2B5F5"]
    for x, c in zip(a["plan"], etf_colors):   # 교수님 포트폴리오 안의 ETF 3개 각각
        if not x["lots"]:
            continue
        base = x["lots"][0][2]   # 첫 매수일 가격 대비 ETF 가격 변화
        ys = [((a["px"](x["ticker"], day) or base) / base - 1) * 100 for day in days]
        ax.plot(days, ys, color=c, lw=1.2, ls="--", label=f"└ {x['name']} 가격 ({x['weight'] * 100:.0f}%)")
        ax.annotate(f"{ys[-1]:+.0f}%", (days[-1], ys[-1]), xytext=(6, 0), textcoords="offset points",
                    color="#666666", fontsize=8, va="center")
    ax.axhline(0, color="#BBBBBB", lw=1)
    ax.yaxis.set_major_formatter(lambda y, _: f"{y:+.0f}%")
    ax.set_title("시드 100만 원, 내 방식 vs 교수님 방식 (점선 = 교수님 포트폴리오 속 ETF 각각)", fontsize=14, weight="bold", loc="left")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=3, fontsize=8.5, frameon=False)
    ax.xaxis.set_major_formatter(__import__("matplotlib.dates", fromlist=["x"]).DateFormatter("%y.%m"))
    fig.tight_layout(rect=(0, 0.03, 0.96, 1))
    return _png(fig)




# ---------------- ④ 남은 종목 진단 (11주차 주도주 4조건 + 14주차 손절선) ----------------
def _ma(vals: list[float], n: int) -> float | None:
    return sum(vals[-n:]) / n if len(vals) >= n else None


def diagnose(reports: list[StockReport], today: date, loader=None, log=print) -> list[dict]:
    """지금 들고 있는 종목마다 11주차 주도주 4조건과 14주차 손절선을 계산한다."""
    held = [r for r in reports if r.held_qty > 0]
    if not held:
        return []
    pb = PriceBook(today - timedelta(days=420), loader=loader, log=log)   # 52주·120일선용 1년치+
    k = pb.series(KOSPI200)
    out = []
    for r in held:
        s = pb.series(r.ticker, r.category)
        if s is None or len(s) < 2:
            out.append({"name": r.name, "ok": False})
            continue
        days = [x for x in s.index if x <= today]
        closes = [float(s[x]) for x in days]
        now = closes[-1]
        six = today - timedelta(days=182)
        p6 = pb.on(r.ticker, six, r.category)
        k_now, k6 = (pb.last(KOSPI200), pb.on(KOSPI200, six)) if k is not None else (None, None)
        ret6 = (now / p6 - 1) * 100 if p6 else None
        k_ret6 = (k_now / k6 - 1) * 100 if (k_now and k6) else None
        year = [c for x, c in zip(days, closes) if x >= today - timedelta(days=365)]
        hi52 = max(year) if year else None
        ma20, ma60, ma120 = _ma(closes, 20), _ma(closes, 60), _ma(closes, 120)
        # 14주차 손절선: 내 평균 매수가 대비 수익률 - 같은 기간(첫 매수일~오늘) 코스피200 수익률
        k0 = pb.on(KOSPI200, r.first_buy)
        my_ret = (now / r.avg_price - 1) * 100
        idx_ret = (k_now / k0 - 1) * 100 if (k_now and k0) else None
        gap = round(my_ret - idx_ret, 1) if idx_ret is not None else None   # 표시값과 판정값을 같게
        out.append({
            "name": r.name, "ok": True, "now": now, "avg": r.avg_price, "first_buy": r.first_buy,
            "ret6": ret6, "k_ret6": k_ret6, "ma20": ma20, "ma60": ma60, "ma120": ma120, "hi52": hi52,
            "c1": None if ret6 is None or k_ret6 is None else ret6 > k_ret6,
            "c2": None if ma120 is None else now > ma120,
            "c3": None if ma20 is None or ma60 is None else ma20 > ma60,
            "c4": None if not hi52 else now >= hi52 * 0.8,
            "my_ret": my_ret, "idx_ret": idx_ret, "gap": gap,
            "days": days, "closes": closes,
        })
    return out


def _mark(v) -> str:
    return "➖ 데이터 부족" if v is None else ("✅" if v else "❌")


def stop_label(gap: float | None) -> str:
    if gap is None:
        return "➖"
    if gap <= -10:
        return "🔴 손절 대상"
    if gap <= -5:
        return "🟡 주의"
    return "🟢 유지"


def diag_view(a: dict):
    ds = [x for x in a.get("diag", []) if x.get("ok")]
    head = ["교수님 기준", "강의", *[x["name"] for x in ds]]
    if not ds:
        return [("🔎 진단할 보유 종목이 없다.", True)], [(["교수님 기준", "강의", "-"], [["-", "-", "-"]])]
    f = lambda v, fmt: "-" if v is None else fmt.format(v)
    stop = ["🚦 손절선: 지수 대비 수익률", "14주차",
            *[f"{stop_label(x['gap'])} {f(x['gap'], '{:+.1f}%p')} (나 {x['my_ret']:+.0f}% / 코스피200 {f(x['idx_ret'], '{:+.0f}%')})" for x in ds]]
    rows = [stop,
        ["① 6개월 수익률 > 코스피200", "11주차",
         *[f"{_mark(x['c1'])} {f(x['ret6'], '{:+.1f}%')} vs {f(x['k_ret6'], '{:+.1f}%')}" for x in ds]],
        ["② 현재가 > 120일선", "11주차",
         *[f"{_mark(x['c2'])} {won(x['now'])} vs {f(x['ma120'], '{:,.0f}')}" for x in ds]],
        ["③ 20일선 > 60일선 (정배열)", "11주차",
         *[f"{_mark(x['c3'])} {f(x['ma20'], '{:,.0f}')} vs {f(x['ma60'], '{:,.0f}')}" for x in ds]],
        ["④ 현재가 ≥ 52주 최고가의 80%", "11주차",
         *[f"{_mark(x['c4'])} {won(x['now'])} vs {f(x['hi52'] and x['hi52'] * 0.8, '{:,.0f}')}" for x in ds]],
        ["👉 주도주 4조건 통과", "11주차",
         *[f"{sum(1 for c in ('c1', 'c2', 'c3', 'c4') if x[c])}/4 " + ("(주도주 ✅)" if all(x[c] for c in ('c1', 'c2', 'c3', 'c4')) else "(주도주 아님)") for x in ds]],
    ]
    parts = [("🚦 FLEX 그 후, 남은 2종목 손절 판단 (교수님 기준)\n", True)]
    for x in ds:
        n_ok = sum(1 for c in ("c1", "c2", "c3", "c4") if x[c])
        parts += [(f"{x['name']}: ", True), (f"{stop_label(x['gap'])} (지수 대비 {x['gap']:+.1f}%p)" if x["gap"] is not None
                                             else "➖", True),
                  (f"  · 주도주 조건 {n_ok}/4\n", False)]
    cut = [x["name"] for x in ds if x["gap"] is not None and x["gap"] <= -10]
    watch = [x["name"] for x in ds if x["gap"] is not None and -10 < x["gap"] <= -5]
    parts.append(("👉 교수님 기준이면 ", False))
    parts.append((f"정리 대상 {', '.join(cut) or '없음'}", True))
    parts.append((f", 지켜볼 종목 {', '.join(watch) or '없음'}. 결정은 호주 다녀와서 내가 한다.", False))
    return parts, [(head, rows)]


def chart_diag(a: dict) -> bytes:
    plt = _plt()
    ds = [x for x in a.get("diag", []) if x.get("ok")]
    fig, axes = plt.subplots(1, max(len(ds), 1), figsize=(6.2 * max(len(ds), 1), 5.2), dpi=150, squeeze=False)
    for ax, x in zip(axes[0], ds):
        days, closes = x["days"], x["closes"]
        cut = max(0, len(days) - 250)          # 이동평균은 전체로 계산하고, 그림은 최근 1년만
        ax.plot(days[cut:], closes[cut:], color="#1C2024", lw=1.6, label="종가")
        for n, c in ((20, "#E5484D"), (60, "#30A46C"), (120, "#3E63DD")):
            ma = [sum(closes[i - n + 1:i + 1]) / n if i >= n - 1 else float("nan") for i in range(len(closes))]
            ax.plot(days[cut:], ma[cut:], color=c, lw=1.1, label=f"{n}일선")
        if x["hi52"]:
            ax.axhline(x["hi52"] * 0.8, color="#F76B15", ls="--", lw=1.2, label="52주 최고가 80%")
        ax.axhline(x["avg"], color="#8B8D98", ls=":", lw=1.4, label=f"내 평균 매수가 {x['avg']:,.0f}")
        n_ok = sum(1 for c in ("c1", "c2", "c3", "c4") if x[c])
        label = stop_label(x["gap"]).split(" ", 1)[-1]   # 차트 글꼴엔 이모지가 없어서 글자만
        ax.set_title(f"{x['name']}  {label}  ·  주도주 {n_ok}/4", fontsize=13, weight="bold", loc="left",
                     color="#E5484D" if "손절" in label else "#1C2024")
        ax.yaxis.set_major_formatter(lambda y, _: f"{y:,.0f}")
        ax.xaxis.set_major_formatter(__import__("matplotlib.dates", fromlist=["x"]).DateFormatter("%y.%m"))
        ax.legend(fontsize=8, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3)
    fig.suptitle("FLEX 그 후: 남은 종목 손절 판단 (주가와 이동평균선, 최근 1년)", fontsize=14, weight="bold")
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    return _png(fig)


SECTIONS = [  # (제목 키워드, 요약·표 함수, 차트 함수, mychart 파일명)
    ("호주 여행 목표", trip_view, chart_trip, "trip-goal.png"),
    ("내 매매 성적표", report_view, chart_report, "trade-report.png"),
    ("교수님 말대로 했다면", prof_view, chart_prof, "professor-way.png"),
    ("종목 진단", diag_view, chart_diag, "holding-check.png"),
]
