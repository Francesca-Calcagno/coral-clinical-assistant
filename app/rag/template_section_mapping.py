"""Mapping prudente tra titoli reali di template e placeholder narrativi."""

from __future__ import annotations

import re


def infer_narrative_placeholder_from_section_title(section_title: str) -> str | None:
    normalized = _normalize_title(section_title)
    if not normalized:
        return None
    if normalized.startswith("diagnosi"):
        return None

    if _contains_any(
        normalized,
        [
            "terapia alla dimissione",
            "terapia consigliata",
            "terapia domiciliare",
        ],
    ):
        return "discharge_therapy"

    if _contains_any(
        normalized,
        [
            "indicazioni",
            "controlli",
            "follow-up",
            "follow up",
            "raccomandazioni",
        ],
    ):
        return "discharge_instructions"

    if _contains_any(
        normalized,
        [
            "stato alla dimissione",
            "condizioni alla dimissione",
            "esito",
            "esito evento",
            "dimissione",
        ],
    ):
        return "discharge_status"

    if _contains_any(
        normalized,
        [
            "procedure",
            "interventi",
            "consulenze",
            "trattamenti",
        ],
    ):
        return "procedures_and_consultations"

    if _contains_any(
        normalized,
        [
            "dati principali",
            "dati clinici",
            "dati di laboratorio",
            "accertamenti",
            "esami",
            "clinici e di laboratorio",
        ],
    ):
        if _contains_any(normalized, ["laboratorio", "accertamenti", "esami"]):
            return "procedures_and_consultations"
        return "hospital_course"

    if _contains_any(
        normalized,
        [
            "decorso",
            "decorso clinico",
            "decorso durante il ricovero",
            "andamento clinico",
            "evoluzione clinica",
        ],
    ):
        return "hospital_course"

    if _contains_any(
        normalized,
        [
            "motivo del ricovero",
            "motivo ricovero",
            "anamnesi",
            "anamnesi e motivo",
            "ingresso",
            "accesso",
        ],
    ):
        return "reason_for_admission"

    return None


def _normalize_title(section_title: str) -> str:
    normalized = section_title.casefold().strip()
    normalized = normalized.replace("_", " ")
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _contains_any(text: str, needles: list[str]) -> bool:
    return any(needle in text for needle in needles)
