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


def collect(cfg: dict, months: list[str]) -> dict:
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수가 없습니다 (GitHub Secrets 확인).")
    session = api.requests.Session()
    report = {"started_at": datetime.now(KST).isoformat(timespec="seconds"),
              "months": months, "rows": 0, "changed_files": 0, "errors": []}
    new_trades = []
    for region in cfg["regions"]:
        code = str(region["code"])
        for kind in ("trade", "rent"):
            for ymd in months:
                try:
                    rows = api.fetch(kind, code, ymd, key, session=session)
                except Exception as exc:  # 한 구·한 달 실패가 전체를 멈추지 않게
                    log.error("수집 실패 %s %s %s: %s", kind, code, ymd, exc)
                    report["errors"].append(f"{kind} {code} {ymd}: {exc}")
                    continue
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
    log.info("수집 완료: %s", {k: report[k] for k in ("rows", "changed_files", "new_trades")})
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
    args = p.parse_args(argv)
    cfg = load_config()
    months = args.months or recent_months(cfg.get("refetch_months", 3))

    if args.command in ("run", "collect"):
        report = collect(cfg, months)
        total = len(cfg["regions"]) * 2 * len(months)
        if len(report["errors"]) == total:  # 전부 실패 = 수집 이상
            alerts.send("⚠️ 수집 이상: 모든 요청 실패\n" + report["errors"][0])
            return 1
    if args.command in ("run", "compute"):
        compute(cfg)
    if args.command in ("run", "alert"):
        alert(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
