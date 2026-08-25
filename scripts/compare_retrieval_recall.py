"""Confronto recall@5: retrieval a parole chiave (produzione) vs retrieval a
embedding (sperimentale, scripts/semantic_retrieval_experiment.py) per le
sezioni reason_for_admission e clinical_course sui 15 scenari di valutazione.

Misura SOLO la qualita' del recupero (quali chunk vengono restituiti), non la
sintesi finale del testo: nessuna chiamata a Claude in questo script.

Metodologia
-----------
Per ciascuno scenario/sezione:
  1. Si individua l'insieme dei "chunk rilevanti" nel corpus patient/event
     scoped: un chunk e' rilevante se il suo testo contiene (confronto
     normalizzato per accenti/maiuscole, stessa logica gia' usata negli altri
     confronti) almeno uno dei fatti chiave elencati in
     ground_truth_narrative.json per quella sezione.
  2. recall@5 = (chunk rilevanti che compaiono nei primi 5 risultati) /
     (chunk rilevanti totali nel corpus di quello scenario).

I due sistemi usano chunker DIVERSI a monte (il sistema a parole chiave usa
chunk_clinical_note_entry_semantically via build_discharge_field_rag_index,
quello a embedding usa build_clinical_notes_index come richiesto): la recall
di ciascun metodo e' quindi calcolata contro il proprio insieme di chunk
candidati, non contro un pool condiviso — e' l'unico modo corretto di
confrontare due indici con granularita' di chunking diversa. Se per un
metodo non esiste alcun chunk rilevante nel corpus (fatto mai isolabile in
un chunk di quel chunker), lo scenario/sezione e' N/D per quel metodo e
viene escluso dal denominatore aggregato.

Asimmetria nota: il sistema a parole chiave, in produzione, non interroga una
sezione con una sola query — poola i risultati del target a livello di
sezione PIU' quelli di piu' sotto-target campo (es. per reason_for_admission:
initial_symptoms, ward_or_er_access, admission_diagnosis, ...), ciascuno con
query dedicata, poi riordina il pool per punteggio e tronca a K. Questo
script replica fedelmente quel pooling (vedi keyword_top_k_texts). Il
retrieval a embedding sperimentale usa invece UNA sola query per sezione,
come specificato per questo esperimento. Il confronto e' quindi fedele a
"il sistema di produzione con tutti i suoi query multipli" contro "il
prototipo con una query sola": un vantaggio strutturale per il sistema a
parole chiave che va tenuto presente nel leggere i numeri.

Uso: python scripts/compare_retrieval_recall.py
"""

from __future__ import annotations

import glob
import json
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "scripts")

from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.discharge_field_evidence_builder import build_evidence_for_structured_template  # noqa: E402
from app.rag.discharge_field_queries import QUERY_PRESETS  # noqa: E402
from app.rag.discharge_field_rag_index import (  # noqa: E402
    build_discharge_field_rag_index,
    filter_field_rag_index_by_patient_event,
)
from app.rag.clinical_notes_ingestion import build_clinical_notes_index  # noqa: E402
from app.rag.structured_discharge_template import load_structured_discharge_template_info  # noqa: E402

from semantic_retrieval_experiment import retrieve_top_k  # noqa: E402

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
SECTIONS = ("reason_for_admission", "clinical_course")
TOP_K = 5


def _norm(text: str) -> str:
    normalized = " ".join(str(text or "").casefold().split())
    decomposed = unicodedata.normalize("NFKD", normalized)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _is_relevant(chunk_text: str, facts: list[str]) -> bool:
    normalized_chunk = _norm(chunk_text)
    return any(_norm(fact) in normalized_chunk for fact in facts)


def keyword_full_corpus_texts(patient_id: str, event_id: str) -> list[str]:
    index = build_discharge_field_rag_index()
    scoped = filter_field_rag_index_by_patient_event(index, patient_id, event_id)
    return [chunk.text for chunk in scoped]


def embedding_full_corpus_texts(patient_id: str, event_id: str) -> list[str]:
    chunks = build_clinical_notes_index()
    return [
        c["text"] for c in chunks
        if c.get("metadata", {}).get("patient_id") == patient_id
        and c.get("metadata", {}).get("event_id") == event_id
    ]


def keyword_top_k_texts(structured_values: dict, template_json: dict, section_key: str) -> list[str]:
    """Replica _section_evidence_items() di structured_discharge_template.py: la
    sezione non e' un singolo target ma un pool di target (quello a livello di
    sezione PIU' tutti i sotto-target campo, es. reason_for_admission.initial_symptoms,
    reason_for_admission.ward_or_er_access, ...), ciascuno con la propria query e
    il proprio top-5. Prendere solo il target 'nudo' con lo stesso nome della
    sezione (come in una prima versione di questo script) sottostima il sistema
    di produzione, che aggrega tutti i sotto-target per quella sezione."""
    field_evidence = build_evidence_for_structured_template(
        template_json,
        structured_values["patient_id"],
        structured_values["event_id"],
        structured_values=structured_values,
        top_k=TOP_K,
    )
    items = [
        target_evidence for target_evidence in field_evidence.values()
        if target_evidence.target.section_key == section_key
        and (target_evidence.target.kind == "section" or target_evidence.target.target_id.startswith(f"{section_key}."))
    ]
    pooled = [chunk for item in items for chunk in item.evidence]
    pooled.sort(key=lambda chunk: -chunk.score)

    seen: set[str] = set()
    deduped: list[str] = []
    for chunk in pooled:
        marker = " ".join(chunk.text.split())
        if marker in seen:
            continue
        seen.add(marker)
        deduped.append(chunk.text)
        if len(deduped) >= TOP_K:
            break
    return deduped


def embedding_top_k_texts(patient_id: str, event_id: str, query: str) -> list[str]:
    matches = retrieve_top_k(query, patient_id, event_id, top_k=TOP_K)
    return [m.text for m in matches]


def recall_at_k(top_k_texts: list[str], full_corpus_texts: list[str], facts: list[str]) -> tuple[int, int] | None:
    relevant_total = sum(1 for text in full_corpus_texts if _is_relevant(text, facts))
    if relevant_total == 0:
        return None
    relevant_in_top_k = sum(1 for text in top_k_texts if _is_relevant(text, facts))
    return relevant_in_top_k, relevant_total


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]
    print(f"Scenari caricati: {len(gt_docs)}")
    print("Nessuna chiamata Claude in questo script: solo qualita' del recupero (retrieval), non sintesi.")
    print()

    rows = []
    kw_agg_found = kw_agg_total = 0
    em_agg_found = em_agg_total = 0
    kw_na = em_na = 0

    for gt in gt_docs:
        event_code = gt["eventCode"]
        record = load_patient_event_record(event_code=event_code)
        sv = build_structured_values(record)
        patient_id, event_id, department = sv["patient_id"], sv["event_id"], sv["department"]
        template_info = load_structured_discharge_template_info(department)
        template_json = template_info["template"]

        kw_full = keyword_full_corpus_texts(patient_id, event_id)
        em_full = embedding_full_corpus_texts(patient_id, event_id)

        for section_key in SECTIONS:
            facts = gt["key_facts"].get(section_key, [])
            if not facts:
                continue
            query = QUERY_PRESETS[section_key][0]

            kw_top = keyword_top_k_texts(sv, template_json, section_key)
            em_top = embedding_top_k_texts(patient_id, event_id, query)

            kw_result = recall_at_k(kw_top, kw_full, facts)
            em_result = recall_at_k(em_top, em_full, facts)

            if kw_result is not None:
                kw_agg_found += kw_result[0]
                kw_agg_total += kw_result[1]
            else:
                kw_na += 1
            if em_result is not None:
                em_agg_found += em_result[0]
                em_agg_total += em_result[1]
            else:
                em_na += 1

            rows.append(dict(
                event_code=event_code, department=department, section=section_key,
                kw_result=kw_result, em_result=em_result,
            ))

    def _fmt(result: tuple[int, int] | None) -> str:
        if result is None:
            return "N/D"
        found, total = result
        pct = found / total if total else 0.0
        return f"{found}/{total} ({pct:.0%})"

    def _diff(kw_result, em_result) -> str:
        if kw_result is None or em_result is None:
            return "n/d"
        kw_pct = kw_result[0] / kw_result[1] if kw_result[1] else 0.0
        em_pct = em_result[0] / em_result[1] if em_result[1] else 0.0
        delta = em_pct - kw_pct
        arrow = "meglio" if delta > 1e-9 else ("peggio" if delta < -1e-9 else "=")
        return f"{delta:+.0%} ({arrow})"

    print("=" * 100)
    print(f"{'Scenario':<16}{'Reparto':<20}{'Sezione':<22}{'Recall@5 parole chiave':<26}{'Recall@5 semantico':<24}{'Diff (semantico-chiave)'}")
    print("-" * 100)
    worse_cases = []
    for row in rows:
        kw_str = _fmt(row["kw_result"])
        em_str = _fmt(row["em_result"])
        diff_str = _diff(row["kw_result"], row["em_result"])
        print(f"{row['event_code']:<16}{row['department']:<20}{row['section']:<22}{kw_str:<26}{em_str:<24}{diff_str}")
        if row["kw_result"] is not None and row["em_result"] is not None:
            kw_pct = row["kw_result"][0] / row["kw_result"][1] if row["kw_result"][1] else 0.0
            em_pct = row["em_result"][0] / row["em_result"][1] if row["em_result"][1] else 0.0
            if em_pct < kw_pct - 1e-9:
                worse_cases.append(row)
    print("-" * 100)
    print()

    print("=" * 100)
    print("RIEPILOGO AGGREGATO — recall@5 (chunk rilevanti recuperati / chunk rilevanti totali)")
    print("=" * 100)
    kw_pct_agg = kw_agg_found / kw_agg_total if kw_agg_total else 0.0
    em_pct_agg = em_agg_found / em_agg_total if em_agg_total else 0.0
    print(f"Retrieval a parole chiave (produzione): {kw_agg_found}/{kw_agg_total} complessivo ({kw_pct_agg:.1%}) "
          f"— {kw_na} scenario/sezione N/D (nessun chunk rilevante nel corpus per quel chunker)")
    print(f"Retrieval a embedding (sperimentale):   {em_agg_found}/{em_agg_total} complessivo ({em_pct_agg:.1%}) "
          f"— {em_na} scenario/sezione N/D (nessun chunk rilevante nel corpus per quel chunker)")
    print()
    print(f"Differenza aggregata: {em_pct_agg - kw_pct_agg:+.1%}")
    print()

    print("=" * 100)
    print(f"Casi in cui il semantico fa PEGGIO del sistema a parole chiave: {len(worse_cases)}")
    print("=" * 100)
    if not worse_cases:
        print("  Nessuno.")
    else:
        for row in worse_cases:
            print(f"  {row['event_code']} | {row['section']} | parole chiave={_fmt(row['kw_result'])} vs semantico={_fmt(row['em_result'])}")


if __name__ == "__main__":
    main()
