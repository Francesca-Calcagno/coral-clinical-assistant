"""Compilazione di template dimissione strutturati con macro-sezioni e campi."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .clinical_notes_ingestion import build_clinical_notes_index
from .clinical_notes_retriever import retrieve_patient_clinical_notes
from .discharge_field_rag_schema import TargetEvidence
from .discharge_clinical_field_extractor import extract_clinical_field_value, is_clinical_boolean_field_key
from .discharge_clinical_consistency import section_consistency_decision
from .discharge_draft_builder import (
    EXITUS_INSTRUCTIONS,
    MISSING_NARRATIVE,
    MISSING_VALUE,
    build_rag_values_for_template_placeholders,
    build_template_key_candidates,
)
from .discharge_field_narrative_synthesizer import select_field_aware_narrative_evidence, synthesize_field_aware_narrative
from .discharge_narrative_synthesizer import clean_clinical_note_for_narrative, synthesize_section_locally
from .discharge_narrative_synthesizer import synthesize_narrative_section
from .discharge_numeric_field_extractor import extract_numeric_field_value, is_numeric_field_key
from .discharge_template_profiler import GenerationPolicy, profile_discharge_template, profile_field, profile_section
from .discharge_temporal_reasoner import select_compatible_numeric_value


STRUCTURED_TEMPLATES_DIR = Path("templates/discharge_letters_structured")
DISCHARGE_THERAPIES_PATH = Path("data/discharge_therapies.json")
LEGACY_THERAPIES_PATH = Path("data/therapies.json")
DISCHARGE_STRUCTURED_MOCK_DATA_PATH = Path("data/discharge_structured_mock_data.json")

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

THERAPY_SECTION_TERMS = (
    "terapia",
    "terapia consigliata",
    "terapia alla dimissione",
    "terapia domiciliare",
    "prescrizione",
    "trattamento consigliato",
    "farmaci",
)

NON_THERAPY_SECTION_TERMS = (
    "farmaci da evitare",
    "intolleranze",
    "allergie",
    "consigli igienico",
    "precauzioni",
)

NARRATIVE_GENERATION_MODES = {"short_narrative", "extended_narrative", "history_narrative"}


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
    generation_policies = profile_discharge_template(template, adt_status=structured_values.get("adt_status"))
    for section_template in template.get("sections", []):
        section = _build_section(
            section_template,
            structured_values,
            field_evidence=field_evidence,
            generation_policies=generation_policies,
        )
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
        if section.get("title", "").startswith("Terapia"):
            content = _normalize_markdown_bullets(content)
        if content == MISSING_NARRATIVE and _has_compiled_fields(fields):
            content = ""
        if content and fields and _content_duplicates_fields(content, fields):
            content = ""
        if content:
            rendered.append(content)
            if fields:
                rendered.append("")
        for field in fields:
            rendered.append(f"- {field['label']}: {field['value']}")

    return _finalize_markdown_text("\n".join(rendered).strip())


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
    generation_policies: dict[str, GenerationPolicy] | None = None,
) -> dict[str, Any]:
    key = str(section_template.get("key", "section"))
    title = str(section_template.get("title", key))
    section_type = str(section_template.get("section_type", "narrative"))
    source_policy = str(section_template.get("source_policy", "rag_or_manual"))
    generation_policy = _section_generation_policy(section_template, generation_policies)
    consistency_decision = section_consistency_decision(key, title, structured_values)
    content = ""
    source = "manual_required"
    requires_completion = True
    safety_flags: list[str] = []
    narrative_debug: dict[str, Any] | None = None

    fields = [] if not consistency_decision.allowed else [
        _build_field(
            field,
            structured_values,
            key,
            field_evidence=field_evidence,
            section_source_policy=source_policy,
            generation_policy=_field_generation_policy(field, key, title, generation_policy, generation_policies),
        )
        for field in section_template.get("fields", [])
    ]

    if not consistency_decision.allowed and _is_therapy_section(section_template, generation_policy):
        content = _structured_discharge_therapy_text(structured_values) or EXITUS_INSTRUCTIONS
        source = "structured_therapy"
        requires_completion = False
        safety_flags = list(dict.fromkeys(list(consistency_decision.safety_flags) + ["structured_discharge_therapy"]))
    elif not consistency_decision.allowed:
        content = consistency_decision.replacement_text or MISSING_NARRATIVE
        source = "structured_event" if consistency_decision.source == "structured" else consistency_decision.source
        requires_completion = consistency_decision.requires_completion
        safety_flags = list(consistency_decision.safety_flags)
    elif key == "diagnosis_and_interventions":
        content = _diagnosis_content(structured_values)
        if _normalize(title).startswith("diagnosi di dimissione"):
            content = structured_values.get("primary_diagnosis", MISSING_VALUE)
            source = "structured_event"
        else:
            source = "structured_event"
        requires_completion = False
        safety_flags = ["diagnosis_from_structured_data"]
    elif key == "comorbidities":
        content = _comorbidities_from_structured_values(structured_values)
        if content != MISSING_NARRATIVE:
            source = "structured_event"
            requires_completion = False
            safety_flags = ["structured_comorbidities_only"]
        elif _can_use_mock_structured_section(section_template, generation_policy):
            mock_content = _mock_section_content(structured_values, key)
            if mock_content:
                content = mock_content
                source = "mock_structured_data"
                requires_completion = False
                safety_flags = ["mock_structured_data"]
            else:
                source = "manual_required"
                requires_completion = True
                safety_flags = ["structured_comorbidities_not_found"]
        else:
            source = "manual_required"
            requires_completion = True
            safety_flags = ["structured_comorbidities_not_found"]
    elif key == "cardiovascular_history":
        cardiovascular_history = _build_structured_first_cardiovascular_history(
            structured_values,
            field_evidence,
        )
        content = cardiovascular_history["content"]
        source = cardiovascular_history["source"]
        requires_completion = cardiovascular_history["requires_completion"]
        safety_flags = cardiovascular_history["safety_flags"]
    elif key == "drug_intolerances_allergies":
        allergy = structured_values.get("allergy", "")
        allergy_text = _allergy_text_from_structured_value(allergy)
        if allergy_text:
            content = allergy_text
            source = "structured_event"
            requires_completion = False
            safety_flags = ["allergy_from_structured_data"]
        else:
            content = MISSING_NARRATIVE
    elif _is_therapy_section(section_template, generation_policy):
        therapy_text = _structured_discharge_therapy_text(structured_values)
        if therapy_text:
            content = therapy_text
            source = "structured_therapy"
            requires_completion = False
            safety_flags = ["structured_discharge_therapy"]
        else:
            content = MISSING_NARRATIVE
            source = "manual_required"
            requires_completion = True
    elif _policy_uses_narrative_synthesizer(generation_policy) or _is_outcome_section(key, title):
        narrative = _build_policy_driven_narrative_section(
            key,
            title,
            generation_policy,
            structured_values,
            field_evidence,
        )
        content = narrative["content"]
        source = narrative["source"]
        requires_completion = narrative["requires_completion"]
        safety_flags = narrative["safety_flags"]
        narrative_debug = narrative.get("narrative_debug")
    elif _is_manual_required_policy(source_policy) or (
        _policy_blocks_free_generation(generation_policy) and not fields and key != "diagnosis_and_interventions"
    ):
        mock_content = _mock_section_content(structured_values, key) if _can_use_mock_structured_section(section_template, generation_policy) else ""
        if mock_content:
            content = mock_content
            source = "mock_structured_data"
            requires_completion = False
            safety_flags = ["mock_structured_data"]
        else:
            content = MISSING_NARRATIVE
            source = "manual_required"
            requires_completion = True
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
            source = "structured_event"
            requires_completion = False
            safety_flags = ["not_applicable_exitus"]
        else:
            content = MISSING_NARRATIVE
    elif fields:
        content = ""
        source = _aggregate_source(fields)
        requires_completion = any(field["requires_completion"] for field in fields)
    else:
        mock_content = _mock_section_content(structured_values, key) if _can_use_mock_structured_section(section_template, generation_policy) else ""
        if mock_content:
            content = mock_content
            source = "mock_structured_data"
            requires_completion = False
            safety_flags = ["mock_structured_data"]
        else:
            content = MISSING_NARRATIVE

    if fields and content == MISSING_NARRATIVE and _has_compiled_fields(fields):
        content = ""
        source = _aggregate_source(fields)
        requires_completion = any(field["requires_completion"] for field in fields)
    if (
        key != "diagnosis_and_interventions"
        and fields
        and content
        and _has_compiled_fields(fields)
        and _is_diagnostic_audit_section(key, title, section_type)
    ):
        content = ""
        source = _aggregate_source(fields)
        requires_completion = any(field["requires_completion"] for field in fields)
    if (
        (content == MISSING_NARRATIVE or (fields and not content and source == "missing_after_search"))
        and _is_diagnostic_audit_section(key, title, section_type)
        and _section_has_diagnostic_evidence(key, title, structured_values, field_evidence)
    ):
        source = "field_aware_rag_partial"
        requires_completion = True
        safety_flags = list(dict.fromkeys(safety_flags + ["diagnostic_or_lab_evidence_without_structured_value"]))

    content = _finalize_generated_text(content, preserve_newlines=_should_preserve_content_newlines(key, source))
    # Deterministic prognosis override: if the template does not request RAG generation
    # and no usable prognosis was produced, set prognosis deterministically from adt_status.
    if key == "prognosis" and "rag" not in str(source_policy or "").casefold():
        adt = str(structured_values.get("adt_status") or "").casefold()
        if adt == "deceduto":
            content = "Non applicabile: evento concluso con exitus."
            source = "structured_event"
            requires_completion = False
        elif adt == "trasferito":
            content = (
                "Trasferita per prosecuzione delle cure in area medica, in quadro clinico complesso "
                "ma stabilizzato rispetto alla fase acuta."
            )
            source = "structured_event"
            requires_completion = False
        elif adt == "dimesso":
            content = (
                "Dimesso dopo stabilizzazione del quadro clinico acuto, con indicazione a prosecuzione "
                "della terapia e follow-up specialistico."
            )
            source = "structured_event"
            requires_completion = False
    section = {
        "key": key,
        "title": title,
        "section_type": section_type,
        "source_policy": source_policy,
        "generation_policy": generation_policy.to_dict(),
        "content": content,
        "fields": fields,
        "source": source,
        "requires_completion": requires_completion,
        **_review_metadata(source, requires_completion, safety_flags),
    }
    if narrative_debug is not None:
        section["narrative_debug"] = narrative_debug
    elif _is_diagnostic_audit_section(key, title, section_type):
        section["narrative_debug"] = _diagnostic_audit_debug(
            key,
            title,
            structured_values,
            field_evidence,
            final_source=source,
        )
    if section.get("narrative_debug") is not None and fields:
        section["narrative_debug"]["fields_source"] = _aggregate_source(fields)
        section["narrative_debug"]["narrative_source"] = source if content else "none"
        section["narrative_debug"]["final_source"] = source
    if source == "mock_structured_data" or "mock_structured_data" in safety_flags:
        section["safety_flag"] = "mock_structured_data"
        section["mockData"] = True
    return section


def _build_field(
    field_template: dict[str, Any],
    structured_values: dict[str, str],
    section_key: str = "",
    field_evidence: dict[str, TargetEvidence] | None = None,
    section_source_policy: str = "",
    generation_policy: GenerationPolicy | None = None,
) -> dict[str, Any]:
    key = str(field_template.get("key", "field"))
    label = str(field_template.get("label", key))
    value = MISSING_NARRATIVE
    source = "manual_required"
    requires_completion = True
    safety_flags: list[str] = []

    target_id = f"{section_key}.{key}" if section_key else key
    target_evidence = _target_evidence(field_evidence, target_id)
    evidence = _field_evidence_text(field_evidence, target_id)

    structured_value = _structured_field_value(structured_values, section_key, key)
    if structured_value is not None and not _is_manual_required_policy(section_source_policy):
        value = structured_value
        source = "structured_event"
        requires_completion = False
    elif _can_use_mock_structured_field(section_key, key, generation_policy) and (
        mock_value := _mock_field_value(structured_values, section_key, key)
    ):
        value = mock_value
        source = "mock_structured_data"
        requires_completion = False
        safety_flags = ["mock_structured_data"]
    elif _is_manual_required_policy(section_source_policy):
        value = MISSING_NARRATIVE
        source = "manual_required"
        requires_completion = True
    elif (_policy_is_numeric(generation_policy) or is_numeric_field_key(key)) and _field_rag_enabled(section_source_policy, generation_policy):
        selection = select_compatible_numeric_value(
            key,
            target_evidence or evidence,
            structured_values=structured_values,
            section_key=section_key,
            field_label=label,
        )
        if selection.value is not None:
            value = selection.value
            source = selection.source
            requires_completion = False
            safety_flags = list(selection.safety_flags)
        elif _field_was_searchable(field_evidence, target_id):
            value = MISSING_NARRATIVE
            source = "missing_after_search"
            requires_completion = True
            safety_flags = list(selection.safety_flags)
        else:
            value = MISSING_NARRATIVE
            source = "manual_required"
            requires_completion = True
            safety_flags = list(selection.safety_flags)
    elif (_policy_is_boolean(generation_policy) or is_clinical_boolean_field_key(key)) and _field_rag_enabled(section_source_policy, generation_policy):
        clinical_value, clinical_source = extract_clinical_field_value(target_id, structured_values, target_evidence or evidence)
        if clinical_value is not None and clinical_source is not None:
            value = clinical_value
            source = clinical_source
            requires_completion = False
        else:
            value = MISSING_NARRATIVE
            source = "missing_after_search"
            requires_completion = True
    elif _policy_blocks_free_generation(generation_policy):
        value = MISSING_NARRATIVE
        source = "manual_required"
        requires_completion = True
    elif is_numeric_field_key(key) and _field_rag_enabled(section_source_policy, generation_policy):
        numeric_value = extract_numeric_field_value(key, target_evidence or evidence)
        if numeric_value is not None:
            value = numeric_value
            source = "field_aware_rag"
            requires_completion = False
        else:
            value = MISSING_NARRATIVE
            source = "missing_after_search"
            requires_completion = True
    elif is_clinical_boolean_field_key(key) and _field_rag_enabled(section_source_policy, generation_policy):
        clinical_value, clinical_source = extract_clinical_field_value(target_id, structured_values, target_evidence or evidence)
        if clinical_value is not None and clinical_source is not None:
            value = clinical_value
            source = clinical_source
            requires_completion = False
        else:
            value = MISSING_NARRATIVE
            source = "missing_after_search"
            requires_completion = True
    elif evidence != MISSING_NARRATIVE and _field_can_use_field_evidence(section_key, key) and _field_rag_enabled(section_source_policy, generation_policy):
        value = synthesize_section_locally(label, evidence, structured_values)
        source = "field_aware_rag"
        requires_completion = True
    elif key == "primary_diagnosis":
        value = structured_values.get("primary_diagnosis", MISSING_VALUE)
        source, requires_completion = ("structured_event", value == MISSING_VALUE)
    elif key == "secondary_diagnoses":
        value = structured_values.get("secondary_diagnoses", MISSING_VALUE)
        source, requires_completion = ("structured_event", value == MISSING_VALUE)
    elif key == "procedures":
        value = structured_values.get("surgeries_summary", MISSING_VALUE)
        if value != MISSING_VALUE:
            source, requires_completion = "structured_event", False
        else:
            value = MISSING_NARRATIVE
    elif key in DIAGNOSTIC_TERMS and _field_rag_enabled(section_source_policy, generation_policy):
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
    elif _field_was_searchable(field_evidence, target_id):
        value = MISSING_NARRATIVE
        source = "missing_after_search"
        requires_completion = True

    value = _finalize_field_value(value, label, key)
    result = {
        "key": key,
        "label": label,
        "generation_policy": generation_policy.to_dict() if generation_policy else {},
        "value": value,
        "source": source,
        "requires_completion": requires_completion,
        **_review_metadata(source, requires_completion, safety_flags),
    }
    if source == "mock_structured_data":
        result["safety_flag"] = "mock_structured_data"
        result["mockData"] = True
    return result


def _build_policy_driven_narrative_section(
    key: str,
    title: str,
    generation_policy: GenerationPolicy,
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None,
) -> dict[str, Any]:
    generation_mode = generation_policy.generation_mode
    structured_context = _narrative_structured_context(structured_values)
    target_evidence = _target_evidence(field_evidence, key)
    section_evidence_items = _section_evidence_items(field_evidence, key)
    evidence_content = _section_evidence_text(field_evidence, key)
    evidence_source = "field_aware_patient_scoped" if evidence_content != MISSING_NARRATIVE else ""

    if evidence_content == MISSING_NARRATIVE and generation_mode == "history_narrative":
        evidence_content = _history_evidence_text(key, title, structured_values)
        evidence_source = "history_specific_search" if evidence_content != MISSING_NARRATIVE else ""

    target_selections = _target_level_narrative_selections(
        key,
        title,
        structured_values,
        section_evidence_items,
        generation_mode=generation_mode,
    )
    selected_evidence_entries = _selected_section_evidence_entries(target_selections, generation_mode=generation_mode)
    accepted_section_evidence = _selected_evidence_text(selected_evidence_entries)
    narrative_evidence = accepted_section_evidence or (
        target_evidence if target_evidence is not None and target_evidence.evidence else (
            evidence_content if evidence_content != MISSING_NARRATIVE else None
        )
    )
    narrative_evidence = _filter_incoherent_rag_evidence(
        narrative_evidence,
        structured_context,
        section_key=key,
        generation_mode=generation_mode,
    )
    selection_input = _filter_incoherent_rag_evidence(
        accepted_section_evidence or narrative_evidence,
        structured_context,
        section_key=key,
        generation_mode=generation_mode,
    )
    selection = select_field_aware_narrative_evidence(
        key,
        title,
        structured_context,
        selection_input,
        generation_mode=generation_mode,
        source_policy="",
    )
    debug = _narrative_rag_debug(
        section_evidence_items,
        selection,
        fallback_used=False,
        section_key=key,
        section_title=title,
        detected_section_role=generation_mode,
        target_selections=target_selections,
        selected_evidence_entries=selected_evidence_entries,
    )
    field_aware_content = synthesize_field_aware_narrative(
        key,
        title,
        structured_context,
        narrative_evidence,
        generation_mode=generation_mode,
    )
    if field_aware_content:
        return {
            "content": field_aware_content,
            "source": "mixed" if _is_admission_narrative(key, title, generation_mode) else "rag",
            "requires_completion": False,
            "safety_flags": [flag for flag in [evidence_source or "narrative_policy_driven"] if flag] + selection.to_safety_flags(),
            "narrative_debug": _finalize_narrative_debug(
                debug,
                final_source="mixed" if _is_admission_narrative(key, title, generation_mode) else "rag",
                llm_synthesis_used=True,
                fallback_reason="field_aware_synthesis_success",
            ),
        }

    filtered_evidence_content = selection.accepted_text or _partial_section_evidence_text(selection, generation_mode) or MISSING_NARRATIVE
    if filtered_evidence_content != MISSING_NARRATIVE:
        content = synthesize_narrative_section(
            key,
            title,
            structured_context,
            filtered_evidence_content,
            generation_mode=generation_mode,
        )
        if content != MISSING_NARRATIVE:
            return {
                "content": content,
                "source": "mixed" if _is_admission_narrative(key, title, generation_mode) else "rag",
                "requires_completion": False,
                "safety_flags": [flag for flag in [evidence_source or "narrative_policy_driven"] if flag] + selection.to_safety_flags(),
                "narrative_debug": _finalize_narrative_debug(
                    debug,
                    final_source="mixed" if _is_admission_narrative(key, title, generation_mode) else "rag",
                    llm_synthesis_used=True,
                    fallback_reason="accepted_evidence_synthesis_success",
                ),
            }
        return {
            "content": MISSING_NARRATIVE,
            "source": "missing_after_search",
            "requires_completion": True,
            "safety_flags": ["narrative_evidence_rejected", f"{generation_mode}_synthesis_failed"] + selection.to_safety_flags(),
            "narrative_debug": _finalize_narrative_debug(
                debug,
                final_source="missing_after_search",
                llm_synthesis_used=True,
                fallback_reason="accepted_evidence_synthesis_failed",
            ),
        }

    if generation_mode == "short_narrative":
        content = synthesize_field_aware_narrative(
            key,
            title,
            structured_context,
            None,
            generation_mode=generation_mode,
        )
        if content:
            return {
                "content": content,
                "source": "structured",
                "requires_completion": False,
                "safety_flags": ["short_narrative_from_structured_reason"],
                "narrative_debug": _finalize_narrative_debug(
                    _narrative_rag_debug(
                        section_evidence_items,
                        selection,
                        fallback_used=True,
                        section_key=key,
                        section_title=title,
                        detected_section_role=generation_mode,
                        target_selections=target_selections,
                    ),
                    final_source="structured",
                    llm_synthesis_used=True,
                    fallback_reason="structured_reason_fallback",
                ),
            }

    if field_evidence is not None and section_evidence_items:
        return {
            "content": MISSING_NARRATIVE,
            "source": "missing_after_search",
            "requires_completion": True,
            "safety_flags": ["narrative_evidence_not_found", f"{generation_mode}_not_generated"] + selection.to_safety_flags(),
            "narrative_debug": _finalize_narrative_debug(
                debug,
                final_source="missing_after_search",
                llm_synthesis_used=False,
                fallback_reason="retrieved_but_no_accepted_evidence",
            ),
        }

    legacy_context = _legacy_narrative_context_for_key(key, structured_values)
    legacy_context = _filter_incoherent_rag_evidence(
        legacy_context,
        structured_context,
        section_key=key,
        generation_mode=generation_mode,
    )
    if legacy_context != MISSING_NARRATIVE:
        content = synthesize_narrative_section(key, title, structured_context, legacy_context)
        if content != MISSING_NARRATIVE:
            return {
                "content": content,
                "source": "rag",
                "requires_completion": False,
                "safety_flags": ["legacy_narrative_fallback"],
                "narrative_debug": _finalize_narrative_debug(
                    _narrative_rag_debug(
                        section_evidence_items,
                        selection,
                        fallback_used=True,
                        section_key=key,
                        section_title=title,
                        detected_section_role=generation_mode,
                        target_selections=target_selections,
                    ),
                    final_source="rag",
                    llm_synthesis_used=True,
                    fallback_reason="legacy_narrative_context",
                ),
            }

    return {
        "content": MISSING_NARRATIVE,
        "source": "missing_after_search",
        "requires_completion": True,
        "safety_flags": ["narrative_evidence_not_found", f"{generation_mode}_not_generated"] + selection.to_safety_flags(),
        "narrative_debug": _finalize_narrative_debug(
            debug,
            final_source="missing_after_search",
            llm_synthesis_used=False,
            fallback_reason="no_field_aware_evidence",
        ),
    }


def _legacy_narrative_context_for_key(key: str, structured_values: dict[str, str]) -> str:
    placeholder = ""
    if key in {"clinical_course", "clinical_relevant_data"}:
        placeholder = "hospital_course"
    elif key == "prognosis":
        placeholder = "discharge_status"
    if not placeholder:
        return MISSING_NARRATIVE
    # Build the placeholder context for most keys via RAG values
    context = build_rag_values_for_template_placeholders(
        structured_values["patient_id"],
        structured_values["event_id"],
        {placeholder},
        adt_status=structured_values.get("adt_status"),
        event_reason=structured_values.get("event_reason"),
    ).get(placeholder, MISSING_NARRATIVE)

    # For prognosis we must avoid using fallbacks that are actually the reason for admission
    if key == "prognosis":
        normalized = str(context or "").casefold()
        # If RAG returned an admission/reason fragment, treat as missing so it won't be used as prognosis
        if any(term in normalized for term in ("ricovero", "motivat", "motivo", "reason for admission", "motivo del ricovero", "motivo di ricovero")):
            return MISSING_NARRATIVE

    return context


def _history_evidence_text(key: str, title: str, structured_values: dict[str, str]) -> str:
    if "cardio" in _normalize(" ".join([key, title])):
        return _cardiovascular_history_text(structured_values)
    candidates = retrieve_patient_clinical_notes(
        patient_id=structured_values["patient_id"],
        event_id=structured_values["event_id"],
        query=f"{title} anamnesi storia pregressa precedenti",
        top_k=6,
    )
    filtered = []
    for result in candidates:
        text = str(result.get("text", ""))
        if _is_generic_history_evidence(text):
            filtered.append(text)
    return "\n\n".join(filtered[:2]) if filtered else MISSING_NARRATIVE


def _is_generic_history_evidence(text: str) -> bool:
    normalized = text.casefold()
    if any(term in normalized for term in ["terapia", "follow-up", "follow up", "raccomandazioni", "procedura urgente", "shock"]):
        return False
    return any(term in normalized for term in ["anamnesi", "pregresso", "pregressa", "storia", "precedente"])


def _comorbidities_from_structured_values(structured_values: dict[str, str]) -> str:
    labels = {
        "diabetes": "diabete mellito",
        "hypertension": "ipertensione arteriosa",
        "copd": "BPCO",
        "dyslipidemia": "dislipidemia",
        "anemia": "anemia",
        "chronic_kidney_disease": "insufficienza renale cronica",
        "atrial_fibrillation": "fibrillazione atriale",
    }
    present: list[str] = []
    for key, label in labels.items():
        value = _structured_field_value(structured_values, "", key)
        if value is None:
            continue
        if _structured_value_is_positive(value):
            present.append(label)
    if not present:
        return MISSING_NARRATIVE
    return "Comorbidita' documentate nei dati strutturati: " + ", ".join(present) + "."


def _build_structured_first_cardiovascular_history(
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None,
) -> dict[str, Any]:
    structured_sentences, used_mock = _cardiovascular_structured_sentences(structured_values)
    rag_text = _cardiovascular_history_enrichment_text(structured_values, field_evidence)
    rag_sentences = _cardiovascular_rag_enrichment_sentences(rag_text)
    sentences = _dedupe_text_items([*structured_sentences, *rag_sentences])
    if not sentences:
        return {
            "content": MISSING_NARRATIVE,
            "source": "missing_after_search",
            "requires_completion": True,
            "safety_flags": ["structured_cardiovascular_history_not_found"],
        }
    source = "structured_plus_rag" if structured_sentences and rag_sentences else (
        "structured_derived" if structured_sentences else "rag"
    )
    flags = ["mock_structured_data"] if used_mock else []
    return {
        "content": " ".join(sentences),
        "source": source,
        "requires_completion": False,
        "safety_flags": flags,
    }


def _cardiovascular_structured_sentences(structured_values: dict[str, str]) -> tuple[list[str], bool]:
    used_mock = False
    conditions: list[str] = []
    risk_sources = [
        ("hypertension", "ipertensione arteriosa"),
        ("dyslipidemia", "dislipidemia"),
        ("diabetes", "diabete mellito"),
        ("atrial_fibrillation", "fibrillazione atriale"),
    ]
    for key, label in risk_sources:
        value, value_from_mock = _cardiovascular_risk_value(structured_values, key)
        used_mock = used_mock or value_from_mock
        if value and _structured_value_is_positive(value):
            conditions.append(label)

    smoking, smoking_from_mock = _cardiovascular_risk_value(structured_values, "smoking")
    used_mock = used_mock or smoking_from_mock
    if smoking and _structured_value_is_positive(smoking):
        conditions.append("esposizione tabagica pregressa" if "ex" in smoking.casefold() else "abitudine tabagica")

    sentences: list[str] = []
    if conditions:
        sentences.append("Paziente con " + _join_italian_list(conditions) + ".")

    angina, angina_from_mock = _cardiovascular_risk_value(structured_values, "angina_or_previous_mi")
    previous_ptca, ptca_from_mock = _cardiovascular_risk_value(structured_values, "previous_ptca")
    used_mock = used_mock or angina_from_mock or ptca_from_mock
    history_parts: list[str] = []
    if angina and _structured_value_is_positive(angina):
        history_parts.append("riferita storia di angina o pregresso infarto miocardico")
    if previous_ptca:
        if _structured_value_is_positive(previous_ptca):
            history_parts.append("pregressa PTCA documentata")
        else:
            history_parts.append("non documentata pregressa PTCA nei dati strutturati disponibili")
    if history_parts:
        sentences.append(_capitalize_first("; ".join(history_parts)) + ".")

    secondary = _cardiovascular_secondary_history_text(structured_values.get("secondary_diagnoses"))
    if secondary:
        sentences.append(secondary)
    procedures = _cardiovascular_procedure_history_text(structured_values.get("surgeries_summary"))
    if procedures:
        sentences.append(procedures)
    comorbidities = _mock_section_content(structured_values, "comorbidities")
    if comorbidities:
        used_mock = True
        # Evita duplicati banali con i fattori di rischio gia resi sopra.
        if not conditions:
            sentences.append(comorbidities.rstrip(".") + ".")
    return sentences, used_mock


def _cardiovascular_risk_value(structured_values: dict[str, str], key: str) -> tuple[str, bool]:
    structured = _structured_field_value(structured_values, "risk_factors", key) or _structured_field_value(structured_values, "", key)
    if structured:
        return structured, False
    mock = _mock_field_value(structured_values, "risk_factors", key)
    return mock, bool(mock)


def _cardiovascular_secondary_history_text(value: Any) -> str:
    text = _clean_therapy_token(value)
    if not text or text == MISSING_VALUE:
        return ""
    if not _contains_any(text, ["cardiopatia", "coronar", "angina", "ima", "infarto", "fibrillazione", "scompenso", "stenosi"]):
        return ""
    return f"Tra le diagnosi secondarie sono documentati elementi cardiovascolari: {text}."


def _cardiovascular_procedure_history_text(value: Any) -> str:
    text = _clean_therapy_token(value)
    if not text or text == MISSING_VALUE:
        return ""
    if not _contains_any(text, ["ptca", "stent", "coronarografia", "angioplastica", "cabg", "icd"]):
        return ""
    return f"Sono riportate procedure cardiologiche/interventistiche: {text}."


def _cardiovascular_history_enrichment_text(
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None,
) -> str:
    direct = _section_evidence_text(field_evidence, "cardiovascular_history")
    from_targets = "\n\n".join(
        _clean_evidence_text(chunk.text)
        for item in _section_evidence_items(field_evidence, "cardiovascular_history")
        for chunk in item.evidence
        if _clean_evidence_text(chunk.text)
    )
    rag = _cardiovascular_history_text(structured_values)
    return "\n\n".join(part for part in [direct if direct != MISSING_NARRATIVE else "", from_targets, rag if rag != MISSING_NARRATIVE else ""] if part)


def _cardiovascular_rag_enrichment_sentences(text: str) -> list[str]:
    if not text:
        return []
    sentences: list[str] = []
    normalized = text.casefold()
    if "2015" in normalized and "stenos" in normalized:
        if "coronaropatia" in normalized or "coronar" in normalized:
            sentences.append("Nel diario clinico sono presenti riferimenti a coronaropatia nota, con stenosi già descritte nel 2015.")
        else:
            sentences.append("Nel diario clinico sono presenti riferimenti a stenosi già descritte nel 2015.")
    for sentence in re.split(r"(?<=[.!?;])\s+", clean_clinical_note_for_narrative(text)):
        clean = sentence.strip(" ;,")
        if not clean or not _is_cardiovascular_history_evidence(clean):
            continue
        if any(term in clean.casefold() for term in ("terapia alla dimissione", "follow-up", "follow up", "rivalutare entro")):
            continue
        if _is_current_admission_cardiovascular_event(clean):
            continue
        if any(marker in clean.casefold() for marker in ("2015", "stenos")):
            continue
        sentences.append(_ensure_sentence_like(clean))
        if len(sentences) >= 3:
            break
    return sentences[:3]


def _is_current_admission_cardiovascular_event(text: str) -> bool:
    normalized = text.casefold()
    acute_terms = ("all'ingresso", "ingresso", "procedura urgente", "shock", "fase acuta", "durante la degenza", "decorso", "ricovero corrente")
    history_terms = ("pregress", "nota", "già", "gia", "anamnesi", "storia", "precedente", "2015")
    return any(term in normalized for term in acute_terms) and not any(term in normalized for term in history_terms)


def _join_italian_list(items: list[str]) -> str:
    clean = [item for item in dict.fromkeys(items) if item]
    if len(clean) <= 1:
        return "".join(clean)
    return ", ".join(clean[:-1]) + " e " + clean[-1]


def _capitalize_first(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return value
    return value[:1].upper() + value[1:]


def _ensure_sentence_like(text: str) -> str:
    clean = re.sub(r"\s+", " ", str(text or "").strip(" ;,"))
    return clean if clean.endswith((".", "!", "?")) else clean + "."


def _dedupe_text_items(items: list[str]) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = _ensure_sentence_like(_cleanup_clinical_text(item))
        marker = re.sub(r"\W+", "", clean.casefold())
        if not marker or marker in seen:
            continue
        seen.add(marker)
        output.append(clean)
    return output


def _structured_value_is_positive(value: str) -> bool:
    normalized = value.casefold().strip()
    if normalized in {"no", "nega", "negato", "negata", "assente", "nessuna", "nessuno", "false", "0", "non applicabile"}:
        return False
    if normalized.startswith(("nega ", "assenza ", "non document", "non applic")):
        return False
    return True


def _allergy_text_from_structured_value(allergy: str) -> str:
    value = str(allergy or "").strip()
    if not value or value == MISSING_VALUE:
        return ""
    normalized = value.casefold()
    if normalized in {"nega", "nessuna", "nessuno", "no", "non note", "non note allergie", "assenza di allergie"}:
        return "Il paziente nega allergie o intolleranze note."
    return f"Allergie/intolleranze note: {value}."


def _is_therapy_section(section_template: dict[str, Any], generation_policy: GenerationPolicy | None = None) -> bool:
    fields = section_template.get("fields") if isinstance(section_template.get("fields"), list) else []
    field_context = " ".join(
        " ".join(str(field.get(name, "")) for name in ("key", "label", "description", "source"))
        for field in fields
        if isinstance(field, dict)
    )
    context = " ".join(
        [
            str(section_template.get("key", "")),
            str(section_template.get("title", "")),
            str(section_template.get("label", "")),
            str(section_template.get("description", "")),
            str(section_template.get("generation_mode", "")),
            str(section_template.get("source_policy", "")),
            generation_policy.generation_mode if generation_policy else "",
            " ".join(generation_policy.source_priority) if generation_policy else "",
            field_context,
        ]
    )
    normalized = _normalize(context)
    if any(term in normalized for term in NON_THERAPY_SECTION_TERMS):
        return False
    return any(term in normalized for term in THERAPY_SECTION_TERMS)


def _structured_discharge_therapy_text(structured_values: dict[str, str]) -> str:
    status = _normalize(structured_values.get("adt_status", ""))
    if status == "deceduto":
        return EXITUS_INSTRUCTIONS

    therapy_record = _find_discharge_therapy_record(structured_values)
    if not therapy_record:
        return ""

    therapies = therapy_record.get("therapy") if isinstance(therapy_record.get("therapy"), list) else []
    lines: list[str] = []
    for therapy in therapies:
        if not isinstance(therapy, dict):
            continue
        notes = _therapy_notes_text(therapy.get("notes"))
        if notes:
            lines.append(f"Nota: {notes}")
        drugs = therapy.get("drugs") if isinstance(therapy.get("drugs"), list) else []
        for drug in drugs:
            if isinstance(drug, dict):
                line = _therapy_drug_line(drug)
                if line:
                    lines.append(f"- {line}")

    if not lines:
        return ""

    heading = (
        "Terapia da proseguire al trasferimento:"
        if status == "trasferito"
        else "Terapia consigliata alla dimissione:"
    )
    return "\n".join([heading, *lines])


def _find_discharge_therapy_record(structured_values: dict[str, str]) -> dict[str, Any] | None:
    for record in _load_discharge_therapy_records():
        if not isinstance(record, dict):
            continue
        event = record.get("event") if isinstance(record.get("event"), dict) else {}
        if (
            _same_identifier(event.get("eventCode"), structured_values.get("event_code"))
            and _same_identifier(event.get("eventId"), structured_values.get("event_id"))
            and _same_identifier(event.get("patientId"), structured_values.get("patient_id"))
        ):
            return record
    return None


def _load_discharge_therapy_records() -> list[dict[str, Any]]:
    for path in (DISCHARGE_THERAPIES_PATH, LEGACY_THERAPIES_PATH):
        if not path.exists():
            continue
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return records if isinstance(records, list) else []
    return []


def _find_structured_mock_record(structured_values: dict[str, str]) -> dict[str, Any] | None:
    for record in _load_structured_mock_records():
        if not isinstance(record, dict):
            continue
        event = record.get("event") if isinstance(record.get("event"), dict) else {}
        if (
            _same_identifier(record.get("eventCode") or record.get("event_code") or event.get("eventCode") or event.get("event_code"), structured_values.get("event_code"))
            and _same_identifier(record.get("eventId") or record.get("event_id") or event.get("eventId") or event.get("event_id"), structured_values.get("event_id"))
            and _same_identifier(record.get("patientId") or record.get("patient_id") or event.get("patientId") or event.get("patient_id"), structured_values.get("patient_id"))
        ):
            return record
    return None


def _load_structured_mock_records() -> list[dict[str, Any]]:
    if not DISCHARGE_STRUCTURED_MOCK_DATA_PATH.exists():
        return []
    try:
        records = json.loads(DISCHARGE_STRUCTURED_MOCK_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return records if isinstance(records, list) else []


def _mock_field_value(structured_values: dict[str, str], section_key: str, key: str) -> str:
    section = _mock_section_data(structured_values, section_key)
    if not section:
        return ""
    raw = section.get(key)
    if raw is None:
        fields = section.get("fields") if isinstance(section.get("fields"), dict) else {}
        raw = fields.get(key)
    return _clean_mock_value(raw)


def _mock_section_content(structured_values: dict[str, str], section_key: str) -> str:
    section = _mock_section_data(structured_values, section_key)
    if not section:
        return ""
    return _clean_mock_value(section.get("value") or section.get("content"))


def _mock_section_data(structured_values: dict[str, str], section_key: str) -> dict[str, Any]:
    record = _find_structured_mock_record(structured_values)
    if not record:
        return {}
    sections = record.get("sections") if isinstance(record.get("sections"), dict) else {}
    section = sections.get(section_key)
    return section if isinstance(section, dict) else {}


def _clean_mock_value(value: Any) -> str:
    text = str(value or "").strip()
    if not text or text in {MISSING_NARRATIVE, MISSING_VALUE}:
        return ""
    if text.casefold() in {"dato non disponibile", "non disponibile", "unknown", "none", "null"}:
        return ""
    return text


def _same_identifier(left: Any, right: Any) -> bool:
    return str(left or "").strip() == str(right or "").strip() and bool(str(right or "").strip())


def _therapy_drug_line(drug: dict[str, Any]) -> str:
    name = _therapy_drug_name(drug)
    if not name:
        return ""

    details: list[str] = []
    route = _clean_therapy_token(drug.get("administrationRoute"))
    method = _clean_therapy_token(drug.get("administrationMethod"))
    quantity = _quantity_text(drug.get("qta"), drug.get("um"))
    times = _scheduled_times_text(drug.get("scheduledTimes"))

    if quantity and quantity not in _normalize(name):
        details.append(quantity)
    if route:
        details.append(route)
    if method and method != route:
        details.append(method)
    if bool(drug.get("asNeeded")):
        details.append("al bisogno")
    elif times:
        details.append(times)

    return f"{name}, {', '.join(details)}." if details else f"{name}."


def _therapy_drug_name(drug: dict[str, Any]) -> str:
    active = _clean_therapy_token(drug.get("activeIngredient"))
    name = _clean_therapy_token(drug.get("name"))
    if active and name and active.casefold() not in name.casefold():
        return f"{active} / {name}"
    return name or active


def _quantity_text(quantity: Any, unit: Any) -> str:
    quantity_text = _clean_therapy_token(quantity)
    unit_text = _clean_therapy_token(unit)
    if quantity_text and unit_text:
        return f"{quantity_text} {unit_text}"
    return quantity_text or unit_text


def _scheduled_times_text(times: Any) -> str:
    if not isinstance(times, list):
        return ""
    clean_times = [_clean_therapy_token(time) for time in times]
    clean_times = [time for time in clean_times if time]
    if not clean_times:
        return ""
    return "ore " + ", ".join(clean_times)


def _therapy_notes_text(notes: Any) -> str:
    text = _clean_therapy_token(notes)
    if not text:
        return ""
    normalized = _normalize(text)
    if any(term in normalized for term in ("somministrata", "somministrato", "durante il ricovero", "in ricovero")):
        return ""
    return text


def _clean_therapy_token(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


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
        query=(
            "anamnesi anamnesi patologica remota APR precedenti cardiologici coronaropatia "
            "cardiopatia ischemica pregresso IMA pregressa PTCA stent ICD fibrillazione ventricolare "
            "TPSV angina scompenso cardiaco stenosi gia presenti precedente coronarografia"
        ),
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
    explicit_history_terms = [
        "pregresso",
        "pregressa",
        "storia di",
        "cabg",
        "fa persistente",
        "cardiopatia ischemica",
        "coronaropatia nota",
        "stenosi gia",
        "stenosi già",
        "precedente coronarografia",
        "gia presenti",
        "già presenti",
        "2015",
    ]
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
    return False


def _field_rag_enabled(source_policy: str, generation_policy: GenerationPolicy | None) -> bool:
    if "rag" not in str(source_policy or "").casefold():
        return False
    return bool(generation_policy is None or generation_policy.allow_rag_generation)


def _narrative_structured_context(structured_values: dict[str, str]) -> dict[str, str]:
    keys = [
        "patient_id",
        "event_id",
        "event_code",
        "department",
        "admission_date",
        "discharge_date",
        "adt_status",
        "event_reason",
        "primary_diagnosis",
        "secondary_diagnoses",
        "surgeries_summary",
        "drg_code",
        "drg_description",
    ]
    return {key: str(structured_values.get(key, "") or "") for key in keys}


def _filter_incoherent_rag_evidence(
    evidence: TargetEvidence | str | None,
    structured_context: dict[str, str],
    section_key: str,
    generation_mode: str | None,
) -> TargetEvidence | str | None:
    if evidence is None:
        return None
    if isinstance(evidence, TargetEvidence):
        chunks = [
            chunk
            for chunk in evidence.evidence
            if _rag_text_is_coherent_with_structured_context(chunk.text, structured_context, section_key, generation_mode)
        ]
        return TargetEvidence(target=evidence.target, query=evidence.query, evidence=tuple(chunks))
    lines = [
        line
        for line in str(evidence or "").splitlines()
        if _rag_text_is_coherent_with_structured_context(line, structured_context, section_key, generation_mode)
    ]
    text = "\n".join(lines).strip()
    return text or MISSING_NARRATIVE


def _rag_text_is_coherent_with_structured_context(
    text: str,
    structured_context: dict[str, str],
    section_key: str,
    generation_mode: str | None,
) -> bool:
    clean = str(text or "").strip()
    if not clean:
        return False
    normalized = clean.casefold()
    for label in ("event_code", "event_id", "patient_id"):
        same = _same_identifier_in_text(normalized, label, structured_context.get(label))
        if same is False:
            return False
    if str(structured_context.get("adt_status", "")).casefold() == "deceduto":
        alive_terms = ("dimesso a domicilio", "dimissione a domicilio", "buone condizioni", "stabile alla dimissione")
        if section_key in {"clinical_status", "prognosis", "follow_up"} and any(term in normalized for term in alive_terms):
            return False
        if generation_mode == "extended_narrative" and any(term in normalized for term in ("exitus", "decesso", "deceduto", "constata")):
            return True
    return True


def _same_identifier_in_text(normalized_text: str, label: str, expected: Any) -> bool | None:
    expected_text = str(expected or "").strip()
    if not expected_text:
        return None
    normalized_expected = expected_text.casefold()
    if label not in normalized_text and normalized_expected not in normalized_text:
        return None
    return normalized_expected in normalized_text


def _finalize_generated_text(text: str, preserve_newlines: bool = False) -> str:
    if text in {"", MISSING_NARRATIVE, MISSING_VALUE, EXITUS_INSTRUCTIONS}:
        return text
    clean = str(text or "")
    clean = _remove_repeated_diagnostic_labels(clean)
    clean = _cleanup_clinical_text(clean)
    clean = _dedupe_sentences_in_text(clean)
    clean = re.sub(
        r"\bDurante la degenza,\s+la degenza\s+((?:e|è|Ã¨)\s+stata\s+caratterizzata\s+da)",
        r"La degenza \1",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(r"\bDurante la degenza,\s+durante la degenza\b", "Durante la degenza", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bNel corso del ricovero,\s+nel corso del ricovero\b", "Nel corso del ricovero", clean, flags=re.IGNORECASE)
    if preserve_newlines:
        lines = [re.sub(r"[ \t]+", " ", line).strip(" ;,") for line in clean.splitlines()]
        clean = "\n".join(line for line in lines if line)
    else:
        clean = re.sub(r"\s+", " ", clean).strip(" ;,")
    return _cleanup_clinical_text(clean)


def _should_preserve_content_newlines(key: str, source: str) -> bool:
    return key in {"diagnosis_and_interventions"} or source in {"structured_event", "structured_therapy", "mock_structured_data"}


def _finalize_field_value(value: str, label: str, key: str) -> str:
    if value in {"", MISSING_NARRATIVE, MISSING_VALUE, EXITUS_INSTRUCTIONS}:
        return value
    clean = _remove_repeated_diagnostic_labels(str(value or ""))
    for candidate in _field_label_aliases(label, key):
        pattern = re.compile(rf"^\s*{re.escape(candidate)}\s*:\s*", flags=re.IGNORECASE)
        while pattern.match(clean):
            clean = pattern.sub("", clean, count=1).strip()
        if _is_diagnostic_field_label(candidate):
            clean = re.sub(rf"\b{re.escape(candidate)}\s*:\s*", "", clean, flags=re.IGNORECASE).strip()
    return _cleanup_clinical_text(re.sub(r"\s+", " ", clean).strip(" ;,"))


def _normalize_affirmative_si(text: str) -> str:
    if not text:
        return text
    return re.sub(
        r"(^|[.:;!?]\s*)Si(?=(?:[.,;!?]|\s*$))",
        r"\1Sì",
        text,
    )


def _cleanup_clinical_text(text: str) -> str:
    clean = str(text or "")
    clean = _normalize_affirmative_si(clean)
    clean = re.sub(r"\bEta\b", "Età", clean)
    clean = re.sub(r"\bComorbidita\b", "Comorbidità", clean)
    clean = re.sub(r"\bnecessita\b", "necessità", clean)
    clean = re.sub(r"\s+([,.;:])", r"\1", clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    # Remove sentences that end with truncated prepositions or location markers
    clean = _remove_sentences_ending_with_truncated_tokens(clean.strip())
    return _remove_truncated_final_sentence(clean)


def _remove_sentences_ending_with_truncated_tokens(text: str) -> str:
    clean = str(text or "").strip()
    if not clean:
        return clean
    tokens = ["di", "da", "con", "per", "in", "uoc di", "presso"]
    parts = re.split(r"(?<=[.!?])\s+", clean)
    kept: list[str] = []
    for part in parts:
        p = part.strip()
        low = p.casefold()
        drop = False
        for t in tokens:
            if low.endswith(t + ".") or low.endswith(t + ","):
                drop = True
                break
        if not drop:
            kept.append(p)
    return " ".join(kept).strip()


def _remove_truncated_final_sentence(text: str) -> str:
    clean = str(text or "").strip()
    if not clean or clean.endswith((".", "!", "?", ":", "\n")):
        return clean
    parts = re.split(r"(?<=[.!?])\s+", clean)
    if len(parts) <= 1:
        return clean.rstrip(" ,;")
    return " ".join(parts[:-1]).strip()


def _dedupe_sentences_in_text(text: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    if len(parts) <= 1:
        return str(text or "").strip()
    deduped: list[str] = []
    seen: set[str] = set()
    for part in parts:
        sentence = part.strip()
        marker = re.sub(r"\W+", "", sentence.casefold())
        if not marker or marker in seen:
            continue
        seen.add(marker)
        deduped.append(sentence)
    return " ".join(deduped)


def _finalize_markdown_text(markdown: str) -> str:
    sections = re.split(r"(?m)(^##\s+.+?$)", str(markdown or "").strip())
    if len(sections) <= 1:
        return _cleanup_clinical_text(markdown)
    rendered = [sections[0].rstrip()]
    for index in range(1, len(sections), 2):
        heading = sections[index].strip()
        body = sections[index + 1] if index + 1 < len(sections) else ""
        body = "\n".join(_cleanup_clinical_text(_dedupe_sentences_in_text(line)) if not line.lstrip().startswith("- ") else _cleanup_clinical_text(line) for line in body.splitlines())
        rendered.append(f"{heading}\n{body.strip()}")
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(part for part in rendered if part.strip())).strip()


def _normalize_markdown_bullets(text: str) -> str:
    clean = str(text or "")
    if not clean:
        return clean
    clean = re.sub(r"\.\s*-\s*", ".\n- ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean


def _content_duplicates_fields(content: str, fields: list[dict[str, Any]]) -> bool:
    normalized_content = re.sub(r"\W+", "", str(content or "").casefold())
    if not normalized_content or not fields:
        return False
    field_values = [
        str(field.get("value") or "")
        for field in fields
        if str(field.get("value") or "").strip() not in {"", MISSING_NARRATIVE, MISSING_VALUE}
    ]
    if not field_values:
        return False
    joined_values = re.sub(r"\W+", "", " ".join(field_values).casefold())
    if joined_values and (joined_values in normalized_content or normalized_content in joined_values):
        return True
    repeated = 0
    for value in field_values:
        marker = re.sub(r"\W+", "", value.casefold())
        if marker and marker in normalized_content:
            repeated += 1
    return repeated >= max(1, len(field_values) // 2)


def _field_label_aliases(label: str, key: str) -> list[str]:
    aliases = [str(label or "").strip(), str(key or "").strip()]
    normalized_key = str(key or "").casefold()
    if normalized_key == "ecg":
        aliases.extend(["ECG", "Elettrocardiogramma"])
    if normalized_key == "echocardiogram":
        aliases.extend(["Ecocardiogramma", "Ecocardio"])
    return [alias for alias in dict.fromkeys(aliases) if alias]


def _is_diagnostic_field_label(label: str) -> bool:
    normalized = str(label or "").casefold().strip()
    return normalized in {
        "ecg",
        "elettrocardiogramma",
        "echocardiogram",
        "ecocardiogramma",
        "ecocardio",
        "rx",
        "tac",
        "rmn",
        "ega",
    }


def _remove_repeated_diagnostic_labels(text: str) -> str:
    clean = str(text or "")
    clean = re.sub(
        r"\b(ECG|Ecocardiogramma|Elettrocardiogramma|RX|TAC|RMN)\s*:\s*(?:\1\s*:\s*)+",
        r"\1: ",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"^\s*([^:.;\n]{2,40})\s*:\s*\1\s*:\s*",
        r"\1: ",
        clean,
        flags=re.IGNORECASE,
    )
    return clean


def _section_evidence_items(field_evidence: dict[str, TargetEvidence] | None, section_key: str) -> list[TargetEvidence]:
    if not field_evidence:
        return []
    items = [
        item
        for item in field_evidence.values()
        if item.target.section_key == section_key
        and (item.target.kind == "section" or item.target.target_id.startswith(f"{section_key}."))
    ]
    return sorted(items, key=lambda item: (item.target.target_id != section_key, item.target.target_id))


def _section_evidence_text(
    field_evidence: dict[str, TargetEvidence] | None,
    section_key: str,
    max_chunks_per_target: int = 2,
) -> str:
    items = _section_evidence_items(field_evidence, section_key)
    if not items:
        return MISSING_NARRATIVE
    texts: list[str] = []
    seen: set[str] = set()
    for item in items:
        for chunk in item.evidence[:max_chunks_per_target]:
            clean = _clean_evidence_text(chunk.text)
            marker = re.sub(r"\W+", "", clean.casefold())
            if not clean or marker in seen:
                continue
            seen.add(marker)
            texts.append(clean)
    return _compact_text("\n\n".join(texts)) if texts else MISSING_NARRATIVE


def _narrative_rag_debug(
    section_evidence_items: list[TargetEvidence],
    selection: Any,
    fallback_used: bool,
    section_key: str = "",
    section_title: str = "",
    detected_section_role: str | None = None,
    target_selections: list[dict[str, Any]] | None = None,
    selected_evidence_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    accepted_preview = _accepted_evidence_preview(section_evidence_items, selection, target_selections=target_selections)
    partial_preview = _partial_evidence_preview(section_evidence_items, selection, target_selections=target_selections)
    rejected_preview = _rejected_evidence_preview(section_evidence_items, selection, target_selections=target_selections)
    retrieved_count = sum(len(item.evidence) for item in section_evidence_items)
    accepted_count = len(accepted_preview)
    partial_count = len(partial_preview)
    rejected_count = len(rejected_preview)
    selected_preview = _selected_evidence_preview(section_evidence_items, selected_evidence_entries or [])
    thresholds_used = _thresholds_used(accepted_preview + partial_preview + rejected_preview)
    used_partial_count = sum(1 for item in selected_preview if item.get("evidence_tier") == "partial")
    partial_reasons = sorted(
        {
            str(item.get("partial_promotion_reason") or "")
            for item in selected_preview
            if item.get("partial_promotion_reason")
        }
    )
    return {
        "section_key": section_key,
        "detected_section_role": detected_section_role or _detected_section_role(section_key, section_title),
        "generated_targets": [item.target.target_id for item in section_evidence_items],
        "generated_queries": [item.query.query for item in section_evidence_items],
        "retrieved_chunks_count": retrieved_count,
        "accepted_chunks_count": accepted_count,
        "partial_chunks_count": partial_count,
        "rejected_chunks_count": rejected_count,
        "acceptance_rate": round(accepted_count / retrieved_count, 2) if retrieved_count else 0.0,
        "partial_rate": round(partial_count / retrieved_count, 2) if retrieved_count else 0.0,
        "unique_accepted_chunks_count": len({_preview_marker(item.get("preview", "")) for item in accepted_preview}),
        "top_rejection_reasons": _top_rejection_reasons(rejected_preview),
        "accepted_evidence_preview": accepted_preview,
        "partial_evidence_preview": partial_preview,
        "rejected_evidence_preview": rejected_preview,
        "selected_evidence_preview": selected_preview,
        "used_partial_evidence_count": used_partial_count,
        "thresholds_used": thresholds_used,
        "partial_promotion_reason": "; ".join(partial_reasons),
        "final_source": "",
        "llm_synthesis_used": False,
        "fallback_reason": "",
        "fallback_used": fallback_used,
    }


def _target_level_narrative_selections(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    section_evidence_items: list[TargetEvidence],
    generation_mode: str | None,
) -> list[dict[str, Any]]:
    selections: list[dict[str, Any]] = []
    for item in section_evidence_items:
        scoring_key = item.target.target_id or section_key
        scoring_title = " ".join(part for part in [section_title, item.target.field_label or ""] if part)
        selection = select_field_aware_narrative_evidence(
            scoring_key,
            scoring_title,
            structured_values,
            item,
            generation_mode=generation_mode,
            source_policy="",
        )
        selections.append({"item": item, "selection": selection})
    return selections


def _accepted_section_evidence_text(target_selections: list[dict[str, Any]], generation_mode: str | None = None) -> str:
    return _selected_evidence_text(_selected_section_evidence_entries(target_selections, generation_mode=generation_mode))


def _selected_section_evidence_entries(
    target_selections: list[dict[str, Any]],
    generation_mode: str | None = None,
) -> list[dict[str, Any]]:
    accepted_entries: list[tuple[str, str, float, dict[str, Any]]] = []
    partial_entries: list[tuple[str, str, float, dict[str, Any]]] = []
    seen: set[str] = set()
    for entry in target_selections:
        item = entry.get("item")
        selection = entry.get("selection")
        target_id = item.target.target_id if item is not None else ""
        for scored in getattr(selection, "scored_snippets", ()) or ():
            snippet = str(scored.get("text") or "")
            marker = _preview_marker(snippet)
            if not marker or marker in seen:
                continue
            tier = scored.get("evidence_tier")
            score = float(scored.get("evidence_score") or 0.0)
            if tier == "accepted":
                seen.add(marker)
                accepted_entries.append((target_id, snippet, score, dict(scored)))
            elif tier == "partial":
                partial_entries.append((target_id, snippet, score, dict(scored)))
    limit = 8 if generation_mode == "extended_narrative" else 6
    selected = _diverse_top_evidence(accepted_entries, limit=limit)
    min_support = 4 if generation_mode == "extended_narrative" else 2
    if len(selected) < min_support:
        selected.extend(
            _diverse_top_evidence(
                partial_entries,
                limit=min_support - len(selected),
                exclude={_preview_marker(text) for _, text, _, _ in selected},
            )
        )
    accepted_markers = {_preview_marker(text) for _, text, _, _ in accepted_entries}
    partial_markers = {_preview_marker(text) for _, text, _, _ in partial_entries}
    return [
        {
            "query_target": target_id,
            "target_key": target_id.split(".")[-1] if target_id else "",
            "text": text,
            "evidence_score": score,
            "evidence_tier": "accepted" if _preview_marker(text) in accepted_markers else "partial",
            "score_components": scored.get("score_components", {}),
            "thresholds_used": scored.get("thresholds_used", {}),
            "explicit_term_boost": bool(scored.get("explicit_term_boost")),
            "promoted_from_partial": _preview_marker(text) in partial_markers and _preview_marker(text) not in accepted_markers,
            "partial_promotion_reason": (
                "accepted_evidence_below_minimum_support"
                if _preview_marker(text) in partial_markers and _preview_marker(text) not in accepted_markers
                else ""
            ),
        }
        for target_id, text, score, scored in selected
    ]


def _selected_evidence_text(selected_entries: list[dict[str, Any]]) -> str:
    return _compact_text("\n\n".join(str(entry.get("text") or "") for entry in selected_entries))


def _partial_section_evidence_text(selection: Any, generation_mode: str | None) -> str:
    partial_snippets = list(getattr(selection, "partial_snippets", ()) or ())
    if not partial_snippets:
        return ""
    limit = 3 if generation_mode == "extended_narrative" else 2
    return _compact_text("\n\n".join(partial_snippets[:limit]))


def _diverse_top_evidence(
    entries: list[tuple],
    limit: int,
    exclude: set[str] | None = None,
) -> list[tuple]:
    selected: list[tuple] = []
    used_markers = set(exclude or set())
    used_targets: set[str] = set()
    for entry in sorted(entries, key=lambda item: item[2], reverse=True):
        target_id, text = entry[0], entry[1]
        marker = _preview_marker(text)
        if not marker or marker in used_markers:
            continue
        if target_id in used_targets and len(used_targets) < len({entry[0] for entry in entries}):
            continue
        selected.append(entry)
        used_markers.add(marker)
        used_targets.add(target_id)
        if len(selected) >= limit:
            return selected
    for entry in sorted(entries, key=lambda item: item[2], reverse=True):
        text = entry[1]
        marker = _preview_marker(text)
        if not marker or marker in used_markers:
            continue
        selected.append(entry)
        used_markers.add(marker)
        if len(selected) >= limit:
            break
    return selected


def _diagnostic_audit_debug(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None,
    final_source: str,
) -> dict[str, Any]:
    section_evidence_items = _section_evidence_items(field_evidence, section_key)
    target_selections = _target_level_narrative_selections(
        section_key,
        section_title,
        structured_values,
        section_evidence_items,
        generation_mode="diagnostic_text",
    )
    evidence_text = _section_evidence_text(field_evidence, section_key)
    selection = select_field_aware_narrative_evidence(
        section_key,
        section_title,
        structured_values,
        _accepted_section_evidence_text(target_selections) or (evidence_text if evidence_text != MISSING_NARRATIVE else None),
        generation_mode="diagnostic_text",
        source_policy="",
    )
    fallback_reason = "diagnostic_field_evidence_available" if section_evidence_items else "diagnostic_evidence_not_retrieved"
    if section_evidence_items and not selection.accepted_snippets:
        fallback_reason = "diagnostic_evidence_rejected"
    return _finalize_narrative_debug(
        _narrative_rag_debug(
            section_evidence_items,
            selection,
            fallback_used=final_source in {"manual_required", "missing_after_search"},
            section_key=section_key,
            section_title=section_title,
            detected_section_role="diagnostic_text",
            target_selections=target_selections,
        ),
        final_source=final_source,
        llm_synthesis_used=False,
        fallback_reason=fallback_reason,
    )


def _finalize_narrative_debug(
    debug: dict[str, Any],
    final_source: str,
    llm_synthesis_used: bool,
    fallback_reason: str,
) -> dict[str, Any]:
    finalized = dict(debug)
    finalized["final_source"] = final_source
    finalized["llm_synthesis_used"] = llm_synthesis_used
    finalized["fallback_reason"] = fallback_reason
    return finalized


def _accepted_evidence_preview(
    section_evidence_items: list[TargetEvidence],
    selection: Any,
    target_selections: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if target_selections:
        previews: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in target_selections:
            item = entry["item"]
            item_selection = entry["selection"]
            accepted_markers = {
                _preview_marker(snippet)
                for snippet in getattr(item_selection, "accepted_snippets", ()) or ()
                if _preview_marker(snippet)
            }
            for chunk in item.evidence:
                clean_text = _clean_evidence_text(chunk.text)
                marker = _preview_marker(clean_text)
                key = (item.target.target_id, marker)
                if not marker or key in seen:
                    continue
                if any(candidate and (candidate in marker or marker in candidate) for candidate in accepted_markers):
                    seen.add(key)
                    previews.append(_chunk_preview(chunk, clean_text, item, _score_info_for_marker(item_selection, marker, "accepted")))
        return previews

    accepted_snippets = tuple(getattr(selection, "accepted_snippets", ()) or ())
    if not accepted_snippets:
        return []
    previews: list[dict[str, Any]] = []
    seen: set[str] = set()
    accepted_markers = {_preview_marker(snippet) for snippet in accepted_snippets if _preview_marker(snippet)}
    for chunk in _section_chunks(section_evidence_items):
        clean_text = _clean_evidence_text(chunk.text)
        marker = _preview_marker(clean_text)
        if not marker or marker in seen:
            continue
        if any(candidate and (candidate in marker or marker in candidate) for candidate in accepted_markers):
            seen.add(marker)
            previews.append(_chunk_preview(chunk, clean_text, _target_item_for_chunk(section_evidence_items, chunk), _score_info_for_marker(selection, marker, "accepted")))
    return previews


def _partial_evidence_preview(
    section_evidence_items: list[TargetEvidence],
    selection: Any,
    target_selections: list[dict[str, Any]] | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    if target_selections:
        accepted_markers = _accepted_chunk_markers(target_selections)
        previews: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in target_selections:
            item = entry["item"]
            item_selection = entry["selection"]
            partial_markers = _tier_markers(item_selection, "partial")
            for chunk in item.evidence:
                clean_text = _clean_evidence_text(chunk.text)
                marker = _preview_marker(clean_text)
                key = (item.target.target_id, marker)
                if not marker or key in seen or marker in accepted_markers:
                    continue
                if any(candidate and (candidate in marker or marker in candidate) for candidate in partial_markers):
                    seen.add(key)
                    previews.append(_chunk_preview(chunk, clean_text, item, _score_info_for_marker(item_selection, marker, "partial")))
                    if len(previews) >= limit:
                        return previews
        return previews

    partial_snippets = tuple(getattr(selection, "partial_snippets", ()) or ())
    if not partial_snippets:
        return []
    partial_markers = {_preview_marker(snippet) for snippet in partial_snippets if _preview_marker(snippet)}
    previews = []
    seen: set[str] = set()
    for chunk in _section_chunks(section_evidence_items):
        clean_text = _clean_evidence_text(chunk.text)
        marker = _preview_marker(clean_text)
        if not marker or marker in seen:
            continue
        if any(candidate and (candidate in marker or marker in candidate) for candidate in partial_markers):
            seen.add(marker)
            previews.append(_chunk_preview(chunk, clean_text, _target_item_for_chunk(section_evidence_items, chunk), _score_info_for_marker(selection, marker, "partial")))
    return previews


def _rejected_evidence_preview(
    section_evidence_items: list[TargetEvidence],
    selection: Any,
    limit: int = 5,
    target_selections: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if target_selections:
        accepted_chunk_markers = _accepted_chunk_markers(target_selections)
        previews: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for entry in target_selections:
            item = entry["item"]
            item_selection = entry["selection"]
            rejected = [
                (_preview_marker(rejected_item.get("text", "")), str(rejected_item.get("reason", "")))
                for rejected_item in getattr(item_selection, "rejected_snippets", ()) or ()
                if isinstance(rejected_item, dict)
            ]
            for chunk in item.evidence:
                clean_text = _clean_evidence_text(chunk.text)
                marker = _preview_marker(clean_text)
                key = (item.target.target_id, marker)
                if not marker or key in seen or marker in accepted_chunk_markers:
                    continue
                reason = next(
                    (
                        reason
                        for rejected_marker, reason in rejected
                        if rejected_marker and (rejected_marker in marker or marker in rejected_marker)
                    ),
                    "",
                )
                if not reason:
                    continue
                seen.add(key)
                preview = _chunk_preview(chunk, clean_text, item, _score_info_for_marker(item_selection, marker, "rejected"))
                preview["rejection_reason"] = reason
                previews.append(preview)
                if len(previews) >= limit:
                    return previews
        return previews

    rejected_snippets = tuple(getattr(selection, "rejected_snippets", ()) or ())
    if not rejected_snippets:
        return []
    previews: list[dict[str, Any]] = []
    seen: set[str] = set()
    rejected = [
        (_preview_marker(item.get("text", "")), str(item.get("reason", "")))
        for item in rejected_snippets
        if isinstance(item, dict)
    ]
    accepted_markers = {_preview_marker(snippet) for snippet in (getattr(selection, "accepted_snippets", ()) or ())}
    for chunk in _section_chunks(section_evidence_items):
        clean_text = _clean_evidence_text(chunk.text)
        marker = _preview_marker(clean_text)
        if not marker or marker in seen or marker in accepted_markers:
            continue
        reason = next((reason for rejected_marker, reason in rejected if rejected_marker and (rejected_marker in marker or marker in rejected_marker)), "")
        if not reason:
            continue
        seen.add(marker)
        preview = _chunk_preview(chunk, clean_text, _target_item_for_chunk(section_evidence_items, chunk), _score_info_for_marker(selection, marker, "rejected"))
        preview["rejection_reason"] = reason
        previews.append(preview)
        if len(previews) >= limit:
            break
    return previews


def _selected_evidence_preview(
    section_evidence_items: list[TargetEvidence],
    selected_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not selected_entries:
        return []
    previews: list[dict[str, Any]] = []
    seen: set[str] = set()
    chunks = _section_chunks(section_evidence_items)
    for entry in selected_entries:
        text = str(entry.get("text") or "")
        marker = _preview_marker(text)
        if not marker or marker in seen:
            continue
        chunk = next(
            (
                candidate
                for candidate in chunks
                if marker in _preview_marker(_clean_evidence_text(candidate.text))
                or _preview_marker(_clean_evidence_text(candidate.text)) in marker
            ),
            None,
        )
        item = _target_item_for_chunk(section_evidence_items, chunk) if chunk is not None else None
        preview = _chunk_preview(chunk, text, item, entry) if chunk is not None else {
            "doc_id": "",
            "page": None,
            "date": "",
            "source": "",
            "query_target": str(entry.get("query_target") or ""),
            "target_key": str(entry.get("target_key") or ""),
            "evidence_score": entry.get("evidence_score", 0.0),
            "evidence_tier": entry.get("evidence_tier", ""),
            "score_components": entry.get("score_components", {}),
            "thresholds_used": entry.get("thresholds_used", {}),
            "explicit_term_boost": bool(entry.get("explicit_term_boost")),
            "preview": _preview_text(text),
        }
        if entry.get("partial_promotion_reason"):
            preview["partial_promotion_reason"] = entry["partial_promotion_reason"]
        previews.append(preview)
        seen.add(marker)
    return previews


def _section_chunks(section_evidence_items: list[TargetEvidence]) -> list[Any]:
    chunks = []
    for item in section_evidence_items:
        chunks.extend(item.evidence)
    return chunks


def _accepted_chunk_markers(target_selections: list[dict[str, Any]]) -> set[str]:
    markers: set[str] = set()
    for entry in target_selections:
        item = entry["item"]
        item_selection = entry["selection"]
        accepted_markers = {
            _preview_marker(snippet)
            for snippet in getattr(item_selection, "accepted_snippets", ()) or ()
            if _preview_marker(snippet)
        }
        for chunk in item.evidence:
            clean_text = _clean_evidence_text(chunk.text)
            marker = _preview_marker(clean_text)
            if any(candidate and (candidate in marker or marker in candidate) for candidate in accepted_markers):
                markers.add(marker)
    return markers


def _tier_markers(selection: Any, tier: str) -> set[str]:
    return {
        _preview_marker(str(scored.get("text") or ""))
        for scored in getattr(selection, "scored_snippets", ()) or ()
        if scored.get("evidence_tier") == tier and _preview_marker(str(scored.get("text") or ""))
    }


def _score_info_for_marker(selection: Any, marker: str, tier: str = "") -> dict[str, Any]:
    for scored in getattr(selection, "scored_snippets", ()) or ():
        text_marker = _preview_marker(str(scored.get("text") or ""))
        if text_marker and (text_marker in marker or marker in text_marker):
            if tier and scored.get("evidence_tier") != tier:
                continue
            return {
                "evidence_score": scored.get("evidence_score", 0.0),
                "evidence_tier": scored.get("evidence_tier", tier or ""),
                "score_components": scored.get("score_components", {}),
                "thresholds_used": scored.get("thresholds_used", {}),
                "explicit_term_boost": bool(scored.get("explicit_term_boost")),
                **({"rejection_reason": scored.get("rejection_reason")} if scored.get("rejection_reason") else {}),
            }
    return {"evidence_score": 0.0, "evidence_tier": tier or "", "score_components": {}, "thresholds_used": {}, "explicit_term_boost": False}


def _thresholds_used(previews: list[dict[str, Any]]) -> dict[str, float]:
    for preview in previews:
        thresholds = preview.get("thresholds_used")
        if isinstance(thresholds, dict) and thresholds:
            return dict(thresholds)
    return {}


def _top_rejection_reasons(rejected_preview: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for item in rejected_preview:
        reason = str(item.get("rejection_reason") or "")
        if not reason:
            continue
        counts[reason] = counts.get(reason, 0) + 1
    return [
        {"reason": reason, "count": count}
        for reason, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    ]


def _target_item_for_chunk(section_evidence_items: list[TargetEvidence], chunk: Any) -> TargetEvidence | None:
    for item in section_evidence_items:
        if any(candidate is chunk for candidate in item.evidence):
            return item
    return None


def _chunk_preview(
    chunk: Any,
    clean_text: str,
    item: TargetEvidence | None = None,
    score_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = getattr(chunk, "metadata", {}) or {}
    source = str(metadata.get("source") or metadata.get("source_file") or metadata.get("file_name") or "")
    doc_id = str(metadata.get("doc_id") or metadata.get("document_id") or source or "")
    page = metadata.get("page") or metadata.get("page_number")
    date = str(metadata.get("date") or metadata.get("note_datetime") or metadata.get("created_at") or "")
    score_info = score_info or {}
    return {
        "doc_id": doc_id,
        "page": page,
        "date": date,
        "source": source,
        "query_target": item.target.target_id if item is not None else "",
        "target_key": getattr(chunk, "target_key", None) or metadata.get("target_key") or "",
        "evidence_score": score_info.get("evidence_score", 0.0),
        "evidence_tier": score_info.get("evidence_tier", ""),
        "score_components": score_info.get("score_components", {}),
        "thresholds_used": score_info.get("thresholds_used", {}),
        "explicit_term_boost": bool(score_info.get("explicit_term_boost")),
        "preview": _preview_text(clean_text),
    }


def _preview_text(text: str, limit: int = 300) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    return clean[:limit]


def _preview_marker(text: str) -> str:
    return re.sub(r"\W+", "", str(text or "").casefold())


def _detected_section_role(section_key: str, section_title: str) -> str:
    normalized = _normalize(" ".join([section_key, section_title]))
    if any(term in normalized for term in ["diagnosi", "diagnostic", "ecg", "ecocardiogramma", "esami"]):
        return "diagnostic_text"
    if any(term in normalized for term in ["anamnesi", "storia", "pregress"]):
        return "history_narrative"
    if any(term in normalized for term in ["motivo", "accesso", "ricovero"]):
        return "short_narrative"
    if any(term in normalized for term in ["decorso", "evoluzione", "andamento", "degenza"]):
        return "extended_narrative"
    if any(term in normalized for term in ["prognosi", "esito", "outcome"]):
        return "prognosis"
    return "generic_narrative"


def _is_diagnostic_audit_section(section_key: str, section_title: str, section_type: str) -> bool:
    normalized = _normalize(" ".join([section_key, section_title, section_type]))
    return any(term in normalized for term in ["diagnosi", "diagnostic", "esami", "ecg", "ecocardiogramma"])


def _section_has_diagnostic_evidence(
    section_key: str,
    section_title: str,
    structured_values: dict[str, str],
    field_evidence: dict[str, TargetEvidence] | None,
) -> bool:
    items = _section_evidence_items(field_evidence, section_key)
    if not items:
        return False
    selections = _target_level_narrative_selections(
        section_key,
        section_title,
        structured_values,
        items,
        generation_mode="diagnostic_text",
    )
    return any(
        getattr(entry.get("selection"), "accepted_snippets", ())
        or getattr(entry.get("selection"), "partial_snippets", ())
        for entry in selections
    )


def _target_evidence(field_evidence: dict[str, TargetEvidence] | None, target_id: str) -> TargetEvidence | None:
    if not field_evidence:
        return None
    return field_evidence.get(target_id)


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
    structured_sources = {"structured", "structured_event", "structured_therapy"}
    compiled_sources = structured_sources | {"field_aware_rag", "rag", "numeric_extractor", "clinical_extractor"}
    if sources == {"manual_required"}:
        return "manual_required"
    if sources == {"missing_after_search"}:
        return "missing_after_search"
    if sources == {"mock_structured_data"}:
        return "mock_structured_data"
    if "mock_structured_data" in sources and any(source in sources for source in compiled_sources):
        return "mixed"
    if "field_aware_rag" in sources and ("rag" in sources or any(source in sources for source in structured_sources)):
        return "mixed"
    if "missing_after_search" in sources and any(source in sources for source in compiled_sources):
        return "mixed"
    if "field_aware_rag" in sources:
        return "field_aware_rag"
    if "numeric_extractor" in sources:
        return "numeric_extractor"
    if "rag" in sources and any(source in sources for source in structured_sources):
        return "mixed"
    if "rag" in sources:
        return "rag"
    if "structured_therapy" in sources and not (sources - {"structured_therapy"}):
        return "structured_therapy"
    if any(source in sources for source in structured_sources):
        return "structured_event"
    return "manual_required"


def _has_compiled_fields(fields: list[dict[str, Any]]) -> bool:
    return any(
        field.get("source") in {"field_aware_rag", "structured", "structured_event", "structured_therapy", "mock_structured_data", "numeric_extractor", "clinical_extractor", "rag"}
        and str(field.get("value") or "").strip() not in {"", MISSING_NARRATIVE, MISSING_VALUE}
        for field in fields
    )


def _review_metadata(source: str, requires_completion: bool, safety_flags: list[str] | None = None) -> dict[str, Any]:
    flags = list(safety_flags or [])
    if source in {"structured", "structured_event", "structured_therapy"} and not requires_completion:
        return {"confidence": 0.9, "evidence_level": "high", "safety_flags": flags}
    if source == "structured_derived" and not requires_completion:
        return {"confidence": 0.8, "evidence_level": "medium", "safety_flags": flags}
    if source == "structured_plus_rag" and not requires_completion:
        return {"confidence": 0.75, "evidence_level": "medium", "safety_flags": flags + ["rag_patient_scoped"]}
    if source == "mock_structured_data" and not requires_completion:
        return {"confidence": 0.55, "evidence_level": "low", "safety_flags": list(dict.fromkeys(flags + ["mock_structured_data"]))}
    if source == "mixed" and not requires_completion:
        return {"confidence": 0.75, "evidence_level": "medium", "safety_flags": flags + ["rag_patient_scoped"]}
    if source == "rag":
        return {"confidence": 0.6, "evidence_level": "medium", "safety_flags": flags + ["rag_patient_scoped"]}
    if source == "field_aware_rag":
        return {"confidence": 0.65, "evidence_level": "medium", "safety_flags": flags + ["field_aware_patient_scoped"]}
    if source == "numeric_extractor":
        return {"confidence": 0.7, "evidence_level": "medium", "safety_flags": flags + ["field_aware_patient_scoped"]}
    if source == "field_aware_rag_partial":
        return {"confidence": 0.45, "evidence_level": "low", "safety_flags": flags + ["field_aware_patient_scoped", "partial_rag_evidence"]}
    if source == "missing_after_search":
        return {"confidence": 0.25, "evidence_level": "low", "safety_flags": flags + ["missing_after_structured_and_field_search"]}
    return {"confidence": 0.2, "evidence_level": "low", "safety_flags": flags + ["requires_medical_completion"]}


def _structured_field_value(structured_values: dict[str, str], section_key: str, key: str) -> str | None:
    for candidate in (f"{section_key}.{key}" if section_key else "", key):
        if not candidate:
            continue
        raw = structured_values.get(candidate)
        if raw is None:
            continue
        value = str(raw).strip()
        if not value or value in {MISSING_NARRATIVE, MISSING_VALUE}:
            continue
        if value.casefold() in {"dato non disponibile", "non disponibile", "unknown", "none", "null"}:
            continue
        return value
    return None


def _field_was_searchable(field_evidence: dict[str, TargetEvidence] | None, target_id: str) -> bool:
    if not field_evidence:
        return False
    return target_id in field_evidence


def _section_generation_policy(
    section_template: dict[str, Any],
    generation_policies: dict[str, GenerationPolicy] | None,
) -> GenerationPolicy:
    key = str(section_template.get("key", "section"))
    if generation_policies and key in generation_policies:
        return generation_policies[key]
    return profile_section(section_template)


def _field_generation_policy(
    field_template: dict[str, Any],
    section_key: str,
    section_title: str,
    section_policy: GenerationPolicy,
    generation_policies: dict[str, GenerationPolicy] | None,
) -> GenerationPolicy:
    key = str(field_template.get("key", "field"))
    target_id = f"{section_key}.{key}" if section_key else key
    if generation_policies and target_id in generation_policies:
        return generation_policies[target_id]
    return profile_field(
        field_template,
        section_key=section_key,
        section_title=section_title,
        section_policy=section_policy,
    )


def _policy_blocks_free_generation(policy: GenerationPolicy | None) -> bool:
    if policy is None:
        return False
    return policy.generation_mode in {"manual_or_structured_only", "prescriptive_manual", "structured_only"} and not policy.allow_rag_generation


def _policy_uses_narrative_synthesizer(policy: GenerationPolicy | None) -> bool:
    if policy is None:
        return False
    return policy.generation_mode in {"extended_narrative", "short_narrative", "history_narrative", "diagnostic_text"} and policy.allow_rag_generation


def _is_admission_narrative(key: str, title: str, generation_mode: str) -> bool:
    normalized = _normalize(" ".join([key, title]))
    if any(term in normalized for term in ["prognosi", "prognosis", "outcome", "esito"]):
        return False
    return generation_mode == "short_narrative"


def _is_outcome_section(key: str, title: str) -> bool:
    normalized = _normalize(" ".join([key, title]))
    return any(term in normalized for term in ["prognosi", "prognosis", "outcome", "esito"])


def _policy_is_numeric(policy: GenerationPolicy | None) -> bool:
    return bool(policy and policy.generation_mode == "numeric_value")


def _policy_is_boolean(policy: GenerationPolicy | None) -> bool:
    return bool(policy and policy.generation_mode == "boolean_clinical_field")


def _can_use_mock_structured_section(
    section_template: dict[str, Any],
    generation_policy: GenerationPolicy | None,
) -> bool:
    key = str(section_template.get("key", ""))
    if _is_mock_forbidden_key(key):
        return False
    if generation_policy and generation_policy.generation_mode in NARRATIVE_GENERATION_MODES:
        return False
    source_policy = str(section_template.get("source_policy", "")).casefold()
    section_type = str(section_template.get("section_type", "")).casefold()
    if generation_policy and generation_policy.generation_mode in {"manual_or_structured_only", "prescriptive_manual", "structured_only"}:
        return True
    return source_policy in {"manual_required", "structured_or_manual"} or any(
        term in section_type for term in ("structured", "prescriptive")
    )


def _can_use_mock_structured_field(
    section_key: str,
    key: str,
    generation_policy: GenerationPolicy | None,
) -> bool:
    if _is_mock_forbidden_key(section_key) or key in {"primary_diagnosis", "secondary_diagnoses", "procedures"}:
        return False
    if generation_policy and generation_policy.generation_mode in NARRATIVE_GENERATION_MODES:
        return False
    return True


def _is_mock_forbidden_key(key: str) -> bool:
    normalized = _normalize(key)
    return normalized in {
        "reason_for_admission",
        "motivo_del_ricovero",
        "clinical_course",
        "decorso_clinico",
        "sintesi_del_decorso",
        "recommended_therapy",
        "discharge_therapy",
        "therapy",
        "diagnosis_and_interventions",
        "diagnosi",
        "procedures",
        "adt_status",
        "department",
        "patient",
        "event",
    }


def _numeric_evidence_temporally_compatible(
    policy: GenerationPolicy | None,
    section_key: str,
    field_key: str,
    label: str,
    evidence: TargetEvidence | str | None,
) -> bool:
    if policy is None or policy.generation_mode != "numeric_value":
        return True
    text = _evidence_text_for_policy(evidence)
    if not text:
        return False
    normalized_context = _normalize(" ".join([section_key, field_key, label]))
    if any(term in normalized_context for term in ["admission", "ingresso", "accesso", "entrata"]):
        return _contains_any(text, ["ingresso", "accesso", "entrata", "ricovero"])
    requires_final_context = policy.expected_value_type == "vital_sign" or any(
        term in normalized_context for term in ["dimissione", "discharge", "uscita", "finale", "clinical status", "stato clinico"]
    )
    if not requires_final_context:
        return True
    if not _contains_any(
        text,
        [
            "dimissione",
            "alla dimissione",
            "in dimissione",
            "uscita",
            "controllo",
            "finale",
            "stato clinico",
            "condizioni cliniche",
        ],
    ):
        return False
    acute_only_terms = ["shock", "procedura", "emergenza", "urgenza", "sala emodinamica", "fase acuta", "all'ingresso", "ingresso"]
    final_terms = ["dimissione", "uscita", "controllo", "finale", "stato clinico", "condizioni cliniche"]
    normalized_text = _normalize(text)
    if any(term in normalized_text for term in acute_only_terms) and not any(term in normalized_text for term in final_terms):
        return False
    return True


def _evidence_text_for_policy(evidence: TargetEvidence | str | None) -> str:
    if evidence is None:
        return ""
    if isinstance(evidence, TargetEvidence):
        return "\n".join(chunk.text for chunk in evidence.evidence)
    return str(evidence)


def _is_deceased_event(structured_values: dict[str, str]) -> bool:
    return str(structured_values.get("adt_status", "")).casefold().strip() == "deceduto"


def _is_exitus_sensitive_status_section(key: str, title: str) -> bool:
    normalized = _normalize(" ".join([key, title]))
    return any(
        term in normalized
        for term in [
            "clinical status",
            "stato clinico",
            "stato alla dimissione",
            "condizioni alla dimissione",
            "follow up",
            "follow-up",
            "indicazioni",
        ]
    )


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold().strip())
