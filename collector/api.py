"""국토교통부 실거래가 API 호출과 XML 파싱.

필드 정의는 docs/02-data-spec.md 참고.
"""
from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET

import requests

log = logging.getLogger(__name__)

ENDPOINTS = {
    "trade": "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev",
    "rent": "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent",
}
OK_CODES = {"00", "000"}
PAGE_SIZE = 1000
TIMEOUT = (5, 20)  # (연결, 응답) 초 — 느린 서버에서 오래 붙잡히지 않게


class ApiError(RuntimeError):
    """API가 오류 코드를 돌려준 경우. 런북의 표에서 메시지를 찾는다."""


def _text(item: ET.Element, tag: str) -> str:
    el = item.find(tag)
    return (el.text or "").strip() if el is not None else ""


def _int(value: str) -> int | None:
    value = value.replace(",", "").strip()
    return int(value) if value.lstrip("-").isdigit() else None


def _float(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _base(item: ET.Element) -> dict:
    sgg = _text(item, "sggCd")
    umd = _text(item, "umdNm")
    jibun = _text(item, "jibun")
    apt = _text(item, "aptNm")
    y, m, d = _text(item, "dealYear"), _text(item, "dealMonth"), _text(item, "dealDay")
    return {
        "deal_date": f"{int(y):04d}-{int(m):02d}-{int(d):02d}" if y and m and d else "",
        "sgg_cd": sgg,
        "umd_nm": umd,
        "jibun": jibun,
        "apt_nm": apt,
        "apt_key": f"{sgg}|{umd}|{jibun}|{apt}",
        "area_m2": _float(_text(item, "excluUseAr")),
        "floor": _int(_text(item, "floor")),
        "build_year": _int(_text(item, "buildYear")),
    }


def parse_trade(item: ET.Element) -> dict:
    row = _base(item)
    row.update(
        price=_int(_text(item, "dealAmount")),
        cancelled=_text(item, "cdealType").upper() == "O",
        cancel_date=_text(item, "cdealDay"),
        deal_type=_text(item, "dealingGbn"),
    )
    return row


def parse_rent(item: ET.Element) -> dict:
    row = _base(item)
    row.update(
        deposit=_int(_text(item, "deposit")),
        monthly_rent=_int(_text(item, "monthlyRent")) or 0,
        contract_type=_text(item, "contractType"),
        contract_term=_text(item, "contractTerm"),
    )
    return row


PARSERS = {"trade": parse_trade, "rent": parse_rent}


def parse_response(kind: str, xml_text: str) -> tuple[list[dict], int]:
    """XML 응답을 (레코드 목록, 전체 건수)로 바꾼다. 오류 코드면 ApiError."""
    root = ET.fromstring(xml_text)
    code = (root.findtext(".//resultCode") or root.findtext(".//returnReasonCode") or "").strip()
    if code not in OK_CODES:
        msg = root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or xml_text[:200]
        raise ApiError(f"{code}: {msg.strip()}")
    total = int(root.findtext(".//totalCount") or 0)
    rows = [PARSERS[kind](item) for item in root.iter("item")]
    return rows, total


def fetch(kind: str, lawd_cd: str, deal_ymd: str, service_key: str,
          session: requests.Session | None = None, retries: int = 2) -> list[dict]:
    """한 시군구·한 달 치를 페이지를 넘겨 가며 모두 받는다."""
    session = session or requests.Session()
    rows: list[dict] = []
    page = 1
    while True:
        params = {"serviceKey": service_key, "LAWD_CD": lawd_cd, "DEAL_YMD": deal_ymd,
                  "pageNo": page, "numOfRows": PAGE_SIZE}
        for attempt in range(1, retries + 1):
            try:
                resp = session.get(ENDPOINTS[kind], params=params, timeout=TIMEOUT)
                resp.raise_for_status()
                page_rows, total = parse_response(kind, resp.text)
                break
            except (requests.RequestException, ET.ParseError) as exc:
                if attempt == retries:
                    raise
                wait = 2 ** attempt
                log.warning("%s %s %s 재시도 %d/%d (%s), %ds 대기", kind, lawd_cd, deal_ymd,
                            attempt, retries, exc, wait)
                time.sleep(wait)
        rows.extend(page_rows)
        if page * PAGE_SIZE >= total or not page_rows:
            return rows
        page += 1
