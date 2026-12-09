from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")


def now_kst() -> datetime:
    return datetime.now(KST)


def stamp() -> str:
    """페이지 표기용 갱신 시각 (KST)."""
    return now_kst().strftime("%Y-%m-%d %H:%M (KST)")
