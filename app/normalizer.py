"""Mappa termini italiani ai valori canonici accettati dal MCP server."""

from typing import Any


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
