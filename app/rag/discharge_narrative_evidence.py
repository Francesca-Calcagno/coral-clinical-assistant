"""Section-aware evidence selection for discharge narrative synthesis."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


NARRATIVE_GENERATION_MODES = {
    "short_narrative",
    "extended_narrative",
    "history_narrative",
    "diagnostic_text",
}

PRESCRIPTIVE_TERMS = (
    "terapia alla dimissione",
    "follow-up",
    "follow up",
    "raccomanda",
    "raccomandazioni",
    "indicazioni",
    "controllo ambulatoriale",
    "prescrizione",
)
DIAGNOSTIC_EVIDENCE_TERMS = (
    "ecg",
    "elettrocardiogramma",
    "ecocardiogram",
    "ecocardiogramma",
    "ecoscopia",
    "fe",
    "paps",
    "ega",
    "esame",
    "esami",
    "ematici",
    "ematochim",
    "emocromo",
    "hb",
    "emoglobina",
    "creatinina",
    "pcr",
    "nt-probnp",
    "nt probnp",
    "probnp",
    "pro-bnp",
    "pro bnp",
    "bnp",
    "elettroliti",
    "sodio",
    "potassio",
    "referto",
    "imaging",
    "rx",
    "tac",
    "ecografia",
    "rmn",
)
METADATA_PATTERN = re.compile(
    r"^\s*(source_file|note_datetime|entry_index|event_code|score|score_reason|text)\s*:",
    flags=re.IGNORECASE,
)
SUSPENDED_ENDINGS = {
    "a",
    "al",
    "allo",
    "alla",
    "con",
    "da",
    "di",
    "in",
    "nel",
    "nella",
    "per",
    "tra",
}


@dataclass(frozen=True)
class NarrativeEvidenceSelection:
    accepted_text: str
    accepted_snippets: tuple[str, ...] = field(default_factory=tuple)
    partial_snippets: tuple[str, ...] = field(default_factory=tuple)
    rejection_flags: tuple[str, ...] = field(default_factory=tuple)
    rejected_count: int = 0
    rejected_snippets: tuple[dict[str, str], ...] = field(default_factory=tuple)
    scored_snippets: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_safety_flags(self) -> list[str]:
        flags = list(dict.fromkeys(self.rejection_flags))
        if not self.accepted_snippets and self.rejected_count:
            flags.append("narrative_evidence_not_specific_enough")
        return flags


def select_narrative_evidence(
    section_key: str,
    section_title: str,
    generation_mode: str | None,
    source_policy: str,
    evidence_text: str,
) -> NarrativeEvidenceSelection:
    """Filter patient/event scoped evidence according to the narrative section profile."""
    profile = _profile_for(section_key, section_title, generation_mode)
    accepted: list[str] = []
    partial: list[str] = []
    rejection_flags: list[str] = []
    rejected_snippets: list[dict[str, str]] = []
    scored_snippets: list[dict[str, Any]] = []
    rejected_count = 0

    for snippet in _candidate_snippets(evidence_text):
        clean = _clean_snippet(snippet)
        score_info = score_evidence_snippet(clean, profile, section_key, section_title, source_policy)
        scored_snippets.append({"text": clean, **score_info})
        tier = str(score_info["evidence_tier"])
        if tier == "accepted":
            accepted.append(clean)
        elif tier == "partial":
            partial.append(clean)
        else:
            reason = str(score_info.get("rejection_reason") or "snippet_rejected_low_score")
            rejection_flags.append(reason)
            rejected_snippets.append({"text": clean, "reason": reason})
            rejected_count += 1

    accepted = _dedupe(accepted)
    partial = _dedupe(partial)
    return NarrativeEvidenceSelection(
        accepted_text=" ".join(accepted),
        accepted_snippets=tuple(accepted),
        partial_snippets=tuple(snippet for snippet in partial if snippet not in accepted),
        rejection_flags=tuple(dict.fromkeys(rejection_flags)),
        rejected_count=rejected_count,
        rejected_snippets=tuple(rejected_snippets),
        scored_snippets=tuple(scored_snippets),
    )


def score_evidence_snippet(
    snippet: str,
    profile: str,
    section_key: str = "",
    section_title: str = "",
    source_policy: str = "",
) -> dict[str, Any]:
    normalized = _normalize(snippet)
    context = _normalize(" ".join([section_key, section_title]))
    explicit_term_boost = _explicit_term_boost(normalized, profile)
    components = {
        "section_relevance": _section_relevance_score(normalized, profile),
        "target_match": _target_match_score(normalized, section_key, section_title),
        "specificity": _clinical_specificity_score(normalized),
        "completeness": _completeness_score(snippet),
        "temporal": _temporal_score(normalized, profile, section_key, section_title),
        "penalty": _safety_penalty(normalized, snippet, profile, source_policy),
    }
    weighted = (
        0.30 * components["section_relevance"]
        + 0.18 * components["target_match"]
        + 0.22 * components["specificity"]
        + 0.18 * components["completeness"]
        + 0.12 * components["temporal"]
        + explicit_term_boost
        - components["penalty"]
    )
    score = round(max(0.0, min(1.0, weighted)), 2)
    accepted_threshold, partial_threshold = _tier_thresholds(profile)
    if profile == "diagnostic_text" and _looks_like_numeric_context(context) and not re.search(r"\d", normalized):
        score = min(score, round(accepted_threshold - 0.01, 2))
    hard_rejection = _hard_rejection_reason(snippet)
    if hard_rejection:
        tier = "rejected"
        reason = hard_rejection
    elif score >= accepted_threshold:
        tier = "accepted"
        reason = ""
    elif score >= partial_threshold:
        tier = "partial"
        reason = ""
    else:
        tier = "rejected"
        reason = _rejection_reason(snippet, profile, section_key, section_title, source_policy) or "snippet_rejected_low_score"
    return {
        "evidence_score": score,
        "evidence_tier": tier,
        "score_components": {key: round(value, 2) for key, value in components.items()},
        "thresholds_used": {
            "accepted": accepted_threshold,
            "partial": partial_threshold,
        },
        "explicit_term_boost": explicit_term_boost > 0,
        "rejection_reason": reason,
    }


def _hard_rejection_reason(snippet: str) -> str:
    if not snippet or METADATA_PATTERN.search(snippet):
        return "snippet_rejected_low_quality"
    if _is_incomplete(snippet):
        return "snippet_rejected_as_incomplete"
    return ""


def _tier_thresholds(profile: str) -> tuple[float, float]:
    if profile == "short_narrative":
        return 0.55, 0.35
    if profile == "extended_narrative":
        return 0.50, 0.30
    if profile == "history_narrative":
        return 0.58, 0.35
    if profile == "diagnostic_text":
        return 0.55, 0.35
    if profile == "prognosis":
        return 0.50, 0.30
    return 0.58, 0.35


def _profile_for(section_key: str, section_title: str, generation_mode: str | None) -> str:
    normalized = _normalize(" ".join([section_key, section_title]))
    if any(term in normalized for term in ("prognosi", "esito", "outcome", "prognosis")):
        return "prognosis"
    if generation_mode in NARRATIVE_GENERATION_MODES:
        return str(generation_mode)
    if any(term in normalized for term in ("motivo", "accesso", "ricovero")):
        return "short_narrative"
    if any(term in normalized for term in ("anamnesi", "storia", "pregress")):
        return "history_narrative"
    if any(term in normalized for term in ("decorso", "evoluzione", "andamento", "degenza")):
        return "extended_narrative"
    return "generic_narrative"


def _section_relevance_score(normalized: str, profile: str) -> float:
    term_map = {
        "short_narrative": ("motivo", "ricovero", "accesso", "ingresso", "ps", "sintom", "dispnea", "dolore", "shock", "quadro", "diagnosi", "trasfer"),
        "extended_narrative": ("decorso", "durante", "degenza", "successivamente", "evoluzione", "andamento", "miglior", "peggior", "supporto", "niv", "cpap", "intubat", "procedura", "trasfer", "exitus", "decesso", "monitoraggio", "complic", "infezione", "sepsi"),
        "history_narrative": ("anamnesi", "pregress", "storia", "precedent", "comorbid", "ima", "angina", "ptca", "cabg", "fibrillazione", "cardiopatia", "scompenso"),
        "prognosis": ("prognosi", "esito", "dimissione", "trasfer", "exitus", "decesso", "decedut", "stabilizzazione", "peggioramento"),
        "diagnostic_text": DIAGNOSTIC_EVIDENCE_TERMS,
    }
    terms = term_map.get(profile, ())
    if not terms:
        return 0.5
    hits = sum(1 for term in terms if term in normalized)
    if hits == 0:
        return 0.0
    if hits == 1:
        return 0.62
    if hits == 2:
        return 0.78
    return 0.9


def _target_match_score(normalized: str, section_key: str, section_title: str) -> float:
    context = _normalize(" ".join([section_key, section_title]))
    if not context:
        return 0.5
    if any(term in context for term in ("blood", "ematic", "laboratorio", "lab", "ematochim")):
        return 0.9 if _has_any(normalized, ("ematic", "ematochim", "emocromo", "hb", "emoglobina", "creatinina", "pcr", "probnp", "bnp", "elettroliti", "sodio", "potassio")) else 0.35
    if any(term in context for term in ("performed", "esami", "diagnostic", "ecg", "eco")):
        return 0.9 if _has_any(normalized, DIAGNOSTIC_EVIDENCE_TERMS) else 0.4
    tokens = [token for token in re.findall(r"\w+", context) if len(token) > 3]
    hits = sum(1 for token in tokens if token in normalized)
    if hits:
        return min(0.9, 0.45 + 0.15 * hits)
    return 0.5


def _looks_like_numeric_context(context: str) -> bool:
    return _has_any(
        context,
        (
            "creatinine",
            "creatinina",
            "clearance",
            "hemoglobin",
            "emoglobina",
            "hb",
            "pro bnp",
            "probnp",
            "pro-bnp",
            "nt probnp",
            "nt-probnp",
            "pcr",
            "sodio",
            "potassio",
            "pressione",
            "frequenza",
            "heart rate",
            "blood pressure",
            "fe ",
            "frazione",
        ),
    )


def _clinical_specificity_score(normalized: str) -> float:
    score = 0.0
    if re.search(r"\d", normalized):
        score += 0.28
    if _has_any(normalized, ("diagnosi", "dispnea", "dolore", "shock", "insufficienza", "fibrillazione", "ima", "ptca", "compenso", "decesso", "exitus")):
        score += 0.28
    if _has_any(normalized, ("ecg", "ecocardiogram", "fe", "paps", "ega", "rx", "tac", "referto", "hb", "creatinina", "pcr", "probnp", "bnp")):
        score += 0.28
    if _has_any(normalized, ("niv", "cpap", "supporto", "procedura", "monitoraggio", "inotrop", "trasfer")):
        score += 0.18
    if _has_any(normalized, ("stabile", "stabili", "in calo", "in aumento", "miglior", "peggior")):
        score += 0.12
    if _has_any(normalized, ("infezione", "infettiv", "sepsi", "complicanza", "complicanze")):
        score += 0.14
    if _has_any(normalized, ("prognosi", "infausta", "riservata", "favorevole", "condizioni finali", "dimissione", "decesso", "exitus")):
        score += 0.18
    return min(1.0, score)


def _completeness_score(snippet: str) -> float:
    if not snippet or METADATA_PATTERN.search(snippet):
        return 0.0
    words = re.findall(r"\w+", snippet)
    if _is_incomplete(snippet):
        return 0.25
    if len(words) < 4:
        return 0.2
    if len(words) < 8:
        return 0.55
    return 0.85


def _temporal_score(normalized: str, profile: str, section_key: str, section_title: str) -> float:
    context = _normalize(" ".join([section_key, section_title]))
    if profile == "short_narrative":
        if _has_any(normalized, ("ingresso", "accesso", "ricovero", "ps", "inizial")):
            return 0.85
        if _has_any(normalized, ("durante la degenza", "successivamente", "dimissione", "follow")):
            return 0.3
    if profile == "extended_narrative":
        if _has_any(normalized, ("durante", "degenza", "successivamente", "decorso", "evoluzione")):
            return 0.85
    if profile == "prognosis":
        if _has_any(normalized, ("prognosi", "dimissione", "finale", "exitus", "decesso", "trasfer", "infausta", "riservata")):
            return 0.85
    if "dimission" in context and not _has_any(normalized, ("dimissione", "finale", "controllo", "uscita")):
        return 0.4
    return 0.6


def _explicit_term_boost(normalized: str, profile: str) -> float:
    strong_terms = {
        "prognosis": (
            "prognosi",
            "infausta",
            "riservata",
            "favorevole",
            "peggioramento",
            "miglioramento",
            "exitus",
            "decesso",
            "trasferimento",
            "dimissione",
            "condizioni finali",
        ),
        "extended_narrative": (
            "decorso",
            "degenza",
            "peggioramento",
            "miglioramento",
            "stabile",
            "complicanze",
            "supporto ventilatorio",
            "supporto emodinamico",
            "infezione",
            "sepsi",
            "terapia intensiva",
            "trasferimento",
        ),
        "short_narrative": (
            "ingresso",
            "accesso",
            "giunge",
            "ricovero",
            "pronto soccorso",
            "trasferimento da",
            "quadro iniziale",
            "shock",
            "dispnea",
            "dolore",
            "febbre",
            "insufficienza respiratoria",
        ),
        "diagnostic_text": DIAGNOSTIC_EVIDENCE_TERMS,
    }
    terms = strong_terms.get(profile, ())
    if not terms or not _has_any(normalized, terms):
        return 0.0
    return 0.12


def _safety_penalty(normalized: str, snippet: str, profile: str, source_policy: str) -> float:
    del source_policy
    penalty = 0.0
    if _is_prescriptive(normalized) and profile not in {"diagnostic_text"}:
        penalty += 0.45
    if _is_administrative_or_logistic(normalized):
        penalty += 0.55
    if _is_incomplete(snippet):
        penalty += 0.35
    if profile == "short_narrative" and (_is_technical_procedure(normalized) or _is_late_or_non_initial(normalized)):
        penalty += 0.35
    if profile == "history_narrative" and (_is_current_acute_event(normalized) or _is_technical_procedure(normalized)):
        penalty += 0.35
    if profile == "prognosis" and _is_admission_reason(normalized):
        penalty += 0.4
    if _too_low_quality(snippet):
        penalty += 0.25
    return min(0.8, penalty)


def _candidate_snippets(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.!?;])\s+|\n+", str(text))
        if part.strip()
    ]
    return parts or [clean]


def _clean_snippet(text: str) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip(" -;,")
    clean = re.sub(r"^\s*(decorso clinico|decorso|evoluzione|note|descrizione)\s*[:,;-]\s*", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\bqtc\b", "QTc", clean, flags=re.IGNORECASE)
    return clean


def _rejection_reason(
    snippet: str,
    profile: str,
    section_key: str,
    section_title: str,
    source_policy: str,
) -> str | None:
    del section_key, section_title, source_policy
    normalized = _normalize(snippet)
    if not snippet or METADATA_PATTERN.search(snippet):
        return "snippet_rejected_low_quality"
    if _is_incomplete(snippet):
        return "snippet_rejected_as_incomplete"
    if _is_prescriptive(normalized):
        return "snippet_rejected_as_prescriptive"

    if profile == "short_narrative":
        if _is_technical_procedure(normalized) or _is_late_or_non_initial(normalized):
            return "snippet_rejected_wrong_section"
        if not _has_any(normalized, ("motivo", "ricovero", "accesso", "ingresso", "ps", "sintom", "dispnea", "dolore", "shock", "quadro", "diagnosi", "trasfer")):
            return "snippet_rejected_wrong_section"
    elif profile == "extended_narrative":
        if _is_isolated_technical_detail(normalized):
            return "snippet_rejected_as_procedural"
        if not _has_any(normalized, ("decorso", "durante", "degenza", "successivamente", "evoluzione", "andamento", "miglior", "peggior", "supporto", "niv", "cpap", "intubat", "procedura", "trasfer", "exitus", "decesso", "monitoraggio")):
            return "snippet_rejected_wrong_section"
    elif profile == "history_narrative":
        if _is_current_acute_event(normalized) or _is_technical_procedure(normalized):
            return "snippet_rejected_wrong_section"
        if not _has_any(normalized, ("anamnesi", "pregress", "storia", "precedent", "comorbid", "ima", "angina", "ptca", "cabg", "fibrillazione", "cardiopatia", "scompenso")):
            return "snippet_rejected_wrong_section"
    elif profile == "prognosis":
        if _is_administrative_or_logistic(normalized) or _is_admission_reason(normalized):
            return "snippet_rejected_wrong_section"
        if not _has_any(normalized, ("prognosi", "esito", "dimissione", "trasfer", "exitus", "decesso", "decedut")):
            return "snippet_rejected_wrong_section"
    elif profile == "diagnostic_text":
        if not _has_any(normalized, DIAGNOSTIC_EVIDENCE_TERMS):
            return "snippet_rejected_wrong_section"
    if _too_low_quality(snippet):
        return "snippet_rejected_low_quality"
    return None


def _is_incomplete(snippet: str) -> bool:
    stripped = snippet.strip()
    if stripped.endswith((":", ";")):
        return True
    last = re.sub(r"[^\wàèéìòù']+", "", stripped.casefold().split()[-1]) if stripped.split() else ""
    if last in SUSPENDED_ENDINGS:
        return True
    return bool(re.search(r"\bpositiv[ao]?\s+per\.?$", stripped, flags=re.IGNORECASE))


def _too_low_quality(snippet: str) -> bool:
    words = re.findall(r"\w+", snippet)
    if len(words) < 4:
        return True
    normalized = _normalize(snippet)
    verb_like = (
        " è ",
        " era ",
        " sono ",
        " risulta",
        " presenta",
        " segnala",
        " riferisce",
        " eseguit",
        " mantenut",
        " ricover",
        " accesso",
        " ingresso",
        " durante",
        " successivamente",
        " anamnesi",
        " storia",
        " pregress",
        " decorso",
        " miglioramento",
        " peggioramento",
        " stabile",
        " stabili",
        " in calo",
        " in aumento",
        " monitoraggio",
        " episodio",
        " shock",
        " constata ",
        " concluso ",
        " decedut",
        " decesso",
        " exitus",
    )
    return not any(term in f" {normalized} " for term in verb_like)


def _is_prescriptive(normalized: str) -> bool:
    return _has_any(normalized, PRESCRIPTIVE_TERMS)


def _is_technical_procedure(normalized: str) -> bool:
    return _has_any(
        normalized,
        (
            "accesso venoso",
            "cvc",
            "picc",
            "catetere",
            "radiale",
            "femorale",
            "medicazione",
            "ingresso in sala",
            "inizio procedura",
            "fine procedura",
            "guida ecografica",
        ),
    )


def _is_late_or_non_initial(normalized: str) -> bool:
    return _has_any(normalized, ("durante la degenza", "successivamente", "follow", "dimissione", "controllo finale"))


def _is_admission_reason(normalized: str) -> bool:
    return _has_any(normalized, ("il ricovero è stato motivato", "il ricovero e stato motivato", "motivo del ricovero", "accesso in reparto", "quadro clinico iniziale"))


def _is_administrative_or_logistic(normalized: str) -> bool:
    return _has_any(
        normalized,
        (
            "ragusa, perché",
            "ragusa, perche",
            "impossibile nuova accettazione",
            "nuova accettazione",
            "accettazione amministrativa",
            "problemi con il software",
            "cartella compilata",
            "compilazione a posteriori",
        ),
    )


def _is_current_acute_event(normalized: str) -> bool:
    return _has_any(
        normalized,
        (
            "motivo del ricovero",
            "ingresso in sala",
            "procedura urgente",
            "shock",
            "fase acuta",
            "durante la degenza",
            "successivamente",
            "alla cvg",
            "si esegue",
        ),
    )


def _is_isolated_technical_detail(normalized: str) -> bool:
    return _is_technical_procedure(normalized) and not _has_any(normalized, ("complic", "peggior", "miglior", "supporto", "intensiv", "exitus", "decesso"))


def _has_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _dedupe(snippets: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for snippet in snippets:
        marker = re.sub(r"\W+", "", snippet.casefold())
        if marker in seen:
            continue
        seen.add(marker)
        deduped.append(snippet)
    return deduped


def _normalize(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("_", " ").casefold()).strip()
