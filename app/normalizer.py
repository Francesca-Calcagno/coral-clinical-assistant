"""Normalizzazione manuale e semantica degli argomenti tool."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from typing import Any

from .reference import load_reference_data

if TYPE_CHECKING:
    import anthropic


# `department` resta supportato come alias utente, ma nel nuovo dataset il filtro
# reale e sull'unita operativa: uoDescription/uoCode/uoId.
UO_ALIASES = {
    "cardiologia": "0801",
    "reparto cardiologia": "0801",
    "cardio": "0801",
    "neurologia": "3201",
    "reparto neurologia": "3201",
    "neuro": "3201",
    "oncologia": "6401",
    "reparto oncologia": "6401",
    "onco": "6401",
    "pediatria": "3901",
    "reparto pediatria": "3901",
    "pediatrico": "3901",
    "pediatrica": "3901",
    "ortopedia": "3601",
    "reparto ortopedia": "3601",
    "trauma arto inferiore": "3601",
    "traumatologia": "3601",
    "pronto soccorso": "Pronto Soccorso",
    "ps": "Pronto Soccorso",
    "emergenza": "Pronto Soccorso",
    "urgenze": "Pronto Soccorso",
}

DEPARTMENT_ALIASES = UO_ALIASES

STATUS_ALIASES = {
    "stabile": "stable",
    "critico": "critical",
    "critica": "critical",
    "osservazione": "observation",
    "in osservazione": "observation",
    "in recupero": "recovering",
    "recupero": "recovering",
    "dimesso": "discharged",
    "dimessa": "discharged",
}

SEMANTIC_NORMALIZATION_MODEL = "claude-haiku-4-5-20251001"
SEMANTIC_FIELDS = {"uo", "department", "uoDescription", "uoCode", "uoId", "status", "adt_status"}


def _coerce(value: Any, mapping: dict[str, str]) -> Any:
    if not isinstance(value, str):
        return value
    return mapping.get(value.strip().lower(), value)


def normalize_arguments(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Applica mapping IT -> valori canonici senza alterare campi sconosciuti."""
    out = dict(arguments)

    if "uo" in out:
        out["uo"] = _coerce(out["uo"], UO_ALIASES)
    if "department" in out:
        out["department"] = _coerce(out["department"], DEPARTMENT_ALIASES)
    if "uoDescription" in out:
        out["uoDescription"] = _coerce(out["uoDescription"], UO_ALIASES)
    if "uoCode" in out:
        out["uoCode"] = _coerce(out["uoCode"], UO_ALIASES)
    if "status" in out:
        out["status"] = _coerce(out["status"], STATUS_ALIASES)

    return out


def _valid_uo_values(reference: dict[str, Any]) -> set[str]:
    return (
        {str(value) for value in reference.get("valid_uo_codes", [])}
        | {str(value) for value in reference.get("valid_uo_descriptions", [])}
        | {str(value) for value in reference.get("valid_uo_ids", [])}
    )


def _needs_semantic_normalization(arguments: dict[str, Any], reference: dict[str, Any]) -> bool:
    """Attiva l'LLM solo quando il dizionario manuale non basta."""
    valid_uos = _valid_uo_values(reference)
    valid_statuses = {str(value) for value in reference.get("valid_adt_statuses", [])}

    for key, value in arguments.items():
        if key not in SEMANTIC_FIELDS or not isinstance(value, str) or not value.strip():
            continue
        if key in {"uo", "department", "uoDescription", "uoCode", "uoId"} and value not in valid_uos:
            return True
        if key in {"status", "adt_status"} and value not in valid_statuses and value not in STATUS_ALIASES.values():
            return True
    return False


def _extract_json_object(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("Semantic normalization did not return JSON")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Semantic normalization JSON must be an object")
    return data


async def semantic_normalize_arguments(
    client: "anthropic.AsyncAnthropic",
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """
    Normalizzazione LLM-based verso valori canonici event+patient.

    Fallback behavior: prima applica sempre gli alias manuali. Se l'LLM fallisce
    o non e sicuro, restituisce gli argomenti manualmente normalizzati; la
    validation successiva decidera se bloccare la chiamata MCP.
    """
    manual = normalize_arguments(tool_name, arguments)
    reference = load_reference_data()
    if not _needs_semantic_normalization(manual, reference):
        return manual

    allowed_payload = {
        "valid_uos": reference.get("valid_uos", []),
        "valid_adt_statuses": reference.get("valid_adt_statuses", []),
    }
    prompt = f"""
Normalizza argomenti tool per SISCA usando solo i valori canonici forniti.
Il dataset usa content.event e content.patient. Il termine "department" nel linguaggio medico
e solo un alias concettuale: deve essere ricondotto, se possibile, a uoCode/uoDescription/uoId.

Tool: {tool_name}
Argomenti attuali: {json.dumps(manual, ensure_ascii=False)}
Valori canonici ammessi: {json.dumps(allowed_payload, ensure_ascii=False)}

Regole:
- Non inventare valori fuori dai reference data.
- Per unita operative preferisci restituire il codice uoCode.
- Esempi: "reparto cuore", "unita cardiaca", "area cardiologica", "pazienti cardiopatici" -> "0801".
- Se un valore e ambiguo o non mappabile, lascialo invariato.
- Rispondi solo con JSON: {{"arguments": {{...}}, "notes": ["..."]}}
"""

    try:
        # LLM-based canonical mapping: usato solo come secondo livello, dopo gli alias manuali.
        response = await client.messages.create(
            model=SEMANTIC_NORMALIZATION_MODEL,
            max_tokens=700,
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        parsed = _extract_json_object(text)
        normalized = parsed.get("arguments")
        if not isinstance(normalized, dict):
            return manual
        out = dict(manual)
        out.update(normalized)
        return out
    except Exception:
        return manual
