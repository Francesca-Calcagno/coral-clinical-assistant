"""Extract field-aware RAG targets from structured discharge templates."""

from __future__ import annotations

from typing import Any

from .discharge_field_rag_schema import TemplateTarget


MANUAL_REQUIRED_POLICIES = {"manual_required"}
STRUCTURED_ONLY_FIELD_SOURCES = {"structured"}
FIELD_CAPABLE_SECTION_TYPES = {
    "field_group",
    "structured_fields",
    "structured_fields_or_rag",
}


def extract_template_targets(template_json: dict[str, Any]) -> list[TemplateTarget]:
    targets: list[TemplateTarget] = []
    for section in template_json.get("sections", []):
        if not isinstance(section, dict):
            continue
        section_key = _text(section.get("key"))
        section_title = _text(section.get("title"))
        section_type = _text(section.get("section_type")) or "narrative"
        source_policy = _text(section.get("source_policy")) or "manual_required"
        if not section_key or not section_title or _is_manual_required(source_policy):
            continue

        fields = section.get("fields") if isinstance(section.get("fields"), list) else []
        field_targets = [
            _field_target(section_key, section_title, section_type, source_policy, field)
            for field in fields
            if isinstance(field, dict) and _field_is_rag_candidate(field)
        ]
        targets.extend(target for target in field_targets if target is not None)

        if _section_is_rag_candidate(section_type, source_policy, fields):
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

    return targets


def _field_target(
    section_key: str,
    section_title: str,
    section_type: str,
    source_policy: str,
    field: dict[str, Any],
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


def _section_is_rag_candidate(section_type: str, source_policy: str, fields: list[Any]) -> bool:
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


def _field_is_rag_candidate(field: dict[str, Any]) -> bool:
    source = _text(field.get("source")).casefold()
    return source not in STRUCTURED_ONLY_FIELD_SOURCES


def _is_manual_required(source_policy: str) -> bool:
    return source_policy.casefold() in MANUAL_REQUIRED_POLICIES


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""
