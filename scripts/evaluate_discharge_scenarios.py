"""Confronto automatico tra l'output della pipeline strutturata di dimissione e
i ground_truth.json dei 15 scenari sintetici in data/eval_scenarios/.

Uso: python scripts/evaluate_discharge_scenarios.py

Metodologia
-----------
Per ciascun campo confrontato viene assegnato uno tra tre esiti:

  CORRETTO       valore estratto dal sistema == valore nel ground truth
  SBAGLIATO      valore estratto dal sistema != valore nel ground truth
  NON_APPLICABILE  il campo non e' documentato nel ground_truth.json per quello
                  scenario: in questo caso il sistema che restituisce
                  "manual_required" (o, per la terapia in caso di decesso,
                  l'istruzione di non applicabilita') e' il comportamento
                  corretto. Il campo viene escluso dal denominatore di
                  accuratezza e conteggiato a parte.

L'accuratezza di una categoria e' sempre CORRETTO / (CORRETTO + SBAGLIATO),
mai su NON_APPLICABILE.

Le due categorie sono valutate su sottoinsiemi diversi di scenari, perche' i
due template strutturati non condividono le stesse sezioni:

  - "Terapia consigliata" (chiave template recommended_therapy) esiste solo
    nei template Cardiologia e Medicina Generale (5+5 scenari). Il template
    UTIC non ha questa sezione.
  - "Fattori di rischio" (chiave template risk_factors) esiste solo nel
    template UTIC (5 scenari). I template Cardiologia/Medicina non hanno
    questa sezione.

Per la terapia, l'unita' di confronto e' il singolo farmaco atteso da ground
truth (nome + dose cercati come sottostringa nel testo della sezione resa dal
sistema); per gli scenari deceduto la sezione deve riportare l'istruzione di
non applicabilita' per exitus (conteggiato CORRETTO se cosi' e',
SBAGLIATO altrimenti); per gli scenari senza terapia in ground truth e non
deceduti, il campo e' NON_APPLICABILE (nessuna terapia da verificare).

Per i fattori di rischio, l'unita' di confronto e' il singolo campo del
template (17 campi per scenario UTIC): CORRETTO/SBAGLIATO se il ground truth
documenta un valore per quel campo, NON_APPLICABILE se il ground truth non lo
documenta.
"""

from __future__ import annotations

import glob
import json
import sys
import unicodedata
import warnings
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, ".")
warnings.simplefilter("ignore")

from app.rag.discharge_draft_builder import build_structured_values, load_patient_event_record  # noqa: E402
from app.rag.structured_discharge_template import (  # noqa: E402
    build_sections_from_structured_template,
    load_structured_discharge_template_info,
)

GROUND_TRUTH_GLOB = "data/eval_scenarios/*/ground_truth.json"
EXITUS_TEXT = "Non applicabile: evento concluso con exitus."

THERAPY_DEPARTMENTS = {"Cardiologia Ragusa", "Medicina Generale"}
RISK_FACTOR_DEPARTMENTS = {"UTIC Ragusa"}


def _norm(value: str) -> str:
    """Normalizza per il confronto: minuscolo, spazi collassati, accenti rimossi.

    L'insensibilita' agli accenti serve perche' la pipeline di produzione
    corregge ortograficamente un "Si" senza accento in "Sì" tramite
    _normalize_affirmative_si() prima di restituire il campo: e' una
    correzione voluta, non un errore di estrazione, e non deve generare un
    falso SBAGLIATO quando il ground truth e' stato scritto senza accento.
    """
    text = " ".join(str(value or "").casefold().split())
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


@dataclass
class FieldResult:
    scenario: str
    department: str
    field: str
    outcome: str  # "CORRETTO" | "SBAGLIATO" | "NON_APPLICABILE"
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
    docs = []
    for path in sorted(glob.glob(GROUND_TRUTH_GLOB)):
        docs.append(json.loads(Path(path).read_text(encoding="utf-8")))
    return docs


def compile_sections(event_code: str) -> tuple[dict, list[dict]]:
    record = load_patient_event_record(event_code=event_code)
    structured_values = build_structured_values(record)
    template_info = load_structured_discharge_template_info(structured_values["department"])
    sections = build_sections_from_structured_template(
        template_info["template"], structured_values, field_evidence=None
    )
    return structured_values, sections


def evaluate_therapy(gt_doc: dict, sections: list[dict]) -> list[FieldResult]:
    scenario = gt_doc["eventCode"]
    department = gt_doc["department"]
    gt = gt_doc["ground_truth"]
    adt_status = gt["final_clinical_status"]["adt_status"]
    therapy_items = gt.get("therapy_at_discharge", [])

    section = next((s for s in sections if s.get("key") == "recommended_therapy"), None)
    content = _norm(section.get("content", "")) if section else ""
    source = section.get("source") if section else "section_missing"

    results: list[FieldResult] = []

    if adt_status == "deceduto":
        is_exitus = _norm(EXITUS_TEXT) in content
        results.append(FieldResult(
            scenario=scenario, department=department, field="recommended_therapy[exitus]",
            outcome="CORRETTO" if is_exitus else "SBAGLIATO",
            expected=EXITUS_TEXT, actual=section.get("content", "") if section else "",
            note=f"source={source}",
        ))
        return results

    if not therapy_items:
        # Nessuna terapia documentata in ground truth (es. trasferito senza
        # schema di terapia specificato): manual_required e' l'esito atteso.
        results.append(FieldResult(
            scenario=scenario, department=department, field="recommended_therapy[nessuna_terapia_gt]",
            outcome="NON_APPLICABILE" if source == "manual_required" else "SBAGLIATO",
            expected="(non documentato nel ground truth)",
            actual=section.get("content", "") if section else "",
            note=f"source={source}",
        ))
        return results

    for item in therapy_items:
        drug_name = _norm(item.get("drug", ""))
        dose = _norm(item.get("dose", ""))
        found = bool(drug_name) and drug_name in content and (not dose or dose in content)
        results.append(FieldResult(
            scenario=scenario, department=department,
            field=f"recommended_therapy[{item.get('drug', '?')}]",
            outcome="CORRETTO" if found else "SBAGLIATO",
            expected=f"{item.get('drug', '')} {item.get('dose', '')}".strip(),
            actual=section.get("content", "") if section else "",
            note=f"source={source}",
        ))
    return results


def evaluate_risk_factors(gt_doc: dict, sections: list[dict]) -> list[FieldResult]:
    scenario = gt_doc["eventCode"]
    department = gt_doc["department"]
    gt_risk_factors = gt_doc["ground_truth"].get("risk_factors", {})

    section = next((s for s in sections if s.get("key") == "risk_factors"), None)
    results: list[FieldResult] = []
    if section is None:
        return results

    system_fields = {f["key"]: f for f in section.get("fields", [])}

    for key, sys_field in system_fields.items():
        gt_value = gt_risk_factors.get(key)
        actual_value = sys_field.get("value", "")
        actual_source = sys_field.get("source", "")

        if gt_value is None or str(gt_value).strip() == "":
            results.append(FieldResult(
                scenario=scenario, department=department, field=f"risk_factors.{key}",
                outcome="NON_APPLICABILE",
                expected="(non documentato nel ground truth)", actual=actual_value,
                note=f"source={actual_source}",
            ))
            continue

        match = _norm(gt_value) == _norm(actual_value)
        results.append(FieldResult(
            scenario=scenario, department=department, field=f"risk_factors.{key}",
            outcome="CORRETTO" if match else "SBAGLIATO",
            expected=gt_value, actual=actual_value,
            note=f"source={actual_source}",
        ))
    return results


def print_category_report(category: Category) -> None:
    counts = category.counts()
    accuracy = category.accuracy()
    print("=" * 78)
    print(f"Categoria: {category.name}")
    print("-" * 78)
    for r in category.results:
        marker = {"CORRETTO": "OK ", "SBAGLIATO": "ERR", "NON_APPLICABILE": "N/A"}[r.outcome]
        print(f"  [{marker}] {r.scenario} | {r.field}")
        if r.outcome != "NON_APPLICABILE":
            print(f"        atteso : {r.expected!r}")
            print(f"        estratto ({r.note}): {r.actual!r}")
        else:
            print(f"        ({r.note})")
    print("-" * 78)
    print(f"  CORRETTO: {counts['CORRETTO']}  |  SBAGLIATO: {counts['SBAGLIATO']}  |  NON_APPLICABILE: {counts['NON_APPLICABILE']}")
    if accuracy is None:
        print("  Accuratezza: n/d (nessun campo valutabile)")
    else:
        evaluable = counts["CORRETTO"] + counts["SBAGLIATO"]
        print(f"  Accuratezza: {accuracy:.1%} ({counts['CORRETTO']}/{evaluable} campi valutabili; {counts['NON_APPLICABILE']} esclusi come non applicabili)")
    print()


def main() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    gt_docs = load_ground_truth_docs()
    print(f"Scenari caricati da {GROUND_TRUTH_GLOB}: {len(gt_docs)}")
    print()

    therapy_category = Category(name="Terapia consigliata (solo Cardiologia + Medicina Generale)")
    risk_factor_category = Category(name="Fattori di rischio (solo UTIC)")

    for gt_doc in gt_docs:
        department = gt_doc["department"]
        _, sections = compile_sections(gt_doc["eventCode"])

        if department in THERAPY_DEPARTMENTS:
            for result in evaluate_therapy(gt_doc, sections):
                therapy_category.add(result)

        if department in RISK_FACTOR_DEPARTMENTS:
            for result in evaluate_risk_factors(gt_doc, sections):
                risk_factor_category.add(result)

    print_category_report(therapy_category)
    print_category_report(risk_factor_category)

    print("=" * 78)
    print("RIEPILOGO FINALE")
    print("=" * 78)
    for category in (therapy_category, risk_factor_category):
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


if __name__ == "__main__":
    main()
