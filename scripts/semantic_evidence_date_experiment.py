"""Stessa metrica di distanza temporale gia' usata per prognosis/clinical_status
in evaluate_narrative_extraction.py (giorni tra la data della nota scelta come
evidenza e la vera discharge_date/dateEnd), applicata usando il retrieval
SEMANTICO sperimentale al posto di quello a parole chiave, sui 15 scenari.

Nessuna modifica al sistema di produzione: come per
semantic_narrative_synthesis_experiment.py, si parte dal field_evidence a
parole chiave (identico a produzione) e si sovrascrivono SOLO i target delle
sezioni prognosis/clinical_status con evidenza recuperata via
scripts/semantic_retrieval_experiment.retrieve_top_k(), usando la STESSA
query per-target gia' definita in produzione. Tutto il resto (scoring,
accettazione, selezione, narrative_debug) e' il codice di produzione
invariato — si riusa evaluate_evidence_date_distance() di
evaluate_narrative_extraction.py senza modifiche, perche' legge solo
narrative_debug['selected_evidence_preview'] dalle sezioni compilate, a
prescindere da come l'evidenza e' stata recuperata.

Confronto di riferimento (retrieval a parole chiave, gia' misurato):
  min=0.0g  max=4.1g  media=1.8g  (11/15 scenari misurabili; 4 deceduto esclusi
  perche' la sezione e' cortocircuitata senza retrieval)

Uso: python scripts/semantic_evidence_date_experiment.py
"""

from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "scripts")

from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.discharge_field_evidence_builder import build_evidence_for_structured_template  # noqa: E402
from app.rag.discharge_field_queries import queries_for_targets  # noqa: E402
from app.rag.discharge_field_rag_schema import ClinicalEvidenceChunk, TargetEvidence  # noqa: E402
from app.rag.discharge_template_targets import extract_template_targets  # noqa: E402
from app.rag.structured_discharge_template import (  # noqa: E402
    build_sections_from_structured_template,
    load_structured_discharge_template_info,
)

from semantic_retrieval_experiment import retrieve_top_k  # noqa: E402

import evaluate_narrative_extraction as baseline_eval  # noqa: E402

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
SWAPPED_SECTIONS = {"prognosis", "clinical_status"}
TOP_K = 5

# Risultato di riferimento gia' misurato con retrieval a parole chiave.
KEYWORD_BASELINE = dict(min_days=0.0, max_days=4.1, mean_days=1.8, measurable=11, total=15)


def build_hybrid_field_evidence(template_json: dict, structured_values: dict) -> dict[str, TargetEvidence]:
    patient_id = structured_values["patient_id"]
    event_id = structured_values["event_id"]

    field_evidence = dict(build_evidence_for_structured_template(
        template_json, patient_id, event_id, structured_values=structured_values, top_k=TOP_K,
    ))

    targets = extract_template_targets(template_json, structured_values=structured_values)
    queries = queries_for_targets(targets, structured_values=structured_values)

    for target in targets:
        if target.section_key not in SWAPPED_SECTIONS:
            continue
        query = queries[target.target_id]
        matches = retrieve_top_k(query.query, patient_id, event_id, top_k=TOP_K)
        chunks = tuple(
            ClinicalEvidenceChunk(
                text=match.text,
                metadata=dict(match.metadata),
                clinical_category=target.section_key,
                target_key=target.field_key or target.section_key,
                score=match.score,
                score_reason="semantic_cosine_similarity",
            )
            for match in matches
        )
        field_evidence[target.target_id] = TargetEvidence(target=target, query=query, evidence=chunks)

    return field_evidence


def compile_sections_semantic(event_code: str) -> tuple[dict, list[dict]]:
    record = load_patient_event_record(event_code=event_code)
    structured_values = build_structured_values(record)
    template_info = load_structured_discharge_template_info(structured_values["department"])
    field_evidence = build_hybrid_field_evidence(template_info["template"], structured_values)
    sections = build_sections_from_structured_template(
        template_info["template"], structured_values, field_evidence=field_evidence
    )
    return structured_values, sections


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]
    print(f"Scenari caricati: {len(gt_docs)}")
    print("Retrieval: SEMANTICO (embedding) per prognosis/clinical_status, PAROLE CHIAVE "
          "invariato per tutte le altre sezioni. Nessuna sintesi Claude coinvolta in questa "
          "misura: la data dell'evidenza selezionata e' calcolata prima di qualunque sintesi.")
    print()

    entries = []
    for gt in gt_docs:
        structured_values, sections = compile_sections_semantic(gt["eventCode"])
        entries.append(baseline_eval.evaluate_evidence_date_distance(gt, structured_values["department"], sections))

    baseline_eval.print_evidence_date_report(entries)

    applicable = [e for e in entries if e["applicable"]]
    print("=" * 78)
    print("CONFRONTO: distanza evidenza-discharge_date, parole chiave vs semantico")
    print("=" * 78)
    if applicable:
        distances = [abs(e["top_entry"]["distance_days"]) for e in applicable]
        min_d, max_d, mean_d = min(distances), max(distances), sum(distances) / len(distances)
    else:
        min_d = max_d = mean_d = float("nan")
    kb = KEYWORD_BASELINE
    print(f"Parole chiave (baseline): min={kb['min_days']:.1f}g  max={kb['max_days']:.1f}g  "
          f"media={kb['mean_days']:.1f}g  ({kb['measurable']}/{kb['total']} misurabili)")
    print(f"Semantico (questo run):   min={min_d:.1f}g  max={max_d:.1f}g  media={mean_d:.1f}g  "
          f"({len(applicable)}/{len(entries)} misurabili)")
    print()
    if applicable:
        print(f"Differenza media: {mean_d - kb['mean_days']:+.1f} giorni "
              f"({'evidenza piu vicina alla dimissione' if mean_d < kb['mean_days'] else 'evidenza piu lontana dalla dimissione' if mean_d > kb['mean_days'] else 'sostanzialmente uguale'})")


if __name__ == "__main__":
    main()
