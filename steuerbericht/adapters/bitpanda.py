"""Adapter für den Bitpanda-Transaktionsexport (CSV oder XLSX, Header ab Zeile 7)."""

from pathlib import Path

import pandas as pd

from .base import finalize, read_head

NAME = "Bitpanda"

_REQUIRED = {"Timestamp", "Transaction Type", "Amount Fiat", "Amount Asset", "Asset", "Asset class"}


def detect(path: Path) -> bool:
    if path.suffix.lower() in (".xlsx", ".xls"):
        try:
            df = pd.read_excel(path, skiprows=6, nrows=1)
            return _REQUIRED.issubset({c.strip() for c in df.columns})
        except Exception:
            return False
    head = read_head(path)
    return "bitpanda" in head.lower() or _REQUIRED.issubset(
        {c.strip().strip('"') for c in head.replace("\n", ",").split(",")}
    )


def load(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path, skiprows=6)
    else:
        df = pd.read_csv(path, skiprows=6)
    df.columns = df.columns.str.strip()

    missing = _REQUIRED - set(df.columns)
    if missing:
        raise ValueError(
            f"Erwartete Bitpanda-Spalten fehlen: {sorted(missing)}. "
            "Ist das ein Bitpanda-Transaktionsexport?"
        )

    if "In/Out" not in df.columns:
        df["In/Out"] = ""
    if "Fee" not in df.columns:
        df["Fee"] = 0
    if "Fee asset" not in df.columns:
        df["Fee asset"] = "EUR"
    return finalize(df)
