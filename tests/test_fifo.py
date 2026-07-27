"""Tests für die FIFO-Berechnung – deckt insbesondere die behobenen Bugs ab."""

import io
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steuerbericht.fifo import Warnings, calculate_fifo_gains, is_tax_free, year_summary  # noqa: E402

HEADER = "Bitpanda Export\n,,,\n,,,\n,,,\n,,,\n,,,\n"
COLUMNS = ("Transaction ID,Timestamp,Transaction Type,In/Out,Amount Fiat,Fiat,"
           "Amount Asset,Asset,Asset market price,Asset market price currency,"
           "Asset class,Product ID,Fee,Fee asset\n")


def make_df(rows: list[str]) -> pd.DataFrame:
    csv = HEADER + COLUMNS + "\n".join(rows)
    df = pd.read_csv(io.StringIO(csv), skiprows=6)
    df.columns = df.columns.str.strip()
    df["Timestamp"] = pd.to_datetime(df["Timestamp"], utc=True)
    df.sort_values(by="Timestamp", inplace=True)
    for col in ("Amount Fiat", "Amount Asset", "Fee"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    return df


def row(ts, tx, in_out, fiat, amount, asset="BTC", fee=0, fee_asset="EUR"):
    return (f"T,{ts},{tx},{in_out},{fiat},EUR,{amount},{asset},0,EUR,"
            f"Cryptocurrency,X,{fee},{fee_asset}")


class TestPerLotSplit:
    """Bug 1: Verkäufe über mehrere Tranchen müssen je Tranche bewertet werden."""

    def test_sale_spanning_old_and_new_lot_is_split(self):
        df = make_df([
            row("2023-01-01T10:00:00Z", "buy", "incoming", 10000, 1.0),   # alt: >1 Jahr
            row("2024-10-01T10:00:00Z", "buy", "incoming", 30000, 1.0),   # jung: <1 Jahr
            row("2024-12-01T10:00:00Z", "sell", "outgoing", 80000, 2.0),  # verkauft beide
        ])
        gains = calculate_fifo_gains(df)

        assert len(gains) == 2, "Verkauf muss in zwei Tranchen-Datensätze aufgeteilt werden"
        old_lot = gains.iloc[0]
        new_lot = gains.iloc[1]

        # Tranche 1: 1 BTC, Erlös 40000, Kosten 10000, >1 Jahr → steuerfrei
        assert old_lot["gain_loss_eur"] == pytest.approx(30000)
        assert bool(old_lot["tax_free"]) is True
        # Tranche 2: 1 BTC, Erlös 40000, Kosten 30000, <1 Jahr → steuerbar
        assert new_lot["gain_loss_eur"] == pytest.approx(10000)
        assert bool(new_lot["tax_free"]) is False

        summary = year_summary(gains, 2024)
        assert summary["taxable_result"] == pytest.approx(10000)
        assert summary["tax_free_result"] == pytest.approx(30000)

    def test_old_behavior_would_have_been_wrong(self):
        """Dokumentiert den alten Bug: alles über die älteste Tranche zu bewerten
        hätte den gesamten Gewinn (40000) als steuerfrei eingestuft."""
        df = make_df([
            row("2023-01-01T10:00:00Z", "buy", "incoming", 10000, 1.0),
            row("2024-10-01T10:00:00Z", "buy", "incoming", 30000, 1.0),
            row("2024-12-01T10:00:00Z", "sell", "outgoing", 80000, 2.0),
        ])
        summary = year_summary(calculate_fifo_gains(df), 2024)
        assert summary["taxable_result"] != 0


class TestIncompleteCostBasis:
    """Bug 2: Verkäufe ohne Kaufhistorie müssen markiert und gemeldet werden."""

    def test_sale_without_history_is_flagged(self):
        df = make_df([
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 5000, 0.5),
        ])
        warnings = Warnings()
        gains = calculate_fifo_gains(df, warnings)

        assert len(gains) == 1
        assert bool(gains.iloc[0]["cost_basis_incomplete"]) is True
        assert gains.iloc[0]["cost_basis_eur"] == 0
        assert bool(gains.iloc[0]["tax_free"]) is False  # konservativ steuerbar
        assert len(warnings.incomplete_cost_basis) == 1

    def test_partial_history_flags_only_remainder(self):
        df = make_df([
            row("2024-01-01T10:00:00Z", "buy", "incoming", 3000, 0.3),
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 5000, 0.5),
        ])
        warnings = Warnings()
        gains = calculate_fifo_gains(df, warnings)
        assert len(gains) == 2
        assert bool(gains.iloc[0]["cost_basis_incomplete"]) is False
        assert bool(gains.iloc[1]["cost_basis_incomplete"]) is True
        assert gains.iloc[1]["quantity"] == pytest.approx(0.2)


class TestHoldingPeriod:
    """Bug 3: Jahresfrist per Datum, nicht per 365-Tage-Zählung."""

    def test_leap_year_366_days_still_within_one_year(self):
        # 2024 ist Schaltjahr: 01.02.2024 + 1 Jahr = 01.02.2025 (366 Tage)
        buy = pd.Timestamp("2024-02-01T10:00:00Z")
        assert is_tax_free(buy, pd.Timestamp("2025-02-01T10:00:00Z")) is False  # exakt 1 Jahr
        assert is_tax_free(buy, pd.Timestamp("2025-02-02T10:00:00Z")) is True   # 1 Jahr + 1 Tag

    def test_one_day_after_anniversary_is_tax_free(self):
        df = make_df([
            row("2023-03-15T10:00:00Z", "buy", "incoming", 1000, 1.0),
            row("2024-03-16T10:00:01Z", "sell", "outgoing", 2000, 1.0),
        ])
        gains = calculate_fifo_gains(df)
        assert bool(gains.iloc[0]["tax_free"]) is True


class TestFees:
    def test_eur_fee_increases_cost_and_reduces_proceeds(self):
        df = make_df([
            row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0, fee=10, fee_asset="EUR"),
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 2000, 1.0, fee=20, fee_asset="EUR"),
        ])
        gains = calculate_fifo_gains(df)
        # Gewinn = (2000-20) - (1000+10) = 970
        assert gains.iloc[0]["gain_loss_eur"] == pytest.approx(970)

    def test_crypto_fee_is_skipped_but_counted(self):
        df = make_df([
            row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0, fee=5, fee_asset="BEST"),
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 2000, 1.0),
        ])
        warnings = Warnings()
        gains = calculate_fifo_gains(df, warnings)
        assert gains.iloc[0]["gain_loss_eur"] == pytest.approx(1000)
        assert warnings.crypto_fees_skipped == 1


class TestGeneral:
    def test_crypto_to_crypto_trade_is_sale_and_purchase(self):
        df = make_df([
            row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0, asset="BTC"),
            row("2024-06-01T10:00:00Z", "trade", "outgoing", 1500, 1.0, asset="BTC"),
            row("2024-06-01T10:00:00Z", "trade", "incoming", 1500, 10.0, asset="ETH"),
            row("2024-08-01T10:00:00Z", "sell", "outgoing", 1800, 10.0, asset="ETH"),
        ])
        gains = calculate_fifo_gains(df)
        assert len(gains) == 2
        btc, eth = gains.iloc[0], gains.iloc[1]
        assert btc["gain_loss_eur"] == pytest.approx(500)   # Tausch = Veräußerung
        assert eth["gain_loss_eur"] == pytest.approx(300)   # ETH-Kostenbasis aus dem Tausch

    def test_no_sales_returns_empty_frame(self):
        df = make_df([row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0)])
        gains = calculate_fifo_gains(df)
        assert gains.empty

    def test_non_crypto_rows_ignored(self):
        rows = [
            row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0),
            "T,2024-02-01T10:00:00Z,buy,incoming,500,EUR,1,AAPL,0,EUR,Stock,X,0,EUR",
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 1200, 1.0),
        ]
        gains = calculate_fifo_gains(make_df(rows))
        assert len(gains) == 1
        assert gains.iloc[0]["gain_loss_eur"] == pytest.approx(200)


class TestHoldings:
    def test_remaining_holdings_after_partial_sale(self):
        from steuerbericht.fifo import run_fifo
        df = make_df([
            row("2024-01-01T10:00:00Z", "buy", "incoming", 1000, 1.0),
            row("2024-02-01T10:00:00Z", "buy", "incoming", 2000, 1.0),
            row("2024-06-01T10:00:00Z", "sell", "outgoing", 1800, 1.5),
        ])
        _, holdings = run_fifo(df)
        assert len(holdings) == 1
        lot = holdings.iloc[0]
        assert lot["asset"] == "BTC"
        assert lot["quantity"] == pytest.approx(0.5)
        assert lot["cost_basis_eur"] == pytest.approx(1000)  # 0.5 * 2000/BTC
