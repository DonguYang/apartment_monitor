# 데이터 명세서

> 숫자가 이상할 때 "코드가 틀렸나, 정의가 바뀌었나"를 판단하는 기준 문서.
> 정의를 바꾸면 이 문서와 `collector/metrics.py`, 테스트를 같은 PR에서 고친다.

## 1. 원천 데이터

| 이름 | 제공 | 엔드포인트 | 요청 단위 |
|---|---|---|---|
| 아파트 매매 실거래가 상세 | 국토교통부 (data.go.kr 15126468) | `apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev` | 시군구코드(LAWD_CD 5자리) × 계약년월(DEAL_YMD) |
| 아파트 전월세 실거래가 | 국토교통부 (data.go.kr 15126474) | `apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent` | 위와 같음 |
| 부동산통계 (주간 지수) | 한국부동산원 R-ONE | `www.reb.or.kr/r-one/openapi/SttsApiTblData.do` | 통계표 ID × 주기 (v0.3) |

> 응답 필드명은 2024년 개편된 API 기준이다. 첫 실제 호출 후 `tests/fixtures/`의 샘플을 실제 응답으로 교체하고, 다른 필드가 있으면 이 표를 고친다.

## 2. 저장 형식

- 위치: `data/raw/{trade|rent}/{LAWD_CD}/{YYYYMM}.csv` (계약년월 기준)
- 인코딩 UTF-8, 쉼표 구분, 헤더 포함
- **정렬 고정**: `deal_date, apt_key, area_m2, floor, price` 순. 내용이 같으면 파일도 바이트 단위로 같아야 한다 (불필요한 커밋 방지)
- 매일 최근 3개월 파일을 **통째로 다시 받아 덮어쓴다** (늦은 신고·해제 반영). 그보다 오래된 파일은 건드리지 않는다.

## 3. 매매 (trade) 필드

| 열 | 원천 필드 | 타입·단위 | 설명 |
|---|---|---|---|
| `deal_date` | dealYear·dealMonth·dealDay | YYYY-MM-DD | 계약일 |
| `sgg_cd` | sggCd | 문자 5자리 | 시군구코드 |
| `umd_nm` | umdNm | 문자 | 법정동 |
| `jibun` | jibun | 문자 | 지번 |
| `apt_nm` | aptNm | 문자 | 단지명 |
| `apt_key` | (계산) | 문자 | 단지 키 = `sgg_cd|umd_nm|jibun|apt_nm` |
| `area_m2` | excluUseAr | 실수, ㎡ | 전용면적 |
| `floor` | floor | 정수 | 층 |
| `build_year` | buildYear | 정수 | 건축년도 |
| `price` | dealAmount | 정수, **만원** | 쉼표 제거 후 정수 |
| `cancelled` | cdealType | 불리언 | 값이 `O`이면 해제된 거래 |
| `cancel_date` | cdealDay | 문자 | 해제사유발생일 |
| `deal_type` | dealingGbn | 문자 | 중개거래/직거래 |

## 4. 전월세 (rent) 필드

| 열 | 원천 필드 | 타입·단위 | 설명 |
|---|---|---|---|
| `deal_date`, `sgg_cd`, `umd_nm`, `jibun`, `apt_nm`, `apt_key`, `area_m2`, `floor`, `build_year` | 매매와 같음 | | |
| `deposit` | deposit | 정수, 만원 | 보증금 |
| `monthly_rent` | monthlyRent | 정수, 만원 | 월세 (0이면 전세) |
| `contract_type` | contractType | 문자 | `신규` / `갱신` / 빈 값 |
| `contract_term` | contractTerm | 문자 | 계약기간 |

## 5. 파생 지표 정의

### 면적대 (`area_band`)
전용면적을 반올림해 가장 가까운 기준 면적에 묶는다. 기준: 39, 49, 59, 74, 84, 102, 114, 135㎡. 기준과 ±3㎡ 이상 차이 나면 `기타`.

### 갭 (`gap`)
같은 `apt_key` × `area_band`에 대해, 기준일로부터 **최근 3개월** 계약 중:

- `sale_median` = 해제되지 않은 매매 `price`의 중위값
- `jeonse_median` = `monthly_rent == 0` **이고** `contract_type != '갱신'`인 전세 `deposit`의 중위값
  - 갱신계약은 인상률 상한 때문에 시세보다 낮게 나와 갭을 부풀리므로 제외한다 (ADR-003)
- `gap` = `sale_median − jeonse_median` (만원)
- `jeonse_ratio` = `jeonse_median / sale_median × 100` (%)
- **표본 기준**: 매매 2건 이상, 전세 3건 이상이면 `reliable = True`, 아니면 `참고용`

랭킹은 `reliable` 우선, 그다음 `gap` 오름차순.

### 갭 추이 (`gap_history`)와 갭 변화 (`gap_change`)
최근 24개월의 **매월 말**을 기준일로 위 갭 정의를 그대로 다시 계산해 이어 붙인다 (각 시점은 직전 3개월 거래로 계산).
`gap_change` = 현재 갭 − 3개월 전 월말 기준 갭. **음수면 갭이 좁아진 것**. 3개월 전 시점에 갭이 없던 단지는 빈 값.

### 이상 거래 (관심 지역)
같은 `apt_key` × `area_band`의 직전 6개월 매매 중위값 대비 ±10% 이상이면 `outlier`. 6개월 내 최고가보다 높으면 `new_high`.

### 시장 추세 (실거래 기반, R-ONE 보완 전 임시)
시군구 × 계약월별 매매 건수와 ㎡당 가격 중위값. 최근 월은 신고가 덜 들어온 상태이므로 대시보드에서 "집계 중"으로 표시한다.

## 6. 규제 정보

`config/watchlist.yaml`의 `regulated_regions`에 토지거래허가구역 시군구코드를 둔다. 정부 고시가 바뀌면 직접 고친다 (자동 수집 안 함).
