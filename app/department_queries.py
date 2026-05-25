"""Query strutturate su reparti e posti letto risolte senza RAG."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any


DEPARTMENT_OCCUPANCY_TOOL = "get_department_occupancy"

DEPARTMENT_TERMS = {
    "cardiologia": "0801",
    "reparto cardiologia": "0801",
    "cardiology": "cardiology",
    "neurologia": "3201",
    "reparto neurologia": "3201",
    "neurology": "neurology",
    "oncologia": "6401",
    "reparto oncologia": "6401",
    "oncology": "oncology",
    "pediatria": "3901",
    "reparto pediatria": "3901",
    "pediatrics": "pediatrics",
    "pronto soccorso": "emergency",
    "emergency": "emergency",
}


def detect_department_occupancy_department(question: str) -> str | None:
    """Riconosce richieste sui posti letto disponibili/capienza di un reparto."""
    text = _normalize_text(question)
    asks_beds = _has_any(text, "posto", "posti", "letto", "letti", "disponibil", "occupazione", "capienza")
    if not asks_beds:
        return None

    for term in sorted(DEPARTMENT_TERMS, key=len, reverse=True):
        if term in text:
            return DEPARTMENT_TERMS[term]

    return None


async def answer_department_occupancy_query(
    mcp: Any,
    question: str,
) -> tuple[str, list[dict[str, Any]], float, list[str]] | None:
    department = detect_department_occupancy_department(question)
    if department is None:
        return None

    tool_calls: list[dict[str, Any]] = []
    available_tools = {getattr(tool, "name", "") for tool in getattr(mcp, "tools", [])}
    if DEPARTMENT_OCCUPANCY_TOOL not in available_tools:
        return (
            "Non posso rispondere in modo sicuro: il tool strutturato sui posti letto di reparto non e disponibile.",
            tool_calls,
            0.0,
            ["Query posti letto bloccata: get_department_occupancy non disponibile."],
        )

    arguments = {"department": department}
    try:
        result = await mcp.call_tool(DEPARTMENT_OCCUPANCY_TOOL, arguments)
        occupancy = parse_department_occupancy_result(result)
        tool_calls.append({
            "name": DEPARTMENT_OCCUPANCY_TOOL,
            "arguments": arguments,
            "result": json.dumps(occupancy, ensure_ascii=False)[:1000],
        })
    except Exception as exc:
        return (
            "Non posso rispondere in modo sicuro: i dati strutturati sui posti letto non sono recuperabili.",
            tool_calls,
            0.0,
            [f"Query posti letto bloccata: errore recupero occupazione ({exc})."],
        )

    return (
        _format_department_occupancy_answer(occupancy),
        tool_calls,
        1.0,
        ["Query posti letto risolta con get_department_occupancy, senza RAG."],
    )


def parse_department_occupancy_result(result: Any) -> dict[str, Any]:
    if getattr(result, "isError", False):
        raise ValueError("tool occupazione reparto ha restituito errore")
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        parsed = json.loads(result)
        if isinstance(parsed, dict):
            return parsed
    content = getattr(result, "content", None)
    if content is None:
        raise ValueError("formato risultato occupazione non supportato")
    text_parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            return block
        text = getattr(block, "text", None)
        if isinstance(text, str):
            text_parts.append(text)
        elif isinstance(block, str):
            text_parts.append(block)
    if not text_parts:
        raise ValueError("nessun contenuto occupazione parsabile")
    parsed = json.loads("\n".join(text_parts))
    if not isinstance(parsed, dict):
        raise ValueError("risultato occupazione non parsabile come oggetto JSON")
    return parsed


def _format_department_occupancy_answer(occupancy: dict[str, Any]) -> str:
    department_name = occupancy.get("department_name") or occupancy.get("department") or "il reparto richiesto"
    beds_total = occupancy.get("beds_total")
    beds_available = occupancy.get("beds_available")
    active_patients = occupancy.get("active_patients")

    if beds_total is None or beds_available is None:
        bed_sentence = (
            f"Per {department_name} il mock non espone un dato completo sui posti letto disponibili/totali; "
            "non li stimo dal numero di pazienti presenti."
        )
    else:
        bed_sentence = (
            f"In {department_name} risultano {beds_available} posti letto disponibili su {beds_total} totali."
        )

    if active_patients == 1:
        patient_sentence = "Nel mock clinico e presente 1 paziente attivo associato al reparto."
    elif active_patients is None:
        patient_sentence = "Il numero di pazienti attivi associati al reparto non e disponibile."
    else:
        patient_sentence = (
            f"Nel mock clinico sono presenti {active_patients} pazienti attivi associati al reparto."
        )

    return f"{bed_sentence} {patient_sentence}"


def _has_any(text: str, *needles: str) -> bool:
    return any(needle in text for needle in needles)


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()
