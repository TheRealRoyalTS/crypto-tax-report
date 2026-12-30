"""
Adapter für den Kraken-Ledger-Export (ledgers.csv).

Erwartete Spalten: txid, refid, time, type, asset, amount, fee, balance
(Reihenfolge egal). Optional, aber für Nicht-EUR-Vorgänge nötig: amountusd,
feeusd (Kraken liefert diese Spalten in neueren Exporten).

Anders als trades.csv enthält das Ledger *alle* Kontobewegungen:
- Trades in beliebigen Quote-Währungen (EUR, USD, USDC, Krypto/Krypto)
- Instant-Käufe/-Verkäufe (spend/receive) und Dust-Sweeping
- Staking-Rewards (earn/reward bzw. staking)
- Ein- und Auszahlungen

Buchungen mit derselben refid bilden einen Vorgang (z. B. Trade: eine
negative und eine positive Zeile; Dust-Sweeping: viele negative, eine positive).

EUR-Bewertung je Vorgang:
- Ist EUR beteiligt, gilt der exakte EUR-Betrag.
- Sonst wird der USD-Gegenwert (USD-Betrag bzw. Krakens amountusd) mit dem
  EUR/USD-Kurs umgerechnet. Der Kurs wird aus den EUR-Buchungen desselben
  Ledgers abgeleitet (amountusd / amount) und zeitlich interpoliert.

Gebühren: Wird die Gebühr in der abgegebenen Währung bezahlt, ist sie in der
abgegebenen Menge enthalten (die Gebühr-Einheiten werden mit veräußert). Wird
sie in der erhaltenen Währung abgezogen, zählt nur die Netto-Menge als
Anschaffung und als Erlös. EUR-Gebühren werden wie im übrigen Tool
behandelt (erhöhen Anschaffungskosten bzw. mindern den Erlös).

Nicht-EUR-Fiat (z. B. USD) wird als Fremdwährung (Asset class
'Fremdwährung') im FIFO-Bestand geführt, da der Tausch von Fremdwährung
innerhalb eines Jahres ein privates Veräußerungsgeschäft sein kann
(§ 23 Abs. 1 S. 1 Nr. 2 EStG).
"""

from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from .base import finalize, read_head

NAME = "Kraken (Ledger)"

_REQUIRED = {"txid", "refid", "time", "type", "asset", "amount", "fee", "balance"}

# Kraken-Altcodes → gebräuchliche Ticker
_ASSET_ALIASES = {
    "XXBT": "BTC", "XBT": "BTC", "XETH": "ETH", "ETH2": "ETH", "XXDG": "DOGE", "XDG": "DOGE",
    "XXRP": "XRP", "XLTC": "LTC", "XXLM": "XLM", "XXMR": "XMR", "XETC": "ETC", "XZEC": "ZEC",
    "XREP": "REP", "XMLN": "MLN", "XXTZ": "XTZ",
    "ZEUR": "EUR", "ZUSD": "USD", "ZGBP": "GBP", "ZCAD": "CAD", "ZJPY": "JPY", "ZCHF": "CHF",
    "ZAUD": "AUD",
}
_FIAT = {"EUR", "USD", "GBP", "CAD", "JPY", "CHF", "AUD"}

# Vorgangstypen, die als Tausch (Abgang ↔ Zugang) ausgewertet werden
_EXCHANGE_TYPES = {"trade", "spend", "receive"}
# Rein interne Umbuchungen (Spot ↔ Earn/Staking), steuerlich ohne Bedeutung
_INTERNAL_TYPES = {"transfer"}
_INTERNAL_EARN_SUBTYPES = {"allocation", "deallocation", "autoallocation", "migration"}

_EPS = 1e-12


def detect(path: Path) -> bool:
    if path.suffix.lower() in (".xlsx", ".xls"):
        return False
    head = read_head(path, lines=2)
    header = {c.strip().strip('"').lower() for c in head.split("\n")[0].split(",")}
    return _REQUIRED.issubset(header)


def normalize_asset(asset: str) -> str:
    """'XXBT' → 'BTC', 'DOT.S' → 'DOT', 'ETH2.S' → 'ETH'."""
    a = str(asset).strip().upper().split(".")[0]
    return _ASSET_ALIASES.get(a, a)


class EurUsdRate:
    """EUR/USD-Kurs (USD je 1 EUR), interpoliert aus Stützpunkten des Ledgers."""

    def __init__(self, times: pd.Series, rates: pd.Series):
        t = np.array([ts.value for ts in times], dtype="int64")
        order = np.argsort(t)
        self._t = t[order]
        self._r = rates.to_numpy(dtype=float)[order]

    @classmethod
    def from_ledger(cls, df: pd.DataFrame) -> "EurUsdRate | None":
        if "amountusd" not in df.columns:
            return None
        eur = df[(df["asset"] == "EUR") & df["amountusd"].notna() & (df["amount"].abs() >= 1)]
        if eur.empty:
            return None
        return cls(eur["time"], eur["amountusd"] / eur["amount"])

    @property
    def anchors(self) -> int:
        return len(self._t)

    def __call__(self, ts: pd.Timestamp) -> float:
        return float(np.interp(ts.value, self._t, self._r))


def _usd_value(row: pd.Series) -> float | None:
    """Brutto-USD-Gegenwert einer Buchung (ohne Gebühr), falls bestimmbar."""
    if row["asset"] == "USD":
        return abs(row["amount"])
    v = row.get("amountusd")
    return None if pd.isna(v) else abs(float(v))


def _usd_fee(row: pd.Series) -> float | None:
    if row["fee"] <= 0:
        return 0.0
    if row["asset"] == "USD":
        return row["fee"]
    v = row.get("feeusd")
    if not pd.isna(v):
        return abs(float(v))
    gross = _usd_value(row)
    if gross is None or abs(row["amount"]) < _EPS:
        return None
    return row["fee"] * gross / abs(row["amount"])


def _asset_class(asset: str) -> str:
    return "Fremdwährung" if asset in _FIAT else "Cryptocurrency"


def _row(ts, tx_type, in_out, eur, qty, asset, fee_eur=0.0) -> dict:
    return {
        "Timestamp": ts,
        "Transaction Type": tx_type,
        "In/Out": in_out,
        "Amount Fiat": eur,
        "Amount Asset": qty,
        "Asset": asset,
        "Asset class": _asset_class(asset),
        "Fee": fee_eur,
        "Fee asset": "EUR",
    }


def _split(total: float, weights: list[float]) -> list[float]:
    if not weights:
        return []
    s = sum(weights)
    if s <= _EPS:
        return [total / len(weights)] * len(weights)
    return [total * w / s for w in weights]


def _exchange_rows(group: pd.DataFrame, rate: EurUsdRate | None) -> list[dict] | None:
    """Wandelt einen Tauschvorgang (eine refid) in kanonische Zeilen. None = nicht bewertbar."""
    ts = group["time"].iloc[0]
    outs = group[group["amount"] < 0]
    ins = group[group["amount"] > 0]
    eur_out = outs[outs["asset"] == "EUR"]
    eur_in = ins[ins["asset"] == "EUR"]
    nx_out = outs[outs["asset"] != "EUR"]
    nx_in = ins[ins["asset"] != "EUR"]

    out_qty = [abs(r.amount) + r.fee for r in nx_out.itertuples()]
    in_qty = [r.amount - r.fee for r in nx_in.itertuples()]
    out_w = [_usd_value(r) or 0.0 for _, r in nx_out.iterrows()]
    in_w = [max((_usd_value(r) or 0.0) - (_usd_fee(r) or 0.0), 0.0) for _, r in nx_in.iterrows()]

    rows: list[dict] = []
    if not eur_out.empty and nx_out.empty:
        # Kauf mit EUR: Anschaffungskosten = EUR-Betrag, EUR-Gebühr erhöht sie
        gross, fee = float(eur_out["amount"].abs().sum()), float(eur_out["fee"].sum())
        for q, g, f, (_, r) in zip(in_qty, _split(gross, in_w), _split(fee, in_w), nx_in.iterrows()):
            rows.append(_row(ts, "buy", "incoming", g, q, r["asset"], f))
        return rows
    if not eur_in.empty and nx_in.empty:
        # Verkauf gegen EUR: Erlös = EUR-Betrag, EUR-Gebühr mindert ihn
        gross, fee = float(eur_in["amount"].sum()), float(eur_in["fee"].sum())
        for q, g, f, (_, r) in zip(out_qty, _split(gross, out_w), _split(fee, out_w), nx_out.iterrows()):
            rows.append(_row(ts, "sell", "outgoing", g, q, r["asset"], f))
        return rows

    # Sonst (kein EUR oder EUR gemischt mit anderen Beständen auf derselben Seite):
    # Wert der netto erhaltenen Bestände in USD → EUR
    if rate is None or any(_usd_value(r) is None for _, r in group.iterrows()):
        return None
    if not ins.empty and (ins["asset"] == "USD").all():
        trade_usd = float(ins["amount"].sum())
    elif not outs.empty and (outs["asset"] == "USD").all():
        trade_usd = float(outs["amount"].abs().sum())
    elif not outs.empty:
        trade_usd = sum(_usd_value(r) for _, r in outs.iterrows())
    else:
        trade_usd = sum(_usd_value(r) for _, r in ins.iterrows())
    in_fees = [_usd_fee(r) for _, r in ins.iterrows()]
    if any(f is None for f in in_fees):
        return None
    value_eur = max(trade_usd - sum(in_fees), 0.0) / rate(ts)

    # Aufteilung auf alle Positionen je Seite (inkl. EUR), ausgegeben nur Nicht-EUR
    all_out_w = [_usd_value(r) for _, r in outs.iterrows()]
    all_in_w = [max(_usd_value(r) - f, 0.0) for (_, r), f in zip(ins.iterrows(), in_fees)]
    for (_, r), v in zip(outs.iterrows(), _split(value_eur, all_out_w)):
        if r["asset"] != "EUR":
            rows.append(_row(ts, "trade", "outgoing", v, abs(r["amount"]) + r["fee"], r["asset"]))
    for (_, r), v in zip(ins.iterrows(), _split(value_eur, all_in_w)):
        if r["asset"] != "EUR":
            rows.append(_row(ts, "trade", "incoming", v, r["amount"] - r["fee"], r["asset"]))
    return rows


def _reward_row(r: pd.Series, rate: EurUsdRate | None) -> dict | None:
    qty = r["amount"] - r["fee"]
    if r["asset"] == "EUR":
        return None  # EUR-Zinsen o. Ä. sind kein Bestand für den FIFO
    usd, fee_usd = _usd_value(r), _usd_fee(r)
    if usd is None or fee_usd is None or rate is None:
        return None
    return _row(r["time"], "reward", "incoming", max(usd - fee_usd, 0.0) / rate(r["time"]), qty, r["asset"])


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = df.columns.str.strip().str.lower()

    missing = _REQUIRED - set(df.columns)
    if missing:
        raise ValueError(f"Erwartete Kraken-Ledger-Spalten fehlen: {sorted(missing)}.")

    df["asset"] = df["asset"].map(normalize_asset)
    df["type"] = df["type"].astype(str).str.strip().str.lower()
    subtype = df["subtype"] if "subtype" in df.columns else pd.Series("", index=df.index)
    df["subtype"] = subtype.astype(object).fillna("").astype(str).str.strip().str.lower()
    df["time"] = pd.to_datetime(df["time"], utc=True, format="mixed")
    for col in ("amount", "fee"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    for col in ("amountusd", "feeusd"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    rate = EurUsdRate.from_ledger(df)

    rows: list[dict] = []
    unvalued: list[str] = []
    ignored = Counter()
    transfers_ext: list[str] = []

    exchange = df[df["type"].isin(_EXCHANGE_TYPES)]
    for refid, group in exchange.groupby("refid", sort=False):
        result = _exchange_rows(group, rate)
        if result is None:
            unvalued.append(f"{group['time'].iloc[0].date()} {refid} ({', '.join(sorted(set(group['asset'])))})")
        else:
            rows.extend(result)

    for _, r in df[~df["type"].isin(_EXCHANGE_TYPES)].iterrows():
        t, st = r["type"], r["subtype"]
        if t == "staking" or (t == "earn" and st == "reward"):
            reward = _reward_row(r, rate)
            if reward is not None:
                rows.append(reward)
            elif r["asset"] != "EUR":
                unvalued.append(f"{r['time'].date()} Reward {r['asset']}")
        elif t in _INTERNAL_TYPES or (t == "earn" and st in _INTERNAL_EARN_SUBTYPES):
            continue
        elif t in ("deposit", "withdrawal"):
            if r["asset"] != "EUR":
                transfers_ext.append(f"{r['time'].date()} {t} {abs(r['amount']):.8g} {r['asset']}")
        else:
            ignored[t] += 1

    if rate is not None:
        print(f"HINWEIS (Kraken Ledger): EUR/USD-Kurs aus {rate.anchors} EUR-Buchungen des Ledgers "
              "abgeleitet (zeitlich interpoliert).")
    if unvalued:
        print("WARNUNG (Kraken Ledger): Nicht in EUR bewertbar, übersprungen "
              f"(fehlende amountusd-Spalte oder EUR-Buchungen?): {'; '.join(unvalued)}")
    if transfers_ext:
        print("HINWEIS (Kraken Ledger): Ein-/Auszahlungen von Nicht-EUR-Beständen werden nicht verbucht "
              "(Transfers von/zu eigenen Wallets – Kaufhistorie ggf. in anderem Export): "
              + "; ".join(transfers_ext))
    if ignored:
        print("HINWEIS (Kraken Ledger): Nicht unterstützte Buchungstypen ignoriert: "
              + ", ".join(f"{k} ({v}×)" for k, v in sorted(ignored.items())))

    if not rows:
        return finalize(pd.DataFrame(columns=list(_row(None, "", "", 0, 0, "").keys())))
    return finalize(pd.DataFrame(rows))
