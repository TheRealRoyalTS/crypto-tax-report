"""Tests für die Börsen-Adapter und das Zusammenführen mehrerer Exporte."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steuerbericht.adapters import load_file, load_files  # noqa: E402
from steuerbericht.adapters.kraken import _split_pair  # noqa: E402
from steuerbericht.fifo import calculate_fifo_gains  # noqa: E402

BITPANDA_CSV = """Bitpanda Trades Export
Account,test@example.com
Created,2026-01-15
,
,
,
Transaction ID,Timestamp,Transaction Type,In/Out,Amount Fiat,Fiat,Amount Asset,Asset,Asset market price,Asset market price currency,Asset class,Product ID,Fee,Fee asset
T1,2024-06-01T10:00:00Z,sell,outgoing,30000,EUR,0.5,BTC,60000,EUR,Cryptocurrency,1,10,EUR
"""

KRAKEN_CSV = """txid,ordertxid,pair,time,type,ordertype,price,cost,fee,vol,margin,misc,ledgers
TX1,O1,XXBTZEUR,2024-01-15 09:30:00.0000,buy,limit,40000.0,20000.0,26.0,0.5,0.0,,L1
TX2,O2,SOLUSD,2024-02-01 09:30:00.0000,buy,limit,100.0,500.0,1.0,5.0,0.0,,L2
"""


@pytest.fixture
def files(tmp_path):
    bp = tmp_path / "bitpanda-trades.csv"
    bp.write_text(BITPANDA_CSV)
    kr = tmp_path / "kraken-trades.csv"
    kr.write_text(KRAKEN_CSV)
    return bp, kr


class TestDetection:
    def test_bitpanda_detected(self, files):
        bp, _ = files
        _, name = load_file(bp)
        assert name == "Bitpanda"

    def test_kraken_detected(self, files):
        _, kr = files
        _, name = load_file(kr)
        assert name == "Kraken"

    def test_unknown_format_raises_helpful_error(self, tmp_path):
        f = tmp_path / "somethingelse.csv"
        f.write_text("foo,bar\n1,2\n")
        with pytest.raises(ValueError, match="Bitpanda, Kraken"):
            load_file(f)


class TestKrakenAdapter:
    def test_pair_parsing(self):
        assert _split_pair("XXBTZEUR") == ("BTC", "EUR")
        assert _split_pair("XBTEUR") == ("BTC", "EUR")
        assert _split_pair("ETHEUR") == ("ETH", "EUR")
        assert _split_pair("XDGEUR") == ("DOGE", "EUR")
        assert _split_pair("SOLUSD") is None

    def test_normalization(self, files):
        _, kr = files
        df, _ = load_file(kr)
        assert len(df) == 1  # SOLUSD wird übersprungen
        row = df.iloc[0]
        assert row["Asset"] == "BTC"
        assert row["Transaction Type"] == "buy"
        assert row["Amount Fiat"] == pytest.approx(20000)
        assert row["Amount Asset"] == pytest.approx(0.5)
        assert row["Fee"] == pytest.approx(26)
        assert row["Fee asset"] == "EUR"


class TestCrossExchange:
    def test_buy_on_kraken_sell_on_bitpanda(self, files):
        """Der Kauf auf Kraken liefert die Kostenbasis für den Verkauf auf
        Bitpanda – vorher wäre das eine 'unvollständige Kaufhistorie' gewesen."""
        bp, kr = files
        merged, sources = load_files([bp, kr])
        assert len(sources) == 2
        # chronologisch: Kraken-Kauf (Januar) vor Bitpanda-Verkauf (Juni)
        assert merged.iloc[0]["Transaction Type"] == "buy"

        gains = calculate_fifo_gains(merged)
        assert len(gains) == 1
        lot = gains.iloc[0]
        assert bool(lot["cost_basis_incomplete"]) is False
        # Gewinn = (30000-10) - (20000+26) = 9964
        assert lot["gain_loss_eur"] == pytest.approx(9964)
        assert bool(lot["tax_free"]) is False  # Jan → Jun, < 1 Jahr
