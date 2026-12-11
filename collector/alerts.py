"""새 거래 감지와 텔레그램 알림."""
from __future__ import annotations

import logging
import os

import pandas as pd
import requests

log = logging.getLogger(__name__)


def new_rows(before: pd.DataFrame, after: pd.DataFrame) -> pd.DataFrame:
    """after에만 있는 행 (모든 열이 같은 행은 같은 거래로 본다)."""
    if before.empty:
        return after.copy()
    cols = list(after.columns)
    b = before[cols].astype(str)
    a = after[cols].astype(str)
    merged = a.merge(b.drop_duplicates(), how="left", indicator=True)
    mask = (merged["_merge"] == "left_only").to_numpy()
    return after[mask].copy()


def match_watch(df: pd.DataFrame, watch: list[dict]) -> pd.DataFrame:
    """관심 단지 목록에 맞는 거래. 목록이 비어 있으면 전부."""
    if not watch or df.empty:
        return df
    mask = pd.Series(False, index=df.index)
    for w in watch:
        m = df["apt_nm"].astype(str).str.contains(str(w.get("name", "")), regex=False)
        if w.get("region"):
            m &= df["sgg_cd"].astype(str) == str(w["region"])
        mask |= m
    return df[mask]


def gap_crossings(prev: pd.DataFrame, curr: pd.DataFrame, threshold: int) -> pd.DataFrame:
    """이번에 처음 기준 아래로 내려온 단지 (reliable만).

    이전 결과가 없으면(첫 실행) 비교 기준이 없으므로 알리지 않는다 — 대시보드에서 확인.
    """
    keys = ["apt_key", "area_band"]
    if prev.empty or curr.empty:
        return curr.iloc[0:0]
    now = curr[curr["reliable"].astype(bool) & (curr["gap"] < threshold)]
    before = prev[prev["reliable"].astype(bool) & (prev["gap"] < threshold)][keys]
    merged = now.merge(before, on=keys, how="left", indicator=True)
    return now[(merged["_merge"] == "left_only").to_numpy()]


def fmt_manwon(v: float) -> str:
    v = int(round(v))
    eok, man = divmod(v, 10000)
    if eok and man:
        return f"{eok}억 {man:,}"
    return f"{eok}억" if eok else f"{man:,}만"


def compose(trades: pd.DataFrame, crossings: pd.DataFrame, max_lines: int = 15) -> str:
    lines: list[str] = []
    if not trades.empty:
        lines.append(f"🏠 관심 단지 새 매매 {len(trades)}건")
        for _, r in trades.head(max_lines).iterrows():
            date = pd.Timestamp(r["deal_date"]).strftime("%m/%d")
            lines.append(f"· {date} {r['umd_nm']} {r['apt_nm']} {r['area_m2']}㎡ {r['floor']}층 "
                         f"{fmt_manwon(r['price'])}")
    if not crossings.empty:
        lines.append(f"📉 갭 기준 아래로 들어온 단지 {len(crossings)}곳")
        for _, r in crossings.head(max_lines).iterrows():
            tag = " (규제지역)" if r.get("regulated") else ""
            lines.append(f"· {r['umd_nm']} {r['apt_nm']} {r['area_band']} 갭 {fmt_manwon(r['gap'])} "
                         f"(전세가율 {r['jeonse_ratio']}%){tag}")
    return "\n".join(lines)


def send(text: str) -> bool:
    """TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID가 없으면 로그로만 남긴다."""
    if not text:
        return False
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.info("텔레그램 설정 없음, 알림 내용:\n%s", text)
        return False
    resp = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         json={"chat_id": chat, "text": text}, timeout=15)
    resp.raise_for_status()
    return True
