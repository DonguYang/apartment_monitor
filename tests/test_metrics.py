import pandas as pd
import pytest

from collector import alerts, metrics

AS_OF = pd.Timestamp("2026-11-30")
KEY = "11440|공덕동|1|A"


def trades(rows):
    base = {"sgg_cd": "11440", "umd_nm": "공덕동", "apt_nm": "A", "apt_key": KEY, "area_m2": 84.9,
            "floor": 5, "cancelled": False}
    return pd.DataFrame([{**base, **r, "deal_date": pd.Timestamp(r["deal_date"])} for r in rows])


def rents(rows):
    base = {"sgg_cd": "11440", "umd_nm": "공덕동", "apt_nm": "A", "apt_key": KEY, "area_m2": 84.9,
            "monthly_rent": 0, "contract_type": "신규"}
    return pd.DataFrame([{**base, **r, "deal_date": pd.Timestamp(r["deal_date"])} for r in rows])


@pytest.mark.parametrize("area,band", [(84.97, "84㎡"), (59.9, "59㎡"), (114.8, "114㎡"),
                                       (70.0, "기타"), (None, "기타")])
def test_area_band(area, band):
    assert metrics.area_band(area) == band


def test_gap_uses_new_jeonse_only_and_excludes_cancelled():
    t = trades([{"deal_date": "2026-11-01", "price": 100000},
                {"deal_date": "2026-11-10", "price": 110000},
                {"deal_date": "2026-11-12", "price": 200000, "cancelled": True}])   # 해제 → 제외
    r = rents([{"deal_date": "2026-11-02", "deposit": 80000},
               {"deal_date": "2026-11-03", "deposit": 84000},
               {"deal_date": "2026-11-04", "deposit": 82000},
               {"deal_date": "2026-11-05", "deposit": 50000, "contract_type": "갱신"},  # 제외
               {"deal_date": "2026-11-06", "deposit": 10000, "monthly_rent": 100}])    # 월세 제외
    g = metrics.gap_table(t, r, AS_OF, regulated_prefixes=("11",))
    row = g.iloc[0]
    assert row["sale_median"] == 105000
    assert row["jeonse_median"] == 82000
    assert row["gap"] == 23000
    assert row["jeonse_ratio"] == 78.1
    assert bool(row["reliable"]) and bool(row["regulated"])


def test_gap_window_excludes_old_and_marks_low_samples():
    t = trades([{"deal_date": "2026-05-01", "price": 50000},     # 3개월 밖
                {"deal_date": "2026-11-01", "price": 100000}])
    r = rents([{"deal_date": "2026-11-02", "deposit": 90000}])
    row = metrics.gap_table(t, r, AS_OF).iloc[0]
    assert row["sale_median"] == 100000
    assert not row["reliable"]                                   # 매매 1건, 전세 1건


def test_gap_sorted_reliable_first_then_small_gap():
    t = pd.concat([trades([{"deal_date": "2026-11-01", "price": 100000},
                           {"deal_date": "2026-11-02", "price": 100000}]),
                   trades([{"deal_date": "2026-11-01", "price": 60000}]).assign(apt_key="B")])
    r = pd.concat([rents([{"deal_date": "2026-11-01", "deposit": 70000}] * 3),
                   rents([{"deal_date": "2026-11-01", "deposit": 59000}]).assign(apt_key="B")])
    g = metrics.gap_table(t, r, AS_OF)
    assert list(g["apt_key"]) == [KEY, "B"]       # B는 갭이 더 작지만 표본 부족


def test_outliers_new_high():
    t = trades([{"deal_date": "2026-09-01", "price": 100000},
                {"deal_date": "2026-10-01", "price": 102000},
                {"deal_date": "2026-11-28", "price": 115000}])
    out = metrics.outliers(t, AS_OF, recent_days=7)
    assert len(out) == 1 and bool(out.iloc[0]["new_high"])


def test_new_rows_and_gap_crossing():
    before = pd.DataFrame({"a": ["1", "2"], "b": ["x", "y"]})
    after = pd.DataFrame({"a": ["1", "2", "3"], "b": ["x", "y", "z"]})
    assert alerts.new_rows(before, after)["a"].tolist() == ["3"]

    prev = pd.DataFrame({"apt_key": ["A"], "area_band": ["84㎡"], "gap": [35000], "reliable": [True]})
    curr = pd.DataFrame({"apt_key": ["A"], "area_band": ["84㎡"], "gap": [28000], "reliable": [True]})
    assert len(alerts.gap_crossings(prev, curr, 30000)) == 1
    assert len(alerts.gap_crossings(curr, curr, 30000)) == 0      # 이미 기준 아래였으면 알리지 않음
    assert len(alerts.gap_crossings(pd.DataFrame(), curr, 30000)) == 0   # 첫 실행은 기준선만 저장


def test_fmt_manwon():
    assert alerts.fmt_manwon(123000) == "12억 3,000"
    assert alerts.fmt_manwon(50000) == "5억"
    assert alerts.fmt_manwon(8000) == "8,000만"


def test_gap_history_and_change():
    # 매매는 그대로 10억, 전세가 7억 → 8억으로 오르며 갭이 좁아지는 단지
    t = trades([{"deal_date": d, "price": 100000} for d in
                ["2026-06-10", "2026-06-20", "2026-08-10", "2026-08-20", "2026-11-10", "2026-11-20"]])
    r = rents([{"deal_date": d, "deposit": v} for d, v in
               [("2026-06-05", 70000), ("2026-06-15", 70000), ("2026-06-25", 70000),
                ("2026-11-05", 80000), ("2026-11-15", 80000), ("2026-11-25", 80000)]])
    h = metrics.gap_history(t, r, AS_OF, months=6)
    june = h[h["as_of"] == pd.Timestamp("2026-06-30")].iloc[0]
    assert june["gap"] == 30000
    now = metrics.gap_table(t, r, AS_OF)
    out = metrics.with_gap_change(now, h, AS_OF, months_back=3)    # 8월 말과 비교
    row = out.iloc[0]
    assert row["gap"] == 20000 and row["gap_before"] == 30000 and row["gap_change"] == -10000
