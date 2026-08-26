"""Collega il retrieval semantico sperimentale alla sintesi narrativa REALE
(stesso codice di produzione, Claude vero), sostituendo SOLO il meccanismo
di retrieval per reason_for_admission e clinical_course. Tutto il resto
(target, query, scoring/accettazione delle evidenze, prompt, chiamata a
Claude, rendering) e' il codice di produzione invariato — vedi
build_hybrid_field_evidence qui sotto: parte dal field_evidence a parole
chiave prodotto da build_evidence_for_structured_template() e sovrascrive
SOLO i target delle due sezioni con evidenza recuperata via
scripts/semantic_retrieval_experiment.retrieve_top_k(), usando la STESSA
query per-target gia' definita in produzione (discharge_field_queries.py) —
cambia solo come quella query viene cercata (embedding vs punteggio
lessicale), non la query stessa ne' cosa succede dopo il retrieval.

Rilancia la stessa valutazione a tre esiti (CORRETTO/SBAGLIATO/NON_APPLICABILE)
di evaluate_narrative_extraction.py sui 15 scenari, riusando le sue funzioni
(evaluate_key_facts, Category, il watcher anti-fallback-Claude) per garanzia
di metodologia identica, e confronta con la baseline a parole chiave gia'
misurata:
  reason_for_admission: 44.7% (21/47)
  clinical_course: 8.9% (4/45)

Uso: python scripts/semantic_narrative_synthesis_experiment.py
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

# Riuso diretto della metodologia di valutazione gia' validata (stessa
# normalizzazione, stesso watcher anti-fallback, stessa classificazione a tre
# esiti) invece di riscriverla.
import evaluate_narrative_extraction as baseline_eval  # noqa: E402

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
SWAPPED_SECTIONS = {"reason_for_admission", "clinical_course"}
TOP_K = 5

# Numeri di riferimento gia' misurati con retrieval a parole chiave (Day 1/2).
KEYWORD_BASELINE = {
    "reason_for_admission": dict(correct=21, total=47, accuracy=21 / 47),
    "clinical_course": dict(correct=4, total=45, accuracy=4 / 45),
}


def build_hybrid_field_evidence(template_json: dict, structured_values: dict) -> dict[str, TargetEvidence]:
    patient_id = structured_values["patient_id"]
    event_id = structured_values["event_id"]

    # Baseline: field_evidence a parole chiave per TUTTE le sezioni (identico
    # a quello usato nella run di produzione), cosi' le sezioni non coinvolte
    # in questo esperimento (risk_factors, recommended_therapy, performed_exams,
    # blood_tests, prognosis/clinical_status) restano invariate.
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

    baseline_eval._verify_anthropic_key_live()

    gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]
    print(f"Scenari caricati: {len(gt_docs)}")
    print("Retrieval: SEMANTICO (embedding) per reason_for_admission e clinical_course, "
          "PAROLE CHIAVE invariato per tutte le altre sezioni. Sintesi: Claude reale "
          "(stesso codice/prompt di produzione).")
    print()

    key_facts_cat = baseline_eval.Category(name="Fatti chiave — retrieval SEMANTICO — tutti i 15 scenari")

    for gt in gt_docs:
        print(f"[{gt['eventCode']}] avvio...", flush=True)
        structured_values, sections = compile_sections_semantic(gt["eventCode"])
        print(f"[{gt['eventCode']}] sezioni compilate.", flush=True)
        for r in baseline_eval.evaluate_key_facts(gt, structured_values["department"], sections):
            key_facts_cat.add(r)

    print("=" * 78)
    print("VERIFICA: sintesi Claude reale vs fallback rule-based")
    print("-" * 78)
    if baseline_eval._claude_watcher.fallback_events:
        print(f"  ATTENZIONE: {len(baseline_eval._claude_watcher.fallback_events)} sezioni ricadute sul fallback rule-based.")
        for msg in baseline_eval._claude_watcher.fallback_events:
            print(f"    - {msg}")
    else:
        print("  Nessun fallback rule-based rilevato: tutte le sintesi narrative hanno usato Claude reale.")
    print()

    baseline_eval.print_category_report(key_facts_cat)

    print("=" * 78)
    print("CONFRONTO: retrieval semantico vs baseline a parole chiave (stessa metodologia)")
    print("=" * 78)
    for section_key in ("reason_for_admission", "clinical_course"):
        section_results = [r for r in key_facts_cat.results if r.field.startswith(f"{section_key}[")]
        correct = sum(1 for r in section_results if r.outcome == "CORRETTO")
        wrong = sum(1 for r in section_results if r.outcome == "SBAGLIATO")
        evaluable = correct + wrong
        acc = correct / evaluable if evaluable else 0.0
        base = KEYWORD_BASELINE[section_key]
        print(f"{section_key}")
        print(f"  Parole chiave (baseline): {base['correct']}/{base['total']} ({base['accuracy']:.1%})")
        print(f"  Semantico (questo run):   {correct}/{evaluable} ({acc:.1%})")
        print(f"  Differenza: {acc - base['accuracy']:+.1%}")
        print()


if __name__ == "__main__":
    main()
