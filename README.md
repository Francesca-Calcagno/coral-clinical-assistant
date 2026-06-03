# SISCA Backend

SISCA Backend è un backend FastAPI dimostrativo per interrogare in modo conversazionale dati clinici ospedalieri mock e generare bozze assistite di documentazione clinica.

Il sistema consente di:

- interpretare richieste in linguaggio naturale;
- recuperare dati strutturati di paziente ed evento ospedaliero;
- interrogare strumenti mock esposti tramite MCP;
- normalizzare reparti, date, pazienti ed eventi;
- validare parametri clinico-amministrativi rispetto a dati di riferimento;
- generare riepiloghi clinici conversazionali;
- generare bozze Markdown di lettere di dimissione tramite template JSON strutturati, dati strutturati e RAG sui diari clinici.

Il progetto è un prototipo per tirocinio/tesi. Non è un dispositivo medico, non è pensato per uso clinico reale e ogni bozza prodotta deve essere verificata, corretta e validata da personale sanitario.

## Funzionalità principali

### Query cliniche in linguaggio naturale

Il backend espone endpoint conversazionali che permettono di formulare domande clinico-amministrative in italiano. La pipeline può:

- cercare pazienti per nome o identificativo;
- recuperare eventi clinici associati a un paziente;
- produrre il riepilogo di un evento;
- cercare pazienti o eventi per reparto/unità operativa;
- interrogare diagnosi, DRG, ricoveri, dimissioni e stato ADT;
- rispondere a query temporali come ricoveri di oggi, dimissioni degli ultimi giorni o ultimo ricovero.

### Normalizzazione e validazione

Prima di chiamare gli strumenti MCP, la pipeline applica un livello di normalizzazione e controllo:

- normalizzazione manuale tramite alias deterministici;
- normalizzazione semantica quando l'alias manuale non basta;
- gestione di sinonimi e descrizioni informali di reparto/unità operativa;
- normalizzazione di espressioni temporali relative tramite `app/date_normalizer.py`;
- validazione di reparti, stati ADT, DRG, eventi, pazienti e valori ammessi tramite `data/reference_data.json`;
- richiesta di chiarimenti quando il paziente non è identificato in modo sufficiente o quando un valore resta ambiguo/non valido.

### Integrazione con strumenti mock/MCP

Il file `server.py` implementa un server MCP mock basato su file JSON locali. FastAPI lo avvia tramite `app/mcp_client.py` e lo usa come sorgente tool-based per recuperare dati strutturati.

Gli strumenti principali includono:

- `list_patients`;
- `list_clinical_events`;
- `get_patient`;
- `search_patients_by_name`;
- `get_patients_by_uo`;
- `get_event_summary`;
- `get_patient_events`;
- `get_diagnosis_info`;
- `get_drg_info`;
- `get_department_occupancy`.

Sono presenti anche strumenti legacy per compatibilità, come `get_patients_by_department`, `get_patient_status`, `list_departments` e alcuni tool di aggiornamento che possono rispondere come non disponibili con il dataset mock attuale.

### Generazione lettere di dimissione

Le richieste esplicite di bozza dimissione vengono riconosciute prima del loop conversazionale generico. Il workflow dedicato:

- riconosce l'intent di generazione;
- estrae `eventCode`, `eventId` o `patientId`;
- usa MCP per cercare un paziente per nome quando manca un identificativo ma il nome è completo;
- recupera il record paziente/evento da `data/patients.json`;
- costruisce valori strutturati per anagrafica, evento, diagnosi, DRG, procedure e stato ADT;
- seleziona il template JSON di reparto da `templates/discharge_letters_structured/`;
- compila sezioni e campi controllati;
- usa `data/therapies.json` per sezioni di terapia quando applicabile;
- usa `data/discharge_structured_mock_data.json` per campi strutturati simulati non presenti nei dati principali;
- recupera evidenze narrative dai diari clinici tramite RAG patient-scoped e field-aware;
- produce una bozza Markdown e un `draft_json` modificabile a sezioni;
- restituisce metadati di qualità, copertura template e safety flags.

### RAG sui diari clinici

Il RAG clinico lavora sui diari anonimizzati, quando disponibili nel percorso previsto dal codice (`documents/clinical_notes_raw/`). L'ingestion estrae il codice evento dalla riga `Evento N: GSO_...` e lo collega al record corrispondente in `data/patients.json`.

Il retrieval è patient-scoped/event-scoped: dopo l'identificazione di paziente ed evento, i chunk vengono filtrati per `patient_id` ed `event_id`, poi interrogati con query mirate. Nel workflow dimissione sono presenti componenti field-aware che estraggono target dal template e cercano evidenze specifiche per sezione/campo.

Il RAG è usato soprattutto per:

- motivo del ricovero;
- decorso clinico;
- esami e procedure descritte nei diari;
- elementi anamnestici espliciti;
- dettagli narrativi coerenti con il paziente/evento corrente.

Il RAG non deve essere usato liberamente per sezioni controllate. Diagnosi, terapia, dati paziente/evento, stato finale, prognosi e campi prescrittivi devono restare guidati da dati strutturati, regole o completamento manuale. Se le evidenze non sono sufficienti, la bozza deve dichiarare il dato mancante o richiedere completamento medico, senza inventare informazioni.

### Valutazione qualità

Le risposte includono metadati utili per debug e revisione:

- `confidence`, compresa tra `0.0` e `1.0`;
- `quality_checks`;
- `tool_calls`;
- `workflow` e `workflow_steps` per il workflow dimissione;
- `draft_json.template_coverage`;
- `draft_json.validation_summary`;
- source tracking per sezioni/campi della bozza (`structured_event`, `structured_therapy`, `mock_structured_data`, `rag`, `field_aware_rag`, `manual_required`, ecc.);
- `narrative_debug` quando disponibile per sezioni narrative o diagnostiche.

## Architettura del progetto

Flusso ad alto livello:

```text
Utente
  -> endpoint FastAPI
  -> interpretazione richiesta
  -> normalizzazione/validazione
  -> recupero dati strutturati/MCP
  -> eventuale RAG sui diari clinici
  -> composizione risposta
  -> output markdown/JSON
```

Per le query cliniche generiche, `app/pipeline.py` usa il modello con tool use, normalizzazione semantica e validazione pre-MCP. Per le richieste di lettera di dimissione, la pipeline intercetta l'intent e delega a `app/services/discharge_service.py`.

Directory e file principali:

```text
sisca-be/
+-- app/
|   +-- main.py
|   +-- pipeline.py
|   +-- agent.py
|   +-- auth.py
|   +-- mcp_client.py
|   +-- normalizer.py
|   +-- date_normalizer.py
|   +-- patient_identity.py
|   +-- temporal_queries.py
|   +-- validator.py
|   +-- services/
|   |   +-- discharge_service.py
|   +-- rag/
+-- data/
|   +-- patients.json
|   +-- departments.json
|   +-- reference_data.json
|   +-- therapies.json
|   +-- discharge_structured_mock_data.json
+-- templates/
|   +-- discharge_letters_structured/
|       +-- cardiologia.json
|       +-- medicina.json
|       +-- utic.json
+-- tests/
+-- server.py
+-- pyproject.toml
+-- requirements.txt
```

Ruoli principali:

- `app/main.py`: applicazione FastAPI, lifespan, endpoint REST e SSE.
- `app/pipeline.py`: pipeline conversazionale principale, memoria conversazionale e routing verso workflow dimissione.
- `app/agent.py`: adattamento degli strumenti MCP al formato tool-use del modello e conversione dei risultati.
- `app/normalizer.py`, `app/date_normalizer.py`, `app/patient_identity.py`: normalizzazione semantica, date relative e identificazione paziente.
- `app/mcp_client.py`: comunicazione con il server MCP mock.
- `app/services/discharge_service.py`: orchestrazione della generazione lettere di dimissione.
- `app/rag/`: ingestion dei diari clinici, retrieval, template strutturati, field-aware RAG e rendering bozze.
- `data/`: dataset mock e dati strutturati di supporto.
- `templates/discharge_letters_structured/`: template JSON per reparto.
- `tests/`: test unitari e di integrazione.

## Generazione assistita di lettere di dimissione

La generazione assistita è un workflow separato dalla chat generica. Una richiesta come `Genera lettera di dimissione per GSO_2022003045` viene riconosciuta da `app/discharge_intent.py` e gestita da `app/services/discharge_service.py`.

### Fonti usate

1. Dati strutturati paziente/evento

La fonte primaria è `data/patients.json`. Da qui vengono recuperati, quando presenti:

- dati anagrafici;
- identificativi paziente;
- codice evento ed event ID;
- reparto/unità operativa;
- data di ricovero e data di fine evento;
- diagnosi principale e secondarie;
- DRG;
- procedure codificate;
- stato ADT.

2. Template JSON di reparto

Ogni reparto supportato ha un template in `templates/discharge_letters_structured/`. I template definiscono titolo, sezioni, campi, tipo sezione e policy di sorgente/generazione. I file presenti sono:

- `cardiologia.json`;
- `medicina.json`;
- `utic.json`.

La struttura della lettera deriva dal template JSON, non dal RAG. Il renderer produce una bozza Markdown e una rappresentazione JSON a sezioni.

3. File strutturati aggiuntivi

Il workflow usa anche:

- `data/therapies.json`, per dati di terapia associati agli eventi testati;
- `data/discharge_structured_mock_data.json`, per campi strutturati simulati non disponibili nei dati principali.

I campi provenienti dal mock strutturato vengono marcati con source/safety flag dedicati, per renderli distinguibili dai dati clinici principali.

4. RAG sui diari clinici

Il RAG arricchisce sezioni narrative, in particolare:

- motivo del ricovero;
- decorso clinico;
- esami e procedure citati nei diari;
- elementi anamnestici se espliciti e coerenti;
- dati narrativi rilevanti per il template.

Non tutte le sezioni vengono generate dal RAG. Diagnosi, terapia, dati paziente/evento, stato finale e prognosi sono controllati da dati strutturati, regole o policy di template. Le sezioni manuali o prescrittive possono restare `da completare a cura del medico` quando non esiste una fonte strutturata affidabile.

### Output

La risposta del workflow dimissione può includere:

- `answer`: bozza Markdown o messaggio di chiarimento;
- `draft_markdown`: lettera in Markdown;
- `draft_json`: rappresentazione strutturata con paziente, evento, diagnosi, procedure, sezioni, coverage e validation summary;
- `draft_type`: `discharge_letter`;
- `draft_format`: `markdown`;
- `workflow`: `discharge_draft`;
- `workflow_steps`: step eseguiti;
- `confidence` e `quality_checks`.

### Eventi testati

Nel dataset sono presenti eventi usati per testare la generazione:

- `GSO_2022003045`: UTIC Ragusa, evento concluso con exitus (`adt.status = deceduto`);
- `GSO_2021008784`: Cardiologia Ragusa, evento dimesso (`adt.status = dimesso`);
- `GSO_2022004399`: Medicina Generale, evento trasferito (`adt.status = trasferito`).

## Esempi di richieste

```text
Genera lettera di dimissione per GSO_2022003045
Genera lettera di dimissione per GSO_2021008784
Genera lettera di dimissione per GSO_2022004399
Riepilogo evento GSO_2026000001
Mostrami gli eventi di Mario Rossi
Quali pazienti sono ricoverati in Cardiologia?
Mostrami i ricoveri di oggi
Mostrami le dimissioni degli ultimi 7 giorni
Che DRG ha l'evento GSO_2026000001?
Qual è la diagnosi dell'evento GSO_2026000001?
```

## API

### Endpoint

| Metodo | Path | Descrizione |
|---|---|---|
| `GET` | `/health` | Stato del backend e lista degli strumenti MCP caricati |
| `POST` | `/query` | Query conversazionale autenticata |
| `GET` | `/query/stream` | Variante SSE della query conversazionale |
| `GET` | `/docs` | Swagger UI generata da FastAPI |

`POST /query` riceve:

```json
{
  "question": "Genera lettera di dimissione per GSO_2021008784",
  "conversation_id": "chat-demo"
}
```

La risposta include sempre:

```json
{
  "answer": "...",
  "tool_calls": [],
  "iterations": 0,
  "model": "discharge-draft-builder",
  "confidence": 0.85,
  "quality_checks": []
}
```

Per le lettere di dimissione possono essere presenti anche `draft_markdown`, `draft_json`, `draft_type`, `draft_format`, `workflow` e `workflow_steps`.

### Autenticazione

`POST /query` e `GET /query/stream` richiedono header:

```text
Authorization: Bearer <JWT_TOKEN>
```

La configurazione supporta:

- `JWT_SECRET` + `JWT_ALGORITHM` per token HMAC;
- `JWT_PUBLIC_KEY` + `JWT_ALGORITHM` per token firmati con chiave pubblica.

Dal JWT vengono estratti, se presenti, identificativo medico, ruolo e token aziendale opzionale. La memoria conversazionale è isolata per coppia `(doctor_id, conversation_id)`.

## Setup

Requisiti:

- Python `>=3.10`;
- dipendenze in `requirements.txt` o `pyproject.toml`;
- `ANTHROPIC_API_KEY`;
- configurazione JWT.

Installazione con `pip`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Su PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Variabili d'ambiente minime:

```text
ANTHROPIC_API_KEY=...
JWT_SECRET=...
JWT_ALGORITHM=HS256
```

In alternativa a `JWT_SECRET`, usare `JWT_PUBLIC_KEY` con un algoritmo compatibile.

## Avvio

```bash
uvicorn app.main:app --reload --port 8000
```

All'avvio FastAPI:

1. verifica la presenza di `ANTHROPIC_API_KEY`;
2. avvia il server MCP mock (`server.py`) tramite stdio;
3. inizializza il client MCP;
4. inizializza il client Anthropic async;
5. espone le API su `http://localhost:8000`.

Esempio `curl`:

```bash
curl -X POST http://localhost:8000/query \
  -H "Authorization: Bearer <JWT_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"question": "Riepilogo evento GSO_2026000001", "conversation_id": "demo"}'
```

Streaming SSE:

```bash
curl -N "http://localhost:8000/query/stream?question=Genera%20lettera%20di%20dimissione%20per%20GSO_2021008784&conversation_id=demo" \
  -H "Authorization: Bearer <JWT_TOKEN>"
```

## Test

Il progetto usa `pytest`:

```bash
python -m pytest
```

I test coprono, tra le altre aree:

- endpoint e schemi API;
- autenticazione JWT;
- normalizzazione date e reparti;
- memoria conversazionale;
- query temporali e di reparto;
- ingestion e retrieval dei diari clinici;
- template strutturati;
- generazione bozze di dimissione;
- field-aware RAG;
- coerenza clinica e controlli qualità sulle bozze.

## Note tecniche

- Il modello configurato per il loop conversazionale è `claude-haiku-4-5-20251001`.
- Il workflow dimissione usa un identificativo interno di modello `discharge-draft-builder` per indicare che la risposta è generata da pipeline dedicata.
- Il loop agentico generico usa al massimo 10 iterazioni.
- Le query temporali cliniche vengono risolte in modo deterministico prima del loop LLM quando possibile.
- Il sistema non deve inventare informazioni cliniche: in caso di dati mancanti usa messaggi come `dato non disponibile` o `da completare a cura del medico`.
- I dati clinici nel repository sono mock/demo e servono solo per sviluppo, test e presentazione.
