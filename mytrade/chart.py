"""분류별 비율 차트(파이 + 표 한 장) 생성 → mychart(public) 저장소에 덮어쓰기."""
from __future__ import annotations

import base64
import io
import os

import requests

from .timeutil import now_kst, stamp

CHART_REPO = os.environ.get("CHART_REPO") or "youjin0316/mychart"
CHART_PATH = "category-ratio.png"
CHART_BRANCH = os.environ.get("CHART_BRANCH") or "main"

CATEGORY_ORDER = ["국내종목", "국내ETF", "해외종목", "국내ETF-해외", "해외ETF"]
CATEGORY_COLORS = {"국내종목": "#4C78A8", "국내ETF": "#54A24B", "해외종목": "#B279A2",
                   "국내ETF-해외": "#F58518", "해외ETF": "#E45756"}


def category_totals(holdings) -> list[tuple[str, float]]:
    """분류별 평가금액 합계 (0원 분류 제외, 정해진 분류 순서)."""
    sums: dict[str, float] = {}
    for h in holdings:
        cat = h.category or "미분류"
        sums[cat] = sums.get(cat, 0.0) + h.value
    order = CATEGORY_ORDER + sorted(k for k in sums if k not in CATEGORY_ORDER)
    return [(c, sums[c]) for c in order if sums.get(c, 0) > 0]


def render_png(totals: list[tuple[str, float]]) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    try:
        import koreanize_matplotlib  # noqa: F401  (한글 폰트)
    except ImportError:
        pass

    labels = [c for c, _ in totals]
    values = [v for _, v in totals]
    total = sum(values)
    colors = [CATEGORY_COLORS.get(c, "#9D9D9D") for c in labels]

    fig, (ax_pie, ax_tbl) = plt.subplots(1, 2, figsize=(10, 4.6), dpi=150,
                                         gridspec_kw={"width_ratios": [1, 1.1]})
    if total > 0:
        ax_pie.pie(values, colors=colors, startangle=90, counterclock=False,
                   autopct=lambda p: f"{p:.1f}%" if p >= 3 else "",
                   pctdistance=0.72, wedgeprops={"width": 0.55, "edgecolor": "white"},
                   textprops={"fontsize": 10, "color": "white", "weight": "bold"})
        ax_pie.text(0, 0, f"총 평가금액\n{total:,.0f}원", ha="center", va="center", fontsize=10)
    else:
        ax_pie.text(0.5, 0.5, "보유주식 없음", ha="center", va="center", fontsize=12)
    ax_pie.set_aspect("equal")
    ax_pie.axis("off")

    ax_tbl.axis("off")
    rows = [[c, f"{v:,.0f}원", f"{v / total * 100:.1f}%"] for c, v in totals] if total else []
    rows.append(["합계", f"{total:,.0f}원", "100.0%" if total else "-"])
    tbl = ax_tbl.table(cellText=rows, colLabels=["분류", "평가금액", "비율"],
                       loc="center", cellLoc="center", colWidths=[0.36, 0.40, 0.22])
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(11)
    tbl.scale(1, 1.9)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#DDDDDD")
        if r == 0:
            cell.set_facecolor("#F2F2F2")
            cell.set_text_props(weight="bold")
        elif r == len(rows):
            cell.set_text_props(weight="bold")
        elif c == 0:
            cell.get_text().set_color(colors[r - 1])
            cell.set_text_props(weight="bold")

    fig.suptitle("분류별 비율", fontsize=15, weight="bold")
    fig.text(0.99, 0.01, f"갱신 {stamp()}", ha="right", fontsize=8, color="#888888")
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def upload_png(png: bytes, token: str, path: str = CHART_PATH) -> str:
    """mychart 저장소의 같은 경로에 덮어쓰고, 실행 시각을 붙인 공개 링크를 돌려준다."""
    api = f"https://api.github.com/repos/{CHART_REPO}/contents/{path}"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
    r = requests.get(api, headers=h, params={"ref": CHART_BRANCH}, timeout=30)
    sha = r.json().get("sha") if r.status_code == 200 else None
    body = {"message": f"update {path} ({stamp()})", "branch": CHART_BRANCH,
            "content": base64.b64encode(png).decode()}
    if sha:
        body["sha"] = sha
    r = requests.put(api, headers=h, json=body, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(f"mychart 업로드 실패 {r.status_code}: {r.text[:300]}")
    t = now_kst().strftime("%Y%m%d%H%M%S")
    return f"https://raw.githubusercontent.com/{CHART_REPO}/{CHART_BRANCH}/{path}?t={t}"


PROF_TARGET = [("국내ETF", 40.0), ("국내ETF-해외", 60.0)]   # 11주차: 코스피200 40 / S&P500 30 + 나스닥100 30


def render_ratio(holdings, trades) -> bytes:
    """분류별 비율 3개를 같은 색으로 나란히: 교수님 목표 / 지금 내 보유 / 지금까지 산 돈."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    try:
        import koreanize_matplotlib  # noqa: F401
    except ImportError:
        pass

    def by_cat(pairs):
        sums: dict[str, float] = {}
        for c, v in pairs:
            sums[c or "미분류"] = sums.get(c or "미분류", 0) + v
        order = CATEGORY_ORDER + sorted(k for k in sums if k not in CATEGORY_ORDER)
        return [(c, sums[c]) for c in order if sums.get(c)]

    held = by_cat((h.category, h.value) for h in holdings if h.value > 0)
    bought = by_cat((t.category, t.qty * t.price) for t in trades if t.side == "매수")
    stocks = sorted(((h.name, h.value) for h in holdings if h.value > 0), key=lambda x: -x[1])
    hold_total = sum(v for _, v in stocks) or 1
    panels = [
        ("🎯 교수님 목표 (11주차)", PROF_TARGET, None),
        ("🙋 지금 내 보유", held, [f"{n} {v / hold_total * 100:.0f}%" for n, v in stocks]),
        ("🧾 지금까지 산 돈 (누적)", bought, []),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(13, 5.4), dpi=150)
    for ax, (title, data, notes) in zip(axes, panels):
        total = sum(v for _, v in data)
        cols = [CATEGORY_COLORS.get(c, "#9D9D9D") for c, _ in data]
        ax.pie([v for _, v in data], colors=cols, startangle=90, counterclock=False,
               autopct=lambda p: f"{p:.0f}%" if p >= 4 else "", pctdistance=0.74,
               wedgeprops={"width": 0.5, "edgecolor": "white"},
               textprops={"fontsize": 11, "color": "white", "weight": "bold"})
        ax.set_title(title.replace("🎯 ", "").replace("🙋 ", "").replace("🧾 ", ""), fontsize=13, weight="bold")
        if notes is None:   # 교수님 목표는 ETF 이름까지 풀어서
            lines = ["국내ETF 40% (코스피200)", "국내ETF-해외 60% (S&P500 30 + 나스닥100 30)"]
        else:
            lines = [f"{c} {v / total * 100:.1f}%" for c, v in data] + [f"  └ {x}" for x in notes]
        ax.text(0, -1.25, "\n".join(lines), ha="center", va="top", fontsize=9, color="#333333")
        ax.set_aspect("equal")
    fig.suptitle("분류별 비율: 교수님 목표 vs 나", fontsize=15, weight="bold")
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    fig.text(0.99, -0.06, f"갱신 {stamp()}", ha="right", fontsize=8, color="#888888")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
