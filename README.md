# SISCA - Backend conversazionale + Mock MCP Server

Due componenti in un unico repo:

1. **MCP server mock** (`server.py`) - simula dati ospedalieri realistici basati su paziente + evento.
2. **Backend FastAPI** (`app/`) - espone `/query`, riceve domande in linguaggio naturale, le instrada via Claude Haiku + tool use al MCP server, e restituisce una risposta conversazionale.

Il mock non usa ancora RAG. La pipeline include pero un layer leggero di normalizzazione semantica e validazione prima dell'esecuzione dei tool MCP.

Le query cliniche temporali sono gestite in modo deterministico prima del loop
LLM. Domande come "chi e ricoverato oggi?", "dimessi ieri" o "ultimo paziente
ricoverato" usano `list_clinical_events`, filtrano e ordinano gli eventi nel
backend e poi restituiscono solo il risultato calcolato. Se il tool eventi non
e disponibile, il backend non inventa una risposta e segnala che servirebbe un
tool come `list_clinical_events` o `list_admissions`.

Il repo e predisposto per un futuro modulo RAG in `app/rag/`, pensato per
lettere di dimissione e documenti clinici testuali lunghi. Il RAG non e ancora
attivo nella pipeline: `POST /query` e `GET /query/stream` continuano a usare
Claude + MCP sui dati strutturati event + patient.

## Nuova struttura dati

`data/patients.json` ora contiene una lista di record nel formato:

```json
{
  "success": true,
  "content": {
    "event": {
      "diagnosis": {},
      "surgeries": {},
      "drg": {},
      "sdo": {},
      "adt": {},
      "patientId": "P001",
      "eventType": "Ricovero",
      "eventCode": "GSO_2026000001",
      "eventId": "EVT-2026-0001",
      "dateStart": "2026-04-20T09:15:00",
      "uoDescription": "Reparto Cardiologia",
      "eventReason": "Dolore toracico e sospetto infarto miocardico acuto",
      "uoCode": "0801",
      "uoId": "UO-CARD-01",
      "dateEnd": null
    },
    "patient": {
      "id": "PAT-001",
      "internalId": "P001",
      "name": "Mario",
      "surname": "Rossi",
      "fiscalCode": "...",
      "birthDate": "1958-03-15",
      "allergy": "Penicillina"
    }
  },
  "code": 200
}
```

**Paziente** e **evento ospedaliero** sono concetti diversi:

- `content.patient` contiene l'anagrafica del paziente: nome, cognome, ID, data di nascita, allergie.
- `content.event` contiene il singolo episodio clinico/amministrativo: ricovero, reparto/unita operativa, diagnosi, DRG, SDO, ADT, date e motivo dell'evento.

Nel mock attuale ogni record contiene un paziente e un evento, ma i tool sono gia impostati per ragionare su questa separazione.

## Pipeline

```text
Domanda medico
    -> (1) FastAPI POST /query
    -> (2) parsing LLM        -> Claude Haiku sceglie tool e parametri
    -> (3) normalizzazione    -> alias manuali + mapping semantico LLM
    -> (4) validation         -> verifica valori contro reference data
    -> (5) MCP execution      -> chiamata MCP via stdio solo se i dati sono validi
    -> (6) output             -> Claude Haiku formula la risposta in italiano
Risposta JSON al frontend
```

Parsing, normalization, validation e MCP execution sono passaggi distinti:

- **Parsing**: il modello interpreta la domanda e sceglie uno dei tool MCP disponibili.
- **Manual alias normalization**: `app/normalizer.py` applica mapping deterministici veloci, ad esempio `"ortopedia"` -> `"3601"`.
- **Semantic normalization**: se il dizionario manuale non basta, Claude prova a ricondurre frasi come `"reparto cuore"`, `"unita cardiaca"` o `"pazienti cardiopatici"` a una UO canonica presente nei reference data.
- **Validation**: `app/validator.py` controlla che UO, eventi, DRG, stati ADT e range clinici siano coerenti con `data/reference_data.json`.
- **MCP execution**: il tool MCP viene chiamato solo dopo normalizzazione e validazione positive.

Se un valore resta ambiguo o non supera la validation, la pipeline non chiama MCP e restituisce un errore chiaro al modello, che puo chiedere chiarimento al medico.

### Query temporali deterministiche

Prima di delegare al modello, `app/temporal_queries.py` riconosce gli intenti
temporali clinici:

- `latest_admission`
- `earliest_admission`
- `admissions_on_date`
- `discharges_on_date`
- `admissions_in_range`
- `discharges_in_range`

La normalizzazione relativa e in `app/date_normalizer.py` e risolve rispetto
alla data corrente del server:

- `oggi`, `ieri`, `domani`
- `questa settimana`, `settimana scorsa`
- `questo mese`
- `ultimi 7 giorni`
- `ultime 24 ore`

Per "ultimo paziente ricoverato" il backend chiama `list_clinical_events`,
ordina per `dateStart` decrescente e restituisce il primo record. Per "chi e
ricoverato oggi" normalizza `oggi` alla data del server e seleziona gli eventi
con `dateStart <= oggi` e `dateEnd` assente o successiva/uguale a oggi.

## Reference data

`data/reference_data.json` contiene i valori ufficiali usati da normalizzazione e validation:

- `valid_uo_codes`, `valid_uo_descriptions`, `valid_uo_ids`
- `valid_adt_statuses`
- `valid_drg_codes`
- `valid_event_types`
- `valid_event_ids`, `valid_event_codes`
- `valid_patient_ids`
- `valid_ranges` per eventuali parametri clinici legacy

## Predisposizione RAG

Il modulo `app/rag/` contiene componenti separati per template strutturati e
RAG clinico legacy sui diari del paziente:

- `loader.py`: carica file `.pdf`, `.txt` e `.md`.
- `structured_template_extractor.py`: estrae template JSON strutturati da lettere esempio.
- `structured_discharge_template.py`: carica, valida concettualmente e renderizza i template JSON.
- `template_extractor.py` e `template_renderer.py`: helper legacy non usati dal workflow dimissioni.
- `chunker.py`: divide i documenti in chunk deterministici.
- `retriever.py`: recupera chunk con matching keyword-based.
- `context.py`: costruisce un blocco di contesto testuale dai chunk recuperati.

Le lettere di dimissione vanno organizzate per reparto:

```text
documents/discharge_letters/<reparto>/
```

Esempio:

```text
documents/discharge_letters/Cardiologia/lettera_001.pdf
documents/discharge_letters/Cardiologia/lettera_002.txt
documents/discharge_letters/Ortopedia/lettera_003.md
```

Ogni documento caricato contiene metadata `department`, `filename`,
`document_type="discharge_letter"` e `text`. Per i PDF il loader usa `pypdf`;
se un PDF non contiene testo estraibile viene emesso un warning chiaro e non
viene fatto OCR.

Per ora non sono usati embeddings o vector database, e il RAG non e ancora
collegato agli endpoint.

### Template extraction per reparto

Le lettere di dimissione esempio servono solo per estrarre la struttura del
template. La funzione di estrazione prende una lettera esempio rappresentativa,
anche PDF testuale caricato dal loader, riconosce le macro-sezioni presenti e
genera un JSON strutturato in:

```text
templates/discharge_letters_structured/<reparto>.json
```

Esempi:

```text
documents/discharge_letters/cardiologia/cardiologia_1.pdf
  -> templates/discharge_letters_structured/cardiologia.json

documents/discharge_letters/medicina/medicina_1.pdf
  -> templates/discharge_letters_structured/medicina.json

documents/discharge_letters/utic/utic_1.pdf
  -> templates/discharge_letters_structured/utic.json
```

Le sezioni non vengono inventate: il template mantiene solo titoli e ordine
della lettera esempio. Il contenuto specifico del paziente non entra nel
template. Le preview Markdown, quando servono, sono generate dal JSON con
`render_template_markdown_from_json(template_json)`.

### Rendering template

Il workflow principale carica solo i JSON in
`templates/discharge_letters_structured/`. I template Markdown separati sono
rimossi e non sono input del workflow di generazione. `draft_markdown` resta
invece l'output leggibile della lettera generata a partire dal JSON.

Se un dato strutturato manca, viene inserito `dato non disponibile`. Se una
sezione discorsiva richiede integrazione clinica e i dati non bastano, viene
inserito `da completare a cura del medico`.

La lettera compilata e una bozza: il medico deve sempre validare e completare
il contenuto finale prima dell'uso clinico.

### RAG clinico legacy

Non esiste piu un RAG sulle lettere di dimissione esempio per ricavare lo
stile. Le lettere esempio servono solo per estrarre il template JSON
strutturato.

Resta disponibile come baseline legacy il RAG patient-scoped sui diari clinici
del paziente/evento corrente. Questo RAG puo compilare sezioni narrative quando
il template JSON richiede contenuto clinico, ma non decide la struttura della
lettera e non recupera esempi da altri pazienti.

## Requisiti

- Python **>=3.10**
- `pip` o `uv`
- Una `ANTHROPIC_API_KEY`
- Configurazione JWT: `JWT_SECRET` per token HMAC oppure `JWT_PUBLIC_KEY` per token firmati con chiave pubblica, piu `JWT_ALGORITHM`

## Setup

```bash
cd "C:\Users\franc\Desktop\TIROCINIO\sisca-be"

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# modifica .env e inserisci ANTHROPIC_API_KEY e configurazione JWT
```

Su PowerShell, l'attivazione dell'ambiente e:

```powershell
.\.venv\Scripts\Activate.ps1
```

## Avvio

### Backend FastAPI

```bash
uvicorn app.main:app --reload --port 8000
```

Lo startup:

1. Spawna `server.py` come subprocess MCP via stdio.
2. Inizializza la sessione MCP e recupera la lista dei tool.
3. Apre il client Claude async.
4. Espone l'API REST su `http://localhost:8000`.

Endpoint disponibili:

| Metodo | Path | Cosa fa |
|---|---|---|
| `POST` | `/query` | Richiede JWT. Body: `{"question": "...", "conversation_id": "..."}` -> risposta naturale + log tool calls |
| `GET` | `/query/stream` | Richiede JWT. Query parameter `question` e `conversation_id` opzionale -> eventi SSE con stati, risposta finale e metadata |
| `GET` | `/health` | Status + lista dei tool MCP caricati |
| `GET` | `/docs` | Swagger UI auto-generata |

### Esempio chiamata

```bash
curl -X POST http://localhost:8000/query \
  -H "Authorization: Bearer <JWT_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"question": "Qual e il riepilogo dell evento di Mario Rossi?", "conversation_id": "chat-ambulatorio-1"}'
```

### Autenticazione JWT e memoria conversazionale

`POST /query` e `GET /query/stream` richiedono sempre:

```text
Authorization: Bearer <JWT_TOKEN>
```

Il backend verifica la firma del JWT prima di usare i claim. La configurazione viene letta da:

- `JWT_SECRET` + `JWT_ALGORITHM`, ad esempio `HS256`, per token HMAC.
- `JWT_PUBLIC_KEY` + `JWT_ALGORITHM`, ad esempio `RS256`, per token aziendali firmati con chiave privata esterna.

Dal token vengono estratti in modo flessibile:

- identita medico: `doctor_id`, oppure `user_id`, oppure `sub`
- ruolo: `role` o `roles`, se presente
- token aziendale opzionale: `api_token`, `apiToken` o `azienda_api_token`

Il valore `api_token` puo essere usato internamente in futuro, ma non viene mai esposto nella risposta JSON. Il JWT completo non deve essere salvato nei log.

La memoria conversazionale e isolata per coppia:

```text
(doctor_id, conversation_id)
```

Due medici diversi che usano lo stesso `conversation_id` non condividono contesto. Lo stesso medico con lo stesso `conversation_id` continua invece la stessa chat. Se `conversation_id` non viene inviato, il backend usa `default`.

In Swagger UI (`/docs`) clicca `Authorize` in alto a destra e inserisci il token. A seconda della versione/interfaccia puoi usare:

```text
Bearer <JWT>
```

oppure solo:

```text
<JWT>
```

se Swagger aggiunge automaticamente lo schema Bearer.

### Streaming SSE

`GET /query/stream` esegue la stessa pipeline di `POST /query`, ma restituisce eventi
progressivi Server-Sent Events invece di aspettare la risposta JSON completa. Gli status
sono emessi dai passaggi reali della pipeline: interpretazione domanda, verifica
identificazione paziente, normalizzazione termini clinici, validazione parametri,
consultazione dati MCP e preparazione della risposta clinica.

Esempio URL da browser:

```text
http://localhost:8000/query/stream?question=Come%20sta%20Mario%20Rossi
```

Esempio con curl:

```bash
curl -N "http://localhost:8000/query/stream?question=Come%20sta%20Mario%20Rossi&conversation_id=chat-ambulatorio-1" \
  -H "Authorization: Bearer <JWT_TOKEN>"
```

Differenza tra gli endpoint:

- `POST /query`: pensato per integrazioni REST classiche; restituisce un singolo JSON finale con risposta, tool calls e metriche.
- `GET /query/stream`: pensato per frontend interattivi; invia eventi `status` reali della pipeline, poi `answer`, `metadata` e `done` appena disponibili. In caso di errore invia un evento `error` senza far crashare lo stream. I messaggi per il medico sono nel campo `message`; dettagli tecnici come tool e iterazione sono in `metadata`.

Altri esempi di domande:

- `"Qual è il riepilogo dell'evento di Mario Rossi?"`
- `"Che DRG ha l'evento GSO_2026000001?"`
- `"Chi è ricoverato in Reparto Ortopedia?"`
- `"Qual è il motivo del ricovero di Mario Rossi?"`
- `"Mostrami la diagnosi dell'evento GSO_2026000006"`
- `"Quali eventi risultano per P001?"`

## Qualita, confidenza e valutazione

Il risultato JSON restituito da `/query` contiene anche:

- `confidence`: stima della sicurezza del backend da `0.0` a `1.0`.
- `quality_checks`: note sul flusso di elaborazione.
- `tool_calls`: log dei tool invocati e dei risultati.

Esempio risposta:

```json
{
  "answer": "Mario Rossi ha un evento di ricovero GSO_2026000001 in Reparto Cardiologia...",
  "tool_calls": [
    {
      "name": "search_patients_by_name",
      "arguments": {"name": "Mario Rossi"},
      "result": "[...]"
    },
    {
      "name": "get_event_summary",
      "arguments": {"event_id": "GSO_2026000001"},
      "result": "[...]"
    }
  ],
  "iterations": 3,
  "model": "claude-haiku-4-5-20251001",
  "confidence": 0.82,
  "quality_checks": ["Nessuna anomalia di qualita rilevata."]
}
```

## Solo MCP server

Per testare il MCP server isolato senza FastAPI:

```bash
mcp dev server.py
python server.py
```

## Test

```bash
python -m unittest discover tests
```

I test coprono:

- normalizzazione dei parametri in `app/normalizer.py`
- calcolo della confidenza e controlli qualitativi in `app/evaluator.py`
- schemi di risposta API in `app/schemas.py`
- autenticazione JWT e isolamento memoria per medico/conversazione

## Struttura

```text
sisca-be/
├── server.py              # MCP server FastMCP
├── documents/
│   └── discharge_letters/ # future lettere di dimissione per reparto
├── data/
│   ├── patients.json      # mock paziente + evento
│   ├── reference_data.json # valori canonici per normalization/validation
│   └── departments.json   # reparti legacy
├── app/
│   ├── main.py            # FastAPI app + lifespan
│   ├── auth.py            # verifica JWT e contesto medico autenticato
│   ├── mcp_client.py      # client stdio MCP
│   ├── pipeline.py        # loop agentico
│   ├── agent.py           # conversione tool / risultato modello
│   ├── evaluator.py       # confidenza e qualita
│   ├── normalizer.py      # alias manuali + semantic normalization
│   ├── rag/               # scheletro futuro RAG documentale
│   ├── reference.py       # loader reference data
│   ├── validator.py       # validation pre-MCP
│   └── schemas.py         # Pydantic models
├── tests/
├── pyproject.toml
├── requirements.txt
└── .env.example
```

## MCP - Tools esposti

| Tool | Cosa fa |
|---|---|
| `list_patients` | Vista compatta di tutti i record paziente+evento |
| `list_clinical_events` | Eventi clinici con campi minimi per query temporali deterministiche |
| `get_patient` | Record completo per `patient.internalId`, `event.patientId` o `patient.id` |
| `search_patients_by_name` | Match parziale su nome, cognome e nome completo |
| `get_patients_by_uo` | Filtra per `uoDescription`, `uoCode` o `uoId` |
| `get_event_summary` | Riepilogo evento per `eventId` o `eventCode` |
| `get_patient_events` | Eventi collegati a un paziente |
| `get_diagnosis_info` | Diagnosi dell'evento |
| `get_drg_info` | DRG dell'evento |
| `get_patients_by_department` | Alias legacy verso `get_patients_by_uo` |
| `get_patient_status` | Compatibilita legacy: stato ADT e dati evento disponibili |
| `update_vital_signs` | Legacy: segnala non disponibilita se mancano `vital_signs` |
| `set_patient_status` | Legacy: segnala non disponibilita se manca `status` |
| `add_clinical_note` | Legacy: segnala non disponibilita se mancano `clinical_notes` |
| `admit_patient` | Legacy non disponibile con record realistici completi |
| `discharge_patient` | Legacy non disponibile con record realistici completi |
| `list_departments` | Reparti legacy |
| `get_department_occupancy` | Alias legacy basato su unita operativa |

## MCP - Resources

| URI | Contenuto |
|---|---|
| `file:///patients.json` | Tutti i record paziente+evento |
| `file:///departments.json` | Reparti legacy |
| `patient://{patient_id}` | Record completo per ID paziente o evento |
| `event://{event_id}` | Dettaglio evento per `eventId` o `eventCode` |

## RAG su diari clinici anonimizzati

I diari clinici vengono caricati in:

```text
documents/clinical_notes_raw/
```

I documenti possono essere PDF, TXT o Markdown. I PDF devono essere testuali; non viene eseguito OCR.

Durante l'ingestion, il sistema estrae il codice evento dalla riga `"Evento N: GSO_..."` e lo confronta con `eventCode` nei dati strutturati in `patients.json`.

Il nome del paziente presente nel documento non viene usato come identificativo, perche nei documenti demo/anonimizzati puo essere generico, ad esempio `"TESTO TEST"`.

Il retrieval clinico a runtime e patient-scoped: dopo che MCP/API ha identificato in modo certo `patient_id` ed `event_id`, il RAG filtra i chunk per questi metadata e solo dopo applica il matching testuale. Questo evita contaminazioni tra pazienti o eventi diversi.

In caso di pazienti omonimi o risultati multipli da una ricerca per nome, il backend richiede un identificativo esplicito al medico e non procede automaticamente.

Per provare manualmente ingestion e retrieval locali, senza chiamare Claude, MCP, FastAPI o `/query`, eseguire:

```bash
python scripts/test_clinical_notes_rag_manual.py
```

## Note tecniche

- **Modello**: Claude `claude-haiku-4-5-20251001` con native tool use.
- **Prompt caching**: system prompt e lista tool sono cached con TTL ephemeral.
- **Loop agentico**: massimo 10 iterazioni per query.
- **Manual alias normalization**: `department` resta accettato come alias concettuale usato dal medico, ma viene mappato verso UO. Esempio: `"ortopedia"`, `"reparto ortopedia"` e `"trauma arto inferiore"` -> `"3601"`.
- **Semantic normalization**: quando gli alias manuali non bastano, la pipeline usa Claude per provare un mapping canonico verso `uoCode`, `uoDescription`, `uoId` o stati ADT ammessi.
- **Validation layer**: prima della chiamata MCP, `app/validator.py` verifica gli argomenti contro `data/reference_data.json`. Se un valore non e valido, MCP non viene chiamato.
- **Reference data**: i valori ufficiali sono centralizzati in `data/reference_data.json`, separati dal mock clinico `data/patients.json`.
- **Migrazione al MCP reale**: cambia la connessione in `app/mcp_client.py`; il resto del backend resta separato dal trasporto.
