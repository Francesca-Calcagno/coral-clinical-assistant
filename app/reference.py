"""Caricamento dei valori canonici usati da normalizzazione e validazione."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


REFERENCE_FILE = Path(__file__).resolve().parent.parent / "data" / "reference_data.json"


@lru_cache(maxsize=1)
def load_reference_data() -> dict[str, Any]:
    with REFERENCE_FILE.open(encoding="utf-8") as f:
        return json.load(f)
