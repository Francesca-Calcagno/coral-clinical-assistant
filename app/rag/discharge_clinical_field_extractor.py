"""Clinical boolean/risk-factor extraction for discharge template fields."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .discharge_draft_builder import MISSING_NARRATIVE, MISSING_VALUE
from .discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence


CLINICAL_BOOLEAN_FIELD_TERMS: dict[str, tuple[str, ...]] = {
    "diabetes": ("diabete", "diabetico", "dm2", "dm1"),
    "hypertension": ("ipertensione", "iperteso", "ipertesa", "ipertensiva"),
    "smoking": ("fumo", "tabagismo", "fumatore", "fumatrice"),
    "copd": ("bpco", "broncopneumopatia"),
    "dyslipidemia": ("dislipidemia", "ipercolesterolemia"),
    "anemia": ("anemia", "anemico", "anemica"),
    "chronic_kidney_disease": ("insufficienza renale cronica", "irc", "malattia renale cronica"),
    "atrial_fibrillation": ("fibrillazione atriale", "fa persistente", "fa parossistica", "fa permanente"),
    "previous_ptca": ("pregressa ptca", "pregresso ptca", "ptca pregressa", "angioplastica pregressa"),
    "angina_or_previous_mi": ("pregresso ima", "ima pregresso", "angina", "infarto miocardico pregresso"),
}

NEGATION_TERMS = (
    "nega",
    "negato",
    "negata",
    "non noto",
    "non nota",
    "non presenta",
    "nessun",
    "nessuna",
    "assenza",
    "assente",
    "mai",
    "ex ",
)

_NEGATION_WINDOW_WORDS = 6

# Verbi/costrutti che introducono una nuova affermazione clinica: se compaiono, insieme a
# una virgola, tra un termine di negazione e il termine clinico cercato, la negazione
# appartiene a un'altra proposizione (es. "nega allergie, presenta diabete") e va ignorata.
_CLAUSE_BREAK_TERMS = (
    "presenta",
    "riferisce",
    "mostra",
    "manifesta",
    "associat",
    "in trattamento",
    "in terapia",
)


def extract_clinical_field_value(
    field_key: str,
    structured_values: dict[str, str],
    evidence: TargetEvidence | Iterable[ClinicalEvidenceChunk] | str | None = None,
) -> tuple[str | None, str | None]:
    """Return value/source with precedence structured data, then safe field-aware evidence."""
    key = _leaf_key(field_key)
    structured = _structured_value(key, field_key, structured_values)
    if structured is not None:
        return structured, "structured"

    terms = CLINICAL_BOOLEAN_FIELD_TERMS.get(key)
    if not terms:
        return None, None

    evidence_value = _value_from_evidence(terms, _evidence_text(evidence))
    if evidence_value is None:
        return None, None
    return evidence_value, "field_aware_rag"


def is_clinical_boolean_field_key(field_key: str) -> bool:
    return _leaf_key(field_key) in CLINICAL_BOOLEAN_FIELD_TERMS


def _value_from_evidence(terms: tuple[str, ...], text: str) -> str | None:
    for line in _sentences(text):
        normalized = line.casefold()
        match = _first_term_match(normalized, terms)
        if match is None:
            continue
        if _is_non_informative(normalized):
            continue
        if _is_negated_near(normalized, match.start(), match.end()):
            return "Assente"
        return "Presente"
    return None


def _first_term_match(text: str, terms: tuple[str, ...]) -> re.Match[str] | None:
    for term in terms:
        match = _find_term_match(text, term)
        if match is not None:
            return match
    return None


def _find_term_match(text: str, term: str) -> re.Match[str] | None:
    normalized_term = re.sub(r"\s+", " ", term.casefold().strip())
    if not normalized_term:
        return None
    pattern = r"(?<!\w)" + r"\s+".join(re.escape(part) for part in normalized_term.split()) + r"(?!\w)"
    return re.search(pattern, text, flags=re.IGNORECASE)


def _is_negated(text: str) -> bool:
    return any(term in text for term in NEGATION_TERMS)


def _is_negated_near(
    text: str,
    term_start: int,
    term_end: int,
    window: int = _NEGATION_WINDOW_WORDS,
) -> bool:
    """Cerca una negazione entro `window` parole dal termine clinico invece che
    sull'intera frase, cosi' una negazione riferita a un altro argomento della
    stessa frase (es. "nega allergie note, presenta diabete") non viene applicata
    al termine corrente."""
    tokens = list(re.finditer(r"\S+", text))
    if not tokens:
        return False

    term_indices = [i for i, tok in enumerate(tokens) if tok.start() < term_end and tok.end() > term_start]
    if not term_indices:
        return _is_negated(text)

    first_idx, last_idx = term_indices[0], term_indices[-1]
    window_start = tokens[max(0, first_idx - window)].start()
    window_end = tokens[min(len(tokens) - 1, last_idx + window)].end()

    for negation_term in NEGATION_TERMS:
        for negation_match in re.finditer(re.escape(negation_term), text):
            if negation_match.start() < window_start or negation_match.end() > window_end:
                continue
            if _belongs_to_other_clause(text, negation_match, term_start, term_end):
                continue
            return True
    return False


def _belongs_to_other_clause(text: str, negation_match: re.Match[str], term_start: int, term_end: int) -> bool:
    if negation_match.start() < term_start:
        segment = text[negation_match.end() : term_start]
    else:
        segment = text[term_end : negation_match.start()]
    return "," in segment and any(trigger in segment for trigger in _CLAUSE_BREAK_TERMS)


def _is_non_informative(text: str) -> bool:
    return any(phrase in text for phrase in ("nessun riferimento", "nessun dato", "non disponibili dati"))


def _sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    return [part.strip() for part in re.split(r"(?<=[.;])\s+|\n+", clean) if part.strip()]


def _structured_value(key: str, field_key: str, structured_values: dict[str, str]) -> str | None:
    for candidate in (field_key, key):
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


def _evidence_text(evidence: TargetEvidence | Iterable[ClinicalEvidenceChunk] | str | None) -> str:
    if evidence is None:
        return ""
    if isinstance(evidence, str):
        return evidence
    if isinstance(evidence, TargetEvidence):
        return "\n".join(chunk.text for chunk in evidence.evidence)
    return "\n".join(chunk.text for chunk in evidence)


def _leaf_key(field_key: str) -> str:
    return str(field_key).split(".")[-1]
