"""Metriche automatiche (FASE 3, 5 parziale, 6, 7) calcolate sui dati grezzi
salvati da scripts/chapter7_data_collection.py in
data/eval_scenarios/chapter7_raw_data.json.

Le fasi 2 e 4 (precision/F1 di estrazione e hallucination rate sul testo
generato) richiedono lettura e giudizio qualitativo frase per frase, non sono
calcolate qui: vengono fatte come annotazione manuale separata sui testi
completi salvati nello stesso file grezzo.

Uso: python scripts/chapter7_stats_analysis.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")

import numpy as np  # noqa: E402
from scipy import stats  # noqa: E402

RAW_PATH = Path("data/eval_scenarios/chapter7_raw_data.json")
SECTIONS = ("reason_for_admission", "clinical_course")
METHODS = ("keyword", "semantic")


def load_raw() -> dict:
    return json.loads(RAW_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- FASE 3 ---

def retrieval_report(data: dict) -> None:
    print("=" * 90)
    print("FASE 3 — Metriche di retrieval (oltre a recall@5)")
    print("=" * 90)
    for method in METHODS:
        rows = []
        for scenario in data["scenarios"]:
            for section in SECTIONS:
                r = scenario[method]["retrieval"][section]
                if r["applicable"]:
                    rows.append(r)
        n = len(rows)
        if n == 0:
            print(f"{method}: nessun caso applicabile.")
            continue
        precision = sum(r["precision_at_5"] for r in rows) / n
        recall_found = sum(r["n_relevant_returned"] for r in rows)
        recall_total = sum(r["relevant_total"] for r in rows)
        recall_micro = recall_found / recall_total if recall_total else 0.0
        recall_macro = sum(r["recall_at_5"] for r in rows) / n
        f1_macro = sum(r["f1_at_5"] for r in rows) / n
        mrr = sum(r["reciprocal_rank"] for r in rows) / n
        ndcg = sum(r["ndcg_at_5"] for r in rows) / n
        na = sum(1 for s in data["scenarios"] for sec in SECTIONS if not s[method]["retrieval"][sec]["applicable"])
        print(f"\n{method} (n={n} scenario/sezione applicabili, {na} N/D esclusi)")
        print(f"  Precision@5 (media per-query): {precision:.1%}")
        print(f"  Recall@5 (micro, coerente con quanto gia' riportato):  {recall_micro:.1%}  ({recall_found}/{recall_total})")
        print(f"  Recall@5 (macro, media per-query): {recall_macro:.1%}")
        print(f"  F1@5 (media per-query): {f1_macro:.1%}")
        print(f"  MRR: {mrr:.3f}")
        print(f"  nDCG@5: {ndcg:.3f}")
    print()


# ------------------------------------------------------- FASE 5 (parziale) -

def calibration_report(data: dict) -> None:
    print("=" * 90)
    print("FASE 5 — Calibrazione confidence vs correttezza (statistica descrittiva)")
    print("=" * 90)
    print("NB: per le sezioni narrative la confidence e' un valore FISSO per source")
    print("(vedi _review_metadata in structured_discharge_template.py: es. source=rag -> 0.6,")
    print("source=mixed -> 0.75 sempre, indipendentemente dal singolo caso), non una stima")
    print("continua caso per caso. Il confronto sotto e quindi tra bucket discreti di")
    print("confidence, non una vera correlazione punto-per-punto: lo riporto comunque perche'")
    print("e' cio' che il sistema espone davvero, ma va letto con questo limite in mente.\n")

    def _bucket_report(name: str, pairs: list[tuple[float, str]]) -> None:
        correct = [c for c, o in pairs if o == "CORRETTO" and c is not None]
        wrong = [c for c, o in pairs if o == "SBAGLIATO" and c is not None]
        print(f"-- {name} -- (n_corretto={len(correct)}, n_sbagliato={len(wrong)})")
        if correct:
            print(f"   confidence media CORRETTO:  {sum(correct)/len(correct):.3f}")
        if wrong:
            print(f"   confidence media SBAGLIATO: {sum(wrong)/len(wrong):.3f}")
        if len(correct) >= 5 and len(wrong) >= 5:
            u_stat, p_value = stats.mannwhitneyu(correct, wrong, alternative="two-sided")
            print(f"   Mann-Whitney U (campione honestamente sufficiente, n>=5 per gruppo): U={u_stat:.1f} p={p_value:.4f}")
        else:
            print("   Nessun test statistico: campione troppo piccolo (n<5 in almeno un gruppo) per essere onestamente significativo.")
        print()

    struct_by_cat: dict[str, list[tuple[float, str]]] = {}
    for entry in data.get("structured_calibration", []):
        struct_by_cat.setdefault(entry["category"], []).append((entry["confidence"], entry["outcome"]))
    for cat, pairs in struct_by_cat.items():
        _bucket_report(cat, pairs)

    for method in METHODS:
        pairs = []
        for scenario in data["scenarios"]:
            for section in SECTIONS:
                syn = scenario[method]["synthesis"][section]
                confidence = syn.get("confidence")
                for fact in syn["per_fact"]:
                    if fact["outcome"] in ("CORRETTO", "SBAGLIATO"):
                        pairs.append((confidence, fact["outcome"]))
        _bucket_report(f"narrativo — {method}", pairs)


# ------------------------------------------------------------- FASE 6 ------

def _mcnemar_exact(b: int, c: int) -> float:
    """p-value esatto (binomiale) sui casi discordanti, come da definizione
    classica del test di McNemar. Nessuna dipendenza da statsmodels."""
    n = b + c
    if n == 0:
        return 1.0
    return float(stats.binomtest(min(b, c), n, 0.5, alternative="two-sided").pvalue)


def _paired_bootstrap(a: np.ndarray, b: np.ndarray, n_boot: int = 10000, seed: int = 42) -> tuple[float, float, float]:
    """Bootstrap sulla differenza media appaiata b-a. Ritorna (diff osservata,
    IC 95% basso, IC 95% alto)."""
    rng = np.random.default_rng(seed)
    diff = b - a
    observed = float(diff.mean())
    n = len(diff)
    boot_means = np.empty(n_boot)
    for i in range(n_boot):
        sample = rng.choice(diff, size=n, replace=True)
        boot_means[i] = sample.mean()
    lo, hi = np.percentile(boot_means, [2.5, 97.5])
    return observed, float(lo), float(hi)


def paired_tests_report(data: dict) -> None:
    print("=" * 90)
    print("FASE 6 — Test statistico appaiato: parole chiave vs semantico (15 scenari)")
    print("=" * 90)

    # --- per-fatto: McNemar --------------------------------------------
    kw_outcomes: list[str] = []
    sem_outcomes: list[str] = []
    for scenario in data["scenarios"]:
        for section in SECTIONS:
            kw_facts = {f["fact"]: f["outcome"] for f in scenario["keyword"]["synthesis"][section]["per_fact"]}
            sem_facts = {f["fact"]: f["outcome"] for f in scenario["semantic"]["synthesis"][section]["per_fact"]}
            for fact_text, kw_outcome in kw_facts.items():
                sem_outcome = sem_facts.get(fact_text)
                if sem_outcome is None:
                    continue
                if kw_outcome not in ("CORRETTO", "SBAGLIATO") or sem_outcome not in ("CORRETTO", "SBAGLIATO"):
                    continue
                kw_outcomes.append(kw_outcome)
                sem_outcomes.append(sem_outcome)

    n_pairs = len(kw_outcomes)
    both_correct = sum(1 for k, s in zip(kw_outcomes, sem_outcomes) if k == "CORRETTO" and s == "CORRETTO")
    both_wrong = sum(1 for k, s in zip(kw_outcomes, sem_outcomes) if k == "SBAGLIATO" and s == "SBAGLIATO")
    kw_only = sum(1 for k, s in zip(kw_outcomes, sem_outcomes) if k == "CORRETTO" and s == "SBAGLIATO")
    sem_only = sum(1 for k, s in zip(kw_outcomes, sem_outcomes) if k == "SBAGLIATO" and s == "CORRETTO")
    print(f"\nPer-fatto (n={n_pairs} fatti appaiati, reason_for_admission + clinical_course):")
    print(f"  entrambi corretti: {both_correct} | entrambi sbagliati: {both_wrong}")
    print(f"  corretto SOLO parole chiave: {kw_only} | corretto SOLO semantico: {sem_only}")
    if kw_only + sem_only == 0:
        print("  McNemar: non applicabile, nessuna coppia discordante.")
    else:
        p_value = _mcnemar_exact(kw_only, sem_only)
        significant = "SI" if p_value < 0.05 else "NO"
        print(f"  McNemar esatto (binomiale su {kw_only + sem_only} coppie discordanti): p={p_value:.4f} (significativo a 0.05: {significant})")
    print()

    # --- recall@5: bootstrap appaiato -----------------------------------
    kw_recalls = []
    sem_recalls = []
    for scenario in data["scenarios"]:
        for section in SECTIONS:
            kw_r = scenario["keyword"]["retrieval"][section]
            sem_r = scenario["semantic"]["retrieval"][section]
            if kw_r["applicable"] and sem_r["applicable"]:
                kw_recalls.append(kw_r["recall_at_5"])
                sem_recalls.append(sem_r["recall_at_5"])
    if kw_recalls:
        kw_arr, sem_arr = np.array(kw_recalls), np.array(sem_recalls)
        observed, lo, hi = _paired_bootstrap(kw_arr, sem_arr)
        print(f"Recall@5 (n={len(kw_recalls)} scenario/sezione appaiati e applicabili in entrambe le condizioni):")
        print(f"  parole chiave: media={kw_arr.mean():.1%} | semantico: media={sem_arr.mean():.1%}")
        print(f"  differenza osservata (semantico - parole chiave): {observed:+.1%}")
        print(f"  IC 95% bootstrap (10000 resample): [{lo:+.1%}, {hi:+.1%}]")
        significant = "SI" if (lo > 0 or hi < 0) else "NO"
        print(f"  IC esclude lo zero (significativo a 0.05, equivalente a due code): {significant}")
    else:
        print("Recall@5: nessuna coppia scenario/sezione applicabile in entrambe le condizioni.")
    print()


# ------------------------------------------------------------- FASE 7 ------

def timing_report(data: dict) -> None:
    print("=" * 90)
    print("FASE 7 — Tempo di esecuzione del retrieval (parole chiave vs semantico)")
    print("=" * 90)
    for method in METHODS:
        per_scenario_totals = []
        for scenario in data["scenarios"]:
            total = sum(scenario[method]["retrieval_time_seconds"].values())
            per_scenario_totals.append(total)
        mean_s = sum(per_scenario_totals) / len(per_scenario_totals)
        print(f"{method}: media {mean_s:.3f}s per scenario (somma delle {len(SECTIONS)} sezioni misurate)")
    print()
    print("NB: gli embedding dei chunk sono stati calcolati e messi in cache in run")
    print("precedenti di questo esperimento (.cache/semantic_retrieval_experiment_embeddings.pkl).")
    print("Il tempo 'semantico' misurato qui riflette quindi query encoding + ranking su")
    print("embedding gia' pronti, non il costo one-off di embedding dell'intero corpus.")
    print()


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    data = load_raw()
    print(f"Dati grezzi caricati da {RAW_PATH} ({len(data['scenarios'])} scenari)\n")

    total_fallback = sum(
        len(s[m]["fallback_events"]) for s in data["scenarios"] for m in METHODS
    )
    if total_fallback:
        print(f"ATTENZIONE: {total_fallback} fallback rule-based residui nei dati grezzi. Le fasi sotto includono questi casi.\n")
    else:
        print("Nessun fallback rule-based nei dati grezzi: tutte le sintesi hanno usato Claude reale.\n")

    retrieval_report(data)
    calibration_report(data)
    paired_tests_report(data)
    timing_report(data)


if __name__ == "__main__":
    main()
