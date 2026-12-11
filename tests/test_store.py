from collector import store


def _row(day, price, floor=5):
    return {"deal_date": f"2026-11-{day:02d}", "sgg_cd": "11440", "umd_nm": "공덕동", "jibun": "1",
            "apt_nm": "A", "apt_key": "11440|공덕동|1|A", "area_m2": 84.9, "floor": floor,
            "build_year": 2010, "price": price, "cancelled": False, "cancel_date": "", "deal_type": ""}


def test_same_content_same_file_regardless_of_order(tmp_path):
    rows = [_row(5, 100000), _row(1, 90000), _row(3, 95000)]
    assert store.write_month("trade", "11440", "202611", rows, base=tmp_path) is True
    first = store.path_for("trade", "11440", "202611", tmp_path).read_bytes()
    # 순서만 바뀐 같은 내용 → 변경 없음
    assert store.write_month("trade", "11440", "202611", rows[::-1], base=tmp_path) is False
    assert store.path_for("trade", "11440", "202611", tmp_path).read_bytes() == first


def test_load_roundtrip(tmp_path):
    store.write_month("trade", "11440", "202611", [_row(1, 90000)], base=tmp_path)
    df = store.load("trade", base=tmp_path)
    assert len(df) == 1
    assert df.loc[0, "sgg_cd"] == "11440"           # 앞자리 0이 사라지지 않게 문자열 유지
    assert df.loc[0, "cancelled"] == False          # noqa: E712
    assert str(df["deal_date"].dtype).startswith("datetime64")


def test_load_empty(tmp_path):
    assert store.load("rent", base=tmp_path).empty
