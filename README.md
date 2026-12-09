# mytrade

My Trading Log(Notion) 페이지를 **매매일기·매매일지 DB 기준으로 자동 동기화**하는 프로그램 저장소.

## 하는 일 (매시 30분, GitHub Actions)
1. 매매일지 DB 전체를 다시 읽어 보유주식 재계산
   - 매수: 수량 합산 + 매입가 수량 가중평균 / 신규 종목은 행 추가
   - 매도: 수량 차감(매입가 불변), 0이 되면 행 제거
2. FinanceDataReader로 최신 가격 재조회 → 평가금액·수익·수익률
3. Notion 갱신
   - 상단: 작성일자(갱신 시각, KST), 총평가금액·총수익·총수익률
   - 최신 매매일기 섹션(제목·본문·매매일지 표)
   - 💼 보유주식 표 블록 (기록 섹션 아래, DB들 위) — 표는 유지하고 행만 갱신
   - 보유주식 DB — 없으면 처음 실행 때 생성, 열 확인·보정
   - 🥧 분류별 비율 — 파이차트+표 이미지를 mychart(public)의 `category-ratio.png`에 덮어쓰고, Notion 이미지 블록 링크(`?t=실행시각`)만 교체

매매일기·매매일지 DB와 그 기록은 **읽기만** 한다(코드에서 쓰기 차단).

## 설정
1. Notion → 설정 → 연결(Integrations)에서 내부 통합 생성 → 토큰 복사
2. My Trading Log 페이지 `⋯ → 연결 → 통합 추가`로 해당 통합 연결
3. GitHub 저장소 `Settings → Secrets and variables → Actions` → `NOTION_TOKEN` 등록
4. mychart 전용 Fine-grained token(Contents: Read and write) → mytrade Secrets에 `GH_CHART_TOKEN` 등록
5. (선택) 다른 페이지를 쓰려면 Actions 변수/환경변수 `NOTION_PAGE_ID` 지정

## 실행
- 자동: 매시 30분
- 즉시 반영: Actions → **Hourly sync (trades + prices)** → Run workflow
- 로컬: `NOTION_TOKEN=... python main.py [--dry-run]`

## 참고
- 가격: 국내 6자리 티커, 해외는 심볼(AAPL 등). 해외종목/해외ETF는 USD/KRW로 원화 환산(단가는 원화 기록 기준).
- 가격 조회 실패 시 해당 종목은 매입가로 평가하고 로그에 경고를 남김.
- 테스트: `pip install pytest && pytest`
