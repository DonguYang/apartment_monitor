# 운영 런북

> 자동 수집이 멈췄을 때 위에서부터 순서대로 확인한다.

## 1. "수집 이상" 알림을 받았거나 Actions가 빨간색일 때

1. GitHub → Actions → `collect` → 실패한 실행의 로그를 연다.
2. 로그의 마지막 오류 줄을 아래 표에서 찾는다.

| 로그에 보이는 것 | 원인 | 조치 |
|---|---|---|
| `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`, `30` | 키 오타, 활용신청 미승인 | data.go.kr 마이페이지에서 키 확인 → Secrets `DATA_GO_KR_KEY` 재등록 |
| `DEADLINE_HAS_EXPIRED_ERROR`, `31` | 활용기간 만료 | data.go.kr에서 활용 연장 신청 |
| `SERVICE_ACCESS_DENIED_ERROR`, `20` | 활용신청 안 된 API | 해당 API 활용신청 |
| `LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR`, `22` | 하루 호출 한도 초과 | `config/watchlist.yaml`의 지역 수나 `refetch_months` 줄이기 |
| `SERVICETIMEOUT_ERROR`, `05`, 타임아웃 | 기관 서버 장애 | 다음 실행(하루 2회)에서 자동 재수집됨. 이틀 이상이면 Actions에서 `Run workflow`로 수동 실행 |
| `수집 중단: 연속 N회 실패` | API가 응답하지 않음 | 위와 같음. 받은 것까지는 저장되어 있음 |
| `수집 중단: 시간 상한 N분 초과` | API가 매우 느림 | 위와 같음. 과거 데이터를 많이 받는 수동 실행이면 상한이 25분으로 늘어나 있음 |
| `NO_OPENAPI_SERVICE_ERROR`, `12` | API 주소 변경·폐기 | data.go.kr에서 새 API 확인 → `collector/api.py`의 엔드포인트 수정 |
| `KeyError`, 파싱 오류 | 응답 필드 변경 | 실제 응답을 `tests/fixtures/`에 저장 → 테스트로 재현 → 파서 수정 |
| `git push` 거부 | 동시 실행 충돌 | 다시 실행 (워크플로가 `concurrency`로 하나만 돌게 되어 있음) |

### 수집 안전장치 (2026-12-16 추가)

API가 느리거나 멈추면 수집이 30분 넘게 붙잡히는 문제가 있었다. 지금은:
- 요청 하나당 연결 5초·응답 20초까지만 기다리고, 실패하면 1번만 다시 시도한다.
- 연속 4번 실패하면 API 장애로 보고 바로 멈춘다.
- 전체 수집이 10분을 넘기면 남은 요청을 건너뛴다 (`config/watchlist.yaml`의 `collect_budget_minutes`).
- 하나라도 받았으면 그만큼 저장하고 "일부만 수집" 알림, 하나도 못 받았으면 실패로 끝나고 "수집 실패" 알림.

## 2. 수집은 성공했는데 건수가 0일 때

- 매월 초에는 그 달 거래가 거의 없어 0일 수 있다 (정상).
- 3일 연속 전체 0건이면 API 응답의 `resultCode`를 로그에서 확인한다.

## 3. Actions 예약 실행이 안 돌 때

- 저장소에 60일간 활동이 없으면 GitHub가 예약을 끈다. Actions 탭에서 다시 켠다.
- GitHub 예약 실행은 부하에 따라 몇 시간 늦거나 빠질 수 있다. 실제로 06:30 예약이 12~18시간 늦게 돈 적이 있어서 하루 2회(06:47, 18:47 KST)로 바꿨다.

## 4. 대시보드가 안 열릴 때

- Streamlit Cloud 앱이 쉬고 있으면 "Wake up"을 누른다.
- 배포 로그에서 `requirements.txt` 설치 오류를 확인한다.

## 5. 수동으로 다시 받기

```bash
export DATA_GO_KR_KEY=...   # 로컬에서만
python -m collector.main collect --months 202609 202610 202611
python -m collector.main compute
```

## 6. 정기 점검 (분기마다)

- [ ] data.go.kr 활용기간 만료일 확인
- [ ] `regulated_regions`가 최신 고시와 맞는지 확인
- [ ] 저장소 크기 확인 (`Settings → General`)
