"""Confronto automatico tra l'estrazione RAG/numerica da testo libero (note
cliniche) e i ground_truth_narrative.json dei 15 scenari in data/eval_scenarios/.

Uso: python scripts/evaluate_narrative_extraction.py

ATTENZIONE - questo e' un esperimento diverso da scripts/evaluate_discharge_scenarios.py
--------------------------------------------------------------------------------
evaluate_discharge_scenarios.py misura il RENDERING di dati gia' strutturati
(therapies.json / discharge_structured_mock_data.json, travasati dal ground
truth stesso): un test di "plumbing", tautologico per costruzione.

Questo script misura invece l'ESTRAZIONE da testo libero: RAG a livello di
campo (performed_exams.ecg/echocardiogram, blood_tests.*), sintesi narrativa
guidata da evidenza (reason_for_admission, clinical_course) e selezione
temporale dell'evidenza per prognosis/clinical_status. E' il test che ha senso
statisticamente, perche' il sistema non ha mai visto il ground truth: deve
leggerlo dalle note. I due numeri di accuratezza non vanno mediati insieme.

Richiede ANTHROPIC_API_KEY valida in .env (caricata automaticamente qui sotto
via load_dotenv()) per la sintesi narrativa Claude reale; lo script verifica
la chiave con una chiamata live prima di iniziare e si interrompe se fallisce,
e traccia esplicitamente eventuali sezioni ricadute sul fallback rule-based
durante la run (vedi _ClaudeFallbackWatcher piu' sotto).

Metodologia
-----------
Stessa classificazione a tre esiti di evaluate_discharge_scenarios.py:
CORRETTO / SBAGLIATO / NON_APPLICABILE (accuratezza = CORRETTO/(CORRETTO+SBAGLIATO)).

  - performed_exams (ecg, echocardiogram): esiste solo nel template UTIC.
    Confronto per contenimento normalizzato (accenti/maiuscole ignorati) del
    valore atteso nel testo estratto dal campo (il sistema concatena gli
    estratti di nota pertinenti, non produce una stringa identica).
  - blood_tests (hemoglobin, pro_bnp_admission, pro_bnp_discharge,
    creatinine_discharge): esiste solo nel template UTIC.
  - reason_for_admission / clinical_course: esistono in tutti e tre i
    template. Confrontati per PRESENZA dei fatti chiave (non corrispondenza
    esatta), come richiesto: ogni fatto atteso deve comparire (in forma
    normalizzata) nel testo della sezione generata.
  - Distanza in giorni tra la data dell'evidenza selezionata per
    prognosis/clinical_status e la vera discharge_date/dateEnd: riportata per
    tutti gli scenari in cui la sezione passa dal retrieval RAG. Per gli
    scenari deceduto la sezione e' cortocircuitata dalla consistency-check
    verso l'istruzione di non applicabilita' per exitus (source=structured_event,
    nessun retrieval eseguito): riportato esplicitamente come N/D, non come 0.
"""

from __future__ import annotations

import glob
import json
import logging
import sys
import unicodedata
import warnings
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

sys.path.insert(0, ".")
warnings.simplefilter("ignore")

from dotenv import load_dotenv  # noqa: E402

load_dotenv()  # carica ANTHROPIC_API_KEY da .env, come fa app/main.py all'avvio del server


class _ClaudeFallbackWatcher(logging.Handler):
    """Cattura i log 'Sintesi Claude fallita' emessi da discharge_narrative_synthesizer.

    E' l'UNICO segnale affidabile per sapere se la sintesi ha usato Claude
    davvero: narrative_debug['llm_synthesis_used'] nel codice di produzione e'
    impostato a True in modo incondizionato ogni volta che synthesize_field_aware_narrative
    ritorna del testo, sia che provenga dalla chiamata Claude sia dal fallback
    rule-based interno (synthesize_narrative_section cattura l'eccezione e
    ritorna comunque testo utilizzabile) — quindi quel campo da solo NON basta
    a distinguere i due casi. Il logger.warning con questo messaggio scatta
    invece solo dentro l'except, cioe' solo quando la chiamata a Claude e'
    fallita davvero.
    """

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.fallback_events: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if "Sintesi Claude fallita" in message:
            self.fallback_events.append(message)


_claude_watcher = _ClaudeFallbackWatcher()
logging.getLogger().addHandler(_claude_watcher)
logging.getLogger().setLevel(logging.WARNING)

from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.discharge_field_evidence_builder import build_evidence_for_structured_template  # noqa: E402
from app.rag.structured_discharge_template import (  # noqa: E402
    build_sections_from_structured_template,
    load_structured_discharge_template_info,
)

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth_narrative.json"

UTIC_DEPARTMENT = "UTIC Ragusa"
PROGNOSIS_SECTION_BY_DEPARTMENT = {
    "Cardiologia Ragusa": "prognosis",
    "Medicina Generale": "prognosis",
    "UTIC Ragusa": "clinical_status",
}

BLOOD_TEST_FIELD_MAP = {
    "hemoglobin": "hemoglobin",
    "pro_bnp_admission": "pro_bnp_admission",
    "pro_bnp_discharge": "pro_bnp_discharge",
    "creatinine": "creatinine_discharge",  # il template ha solo il valore "in dimissione"
}


def _norm(value: str) -> str:
    text = " ".join(str(value or "").casefold().split())
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _no_value_source(source: str) -> bool:
    return source in {"manual_required", "missing_after_search", ""}


@dataclass
class FieldResult:
    scenario: str
    department: str
    field: str
    outcome: str
    expected: str
    actual: str
    note: str = ""


@dataclass
class Category:
    name: str
    results: list[FieldResult] = field(default_factory=list)

    def add(self, result: FieldResult) -> None:
        self.results.append(result)

    def counts(self) -> dict[str, int]:
        counts = {"CORRETTO": 0, "SBAGLIATO": 0, "NON_APPLICABILE": 0}
        for r in self.results:
            counts[r.outcome] += 1
        return counts

    def accuracy(self) -> float | None:
        c = self.counts()
        evaluable = c["CORRETTO"] + c["SBAGLIATO"]
        if evaluable == 0:
            return None
        return c["CORRETTO"] / evaluable


def load_ground_truth_docs() -> list[dict]:
    return [json.loads(Path(p).read_text(encoding="utf-8")) for p in sorted(glob.glob(GROUND_TRUTH_GLOB))]


def compile_sections(event_code: str) -> tuple[dict, list[dict]]:
    record = load_patient_event_record(event_code=event_code)
    structured_values = build_structured_values(record)
    template_info = load_structured_discharge_template_info(structured_values["department"])
    field_evidence = build_evidence_for_structured_template(
        template_info["template"],
        structured_values["patient_id"],
        structured_values["event_id"],
        structured_values=structured_values,
    )
    sections = build_sections_from_structured_template(
        template_info["template"], structured_values, field_evidence=field_evidence
    )
    return structured_values, sections


def evaluate_performed_exams(gt: dict, department: str, sections: list[dict]) -> list[FieldResult]:
    scenario = gt["eventCode"]
    if department != UTIC_DEPARTMENT:
        return []
    section = next((s for s in sections if s.get("key") == "performed_exams"), None)
    if section is None:
        return []
    fields_by_key = {f["key"]: f for f in section.get("fields", [])}
    results = []
    for gt_key in ("ecg", "echocardiogram"):
        gt_field = gt["performed_exams"].get(gt_key, {})
        sys_field = fields_by_key.get(gt_key, {"value": "", "source": ""})
        actual_value = sys_field.get("value", "")
        actual_source = sys_field.get("source", "")

        if not gt_field.get("documented"):
            outcome = "NON_APPLICABILE" if _no_value_source(actual_source) else "SBAGLIATO"
            note = f"source={actual_source}" + ("" if outcome == "NON_APPLICABILE" else " (valore prodotto senza riscontro nel ground truth)")
            results.append(FieldResult(scenario, department, f"performed_exams.{gt_key}", outcome, "(non documentato)", actual_value, note))
            continue

        expected = gt_field["value"]
        match = _norm(expected) in _norm(actual_value)
        results.append(FieldResult(
            scenario, department, f"performed_exams.{gt_key}",
            "CORRETTO" if match else "SBAGLIATO",
            expected, actual_value, f"source={actual_source}",
        ))
    return results


def evaluate_blood_tests(gt: dict, department: str, sections: list[dict]) -> list[FieldResult]:
    scenario = gt["eventCode"]
    if department != UTIC_DEPARTMENT:
        return []
    section = next((s for s in sections if s.get("key") == "blood_tests"), None)
    if section is None:
        return []
    fields_by_key = {f["key"]: f for f in section.get("fields", [])}
    results = []
    for gt_key, template_key in BLOOD_TEST_FIELD_MAP.items():
        gt_field = gt["blood_tests"].get(gt_key, {})
        sys_field = fields_by_key.get(template_key, {"value": "", "source": ""})
        actual_value = sys_field.get("value", "")
        actual_source = sys_field.get("source", "")

        if not gt_field.get("documented"):
            outcome = "NON_APPLICABILE" if _no_value_source(actual_source) else "SBAGLIATO"
            note = f"source={actual_source}" + ("" if outcome == "NON_APPLICABILE" else " (valore prodotto senza riscontro nel ground truth)")
            results.append(FieldResult(scenario, department, f"blood_tests.{template_key}", outcome, "(non documentato)", actual_value, note))
            continue

        expected = gt_field.get("value_at_discharge") or gt_field.get("value", "")
        match = _norm(expected) in _norm(actual_value)
        results.append(FieldResult(
            scenario, department, f"blood_tests.{template_key}",
            "CORRETTO" if match else "SBAGLIATO",
            expected, actual_value, f"source={actual_source}",
        ))
    return results


def evaluate_key_facts(gt: dict, department: str, sections: list[dict]) -> list[FieldResult]:
    scenario = gt["eventCode"]
    results = []
    for section_key in ("reason_for_admission", "clinical_course"):
        section = next((s for s in sections if s.get("key") == section_key), None)
        content = _norm(section.get("content", "")) if section else ""
        facts = gt["key_facts"].get(section_key, [])
        for fact in facts:
            found = _norm(fact) in content
            results.append(FieldResult(
                scenario, department, f"{section_key}[{fact}]",
                "CORRETTO" if found else "SBAGLIATO",
                fact, section.get("content", "") if section else "",
                note=f"source={section.get('source') if section else 'section_missing'}",
            ))
    return results


def evaluate_evidence_date_distance(gt: dict, department: str, sections: list[dict]) -> dict:
    scenario = gt["eventCode"]
    section_key = PROGNOSIS_SECTION_BY_DEPARTMENT[department]
    section = next((s for s in sections if s.get("key") == section_key), None)
    discharge_date = datetime.fromisoformat(gt["discharge_or_end_date"])

    if gt["adt_status"] == "deceduto":
        return dict(scenario=scenario, department=department, section=section_key, applicable=False,
                     reason="exitus: sezione cortocircuitata dalla consistency-check, nessun retrieval RAG eseguito")

    debug = (section or {}).get("narrative_debug") or {}
    preview = debug.get("selected_evidence_preview") or []
    if not preview:
        return dict(scenario=scenario, department=department, section=section_key, applicable=False,
                     reason=f"nessuna evidenza selezionata (source sezione={section.get('source') if section else 'section_missing'})")

    entries = []
    for item in preview:
        date_str = item.get("date") or ""
        try:
            evidence_date = datetime.fromisoformat(date_str)
        except ValueError:
            continue
        distance_days = (discharge_date - evidence_date).total_seconds() / 86400
        entries.append(dict(
            date=date_str, tier=item.get("evidence_tier", ""),
            distance_days=round(distance_days, 2),
            preview=item.get("preview", ""),
        ))
    if not entries:
        return dict(scenario=scenario, department=department, section=section_key, applicable=False,
                     reason="evidenza selezionata priva di data valida")

    top_accepted = next((e for e in entries if e["tier"] == "accepted"), entries[0])
    return dict(
        scenario=scenario, department=department, section=section_key, applicable=True,
        discharge_date=gt["discharge_or_end_date"],
        top_entry=top_accepted, all_entries=entries,
    )


def print_category_report(category: Category, show_details: bool = True) -> None:
    counts = category.counts()
    accuracy = category.accuracy()
    print("=" * 78)
    print(f"Categoria: {category.name}")
    print("-" * 78)
    if show_details:
        for r in category.results:
            marker = {"CORRETTO": "OK ", "SBAGLIATO": "ERR", "NON_APPLICABILE": "N/A"}[r.outcome]
            print(f"  [{marker}] {r.scenario} | {r.field}")
            if r.outcome != "NON_APPLICABILE":
                print(f"        atteso  : {r.expected!r}")
                print(f"        estratto ({r.note}): {str(r.actual)[:180]!r}")
            else:
                print(f"        ({r.note})")
    print("-" * 78)
    evaluable = counts["CORRETTO"] + counts["SBAGLIATO"]
    acc_text = f"{accuracy:.1%}" if accuracy is not None else "n/d"
    print(f"  CORRETTO: {counts['CORRETTO']}  |  SBAGLIATO: {counts['SBAGLIATO']}  |  NON_APPLICABILE: {counts['NON_APPLICABILE']}")
    print(f"  Accuratezza: {acc_text} (su {evaluable} campi valutabili; {counts['NON_APPLICABILE']} esclusi come non applicabili)")
    print()


def print_evidence_date_report(entries: list[dict]) -> None:
    print("=" * 78)
    print("Distanza in giorni: evidenza selezionata per prognosis/clinical_status vs vera discharge_date")
    print("-" * 78)
    applicable = [e for e in entries if e["applicable"]]
    for e in entries:
        if not e["applicable"]:
            print(f"  {e['scenario']} ({e['department']}, sezione={e['section']}): N/D — {e['reason']}")
            continue
        top = e["top_entry"]
        print(
            f"  {e['scenario']} ({e['department']}, sezione={e['section']}): "
            f"discharge_date={e['discharge_date']} | evidenza selezionata ({top['tier']})={top['date']} "
            f"-> distanza {top['distance_days']:+.1f} giorni | \"{top['preview'][:90]}\""
        )
        if len(e["all_entries"]) > 1:
            for other in e["all_entries"]:
                if other is top:
                    continue
                print(f"        altra evidenza selezionata ({other['tier']})={other['date']} -> distanza {other['distance_days']:+.1f} giorni")
    print("-" * 78)
    if applicable:
        distances = [abs(e["top_entry"]["distance_days"]) for e in applicable]
        print(f"  Scenari con distanza misurabile: {len(applicable)}/{len(entries)}")
        print(f"  Distanza assoluta (evidenza principale): min={min(distances):.1f}g  max={max(distances):.1f}g  media={sum(distances)/len(distances):.1f}g")
        far = [e["scenario"] for e in applicable if abs(e["top_entry"]["distance_days"]) > 7]
        print(f"  Scenari con evidenza principale a >7 giorni dalla discharge_date: {far or 'nessuno'}")
    print()


def _verify_anthropic_key_live() -> None:
    """Chiamata reale minima a Claude, fuori dal flusso di valutazione, per fallire
    rumorosamente e subito se la chiave non funziona, invece di scoprirlo dopo
    15 scenari di retrieval RAG."""
    import os

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY non presente nell'ambiente dopo load_dotenv(). Controlla .env.")

    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    try:
        resp = client.messages.create(
            model="claude-sonnet-4-5-20250929",
            max_tokens=10,
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
        )
    except Exception as exc:
        raise SystemExit(f"Chiamata di verifica ad Anthropic fallita ({type(exc).__name__}: {exc}). "
                          "Interrompo: rilanciare lo script sarebbe solo un altro giro di fallback rule-based.")
    text = "".join(
        getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"
    )
    print(f"Verifica chiave Anthropic: OK (risposta live: {text!r})")
    print()


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    _verify_anthropic_key_live()

    gt_docs = load_ground_truth_docs()
    print(f"Scenari caricati da {GROUND_TRUTH_GLOB}: {len(gt_docs)}")
    print("NB: pipeline eseguita con retrieval RAG reale (field_evidence non None) E sintesi narrativa "
          "Claude reale (ANTHROPIC_API_KEY verificata sopra). narrative_debug['llm_synthesis_used'] NON e' "
          "un segnale affidabile per distinguere sintesi Claude da fallback rule-based (e' impostato a True "
          "incondizionatamente in entrambi i casi nel codice di produzione): la verifica qui sotto si basa "
          "invece sull'assenza dei log 'Sintesi Claude fallita', che scattano solo quando la chiamata a "
          "Claude solleva davvero un'eccezione.")
    print()

    performed_exams_cat = Category(name="performed_exams (ECG, Ecocardiogramma) — solo UTIC")
    blood_tests_cat = Category(name="blood_tests (Hb, ProBNP, creatinina) — solo UTIC")
    key_facts_cat = Category(name="Fatti chiave reason_for_admission + clinical_course — tutti i 15 scenari")
    evidence_date_entries = []

    for gt in gt_docs:
        record = load_patient_event_record(event_code=gt["eventCode"])
        structured_values = build_structured_values(record)
        department = structured_values["department"]
        _, sections = compile_sections(gt["eventCode"])

        for r in evaluate_performed_exams(gt, department, sections):
            performed_exams_cat.add(r)
        for r in evaluate_blood_tests(gt, department, sections):
            blood_tests_cat.add(r)
        for r in evaluate_key_facts(gt, department, sections):
            key_facts_cat.add(r)
        evidence_date_entries.append(evaluate_evidence_date_distance(gt, department, sections))

    print("=" * 78)
    print("VERIFICA: sintesi Claude reale vs fallback rule-based")
    print("-" * 78)
    if _claude_watcher.fallback_events:
        print(f"  ATTENZIONE: {len(_claude_watcher.fallback_events)} sezioni sono ricadute sul fallback "
              "rule-based durante questa run. I risultati seguenti NON sono interamente basati su sintesi "
              "Claude reale. Dettaglio:")
        for msg in _claude_watcher.fallback_events:
            print(f"    - {msg}")
    else:
        print("  Nessun fallback rule-based rilevato in nessuna sezione di nessuno dei 15 scenari: "
              "tutte le sintesi narrative hanno usato la chiamata Claude reale.")
    print()

    print_category_report(performed_exams_cat)
    print_category_report(blood_tests_cat)
    print_category_report(key_facts_cat)
    print_evidence_date_report(evidence_date_entries)

    print("=" * 78)
    print("RIEPILOGO FINALE — estrazione da testo libero (RAG/estrazione numerica)")
    print("NON confrontabile/mediabile con l'accuratezza di evaluate_discharge_scenarios.py")
    print("(quello misura il rendering di dati gia' strutturati, questo l'estrazione da testo libero)")
    print("=" * 78)
    for category in (performed_exams_cat, blood_tests_cat, key_facts_cat):
        counts = category.counts()
        accuracy = category.accuracy()
        evaluable = counts["CORRETTO"] + counts["SBAGLIATO"]
        acc_text = f"{accuracy:.1%}" if accuracy is not None else "n/d"
        print(
            f"{category.name}\n"
            f"  Corretti: {counts['CORRETTO']} | Sbagliati: {counts['SBAGLIATO']} "
            f"| Non applicabili: {counts['NON_APPLICABILE']}\n"
            f"  Accuratezza (su {evaluable} campi valutabili): {acc_text}\n"
        )
    applicable = [e for e in evidence_date_entries if e["applicable"]]
    print(f"Distanza evidenza prognosis/clinical_status vs discharge_date: {len(applicable)}/{len(evidence_date_entries)} scenari misurabili "
          f"(esclusi i {len(evidence_date_entries) - len(applicable)} scenari deceduto, dove la sezione e' cortocircuitata senza retrieval RAG)")


if __name__ == "__main__":
    main()
