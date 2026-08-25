"""Esperimento: retrieval a embedding invece che a parole chiave.

STATO: sperimentale, isolato dal sistema di produzione. Nessun modulo in
app/ importa questo file. Serve SOLO per un confronto nella valutazione
statistica del Capitolo 7 tra:
  - retrieval a parole chiave attuale (app/rag/discharge_field_retriever.py +
    discharge_field_queries.py: match su required_terms letterali + scoring
    lessicale)
  - retrieval semantico via embedding di frase (sentence-transformers),
    insensibile alla scelta esatta delle parole nella nota clinica.

Non tocca e non sostituisce nulla della pipeline esistente: riusa
esclusivamente i chunk gia' prodotti da
app.rag.clinical_notes_ingestion.build_clinical_notes_index(), che restano
l'unica fonte di verita' per il chunking. Qui cambia solo COME quei chunk
vengono cercati.

Dipendenza sperimentale (NON in requirements.txt):
    pip install sentence-transformers

Modello: paraphrase-multilingual-MiniLM-L12-v2 (multilingue, italiano incluso,
~470 MB, gira in CPU, nessuna chiamata API/nessun costo).

Uso rapido:
    python scripts/semantic_retrieval_experiment.py
esegue il confronto mirato sui 3 scenari con retrieval a parole chiave fallito
(accepted_chunks_count == 0) individuati nella diagnostica precedente.
"""

from __future__ import annotations

import hashlib
import pickle
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, ".")

from app.rag.clinical_notes_ingestion import DEFAULT_RAW_DIR, build_clinical_notes_index  # noqa: E402

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
CACHE_PATH = Path(".cache/semantic_retrieval_experiment_embeddings.pkl")

_model = None


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        print(f"[semantic_retrieval_experiment] Caricamento modello {MODEL_NAME} (solo la prima volta, poi in cache locale)...")
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def _chunk_key(chunk: dict[str, Any]) -> str:
    """Chiave stabile per il caching su disco: cambia solo se cambia il testo o
    la sua origine, cosi' un rerun senza modifiche alle note non ricalcola nulla."""
    metadata = chunk.get("metadata", {})
    raw = "|".join(
        str(metadata.get(key, ""))
        for key in ("patient_id", "event_id", "source_file", "entry_index", "chunk_index")
    ) + "|" + chunk.get("text", "")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_or_build_chunk_embeddings(
    raw_dir: str = DEFAULT_RAW_DIR,
    cache_path: Path = CACHE_PATH,
    force_rebuild: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Ritorna (chunk, cache embedding). La cache e' un pickle locale
    chiave_chunk -> vettore numpy, cosi' ogni chunk viene incorporato una sola
    volta anche tra run diversi dello script."""
    chunks = build_clinical_notes_index(raw_dir)

    cache: dict[str, Any] = {}
    if cache_path.exists() and not force_rebuild:
        with cache_path.open("rb") as f:
            cache = pickle.load(f)

    missing_texts: list[str] = []
    missing_keys: list[str] = []
    for chunk in chunks:
        key = _chunk_key(chunk)
        if key not in cache:
            missing_texts.append(chunk["text"])
            missing_keys.append(key)

    if missing_texts:
        model = _get_model()
        print(f"[semantic_retrieval_experiment] Calcolo embedding per {len(missing_texts)} chunk nuovi/non in cache "
              f"(su {len(chunks)} totali)...")
        embeddings = model.encode(missing_texts, normalize_embeddings=True, show_progress_bar=False)
        for key, embedding in zip(missing_keys, embeddings):
            cache[key] = embedding
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open("wb") as f:
            pickle.dump(cache, f)

    return chunks, cache


@dataclass
class SemanticMatch:
    score: float
    text: str
    metadata: dict[str, Any]


def retrieve_top_k(
    query: str,
    patient_id: str,
    event_id: str,
    top_k: int = 5,
    raw_dir: str = DEFAULT_RAW_DIR,
) -> list[SemanticMatch]:
    """Retrieval semantico patient/event-scoped: stesso scoping della pipeline
    di produzione, ma ranking per similarita' coseno tra embedding di frase
    invece che per match/punteggio lessicale su required_terms."""
    import numpy as np

    chunks, cache = load_or_build_chunk_embeddings(raw_dir)
    scoped_chunks = [
        c for c in chunks
        if c.get("metadata", {}).get("patient_id") == patient_id
        and c.get("metadata", {}).get("event_id") == event_id
    ]
    if not scoped_chunks:
        return []

    model = _get_model()
    query_embedding = model.encode([query], normalize_embeddings=True)[0]

    matches: list[SemanticMatch] = []
    for chunk in scoped_chunks:
        key = _chunk_key(chunk)
        chunk_embedding = cache[key]
        score = float(np.dot(query_embedding, chunk_embedding))
        matches.append(SemanticMatch(score=score, text=chunk["text"], metadata=chunk.get("metadata", {})))

    matches.sort(key=lambda m: m.score, reverse=True)
    return matches[:top_k]


# Query identiche a QUERY_PRESETS["clinical_course"] in
# app/rag/discharge_field_queries.py, per un confronto equo con lo stesso testo
# di query usato dal sistema a parole chiave.
CLINICAL_COURSE_QUERY = "decorso clinico evoluzione ricovero complicanze stabilizzazione terapia durante degenza"

# I 3 scenari con accepted_chunks_count == 0 sul retrieval a parole chiave per
# clinical_course, individuati nella diagnostica precedente.
FAILED_KEYWORD_RETRIEVAL_SCENARIOS = [
    dict(event_code="GSO_2023001102", patient_id="P_RAG_CARD_002", event_id="EVT-2023-01102",
         keyword_retrieved=3, keyword_accepted=0),
    dict(event_code="GSO_2023002210", patient_id="P_RAG_CARD_003", event_id="EVT-2023-02210",
         keyword_retrieved=1, keyword_accepted=0),
    dict(event_code="GSO_2024006643", patient_id="P_RAG_UTIC_004", event_id="EVT-2024-06643",
         keyword_retrieved=0, keyword_accepted=0),
]


def run_targeted_comparison() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    print("=" * 78)
    print("Test mirato: retrieval semantico vs retrieval a parole chiave FALLITO")
    print("(accepted_chunks_count == 0 per clinical_course)")
    print("=" * 78)
    print(f"Query (identica al sistema a parole chiave): {CLINICAL_COURSE_QUERY!r}")
    print()

    for scenario in FAILED_KEYWORD_RETRIEVAL_SCENARIOS:
        print("-" * 78)
        print(f"{scenario['event_code']} | patient_id={scenario['patient_id']} event_id={scenario['event_id']}")
        print(f"  Retrieval a parole chiave: retrieved={scenario['keyword_retrieved']} accepted={scenario['keyword_accepted']}")
        matches = retrieve_top_k(
            CLINICAL_COURSE_QUERY,
            scenario["patient_id"],
            scenario["event_id"],
            top_k=5,
        )
        if not matches:
            print("  Retrieval semantico: NESSUN chunk trovato per questo patient_id/event_id (verificare lo scoping).")
            continue
        print(f"  Retrieval semantico: {len(matches)} risultati (similarita' coseno, 1.0 = identico):")
        for rank, match in enumerate(matches, start=1):
            preview = " ".join(match.text.split())[:160]
            print(f"    #{rank} score={match.score:.3f} | \"{preview}\"")
        print()

    print("=" * 78)


if __name__ == "__main__":
    run_targeted_comparison()
