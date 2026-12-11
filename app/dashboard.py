"""Streamlit 대시보드: 시장 추세 / 관심 지역 / 갭 랭킹.

    streamlit run app/dashboard.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from collector import metrics, store  # noqa: E402
from collector.main import load_config  # noqa: E402

st.set_page_config(page_title="아파트 모니터", page_icon="🏠", layout="wide")
DERIVED = store.DATA_DIR / "derived"


@st.cache_data(ttl=3600)
def load_all():
    return store.load("trade"), store.load("rent")


def won(v) -> str:
    if pd.isna(v):
        return "-"
    v = int(round(v))
    eok, man = divmod(v, 10000)
    return f"{eok}억 {man:,}" if eok and man else (f"{eok}억" if eok else f"{man:,}만")


cfg = load_config()
region_names = {str(r["code"]): r["name"] for r in cfg["regions"]}
trades, rents = load_all()

st.title("🏠 아파트 모니터")
log_path = DERIVED / "collect_log.json"
if log_path.exists():
    log = json.loads(log_path.read_text(encoding="utf-8"))
    st.caption(f"마지막 수집 {log.get('finished_at', '-')} · 오류 {len(log.get('errors', []))}건 · "
               "실거래는 신고 기한(30일)만큼 늦게 반영됩니다.")

if trades.empty:
    st.info("아직 수집된 데이터가 없습니다. Actions에서 collect 워크플로를 실행하세요.")
    st.stop()

as_of = trades["deal_date"].max()
tab_trend, tab_watch, tab_gap = st.tabs(["📈 시장 추세", "📍 관심 지역", "📉 갭 랭킹"])

with tab_trend:
    trend = metrics.monthly_trend(trades)
    trend["지역"] = trend["sgg_cd"].map(region_names).fillna(trend["sgg_cd"])
    last_month = as_of.strftime("%Y-%m")
    st.subheader("㎡당 매매가 중위값 (만원)")
    st.line_chart(trend.pivot(index="month", columns="지역", values="price_per_m2"))
    st.subheader("월별 매매 건수")
    st.bar_chart(trend.pivot(index="month", columns="지역", values="count"))
    st.caption(f"{last_month}은(는) 신고가 덜 들어온 집계 중인 달입니다.")

with tab_watch:
    col1, col2 = st.columns([1, 3])
    region = col1.selectbox("지역", list(region_names), format_func=region_names.get)
    region_cfg = next(r for r in cfg["regions"] if str(r["code"]) == region)
    dongs_all = sorted(trades.loc[trades["sgg_cd"] == region, "umd_nm"].dropna().unique())
    focus = [d for d in region_cfg.get("focus_dongs", []) if d in dongs_all]
    dongs = col1.multiselect("법정동 (비우면 전체)", dongs_all, default=focus, key=f"dong_{region}")
    days = col1.slider("최근 며칠", 7, 90, 30)
    in_region = trades[(trades["sgg_cd"] == region)
                       & (trades["umd_nm"].isin(dongs) if dongs else True)]
    sub = in_region[in_region["deal_date"] > as_of - pd.Timedelta(days=days)].copy()
    sub["면적대"] = sub["area_m2"].map(metrics.area_band)
    out = metrics.outliers(in_region, as_of, recent_days=days,
                           window_months=cfg["outlier"]["window_months"],
                           threshold_pct=cfg["outlier"]["threshold_pct"])
    col2.metric("기간 내 매매", f"{(~sub['cancelled']).sum()}건",
                f"해제 {sub['cancelled'].sum()}건", delta_color="off")
    st.subheader("이상 거래 · 신고가")
    st.dataframe(out[["deal_date", "umd_nm", "apt_nm", "area_band", "floor", "price",
                      "ref_median", "diff_pct", "new_high"]], hide_index=True, width="stretch")
    st.subheader("최근 거래")
    st.dataframe(sub.sort_values("deal_date", ascending=False)[
        ["deal_date", "umd_nm", "apt_nm", "면적대", "area_m2", "floor", "price", "cancelled"]],
        hide_index=True, width="stretch")

with tab_gap:
    g, reg = cfg["gap"], cfg.get("regulated_regions", {})
    gaps = metrics.gap_table(trades, rents, as_of, g["window_months"], g["min_sale_samples"],
                             g["min_jeonse_samples"], set(map(str, reg.get("codes", []))),
                             tuple(map(str, reg.get("prefixes", []))))
    c0, c1, c2, c3 = st.columns(4)
    pick = c0.multiselect("지역", list(region_names), format_func=region_names.get)
    only_reliable = c1.checkbox("표본 충분한 단지만", True)
    hide_regulated = c2.checkbox("규제지역(토허구역) 제외", False)
    band = c3.multiselect("면적대", sorted(gaps["area_band"].unique()))
    view = gaps[gaps["sgg_cd"].isin(pick)] if pick else gaps
    if only_reliable:
        view = view[view["reliable"]]
    if hide_regulated:
        view = view[~view["regulated"]]
    if band:
        view = view[view["area_band"].isin(band)]
    st.caption(f"기준일 {as_of:%Y-%m-%d} · 최근 {g['window_months']}개월 · "
               "매매 중위값 − 신규 전세 중위값 (갱신계약 제외) · 갭 작은 순")
    show = view.assign(
        지역=view["sgg_cd"].map(region_names), 매매=view["sale_median"].map(won),
        전세=view["jeonse_median"].map(won), 갭=view["gap"].map(won))
    st.dataframe(show[["지역", "umd_nm", "apt_nm", "area_band", "매매", "전세", "갭",
                       "jeonse_ratio", "sale_n", "jeonse_n", "regulated"]].head(200),
                 hide_index=True, width="stretch")
    if hide_regulated is False and view["regulated"].any():
        st.warning("규제지역 단지는 원칙적으로 2년 실거주 의무가 있어 갭투자가 제한됩니다.")
