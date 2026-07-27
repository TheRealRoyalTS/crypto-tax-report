"""Adapter-Registry: erkennt das Export-Format automatisch und lädt Dateien."""

from pathlib import Path

import pandas as pd

from . import bitpanda, kraken
from .base import CANONICAL_COLUMNS  # noqa: F401  (Re-Export für Nutzer)

ADAPTERS = [bitpanda, kraken]

SUPPORTED = ", ".join(a.NAME for a in ADAPTERS)


def load_file(path: str | Path) -> tuple[pd.DataFrame, str]:
    """Lädt eine Export-Datei mit dem passenden Adapter. → (DataFrame, Börsenname)"""
    path = Path(path)
    for adapter in ADAPTERS:
        if adapter.detect(path):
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
    for p in paths:
        df, name = load_file(p)
        frames.append(df)
        sources.append(f"{Path(p).name} ({name})")
    merged = pd.concat(frames, ignore_index=True)
    merged.sort_values(by="Timestamp", inplace=True)
    merged.reset_index(drop=True, inplace=True)
    return merged, sources
