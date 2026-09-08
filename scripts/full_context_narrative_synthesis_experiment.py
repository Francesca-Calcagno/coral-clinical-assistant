"""Esperimento isolato: intero testo delle note cliniche del paziente/evento
al posto del retrieval a chunk, per reason_for_admission e clinical_course,
sui 15 scenari.

Ipotesi testata: il collo di bottiglia non e' (solo) nel prompt di sintesi
(vedi scripts/dense_narrative_synthesis_experiment.py, risultato negativo),
ma a monte, nel retrieval a chunk stesso — se un fatto atteso finisce in un
chunk scartato dalla soglia di accettazione, nessun prompt puo' recuperarlo.
Qui si salta interamente lo stadio di retrieval/chunking/scoring/accettazione:
il modello riceve TUTTO il testo delle note pertinenti, concatenato.

NON tocca alcun file di produzione (discharge_narrative_synthesizer.py,
structured_discharge_template.py, discharge_field_queries.py). A differenza
dell'esperimento denso (che doveva iniettare un monkeypatch perche' cambiava
le ISTRUZIONI del prompt), qui non serve alcun patch: la funzione di
produzione discharge_narrative_synthesizer.synthesize_narrative_section
accetta gia' `rag_evidence` come stringa libera, quindi le si passa
direttamente il testo intero della nota al posto del testo filtrato da
chunk. E' percio' una funzione completamente separata (non una patch) che
chiama codice di produzione invariato con un input diverso a monte:
  - stesso prompt di produzione (build_narrative_section_llm_prompt,
    MAI patchato in questo script — a differenza dell'esperimento denso);
  - stesso sentence_range gia' in produzione (short_narrative -> "1-3" frasi,
    extended_narrative -> "4-8" frasi, invariato, deciso dentro
    synthesize_narrative_section stesso);
  - stessa chiamata a Claude (_call_claude_text, stesso modello/client);
  - stesso post-processing (_postprocess_narrative_style,
    _ensure_reason_context_sentence, ecc. — inclusa la frase di chiusura
    fissa iniettata dopo la generazione, gia' documentata come effetto
    collaterale nell'esperimento denso: resta visibile qui, non filtrata).

La fonte del testo e' app.rag.clinical_notes_ingestion.load_raw_clinical_note_documents:
stessa logica di scoping patient_id/event_id gia' usata dal retrieval
esistente (stesso data/patients.json, stesso matching), ma a livello di
DOCUMENTO INTERO prima di ogni chunking/embedding/scoring/soglia — nessun
chunk, nessun punteggio, nessuna accettazione.

Rilancia la stessa valutazione a fatti chiave gia' usata
(evaluate_narrative_extraction.evaluate_key_facts, CORRETTO/SBAGLIATO) e
stampa un confronto a QUATTRO condizioni (le tre gia' misurate + questa).

Salva i dati grezzi in
data/eval_scenarios/full_context_experiment_raw_data.json (file nuovo, non
sovrascrive chapter7_raw_data.json ne' dense_prompt_experiment_raw_data.json),
incluso il testo intero delle note fornite come contesto per ciascuno
scenario — serve per il controllo hallucination manuale successivo (non
calcolato qui, per esplicita richiesta).

Uso:
    python scripts/full_context_narrative_synthesis_experiment.py --only GSO_2023006654
    python scripts/full_context_narrative_synthesis_experiment.py --smoke-test
    python scripts/full_context_narrative_synthesis_experiment.py
"""

from __future__ import annotations

import glob
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "scripts")

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import evaluate_narrative_extraction as base_eval  # noqa: E402
from app.rag.clinical_notes_ingestion import (  # noqa: E402
    DEFAULT_RAW_DIR,
    load_raw_clinical_note_documents,
)
from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.discharge_narrative_synthesizer import synthesize_narrative_section  # noqa: E402
from app.rag.discharge_template_profiler import profile_discharge_template  # noqa: E402
from app.rag.structured_discharge_template import (  # noqa: E402
    _narrative_structured_context,
    load_structured_discharge_template_info,
)

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
SECTIONS = ("reason_for_admission", "clinical_course")
OUT_PATH = Path("data/eval_scenarios/full_context_experiment_raw_data.json")

# Stima grezza: ~4 caratteri/token (euristica standard per testo italiano/
# inglese con questo genere di tokenizer, sufficiente per un controllo di
# budget prudenziale, non un conteggio esatto).
CHARS_PER_TOKEN_ESTIMATE = 4
# Budget prudenziale per il testo di contesto di UNA sola chiamata (nota
# intera + blocco dati strutturati + istruzioni di prompt + margine per
# l'output), ben al di sotto della finestra di contesto standard di Claude
# (200k token): se anche un solo scenario la supera, lo script si ferma
# PRIMA di qualunque chiamata a Claude, senza processare nulla, invece di
# troncare silenziosamente o procedere parzialmente.
HARD_STOP_TOKEN_BUDGET = 100_000
# Soglia solo informativa (stampata sempre, non blocca la run) per segnalare
# note anomalmente grandi anche se restano ben dentro il budget.
NOTICE_CHAR_THRESHOLD = 40_000

# Numeri di riferimento gia' misurati (chapter7_additional_analyses.md per le
# prime due; commit 947b069 per la terza). Riportati solo per il confronto a
# quattro condizioni stampato a fine run: NON ricalcolati da questo script.
KEYWORD_BASELINE = {
    "reason_for_admission": dict(correct=20, total=47, accuracy=20 / 47),
    "clinical_course": dict(correct=5, total=45, accuracy=5 / 45),
}
SEMANTIC_PRODUCTION_PROMPT_BASELINE = {
    "reason_for_admission": dict(correct=27, total=47, accuracy=27 / 47),
    "clinical_course": dict(correct=7, total=45, accuracy=7 / 45),
}
DENSE_PROMPT_BASELINE = {
    "reason_for_admission": dict(correct=25, total=47, accuracy=25 / 47),
    "clinical_course": dict(correct=6, total=45, accuracy=6 / 45),
}


def full_note_text_for_event(patient_id: str, event_id: str) -> tuple[str, list[str]]:
    """Tutte le note grezze (testo INTERO del documento, non chunkato) per
    questo patient_id/event_id, concatenate. Stessa logica di scoping del
    retrieval esistente (load_patient_event_index via data/patients.json),
    ma senza chunking/embedding/scoring/soglie: qui non esiste "top-k" ne'
    "accettato", solo il testo intero di ogni documento pertinente."""
    documents = load_raw_clinical_note_documents(DEFAULT_RAW_DIR)
    matched = [
        d
        for d in documents
        if d["metadata"].get("patient_id") == patient_id and d["metadata"].get("event_id") == event_id
    ]
    matched.sort(key=lambda d: str(d["metadata"].get("source_file", "")))
    source_files = [str(d["metadata"]["source_file"]) for d in matched]
    full_text = "\n\n".join(d["text"] for d in matched)
    return full_text, source_files


def _section_title_and_mode(template_json: dict, adt_status: str | None, section_key: str) -> tuple[str, str | None]:
    policies = profile_discharge_template(template_json, adt_status=adt_status)
    section_template = next((s for s in template_json.get("sections", []) if s.get("key") == section_key), None)
    if section_template is None:
        raise RuntimeError(f"Sezione '{section_key}' non trovata nel template del reparto.")
    title = str(section_template.get("title") or section_key)
    policy = policies.get(section_key)
    return title, (policy.generation_mode if policy else None)


def _estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN_ESTIMATE


def preflight_context_budget_check(gt_docs: list[dict]) -> list[dict]:
    """Calcola la dimensione del contesto INTERO per ciascuno scenario PRIMA
    di qualunque chiamata a Claude. Se anche un solo scenario supera il
    budget prudenziale, interrompe l'intera run (nessuno scenario viene
    processato) con un messaggio esplicito, invece di troncare in silenzio
    o procedere parzialmente."""
    report = []
    for gt in gt_docs:
        event_code = gt["eventCode"]
        record = load_patient_event_record(event_code=event_code)
        structured_values = build_structured_values(record)
        full_text, source_files = full_note_text_for_event(
            structured_values["patient_id"], structured_values["event_id"]
        )
        estimated_tokens = _estimate_tokens(full_text)
        report.append(dict(
            event_code=event_code,
            char_count=len(full_text),
            estimated_tokens=estimated_tokens,
            source_files=source_files,
        ))

    print("=" * 78)
    print("PREFLIGHT: dimensione del contesto intero per scenario (prima di ogni chiamata Claude)")
    print("-" * 78)
    for r in report:
        flag = " <-- nota anomalmente grande" if r["char_count"] > NOTICE_CHAR_THRESHOLD else ""
        print(f"  {r['event_code']}: {r['char_count']:,} caratteri (~{r['estimated_tokens']:,} token stimati), "
              f"file: {r['source_files']}{flag}")
    max_entry = max(report, key=lambda r: r["estimated_tokens"])
    print(f"  Massimo osservato: {max_entry['event_code']} (~{max_entry['estimated_tokens']:,} token stimati)")
    print(f"  Budget prudenziale per singola chiamata: {HARD_STOP_TOKEN_BUDGET:,} token stimati")
    print("-" * 78)

    over_budget = [r for r in report if r["estimated_tokens"] > HARD_STOP_TOKEN_BUDGET]
    if over_budget:
        print("STOP: uno o piu' scenari superano il budget di contesto prudenziale.")
        print("Nessuna chiamata a Claude e' stata effettuata. Scenari oltre budget:")
        for r in over_budget:
            print(f"  - {r['event_code']}: ~{r['estimated_tokens']:,} token stimati")
        raise SystemExit(
            "Interrotto prima di iniziare: decidi esplicitamente come procedere "
            "(es. modello a contesto piu' ampio, o escludere questi scenari) "
            "invece di troncare silenziosamente."
        )

    print("OK: tutti gli scenari rientrano nel budget prudenziale. Procedo.")
    print()
    return report


def collect_full_context_condition(gt: dict) -> dict:
    event_code = gt["eventCode"]
    record = load_patient_event_record(event_code=event_code)
    structured_values = build_structured_values(record)
    department = structured_values["department"]
    patient_id = structured_values["patient_id"]
    event_id = structured_values["event_id"]
    adt_status = structured_values.get("adt_status")

    template_info = load_structured_discharge_template_info(department)
    template_json = template_info["template"]

    full_text, source_files = full_note_text_for_event(patient_id, event_id)
    structured_context = _narrative_structured_context(structured_values)

    fallback_before = len(base_eval._claude_watcher.fallback_events)

    synthesis_by_section: dict[str, dict] = {}
    sections_for_eval: list[dict] = []
    for section_key in SECTIONS:
        title, generation_mode = _section_title_and_mode(template_json, adt_status, section_key)
        content = synthesize_narrative_section(
            section_key,
            title,
            structured_context,
            full_text,
            generation_mode=generation_mode,
        )
        synthesis_by_section[section_key] = dict(
            title=title,
            generation_mode=generation_mode,
            content=content,
        )
        sections_for_eval.append(dict(key=section_key, content=content, source="full_context_experiment"))

    fallback_after = len(base_eval._claude_watcher.fallback_events)
    new_fallback_events = base_eval._claude_watcher.fallback_events[fallback_before:fallback_after]

    for section_key in SECTIONS:
        per_fact = []
        for r in base_eval.evaluate_key_facts(gt, department, sections_for_eval):
            if not r.field.startswith(f"{section_key}["):
                continue
            per_fact.append(dict(fact=r.expected, outcome=r.outcome, note=r.note))
        synthesis_by_section[section_key]["per_fact"] = per_fact

    return dict(
        event_code=event_code,
        department=department,
        patient_id=patient_id,
        event_id=event_id,
        context_source_files=source_files,
        context_char_count=len(full_text),
        context_estimated_tokens=_estimate_tokens(full_text),
        full_context_text=full_text,
        synthesis=synthesis_by_section,
        fallback_events=new_fallback_events,
    )


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    base_eval._verify_anthropic_key_live()

    gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]

    only_code = None
    if len(sys.argv) > 1 and sys.argv[1] == "--only" and len(sys.argv) > 2:
        only_code = sys.argv[2]
    elif len(sys.argv) > 1 and sys.argv[1] == "--smoke-test":
        only_code = gt_docs[0]["eventCode"]

    if only_code:
        gt_docs = [gt for gt in gt_docs if gt["eventCode"] == only_code]
        if not gt_docs:
            raise SystemExit(f"Nessuno scenario trovato con eventCode={only_code!r}.")

    print(f"Scenari caricati: {len(gt_docs)}")
    print("Condizione: TESTO INTERO delle note cliniche (nessun chunking/scoring/soglia) "
          "+ prompt di sintesi di PRODUZIONE, invariato.")
    print()

    preflight_context_budget_check(gt_docs)

    output = dict(generated_at=time.strftime("%Y-%m-%dT%H:%M:%S"), scenarios=[])
    key_facts_cat = base_eval.Category(name="Fatti chiave — CONTESTO INTERO — scenari in questa run")

    for gt in gt_docs:
        event_code = gt["eventCode"]
        print(f"[{event_code}] avvio...", flush=True)
        entry = collect_full_context_condition(gt)
        output["scenarios"].append(entry)
        for section_key in SECTIONS:
            for pf in entry["synthesis"][section_key]["per_fact"]:
                key_facts_cat.add(base_eval.FieldResult(
                    scenario=event_code,
                    department=entry["department"],
                    field=f"{section_key}[{pf['fact']}]",
                    outcome=pf["outcome"],
                    expected=pf["fact"],
                    actual=entry["synthesis"][section_key]["content"],
                    note=pf["note"],
                ))
        print(f"[{event_code}] completato "
              f"(contesto: {entry['context_char_count']:,} caratteri, "
              f"file: {entry['context_source_files']}).", flush=True)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    total_fallback = sum(len(s["fallback_events"]) for s in output["scenarios"])
    print("=" * 78)
    if total_fallback:
        print(f"ATTENZIONE: {total_fallback} fallback rule-based rilevati durante la run.")
        for s in output["scenarios"]:
            for msg in s["fallback_events"]:
                print(f"  [{s['event_code']}] {msg}")
    else:
        print("Nessun fallback rule-based rilevato: tutte le sintesi hanno usato Claude reale (contesto intero).")
    print()

    print("=" * 78)
    print("OUTPUT COMPLETO PER SCENARIO (testo generato + note fornite come contesto)")
    print("=" * 78)
    for s in output["scenarios"]:
        print(f"### {s['event_code']} ({s['department']}) — patient_id={s['patient_id']} event_id={s['event_id']}")
        print(f"File nota/e usati come contesto: {s['context_source_files']}")
        print(f"Dimensione contesto: {s['context_char_count']:,} caratteri (~{s['context_estimated_tokens']:,} token stimati)")
        print()
        print("--- NOTE FORNITE COME CONTESTO (testo intero, invariato) ---")
        print(s["full_context_text"])
        print()
        for section_key in SECTIONS:
            sec = s["synthesis"][section_key]
            print(f"--- {section_key} (titolo: {sec['title']!r}, generation_mode: {sec['generation_mode']!r}) ---")
            print(sec["content"])
            print("Fatti chiave:")
            for pf in sec["per_fact"]:
                print(f"    [{pf['outcome']}] {pf['fact']}")
            print()
        print("=" * 78)

    if len(output["scenarios"]) > 1:
        print("=" * 78)
        base_eval.print_category_report(key_facts_cat, show_details=False)

        print("=" * 78)
        print("CONFRONTO A QUATTRO CONDIZIONI (stessa metodologia: CORRETTO/SBAGLIATO per fatto chiave)")
        print("=" * 78)
        for section_key in SECTIONS:
            section_results = [r for r in key_facts_cat.results if r.field.startswith(f"{section_key}[")]
            correct = sum(1 for r in section_results if r.outcome == "CORRETTO")
            wrong = sum(1 for r in section_results if r.outcome == "SBAGLIATO")
            evaluable = correct + wrong
            acc = correct / evaluable if evaluable else 0.0
            kw = KEYWORD_BASELINE[section_key]
            sem = SEMANTIC_PRODUCTION_PROMPT_BASELINE[section_key]
            dense = DENSE_PROMPT_BASELINE[section_key]
            print(f"{section_key}")
            print(f"  Parole chiave (baseline):              {kw['correct']}/{kw['total']} ({kw['accuracy']:.1%})")
            print(f"  Semantico, prompt produzione:           {sem['correct']}/{sem['total']} ({sem['accuracy']:.1%})")
            print(f"  Semantico, prompt DENSO:                {dense['correct']}/{dense['total']} ({dense['accuracy']:.1%})")
            print(f"  CONTESTO INTERO, prompt produzione:     {correct}/{evaluable} ({acc:.1%})")
            print()

    print(f"Dati grezzi completi salvati in: {OUT_PATH}")


if __name__ == "__main__":
    main()
