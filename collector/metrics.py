"""파생 지표 계산. 정의는 docs/02-data-spec.md 5장과 일치해야 한다."""
from __future__ import annotations

import pandas as pd

AREA_BANDS = [39, 49, 59, 74, 84, 102, 114, 135]
BAND_TOLERANCE = 3.0


def area_band(area_m2: float | None) -> str:
    if area_m2 is None or pd.isna(area_m2):
        return "기타"
    nearest = min(AREA_BANDS, key=lambda b: abs(b - area_m2))
    return f"{nearest}㎡" if abs(nearest - area_m2) < BAND_TOLERANCE else "기타"


def _window(df: pd.DataFrame, as_of: pd.Timestamp, months: int) -> pd.DataFrame:
    start = as_of - pd.DateOffset(months=months)
    return df[(df["deal_date"] > start) & (df["deal_date"] <= as_of)]


def valid_sales(trades: pd.DataFrame) -> pd.DataFrame:
    return trades[~trades["cancelled"].astype(bool) & trades["price"].notna()]


def new_jeonse(rents: pd.DataFrame) -> pd.DataFrame:
    """신규(또는 구분 없음) 전세만. 갱신계약 제외 — ADR-003."""
    return rents[(rents["monthly_rent"].fillna(0) == 0)
                 & (rents["contract_type"].fillna("") != "갱신")
                 & rents["deposit"].notna()]


def gap_table(trades: pd.DataFrame, rents: pd.DataFrame, as_of: pd.Timestamp,
              window_months: int = 3, min_sale: int = 2, min_jeonse: int = 3,
              regulated: set[str] | None = None, regulated_prefixes: tuple[str, ...] = ()) -> pd.DataFrame:
    """단지 × 면적대별 갭. reliable 우선, 갭 작은 순으로 정렬."""
    keys = ["apt_key", "area_band"]
    sales = valid_sales(_window(trades, as_of, window_months)).copy()
    jeonse = new_jeonse(_window(rents, as_of, window_months)).copy()
    sales["area_band"] = sales["area_m2"].map(area_band)
    jeonse["area_band"] = jeonse["area_m2"].map(area_band)

    s = sales.groupby(keys).agg(sale_median=("price", "median"), sale_n=("price", "size"),
                                sgg_cd=("sgg_cd", "first"), umd_nm=("umd_nm", "first"),
                                apt_nm=("apt_nm", "first"), last_sale=("deal_date", "max"))
    j = jeonse.groupby(keys).agg(jeonse_median=("deposit", "median"), jeonse_n=("deposit", "size"))
    out = s.join(j, how="inner").reset_index()
    out = out[out["area_band"] != "기타"]
    out["gap"] = out["sale_median"] - out["jeonse_median"]
    out["jeonse_ratio"] = (out["jeonse_median"] / out["sale_median"] * 100).round(1)
    out["reliable"] = (out["sale_n"] >= min_sale) & (out["jeonse_n"] >= min_jeonse)
    regulated = regulated or set()
    out["regulated"] = out["sgg_cd"].astype(str).map(
        lambda c: c in regulated or c.startswith(tuple(regulated_prefixes)))
    out = out.sort_values(["reliable", "gap"], ascending=[False, True], kind="mergesort")
    return out.reset_index(drop=True)


def outliers(trades: pd.DataFrame, as_of: pd.Timestamp, recent_days: int = 7,
             window_months: int = 6, threshold_pct: float = 10.0) -> pd.DataFrame:
    """최근 거래 중 직전 기간 중위값 대비 ±threshold% 이상이거나 신고가인 것."""
    sales = valid_sales(trades).copy()
    sales["area_band"] = sales["area_m2"].map(area_band)
    recent_start = as_of - pd.Timedelta(days=recent_days)
    recent = sales[(sales["deal_date"] > recent_start) & (sales["deal_date"] <= as_of)]
    base = sales[(sales["deal_date"] <= recent_start)
                 & (sales["deal_date"] > recent_start - pd.DateOffset(months=window_months))]
    ref = base.groupby(["apt_key", "area_band"])["price"].agg(ref_median="median", ref_max="max")
    out = recent.join(ref, on=["apt_key", "area_band"], how="inner")
    out["diff_pct"] = ((out["price"] / out["ref_median"] - 1) * 100).round(1)
    out["new_high"] = out["price"] > out["ref_max"]
    out = out[(out["diff_pct"].abs() >= threshold_pct) | out["new_high"]]
    return out.sort_values("deal_date", ascending=False).reset_index(drop=True)


def monthly_trend(trades: pd.DataFrame) -> pd.DataFrame:
    """시군구 × 계약월별 거래 건수와 ㎡당 가격 중위값 (만원/㎡)."""
    sales = valid_sales(trades).copy()
    if sales.empty:
        return pd.DataFrame(columns=["sgg_cd", "month", "count", "price_per_m2"])
    sales["month"] = sales["deal_date"].dt.to_period("M").astype(str)
    sales["ppm2"] = sales["price"] / sales["area_m2"]
    out = sales.groupby(["sgg_cd", "month"]).agg(count=("price", "size"),
                                                 price_per_m2=("ppm2", "median")).reset_index()
    out["price_per_m2"] = out["price_per_m2"].round(1)
    return out


GAP_KEYS = ["apt_key", "area_band"]


def gap_history(trades: pd.DataFrame, rents: pd.DataFrame, end: pd.Timestamp, months: int = 24,
                **gap_kwargs) -> pd.DataFrame:
    """매월 말 기준으로 gap_table을 다시 계산해 이어 붙인 시계열.

    각 시점의 갭은 그 시점 직전 window_months개월 거래로 계산한다 (02-data-spec 5장과 같은 정의).
    """
    points = list(pd.date_range(end - pd.DateOffset(months=months), end, freq="ME"))
    if not points or points[-1] < end:
        points.append(end)
    frames = []
    for as_of in points:
        g = gap_table(trades, rents, as_of, **gap_kwargs)
        if not g.empty:
            frames.append(g.assign(as_of=as_of.normalize()))
    if not frames:
        return pd.DataFrame(columns=GAP_KEYS + ["as_of", "gap"])
    cols = GAP_KEYS + ["as_of", "sgg_cd", "umd_nm", "apt_nm", "sale_median", "jeonse_median",
                       "gap", "jeonse_ratio", "sale_n", "jeonse_n", "reliable"]
    return pd.concat(frames, ignore_index=True)[cols]


def with_gap_change(current: pd.DataFrame, history: pd.DataFrame, as_of: pd.Timestamp,
                    months_back: int = 3) -> pd.DataFrame:
    """현재 갭 표에 'N개월 전 갭'과 변화량(gap_change, 음수 = 좁아짐)을 붙인다."""
    out = current.copy()
    target = as_of - pd.DateOffset(months=months_back)
    past_points = history.loc[history["as_of"] <= target, "as_of"]
    if past_points.empty:
        out["gap_before"] = pd.NA
        out["gap_change"] = pd.NA
        return out
    past = history[history["as_of"] == past_points.max()][GAP_KEYS + ["gap"]]
    out = out.merge(past.rename(columns={"gap": "gap_before"}), on=GAP_KEYS, how="left")
    out["gap_change"] = out["gap"] - out["gap_before"]
    return out
