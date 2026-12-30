"""Streamlit 대시보드: 시장 추세 / 관심 지역 / 갭 랭킹 / 단지 상세.

    streamlit run app/dashboard.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from collector import metrics, store  # noqa: E402
from collector.main import load_config  # noqa: E402

st.set_page_config(page_title="아파트 모니터", page_icon="🏠", layout="wide")
DERIVED = store.DATA_DIR / "derived"


def data_version() -> str:
    """수집 로그의 완료 시각. 새 데이터가 커밋되면 값이 바뀌어 캐시가 자동으로 새로 계산된다."""
    p = store.DATA_DIR / "derived" / "collect_log.json"
    return p.read_text(encoding="utf-8") if p.exists() else ""


@st.cache_data(ttl=6 * 3600)
def load_all(version: str = ""):
    return store.load("trade"), store.load("rent")


@st.cache_data(ttl=6 * 3600)
def gap_data(version: str = ""):
    """현재 갭 표(3개월 전 대비 변화 포함)와 24개월 갭 이력."""
    trades, rents = load_all(version)
    cfg = load_config()
    g, reg = cfg["gap"], cfg.get("regulated_regions", {})
    kw = dict(window_months=g["window_months"], min_sale=g["min_sale_samples"],
              min_jeonse=g["min_jeonse_samples"], regulated=set(map(str, reg.get("codes", []))),
              regulated_prefixes=tuple(map(str, reg.get("prefixes", []))))
    as_of = trades["deal_date"].max()
    history = metrics.gap_history(trades, rents, as_of, months=24, **kw)
    current = metrics.with_gap_change(metrics.gap_table(trades, rents, as_of, **kw), history, as_of)
    return current, history


def won(v) -> str:
    if pd.isna(v):
        return "-"
    v = int(round(v))
    eok, man = divmod(v, 10000)
    return f"{eok}억 {man:,}" if eok and man else (f"{eok}억" if eok else f"{man:,}만")


cfg = load_config()
region_names = {str(r["code"]): r["name"] for r in cfg["regions"]}
VERSION = data_version()
trades, rents = load_all(VERSION)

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
gaps, gap_hist = gap_data(VERSION)


def render_detail(apt_key: str, band: str, key: str) -> None:
    """한 단지의 매매·전세 거래, 갭 추이, 최근 거래."""
    t = trades[trades["apt_key"] == apt_key].copy()
    r = rents[rents["apt_key"] == apt_key].copy()
    t["area_band"] = t["area_m2"].map(metrics.area_band)
    r["area_band"] = r["area_m2"].map(metrics.area_band)
    bands = sorted(set(t["area_band"]) | set(r["area_band"]))
    if not bands:
        st.info("거래 기록이 없습니다.")
        return
    band = st.radio("면적대", bands, index=bands.index(band) if band in bands else 0,
                    horizontal=True, key=f"band_{key}_{apt_key}")
    t, r = t[t["area_band"] == band], r[r["area_band"] == band]
    name = (t["apt_nm"].iloc[0] if not t.empty else r["apt_nm"].iloc[0])
    dong = (t["umd_nm"].iloc[0] if not t.empty else r["umd_nm"].iloc[0])
    st.subheader(f"{dong} {name} · {band}")

    row = gaps[(gaps["apt_key"] == apt_key) & (gaps["area_band"] == band)]
    m1, m2, m3, m4, m5 = st.columns(5)
    if row.empty:
        st.caption("최근 3개월에 매매와 신규 전세가 모두 있어야 갭이 계산됩니다.")
    else:
        x = row.iloc[0]
        m1.metric(f"매매 중위값 ({x['sale_n']}건)", won(x["sale_median"]))
        m2.metric(f"신규 전세 중위값 ({x['jeonse_n']}건)", won(x["jeonse_median"]))
        m3.metric("갭", won(x["gap"]),
                  None if pd.isna(x["gap_change"]) else f"{x['gap_change'] / 10000:+.2f}억 (3개월)",
                  delta_color="inverse")
        m4.metric("전세가율", f"{x['jeonse_ratio']}%")
        m5.metric("규제 · 표본", ("규제" if x["regulated"] else "비규제") + " · "
                  + ("충분" if x["reliable"] else "참고용"))

    sales = t[~t["cancelled"]].assign(구분="매매", 가격=lambda d: d["price"] / 10000)
    jeonse = r[r["monthly_rent"] == 0].assign(
        구분=lambda d: d["contract_type"].map(lambda c: "전세(갱신)" if c == "갱신" else "전세(신규)"),
        가격=lambda d: d["deposit"] / 10000)
    pts = pd.concat([sales, jeonse])[["deal_date", "구분", "가격", "floor"]]
    color = alt.Scale(domain=["매매", "전세(신규)", "전세(갱신)"], range=["#d9480f", "#1c7ed6", "#adb5bd"])
    if not pts.empty:
        st.altair_chart(alt.Chart(pts).mark_circle(size=55, opacity=0.8).encode(
            x=alt.X("deal_date:T", title=None, axis=alt.Axis(format="%y.%m")),
            y=alt.Y("가격:Q", scale=alt.Scale(zero=False),
                    axis=alt.Axis(title="억 원", titleAngle=0, titleAlign="left", titleY=-12, titleX=-30)),
            color=alt.Color("구분:N", scale=color),
            tooltip=[alt.Tooltip("deal_date:T", title="계약일"), "구분", alt.Tooltip("가격:Q", format=".2f"),
                     alt.Tooltip("floor:Q", title="층")]).properties(height=320),
            width="stretch")
        st.caption("회색 점(갱신계약)은 인상률 상한이 걸린 가격이라 갭 계산에서 뺍니다.")

    h = gap_hist[(gap_hist["apt_key"] == apt_key) & (gap_hist["area_band"] == band)].copy()
    if len(h) >= 2:
        h["갭(억)"] = h["gap"] / 10000
        h["표본"] = h["reliable"].map({True: "충분", False: "참고용"})
        line = alt.Chart(h).mark_line(color="#495057").encode(
            x=alt.X("as_of:T", title=None, axis=alt.Axis(format="%y.%m")),
            y=alt.Y("갭(억):Q", scale=alt.Scale(zero=False),
                    axis=alt.Axis(title="갭(억)", titleAngle=0, titleAlign="left", titleY=-12, titleX=-30)))
        dots = alt.Chart(h).mark_point(filled=True, size=60).encode(
            x="as_of:T", y="갭(억):Q",
            color=alt.Color("표본:N", scale=alt.Scale(domain=["충분", "참고용"], range=["#212529", "#ced4da"])),
            tooltip=[alt.Tooltip("as_of:T", title="기준월"), alt.Tooltip("갭(억):Q", format=".2f"),
                     alt.Tooltip("jeonse_ratio:Q", title="전세가율"), "sale_n", "jeonse_n"])
        st.markdown("**갭 추이** (매월 말 기준, 직전 3개월 거래)")
        st.altair_chart((line + dots).properties(height=240), width="stretch")

    recent = pts.sort_values("deal_date", ascending=False).head(30)
    st.dataframe(recent.rename(columns={"deal_date": "계약일", "가격": "가격(억)", "floor": "층"}),
                 hide_index=True, width="stretch",
                 column_config={"계약일": st.column_config.DateColumn(format="YYYY-MM-DD"),
                                "가격(억)": st.column_config.NumberColumn(format="%.2f")})


tab_trend, tab_watch, tab_gap, tab_detail = st.tabs(
    ["📈 시장 추세", "📍 관심 지역", "📉 갭 랭킹", "🏢 단지 상세"])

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
    g = cfg["gap"]
    c0, c1, c2, c3, c4 = st.columns([2, 2, 1.3, 1.3, 1.6])
    pick = c0.multiselect("지역", list(region_names), format_func=region_names.get)
    band = c1.multiselect("면적대", sorted(gaps["area_band"].unique()))
    only_reliable = c2.checkbox("표본 충분만", True)
    hide_regulated = c3.checkbox("규제지역 제외", False)
    order = c4.selectbox("정렬", ["갭 작은 순", "갭이 많이 좁아진 순", "전세가율 높은 순"])
    view = gaps[gaps["sgg_cd"].isin(pick)] if pick else gaps
    if only_reliable:
        view = view[view["reliable"]]
    if hide_regulated:
        view = view[~view["regulated"]]
    if band:
        view = view[view["area_band"].isin(band)]
    if order == "갭이 많이 좁아진 순":
        view = view.sort_values("gap_change", na_position="last")
    elif order == "전세가율 높은 순":
        view = view.sort_values("jeonse_ratio", ascending=False)
    view = view.head(200).reset_index(drop=True)
    st.caption(f"기준일 {as_of:%Y-%m-%d} · 최근 {g['window_months']}개월 · 매매 중위값 − 신규 전세 중위값 "
               "(갱신계약 제외) · 3개월 변화가 음수면 갭이 좁아진 것 · **행을 누르면 아래에 단지 상세**")
    table = pd.DataFrame({
        "지역": view["sgg_cd"].map(region_names), "동": view["umd_nm"], "단지": view["apt_nm"],
        "면적": view["area_band"], "매매(억)": view["sale_median"] / 10000,
        "전세(억)": view["jeonse_median"] / 10000, "갭(억)": view["gap"] / 10000,
        "3개월 변화(억)": pd.to_numeric(view["gap_change"], errors="coerce") / 10000, "전세가율%": view["jeonse_ratio"],
        "매매n": view["sale_n"], "전세n": view["jeonse_n"], "규제": view["regulated"]})
    num = st.column_config.NumberColumn(format="%.2f")
    event = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun",
                         selection_mode="single-row", key="gap_table",
                         column_config={c: num for c in ["매매(억)", "전세(억)", "갭(억)", "3개월 변화(억)"]})
    if not hide_regulated and view["regulated"].any():
        st.caption("⚠️ 규제지역 단지는 원칙적으로 2년 실거주 의무가 있어 갭투자가 제한됩니다.")
    rows = event.selection.rows if event and event.selection else []
    if rows:
        sel = view.iloc[rows[0]]
        st.divider()
        render_detail(sel["apt_key"], sel["area_band"], key="from_gap")

with tab_detail:
    c1, c2, c3 = st.columns(3)
    region = c1.selectbox("지역", list(region_names), format_func=region_names.get, key="d_region")
    pool = pd.concat([trades[["sgg_cd", "umd_nm", "apt_nm", "apt_key"]],
                      rents[["sgg_cd", "umd_nm", "apt_nm", "apt_key"]]])
    pool = pool[pool["sgg_cd"] == region].drop_duplicates("apt_key")
    dong = c2.selectbox("법정동", sorted(pool["umd_nm"].unique()), key=f"d_dong_{region}")
    apts = pool[pool["umd_nm"] == dong].sort_values("apt_nm")
    labels = dict(zip(apts["apt_key"], apts["apt_nm"]))
    apt_key = c3.selectbox("단지", list(labels), format_func=labels.get, key=f"d_apt_{region}_{dong}")
    if apt_key:
        render_detail(apt_key, "84㎡", key="tab")
