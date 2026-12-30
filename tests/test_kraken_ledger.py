"""Tests für den Kraken-Ledger-Adapter (erfundene Beispieldaten, keine echten Beträge)."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steuerbericht.adapters import load_file, load_files  # noqa: E402
from steuerbericht.adapters.kraken_ledger import normalize_asset  # noqa: E402
from steuerbericht.fifo import reward_summary, run_fifo, year_summary  # noqa: E402

HEADER = ('"txid","refid","time","type","subtype","aclass","subclass","asset","wallet","amount",'
          '"fee","balance","amountusd","feeusd","balanceusd","feecurrency"\n')

# EUR/USD-Kurs ist durchgehend 1,10 (aus den EUR-Buchungen ableitbar)
ROWS = [
    # refid, time, type, subtype, asset, amount, fee, balance, amountusd, feeusd
    ("D1", "2025-01-01 10:00:00", "deposit", "", "EUR", 1000, 0, 1000, 1100, 0),
    # Kauf BTC mit EUR, EUR-Gebühr → Anschaffungskosten 501
    ("T1", "2025-01-02 10:00:00", "trade", "tradespot", "EUR", -500, 1, 499, -550, 1.1),
    ("T1", "2025-01-02 10:00:00", "trade", "tradespot", "BTC", 0.01, 0, 0.01, 550, 0),
    # EUR → USD, Gebühr in USD (erhaltene Seite) → 219,56 USD für 200 EUR
    ("T2", "2025-01-03 10:00:00", "trade", "tradespot", "EUR", -200, 0, 299, -220, 0),
    ("T2", "2025-01-03 10:00:00", "trade", "tradespot", "USD", 220, 0.44, 219.56, 220, 0.44),
    # Kauf SOL mit USD, Gebühr in USD (abgegebene Seite) → SOL-Kosten 110/1,1 = 100
    ("T3", "2025-01-04 10:00:00", "trade", "tradespot", "USD", -110, 0.22, 109.34, -110, 0.22),
    ("T3", "2025-01-04 10:00:00", "trade", "tradespot", "SOL", 1, 0, 1, 110, 0),
    # Staking-Reward DOT: netto 0,4 DOT, Wert (3,3-0,66)/1,1 = 2,40 EUR
    ("R1", "2025-01-05 10:00:00", "earn", "reward", "DOT", 0.5, 0.1, 0.4, 3.3, 0.66),
    # Interne Umbuchung – ignorieren
    ("A1", "2025-01-05 11:00:00", "earn", "allocation", "DOT", 0.4, 0, 0.8, 2.2, 0),
    # Verkauf SOL gegen USD, Gebühr in USD (erhaltene Seite) → Erlös 131,736/1,1 = 119,76
    ("T4", "2025-01-06 10:00:00", "trade", "tradespot", "SOL", -1, 0, 0, -132, 0),
    ("T4", "2025-01-06 10:00:00", "trade", "tradespot", "USD", 132, 0.264, 241.076, 132, 0.264),
    # Dust-Sweeping gemischt: DOT + EUR → USD (2,2 USD = 2,00 EUR, aufgeteilt nach Wert)
    ("S1", "2025-01-07 10:00:00", "spend", "dustsweeping", "DOT", -0.4, 0, 0, -2.189, 0),
    ("S1", "2025-01-07 10:00:00", "spend", "dustsweeping", "EUR", -0.01, 0, 298.99, -0.011, 0),
    ("S1", "2025-01-07 10:00:00", "receive", "dustsweeping", "USD", 2.2, 0, 243.276, 2.2, 0),
    # Verkauf BTC gegen EUR, EUR-Gebühr → Erlös 598,80
    ("T5", "2025-01-08 10:00:00", "trade", "tradespot", "BTC", -0.01, 0, 0, -660, 0),
    ("T5", "2025-01-08 10:00:00", "trade", "tradespot", "EUR", 600, 1.2, 897.79, 660, 1.32),
]


def _csv(rows, header=HEADER) -> str:
    lines = [
        f'"L{i}","{r[0]}","{r[1]}","{r[2]}","{r[3]}","currency","x","{r[4]}","spot / main",'
        f'{r[5]},{r[6]},{r[7]},{r[8]},{r[9]},0,""'
        for i, r in enumerate(rows)
    ]
    return header + "\n".join(lines) + "\n"


@pytest.fixture
def ledger(tmp_path):
    p = tmp_path / "kraken-ledgers.csv"
    p.write_text(_csv(ROWS), encoding="utf-8")
    return p


def _rows(df, asset):
    return df[df["Asset"] == asset].reset_index(drop=True)


class TestDetectionAndNormalization:
    def test_detected_as_ledger(self, ledger):
        _, name = load_file(ledger)
        assert name == "Kraken (Ledger)"

    def test_asset_aliases(self):
        assert normalize_asset("XXBT") == "BTC"
        assert normalize_asset("ZEUR") == "EUR"
        assert normalize_asset("DOT.S") == "DOT"
        assert normalize_asset("ETH2.S") == "ETH"
        assert normalize_asset("SOL") == "SOL"

    def test_eur_buy_and_sell(self, ledger):
        df, _ = load_file(ledger)
        btc = _rows(df, "BTC")
        assert list(btc["Transaction Type"]) == ["buy", "sell"]
        assert btc.loc[0, "Amount Fiat"] == pytest.approx(500)
        assert btc.loc[0, "Fee"] == pytest.approx(1)
        assert btc.loc[1, "Amount Fiat"] == pytest.approx(600)
        assert btc.loc[1, "Fee"] == pytest.approx(1.2)

    def test_usd_is_foreign_currency_with_net_quantities(self, ledger):
        df, _ = load_file(ledger)
        usd = _rows(df, "USD")
        assert set(usd["Asset class"]) == {"Fremdwährung"}
        # EUR → USD: netto 219,56 USD für 200 EUR
        assert usd.loc[0, "Amount Asset"] == pytest.approx(219.56)
        assert usd.loc[0, "Amount Fiat"] == pytest.approx(200)
        # USD → SOL: Gebühr-Einheiten werden mit abgegeben
        assert usd.loc[1, "Amount Asset"] == pytest.approx(110.22)
        assert usd.loc[1, "Amount Fiat"] == pytest.approx(100)

    def test_usd_pair_valued_via_ledger_rate(self, ledger):
        df, _ = load_file(ledger)
        sol = _rows(df, "SOL")
        assert sol.loc[0, "Amount Fiat"] == pytest.approx(100)      # 110 USD / 1,10
        assert sol.loc[1, "Amount Fiat"] == pytest.approx(119.76)   # (132 - 0,264) / 1,10

    def test_reward_and_internal_allocation(self, ledger):
        df, _ = load_file(ledger)
        dot = _rows(df, "DOT")
        assert list(dot["Transaction Type"]) == ["reward", "trade"]  # allocation ignoriert
        assert dot.loc[0, "Amount Asset"] == pytest.approx(0.4)
        assert dot.loc[0, "Amount Fiat"] == pytest.approx(2.4)

    def test_mixed_dust_sweep_allocates_by_value(self, ledger):
        df, _ = load_file(ledger)
        dot_out = _rows(df, "DOT").loc[1]
        assert dot_out["In/Out"] == "outgoing"
        assert dot_out["Amount Fiat"] == pytest.approx(2.0 * 2.189 / 2.2)


class TestFifoOnLedger:
    def test_results_and_holdings_match_ledger(self, ledger):
        df, _ = load_file(ledger)
        gains, holdings = run_fifo(df)
        by_asset = gains.groupby("asset")["gain_loss_eur"].sum()
        assert by_asset["BTC"] == pytest.approx(598.8 - 501, abs=0.01)
        assert by_asset["SOL"] == pytest.approx(19.76, abs=0.01)
        assert not gains["cost_basis_incomplete"].any()

        # Restbestand = Endsaldo laut Ledger
        assert holdings.groupby("asset")["quantity"].sum()["USD"] == pytest.approx(243.276)
        assert "DOT" not in set(holdings["asset"])

        summary = year_summary(gains, 2025)
        assert summary["incomplete_rows"] == 0

    def test_reward_summary(self, ledger):
        df, _ = load_file(ledger)
        r = reward_summary(df, 2025)
        assert len(r["rows"]) == 1
        assert r["total_eur"] == pytest.approx(2.4)
        assert r["exemption_limit"] == 256
        assert reward_summary(df, 2024)["rows"].empty


class TestEdgeCases:
    def test_trades_file_skipped_when_ledger_present(self, ledger, tmp_path):
        trades = tmp_path / "kraken-trades.csv"
        trades.write_text(
            "txid,ordertxid,pair,time,type,ordertype,price,cost,fee,vol,margin,misc,ledgers\n"
            "T1,O1,XXBTZEUR,2025-01-02 10:00:00,buy,limit,50000,500,1,0.01,0,,L1\n")
        merged, sources = load_files([trades, ledger])
        assert sources == [f"{ledger.name} (Kraken (Ledger))"]
        assert len(merged[merged["Asset"] == "BTC"]) == 2  # nicht doppelt

    def test_without_usd_columns_non_eur_is_skipped(self, tmp_path, capsys):
        header = '"txid","refid","time","type","subtype","aclass","asset","amount","fee","balance"\n'
        rows = [
            '"L1","T1","2025-01-02 10:00:00","trade","","currency","XXBT",0.01,0,0.01',
            '"L2","T1","2025-01-02 10:00:00","trade","","currency","ZEUR",-500,1,499',
            '"L3","T2","2025-01-03 10:00:00","trade","","currency","ZUSD",-100,0,0',
            '"L4","T2","2025-01-03 10:00:00","trade","","currency","SOL",1,0,1',
        ]
        p = tmp_path / "old-ledger.csv"
        p.write_text(header + "\n".join(rows) + "\n")
        df, name = load_file(p)
        assert name == "Kraken (Ledger)"
        assert list(df["Asset"]) == ["BTC"]
        assert "Nicht in EUR bewertbar" in capsys.readouterr().out

    def test_crypto_deposit_is_reported_not_booked(self, tmp_path, capsys):
        rows = ROWS[:3] + [("D2", "2025-01-09 10:00:00", "deposit", "", "ETH", 1, 0, 1, 3000, 0)]
        p = tmp_path / "ledger.csv"
        p.write_text(_csv(rows))
        df, _ = load_file(p)
        assert "ETH" not in set(df["Asset"])
        assert "deposit 1 ETH" in capsys.readouterr().out


def test_eur_usd_rate_is_interpolated_between_eur_bookings(tmp_path):
    """Kurs 1,00 am 1.1., 1,20 am 3.1. → USD-Trade am 2.1. wird mit 1,10 bewertet."""
    rows = [
        ("D1", "2025-01-01 00:00:00", "deposit", "", "EUR", 100, 0, 100, 100, 0),
        ("T1", "2025-01-02 00:00:00", "trade", "tradespot", "USD", -110, 0, 0, -110, 0),
        ("T1", "2025-01-02 00:00:00", "trade", "tradespot", "SOL", 1, 0, 1, 110, 0),
        ("D2", "2025-01-03 00:00:00", "deposit", "", "EUR", 100, 0, 200, 120, 0),
    ]
    p = tmp_path / "ledger.csv"
    p.write_text(_csv(rows))
    df, _ = load_file(p)
    assert _rows(df, "SOL").loc[0, "Amount Fiat"] == pytest.approx(100)


def test_holdings_reconcile_with_ledger_balances(ledger):
    """Bestandsabgleich: FIFO-Restbestand je Asset = letzter Ledger-Saldo."""
    df, _ = load_file(ledger)
    _, holdings = run_fifo(df)
    raw = pd.read_csv(ledger)
    balances = raw[raw["asset"] != "EUR"].groupby("asset")["balance"].last()
    fifo = holdings.groupby("asset")["quantity"].sum()
    for asset, bal in balances.items():
        assert fifo.get(asset, 0.0) == pytest.approx(bal, abs=1e-9), asset
