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


# --- 수집 안전장치 (collector.main.collect) ---
import pytest

from collector import main


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DERIVED", tmp_path / "derived")
    return {"regions": [{"code": "11440"}, {"code": "41310"}], "max_consecutive_failures": 3,
            "collect_budget_minutes": 1}


def test_collect_stops_after_consecutive_failures(sandbox):
    calls = []

    def down(kind, code, ymd):
        calls.append(ymd)
        raise TimeoutError("응답 없음")

    report = main.collect(sandbox, ["202611", "202612"], fetch=down)
    assert len(calls) == 3                       # 3번 연속 실패 후 중단
    assert report["ok"] == 0 and report["skipped"] == 8 - 3
    assert "연속" in report["stopped_reason"]


def test_collect_time_budget_keeps_what_succeeded(sandbox):
    now = [0.0]

    def slow(kind, code, ymd):
        now[0] += 25                             # 요청마다 25초 걸린다고 가정
        return [_row(1, 90000)] if kind == "trade" else []

    report = main.collect(sandbox, ["202611", "202612"], fetch=slow, clock=lambda: now[0])
    assert report["ok"] == 3                     # 60초 상한 안에 3건 성공
    assert report["skipped"] == 5 and "시간 상한" in report["stopped_reason"]
    assert report["changed_files"] >= 1          # 받은 것은 저장됨


def test_collect_recovers_after_single_failure(sandbox):
    state = {"n": 0}

    def flaky(kind, code, ymd):
        state["n"] += 1
        if state["n"] == 2:
            raise TimeoutError("한 번 실패")
        return []

    report = main.collect(sandbox, ["202611", "202612"], fetch=flaky)
    assert report["ok"] == 7 and len(report["errors"]) == 1 and report["skipped"] == 0
