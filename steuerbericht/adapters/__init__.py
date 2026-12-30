"""Adapter-Registry: erkennt das Export-Format automatisch und lädt Dateien."""

from pathlib import Path

import pandas as pd

from . import bitpanda, kraken, kraken_ledger
from .base import CANONICAL_COLUMNS  # noqa: F401  (Re-Export für Nutzer)

ADAPTERS = [bitpanda, kraken, kraken_ledger]

SUPPORTED = ", ".join(a.NAME for a in ADAPTERS)


def _detect(path: Path):
    for adapter in ADAPTERS:
        if adapter.detect(path):
            return adapter
    return None


def load_file(path: str | Path) -> tuple[pd.DataFrame, str]:
    """Lädt eine Export-Datei mit dem passenden Adapter. → (DataFrame, Börsenname)"""
    path = Path(path)
    adapter = _detect(path)
    if adapter is not None:
        return adapter.load(path), adapter.NAME
    raise ValueError(
        f"Format von '{path.name}' nicht erkannt. Unterstützte Exporte: {SUPPORTED}. "
        "Weitere Börsen können als Adapter ergänzt werden (siehe CONTRIBUTING.md)."
    )


def load_files(paths: list[str | Path]) -> tuple[pd.DataFrame, list[str]]:
    """
    Lädt mehrere Exporte (auch verschiedener Börsen), führt sie zusammen und
    sortiert chronologisch – so landen Kauf auf Börse A und Verkauf auf
    Börse B im selben FIFO-Bestand.
    """
    frames, sources = [], []
    detected = [(Path(p), _detect(Path(p))) for p in paths]
    has_ledger = any(a is kraken_ledger for _, a in detected)
    for p, adapter in detected:
        if adapter is None:
            load_file(p)  # wirft die hilfreiche Fehlermeldung
        if has_ledger and adapter is kraken:
            # Das Ledger enthält alle Trades bereits – sonst würden sie doppelt gezählt
            print(f"HINWEIS: '{p.name}' (Kraken trades.csv) übersprungen, da ein Kraken-Ledger "
                  "eingelesen wird, das alle Trades bereits enthält.")
            continue
        frames.append(adapter.load(p))
        sources.append(f"{p.name} ({adapter.NAME})")
    merged = pd.concat(frames, ignore_index=True)
    merged.sort_values(by="Timestamp", inplace=True)
    merged.reset_index(drop=True, inplace=True)
    return merged, sources
