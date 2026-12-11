from pathlib import Path

import pytest

from collector import api

FIX = Path(__file__).parent / "fixtures"


def test_parse_trade():
    rows, total = api.parse_response("trade", (FIX / "trade_sample.xml").read_text(encoding="utf-8"))
    assert total == 2
    r = rows[0]
    assert r["deal_date"] == "2026-11-05"
    assert r["price"] == 120000          # 쉼표 제거, 만원
    assert r["area_m2"] == 84.97
    assert r["apt_key"] == "11440|공덕동|100|테스트아파트"
    assert r["cancelled"] is False
    assert rows[1]["cancelled"] is True


def test_parse_rent():
    rows, _ = api.parse_response("rent", (FIX / "rent_sample.xml").read_text(encoding="utf-8"))
    assert [r["contract_type"] for r in rows] == ["신규", "갱신", "신규"]
    assert rows[0]["deposit"] == 95000 and rows[0]["monthly_rent"] == 0
    assert rows[2]["monthly_rent"] == 120


def test_error_code_raises():
    xml = "<response><header><resultCode>30</resultCode><resultMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</resultMsg></header></response>"
    with pytest.raises(api.ApiError, match="SERVICE_KEY"):
        api.parse_response("trade", xml)


def test_gateway_error_format_raises():
    xml = ("<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR"
           "</returnAuthMsg><returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
    with pytest.raises(api.ApiError):
        api.parse_response("trade", xml)
