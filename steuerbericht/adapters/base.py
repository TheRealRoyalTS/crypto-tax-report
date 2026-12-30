"""
Adapter-Basis: Jeder Börsen-Adapter normalisiert den jeweiligen Export in das
kanonische Transaktionsschema, das die FIFO-Berechnung erwartet.

Kanonische Spalten (DataFrame):
    Timestamp         tz-aware datetime (UTC)
    Transaction Type  'buy' | 'sell' | 'trade' | 'reward'
                      ('reward' = Staking-Belohnung o. Ä.: Anschaffung zum
                      Marktwert, zugleich Einkünfte nach § 22 Nr. 3 EStG)
    In/Out            'incoming' | 'outgoing' (relevant für 'trade')
    Amount Fiat       Betrag in EUR (Erlös bzw. Kaufpreis, ohne Gebühr)
    Amount Asset      Menge des Assets
    Asset             Ticker, z. B. 'BTC'
    Asset class       'Cryptocurrency' oder 'Fremdwährung' (z. B. USD);
                      andere Zeilen werden ignoriert
    Fee               Gebühr (Zahl, 0 wenn keine)
    Fee asset         Währung der Gebühr, z. B. 'EUR' oder 'BEST'

Ein Adapter implementiert zwei Funktionen:
    detect(path) -> bool     Erkennt, ob die Datei zu dieser Börse gehört
    load(path) -> DataFrame  Liefert das kanonische Schema
"""

from itertools import islice
from pathlib import Path

import pandas as pd

CANONICAL_COLUMNS = [
    "Timestamp", "Transaction Type", "In/Out", "Amount Fiat",
    "Amount Asset", "Asset", "Asset class", "Fee", "Fee asset",
]


def read_head(path: Path, lines: int = 12) -> str:
    """Liest die ersten Zeilen einer Datei zur Formaterkennung (nur Text-Dateien)."""
    if path.suffix.lower() in (".xlsx", ".xls"):
        return ""
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            return "".join(islice(f, lines))
    except OSError:
        return ""


def finalize(df: pd.DataFrame) -> pd.DataFrame:
    """Sortiert, typisiert und validiert das kanonische Schema."""
    missing = set(CANONICAL_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"Adapter lieferte unvollständiges Schema, es fehlen: {sorted(missing)}")
    df = df[CANONICAL_COLUMNS].copy()
    df["Timestamp"] = pd.to_datetime(df["Timestamp"], utc=True)
    for col in ("Amount Fiat", "Amount Asset", "Fee"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    df.sort_values(by="Timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df
