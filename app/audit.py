"""Audit log strutturato e persistente per azioni clinicamente rilevanti.

Distinto dal logging di debug (modulo `logging`, vedi `app.evaluator`/
`app.services.discharge_service`/`app.rag.discharge_narrative_synthesizer`):
questo modulo scrive un evento append-only per riga (JSON Lines) su
logs/audit.jsonl, pensato per restare consultabile nel tempo (chi ha fatto
cosa, quando, su quale paziente/evento, con quale esito), non per il debug
del processo in corso.

Non scrivere mai testo libero del medico (`question`) in `detail`: solo
identificativi strutturati (patient_id, event_id e simili), coerentemente
con `audit_log`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUDIT_LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "audit.jsonl"


def audit_log(
    doctor_id: str | None,
    conversation_id: str | None,
    action_type: str,
    patient_id: str | None = None,
    event_id: str | None = None,
    outcome: str = "success",
    detail: dict[str, Any] | None = None,
) -> None:
    """Scrive un evento di audit append-only su logs/audit.jsonl.

    `detail` deve contenere solo identificativi/metadati strutturati, mai
    il testo libero della domanda del medico.
    """
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "doctor_id": doctor_id,
        "conversation_id": conversation_id,
        "action_type": action_type,
        "patient_id": patient_id,
        "event_id": event_id,
        "outcome": outcome,
        "detail": detail,
    }
    AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
