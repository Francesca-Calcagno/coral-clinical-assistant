"""Compilazione di template dimissione strutturati con macro-sezioni e campi."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .clinical_notes_ingestion import build_clinical_notes_index
from .clinical_notes_retriever import retrieve_patient_clinical_notes
from .discharge_field_rag_schema import TargetEvidence
from .discharge_draft_builder import (
    EXITUS_INSTRUCTIONS,
    MISSING_NARRATIVE,
    MISSING_VALUE,
    build_rag_values_for_template_placeholders,
    build_template_key_candidates,
)
from .discharge_narrative_synthesizer import synthesize_section_locally
from .discharge_narrative_synthesizer import synthesize_narrative_section


STRUCTURED_TEMPLATES_DIR = Path("templates/discharge_letters_structured")

ANAMNESIS_TERMS = [
    "anamnesi",
    "pregresso",
    "pregressa",
    "storia di",
    "precedente",
    "cabg",
    "ptca",
    "icd",
    "fa persistente",
    "cardiopatia ischemica",
    "ricoveri precedenti",
]

ANAMNESIS_CONTEXT_TERMS = ["anamnesi", "pregresso", "pregressa", "storia di", "precedente", "ricoveri precedenti"]
CARDIOVASCULAR_HISTORY_TERMS = ["cabg", "ptca", "icd", "fa persistente", "cardiopatia ischemica", "ima", "angina"]

DIAGNOSTIC_TERMS = {
    "ecg": ["ecg", "elettrocardiogramma"],
    "echocardiogram": ["ecocardiogramma", "ecocardio", "ecoscopia", "fe "],
}


def load_structured_discharge_template_info(
    department: str,
    templates_dir: str | Path = STRUCTURED_TEMPLATES_DIR,
) -> dict[str, Any] | None:
    base = Path(templates_dir)
    for candidate in build_template_key_candidates(department):
        path = base / f"{candidate}.json"
        if path.exists():
            template = json.loads(path.read_text(encoding="utf-8"))
            return {
                "template": template,
                "template_path": str(path),
                "template_key": candidate,
                "template_type": "structured_json",
                "template_source": "structured_json",
                "is_fallback": False,
            }
    return None


def build_sections_from_structured_template(
    template: dict[str, Any],
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None = None,
) -> list[dict[str, Any]]:
    sections = []
    for section_template in template.get("sections", []):
        section = _build_section(section_template, structured_values, field_evidence=field_evidence)
        sections.append(section)
    return sections


def render_template_markdown_from_json(template_json: dict[str, Any]) -> str:
    """Render a Markdown preview directly from the structured JSON template."""
    title = str(template_json.get("title") or "Lettera di dimissione").strip()
    rendered = [f"# {title}"]

    for section in template_json.get("sections", []):
        section_title = str(section.get("title") or section.get("key") or "Sezione").strip()
        rendered.append("")
        rendered.append(f"## {section_title}")

        if str(section.get("section_type", "")).casefold() == "field_group":
            fields = section.get("fields") if isinstance(section.get("fields"), list) else []
            for field in fields:
                if not isinstance(field, dict):
                    continue
                label = str(field.get("label") or field.get("key") or "Campo").strip()
                key = str(field.get("key") or "").strip()
                placeholder = f" {{{key}}}" if key else ""
                rendered.append(f"- {label}:{placeholder}")

    return "\n".join(rendered).strip()


def render_structured_sections_markdown(
    title: str,
    sections: list[dict[str, Any]],
    identifiers: dict[str, str] | None = None,
) -> str:
    rendered: list[str] = []
    if identifiers:
        for key, label in [("event_code", "Codice evento"), ("event_id", "Event ID"), ("patient_id", "Patient ID")]:
            value = identifiers.get(key)
            if value:
                rendered.append(f"{label}: {value}")
        if rendered:
            rendered.append("")
    rendered.append(f"# {title}")

    for section in sections:
        rendered.append("")
        rendered.append(f"## {section['title']}")
        rendered.append("")
        fields = section.get("fields") or []
        content = str(section.get("content") or "").strip()
        if content:
            rendered.append(content)
            if fields:
                rendered.append("")
        for field in fields:
            rendered.append(f"- {field['label']}: {field['value']}")

    return "\n".join(rendered).strip()


def structured_template_coverage(template: dict[str, Any], draft_sections: list[dict[str, Any]]) -> dict[str, Any]:
    template_titles = [str(section.get("title", "")).strip() for section in template.get("sections", []) if section.get("title")]
    draft_titles = [str(section.get("title", "")).strip() for section in draft_sections if section.get("title")]
    template_set = {_normalize(title) for title in template_titles}
    draft_set = {_normalize(title) for title in draft_titles}
    missing = [title for title in template_titles if _normalize(title) not in draft_set]
    extra = [title for title in draft_titles if _normalize(title) not in template_set]
    return {
        "template_sections_total": len(template_titles),
        "draft_sections_total": len(draft_titles),
        "missing_sections": missing,
        "extra_sections": extra,
        "all_template_sections_present": not missing,
    }


def _build_section(
    section_template: dict[str, Any],
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None = None,
) -> dict[str, Any]:
    key = str(section_template.get("key", "section"))
    title = str(section_template.get("title", key))
    section_type = str(section_template.get("section_type", "narrative"))
    source_policy = str(section_template.get("source_policy", "rag_or_manual"))
    fields = [_build_field(field, structured_values, key, field_evidence=field_evidence) for field in section_template.get("fields", [])]

    content = ""
    source = "manual_required"
    requires_completion = True
    safety_flags: list[str] = []

    if _is_manual_required_policy(source_policy):
        content = MISSING_NARRATIVE
        source = "manual_required"
        requires_completion = True
    elif key == "diagnosis_and_interventions":
        content = _diagnosis_content(structured_values)
        if _normalize(title).startswith("diagnosi di dimissione"):
            content = structured_values.get("primary_diagnosis", MISSING_VALUE)
            source = "structured"
        else:
            source = "mixed"
        requires_completion = False
        safety_flags = ["diagnosis_from_structured_data"]
    elif key == "reason_for_admission":
        evidence_content = _field_evidence_text(field_evidence, key)
        if evidence_content != MISSING_NARRATIVE:
            reason = structured_values.get("event_reason", "")
            content = _compact_text("\n\n".join(part for part in [reason if reason != MISSING_VALUE else "", evidence_content] if part))
        else:
            content = build_rag_values_for_template_placeholders(
                structured_values["patient_id"],
                structured_values["event_id"],
                {"reason_for_admission"},
                adt_status=structured_values.get("adt_status"),
                event_reason=structured_values.get("event_reason"),
            ).get("reason_for_admission", MISSING_NARRATIVE)
        content = synthesize_narrative_section(key, title, structured_values, content)
        source = "mixed" if content != MISSING_NARRATIVE else "manual_required"
        if evidence_content != MISSING_NARRATIVE:
            safety_flags = ["field_aware_patient_scoped"]
        requires_completion = content == MISSING_NARRATIVE
    elif key in {"clinical_course", "clinical_relevant_data", "prognosis"}:
        placeholder = "hospital_course" if key != "prognosis" else "discharge_status"
        evidence_content = _field_evidence_text(field_evidence, key)
        if evidence_content != MISSING_NARRATIVE:
            content = evidence_content
        else:
            content = build_rag_values_for_template_placeholders(
                structured_values["patient_id"],
                structured_values["event_id"],
                {placeholder},
                adt_status=structured_values.get("adt_status"),
                event_reason=structured_values.get("event_reason"),
            ).get(placeholder, MISSING_NARRATIVE)
        content = synthesize_narrative_section(key, title, structured_values, content)
        source = "rag" if content != MISSING_NARRATIVE else "manual_required"
        if evidence_content != MISSING_NARRATIVE:
            safety_flags = ["field_aware_patient_scoped"]
        requires_completion = content == MISSING_NARRATIVE
    elif key == "cardiovascular_history":
        content = _cardiovascular_history_text(structured_values)
        if content != MISSING_NARRATIVE:
            content = synthesize_narrative_section(key, title, structured_values, content)
            source = "rag"
            requires_completion = False
        else:
            source = "manual_required"
            requires_completion = True
    elif key == "drug_intolerances_allergies":
        allergy = structured_values.get("allergy", "")
        if allergy and allergy != MISSING_VALUE and allergy.casefold() not in {"nega", "nessuna"}:
            content = f"Allergie/intolleranze note: {allergy}."
            source = "structured"
            requires_completion = False
        else:
            content = MISSING_NARRATIVE
    elif key == "clinical_status":
        content = _clinical_status_text(structured_values)
        if content != MISSING_NARRATIVE:
            content = synthesize_narrative_section(key, title, structured_values, content)
            source = "rag"
            requires_completion = False
        elif fields:
            content = ""
            source = _aggregate_source(fields)
            requires_completion = any(field["requires_completion"] for field in fields)
        else:
            content = MISSING_NARRATIVE
    elif key == "follow_up":
        if str(structured_values.get("adt_status", "")).casefold() == "deceduto":
            content = EXITUS_INSTRUCTIONS
            source = "structured"
            requires_completion = False
            safety_flags = ["not_applicable_exitus"]
        else:
            content = MISSING_NARRATIVE
    elif fields:
        content = ""
        source = _aggregate_source(fields)
        requires_completion = any(field["requires_completion"] for field in fields)
    else:
        content = MISSING_NARRATIVE

    section = {
        "key": key,
        "title": title,
        "section_type": section_type,
        "source_policy": source_policy,
        "content": content,
        "fields": fields,
        "source": source,
        "requires_completion": requires_completion,
        **_review_metadata(source, requires_completion, safety_flags),
    }
    return section


def _build_field(
    field_template: dict[str, Any],
    structured_values: dict[str, str],
    section_key: str = "",
    field_evidence: dict[str, TargetEvidence] | None = None,
) -> dict[str, Any]:
    key = str(field_template.get("key", "field"))
    label = str(field_template.get("label", key))
    value = MISSING_NARRATIVE
    source = "manual_required"
    requires_completion = True
    safety_flags: list[str] = []

    target_id = f"{section_key}.{key}" if section_key else key
    evidence = _field_evidence_text(field_evidence, target_id)
    if evidence != MISSING_NARRATIVE and _field_can_use_field_evidence(section_key, key):
        value = synthesize_section_locally(label, evidence, structured_values)
        source = "field_aware_rag"
        requires_completion = True
    elif key == "primary_diagnosis":
        value = structured_values.get("primary_diagnosis", MISSING_VALUE)
        source, requires_completion = ("structured", value == MISSING_VALUE)
    elif key == "secondary_diagnoses":
        value = structured_values.get("secondary_diagnoses", MISSING_VALUE)
        source, requires_completion = ("structured", value == MISSING_VALUE)
    elif key == "procedures":
        value = structured_values.get("surgeries_summary", MISSING_VALUE)
        if value != MISSING_VALUE:
            source, requires_completion = "structured", False
        else:
            value = MISSING_NARRATIVE
    elif key in DIAGNOSTIC_TERMS:
        evidence = _specific_rag_text(
            structured_values,
            " ".join(DIAGNOSTIC_TERMS[key]),
            DIAGNOSTIC_TERMS[key],
            top_k=4,
        )
        if evidence != MISSING_NARRATIVE:
            value = synthesize_section_locally(label, evidence, structured_values)
            source = "rag"
            requires_completion = True
            safety_flags = [f"referto_{'eco' if key == 'echocardiogram' else 'ecg'}_non_disponibile"]

    return {
        "key": key,
        "label": label,
        "value": value,
        "source": source,
        "requires_completion": requires_completion,
        **_review_metadata(source, requires_completion, safety_flags),
    }


def _diagnosis_content(structured_values: dict[str, str]) -> str:
    lines = [
        f"Diagnosi principale: {structured_values.get('primary_diagnosis', MISSING_VALUE)}",
        f"Diagnosi secondarie: {structured_values.get('secondary_diagnoses', MISSING_VALUE)}",
    ]
    procedures = structured_values.get("surgeries_summary", MISSING_VALUE)
    if procedures != MISSING_VALUE:
        lines.append(f"Interventi/procedure codificate: {procedures}")
    return "\n".join(lines)


def _specific_rag_text(
    structured_values: dict[str, str],
    query: str,
    required_terms: list[str],
    top_k: int = 5,
) -> str:
    results = retrieve_patient_clinical_notes(
        patient_id=structured_values["patient_id"],
        event_id=structured_values["event_id"],
        query=query,
        top_k=top_k,
    )
    filtered = []
    for result in results:
        text = str(result.get("text", ""))
        if _contains_any(text, required_terms):
            filtered.append(text)
    if not filtered:
        # Fallback sull'indice gia patient/event scoped per sezioni con termini espliciti.
        for chunk in build_clinical_notes_index():
            metadata = chunk.get("metadata", {})
            if metadata.get("patient_id") != structured_values["patient_id"] or metadata.get("event_id") != structured_values["event_id"]:
                continue
            text = str(chunk.get("text", ""))
            if _contains_any(text, required_terms):
                filtered.append(text)
                if len(filtered) >= top_k:
                    break
    return "\n\n".join(filtered[:3]) if filtered else MISSING_NARRATIVE


def _cardiovascular_history_text(structured_values: dict[str, str]) -> str:
    candidates = retrieve_patient_clinical_notes(
        patient_id=structured_values["patient_id"],
        event_id=structured_values["event_id"],
        query="anamnesi patologica cardiovascolare storia pregressa cardiopatia CABG PTCA ICD",
        top_k=6,
    )
    filtered = []
    for result in candidates:
        text = str(result.get("text", ""))
        if _is_cardiovascular_history_evidence(text):
            filtered.append(text)
    return "\n\n".join(filtered[:2]) if filtered else MISSING_NARRATIVE


def _clinical_status_text(structured_values: dict[str, str]) -> str:
    return _specific_rag_text(
        structured_values,
        "stato clinico condizioni cliniche parametri emodinamico dimissione compenso",
        ["stato clinico", "condizioni cliniche", "compenso", "stabile", "parametri", "emodinam"],
        top_k=4,
    )


def _is_cardiovascular_history_evidence(text: str) -> bool:
    normalized = text.casefold()
    if any(term in normalized for term in ["controllo icd", "episodio di fv", "episodi di tpsv", "rivalutare entro"]):
        return False
    if any(term in normalized for term in ANAMNESIS_CONTEXT_TERMS):
        return any(term in normalized for term in CARDIOVASCULAR_HISTORY_TERMS)
    explicit_history_terms = ["pregresso", "pregressa", "storia di", "cabg", "fa persistente", "cardiopatia ischemica"]
    if any(term in normalized for term in explicit_history_terms):
        return not any(term in normalized for term in ["motivo del ricovero", "ingresso in sala", "procedura urgente"])
    if "icd" in normalized:
        return any(term in normalized for term in ["portatore", "impianto", "impiantato", "pregresso", "anamnesi", "storia"])
    if "ptca" in normalized:
        return any(term in normalized for term in ["pregressa", "pregresso", "storia", "anamnesi", "precedente"])
    return False


def _contains_any(text: str, terms: list[str]) -> bool:
    normalized = text.casefold()
    return any(term.casefold() in normalized for term in terms)


def _field_can_use_field_evidence(section_key: str, field_key: str) -> bool:
    if section_key == "performed_exams" and field_key in {"ecg", "echocardiogram"}:
        return True
    if section_key == "blood_tests":
        return True
    return False


def _field_evidence_text(
    field_evidence: dict[str, TargetEvidence] | None,
    target_id: str,
    max_chunks: int = 3,
) -> str:
    if not field_evidence:
        return MISSING_NARRATIVE
    target_evidence = field_evidence.get(target_id)
    if target_evidence is None or not target_evidence.evidence:
        return MISSING_NARRATIVE
    texts = [
        _clean_evidence_text(chunk.text)
        for chunk in target_evidence.evidence[:max_chunks]
        if _clean_evidence_text(chunk.text)
    ]
    return _compact_text("\n\n".join(texts)) if texts else MISSING_NARRATIVE


def _clean_evidence_text(text: str) -> str:
    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^(source_file|note_datetime|entry_index|event_code|score|score_reason|text)\s*:", line, flags=re.IGNORECASE):
            continue
        lines.append(line)
    return _compact_text("\n".join(lines))


def _compact_text(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in text.splitlines())).strip()


def _is_manual_required_policy(source_policy: str) -> bool:
    return source_policy.casefold().strip() == "manual_required"


def _aggregate_source(fields: list[dict[str, Any]]) -> str:
    sources = {field.get("source") for field in fields}
    if sources == {"manual_required"}:
        return "manual_required"
    if "field_aware_rag" in sources and ("rag" in sources or "structured" in sources):
        return "mixed"
    if "field_aware_rag" in sources:
        return "field_aware_rag"
    if "rag" in sources and "structured" in sources:
        return "mixed"
    if "rag" in sources:
        return "rag"
    if "structured" in sources:
        return "structured"
    return "manual_required"


def _review_metadata(source: str, requires_completion: bool, safety_flags: list[str] | None = None) -> dict[str, Any]:
    flags = list(safety_flags or [])
    if source == "structured" and not requires_completion:
        return {"confidence": 0.9, "evidence_level": "high", "safety_flags": flags}
    if source == "mixed" and not requires_completion:
        return {"confidence": 0.75, "evidence_level": "medium", "safety_flags": flags + ["rag_patient_scoped"]}
    if source == "rag":
        return {"confidence": 0.6, "evidence_level": "medium", "safety_flags": flags + ["rag_patient_scoped"]}
    if source == "field_aware_rag":
        return {"confidence": 0.65, "evidence_level": "medium", "safety_flags": flags + ["field_aware_patient_scoped"]}
    return {"confidence": 0.2, "evidence_level": "low", "safety_flags": flags + ["requires_medical_completion"]}


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold().strip())
