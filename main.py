"""
Bitpanda-CSV-TO-Steuerbericht – CLI.

Beispiele:
    python main.py --year 2025 --name "Max Mustermann" --street "Musterstraße 1" --city "12345 Musterstadt"
    python main.py --input upload/bitpanda-trades.csv --year 2024 --formats csv,pdf
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from fifo import Warnings, load_transactions, run_fifo, year_summary
from report import (write_audit_workbook, write_master_csv, write_year_csv,
                    write_year_pdf, write_year_xlsx)


def find_default_input(upload_dir: Path) -> Path | None:
    candidates = sorted(
        [p for p in upload_dir.glob("*") if p.suffix.lower() in (".csv", ".xlsx", ".xls")],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Bitpanda-Export in einen Steuerreport (FIFO) umwandeln.")
    parser.add_argument("--input", "-i", help="Bitpanda-Export (CSV oder XLSX). Standard: neueste Datei in upload/")
    parser.add_argument("--year", "-y", type=int, default=date.today().year - 1,
                        help="Steuerjahr (Standard: Vorjahr)")
    parser.add_argument("--name", default="Max Mustermann", help="Name für den PDF-Kopf")
    parser.add_argument("--street", default="Musterstraße 1", help="Straße für den PDF-Kopf")
    parser.add_argument("--city", default="12345 Musterstadt", help="PLZ und Ort für den PDF-Kopf")
    parser.add_argument("--output-dir", "-o", default="output", help="Ausgabeordner (Standard: output)")
    parser.add_argument("--formats", default="csv,xlsx,pdf",
                        help="Ausgabeformate, kommagetrennt: csv,xlsx,pdf (Standard: alle)")
    args = parser.parse_args()

    input_path = Path(args.input) if args.input else find_default_input(Path("upload"))
    if not input_path or not input_path.exists():
        print("FEHLER: Keine Eingabedatei gefunden. Lege den Bitpanda-Export in upload/ oder nutze --input.")
        return 1

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    formats = {f.strip().lower() for f in args.formats.split(",")}

    print(f"Lese Transaktionen aus '{input_path}' …")
    try:
        df = load_transactions(input_path)
    except (ValueError, KeyError) as e:
        print(f"FEHLER beim Einlesen: {e}")
        return 1

    warnings = Warnings()
    gains, holdings = run_fifo(df, warnings)
    warnings.report()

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
        audit = write_audit_workbook(summary, gains, df, holdings, output_dir)
        print(f"Prüfnachweis (XLSX, inkl. aller Transaktionen): '{audit}'")
    if "pdf" in formats:
        pdf = write_year_pdf(summary, output_dir, args.name, args.street, args.city,
                             detail_file or master)
        print(f"PDF-Zusammenfassung: '{pdf}'")

    print(f"\nErgebnis {args.year}: innerhalb Jahresfrist {summary['taxable_result']:.2f} EUR, "
          f"nach Jahresfrist (nicht steuerbar) {summary['tax_free_result']:.2f} EUR, "
          f"Freigrenze {summary['exemption_limit']} EUR.")
    if summary["incomplete_rows"]:
        print(f"ACHTUNG: {summary['incomplete_rows']} Position(en) mit unvollständiger Kaufhistorie – bitte prüfen!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
