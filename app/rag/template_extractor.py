"""Legacy Markdown template extraction for discharge-letter examples.

The production discharge workflow uses structured JSON templates. Keep this
module only for compatibility/debug helpers around historical Markdown
templates.
"""

from __future__ import annotations

import re
from pathlib import Path

from .template_section_mapping import infer_narrative_placeholder_from_section_title


TEMPLATE_ROOT = Path("templates/discharge_letters_legacy")

SECTION_PLACEHOLDERS = {
    "anamnesi": "admission_history",
    "dati clinici": "hospital_course",
    "dati principali": "hospital_course",
    "diagnosi": "primary_diagnosis",
    "diagnosi di dimissione": "primary_diagnosis",
    "motivo del ricovero": "reason_for_admission",
    "ragione del ricovero": "reason_for_admission",
    "sintesi del decorso": "hospital_course",
    "decorso": "hospital_course",
    "decorso clinico": "hospital_course",
    "procedure": "procedures_and_consultations",
    "consulenze": "procedures_and_consultations",
    "terapia": "discharge_therapy",
    "terapia alla dimissione": "discharge_therapy",
    "terapia consigliata": "discharge_therapy",
    "raccomandazioni": "discharge_instructions",
    "indicazioni": "discharge_instructions",
    "indicazioni alla dimissione": "discharge_instructions",
    "indici di tempi di monitoraggio": "da_completare_a_cura_del_medico",
    "consigli": "discharge_instructions",
    "eventuali segnalazioni": "discharge_instructions",
    "follow up": "follow_up",
    "follow-up": "follow_up",
    "controlli": "follow_up",
    "controlli previsti": "follow_up",
    "stato alla dimissione": "discharge_status",
    "esito": "discharge_status",
    "prognosi": "discharge_status",
}

HEADER_PLACEHOLDERS = [
    ("cognome", "{patient_surname}"),
    ("nome", "{patient_name}"),
    ("data di nascita", "{birth_date}"),
    ("nato il", "{birth_date}"),
    ("codice fiscale", "{fiscal_code}"),
    ("allergie", "{allergy}"),
    ("allergia", "{allergy}"),
    ("patient id", "{patient_id}"),
    ("event id", "{event_id}"),
    ("evento", "{event_code}"),
    ("codice evento", "{event_code}"),
    ("tipo evento", "{event_type}"),
    ("reparto", "{department}"),
    ("data ricovero", "{admission_date}"),
    ("data dimissione", "{discharge_date}"),
    ("stato adt", "{adt_status}"),
    ("drg", "{drg_code} - {drg_description}"),
]


def extract_template_from_text(text: str) -> str:
    """
    Extract a Markdown template from one representative discharge letter.

    The example letter is used only for structure and style: section headings are
    preserved, while patient-specific content is replaced by placeholders.
    """
    normalized_text = _normalize_text(text)
    if not normalized_text:
        return ""

    sections = _split_sections(normalized_text)
    if not sections:
        return _replace_inline_patient_fields(normalized_text)

    rendered_sections = []
    for section in sections:
        title = section["title"]
        content = section["content"]
        if _looks_like_patient_header(title):
            rendered_sections.append(_render_patient_header(title, content))
            continue

        placeholder = _placeholder_for_section(title)
        rendered_sections.append(f"## {title}\n\n{{{placeholder}}}")

    return "\n\n".join(rendered_sections).strip() + "\n"


def extract_template_from_example(department: str, document_text: str) -> str:
    template = extract_template_from_text(document_text)
    heading = f"# Lettera di dimissione - {department}\n\n"
    return heading + template if template else heading.rstrip() + "\n"


def save_department_template(department: str, template: str) -> Path:
    path = _template_path(department)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(template, encoding="utf-8")
    return path


def load_department_template(department: str) -> str:
    path = _template_path(department)
    return path.read_text(encoding="utf-8")


def _split_sections(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    sections: list[dict[str, str]] = []
    current_title: str | None = None
    current_content: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current_title is not None:
                current_content.append("")
            continue

        heading = _section_heading(stripped)
        if heading is not None:
            if _is_boilerplate_heading(heading):
                continue
            if current_title is not None:
                sections.append({
                    "title": current_title,
                    "content": "\n".join(current_content).strip(),
                })
            current_title = heading
            current_content = []
            continue

        if current_title is None:
            continue
        current_content.append(stripped)

    if current_title is not None:
        sections.append({
            "title": current_title,
            "content": "\n".join(current_content).strip(),
        })

    return sections


def _section_heading(line: str) -> str | None:
    markdown_heading = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
    if markdown_heading:
        return markdown_heading.group(1).strip().rstrip(":")

    normalized = _normalize_label(line)
    if len(line) <= 140 and any(_starts_with_label(normalized, title) for title in SECTION_PLACEHOLDERS):
        return line.strip().rstrip(":")

    if line.endswith(":") and len(line) <= 80:
        return line.rstrip(":").strip()

    if len(line) <= 80 and re.fullmatch(r"[A-ZÀ-Ü0-9][A-ZÀ-Ü0-9\s/\-']+", line):
        return line.strip()

    return None


def _placeholder_for_section(title: str) -> str:
    normalized = _normalize_label(title)
    inferred = infer_narrative_placeholder_from_section_title(title)
    if inferred is not None:
        return inferred
    for known_title, placeholder in SECTION_PLACEHOLDERS.items():
        if _starts_with_label(normalized, known_title):
            return placeholder
    for known_title, placeholder in SECTION_PLACEHOLDERS.items():
        if f" {known_title} " in f" {normalized} ":
            return placeholder
    return "da_completare_a_cura_del_medico"


def _is_boilerplate_heading(title: str) -> bool:
    normalized = _normalize_label(title).rstrip(":")
    boilerplate_exact = {
        "regione sicilia",
        "azienda sanitaria",
        "ospedale",
        "relazione di dimissione",
    }
    boilerplate_prefixes = (
        "u.o.",
        "direttore",
        "evento n",
        "c.f.",
        "telefono",
        "indirizzo",
        "pagina ",
        "allergie:",
    )
    return normalized in boilerplate_exact or normalized.startswith(boilerplate_prefixes)


def _render_patient_header(title: str, content: str) -> str:
    replaced = _replace_inline_patient_fields(content)
    if replaced == content:
        replaced = "{patient_name} {patient_surname}\n{birth_date}\n{event_code}"
    return f"## {title}\n\n{replaced.strip()}"


def _replace_inline_patient_fields(content: str) -> str:
    rendered_lines = []
    for line in content.splitlines():
        rendered = _redact_sensitive_values(line)
        lower = _normalize_label(rendered)
        for label, placeholder in HEADER_PLACEHOLDERS:
            if label in lower:
                rendered = _replace_value_after_separator(rendered, placeholder)
                break
        rendered_lines.append(rendered)
    return "\n".join(rendered_lines).strip()


def _replace_value_after_separator(line: str, placeholder: str) -> str:
    if ":" in line:
        label, _value = line.split(":", 1)
        return f"{label.strip()}: {placeholder}"
    return placeholder


def _redact_sensitive_values(text: str) -> str:
    text = re.sub(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b", "{fiscal_code}", text)
    text = re.sub(r"\b\d{2}/\d{2}/\d{4}\b", "{birth_date}", text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "{birth_date}", text)
    text = re.sub(r"\b[A-Z]{2,5}[_-]\d{4,}[-_]?\d*\b", "{event_code}", text)
    text = re.sub(r"\bTEST\s+TEST\b", "{patient_name} {patient_surname}", text, flags=re.IGNORECASE)
    return text


def _looks_like_patient_header(title: str) -> bool:
    normalized = _normalize_label(title)
    return "paziente" in normalized or "anagraf" in normalized


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(lines).strip()


def _normalize_label(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _starts_with_label(value: str, label: str) -> bool:
    return value == label or value.startswith(f"{label} ") or value.startswith(f"{label}:")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug or "sezione"


def _template_path(department: str) -> Path:
    return TEMPLATE_ROOT / f"{_slugify(department)}.md"
