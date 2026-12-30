"""
FIFO-Berechnung für Bitpanda-Transaktionsexporte.

Kernpunkte:
- Verkäufe werden pro verbrauchter Kauf-Tranche (Lot) aufgeteilt: Jede Tranche
  bekommt eigenen anteiligen Erlös, eigene Kostenbasis und eigene Haltedauer.
- Die Jahresfrist wird per Datumsvergleich geprüft (Verkauf nach Ablauf eines
  Jahres ab Anschaffung), nicht über eine 365-Tage-Zählung.
- Verkäufe ohne (ausreichende) Kaufhistorie – z. B. weil Coins von extern
  transferiert wurden – werden mit Kostenbasis 0 verbucht, deutlich markiert
  (Spalte `kostenbasis_unvollstaendig`) und konservativ als steuerbar behandelt.
- EUR-Gebühren aus dem Export erhöhen die Anschaffungskosten (Kauf) bzw.
  mindern den Erlös (Verkauf). Gebühren in Kryptowährungen (z. B. BEST)
  werden nicht verrechnet und nur gezählt/gemeldet.

Hinweis: Dieses Modul liefert eine Berechnungshilfe, keine steuerliche
Beratung (siehe README / Legal Notice).
"""

from collections import deque
from dataclasses import dataclass, field
import pandas as pd

FIAT_CURRENCIES = {"EUR"}

# Asset-Klassen, die im FIFO-Bestand geführt werden. Fremdwährung (z. B. USD aus
# USD-Paaren) ist ein „anderes Wirtschaftsgut“ i. S. d. § 23 Abs. 1 S. 1 Nr. 2 EStG.
FIFO_ASSET_CLASSES = {"Cryptocurrency", "Fremdwährung"}

# Freigrenze für sonstige Einkünfte (§ 22 Nr. 3 S. 2 EStG), z. B. Staking-Rewards
REWARD_EXEMPTION_LIMIT = 256


@dataclass
class Warnings:
    """Sammelt Auffälligkeiten während der Berechnung."""
    incomplete_cost_basis: list = field(default_factory=list)
    crypto_fees_skipped: int = 0

    def report(self) -> None:
        for msg in self.incomplete_cost_basis:
            print(f"WARNUNG: {msg}")
        if self.crypto_fees_skipped:
            print(
                f"HINWEIS: {self.crypto_fees_skipped} Gebühr(en) in Kryptowährung "
                "(z. B. BEST) wurden NICHT verrechnet."
            )


def _fiat_fee(row: pd.Series, warnings: Warnings) -> float:
    """EUR-Gebühr einer Zeile; Krypto-Gebühren werden gezählt, nicht verrechnet."""
    fee = float(row.get("Fee", 0) or 0)
    if fee <= 0:
        return 0.0
    fee_asset = str(row.get("Fee asset", "") or "").strip().upper()
    if fee_asset in FIAT_CURRENCIES or fee_asset == "":
        return fee
    warnings.crypto_fees_skipped += 1
    return 0.0


def is_tax_free(purchase_date: pd.Timestamp, sale_date: pd.Timestamp) -> bool:
    """
    Steuerfrei, wenn zwischen Anschaffung und Veräußerung mehr als ein Jahr
    liegt – per Datumsvergleich (Anschaffung + 1 Jahr), nicht per Tageszählung,
    damit Schaltjahre korrekt behandelt werden.
    """
    return sale_date > purchase_date + pd.DateOffset(years=1)


def calculate_fifo_gains(df: pd.DataFrame, warnings: Warnings | None = None) -> pd.DataFrame:
    """
    Berechnet Gewinne/Verluste nach FIFO. Liefert einen DataFrame mit einer
    Zeile **pro verbrauchter Kauf-Tranche** (nicht pro Verkauf), damit die
    Haltedauer je Tranche korrekt bewertet wird.
    """
    gains, _ = run_fifo(df, warnings)
    return gains


def run_fifo(df: pd.DataFrame, warnings: Warnings | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Wie calculate_fifo_gains, liefert zusätzlich die verbleibenden Bestände
    (offene Kauf-Tranchen) je Asset für den Prüfnachweis.
    """
    if warnings is None:
        warnings = Warnings()

    purchase_queues: dict[str, deque] = {}
    records: list[dict] = []

    crypto = df[df["Asset class"].isin(FIFO_ASSET_CLASSES)]

    for _, row in crypto.iterrows():
        asset = row["Asset"]
        timestamp = row["Timestamp"]
        tx_type = row["Transaction Type"]
        in_out = str(row.get("In/Out", "") or "")
        amount_asset = float(row["Amount Asset"])
        amount_fiat = abs(float(row["Amount Fiat"]))
        fee_eur = _fiat_fee(row, warnings)

        queue = purchase_queues.setdefault(asset, deque())

        # 'reward': Anschaffung zum Marktwert bei Zufluss (Haltefrist beginnt neu)
        is_buy = tx_type in ("buy", "reward") or (tx_type == "trade" and in_out == "incoming")
        is_sell = tx_type == "sell" or (tx_type == "trade" and in_out == "outgoing")

        if is_buy and amount_asset > 0:
            # Gebühr erhöht die Anschaffungskosten
            cost_per_unit = (amount_fiat + fee_eur) / amount_asset
            queue.append({
                "timestamp": timestamp,
                "quantity": amount_asset,
                "cost_per_unit": cost_per_unit,
            })

        elif is_sell and amount_asset > 0:
            # Gebühr mindert den Erlös
            proceeds_total = max(amount_fiat - fee_eur, 0.0)
            proceeds_per_unit = proceeds_total / amount_asset
            remaining = amount_asset

            # Pro verbrauchter Tranche ein eigener Datensatz
            while remaining > 1e-9 and queue:
                lot = queue[0]
                qty = min(remaining, lot["quantity"])
                records.append({
                    "sale_date": timestamp,
                    "asset": asset,
                    "quantity": qty,
                    "purchase_date": lot["timestamp"],
                    "proceeds_eur": qty * proceeds_per_unit,
                    "cost_basis_eur": qty * lot["cost_per_unit"],
                    "gain_loss_eur": qty * (proceeds_per_unit - lot["cost_per_unit"]),
                    "holding_period_days": (timestamp - lot["timestamp"]).days,
                    "tax_free": is_tax_free(lot["timestamp"], timestamp),
                    "cost_basis_incomplete": False,
                })
                remaining -= qty
                lot["quantity"] -= qty
                if lot["quantity"] < 1e-9:
                    queue.popleft()

            # Rest ohne Kaufhistorie: Kostenbasis 0, konservativ steuerbar
            if remaining > 1e-9:
                warnings.incomplete_cost_basis.append(
                    f"{timestamp.date()}: Verkauf von {remaining:.8f} {asset} ohne "
                    "ausreichende Kaufhistorie (z. B. Transfer von extern). "
                    "Kostenbasis 0 angesetzt, als steuerbar markiert – bitte prüfen!"
                )
                records.append({
                    "sale_date": timestamp,
                    "asset": asset,
                    "quantity": remaining,
                    "purchase_date": pd.NaT,
                    "proceeds_eur": remaining * proceeds_per_unit,
                    "cost_basis_eur": 0.0,
                    "gain_loss_eur": remaining * proceeds_per_unit,
                    "holding_period_days": pd.NA,
                    "tax_free": False,
                    "cost_basis_incomplete": True,
                })

    gains = pd.DataFrame(records)
    if gains.empty:
        gains = pd.DataFrame(columns=[
            "sale_date", "asset", "quantity", "purchase_date", "proceeds_eur",
            "cost_basis_eur", "gain_loss_eur", "holding_period_days",
            "tax_free", "cost_basis_incomplete", "sale_year",
        ])
    else:
        for col in ("proceeds_eur", "cost_basis_eur", "gain_loss_eur"):
            gains[col] = gains[col].round(2)
        gains["sale_year"] = gains["sale_date"].dt.year

    # Verbleibende Bestände: offene Kauf-Tranchen je Asset
    holding_rows = [
        {
            "asset": asset,
            "purchase_date": lot["timestamp"],
            "quantity": lot["quantity"],
            "cost_per_unit_eur": round(lot["cost_per_unit"], 6),
            "cost_basis_eur": round(lot["quantity"] * lot["cost_per_unit"], 2),
        }
        for asset, queue in sorted(purchase_queues.items())
        for lot in queue
        if lot["quantity"] > 1e-9
    ]
    holdings = pd.DataFrame(holding_rows, columns=[
        "asset", "purchase_date", "quantity", "cost_per_unit_eur", "cost_basis_eur",
    ])
    return gains, holdings


def exemption_limit(year: int) -> int:
    """Freigrenze für private Veräußerungsgeschäfte (§ 23 EStG): 1.000 € ab 2024, davor 600 €."""
    return 1000 if year >= 2024 else 600


def year_summary(gains: pd.DataFrame, year: int) -> dict:
    """Kennzahlen für ein Steuerjahr."""
    df_year = gains[gains["sale_year"] == year]
    taxable = df_year[~df_year["tax_free"]]
    return {
        "year": year,
        "rows": df_year,
        "taxable_result": round(float(taxable["gain_loss_eur"].sum()), 2) if not df_year.empty else 0.0,
        "tax_free_result": round(float(df_year[df_year["tax_free"]]["gain_loss_eur"].sum()), 2) if not df_year.empty else 0.0,
        "incomplete_rows": int(df_year["cost_basis_incomplete"].sum()) if not df_year.empty else 0,
        "exemption_limit": exemption_limit(year),
    }


def reward_summary(transactions: pd.DataFrame, year: int) -> dict:
    """
    Staking-Rewards u. Ä. eines Jahres als sonstige Einkünfte (§ 22 Nr. 3 EStG):
    Wert in EUR im Zeitpunkt des Zuflusses.
    """
    rewards = transactions[transactions["Transaction Type"] == "reward"]
    rows = rewards[rewards["Timestamp"].dt.year == year]
    rows = pd.DataFrame({
        "date": rows["Timestamp"],
        "asset": rows["Asset"],
        "quantity": rows["Amount Asset"],
        "value_eur": rows["Amount Fiat"].astype(float),
    }).reset_index(drop=True)
    return {
        "year": year,
        "rows": rows,
        "total_eur": round(float(rows["value_eur"].sum()), 2),
        "exemption_limit": REWARD_EXEMPTION_LIMIT,
    }
