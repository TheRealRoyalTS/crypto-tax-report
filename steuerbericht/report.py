"""Erzeugt die Ausgabedokumente: Detail-CSV/XLSX und PDF-Zusammenfassung."""

import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

COLORS = {"primary": "#1D3557", "secondary": "#457B9D", "background": "#F1FAEE", "text": "#212529"}

GERMAN_COLUMNS = {
    "sale_date": "Verkaufsdatum",
    "asset": "Asset",
    "quantity": "Menge",
    "purchase_date": "Kaufdatum",
    "proceeds_eur": "Erlös (EUR)",
    "cost_basis_eur": "Anschaffungskosten (EUR)",
    "gain_loss_eur": "Gewinn/Verlust (EUR)",
    "holding_period_days": "Haltedauer (Tage)",
    "tax_free": "Steuerfrei (>1 Jahr)",
    "cost_basis_incomplete": "Kostenbasis unvollständig",
}


def _german_df(rows: pd.DataFrame) -> pd.DataFrame:
    df = rows.rename(columns=GERMAN_COLUMNS)[list(GERMAN_COLUMNS.values())].copy()
    for col in ("Verkaufsdatum", "Kaufdatum"):
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_localize(None)
    return df


def _fmt_eur(value: float) -> str:
    return f"{value:,.2f} EUR".replace(",", "X").replace(".", ",").replace("X", ".")


def _german_rewards_df(rows: pd.DataFrame) -> pd.DataFrame:
    df = rows.rename(columns={
        "date": "Zuflussdatum", "asset": "Asset", "quantity": "Menge", "value_eur": "Wert bei Zufluss (EUR)",
    }).copy()
    df["Zuflussdatum"] = pd.to_datetime(df["Zuflussdatum"], utc=True).dt.tz_localize(None)
    df["Wert bei Zufluss (EUR)"] = df["Wert bei Zufluss (EUR)"].round(4)
    return df


def write_rewards_csv(rewards: dict, output_dir: Path) -> Path:
    path = output_dir / f"Steuerreport_{rewards['year']}_Staking_Rewards.csv"
    _german_rewards_df(rewards["rows"]).to_csv(path, index=False, decimal=",", sep=";")
    return path


def write_master_csv(gains: pd.DataFrame, output_dir: Path) -> Path:
    path = output_dir / "steuerreport_kryptogewinne_details.csv"
    gains.to_csv(path, index=False)
    return path


def write_year_csv(summary: dict, output_dir: Path) -> Path:
    path = output_dir / f"Steuerreport_{summary['year']}_Detailnachweis.csv"
    _german_df(summary["rows"]).to_csv(path, index=False, decimal=",", sep=";")
    return path


def write_year_xlsx(summary: dict, output_dir: Path) -> Path:
    path = output_dir / f"Steuerreport_{summary['year']}_Detailnachweis.xlsx"
    df = _german_df(summary["rows"])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=f"Steuerjahr {summary['year']}")
        ws = writer.sheets[f"Steuerjahr {summary['year']}"]
        for column_cells in ws.columns:
            width = max(len(str(c.value)) for c in column_cells if c.value is not None)
            ws.column_dimensions[column_cells[0].column_letter].width = min(width + 2, 40)
    return path


def write_audit_workbook(summary: dict, all_gains: pd.DataFrame, transactions: pd.DataFrame,
                         holdings: pd.DataFrame, output_dir: Path, rewards: dict | None = None) -> Path:
    """
    Vollständiger Prüfnachweis als Arbeitsmappe:
      1. Zusammenfassung des Steuerjahres
      2. FIFO-Zuordnung (jede Verkaufs-Tranche mit zugehörigem Kaufdatum/-kosten)
      3. Alle Transaktionen aus dem Original-Export (unverändert)
      4. Restbestände (offene Kauf-Tranchen) zum Ende des Exports
      5. Staking-Rewards u. Ä. des Jahres (§ 22 Nr. 3 EStG), falls vorhanden
    """
    year = summary["year"]
    path = output_dir / f"Steuerreport_{year}_Pruefnachweis.xlsx"

    summary_rows = [
        ("Steuerjahr", year),
        ("Methode", "FIFO, Bewertung je Kauf-Tranche, Jahresfrist per Datumsvergleich"),
        ("Ergebnis innerhalb der Jahresfrist (EUR)", summary["taxable_result"]),
        ("Ergebnis nach Ablauf der Jahresfrist, nicht steuerbar (EUR)", summary["tax_free_result"]),
        ("Freigrenze § 23 EStG (EUR)", summary["exemption_limit"]),
        ("Positionen mit unvollständiger Kaufhistorie", summary["incomplete_rows"]),
        ("Anzahl Verkaufs-Tranchen im Jahr", len(summary["rows"])),
    ]
    if rewards is not None and not rewards["rows"].empty:
        summary_rows += [
            ("Staking-Rewards u. Ä., Wert bei Zufluss (EUR, § 22 Nr. 3 EStG)", rewards["total_eur"]),
            ("Freigrenze § 22 Nr. 3 EStG (EUR)", rewards["exemption_limit"]),
        ]
    summary_rows.append(("Hinweis", "Berechnungshilfe ohne Gewähr – keine steuerliche Beratung."))
    summary_df = pd.DataFrame(summary_rows, columns=["Position", "Wert"])

    tx = transactions.copy()
    if "Timestamp" in tx.columns:
        tx["Timestamp"] = pd.to_datetime(tx["Timestamp"], utc=True).dt.tz_localize(None)

    hold = holdings.rename(columns={
        "asset": "Asset", "purchase_date": "Kaufdatum", "quantity": "Menge",
        "cost_per_unit_eur": "Kosten je Einheit (EUR)", "cost_basis_eur": "Anschaffungskosten (EUR)",
    }).copy()
    if not hold.empty:
        hold["Kaufdatum"] = pd.to_datetime(hold["Kaufdatum"], utc=True).dt.tz_localize(None)

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, index=False, sheet_name="Zusammenfassung")
        _german_df(summary["rows"]).to_excel(writer, index=False, sheet_name=f"FIFO-Zuordnung {year}")
        _german_df(all_gains).to_excel(writer, index=False, sheet_name="FIFO-Zuordnung alle Jahre")
        tx.to_excel(writer, index=False, sheet_name="Alle Transaktionen")
        hold.to_excel(writer, index=False, sheet_name="Restbestände")
        if rewards is not None and not rewards["rows"].empty:
            _german_rewards_df(rewards["rows"]).to_excel(
                writer, index=False, sheet_name=f"Staking-Rewards {year}")
        for ws in writer.sheets.values():
            for column_cells in ws.columns:
                width = max((len(str(c.value)) for c in column_cells if c.value is not None), default=8)
                ws.column_dimensions[column_cells[0].column_letter].width = min(width + 2, 60)
    return path


def write_year_pdf(summary: dict, output_dir: Path, user_name: str, street: str, city_zip: str,
                   detail_file: Path, rewards: dict | None = None) -> Path:
    year = summary["year"]
    taxable_result = summary["taxable_result"]
    is_loss = taxable_result < 0
    path = output_dir / f"Steuererklaerung_{year}_Final.pdf"

    fig = plt.figure(figsize=(8.27, 11.69))
    fig.patch.set_facecolor("w")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")

    ax.axhline(y=0.95, xmin=0.08, xmax=0.92, color=COLORS["secondary"], linewidth=1.5)
    ax.text(0.5, 0.91, f"Zusammenfassung für die Anlage SO – Steuerjahr {year}",
            ha="center", va="center", fontsize=18, weight="bold", color=COLORS["primary"])
    ax.text(0.5, 0.88, "Private Veräußerungsgeschäfte mit Kryptowährungen",
            ha="center", va="center", fontsize=11, color=COLORS["text"])
    ax.axhline(y=0.86, xmin=0.08, xmax=0.92, color=COLORS["secondary"], linewidth=1.5)

    ax.text(0.1, 0.82, user_name, fontsize=10, color=COLORS["text"])
    ax.text(0.1, 0.80, street, fontsize=10, color=COLORS["text"])
    ax.text(0.1, 0.78, city_zip, fontsize=10, color=COLORS["text"])

    intro = (
        f"Sehr geehrte Damen und Herren,\n\nanbei die Zusammenfassung meiner Ergebnisse aus privaten "
        f"Veräußerungsgeschäften mit Kryptowährungen für das Steuerjahr {year}. Die Berechnung erfolgte "
        f"nach der FIFO-Methode; die Jahresfrist wurde je Kauf-Tranche geprüft."
    )
    ax.text(0.1, 0.70, textwrap.fill(intro, 90), fontsize=10, va="top", linespacing=1.5)

    result_title = (f"Ergebnis der innerhalb der Jahresfrist veräußerten Bestände {year} (Verlust)"
                    if is_loss else
                    f"Ergebnis der innerhalb der Jahresfrist veräußerten Bestände {year}")
    ax.text(0.5, 0.55, result_title, fontsize=11, ha="center", color=COLORS["text"])
    ax.text(0.5, 0.49, _fmt_eur(taxable_result), fontsize=22, weight="bold", ha="center",
            color=COLORS["primary"],
            bbox=dict(boxstyle="round,pad=0.6", fc="#F0F8FF", ec=COLORS["secondary"]))

    if summary["tax_free_result"]:
        ax.text(0.5, 0.43,
                f"Zusätzlich nach Ablauf der Jahresfrist realisiert (nicht steuerbar): {_fmt_eur(summary['tax_free_result'])}",
                fontsize=9, ha="center", color=COLORS["text"])

    limit = summary["exemption_limit"]
    note = (
        f"Hinweis: Für private Veräußerungsgeschäfte gilt {year} eine Freigrenze von {limit} EUR "
        f"(§ 23 EStG). Bleibt der Gesamtgewinn darunter, bleibt er steuerfrei; ab Erreichen der "
        f"Freigrenze ist der gesamte Gewinn steuerpflichtig. Die Beurteilung obliegt dem Steuerpflichtigen "
        f"bzw. der steuerlichen Beratung."
    )
    ax.text(0.5, 0.36, textwrap.fill(note, 95), ha="center", va="top", fontsize=8.5,
            style="italic", color=COLORS["text"])

    if summary["incomplete_rows"]:
        warn = (
            f"ACHTUNG: {summary['incomplete_rows']} Position(en) ohne vollständige Kaufhistorie "
            f"(Kostenbasis 0 angesetzt, als steuerbar markiert). Details im Nachweis – bitte prüfen."
        )
        ax.text(0.5, 0.29, textwrap.fill(warn, 90), ha="center", va="top", fontsize=9,
                weight="bold", color="#B00020")

    proof = f"Ein detaillierter Nachweis je Kauf-Tranche befindet sich in: '{detail_file.name}'"
    ax.text(0.5, 0.22, textwrap.fill(proof, 85), ha="center", va="top", fontsize=9,
            bbox=dict(boxstyle="round,pad=0.4", fc=COLORS["background"], ec=COLORS["secondary"], ls="--"))

    if rewards is not None and not rewards["rows"].empty:
        reward_note = (
            f"Staking-Rewards u. Ä. {year} (sonstige Einkünfte, § 22 Nr. 3 EStG): "
            f"{_fmt_eur(rewards['total_eur'])} Wert bei Zufluss ({len(rewards['rows'])} Gutschriften). "
            f"Freigrenze {rewards['exemption_limit']} EUR für alle Einkünfte dieser Art zusammen. "
            f"Separat in der Anlage SO anzugeben; Einzelnachweis im Prüfnachweis."
        )
        ax.text(0.5, 0.14, textwrap.fill(reward_note, 95), ha="center", va="top", fontsize=8.5,
                color=COLORS["text"])

    disclaimer = ("Automatisch erstellte Berechnungshilfe ohne Gewähr – keine steuerliche Beratung. "
                  "Erstellt mit Bitpanda-CSV-TO-Steuerbericht.")
    ax.text(0.5, 0.06, textwrap.fill(disclaimer, 100), ha="center", fontsize=7, color="#777777")

    plt.savefig(path, format="pdf")
    plt.close(fig)
    return path
