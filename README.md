# Crypto Tax Report Generator

Dieses Tool analysiert den Transaktions-Export von Bitpanda (CSV oder XLSX), berechnet Gewinne/Verluste nach der FIFO-Methode und erstellt einen nachvollziehbaren Report als PDF, CSV und XLSX für die deutsche Steuererklärung (Anlage SO).

## Legal Notice

**Dieses Tool stellt keine professionelle steuerliche Beratung dar.**
Die generierten Dokumente und Berechnungen dienen lediglich als Unterstützung und Orientierung für die private Steuererklärung.
Für die Einreichung beim Finanzamt oder rechtlich verbindliche Auskünfte wenden Sie sich bitte an eine*n Steuerberater*in oder das Finanzamt.
Der Autor übernimmt keine Haftung für die Richtigkeit, Vollständigkeit oder rechtliche Verwendbarkeit der Ergebnisse.

## Wie gerechnet wird

- **FIFO je Asset**: Verkäufe verbrauchen die ältesten Käufe zuerst.
- **Bewertung je Kauf-Tranche**: Ein Verkauf, der mehrere Käufe verbraucht, wird in Tranchen aufgeteilt – jede Tranche erhält anteiligen Erlös, eigene Anschaffungskosten und eine **eigene Haltedauer**. So wird ein Verkauf, der teils alte (steuerfreie) und teils junge (steuerbare) Bestände umfasst, korrekt getrennt.
- **Jahresfrist per Datum**: Steuerfrei ist eine Tranche, wenn der Verkauf **nach Ablauf eines Jahres** ab Anschaffung erfolgt (Datumsvergleich, schaltjahrfest – keine 365-Tage-Zählung).
- **Krypto-zu-Krypto-Tausch** (`trade`) zählt als Veräußerung der abgegebenen und Anschaffung der erhaltenen Coins.
- **EUR-Gebühren** aus dem Export erhöhen die Anschaffungskosten (Kauf) bzw. mindern den Erlös (Verkauf).
- **Fehlende Kaufhistorie**: Verkäufe von Beständen ohne erfasste Käufe (z. B. per Transfer von einer anderen Wallet/Börse eingegangen) werden mit Kostenbasis 0 angesetzt, **konservativ als steuerbar behandelt** und deutlich markiert (Warnung in der Konsole, Spalte „Kostenbasis unvollständig", Hinweis im PDF). Diese Positionen musst du manuell prüfen und ggf. um die echten Anschaffungsdaten ergänzen.
- **Freigrenze**: Das PDF weist auf die Freigrenze des § 23 EStG hin (600 € bis 2023, 1.000 € ab 2024), wendet sie aber bewusst nicht automatisch an.

### Bekannte Grenzen

- Gebühren in Kryptowährungen (z. B. BEST) werden nicht verrechnet, nur gezählt und gemeldet.
- Staking-Rewards, Lending, Airdrops u. ä. werden nicht gesondert behandelt.
- Transfers/Deposits liefern keine Kostenbasis (siehe oben).

## Usage

1. Requirements installieren:

   ```bash
   pip install -r requirements.txt
   ```

2. Bitpanda-Export (CSV oder XLSX) in den Ordner `upload/` legen.

3. Skript ausführen:

   ```bash
   python main.py --year 2025 --name "Max Mustermann" --street "Musterstraße 1" --city "12345 Musterstadt"
   ```

   Ohne `--input` wird automatisch die neueste Datei aus `upload/` verwendet. Weitere Optionen: `--output-dir`, `--formats csv,xlsx,pdf`. Alle Optionen: `python main.py --help`.

Die Ausgabedateien landen im Ordner `output/`:

| Datei | Inhalt |
|---|---|
| `steuerreport_kryptogewinne_details.csv` | Master-Datei: alle Tranchen aller Jahre |
| `Steuerreport_<Jahr>_Detailnachweis.csv/.xlsx` | Detailnachweis je Kauf-Tranche für das Steuerjahr |
| `Steuererklaerung_<Jahr>_Final.pdf` | Zusammenfassung für die Anlage SO |
| `Steuerreport_<Jahr>_Pruefnachweis.xlsx` | Vollständiger Prüfnachweis: Zusammenfassung, FIFO-Zuordnung (Jahr + gesamt), alle Original-Transaktionen, Restbestände je Asset |

Der Prüfnachweis ist für den Fall gedacht, dass das Finanzamt Belege anfordert: Er macht die komplette Herleitung vom Original-Export bis zum Ergebnis nachvollziehbar. Zusätzlich empfiehlt es sich, den unveränderten Bitpanda-Export selbst aufzubewahren.

## Entwicklung

```bash
pip install pytest
python -m pytest tests/
```

Die Tests decken u. a. ab: Tranchen-Aufteilung über die Jahresfrist hinweg, fehlende Kaufhistorie, Schaltjahr-Grenzfälle der Jahresfrist, Gebührenverrechnung und Krypto-zu-Krypto-Tausch.

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file.
