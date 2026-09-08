"""Esperimento isolato: prompt di sintesi PIU' DENSO sulle stesse evidenze del
retrieval semantico gia' validato, per reason_for_admission e clinical_course,
sui 15 scenari.

NON tocca app/rag/discharge_narrative_synthesizer.py (codice di produzione).
Il prompt "denso" e' definito interamente qui e viene iniettato con un
monkeypatch REVERSIBILE (context manager) sull'unica funzione che costruisce
il testo del prompt per Claude, discharge_narrative_synthesizer.build_narrative_section_llm_prompt.
Tutto il resto della pipeline resta il codice di produzione invariato e gia'
usato da scripts/semantic_narrative_synthesis_experiment.py:
  - stesso retrieval semantico (stessa cache di embedding, stesse query per
    target di app/rag/discharge_field_queries.py) via
    semantic_narrative_synthesis_experiment.compile_sections_semantic();
  - stessa logica di selezione/accettazione delle evidenze
    (app/rag/structured_discharge_template.py, non toccato);
  - stessa chiamata a Claude (_call_claude_text, stesso modello, stesso client);
  - stesso post-processing/sanificazione dell'output
    (_postprocess_narrative_style e affini, non toccato) — quindi se lo stile
    denso viene "smontato" dal post-processing pensato per prosa fluida, lo si
    vede nei risultati invece di essere nascosto da una pipeline su misura.
  - stesso vincolo di lunghezza (sentence_range) gia' in produzione:
    short_narrative -> "1-3" frasi, extended_narrative -> "4-8" frasi, invariato.

Cambia SOLO l'istruzione data a Claude nel prompt:
  1. Vietate le frasi di raccordo generiche/di chiusura standard
     ("il quadro clinico ha richiesto...", "il ricovero e' pertanto
     correlato a..."): si va dritti al fatto clinico.
  2. Massima densita' di fatti clinici specifici per frase (sintomi di
     presentazione, reperti diagnostici, diagnosi), anche quelli che non si
     incastrano naturalmente in una frase scorrevole.
  3. Vietato aggiungere dettagli, interpretazioni o termini clinici non
     esplicitamente presenti nel testo delle evidenze fornite, anche se
     clinicamente plausibili (es. non scrivere "sepsi" se il testo non usa
     quella parola).

Rilancia sugli stessi 15 scenari la stessa valutazione a fatti chiave gia'
usata (evaluate_narrative_extraction.evaluate_key_facts, CORRETTO/SBAGLIATO)
e stampa un confronto a tre condizioni:
  parole chiave (baseline gia' misurata) / semantico prompt produzione
  (baseline gia' misurata) / semantico prompt denso (questo run).

Salva i dati grezzi completi in
data/eval_scenarios/dense_prompt_experiment_raw_data.json (file nuovo,
NON sovrascrive chapter7_raw_data.json) per il controllo di hallucination
rate successivo (stessa metodologia della FASE 4: confronto manuale
frase-per-frase contro l'unione di (a) top-5 gia' persistito in
chapter7_raw_data.json per la condizione semantica e (b)
narrative_debug.accepted_evidence_preview di QUESTO run).

Uso: python scripts/dense_narrative_synthesis_experiment.py [--smoke-test]
"""

from __future__ import annotations

import contextlib
import glob
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "scripts")

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import app.rag.discharge_narrative_synthesizer as dns  # noqa: E402
import evaluate_narrative_extraction as base_eval  # noqa: E402
import semantic_narrative_synthesis_experiment as sem_eval  # noqa: E402

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"
SECTIONS = ("reason_for_admission", "clinical_course")
OUT_PATH = Path("data/eval_scenarios/dense_prompt_experiment_raw_data.json")

# Numeri di riferimento gia' misurati (chapter7_additional_analyses.md,
# "nuova run pulita, per-fatto"). Riportati qui solo per il confronto a tre
# condizioni stampato a fine run: NON ricalcolati da questo script.
KEYWORD_BASELINE = {
    "reason_for_admission": dict(correct=20, total=47, accuracy=20 / 47),
    "clinical_course": dict(correct=5, total=45, accuracy=5 / 45),
}
SEMANTIC_PRODUCTION_PROMPT_BASELINE = {
    "reason_for_admission": dict(correct=27, total=47, accuracy=27 / 47),
    "clinical_course": dict(correct=7, total=45, accuracy=7 / 45),
}


def build_dense_narrative_section_llm_prompt(
    section_key: str,
    section_title: str,
    generation_mode: str | None,
    structured_values: dict[str, str],
    accepted_evidence: str,
) -> str:
    """Stessa firma, stesso ruolo/blocco strutturato/evidenza accettata e
    stesso sentence_range della funzione di produzione
    (discharge_narrative_synthesizer.build_narrative_section_llm_prompt).
    Cambiano solo le istruzioni di stile e i vincoli anti-invenzione."""
    role = dns._section_role(section_key, section_title, generation_mode)
    structured_block = dns._safe_structured_block(structured_values)
    sentence_range = "2-5"
    if generation_mode == "short_narrative":
        sentence_range = "1-3"
    elif generation_mode == "extended_narrative":
        sentence_range = "4-8"

    return f"""Sei un medico che redige una lettera di dimissione ospedaliera.

Titolo della sezione:
{section_title}

Ruolo clinico della sezione:
{role}

Dati strutturati sicuri:
{structured_block}

Chunk RAG accettati, gia filtrati e patient/event scoped:
{accepted_evidence.strip() or dns.MISSING_NARRATIVE}

Vincoli obbligatori:
- Usa solo dati strutturati sicuri e chunk RAG accettati.
- Non inventare diagnosi, eventi, procedure, terapie, date, follow-up o raccomandazioni.
- Non aggiungere alcun dettaglio, interpretazione o termine clinico che non sia esplicitamente presente nel testo dei chunk RAG o nei dati strutturati, anche se clinicamente plausibile o probabile (esempio: non scrivere "sepsi" se il testo fornito parla solo di infezione senza usare quella parola).
- Non prescrivere e non aggiungere follow-up se la sezione non lo richiede esplicitamente.
- Non copiare testo grezzo dai chunk parola per parola: riformula, ma senza aggiungere contenuto nuovo rispetto a quanto fornito.
- Non usare abbreviazioni colloquiali o di diario come "pz".
- Non mostrare metadata, JSON, score, source_file, entry_index o intestazioni tecniche.
- Non ripetere la label della sezione o label diagnostiche come "ECG: ECG:".
- Se le evidenze non sono sufficienti per questa sezione, rispondi esattamente: "{dns.MISSING_NARRATIVE}".

Stile di scrittura richiesto per questa sezione (denso, non discorsivo):
- Non usare frasi di raccordo generiche o di chiusura standard tipo "il quadro clinico ha richiesto...", "il ricovero e' pertanto correlato a...", "cio' ha reso necessario...": vai direttamente al fatto clinico, senza premesse.
- Ogni frase deve contenere il massimo numero di fatti clinici specifici possibile (sintomi di presentazione, reperti diagnostici, valori, diagnosi, procedure), con la minor quantita' possibile di parole di collegamento.
- Includi OGNI fatto clinico rilevante presente nei chunk forniti (sintomi di presentazione, reperti diagnostici, diagnosi), anche quando non si incastra naturalmente in una frase scorrevole: preferisci una frase piu' densa a un fatto omesso.

Richiesta:
Produci {sentence_range} frasi dense di fatti clinici specifici, coerenti con la sezione e con lo stile sopra descritto. Restituisci solo il testo finale della sezione."""


@contextlib.contextmanager
def dense_prompt_patch():
    original = dns.build_narrative_section_llm_prompt
    dns.build_narrative_section_llm_prompt = build_dense_narrative_section_llm_prompt
    try:
        yield
    finally:
        dns.build_narrative_section_llm_prompt = original


def _section_dict(sections: list[dict], section_key: str) -> dict:
    return next((s for s in sections if s.get("key") == section_key), {}) or {}


def _per_fact_results(gt: dict, department: str, sections: list[dict], section_key: str) -> list[dict]:
    results = []
    for r in base_eval.evaluate_key_facts(gt, department, sections):
        if not r.field.startswith(f"{section_key}["):
            continue
        results.append(dict(fact=r.expected, outcome=r.outcome, note=r.note))
    return results


def collect_dense_condition(gt: dict) -> dict:
    fallback_before = len(base_eval._claude_watcher.fallback_events)
    with dense_prompt_patch():
        structured_values, sections = sem_eval.compile_sections_semantic(gt["eventCode"])
    fallback_after = len(base_eval._claude_watcher.fallback_events)
    new_fallback_events = base_eval._claude_watcher.fallback_events[fallback_before:fallback_after]

    department = structured_values["department"]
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
    return dict(department=department, synthesis=synthesis_by_section, fallback_events=new_fallback_events)


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    base_eval._verify_anthropic_key_live()

    gt_docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]
    if len(sys.argv) > 1 and sys.argv[1] == "--smoke-test":
        gt_docs = gt_docs[:1]
    print(f"Scenari caricati: {len(gt_docs)}")
    print("Condizione: retrieval SEMANTICO invariato + prompt di sintesi DENSO (sperimentale, solo in questo script).")
    print()

    output = dict(generated_at=time.strftime("%Y-%m-%dT%H:%M:%S"), scenarios=[])
    key_facts_cat = base_eval.Category(name="Fatti chiave — semantico + prompt DENSO — tutti i 15 scenari")

    for gt in gt_docs:
        event_code = gt["eventCode"]
        print(f"[{event_code}] avvio...", flush=True)
        entry = collect_dense_condition(gt)
        entry["event_code"] = event_code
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
        print(f"[{event_code}] completato.", flush=True)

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
        print("Nessun fallback rule-based rilevato: tutte le sintesi hanno usato Claude reale (prompt denso).")
    print()

    print("=" * 78)
    print("ESEMPI DI TESTO GENERATO (prompt denso) — da leggere PRIMA del conteggio finale")
    print("=" * 78)
    sample_count = 0
    for s in output["scenarios"]:
        for section_key in SECTIONS:
            content = s["synthesis"][section_key]["content"]
            if content and content != dns.MISSING_NARRATIVE and sample_count < 4:
                print(f"--- {s['event_code']} | {section_key} ---")
                print(content)
                print()
                sample_count += 1
        if sample_count >= 4:
            break

    print("=" * 78)
    base_eval.print_category_report(key_facts_cat, show_details=False)

    print("=" * 78)
    print("CONFRONTO A TRE CONDIZIONI (stessa metodologia: CORRETTO/SBAGLIATO per fatto chiave)")
    print("=" * 78)
    for section_key in SECTIONS:
        section_results = [r for r in key_facts_cat.results if r.field.startswith(f"{section_key}[")]
        correct = sum(1 for r in section_results if r.outcome == "CORRETTO")
        wrong = sum(1 for r in section_results if r.outcome == "SBAGLIATO")
        evaluable = correct + wrong
        acc = correct / evaluable if evaluable else 0.0
        kw = KEYWORD_BASELINE[section_key]
        sem = SEMANTIC_PRODUCTION_PROMPT_BASELINE[section_key]
        print(f"{section_key}")
        print(f"  Parole chiave (baseline):            {kw['correct']}/{kw['total']} ({kw['accuracy']:.1%})")
        print(f"  Semantico, prompt produzione:         {sem['correct']}/{sem['total']} ({sem['accuracy']:.1%})")
        print(f"  Semantico, prompt DENSO (questo run): {correct}/{evaluable} ({acc:.1%})")
        print()

    print(f"Dati grezzi completi salvati in: {OUT_PATH}")


if __name__ == "__main__":
    main()
