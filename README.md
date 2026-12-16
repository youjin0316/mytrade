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

4. **기말 프로젝트 추가 블록 3개** (`mytrade/analysis.py`)
   - ✈️ **호주 여행 목표**: 목표 150만 원 대비 지금 내 계좌, D-day, 교수님 방식이었다면 몇 %였을지 → `trip-goal.png`
   - 📊 **내 매매 성적표**: 종목별 처음 산 날·판 날·보유일·실현/평가 손익, 판 뒤 주가 변화("내가 팔면 오른다" 검증) → `trade-report.png`
   - 📚 **교수님 말대로 했다면?**: 첫 매매일에 시드 100만 원을 TIGER 200 / TIGER 미국S&P500 / ACE 미국나스닥100에 4:3:3으로 사서 안 팔았다면 vs 내 실제 계좌 vs 예금 3%, 교수님 규칙 6개 ✅/❌ 자동 체크 → `professor-way.png`
   - 🔎 **남은 2종목 진단**: 지금 들고 있는 종목에 11주차 주도주 4조건(6개월 수익률 > 코스피200, 현재가 > 120일선, 20일선 > 60일선, 52주 최고가 80% 이상)과 14주차 손절선(지수 대비 -5% 주의, -10% 손절)을 적용 → `holding-check.png`
   - 블록마다 요약 한 줄(제목3)·차트 이미지·표만 갱신하고, 직접 쓴 설명 글과 토글은 건드리지 않는다.
   - 계산 기준: 수수료·세금 제외, 해외주식은 달러 종가 × 환율, 같은 날 사고판 경우 매수 먼저 처리.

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
- 테스트: `pip install pytest && pytest` (가짜 Notion·가짜 가격으로 네트워크 없이 검증)
- 설정값(시드, 여행 목표 금액·날짜, 교수님 비율)은 `mytrade/analysis.py` 맨 위에 있다.
