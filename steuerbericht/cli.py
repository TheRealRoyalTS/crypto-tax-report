"""
Krypto-Steuerbericht – CLI.

Beispiele:
    krypto-steuerbericht --year 2025 --name "Max Mustermann" --street "Musterstraße 1" --city "12345 Musterstadt"
    krypto-steuerbericht --input bitpanda.csv --input kraken-trades.csv --year 2024
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from steuerbericht.adapters import SUPPORTED, load_files
from steuerbericht.fifo import Warnings, reward_summary, run_fifo, year_summary
from steuerbericht.report import (write_audit_workbook, write_master_csv, write_rewards_csv,
                                  write_year_csv, write_year_pdf, write_year_xlsx)


def find_default_inputs(upload_dir: Path) -> list[Path]:
    return sorted(
        p for p in upload_dir.glob("*") if p.suffix.lower() in (".csv", ".xlsx", ".xls")
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=f"Börsen-Exporte in einen Steuerreport (FIFO) umwandeln. Unterstützt: {SUPPORTED}.")
    parser.add_argument("--input", "-i", action="append",
                        help="Export-Datei (mehrfach angebbar, Börse wird automatisch erkannt). "
                             "Standard: alle Dateien in upload/")
    parser.add_argument("--year", "-y", type=int, default=date.today().year - 1,
                        help="Steuerjahr (Standard: Vorjahr)")
    parser.add_argument("--name", default="Max Mustermann", help="Name für den PDF-Kopf")
    parser.add_argument("--street", default="Musterstraße 1", help="Straße für den PDF-Kopf")
    parser.add_argument("--city", default="12345 Musterstadt", help="PLZ und Ort für den PDF-Kopf")
    parser.add_argument("--output-dir", "-o", default="output", help="Ausgabeordner (Standard: output)")
    parser.add_argument("--formats", default="csv,xlsx,pdf",
                        help="Ausgabeformate, kommagetrennt: csv,xlsx,pdf (Standard: alle)")
    args = parser.parse_args()

    input_paths = [Path(p) for p in args.input] if args.input else find_default_inputs(Path("upload"))
    missing = [p for p in input_paths if not p.exists()]
    if not input_paths or missing:
        if missing:
            print(f"FEHLER: Datei(en) nicht gefunden: {', '.join(str(p) for p in missing)}")
        else:
            print("FEHLER: Keine Eingabedatei gefunden. Lege Exporte in upload/ oder nutze --input.")
        return 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    formats = {f.strip().lower() for f in args.formats.split(",")}

    try:
        df, sources = load_files(input_paths)
    except (ValueError, KeyError) as e:
        print(f"FEHLER beim Einlesen: {e}")
        return 1
    print("Eingelesen: " + "; ".join(sources) + f" – {len(df)} Transaktionen gesamt.")

    warnings = Warnings()
    gains, holdings = run_fifo(df, warnings)
    warnings.report()

    rewards = reward_summary(df, args.year)
    if not rewards["rows"].empty:
        if "csv" in formats:
            print(f"Staking-Rewards (CSV): '{write_rewards_csv(rewards, output_dir)}'")
        print(f"Staking-Rewards {args.year} (§ 22 Nr. 3 EStG): {rewards['total_eur']:.2f} EUR "
              f"aus {len(rewards['rows'])} Gutschriften, Freigrenze {rewards['exemption_limit']} EUR.")

    if gains.empty:
        print("Keine Verkäufe von Kryptowährungen im Export gefunden – nichts zu berichten.")
        return 0

    master = write_master_csv(gains, output_dir)
    print(f"Master-Datei erstellt: '{master}' ({len(gains)} Tranchen-Datensätze, "
          f"Jahre {gains['sale_year'].min()}–{gains['sale_year'].max()})")

    summary = year_summary(gains, args.year)
    if summary["rows"].empty:
        print(f"Keine Verkäufe im Steuerjahr {args.year} gefunden.")
        return 0

    detail_file = None
    if "csv" in formats:
        detail_file = write_year_csv(summary, output_dir)
        print(f"Detailnachweis (CSV): '{detail_file}'")
    if "xlsx" in formats:
        xlsx = write_year_xlsx(summary, output_dir)
        detail_file = detail_file or xlsx
        print(f"Detailnachweis (XLSX): '{xlsx}'")
        audit = write_audit_workbook(summary, gains, df, holdings, output_dir, rewards)
        print(f"Prüfnachweis (XLSX, inkl. aller Transaktionen): '{audit}'")
    if "pdf" in formats:
        pdf = write_year_pdf(summary, output_dir, args.name, args.street, args.city,
                             detail_file or master, rewards)
        print(f"PDF-Zusammenfassung: '{pdf}'")

    print(f"\nErgebnis {args.year}: innerhalb Jahresfrist {summary['taxable_result']:.2f} EUR, "
          f"nach Jahresfrist (nicht steuerbar) {summary['tax_free_result']:.2f} EUR, "
          f"Freigrenze {summary['exemption_limit']} EUR.")
    if summary["incomplete_rows"]:
        print(f"ACHTUNG: {summary['incomplete_rows']} Position(en) mit unvollständiger Kaufhistorie – bitte prüfen!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
