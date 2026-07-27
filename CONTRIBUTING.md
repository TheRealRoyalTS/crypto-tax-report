# Contributing

Danke für dein Interesse! Beiträge sind willkommen – besonders **neue Börsen-Adapter** und echte (anonymisierte) Export-Beispiele.

## Setup

```bash
git clone https://github.com/TheRealRoyalTS/crypto-tax-report.git
cd crypto-tax-report
pip install -e . pytest
python -m pytest tests/
```

## Workflow

1. Issue anlegen oder ein bestehendes kommentieren
2. Feature-Branch von `main` erstellen (`feature/<issue-nr>-kurzer-name`)
3. Änderung + Tests schreiben – **PRs ohne Tests für neue Rechenlogik werden nicht gemerged**, das ist bei einem Steuertool nicht verhandelbar
4. `python -m pytest tests/` muss grün sein (läuft auch in der CI)
5. Pull Request eröffnen

## Einen neuen Börsen-Adapter schreiben

Die gesamte Börsen-Spezifik lebt in `steuerbericht/adapters/`. Ein Adapter ist ein Modul mit drei Dingen:

```python
# steuerbericht/adapters/meineboerse.py
NAME = "MeineBörse"

def detect(path: Path) -> bool:
    """Erkennt am Dateikopf/Header, ob der Export zu dieser Börse gehört."""

def load(path: Path) -> pd.DataFrame:
    """Normalisiert den Export ins kanonische Schema (siehe base.py)
    und gibt finalize(df) zurück."""
```

Das kanonische Schema ist in `steuerbericht/adapters/base.py` dokumentiert. Wichtige Regeln:

- **Beträge in EUR.** Trades in anderen Quote-Währungen ohne EUR-Umrechnung bitte überspringen und per `print`-Hinweis melden (siehe Kraken-Adapter als Vorlage).
- Krypto-zu-Krypto-Tausche als zwei Zeilen abbilden: `trade`/`outgoing` (Veräußerung) und `trade`/`incoming` (Anschaffung), jeweils mit dem EUR-Gegenwert.
- Gebühren mit `Fee` + `Fee asset` angeben; nur EUR-Gebühren werden verrechnet.

Dann:

1. Adapter in `steuerbericht/adapters/__init__.py` zur `ADAPTERS`-Liste hinzufügen
2. Tests in `tests/test_adapters.py` ergänzen: Erkennung, Normalisierung und mindestens ein FIFO-Durchlauf mit einem **inline eingebetteten, anonymisierten Beispiel-Export** (keine echten Daten, keine echten Beträge!)
3. Börse in der README-Tabelle eintragen

## Datenschutz bei Beiträgen

Niemals echte Exporte, Kontodaten, Adressen oder echte Transaktionsbeträge committen – auch nicht in Tests oder Issues. Für Bug-Reports reichen der Header und 1–2 erfundene Beispielzeilen im Originalformat.

## Wichtig

Dieses Projekt ist eine Berechnungshilfe und keine steuerliche Beratung. Änderungen an der Rechenlogik (Fristen, Kostenbasis, Gebühren) bitte im PR mit Quelle begründen (z. B. BMF-Schreiben) – und im Zweifel als Issue diskutieren, bevor Code entsteht.

## Release (Maintainer)

1. Version in `pyproject.toml` und `steuerbericht/__init__.py` erhöhen, committen
2. Tag pushen:

   ```bash
   git tag v1.1.0 && git push origin v1.1.0
   ```

Die Publish-Pipeline testet, baut sdist + Wheel, erstellt das GitHub-Release mit den Artefakten und veröffentlicht via Trusted Publishing (OIDC, ohne Token) auf PyPI.
