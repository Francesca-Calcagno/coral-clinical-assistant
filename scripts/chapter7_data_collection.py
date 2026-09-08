"""Raccolta dati consolidata per le aggiunte statistiche del Capitolo 7.

Esegue in un solo giro (FASE 1 richiesta esplicitamente dall'utente):
  - sintesi narrativa reale (Claude) sui 15 scenari, per reason_for_admission
    e clinical_course, in ENTRAMBE le condizioni (retrieval a parole chiave /
    retrieval semantico sperimentale), riusando compile_sections() e
    compile_sections_semantic() gia' validati nei giorni precedenti;
  - per ciascuno scenario/sezione/metodo salva: confidence (_review_metadata),
    testo completo generato, source, narrative_debug di produzione, esito
    per-fatto (evaluate_key_facts), verifica anti-fallback Claude;
  - metriche di retrieval automatiche (FASE 3): precision@5, recall@5, F1@5,
    reciprocal rank (per MRR aggregato), nDCG@5 — stessa metodologia e stessi
    helper gia' usati per il recall@5 gia' riportato in
    scripts/compare_retrieval_recall.py, per restare comparabili con quei
    numeri;
  - tempo di esecuzione del solo retrieval, parole chiave vs embedding
    (FASE 7), incluso il calcolo embedding se non gia' in cache;
  - dati di calibrazione per i campi strutturati (terapia/fattori di rischio,
    FASE 5): questi dati NON erano mai stati salvati dalla run originale di
    evaluate_discharge_scenarios.py (nessun campo "confidence" veniva
    raccolto), quindi vengono ricalcolati qui. Il ricalcolo e' deterministico,
    senza alcuna chiamata a Claude (stessa logica, stesso costo nullo della
    run originale) — non e' un nuovo giro di generazione narrativa.

Il file di output viene riscritto per intero dopo ogni scenario completato,
cosi' un'interruzione a meta' run non perde il lavoro gia' fatto.

Uso: python scripts/chapter7_data_collection.py
"""

from __future__ import annotations

import glob
import json
import math
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "scripts")
warnings.simplefilter("ignore")

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import evaluate_narrative_extraction as kw_eval  # noqa: E402
import semantic_narrative_synthesis_experiment as sem_eval  # noqa: E402
import evaluate_discharge_scenarios as struct_eval  # noqa: E402
from compare_retrieval_recall import (  # noqa: E402
    keyword_top_k_texts,
    embedding_top_k_texts,
    keyword_full_corpus_texts,
    embedding_full_corpus_texts,
    _is_relevant,
)
from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.discharge_field_queries import QUERY_PRESETS  # noqa: E402
from app.rag.structured_discharge_template import load_structured_discharge_template_info  # noqa: E402

NARRATIVE_GT_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
STRUCTURED_GT_GLOB = "data/eval_scenarios/*/ground_truth.json"
SECTIONS = ("reason_for_admission", "clinical_course")
OUT_PATH = Path("data/eval_scenarios/chapter7_raw_data.json")


def _retrieval_metrics(top_texts: list[str], full_texts: list[str], facts: list[str]) -> dict:
    relevant_total = sum(1 for t in full_texts if _is_relevant(t, facts))
    flags = [_is_relevant(t, facts) for t in top_texts]
    n_returned = len(top_texts)
    n_relevant_returned = sum(flags)
    if relevant_total == 0:
        return dict(applicable=False, relevant_total=0, n_returned=n_returned, flags=flags)
    precision = n_relevant_returned / n_returned if n_returned else 0.0
    recall = n_relevant_returned / relevant_total
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    reciprocal_rank = 0.0
    for i, rel in enumerate(flags, start=1):
        if rel:
            reciprocal_rank = 1.0 / i
            break
    dcg = sum((1.0 if rel else 0.0) / math.log2(i + 1) for i, rel in enumerate(flags, start=1))
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, min(relevant_total, 5) + 1))
    ndcg = dcg / idcg if idcg > 0 else 0.0
    return dict(
        applicable=True,
        relevant_total=relevant_total,
        n_returned=n_returned,
        n_relevant_returned=n_relevant_returned,
        flags=flags,
        precision_at_5=precision,
        recall_at_5=recall,
        f1_at_5=f1,
        reciprocal_rank=reciprocal_rank,
        ndcg_at_5=ndcg,
    )


def _section_dict(sections: list[dict], section_key: str) -> dict:
    return next((s for s in sections if s.get("key") == section_key), {}) or {}


def _per_fact_results(gt: dict, department: str, sections: list[dict], section_key: str) -> list[dict]:
    results = []
    for r in kw_eval.evaluate_key_facts(gt, department, sections):
        if not r.field.startswith(f"{section_key}["):
            continue
        results.append(dict(fact=r.expected, outcome=r.outcome, note=r.note))
    return results


def collect_narrative_condition(gt: dict, structured_values: dict, template_json: dict, method: str) -> dict:
    patient_id, event_id, department = structured_values["patient_id"], structured_values["event_id"], structured_values["department"]

    retrieval_by_section = {}
    retrieval_time_seconds = {}
    for section_key in SECTIONS:
        facts = gt["key_facts"].get(section_key, [])
        t0 = time.time()
        if method == "keyword":
            top_texts = keyword_top_k_texts(structured_values, template_json, section_key)
            full_texts = keyword_full_corpus_texts(patient_id, event_id)
        else:
            query = QUERY_PRESETS[section_key][0]
            top_texts = embedding_top_k_texts(patient_id, event_id, query)
            full_texts = embedding_full_corpus_texts(patient_id, event_id)
        retrieval_time_seconds[section_key] = round(time.time() - t0, 3)
        retrieval_by_section[section_key] = dict(
            top_texts=top_texts,
            **_retrieval_metrics(top_texts, full_texts, facts),
        )

    fallback_before = len(kw_eval._claude_watcher.fallback_events)
    if method == "keyword":
        _, sections = kw_eval.compile_sections(gt["eventCode"])
    else:
        _, sections = sem_eval.compile_sections_semantic(gt["eventCode"])
    fallback_after = len(kw_eval._claude_watcher.fallback_events)
    new_fallback_events = kw_eval._claude_watcher.fallback_events[fallback_before:fallback_after]

    synthesis_by_section = {}
    for section_key in SECTIONS:
        section = _section_dict(sections, section_key)
        synthesis_by_section[section_key] = dict(
            content=section.get("content", ""),
            confidence=section.get("confidence"),
            evidence_level=section.get("evidence_level"),
            source=section.get("source"),
            safety_flags=section.get("safety_flags", []),
            narrative_debug=section.get("narrative_debug"),
            per_fact=_per_fact_results(gt, department, sections, section_key),
        )

    return dict(
        retrieval=retrieval_by_section,
        retrieval_time_seconds=retrieval_time_seconds,
        synthesis=synthesis_by_section,
        fallback_events=new_fallback_events,
    )


def collect_structured_calibration(gt_doc: dict) -> list[dict]:
    scenario = gt_doc["eventCode"]
    department = gt_doc["department"]
    _, sections = struct_eval.compile_sections(scenario)
    entries = []

    if department in struct_eval.THERAPY_DEPARTMENTS:
        section = _section_dict(sections, "recommended_therapy")
        confidence = section.get("confidence")
        for r in struct_eval.evaluate_therapy(gt_doc, sections):
            if r.outcome == "NON_APPLICABILE":
                continue
            entries.append(dict(
                scenario=scenario, department=department, category="structured_therapy",
                field=r.field, outcome=r.outcome, confidence=confidence,
            ))

    if department in struct_eval.RISK_FACTOR_DEPARTMENTS:
        section = _section_dict(sections, "risk_factors")
        fields_by_key = {f["key"]: f for f in section.get("fields", [])}
        for r in struct_eval.evaluate_risk_factors(gt_doc, sections):
            if r.outcome == "NON_APPLICABILE":
                continue
            key = r.field.split(".", 1)[-1]
            field_confidence = fields_by_key.get(key, {}).get("confidence")
            entries.append(dict(
                scenario=scenario, department=department, category="structured_risk_factors",
                field=r.field, outcome=r.outcome, confidence=field_confidence,
            ))

    return entries


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    kw_eval._verify_anthropic_key_live()

    narrative_gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(NARRATIVE_GT_GLOB))]
    structured_gt_docs = {d["eventCode"]: d for d in (json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(STRUCTURED_GT_GLOB)))}
    if len(sys.argv) > 1 and sys.argv[1] == "--smoke-test":
        narrative_gt_docs = narrative_gt_docs[:1]
    print(f"Scenari caricati: {len(narrative_gt_docs)} (narrative) / {len(structured_gt_docs)} (structured)", flush=True)

    output = dict(
        generated_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        scenarios=[],
        structured_calibration=[],
    )

    for gt in narrative_gt_docs:
        event_code = gt["eventCode"]
        print(f"[{event_code}] avvio...", flush=True)
        record = load_patient_event_record(event_code=event_code)
        structured_values = build_structured_values(record)
        department = structured_values["department"]
        template_info = load_structured_discharge_template_info(department)
        template_json = template_info["template"]

        scenario_entry = dict(event_code=event_code, department=department)

        print(f"[{event_code}] condizione: parole chiave...", flush=True)
        scenario_entry["keyword"] = collect_narrative_condition(gt, structured_values, template_json, "keyword")
        print(f"[{event_code}] condizione: semantico...", flush=True)
        scenario_entry["semantic"] = collect_narrative_condition(gt, structured_values, template_json, "semantic")

        output["scenarios"].append(scenario_entry)

        if event_code in structured_gt_docs:
            output["structured_calibration"].extend(collect_structured_calibration(structured_gt_docs[event_code]))

        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{event_code}] completato e salvato in {OUT_PATH}.", flush=True)

    total_fallback = sum(
        len(s["keyword"]["fallback_events"]) + len(s["semantic"]["fallback_events"])
        for s in output["scenarios"]
    )
    print("=" * 78)
    if total_fallback:
        print(f"ATTENZIONE: {total_fallback} fallback rule-based rilevati durante la run. Dettaglio nel JSON per scenario.")
    else:
        print("Nessun fallback rule-based rilevato in nessuna condizione: tutte le sintesi hanno usato Claude reale.")
    print(f"Dati grezzi completi salvati in: {OUT_PATH}")


if __name__ == "__main__":
    main()
