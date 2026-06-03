"""Deterministic narrative synthesis from field-aware scoped evidence."""

from __future__ import annotations

import re

from .discharge_draft_builder import MISSING_NARRATIVE
from .discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence
from .discharge_narrative_evidence import NarrativeEvidenceSelection, select_narrative_evidence
from .discharge_narrative_synthesizer import clean_clinical_note_for_narrative, synthesize_narrative_section


CONTROLLED_NARRATIVE_KEYS = {"reason_for_admission", "clinical_course", "cardiovascular_history"}
NARRATIVE_GENERATION_MODES = {"short_narrative", "extended_narrative", "history_narrative", "diagnostic_text"}


def synthesize_field_aware_narrative(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    evidence: TargetEvidence | str | None,
    generation_mode: str | None = None,
) -> str | None:
    """Build a short clinical narrative from patient/event scoped field evidence only."""
    narrative_profile = _narrative_profile(section_key, generation_mode)
    if narrative_profile is None:
        return None

    selection = select_field_aware_narrative_evidence(
        section_key,
        section_title,
        structured_values,
        evidence,
        generation_mode=narrative_profile,
    )
    text = compose_narrative_evidence(
        selection.accepted_snippets or ((selection.accepted_text,) if selection.accepted_text else ()),
        generation_mode=narrative_profile,
        section_key=section_key,
        section_title=section_title,
    )
    event_reason = _usable_event_reason(structured_values) if narrative_profile == "short_narrative" else ""
    if not text and not event_reason:
        return None

    source = "\n\n".join(part for part in (event_reason, text) if part)
    synthesized = synthesize_narrative_section(
        section_key,
        section_title,
        structured_values,
        source,
        generation_mode=narrative_profile,
    )
    if synthesized == MISSING_NARRATIVE:
        return None
    return synthesized


def select_field_aware_narrative_evidence(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    evidence: TargetEvidence | str | None,
    generation_mode: str | None = None,
    source_policy: str = "",
) -> NarrativeEvidenceSelection:
    narrative_profile = _narrative_profile(section_key, generation_mode)
    text = _scoped_evidence_text(evidence, structured_values)
    if narrative_profile is None:
        return NarrativeEvidenceSelection(accepted_text=text, accepted_snippets=(text,) if text else ())
    return select_narrative_evidence(
        section_key=section_key,
        section_title=section_title,
        generation_mode=narrative_profile,
        source_policy=source_policy,
        evidence_text=text,
    )


def compose_narrative_evidence(
    snippets: tuple[str, ...] | list[str],
    generation_mode: str | None,
    section_key: str = "",
    section_title: str = "",
) -> str:
    """Normalize and group accepted snippets before synthesis, without adding facts."""
    del section_key, section_title
    cleaned = [_normalize_evidence_snippet(snippet) for snippet in snippets]
    cleaned = [snippet for snippet in cleaned if snippet]
    cleaned = _dedupe_similar_snippets(cleaned)
    if generation_mode == "short_narrative":
        cleaned = cleaned[:3]
    elif generation_mode == "history_narrative":
        cleaned = cleaned[:4]
    else:
        cleaned = cleaned[:6]
    return "\n".join(cleaned)


def _scoped_evidence_text(evidence: TargetEvidence | str | None, structured_values: dict[str, str]) -> str:
    if evidence is None:
        return ""
    if isinstance(evidence, str):
        return clean_clinical_note_for_narrative(evidence)

    patient_id = str(structured_values.get("patient_id") or "")
    event_id = str(structured_values.get("event_id") or "")
    chunks: list[ClinicalEvidenceChunk] = []
    for chunk in evidence.evidence:
        metadata = chunk.metadata or {}
        if patient_id and metadata.get("patient_id") != patient_id:
            continue
        if event_id and metadata.get("event_id") != event_id:
            continue
        chunks.append(chunk)

    text = "\n\n".join(chunk.text for chunk in chunks[:4])
    return clean_clinical_note_for_narrative(text)


def _normalize_evidence_snippet(snippet: str) -> str:
    clean = clean_clinical_note_for_narrative(snippet)
    clean = re.sub(r"\bpz\b", "paziente", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bqtc\b", "QTc", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bcpap\b", "CPAP", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bniv\b", "NIV", clean, flags=re.IGNORECASE)
    clean = re.sub(
        r"\b(ECG|Ecocardiogramma|Elettrocardiogramma|RX|TAC|RMN)\s*:\s*(?:\1\s*:\s*)+",
        r"\1: ",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(r"^\s*(note|descrizione|diario)\s*[:,;-]\s*", "", clean, flags=re.IGNORECASE)
    return re.sub(r"[ \t]+", " ", clean).strip(" ;,")


def _dedupe_similar_snippets(snippets: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for snippet in snippets:
        marker = _snippet_marker(snippet)
        if not marker or marker in seen:
            continue
        if any(_is_near_duplicate(marker, existing) for existing in seen):
            continue
        seen.add(marker)
        deduped.append(snippet)
    return deduped


def _snippet_marker(text: str) -> str:
    return re.sub(r"\W+", "", text.casefold())


def _is_near_duplicate(marker: str, existing: str) -> bool:
    if len(marker) < 24 or len(existing) < 24:
        return False
    shorter, longer = sorted((marker, existing), key=len)
    return shorter in longer and len(shorter) / len(longer) > 0.72


def _usable_event_reason(structured_values: dict[str, str]) -> str:
    reason = str(structured_values.get("event_reason") or "").strip()
    if not reason or reason == MISSING_NARRATIVE or reason.casefold() == "dato non disponibile":
        return ""
    return re.sub(r"\s+", " ", reason)


def _narrative_profile(section_key: str, generation_mode: str | None) -> str | None:
    if generation_mode in NARRATIVE_GENERATION_MODES:
        return generation_mode
    if section_key == "reason_for_admission":
        return "short_narrative"
    if section_key == "clinical_course":
        return "extended_narrative"
    if section_key == "cardiovascular_history":
        return "history_narrative"
    return None


def _filter_evidence_for_section(narrative_profile: str, text: str) -> str:
    if not text:
        return ""
    sentences = _sentences(text)
    if narrative_profile == "short_narrative":
        return " ".join(sentence for sentence in sentences if _is_admission_sentence(sentence))
    if narrative_profile == "extended_narrative":
        selected = [
            sentence
            for sentence in sentences
            if _is_course_sentence(sentence) and not _is_prescriptive_sentence(sentence)
        ]
        return " ".join(selected)
    if narrative_profile == "history_narrative":
        selected = [
            sentence
            for sentence in sentences
            if _is_history_sentence(sentence) and not _is_acute_or_therapy_sentence(sentence)
        ]
        return " ".join(selected)
    return text


def _sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    return [part.strip() for part in re.split(r"(?<=[.;!?])\s+", clean) if part.strip()]


def _is_admission_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(term in normalized for term in ("motivo", "ricovero", "accesso", "ingresso", "dispnea", "dolore", "shock", "ps", "utic", "trasfer"))


def _is_course_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "decorso",
            "evoluzione",
            "andamento",
            "post-operatorio",
            "post operatorio",
            "durante",
            "degenza",
            "successivamente",
            "progressivo",
            "miglioramento",
            "peggioramento",
            "compenso",
            "stabilizzazione",
            "monitoraggio",
        )
    )


def _is_history_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "anamnesi",
            "pregresso",
            "pregressa",
            "storia",
            "cardiopatia",
            "cabg",
            "ptca",
            "icd",
            "fibrillazione atriale",
            "ima",
            "angina",
        )
    )


def _is_prescriptive_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(term in normalized for term in ("terapia alla dimissione", "follow-up", "follow up", "raccomanda", "indicazioni", "controllo ambulatoriale"))


def _is_acute_or_therapy_sentence(sentence: str) -> bool:
    normalized = sentence.casefold()
    return any(
        term in normalized
        for term in (
            "motivo del ricovero",
            "ingresso in sala",
            "procedura urgente",
            "shock",
            "fase acuta",
            "terapia",
            "follow-up",
            "follow up",
            "raccomanda",
            "indicazioni",
        )
    )
