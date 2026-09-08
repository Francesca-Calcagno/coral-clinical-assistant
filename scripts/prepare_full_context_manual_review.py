"""Prepara il file di lettura manuale per la correzione del match a
sottostringa letterale di evaluate_narrative_extraction.evaluate_key_facts
sui risultati dell'esperimento a contesto intero
(scripts/full_context_narrative_synthesis_experiment.py).

NON tocca alcun file di produzione ne' lo script dell'esperimento gia'
completato. NON ricalcola e NON assegna alcun verdetto CORRETTO/SBAGLIATO:
legge data/eval_scenarios/full_context_experiment_raw_data.json (dati gia'
generati) e li riorganizza in un unico Markdown leggibile per la lettura
manuale, con la stessa struttura logica gia' usata per il controllo manuale
dell'esperimento denso (vedi data/eval_scenarios/controllo_indipendente_3_scenari.md
per il precedente di questo genere di lavoro).

Tre sezioni:
  1. Tutti i casi SBAGLIATO (candidati a parafrasi non riconosciuta dal match
     a sottostringa), raggruppati per scenario, ordinati dallo scenario con
     piu' SBAGLIATO (somma delle due sezioni) a quello con meno.
  2. Campione casuale di 10 casi CORRETTO (seed fisso = 42, riproducibile),
     selezionati a rotazione tra scenari diversi per massimizzare la
     copertura, per il controllo di falsi positivi (fatto trovato per
     coincidenza in un punto non pertinente del testo).
  3. Tutti i 15 scenari x 2 sezioni per il controllo hallucination: testo
     generato + full_context_text intero fornito come contesto, con spazio
     libero per l'annotazione frase-per-frase. Il full_context_text e'
     identico per le due sezioni dello stesso scenario (stessa nota intera
     usata come contesto sia per reason_for_admission sia per
     clinical_course): per non duplicare un blocco di testo lungo due volte
     per scenario, questa sezione raggruppa le due sintesi sotto un'unica
     copia della nota, con l'ordine "15 scenari x 2 sezioni" preservato
     all'interno di ciascun blocco scenario.

In fondo al file: tabella vuota a quattro condizioni (le tre gia' fissate
da chapter7_additional_analyses.md e scripts/dense_narrative_synthesis_experiment.py,
piu' la colonna "contesto intero" da riempire a mano dopo la correzione),
cosi' c'e' un solo posto da cui copiare i numeri finali in tesi.

Uso: python scripts/prepare_full_context_manual_review.py
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, ".")

IN_PATH = Path("data/eval_scenarios/full_context_experiment_raw_data.json")
OUT_PATH = Path("data/eval_scenarios/full_context_manual_review.md")
SECTIONS = ("reason_for_admission", "clinical_course")
SAMPLE_SEED = 42
SAMPLE_SIZE = 10

# Baseline gia' fissate (non ricalcolate qui): chapter7_additional_analyses.md
# per le prime due, commit 947b069 (esperimento denso) per la terza.
KEYWORD_BASELINE = {"reason_for_admission": (20, 47), "clinical_course": (5, 45)}
SEMANTIC_PRODUCTION_BASELINE = {"reason_for_admission": (27, 47), "clinical_course": (7, 45)}
DENSE_PROMPT_BASELINE = {"reason_for_admission": (25, 47), "clinical_course": (6, 45)}


def _pct(correct: int, total: int) -> str:
    return f"{correct}/{total} ({correct / total:.1%})" if total else "n/d"


def load_scenarios() -> list[dict]:
    return json.loads(IN_PATH.read_text(encoding="utf-8"))["scenarios"]


def _verdict_block(kind: str) -> str:
    if kind == "sbagliato":
        return (
            "> Verdetto: [ ] Confermo SBAGLIATO   [ ] In realta' CORRETTO, parafrasato come: "
            "________________________________________\n"
        )
    return (
        "> Verdetto: [ ] Confermo CORRETTO   [ ] In realta' SBAGLIATO, perche': "
        "________________________________________\n"
    )


def build_section_1(scenarios: list[dict]) -> tuple[str, int, int]:
    """Ritorna (markdown, n_blocchi_scenario_sezione, n_fatti_sbagliato_totali)."""
    # Per ciascuno scenario, per ciascuna sezione, elenco dei fatti SBAGLIATO.
    per_scenario: list[dict] = []
    for s in scenarios:
        section_entries = []
        for section_key in SECTIONS:
            sec = s["synthesis"][section_key]
            wrong_facts = [pf for pf in sec["per_fact"] if pf["outcome"] == "SBAGLIATO"]
            if wrong_facts:
                section_entries.append(dict(section_key=section_key, sec=sec, wrong_facts=wrong_facts))
        total_wrong = sum(len(e["wrong_facts"]) for e in section_entries)
        if section_entries:
            per_scenario.append(dict(
                event_code=s["event_code"], department=s["department"],
                total_wrong=total_wrong, section_entries=section_entries,
            ))

    # Scenario con piu' SBAGLIATO (somma delle due sezioni) prima; a parita', ordine alfabetico.
    per_scenario.sort(key=lambda x: (-x["total_wrong"], x["event_code"]))

    lines = [
        "## Sezione 1 — Casi SBAGLIATO da ricontrollare (candidati a parafrasi)",
        "",
        "Per ciascuno scenario/sezione con almeno un fatto atteso segnato SBAGLIATO: "
        "la stringa esatta cercata da `evaluate_key_facts` (quella non trovata come sottostringa "
        "letterale normalizzata), il testo generato completo per quella sezione, e uno spazio per "
        "il tuo verdetto per ciascun fatto.",
        "",
        "Ordinato dallo scenario con piu' fatti SBAGLIATO (somma delle due sezioni) a quello con meno.",
        "",
    ]

    n_blocks = 0
    n_facts = 0
    for entry in per_scenario:
        lines.append(f"### {entry['event_code']} — {entry['department']} "
                      f"({entry['total_wrong']} fatti SBAGLIATO totali)")
        lines.append("")
        for se in entry["section_entries"]:
            n_blocks += 1
            sec = se["sec"]
            lines.append(f"#### {entry['event_code']} · {se['section_key']} "
                          f"(titolo: {sec['title']!r}, generation_mode: {sec['generation_mode']!r})")
            lines.append("")
            lines.append("**Testo generato completo:**")
            lines.append("")
            lines.append("> " + sec["content"].replace("\n", "\n> "))
            lines.append("")
            for pf in se["wrong_facts"]:
                n_facts += 1
                lines.append(f"- Fatto atteso non trovato: **\"{pf['fact']}\"**")
                lines.append("")
                lines.append(_verdict_block("sbagliato"))
                lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines), n_blocks, n_facts


def build_section_2(scenarios: list[dict]) -> tuple[str, int]:
    # Raggruppa tutti i fatti CORRETTO per scenario (event_code -> lista di (section_key, fact_dict, sec)).
    by_scenario: dict[str, list[tuple[str, dict, dict]]] = {}
    for s in scenarios:
        items = []
        for section_key in SECTIONS:
            sec = s["synthesis"][section_key]
            for pf in sec["per_fact"]:
                if pf["outcome"] == "CORRETTO":
                    items.append((section_key, pf, sec))
        if items:
            by_scenario[s["event_code"]] = items

    scenario_meta = {s["event_code"]: s["department"] for s in scenarios}

    rng = random.Random(SAMPLE_SEED)
    scenario_order = list(by_scenario.keys())
    rng.shuffle(scenario_order)
    # Copie mescolate indipendentemente per ogni scenario, cosi' l'estrazione
    # a rotazione (un elemento per scenario per giro) e' deterministica col seed.
    shuffled_pools = {code: rng.sample(items, len(items)) for code, items in by_scenario.items()}

    sample: list[tuple[str, str, dict, dict]] = []  # (event_code, section_key, fact_dict, sec)
    pointer = {code: 0 for code in scenario_order}
    while len(sample) < SAMPLE_SIZE:
        progressed = False
        for code in scenario_order:
            if len(sample) >= SAMPLE_SIZE:
                break
            pool = shuffled_pools[code]
            idx = pointer[code]
            if idx < len(pool):
                section_key, pf, sec = pool[idx]
                sample.append((code, section_key, pf, sec))
                pointer[code] += 1
                progressed = True
        if not progressed:
            break  # tutti i pool esauriti (non dovrebbe accadere con 92 fatti totali)

    lines = [
        "## Sezione 2 — Campione di controllo sui CORRETTO (falsi positivi)",
        "",
        f"Campione casuale di {len(sample)} fatti segnati CORRETTO, seed fisso = {SAMPLE_SEED} "
        "(riproducibile: rilanciando lo script si ottiene lo stesso campione), estratti a rotazione "
        "da scenari diversi per massimizzare la copertura. Serve a controllare se la stringa cercata "
        "e' stata trovata nel punto giusto del testo o per coincidenza in un contesto non pertinente.",
        "",
    ]
    for code, section_key, pf, sec in sample:
        lines.append(f"### {code} — {scenario_meta[code]} · {section_key} "
                      f"(titolo: {sec['title']!r}, generation_mode: {sec['generation_mode']!r})")
        lines.append("")
        lines.append(f"Fatto atteso trovato: **\"{pf['fact']}\"**")
        lines.append("")
        lines.append("**Testo generato completo:**")
        lines.append("")
        lines.append("> " + sec["content"].replace("\n", "\n> "))
        lines.append("")
        lines.append(_verdict_block("corretto"))
        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines), len(sample)


def build_section_3(scenarios: list[dict]) -> tuple[str, int]:
    lines = [
        "## Sezione 3 — Controllo hallucination (tutti e 30 i testi)",
        "",
        "Tutti i 15 scenari x 2 sezioni, in ordine. Il `full_context_text` (nota intera fornita come "
        "contesto) e' identico per le due sezioni dello stesso scenario, quindi e' mostrato una sola "
        "volta per scenario, seguito dal testo generato di entrambe le sezioni in ordine "
        "(reason_for_admission, poi clinical_course) — nessun dato e' stato omesso, solo non duplicato.",
        "",
        "Per ciascuna sezione: spazio libero per l'annotazione frase-per-frase "
        "(es. \"frase 1: supportata\", \"frase 2: non supportata — dove: ...\").",
        "",
    ]
    n_texts = 0
    for s in scenarios:
        lines.append(f"### {s['event_code']} — {s['department']} "
                      f"(patient_id={s['patient_id']}, event_id={s['event_id']})")
        lines.append("")
        lines.append(f"File nota/e: {s['context_source_files']} "
                      f"({s['context_char_count']:,} caratteri, ~{s['context_estimated_tokens']:,} token stimati)")
        lines.append("")
        lines.append("**Note fornite come contesto (testo intero, invariato):**")
        lines.append("")
        lines.append("```")
        lines.append(s["full_context_text"])
        lines.append("```")
        lines.append("")
        for section_key in SECTIONS:
            n_texts += 1
            sec = s["synthesis"][section_key]
            lines.append(f"#### {s['event_code']} · {section_key} "
                          f"(titolo: {sec['title']!r}, generation_mode: {sec['generation_mode']!r})")
            lines.append("")
            lines.append("**Testo generato completo:**")
            lines.append("")
            lines.append("> " + sec["content"].replace("\n", "\n> "))
            lines.append("")
            lines.append("Annotazione frase-per-frase:")
            lines.append("")
            lines.append("```")
            lines.append("")
            lines.append("")
            lines.append("")
            lines.append("")
            lines.append("")
            lines.append("```")
            lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines), n_texts


def build_final_table() -> str:
    lines = [
        "## Tabella finale corretta a mano",
        "",
        "Le prime tre colonne sono gia' fissate (non toccarle). Riempi solo la colonna "
        "\"Contesto intero\" dopo aver applicato i verdetti delle Sezioni 1 e 2 al conteggio "
        "automatico riportato da `scripts/full_context_narrative_synthesis_experiment.py` "
        "(30/47 reason_for_admission, 8/45 clinical_course prima della correzione).",
        "",
        "| Sezione | Parole chiave | Semantico, prompt produzione | Semantico, prompt denso | "
        "Contesto intero, prompt produzione (corretto a mano) |",
        "|---|---|---|---|---|",
        f"| reason_for_admission | {_pct(*KEYWORD_BASELINE['reason_for_admission'])} | "
        f"{_pct(*SEMANTIC_PRODUCTION_BASELINE['reason_for_admission'])} | "
        f"{_pct(*DENSE_PROMPT_BASELINE['reason_for_admission'])} | ___/47 (___%) |",
        f"| clinical_course | {_pct(*KEYWORD_BASELINE['clinical_course'])} | "
        f"{_pct(*SEMANTIC_PRODUCTION_BASELINE['clinical_course'])} | "
        f"{_pct(*DENSE_PROMPT_BASELINE['clinical_course'])} | ___/45 (___%) |",
        "| **Combinato** | "
        f"**{_pct(sum(v[0] for v in KEYWORD_BASELINE.values()), sum(v[1] for v in KEYWORD_BASELINE.values()))}** | "
        f"**{_pct(sum(v[0] for v in SEMANTIC_PRODUCTION_BASELINE.values()), sum(v[1] for v in SEMANTIC_PRODUCTION_BASELINE.values()))}** | "
        f"**{_pct(sum(v[0] for v in DENSE_PROMPT_BASELINE.values()), sum(v[1] for v in DENSE_PROMPT_BASELINE.values()))}** | "
        "**___/92 (___%)** |",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    scenarios = load_scenarios()

    section1_md, n_blocks_s1, n_facts_s1 = build_section_1(scenarios)
    section2_md, n_sampled_s2 = build_section_2(scenarios)
    section3_md, n_texts_s3 = build_section_3(scenarios)
    final_table_md = build_final_table()

    header = [
        "# Lettura manuale — esperimento a contesto intero",
        "",
        "Generato da `scripts/prepare_full_context_manual_review.py` a partire da "
        "`data/eval_scenarios/full_context_experiment_raw_data.json`. Nessun verdetto CORRETTO/SBAGLIATO "
        "e' stato calcolato o modificato qui: questo file riorganizza solo i dati gia' esistenti per la "
        "lettura manuale, con lo stesso rigore gia' usato per l'esperimento denso "
        "(vedi `scripts/dense_narrative_synthesis_experiment.py`).",
        "",
        "Contesto: il match di `evaluate_narrative_extraction.evaluate_key_facts` e' a sottostringa "
        "letterale normalizzata (accenti/maiuscole ignorati), non semantico. Un controllo pilota su "
        "GSO_2023006654 ha mostrato fatti presenti nel testo ma parafrasati, quindi segnati SBAGLIATO "
        "per errore di metodo — da qui la necessita' di questa lettura manuale su tutti i 15 scenari.",
        "",
        "---",
        "",
    ]

    Path(OUT_PATH).write_text(
        "\n".join(header) + "\n" + section1_md + "\n" + section2_md + "\n" + section3_md + "\n" + final_table_md,
        encoding="utf-8",
    )

    print(f"Scritto: {OUT_PATH}")
    print()
    print("Conteggio dei casi per sezione:")
    print(f"  Sezione 1 (SBAGLIATO da ricontrollare): {n_blocks_s1} blocchi scenario/sezione, "
          f"{n_facts_s1} fatti singoli da verificare.")
    print(f"  Sezione 2 (campione CORRETTO, seed={SAMPLE_SEED}): {n_sampled_s2} fatti campionati.")
    print(f"  Sezione 3 (controllo hallucination): {n_texts_s3} testi (15 scenari x 2 sezioni).")


if __name__ == "__main__":
    main()
