"""Automatic generation-policy profiling for structured discharge templates."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any, Literal

from .discharge_clinical_field_extractor import CLINICAL_BOOLEAN_FIELD_TERMS
from .discharge_numeric_field_extractor import NUMERIC_FIELD_KEYS


GenerationMode = Literal[
    "extended_narrative",
    "short_narrative",
    "history_narrative",
    "diagnostic_text",
    "numeric_value",
    "boolean_clinical_field",
    "structured_only",
    "manual_or_structured_only",
    "prescriptive_manual",
]

ExpectedValueType = Literal[
    "text",
    "number",
    "boolean",
    "lab_value",
    "vital_sign",
    "diagnosis",
    "procedure",
]


@dataclass(frozen=True)
class GenerationPolicy:
    generation_mode: GenerationMode
    source_priority: tuple[str, ...]
    expected_value_type: ExpectedValueType
    min_sentences: int | None = None
    max_sentences: int | None = None
    allow_free_text: bool = False
    allow_rag_generation: bool = False
    allow_prescriptive_generation: bool = False
    fallback_source: str = "manual"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PROFILE_KEY = "generation_policy"

_EXTENDED_NARRATIVE_TERMS = (
    "decorso",
    "andamento clinico",
    "evoluzione clinica",
    "evoluzione durante la degenza",
    "decorso ospedaliero",
    "hospital course",
    "clinical course",
)
_SHORT_NARRATIVE_TERMS = (
    "motivo ricovero",
    "motivo del ricovero",
    "motivo di ricovero",
    "accesso",
    "accesso in reparto",
    "ragione del ricovero",
    "reason for admission",
)
_HISTORY_TERMS = (
    "anamnesi",
    "storia clinica",
    "storia cardiologica",
    "anamnesi cardiovascolare",
    "storia cardiovascolare",
    "pregressa",
    "pregresso",
)
_DIAGNOSTIC_TERMS = (
    "ecg",
    "elettrocardiogramma",
    "ecocardiogramma",
    "ecocardio",
    "rx",
    "tac",
    "tc",
    "rmn",
    "rm ",
    "esami strumentali",
    "esami eseguiti",
)
_PRESCRIPTIVE_TERMS = (
    "terapia",
    "raccomandazioni",
    "raccomandazione",
    "prescrizione",
    "prescrizioni",
    "indicazioni",
    "follow up",
    "follow-up",
    "controlli",
)
_PROGNOSIS_TERMS = ("prognosi", "prognosis", "outcome", "esito")
_STATUS_TERMS = (
    "clinical_status",
    "stato clinico",
    "stato alla dimissione",
    "condizioni cliniche",
    "condizioni alla dimissione",
)
_DIAGNOSIS_TERMS = ("diagnosi", "diagnosis")
_PROCEDURE_TERMS = ("procedure", "procedura", "interventi", "intervento")

_NUMERIC_LABEL_TERMS = (
    "creatinina",
    "creatinine",
    "hb",
    "emoglobina",
    "pro bnp",
    "probnp",
    "pro-bnp",
    "nt probnp",
    "nt-probnp",
    "pcr",
    "clearance",
    "pa",
    "p.a",
    "pressione arteriosa",
    "fc",
    "f.c",
    "frequenza cardiaca",
    "fe",
    "frazione di eiezione",
)


def profile_discharge_template(
    template_json: dict[str, Any],
    adt_status: str | None = None,
) -> dict[str, GenerationPolicy]:
    """Return a generation policy for each section and field in a template."""
    policies: dict[str, GenerationPolicy] = {}
    is_deceased = _is_deceased(adt_status)

    for section in template_json.get("sections", []):
        if not isinstance(section, dict):
            continue
        section_key = _text(section.get("key")) or "section"
        section_title = _text(section.get("title")) or section_key
        section_policy = profile_section(section, adt_status=adt_status)
        policies[section_key] = section_policy

        fields = section.get("fields") if isinstance(section.get("fields"), list) else []
        for field in fields:
            if not isinstance(field, dict):
                continue
            field_key = _text(field.get("key"))
            if not field_key:
                continue
            target_id = f"{section_key}.{field_key}"
            policies[target_id] = profile_field(
                field,
                section_key=section_key,
                section_title=section_title,
                section_policy=section_policy,
                adt_status=adt_status,
            )

        if is_deceased and _looks_like_exitus_sensitive_status(section_key, section_title):
            policies[section_key] = _structured_only("text")

    return policies


def profile_section(section: dict[str, Any], adt_status: str | None = None) -> GenerationPolicy:
    key = _text(section.get("key"))
    title = _text(section.get("title"))
    haystack = _normalize_text(" ".join([key, title]))

    if _is_deceased(adt_status) and _looks_like_exitus_sensitive_status(key, title):
        return _structured_only("text")
    if _contains_any(haystack, _PROGNOSIS_TERMS):
        return GenerationPolicy(
            generation_mode="diagnostic_text",
            source_priority=("field_aware_rag", "manual"),
            expected_value_type="text",
            min_sentences=1,
            max_sentences=2,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _PRESCRIPTIVE_TERMS):
        return _manual_or_structured(prescriptive=True)
    if _contains_any(haystack, _EXTENDED_NARRATIVE_TERMS):
        return GenerationPolicy(
            generation_mode="extended_narrative",
            source_priority=("structured", "field_aware_rag", "narrative_synthesizer", "manual"),
            expected_value_type="text",
            min_sentences=4,
            max_sentences=8,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _SHORT_NARRATIVE_TERMS):
        return GenerationPolicy(
            generation_mode="short_narrative",
            source_priority=("structured", "field_aware_rag", "narrative_synthesizer", "manual"),
            expected_value_type="text",
            min_sentences=1,
            max_sentences=3,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _HISTORY_TERMS):
        return GenerationPolicy(
            generation_mode="history_narrative",
            source_priority=("structured", "field_aware_rag", "narrative_synthesizer", "manual"),
            expected_value_type="text",
            min_sentences=2,
            max_sentences=5,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _DIAGNOSTIC_TERMS):
        return GenerationPolicy(
            generation_mode="diagnostic_text",
            source_priority=("structured", "field_aware_rag", "manual"),
            expected_value_type="text",
            min_sentences=1,
            max_sentences=3,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _DIAGNOSIS_TERMS):
        return _structured_only("diagnosis")
    if _contains_any(haystack, _PROCEDURE_TERMS):
        return _structured_only("procedure")
    return _fallback_from_static_template(section)


def profile_field(
    field: dict[str, Any],
    section_key: str = "",
    section_title: str = "",
    section_policy: GenerationPolicy | None = None,
    adt_status: str | None = None,
) -> GenerationPolicy:
    key = _text(field.get("key"))
    label = _text(field.get("label"))
    source = _text(field.get("source"))
    haystack = _normalize_text(" ".join([section_key, section_title, key, label]))

    if _is_deceased(adt_status) and _looks_like_discharge_numeric(haystack):
        return _manual_or_structured(expected_value_type=_numeric_expected_value_type(haystack))
    if key in NUMERIC_FIELD_KEYS or _contains_numeric_term(haystack):
        return GenerationPolicy(
            generation_mode="numeric_value",
            source_priority=("structured", "numeric_extractor", "manual"),
            expected_value_type=_numeric_expected_value_type(haystack),
            allow_free_text=False,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if key in CLINICAL_BOOLEAN_FIELD_TERMS or _contains_boolean_term(haystack):
        return GenerationPolicy(
            generation_mode="boolean_clinical_field",
            source_priority=("structured", "field_aware_rag", "manual"),
            expected_value_type="boolean",
            allow_free_text=False,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if _contains_any(haystack, _PROCEDURE_TERMS) and "rag" in source.casefold():
        return GenerationPolicy(
            generation_mode="diagnostic_text",
            source_priority=("structured", "field_aware_rag", "manual"),
            expected_value_type="procedure",
            min_sentences=1,
            max_sentences=3,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    if source.casefold() == "structured":
        if _contains_any(haystack, _DIAGNOSIS_TERMS):
            return _structured_only("diagnosis")
        if _contains_any(haystack, _PROCEDURE_TERMS):
            return _structured_only("procedure")
        return _structured_only("text")
    if section_policy is not None and section_policy.generation_mode in {"manual_or_structured_only", "prescriptive_manual"}:
        return _manual_or_structured()
    if section_policy is not None and section_policy.generation_mode == "diagnostic_text":
        return section_policy
    return _fallback_field_policy(section_policy)


def _fallback_from_static_template(section: dict[str, Any]) -> GenerationPolicy:
    section_type = _text(section.get("section_type")).casefold()
    source_policy = _text(section.get("source_policy")).casefold()

    if source_policy == "manual_required":
        return _manual_or_structured()
    if "structured" in section_type and "rag" not in source_policy:
        return _manual_or_structured()
    if "prescriptive" in section_type:
        return _manual_or_structured(prescriptive=True)
    if "rag" in source_policy or section_type in {"narrative", "mixed", "structured_fields_or_rag"}:
        return GenerationPolicy(
            generation_mode="structured_only" if "structured" in section_type and "rag" not in source_policy else "short_narrative",
            source_priority=("structured", "field_aware_rag", "narrative_synthesizer", "manual"),
            expected_value_type="text",
            min_sentences=1,
            max_sentences=4,
            allow_free_text=True,
            allow_rag_generation=True,
            allow_prescriptive_generation=False,
            fallback_source="manual",
        )
    return _manual_or_structured()


def _fallback_field_policy(section_policy: GenerationPolicy | None) -> GenerationPolicy:
    if section_policy is None:
        return _manual_or_structured()
    if section_policy.generation_mode in {"extended_narrative", "short_narrative", "history_narrative", "diagnostic_text"}:
        return section_policy
    return _manual_or_structured()


def _manual_or_structured(
    expected_value_type: ExpectedValueType = "text",
    prescriptive: bool = False,
) -> GenerationPolicy:
    return GenerationPolicy(
        generation_mode="prescriptive_manual" if prescriptive else "manual_or_structured_only",
        source_priority=("structured", "manual"),
        expected_value_type=expected_value_type,
        allow_free_text=False,
        allow_rag_generation=False,
        allow_prescriptive_generation=False,
        fallback_source="manual",
    )


def _structured_only(expected_value_type: ExpectedValueType) -> GenerationPolicy:
    return GenerationPolicy(
        generation_mode="structured_only",
        source_priority=("structured", "manual"),
        expected_value_type=expected_value_type,
        allow_free_text=False,
        allow_rag_generation=False,
        allow_prescriptive_generation=False,
        fallback_source="structured",
    )


def _numeric_expected_value_type(haystack: str) -> ExpectedValueType:
    if _contains_any(haystack, ("creatinina", "creatinine", "hb", "emoglobina", "pro bnp", "probnp", "pro-bnp", "pcr")):
        return "lab_value"
    if _contains_any(haystack, ("pa", "p.a", "pressione arteriosa", "fc", "f.c", "frequenza cardiaca")):
        return "vital_sign"
    return "number"


def _contains_numeric_term(haystack: str) -> bool:
    return _contains_any(haystack, _NUMERIC_LABEL_TERMS)


def _contains_boolean_term(haystack: str) -> bool:
    terms: list[str] = []
    for values in CLINICAL_BOOLEAN_FIELD_TERMS.values():
        terms.extend(values)
    terms.extend(("diabete", "ipertensione", "fumo", "bpco", "dislipidemia", "anemia", "fibrillazione atriale", "insufficienza renale"))
    return _contains_any(haystack, tuple(terms))


def _looks_like_exitus_sensitive_status(key: str, title: str) -> bool:
    haystack = _normalize_text(" ".join([key, title]))
    return _contains_any(haystack, _STATUS_TERMS + ("follow up", "follow-up", "indicazioni"))


def _looks_like_discharge_numeric(haystack: str) -> bool:
    return _contains_numeric_term(haystack) and _contains_any(haystack, ("dimissione", "discharge", "uscita", "finale"))


def _is_deceased(adt_status: str | None) -> bool:
    return _normalize_text(adt_status or "") == "deceduto"


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    normalized = _normalize_text(text)
    return any(_term_matches(normalized, _normalize_text(term)) for term in terms)


def _term_matches(normalized_text: str, normalized_term: str) -> bool:
    if not normalized_term:
        return False
    if len(normalized_term) <= 3 and normalized_term.isalnum():
        return re.search(rf"(?<!\w){re.escape(normalized_term)}(?!\w)", normalized_text) is not None
    return normalized_term in normalized_text


def _normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    ascii_text = ascii_text.replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", ascii_text.casefold()).strip()


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""
