from app.rag import build_section_style_prompt, build_style_context, build_style_index, retrieve_style_examples


DOCUMENTS = [
    {
        "department": "cardiologia",
        "filename": "cardio_1.txt",
        "text": """
DECORSO CLINICO:
Durante la degenza il paziente ha presentato progressiva stabilizzazione emodinamica dopo angioplastica coronarica.

TERAPIA ALLA DIMISSIONE:
Si consiglia prosecuzione della terapia antiaggregante e beta bloccante secondo indicazione specialistica.
""",
    },
    {
        "department": "cardiologia",
        "filename": "cardio_2.txt",
        "text": """
DECORSO CLINICO:
Il ricovero e stato caratterizzato da monitoraggio telemetrico e ottimizzazione della terapia per scompenso cardiaco.

FOLLOW-UP:
Controllo cardiologico ambulatoriale e rivalutazione ecocardiografica programmata.
""",
    },
    {
        "department": "medicina",
        "filename": "medicina_1.txt",
        "text": """
DECORSO CLINICO:
Il quadro internistico e stato rivalutato quotidianamente con progressivo miglioramento clinico.
""",
    },
]


def test_build_style_index_extracts_sections():
    index = build_style_index(DOCUMENTS)

    assert len(index) == 5
    first = index[0]
    assert first["department"] == "cardiologia"
    assert first["filename"] == "cardio_1.txt"
    assert first["section_title"] == "DECORSO CLINICO"
    assert first["section_key"] == "hospital_course"
    assert "stabilizzazione emodinamica" in first["section_text"]


def test_retrieve_style_examples_filters_by_department():
    build_style_index(DOCUMENTS)

    results = retrieve_style_examples("medicina", "hospital_course")

    assert len(results) == 1
    assert results[0]["department"] == "medicina"
    assert results[0]["filename"] == "medicina_1.txt"


def test_retrieve_style_examples_filters_by_section():
    build_style_index(DOCUMENTS)

    results = retrieve_style_examples("cardiologia", "therapy")

    assert len(results) == 1
    assert results[0]["section_title"] == "TERAPIA ALLA DIMISSIONE"
    assert "antiaggregante" in results[0]["section_text"]


def test_retrieve_style_examples_ranks_by_keywords():
    build_style_index(DOCUMENTS)

    results = retrieve_style_examples("cardiologia", "hospital_course", query="scompenso terapia", top_k=2)

    assert len(results) == 1
    assert results[0]["filename"] == "cardio_2.txt"
    assert "scompenso cardiaco" in results[0]["section_text"]


def test_retrieve_style_examples_returns_empty_when_missing():
    build_style_index(DOCUMENTS)

    assert retrieve_style_examples("utic", "hospital_course") == []
    assert retrieve_style_examples("cardiologia", "prognosis") == []


def test_build_style_context_clarifies_examples_are_style_only():
    build_style_index(DOCUMENTS)
    examples = retrieve_style_examples("cardiologia", "hospital_course", top_k=1)

    context = build_style_context(examples)

    assert "Esempi di stile" in context
    assert "solo come riferimento di stile" in context
    assert "Non copiarli come dati clinici" in context
    assert "patient_record/MCP" in context
    assert "stabilizzazione emodinamica" in context


def test_section_style_prompt_has_strong_llm_safety_instructions():
    prompt = build_section_style_prompt(
        "hospital_course",
        "Ricovero iniziato il 2026-04-20.",
        "Esempio di stile: testo di altro paziente.",
    )

    assert "Non copiare dati clinici di altri pazienti" in prompt
    assert "Usa solo i dati del patient_record/MCP" in prompt
    assert "da completare a cura del medico" in prompt
