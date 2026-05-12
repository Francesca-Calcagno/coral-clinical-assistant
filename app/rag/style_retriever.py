"""Section-level style retrieval for discharge-letter drafting."""

from __future__ import annotations

import re
from typing import Any

from .template_extractor import _placeholder_for_section, _split_sections


STYLE_INDEX: list[dict[str, str]] = []


def build_style_index(documents: list[dict[str, Any]]) -> list[dict[str, str]]:
    """
    Build an in-memory section style index from loaded discharge letters.

    Indexed text is a style reference only. It must not be treated as clinical
    data for the current patient.
    """
    global STYLE_INDEX

    examples: list[dict[str, str]] = []
    for document in documents:
        department = str(document.get("department", "")).strip()
        filename = str(document.get("filename") or document.get("source") or "").strip()
        text = str(document.get("text", "")).strip()
        if not department or not text:
            continue

        for section in _split_sections(text):
            section_title = section["title"].strip()
            section_text = section["content"].strip()
            if not section_title or not section_text:
                continue
            examples.append({
                "department": department,
                "filename": filename,
                "section_title": section_title,
                "section_key": _placeholder_for_section(section_title),
                "section_text": section_text,
            })

    STYLE_INDEX = examples
    return list(STYLE_INDEX)


def retrieve_style_examples(
    department: str,
    section_key: str,
    query: str | None = None,
    top_k: int = 3,
) -> list[dict[str, str]]:
    filtered = [
        example
        for example in STYLE_INDEX
        if _same_label(example.get("department", ""), department)
        and example.get("section_key") == section_key
    ]

    if query:
        query_tokens = _tokens(query)
        scored = []
        for example in filtered:
            haystack = " ".join([
                example.get("section_title", ""),
                example.get("section_text", ""),
            ])
            score = len(query_tokens & _tokens(haystack))
            if score > 0:
                scored.append((score, example))
        scored.sort(key=lambda item: (-item[0], item[1].get("filename", ""), item[1].get("section_title", "")))
        return [example for _score, example in scored[:top_k]]

    return filtered[:top_k]


def build_style_context(examples: list[dict[str, str]]) -> str:
    if not examples:
        return ""

    section_title = examples[0].get("section_title", "sezione")
    lines = [
        f"Esempi di stile per la sezione {section_title}.",
        "Usare questi estratti solo come riferimento di stile, tono e organizzazione del testo.",
        "Non copiarli come dati clinici del paziente corrente e non trasferire informazioni di altri pazienti.",
        "La bozza deve usare solo i dati disponibili nel patient_record/MCP; se insufficienti, scrivere \"da completare a cura del medico\".",
    ]

    for index, example in enumerate(examples, start=1):
        lines.append("")
        lines.append(
            f"Esempio {index} - reparto {example.get('department', 'sconosciuto')}, "
            f"file {example.get('filename', 'sconosciuto')}:"
        )
        lines.append(example.get("section_text", "").strip())

    return "\n".join(lines).strip()


def build_section_style_prompt(
    section_key: str,
    patient_section_data: str,
    style_context: str,
) -> str:
    return "\n".join([
        f"Redigi la sezione {section_key} della lettera di dimissione.",
        "Regole obbligatorie:",
        "- Usa gli esempi solo come stile, tono e struttura.",
        "- Non copiare dati clinici di altri pazienti dagli esempi.",
        "- Usa solo i dati del patient_record/MCP forniti sotto.",
        "- Se i dati sono insufficienti, scrivi \"da completare a cura del medico\".",
        "",
        "Dati del paziente corrente:",
        patient_section_data.strip() or "da completare a cura del medico",
        "",
        "Contesto di stile:",
        style_context.strip(),
    ]).strip()


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"\w+", text.casefold())
        if len(token) > 2
    }


def _same_label(left: str, right: str) -> bool:
    return re.sub(r"\s+", " ", left.casefold()).strip() == re.sub(r"\s+", " ", right.casefold()).strip()
