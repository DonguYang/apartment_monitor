"""CLI 진입점.

    python -m collector.main run        # collect → compute → alert (Actions가 매일 실행)
    python -m collector.main collect [--months 202610 202611]
    python -m collector.main compute
    python -m collector.main alert
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yaml

from collector import alerts, api, metrics, store

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "watchlist.yaml"
DERIVED = store.DATA_DIR / "derived"
KST = timezone(timedelta(hours=9))
log = logging.getLogger("collector")


def load_config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def recent_months(n: int, today: datetime | None = None) -> list[str]:
    today = today or datetime.now(KST)
    p = pd.Period(today.strftime("%Y-%m"), freq="M")
    return [str(p - i).replace("-", "") for i in range(n)][::-1]


def collect(cfg: dict, months: list[str], fetch=None, clock=time.monotonic) -> dict:
    """모든 지역·종류·월을 수집한다.

    API 장애에 대비한 두 가지 안전장치 (runbook 1장):
    - 전체 시간 상한 `collect_budget_minutes`를 넘기면 남은 요청은 건너뛴다.
    - 연속 `max_consecutive_failures`번 실패하면 API 장애로 보고 중단한다.
    건너뛴 부분은 다음 실행에서 최근 개월을 다시 받으므로 자연히 채워진다.
    """
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key and fetch is None:
        sys.exit("DATA_GO_KR_KEY 환경변수가 없습니다 (GitHub Secrets 확인).")
    session = api.requests.Session()
    fetch = fetch or (lambda kind, code, ymd: api.fetch(kind, code, ymd, key, session=session))
    budget = cfg.get("collect_budget_minutes", 10) * 60
    max_fail = cfg.get("max_consecutive_failures", 4)
    report = {"started_at": datetime.now(KST).isoformat(timespec="seconds"),
              "months": months, "rows": 0, "ok": 0, "changed_files": 0, "errors": [],
              "skipped": 0, "stopped_reason": ""}
    jobs = [(str(r["code"]), kind, ymd) for r in cfg["regions"]
            for kind in ("trade", "rent") for ymd in months]
    report["requests"] = len(jobs)
    new_trades = []
    start, consecutive_fail = clock(), 0
    for i, (code, kind, ymd) in enumerate(jobs):
        if clock() - start > budget:
            report["stopped_reason"] = f"시간 상한 {budget // 60}분 초과"
        elif consecutive_fail >= max_fail:
            report["stopped_reason"] = f"연속 {max_fail}회 실패 (API 장애 추정)"
        if report["stopped_reason"]:
            report["skipped"] = len(jobs) - i
            log.error("수집 중단: %s, 남은 %d건 건너뜀", report["stopped_reason"], report["skipped"])
            break
        try:
            rows = fetch(kind, code, ymd)
        except Exception as exc:  # 한 구·한 달 실패가 전체를 멈추지 않게
            consecutive_fail += 1
            msg = str(exc).replace(key, "***") if key else str(exc)  # 오류 문구의 URL에서 키 가리기
            log.error("수집 실패 %s %s %s: %s", kind, code, ymd, msg[:300])
            report["errors"].append(f"{kind} {code} {ymd}: {msg[:300]}")
            continue
        consecutive_fail = 0
        report["ok"] += 1
        path = store.path_for(kind, code, ymd)
        before = (pd.read_csv(path, dtype=str, keep_default_na=False)
                  if path.exists() else pd.DataFrame())
        if store.write_month(kind, code, ymd, rows):
            report["changed_files"] += 1
            if kind == "trade":
                after = pd.read_csv(path, dtype=str, keep_default_na=False)
                new_trades.append(alerts.new_rows(before, after))
        report["rows"] += len(rows)
    DERIVED.mkdir(parents=True, exist_ok=True)
    new_df = pd.concat(new_trades, ignore_index=True) if new_trades else pd.DataFrame(
        columns=store.COLUMNS["trade"])
    new_df.to_csv(DERIVED / "new_trades.csv", index=False, lineterminator="\n")
    report["new_trades"] = len(new_df)
    report["finished_at"] = datetime.now(KST).isoformat(timespec="seconds")
    (DERIVED / "collect_log.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
    log.info("수집 완료: %s", {k: report[k] for k in
                               ("requests", "ok", "skipped", "rows", "changed_files", "new_trades")})
    return report


def compute(cfg: dict, as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    trades, rents = store.load("trade"), store.load("rent")
    as_of = as_of or pd.Timestamp(datetime.now(KST).date())
    g, reg = cfg["gap"], cfg.get("regulated_regions", {})
    gaps = metrics.gap_table(trades, rents, as_of, g["window_months"], g["min_sale_samples"],
                             g["min_jeonse_samples"], set(map(str, reg.get("codes", []))),
                             tuple(map(str, reg.get("prefixes", []))))
    DERIVED.mkdir(parents=True, exist_ok=True)
    prev_path = DERIVED / "gap_rank.csv"
    if prev_path.exists():
        prev_path.replace(DERIVED / "gap_rank_prev.csv")
    gaps.to_csv(prev_path, index=False, lineterminator="\n")
    metrics.monthly_trend(trades).to_csv(DERIVED / "monthly_trend.csv", index=False,
                                         lineterminator="\n")
    log.info("계산 완료: 갭 %d행", len(gaps))
    return gaps


def alert(cfg: dict) -> str:
    new_path = DERIVED / "new_trades.csv"
    new = pd.read_csv(new_path, dtype={"sgg_cd": str}) if new_path.exists() else pd.DataFrame()
    watched = alerts.match_watch(new, cfg.get("watch_apartments") or [])
    if not watched.empty and "cancelled" in watched:
        watched = watched[~watched["cancelled"].astype(str).str.lower().eq("true")]
    read = lambda p: pd.read_csv(p) if p.exists() else pd.DataFrame()  # noqa: E731
    crossings = alerts.gap_crossings(read(DERIVED / "gap_rank_prev.csv"),
                                     read(DERIVED / "gap_rank.csv"), cfg["gap"]["alert_below_manwon"])
    text = alerts.compose(watched, crossings)
    alerts.send(text)
    return text


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["run", "collect", "compute", "alert"])
    p.add_argument("--months", nargs="*", help="YYYYMM 목록. 없으면 최근 refetch_months개월")
    p.add_argument("--regions", nargs="*", help="이 시군구코드만 수집 (새 지역 과거 데이터 받을 때)")
    p.add_argument("--budget-minutes", type=int, help="수집 시간 상한(분). 과거 데이터를 많이 받을 때 늘림")
    args = p.parse_args(argv)
    cfg = load_config()
    months = args.months or recent_months(cfg.get("refetch_months", 3))

    if args.command in ("run", "collect"):
        if args.budget_minutes:
            cfg["collect_budget_minutes"] = args.budget_minutes
        if args.regions:
            cfg = {**cfg, "regions": [r for r in cfg["regions"] if str(r["code"]) in args.regions]}
            if not cfg["regions"]:
                sys.exit(f"watchlist에 없는 지역입니다: {args.regions}")
        report = collect(cfg, months)
        if report["ok"] == 0:  # 하나도 못 받음 = 수집 이상 → 실패로 끝내 Actions에 빨간 표시
            reason = report["stopped_reason"] or (report["errors"] or ["원인 불명"])[0]
            alerts.send(f"⚠️ 수집 실패: 성공 0/{report['requests']}건\n{reason}")
            return 1
        if report["skipped"] or report["errors"]:  # 일부만 받음 → 받은 것은 저장하고 경고만
            alerts.send(f"⚠️ 일부만 수집: 성공 {report['ok']}/{report['requests']}건"
                        f"{' · ' + report['stopped_reason'] if report['stopped_reason'] else ''}"
                        "\n다음 실행에서 자동으로 다시 받습니다.")
    if args.command in ("run", "compute"):
        compute(cfg)
    if args.command in ("run", "alert"):
        alert(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
