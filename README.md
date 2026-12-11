# apartment_monitor

공공데이터(국토교통부 실거래가, 한국부동산원 R-ONE)로 아파트 시장 추세, 관심 지역 거래, 매매·전세 갭이 작은 단지를 매일 모니터링하는 개인용 도구.

- 문서: [PRD](docs/01-prd.md) · [데이터 명세](docs/02-data-spec.md) · [아키텍처](docs/03-architecture.md) · [ADR](docs/adr/) · [런북](docs/runbook.md)

> 실거래가는 신고된 계약 기록이며 현재 매물·호가가 아닙니다. 투자 판단의 근거가 아니라 후보를 걸러 주는 도구입니다.

## 처음 설정

1. **API 키**: [공공데이터포털](https://www.data.go.kr)에서 아래 두 API를 활용신청하고 일반 인증키(Decoding)를 확인
   - 국토교통부_아파트 매매 실거래가 상세 자료
   - 국토교통부_아파트 전월세 실거래가 자료
2. **Secrets 등록**: 저장소 Settings → Secrets and variables → Actions
   - `DATA_GO_KR_KEY` (필수)
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (알림, 선택)
3. **관심 지역**: `config/watchlist.yaml`의 `regions`를 실제 관심 시군구로 수정
4. **첫 수집**: Actions → `collect` → Run workflow
5. **대시보드**: [Streamlit Community Cloud](https://share.streamlit.io)에서 이 저장소, `app/dashboard.py`로 배포

## 로컬 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest
pytest                                  # 테스트
export DATA_GO_KR_KEY=...               # 키는 커밋하지 말 것
python -m collector.main run            # 수집 → 계산 → 알림
streamlit run app/dashboard.py
```

## 구조

```
collector/   수집(api), 저장(store), 계산(metrics), 알림(alerts), CLI(main)
app/         Streamlit 대시보드
config/      관심 지역·기준값·규제 지역
data/raw/    {trade|rent}/{시군구}/{YYYYMM}.csv  — Actions가 매일 커밋
data/derived 갭 랭킹, 월별 추세, 새 거래, 수집 로그
docs/        기획·설계·운영 문서
```
