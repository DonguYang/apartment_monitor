"""구×월 CSV 저장. 정렬을 고정해 같은 내용이면 파일도 같게 만든다 (ADR-001)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

COLUMNS = {
    "trade": ["deal_date", "sgg_cd", "umd_nm", "jibun", "apt_nm", "apt_key", "area_m2",
              "floor", "build_year", "price", "cancelled", "cancel_date", "deal_type"],
    "rent": ["deal_date", "sgg_cd", "umd_nm", "jibun", "apt_nm", "apt_key", "area_m2",
             "floor", "build_year", "deposit", "monthly_rent", "contract_type", "contract_term"],
}
SORT_KEYS = {
    "trade": ["deal_date", "apt_key", "area_m2", "floor", "price"],
    "rent": ["deal_date", "apt_key", "area_m2", "floor", "deposit", "monthly_rent"],
}
DTYPES = {"sgg_cd": str, "jibun": str, "cancel_date": str, "contract_type": str,
          "contract_term": str, "deal_type": str}


def path_for(kind: str, lawd_cd: str, deal_ymd: str, base: Path | None = None) -> Path:
    return (base or DATA_DIR) / "raw" / kind / lawd_cd / f"{deal_ymd}.csv"


def to_frame(kind: str, rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLUMNS[kind])
    df = df.sort_values(SORT_KEYS[kind], kind="mergesort", na_position="last")
    return df.reset_index(drop=True)


def write_month(kind: str, lawd_cd: str, deal_ymd: str, rows: list[dict],
                base: Path | None = None) -> bool:
    """한 달 치를 덮어쓴다. 내용이 바뀌었으면 True."""
    path = path_for(kind, lawd_cd, deal_ymd, base)
    path.parent.mkdir(parents=True, exist_ok=True)
    new_text = to_frame(kind, rows).to_csv(index=False, lineterminator="\n")
    if path.exists() and path.read_text(encoding="utf-8") == new_text:
        return False
    path.write_text(new_text, encoding="utf-8")
    return True


def load(kind: str, base: Path | None = None, regions: list[str] | None = None) -> pd.DataFrame:
    """저장된 모든 월 파일을 하나로 읽는다."""
    root = (base or DATA_DIR) / "raw" / kind
    files = sorted(root.glob("*/*.csv")) if root.exists() else []
    if regions:
        files = [f for f in files if f.parent.name in regions]
    frames = [pd.read_csv(f, dtype=DTYPES, keep_default_na=False, na_values=[""]) for f in files]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=COLUMNS[kind])
    df = pd.concat(frames, ignore_index=True)
    df["deal_date"] = pd.to_datetime(df["deal_date"])
    for col in ("contract_type", "contract_term", "cancel_date", "deal_type"):
        if col in df:
            df[col] = df[col].fillna("")
    if "cancelled" in df:
        df["cancelled"] = df["cancelled"].astype(str).str.lower().eq("true")
    return df
