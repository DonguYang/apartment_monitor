# 아키텍처

```
 ┌──────────────────────┐   매일 06:30 KST    ┌──────────────────────────┐
 │ GitHub Actions       │ ──────────────────▶ │ data.go.kr / R-ONE API   │
 │ collect.yml          │ ◀────── XML ─────── │                          │
 └─────────┬────────────┘                     └──────────────────────────┘
           │ ① 수집·정제 (collector/api.py)
           │ ② 구×월 CSV로 저장 (collector/store.py)
           │ ③ 갭·추세 계산 (collector/metrics.py) → data/derived/
           │ ④ 새 거래·기준 돌파 감지 → 텔레그램 (collector/alerts.py)
           ▼
 ┌──────────────────────┐   git push    ┌──────────────────────────────┐
 │ 이 저장소 data/      │ ────────────▶ │ Streamlit Community Cloud     │
 │ (CSV, 변경 이력=git) │               │ app/dashboard.py              │
 └──────────────────────┘               └──────────────────────────────┘
```

## 구성 요소

| 경로 | 역할 |
|---|---|
| `collector/api.py` | API 호출, 페이지 넘김, 재시도, XML → 레코드 |
| `collector/store.py` | 구×월 CSV 저장. 정렬 고정으로 같은 내용이면 diff 없음 |
| `collector/metrics.py` | 면적대, 갭, 이상 거래, 월별 추세 계산 (순수 함수, 테스트 대상) |
| `collector/alerts.py` | 이전/이후 CSV 비교로 새 거래 찾기, 텔레그램 발송 |
| `collector/main.py` | CLI: `collect`, `compute`, `alert` |
| `app/dashboard.py` | 시장 추세 / 관심 지역 / 갭 랭킹 화면 |
| `config/watchlist.yaml` | 관심 지역·단지, 알림 기준값, 규제 지역 |

## 비밀값

GitHub 저장소 Settings → Secrets and variables → Actions:

| 이름 | 용도 |
|---|---|
| `DATA_GO_KR_KEY` | 공공데이터포털 일반 인증키 (Decoding) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | 알림 (v1.0) |
| `RONE_KEY` | R-ONE 인증키 (v0.3) |

## 설계 결정

`docs/adr/` 참고.
