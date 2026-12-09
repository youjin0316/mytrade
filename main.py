"""My Trading Log 동기화 실행 파일.

    NOTION_TOKEN=... python main.py            # 계산 + Notion 갱신
    NOTION_TOKEN=... python main.py --dry-run  # 계산 결과만 출력
"""
import argparse
import os
import sys

from mytrade.sync import run
from mytrade.timeutil import stamp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Notion에 쓰지 않고 결과만 출력")
    args = ap.parse_args()

    token = os.environ.get("NOTION_TOKEN")
    if not token:
        print("NOTION_TOKEN 환경변수가 없습니다 (GitHub Secrets에 NOTION_TOKEN 등록 필요).")
        return 1
    print(f"[{stamp()}] 동기화 시작")
    run(token, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
