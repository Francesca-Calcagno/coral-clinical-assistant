"""Extract field-aware RAG targets from structured discharge templates."""

from __future__ import annotations

from typing import Any

from .discharge_field_rag_schema import TemplateTarget
from .discharge_template_profiler import GenerationPolicy, profile_discharge_template


MANUAL_REQUIRED_POLICIES = {"manual_required"}
STRUCTURED_ONLY_FIELD_SOURCES = {"structured"}
FIELD_CAPABLE_SECTION_TYPES = {
    "field_group",
    "structured_fields",
    "structured_fields_or_rag",
}

NARRATIVE_GENERATION_MODES = {"short_narrative", "extended_narrative", "history_narrative", "diagnostic_text"}

SECTION_SUBTARGETS: dict[str, tuple[tuple[str, str], ...]] = {
    "short_narrative": (
        ("clinical_reason", "motivo clinico del ricovero"),
        ("initial_symptoms", "sintomi iniziali"),
        ("acute_picture", "quadro clinico acuto"),
        ("admission_diagnosis", "diagnosi di ingresso"),
        ("ward_or_er_access", "motivo accesso pronto soccorso o reparto"),
    ),
    "extended_narrative": (
        ("clinical_evolution", "evoluzione clinica"),
        ("hospital_course", "andamento durante la degenza"),
        ("complications", "complicanze"),
        ("respiratory_support", "supporto respiratorio o ventilatorio"),
        ("relevant_procedures", "procedure rilevanti durante il ricovero"),
        ("infections", "infezioni"),
        ("transfers", "trasferimenti"),
        ("clinical_trend", "peggioramento miglioramento stabilita clinica"),
    ),
    "history_narrative": (
        ("remote_history", "anamnesi patologica remota"),
        ("previous_admissions", "precedenti ricoveri"),
        ("comorbidities", "comorbidita"),
        ("past_diseases", "patologie pregresse"),
        ("prior_interventions", "precedenti interventi"),
    ),
    "diagnostic_text": (
        ("vital_signs", "parametri vitali"),
        ("lab_tests", "esami di laboratorio"),
        ("blood_markers", "emoglobina creatinina marker di laboratorio"),
        ("imaging_reports", "imaging referti radiologici"),
        ("ecg_echo", "ECG ecocardiogramma"),
        ("diagnostic_relevance", "dati clinici rilevanti per diagnosi"),
    ),
}

OUTCOME_SUBTARGETS: tuple[tuple[str, str], ...] = (
    ("discharge_condition", "condizioni alla dimissione"),
    ("hospital_outcome", "esito del ricovero"),
    ("transfer", "trasferimento"),
    ("death", "decesso exitus"),
    ("stabilization_or_worsening", "stabilizzazione peggioramento clinico"),
    ("explicit_prognosis", "prognosi esplicita"),
)

CLINICAL_RELEVANT_DATA_SUBTARGETS: tuple[tuple[str, str], ...] = (
    ("vital_signs", "parametri vitali"),
    ("lab_tests", "esami di laboratorio"),
    ("blood_markers", "emoglobina creatinina marker di laboratorio"),
    ("imaging_reports", "imaging referti radiologici"),
    ("ecg_echo", "ECG ecocardiogramma"),
    ("diagnostic_relevance", "dati clinici rilevanti per diagnosi"),
)


def extract_template_targets(
    template_json: dict[str, Any],
    structured_values: dict[str, Any] | None = None,
) -> list[TemplateTarget]:
    del structured_values  # query expansion consumes structured values; target shape remains template-driven.
    targets: list[TemplateTarget] = []
    generation_policies = profile_discharge_template(template_json)
    for section in template_json.get("sections", []):
        if not isinstance(section, dict):
            continue
        section_key = _text(section.get("key"))
        section_title = _text(section.get("title"))
        section_type = _text(section.get("section_type")) or "narrative"
        source_policy = _text(section.get("source_policy")) or "manual_required"
        section_policy = generation_policies.get(section_key)
        if not section_key or not section_title or _is_manual_required(source_policy):
            continue

        fields = section.get("fields") if isinstance(section.get("fields"), list) else []
        field_targets = [
            _field_target(
                section_key,
                section_title,
                section_type,
                source_policy,
                field,
                generation_policies.get(f"{section_key}.{_text(field.get('key'))}") if isinstance(field, dict) else None,
            )
            for field in fields
            if isinstance(field, dict) and _field_is_rag_candidate(field, generation_policies.get(f"{section_key}.{_text(field.get('key'))}"))
        ]
        targets.extend(target for target in field_targets if target is not None)

        if _section_is_rag_candidate(section_type, source_policy, fields, section_policy):
            targets.append(
                TemplateTarget(
                    target_id=section_key,
                    kind="section",
                    section_key=section_key,
                    section_title=section_title,
                    section_type=section_type,
                    source_policy=source_policy,
                )
            )
            targets.extend(_section_subtargets(section_key, section_title, section_type, source_policy, section_policy))

    return targets


def _field_target(
    section_key: str,
    section_title: str,
    section_type: str,
    source_policy: str,
    field: dict[str, Any],
    policy: GenerationPolicy | None = None,
) -> TemplateTarget | None:
    field_key = _text(field.get("key"))
    field_label = _text(field.get("label")) or field_key
    if not field_key:
        return None
    return TemplateTarget(
        target_id=f"{section_key}.{field_key}",
        kind="field",
        section_key=section_key,
        section_title=section_title,
        section_type=section_type,
        source_policy=source_policy,
        field_key=field_key,
        field_label=field_label,
    )


def _section_is_rag_candidate(
    section_type: str,
    source_policy: str,
    fields: list[Any],
    policy: GenerationPolicy | None = None,
) -> bool:
    if policy is not None:
        if _policy_blocks_rag(policy):
            return False
        if policy.allow_rag_generation:
            return True
    normalized_type = section_type.casefold()
    normalized_policy = source_policy.casefold()
    if fields and normalized_type in FIELD_CAPABLE_SECTION_TYPES:
        return False
    if "structured_or_manual" == normalized_policy and normalized_type in FIELD_CAPABLE_SECTION_TYPES:
        return False
    return any(term in normalized_policy for term in ["rag", "manual", "optional"]) or normalized_type in {
        "narrative",
        "mixed",
        "prescriptive",
    }


def _field_is_rag_candidate(field: dict[str, Any], policy: GenerationPolicy | None = None) -> bool:
    if policy is not None:
        if _policy_blocks_rag(policy):
            return False
        if policy.generation_mode in {"numeric_value", "boolean_clinical_field", "diagnostic_text"}:
            return True
    source = _text(field.get("source")).casefold()
    return source not in STRUCTURED_ONLY_FIELD_SOURCES


def _policy_blocks_rag(policy: GenerationPolicy | None) -> bool:
    if policy is None:
        return False
    return policy.generation_mode in {"structured_only", "manual_or_structured_only", "prescriptive_manual"} and not policy.allow_rag_generation


def _section_subtargets(
    section_key: str,
    section_title: str,
    section_type: str,
    source_policy: str,
    policy: GenerationPolicy | None,
) -> list[TemplateTarget]:
    subtasks = _subtarget_specs_for_section(section_key, section_title, policy)
    return [
        TemplateTarget(
            target_id=f"{section_key}.{subkey}",
            kind="section",
            section_key=section_key,
            section_title=section_title,
            section_type=section_type,
            source_policy=source_policy,
            field_key=subkey,
            field_label=label,
        )
        for subkey, label in subtasks
    ]


def _subtarget_specs_for_section(
    section_key: str,
    section_title: str,
    policy: GenerationPolicy | None,
) -> tuple[tuple[str, str], ...]:
    normalized = _text(" ".join([section_key, section_title])).casefold()
    if _is_outcome_like(normalized):
        return OUTCOME_SUBTARGETS
    if _is_clinical_relevant_data_like(normalized):
        return CLINICAL_RELEVANT_DATA_SUBTARGETS
    if policy and policy.generation_mode in NARRATIVE_GENERATION_MODES:
        return SECTION_SUBTARGETS.get(policy.generation_mode, ())
    return ()


def _is_outcome_like(normalized: str) -> bool:
    return any(term in normalized for term in ["prognosi", "prognosis", "outcome", "esito"])


def _is_clinical_relevant_data_like(normalized: str) -> bool:
    return any(
        term in normalized
        for term in [
            "dati clinici",
            "clinical relevant",
            "clinical_relevant",
            "laboratorio",
            "esami ematici",
            "parametri",
            "referti",
        ]
    )


def _is_manual_required(source_policy: str) -> bool:
    return source_policy.casefold() in MANUAL_REQUIRED_POLICIES


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""
