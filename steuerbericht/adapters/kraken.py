"""
Adapter für den Kraken-Trades-Export (trades.csv).

Erwartete Spalten: txid, ordertxid, pair, time, type, ordertype, price,
cost, fee, vol, margin, misc, ledgers (Reihenfolge egal).

Unterstützt werden EUR-Paare (z. B. XXBTZEUR, XBTEUR, ETHEUR). Trades in
anderen Quote-Währungen werden übersprungen und gemeldet, da ohne
EUR-Umrechnung keine Kostenbasis gebildet werden kann.
"""

from pathlib import Path

import pandas as pd

from .base import finalize, read_head

NAME = "Kraken"

_REQUIRED = {"txid", "pair", "time", "type", "cost", "fee", "vol"}

# Kraken-Altcodes → gebräuchliche Ticker
_ASSET_ALIASES = {"XBT": "BTC", "XDG": "DOGE"}


def detect(path: Path) -> bool:
    if path.suffix.lower() in (".xlsx", ".xls"):
        return False
    head = read_head(path, lines=2)
    header = {c.strip().strip('"').lower() for c in head.split("\n")[0].split(",")}
    return _REQUIRED.issubset(header)


def _split_pair(pair: str) -> tuple[str, str] | None:
    """'XXBTZEUR' → ('BTC', 'EUR'); None, wenn keine EUR-Quote erkennbar."""
    p = pair.strip().upper().replace("/", "")
    for quote in ("ZEUR", "EUR"):
        if p.endswith(quote):
            base = p[: -len(quote)]
            if len(base) >= 4 and base.startswith(("X", "Z")):
                base = base[1:]
            return _ASSET_ALIASES.get(base, base), "EUR"
    return None


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = df.columns.str.strip().str.lower()

    missing = _REQUIRED - set(df.columns)
    if missing:
        raise ValueError(f"Erwartete Kraken-Spalten fehlen: {sorted(missing)}.")

    rows = []
    skipped_pairs: set[str] = set()
    for _, r in df.iterrows():
        parsed = _split_pair(str(r["pair"]))
        if parsed is None:
            skipped_pairs.add(str(r["pair"]))
            continue
        asset, _ = parsed
        tx_type = str(r["type"]).strip().lower()
        if tx_type not in ("buy", "sell"):
            continue
        rows.append({
            "Timestamp": r["time"],
            "Transaction Type": tx_type,
            "In/Out": "incoming" if tx_type == "buy" else "outgoing",
            "Amount Fiat": abs(float(r["cost"])),
            "Amount Asset": abs(float(r["vol"])),
            "Asset": asset,
            "Asset class": "Cryptocurrency",
            "Fee": abs(float(r["fee"])),
            "Fee asset": "EUR",  # bei EUR-Paaren fällt die Gebühr in EUR an
        })

    if skipped_pairs:
        print(
            "HINWEIS (Kraken): Nicht-EUR-Paare übersprungen (keine EUR-Kostenbasis "
            f"ableitbar): {', '.join(sorted(skipped_pairs))}"
        )

    return finalize(pd.DataFrame(rows))
