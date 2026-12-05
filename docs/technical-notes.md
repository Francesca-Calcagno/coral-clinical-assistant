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

Il server espone anche 4 MCP *resource* in sola lettura (`file:///patients.json`, `file:///departments.json`, `patient://{patient_id}`, `event://{event_id}`, definite in [server.py:255-294](../server.py#L255-L294)). **Sono codice presente ma non integrato nel sistema**: `app/mcp_client.py` non le legge e non le espone al modello — il backend consuma solo i tool, mai le resource. Non vanno considerate una funzionalità attiva.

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

Oltre al retrieval semantico, `app/rag/` include moduli dedicati di estrazione ed analisi mirata, distinti dal recupero narrativo:

- `discharge_numeric_field_extractor.py`: estrazione numerica esatta per campi del template strutturato. **È la fonte del valore `source: "numeric_extractor"`** che compare nella tabella di confidence per sezione/campo (vedi sezione "Response Quality Evaluation Mechanism", §3.1) — un riferimento che prima non era spiegato in nessun'altra parte del README;
- `discharge_clinical_field_extractor.py`: estrazione di campi booleani/fattori di rischio clinico dal testo dei diari;
- `discharge_clinical_consistency.py`: controlli di coerenza clinica applicati alla generazione delle sezioni strutturate;
- `discharge_temporal_reasoner.py`: verifica di compatibilità temporale per campi numerici della dimissione;
- `discharge_template_profiler.py`: profilazione automatica della policy di generazione (dati strutturati vs RAG vs completamento manuale) per sezione/campo del template.

Questi cinque moduli hanno ciascuno una suite di test dedicata (`tests/test_discharge_numeric_field_extractor.py`, `tests/test_discharge_clinical_field_extractor.py`, `tests/test_discharge_clinical_consistency.py`, `tests/test_discharge_temporal_reasoner.py`, `tests/test_discharge_template_profiler.py`), quindi non sono codice sperimentale o inutilizzato. Restano però descritti qui solo a livello di scopo: il comportamento esatto (soglie, regole di coerenza, casi limite) non è stato verificato riga per riga come per il meccanismo di `confidence`/`quality_checks` nella sezione dedicata più sotto.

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

## Response Quality Evaluation Mechanism

Questa sezione documenta **come vengono effettivamente calcolati** i campi `confidence` e
`quality_checks` restituiti dall'API. È una descrizione del codice esistente, non una
specifica di progetto: dove il codice è ambiguo o apparentemente incompleto, il fatto è
segnalato esplicitamente come **incerto**.

Va chiarito subito un punto che vale per tutta la sezione: nel backend esistono **due
nozioni distinte di `confidence`**, che non comunicano tra loro:

1. il `confidence` **di risposta** (top-level della `QueryResponse`), definito in
   `app/schemas.py:23` con vincolo `ge=0.0, le=1.0`;
2. il `confidence` **di sezione/campo** della bozza di dimissione, annidato dentro
   `draft_json.sections[*].confidence`, `draft_json.sections[*].fields[*].confidence` e
   `draft_json.validation_summary.overall_confidence`.

Il secondo **non viene mai propagato** nel primo: nel workflow dimissione il `confidence`
top-level è un valore costante (vedi §1.5).

### 1. Il campo `confidence` (top-level)

Non esiste una singola formula globale. Il valore che arriva al client dipende da **quale
dei cinque rami** della pipeline ha risolto la domanda. `app/pipeline.py` valuta i rami
nell'ordine seguente e ritorna al primo che risponde.

#### 1.1 Ramo agentico LLM — unica euristica con formula

È l'unico punto in cui il `confidence` è *calcolato*. Funzione:
`compute_confidence` in [app/evaluator.py:12-39](../app/evaluator.py#L12-L39), invocata da
[app/pipeline.py:223](../app/pipeline.py#L223).

Firma: `compute_confidence(answer, tool_calls, iterations, has_tool_errors)`.

Algoritmo esatto, nell'ordine in cui è scritto nel codice:

| Passo | Condizione | Effetto sul punteggio |
|---|---|---|
| Base | sempre | `confidence = 0.75` |
| 1 | `has_tool_errors` è `True` | `-0.30` |
| 2 | `tool_calls` è una lista vuota | `-0.15` |
| 3 | `iterations >= 4` | `+0.05` |
| 4 | `iterations >= 7` | `-0.10` (cumulativo con il passo 3) |
| 5 | l'answer in minuscolo contiene `"non posso"` **o** `"non so"` **o** `"non disponibile"` | `confidence = min(confidence, 0.65)` — è un **tetto**, non una sottrazione |
| 6 | `confidence < 0` | ritorna `0.0` |
| 7 | `confidence > 1` | ritorna `1.0` |
| 8 | altrimenti | ritorna `round(confidence, 2)` |

Osservazioni verificabili sul codice, rilevanti per una descrizione accurata:

- **`has_tool_errors` è un booleano, non un conteggio.** È calcolato a
  [app/pipeline.py:222](../app/pipeline.py#L222) come
  `any(call.get("error") for call in tool_calls_log)`. Un tool fallito e otto tool falliti
  producono esattamente la stessa penalità di `-0.30`. Il *numero* di tool falliti non
  entra nella formula.
- **Anche `tool_calls` pesa solo per la sua non-vuotezza.** Il numero di tool chiamati,
  i loro nomi e i loro risultati non influenzano il punteggio.
- **Nessun campo mancante, nessuna evidenza RAG entra in questa formula.** La funzione
  riceve solo `answer` (usata unicamente per la ricerca di sottostringhe del passo 5),
  `tool_calls`, `iterations`, `has_tool_errors`. Non ha accesso né ai campi
  `requires_completion`, né ai conteggi accepted/partial/rejected del RAG.
- I passi 3 e 4 si sommano: con `iterations >= 7` l'effetto netto è `+0.05 - 0.10 = -0.05`.
- **Il valore massimo raggiungibile da questa funzione è `0.80`**; `1.0` è irraggiungibile
  per questo ramo. L'insieme dei valori possibili è discreto e piccolo:

  | tool errors | tool chiamati | iterations | risultato |
  |---|---|---|---|
  | no | sì | 1-3 | `0.75` |
  | no | sì | 4-6 | `0.80` |
  | no | sì | 7-10 | `0.70` |
  | sì | sì | 1-3 / 4-6 / 7-10 | `0.45` / `0.50` / `0.40` |
  | no | no | 1-3 / 4-6 / 7-10 | `0.60` / `0.65` / `0.55` |
  | sì | no | 1-3 / 4-6 / 7-10 | `0.30` / `0.35` / `0.25` |

  (il tetto del passo 5, quando scatta, riduce a `0.65` solo i valori superiori a `0.65`)

- Precisazione sulla raggiungibilità delle righe "tool chiamati = no": nel loop di
  `run_query` ogni blocco `tool_use` accoda **sempre** una voce a `tool_calls_log`, anche
  quando fallisce (tool inesistente, identità paziente insufficiente, errore di validazione,
  eccezione MCP: [app/pipeline.py:254, 271, 290, 332](../app/pipeline.py#L254)); e il loop
  prosegue oltre la prima iterazione solo se `stop_reason == "tool_use"`. Ne segue che
  `iterations >= 2` implica `tool_calls` non vuota. Le combinazioni "nessun tool + iterazioni
  multiple" della tabella sono quindi calcolabili dalla formula ma **non raggiungibili** in
  esecuzione: nella pratica il caso senza tool vale `0.60` (o `0.30` con errori, che però a
  sua volta richiede una voce in log, quindi anch'esso irraggiungibile).

- Nota di correttezza minore: i rami di clamp (passi 6 e 7) ritornano prima
  dell'arrotondamento, ma con le costanti attuali non sono raggiungibili.
- Il test di riferimento è [tests/test_evaluator.py](../tests/test_evaluator.py), che verifica
  solo due soglie (`>= 0.7` nel caso pulito, `< 0.6` con errore tool): la tabella dei valori
  esatti sopra non è coperta da test.

#### 1.2 Query temporali deterministiche — valore fisso

`answer_temporal_query` in
[app/temporal_queries.py:61-132](../app/temporal_queries.py#L61-L132). Nessun calcolo:

- `1.0` — su ogni intent temporale risolto (`latest_admission`, `earliest_admission`,
  `admissions_on_date`, `discharges_on_date`, `admissions_in_range`, `discharges_in_range`);
- `0.0` — se il tool `list_clinical_events` non è tra i tool MCP disponibili
  ([temporal_queries.py:80](../app/temporal_queries.py#L80));
- `0.0` — se la chiamata al tool solleva un'eccezione
  ([temporal_queries.py:88](../app/temporal_queries.py#L88)).

Il `1.0` è assegnato **indipendentemente dal numero di record trovati**: anche una lista
vuota di risultati produce `confidence = 1.0`. La motivazione implicita nel codice è che il
calcolo è deterministico sui dati strutturati, non che il risultato sia clinicamente ricco.

#### 1.3 Query su posti letto / occupazione reparto — valore fisso

`answer_department_occupancy_query` in
[app/department_queries.py:45-85](../app/department_queries.py#L45-L85):

- `1.0` — occupazione recuperata da `get_department_occupancy`;
- `0.0` — tool non disponibile o eccezione durante il recupero.

#### 1.4 Guardrail di identificazione paziente — valore fisso

- `0.0` — identificazione paziente insufficiente prima di qualsiasi chiamata tool
  ([app/pipeline.py:134-141](../app/pipeline.py#L134-L141));
- `0.0` — `search_patients_by_name` restituisce zero match oppure più di un match; la
  pipeline interrompe il loop agentico
  ([app/pipeline.py:305-312](../app/pipeline.py#L305-L312), logica in
  `_search_patients_guardrail`, [app/pipeline.py:369-395](../app/pipeline.py#L369-L395)).

#### 1.5 Workflow lettera di dimissione — derivato da `overall_confidence`

`handle_discharge_draft_request` in
[app/services/discharge_service.py:47-210](../app/services/discharge_service.py#L47-L210):

- `0.0` — in tutti i rami di chiarimento/errore (identificativo mancante, ricerca MCP senza
  risultato univoco, ricerca ambigua, identificativo non risolto);
- **il valore di `draft_json.validation_summary.overall_confidence`** su ogni bozza generata
  con successo ([discharge_service.py:192](../app/services/discharge_service.py#L192)).

> **Nota storica:** fino a una revisione precedente di questo file, il valore era una
> **costante hardcoded a `0.85`**, del tutto scollegata dalla composizione reale della
> bozza. È stata sostituita con `overall_confidence` — la media aritmetica non pesata dei
> confidence di sezione/campo descritta al §3.2 — così che il `confidence` top-level rifletta
> almeno in parte quante sezioni sono strutturate/RAG-supportate rispetto a quante restano
> `manual_required`. Per il fixture di test di riferimento (evento `GSO_2021008784`, 10
> sezioni) il valore effettivo è **`0.65`**, non più `0.85`. Il collegamento resta comunque
> quello descritto al §3.2: una **media non pesata**, non una misura calibrata di rischio
> clinico — vedi anche il limite discusso al §6.3.

La qualità reale della bozza, sezione per sezione, resta comunque osservabile solo nei campi
annidati descritti al §3 (`draft_json.sections[*].confidence`,
`draft_json.validation_summary`).

### 2. I `quality_checks`

`quality_checks` è tipizzato come `list[str]` ([app/schemas.py:24](../app/schemas.py#L24)).

**Nota terminologica necessaria per non descriverli male:** nonostante il nome, non sono
asserzioni con esito pass/fail. Non esiste nel codice alcuna struttura tipo
`{check_name, passed, detail}`, né un registro di controlli eseguiti. Sono **stringhe
descrittive in italiano, emesse condizionalmente**: un controllo "non fallisce", semplicemente
la sua stringa compare o non compare nella lista. Il client non può distinguere
programmaticamente una nota positiva da una negativa se non facendo matching sul testo.

#### 2.1 Ramo agentico LLM

`build_quality_checks` in [app/evaluator.py:42-70](../app/evaluator.py#L42-L70), invocata da
[app/pipeline.py:224](../app/pipeline.py#L224). Stessi quattro parametri di `compute_confidence`.

| # | Condizione di emissione | Stringa |
|---|---|---|
| 1 | `tool_calls` vuota | `"Nessun tool è stato utilizzato per questa risposta."` |
| 2 | `has_tool_errors` | `"Almeno un tool ha restituito un errore o una risposta invalida."` |
| 3 | `iterations >= 5` | `"Il modello ha richiesto molte iterazioni; potrebbe esserci incertezza nella decisione sui tool o nei dati."` |
| 4 | `elif iterations == 1 and tool_calls` | `"Risposta prodotta rapidamente con un singolo ciclo di tool."` |
| 5 | `"non posso"` o `"non so"` nell'answer minuscola | `"Il modello ha espresso incertezza nel contenuto della risposta."` |
| 6 | nessuna delle precedenti ha prodotto note | `"Nessuna anomalia di qualità rilevata. Risposta coerente con i dati disponibili."` |

Dettagli esatti rilevanti:

- I controlli 3 e 4 sono in `if/elif`: sono mutuamente esclusivi, e per
  `iterations` pari a 2, 3 o 4 non viene emessa alcuna nota sulle iterazioni.
- **Asimmetria rispetto a `compute_confidence`, presente nel codice:** il controllo 5 cerca
  solo `"non posso"` e `"non so"`, mentre il passo 5 di `compute_confidence` cerca anche
  `"non disponibile"`. Una risposta contenente solo `"non disponibile"` riceve quindi il
  tetto di confidence a `0.65` ma **nessuna** nota di qualità corrispondente. Non è
  documentato nel codice se si tratti di una scelta o di una dimenticanza: **incerto**.
- Le soglie sulle iterazioni differiscono tra le due funzioni (`>= 4` / `>= 7` per la
  confidence, `>= 5` / `== 1` per le note). Anche qui non c'è commento che giustifichi il
  disallineamento: **incerto**.
- La ricerca è per sottostringa su testo grezzo, quindi soggetta a falsi positivi
  (es. "non sono presenti allergie" contiene `"non so"`).

#### 2.2 Guardrail di pipeline

Liste a **un solo elemento**, che sostituiscono interamente l'output di `build_quality_checks`:

- `"Identificazione paziente insufficiente: nessun tool clinico chiamato."`
  ([app/pipeline.py:140](../app/pipeline.py#L140))
- `"Ricerca paziente senza risultati: nessun tool clinico successivo chiamato."`
  ([app/pipeline.py:382](../app/pipeline.py#L382))
- `"Ricerca paziente ambigua: nessun tool clinico successivo o RAG chiamato."`
  ([app/pipeline.py:392](../app/pipeline.py#L392))

#### 2.3 Query temporali

[app/temporal_queries.py](../app/temporal_queries.py), liste a un elemento:

- `"Query temporale clinica bloccata: tool eventi non disponibile."` (riga 80)
- `"Query temporale clinica bloccata: errore recupero eventi ({exc})."` (riga 88, con il
  testo dell'eccezione interpolato)
- `"Query temporale clinica risolta deterministicamente."` (righe 95, 99, 105, 107, 112,
  121, 130 — stringa identica per tutti e sei gli intent)

#### 2.4 Query su posti letto

[app/department_queries.py](../app/department_queries.py), liste a un elemento:

- `"Query posti letto bloccata: get_department_occupancy non disponibile."` (riga 60)
- `"Query posti letto bloccata: errore recupero occupazione ({exc})."` (riga 77)
- `"Query posti letto risolta con get_department_occupancy, senza RAG."` (riga 84)

#### 2.5 Workflow lettera di dimissione

[app/services/discharge_service.py](../app/services/discharge_service.py). Nei rami di errore la
lista ha sempre due elementi: `"Workflow dimissione attivato."` più uno tra:

| Stringa | Condizione |
|---|---|
| `"Ricerca paziente tramite MCP senza risultato univoco: nessuna bozza generata."` | lookup MCP in errore o zero match (riga 78) |
| `"Ricerca paziente tramite MCP ambigua: nessuna bozza generata."` | più di un match (riga 89) |
| `"Identificativo univoco mancante: nessuna bozza generata."` | nessun identificativo estraibile dalla domanda (riga 103) |
| `"Identificativo ambiguo: nessuna bozza generata."` | `ValueError` il cui messaggio contiene `"ambig"` (riga 156) |
| `"Identificativo non risolto: nessuna bozza generata."` | qualunque altro `ValueError` durante il caricamento record/template (riga 159) |

Nel ramo di successo ([discharge_service.py:193-204](../app/services/discharge_service.py#L193-L204))
la lista ha **sempre esattamente sei elementi**, nell'ordine:

1. `"Workflow dimissione attivato."` — costante.
2. `"Dati strutturati recuperati da patients.json."` — costante, **emessa
   incondizionatamente**: non verifica il file effettivamente letto né la completezza dei
   dati.
3. Unico elemento realmente condizionale: se
   `field_rag_summary["targets_with_evidence"] > 0` →
   `"Contenuto narrativo recuperato tramite RAG field-aware patient-scoped."`, altrimenti
   `"RAG field-aware non disponibile o senza evidenze: fallback legacy disponibile."`
   Il conteggio proviene da `field_evidence_summary`
   ([app/rag/discharge_field_evidence_builder.py:36-43](../app/rag/discharge_field_evidence_builder.py#L36-L43)),
   che conta i target con almeno un chunk di evidenza. **La soglia è "almeno un target con
   evidenza"**, non una misura di copertura.
4. `"Template JSON strutturato di reparto compilato."` — costante.
5. `"Copertura template: {draft_sections_total}/{template_sections_total} sezioni presenti."`
   — unico check con contenuto numerico. I due valori vengono da
   `structured_template_coverage`
   ([app/rag/structured_discharge_template.py:176-189](../app/rag/structured_discharge_template.py#L176-L189)),
   che confronta i titoli di sezione normalizzati tra template e bozza. La stringa
   **non segnala mai un fallimento**: i campi `missing_sections`, `extra_sections` e
   `all_template_sections_present` esistono ma restano solo dentro
   `draft_json.template_coverage`.
6. `"Bozza da validare a cura del medico."` — costante.

Un'eccezione durante la costruzione delle evidenze RAG viene catturata a
[discharge_service.py:137-138](../app/services/discharge_service.py#L137-L138) e finisce in
`draft_json.field_aware_rag.error`, **non** nei `quality_checks`.

### 3. Confidence per sezione e per campo (dentro `draft_json`)

Livello separato dal §1, presente solo nel workflow dimissione.

#### 3.1 Tabella di lookup

`_review_metadata` in
[app/rag/structured_discharge_template.py:2375-2397](../app/rag/structured_discharge_template.py#L2375-L2397),
applicata alle sezioni (riga 408) e ai campi (riga 563). Non è una formula: è un
**dizionario di casi sul valore della stringa `source`**, valutato dall'alto verso il basso.

| `source` | Guardia aggiuntiva | confidence | evidence_level | safety_flags aggiunti |
|---|---|---|---|---|
| `structured`, `structured_event`, `structured_therapy` | `not requires_completion` | `0.9` | high | — |
| `structured_derived` | `not requires_completion` | `0.8` | medium | — |
| `structured_plus_rag` | `not requires_completion` | `0.75` | medium | `rag_patient_scoped` |
| `mock_structured_data` | `not requires_completion` | `0.55` | low | `mock_structured_data` |
| `mixed` | `not requires_completion` | `0.75` | medium | `rag_patient_scoped` |
| `rag` | **nessuna** | `0.6` | medium | `rag_patient_scoped` |
| `field_aware_rag` | **nessuna** | `0.65` | medium | `field_aware_patient_scoped` |
| `numeric_extractor` | **nessuna** | `0.7` | medium | `field_aware_patient_scoped` |
| `field_aware_rag_partial` | **nessuna** | `0.45` | low | `field_aware_patient_scoped`, `partial_rag_evidence` |
| `missing_after_search` | **nessuna** | `0.25` | low | `missing_after_structured_and_field_search` |
| fallback (`manual_required` e ogni altro valore) | — | `0.2` | low | `requires_medical_completion` |

Il caso "paziente deceduto" **non ha un ramo proprio in questa tabella**: è gestito a monte,
in `_build_section`
([structured_discharge_template.py:330-335](../app/rag/structured_discharge_template.py#L330-L335)),
che per `adt_status == "deceduto"` imposta il contenuto a `EXITUS_INSTRUCTIONS`,
`source = "structured_event"`, `requires_completion = False` e il flag
`not_applicable_exitus`. La combinazione ricade quindi sulla prima riga della tabella e
ottiene `0.9` / high. (Una tabella diversa, con un ramo esplicito su `EXITUS_INSTRUCTIONS`,
esiste in `discharge_service.py` ma non è raggiungibile: vedi §6.1.)

**Anomalia da segnalare, non da interpretare:** i rami strutturati sono condizionati da
`and not requires_completion`, mentre i rami `rag`, `field_aware_rag`, `numeric_extractor`,
`field_aware_rag_partial` e `missing_after_search` **non lo sono**. Di conseguenza un campo
con `source = "field_aware_rag"` riceve `confidence = 0.65` anche quando il codice lo marca
esplicitamente `requires_completion = True`
([structured_discharge_template.py:522-525](../app/rag/structured_discharge_template.py#L522-L525)).
Se sia voluto (il valore è comunque tracciato da RAG, quindi "medium") o una svista, **il
codice non lo dice: incerto.**

#### 3.2 `overall_confidence`

`_build_validation_summary` in
[app/services/discharge_service.py:578-617](../app/services/discharge_service.py#L578-L617):

```python
confidence_values = [sezione.confidence per ogni sezione] + [campo.confidence per ogni campo]
overall = round(sum(confidence_values) / len(confidence_values), 2)  # 0.0 se lista vuota
```

È una **media aritmetica non pesata** che mescola nello stesso insieme sezioni e campi. Ne
segue che una sezione con molti campi pesa più di una sezione senza campi, e che la sezione
contenitore contribuisce con il proprio valore *in aggiunta* a quello dei suoi campi. Non
c'è normalizzazione né ponderazione per criticità clinica.

Questo stesso valore `overall` è ora anche quello restituito come `confidence` top-level
della risposta API per il workflow dimissione (§1.5).

Nello stesso dizionario, `"safe_for_review": True`
([discharge_service.py:616](../app/services/discharge_service.py#L616)) è **hardcoded**: non è
il risultato di alcuna verifica. Analogamente, in `_build_draft_json` i flag di
`draft_json.safety` (`uses_structured_data`, `uses_patient_scoped_rag`,
`legacy_rag_available`, `requires_medical_validation`, `no_cross_patient_retrieval`) sono
costanti `True` ([discharge_service.py:371-379](../app/services/discharge_service.py#L371-L379));
gli unici due calcolati sono `mockData` (da `_uses_mock_structured_data`) e
`uses_field_aware_rag`.

### 4. Scoring delle evidenze RAG (accepted / partial / rejected)

Questo è il livello più elaborato del sistema, ed è quello in cui esiste una **vera formula
pesata**. Va però riportato con precisione il suo ambito: **non alimenta il `confidence`
top-level**. Determina quali snippet sopravvivono alla selezione, quindi indirettamente il
valore di `source` di una sezione/campo, e quindi il valore letto nella tabella del §3.1.

Funzione: `score_evidence_snippet` in
[app/rag/discharge_narrative_evidence.py:142-196](../app/rag/discharge_narrative_evidence.py#L142-L196).

```text
weighted = 0.30 * section_relevance
         + 0.18 * target_match
         + 0.22 * specificity
         + 0.18 * completeness
         + 0.12 * temporal
         + explicit_term_boost
         - penalty

score = round(max(0.0, min(1.0, weighted)), 2)
```

I cinque pesi sommano a `1.00`; `explicit_term_boost` e `penalty` sono termini additivi
esterni alla somma pesata, per cui il risultato grezzo può uscire da `[0,1]` ed è quindi
clampato. Le componenti sono calcolate da `_section_relevance_score`, `_target_match_score`,
`_clinical_specificity_score`, `_completeness_score`, `_temporal_score` e `_safety_penalty`
nello stesso file.

Soglie di tier, da `_tier_thresholds`
([discharge_narrative_evidence.py:207-218](../app/rag/discharge_narrative_evidence.py#L207-L218)),
dipendenti dal profilo di sezione:

| profilo | soglia `accepted` | soglia `partial` |
|---|---|---|
| `short_narrative` | 0.55 | 0.35 |
| `extended_narrative` | 0.50 | 0.30 |
| `history_narrative` | 0.58 | 0.35 |
| `diagnostic_text` | 0.55 | 0.35 |
| `prognosis` | 0.50 | 0.30 |
| default (`generic_narrative`) | 0.58 | 0.35 |

Il profilo è scelto da `_profile_for` (riga 221) per parole chiave nel titolo/chiave di
sezione, con priorità alla prognosi, poi al `generation_mode` dichiarato nel template.

Assegnazione del tier:

1. **Hard rejection prioritaria** (`_hard_rejection_reason`, riga 199), che ignora del tutto
   lo score: snippet vuoto o corrispondente al pattern di metadati
   (`source_file:`, `note_datetime:`, `entry_index:`, `event_code:`, `score:`,
   `score_reason:`, `text:`) → `snippet_rejected_low_quality`; snippet giudicato troncato da
   `_is_incomplete` → `snippet_rejected_as_incomplete`.
2. `score >= soglia accepted` → `accepted`.
3. `score >= soglia partial` → `partial`.
4. altrimenti → `rejected`, con motivo da `_rejection_reason` (riga ~440) tra cui
   `snippet_rejected_low_quality`, `snippet_rejected_as_incomplete`,
   `snippet_rejected_as_prescriptive`, `snippet_rejected_as_procedural`,
   `snippet_rejected_wrong_section`, o il default `snippet_rejected_low_score`.

Regola speciale per il profilo `diagnostic_text`
([riga 171-172](../app/rag/discharge_narrative_evidence.py#L171-L172)): se il contesto è
numerico ma lo snippet non contiene alcuna cifra, lo score viene forzato a
`soglia_accepted - 0.01`, cioè declassato al massimo a `partial`.

L'aggregazione avviene in `select_narrative_evidence`
([righe 98-139](../app/rag/discharge_narrative_evidence.py#L98-L139)), che restituisce un
`NarrativeEvidenceSelection` con `accepted_snippets`, `partial_snippets`,
`rejected_snippets`, `rejected_count` e `rejection_flags`. Il metodo `to_safety_flags`
(riga 91) aggiunge il flag `narrative_evidence_not_specific_enough` quando non c'è alcuno
snippet accettato ma almeno uno rifiutato.

**I conteggi accepted/partial/rejected non vengono mai trasformati in un numero.** Non
esiste nel codice una funzione che faccia, ad esempio,
`confidence = accepted / (accepted + partial + rejected)`. Il loro effetto è
puramente *categoriale*: presenza di testo accettato → `source` narrativo (`rag`, `mixed`,
`field_aware_rag`); testo solo parziale o sintesi fallita → `missing_after_search` o
`field_aware_rag_partial`; e solo a quel punto la tabella del §3.1 assegna un numero. I
conteggi grezzi restano visibili in `draft_json.sections[*].narrative_debug`, quando
presente.

### 5. Indice dei file e delle funzioni

| Cosa | File | Simbolo |
|---|---|---|
| Euristica confidence (ramo LLM) | [app/evaluator.py](../app/evaluator.py) | `compute_confidence` (righe 12-39) |
| Note di qualità (ramo LLM) | [app/evaluator.py](../app/evaluator.py) | `build_quality_checks` (righe 42-70) |
| Orchestrazione e scelta del ramo | [app/pipeline.py](../app/pipeline.py) | `run_query` (righe 80-336) |
| Guardrail ricerca paziente | [app/pipeline.py](../app/pipeline.py) | `_search_patients_guardrail` (righe 369-395) |
| Confidence/checks temporali | [app/temporal_queries.py](../app/temporal_queries.py) | `answer_temporal_query` (righe 61-132) |
| Confidence/checks posti letto | [app/department_queries.py](../app/department_queries.py) | `answer_department_occupancy_query` (righe 45-85) |
| Confidence/checks dimissione | [app/services/discharge_service.py](../app/services/discharge_service.py) | `handle_discharge_draft_request` (righe 47-210) |
| Media delle confidence di bozza | [app/services/discharge_service.py](../app/services/discharge_service.py) | `_build_validation_summary` (righe 578-617) |
| Tabella confidence sezione/campo | [app/rag/structured_discharge_template.py](../app/rag/structured_discharge_template.py) | `_review_metadata` (righe 2375-2397) |
| Copertura template | [app/rag/structured_discharge_template.py](../app/rag/structured_discharge_template.py) | `structured_template_coverage` (righe 176-189) |
| Formula pesata scoring evidenze | [app/rag/discharge_narrative_evidence.py](../app/rag/discharge_narrative_evidence.py) | `score_evidence_snippet` (righe 142-196) |
| Soglie di tier | [app/rag/discharge_narrative_evidence.py](../app/rag/discharge_narrative_evidence.py) | `_tier_thresholds` (righe 207-218) |
| Selezione e aggregazione tier | [app/rag/discharge_narrative_evidence.py](../app/rag/discharge_narrative_evidence.py) | `select_narrative_evidence` (righe 98-139) |
| Riepilogo evidenze field-aware | [app/rag/discharge_field_evidence_builder.py](../app/rag/discharge_field_evidence_builder.py) | `field_evidence_summary` (righe 36-43) |
| Contratto di risposta | [app/schemas.py](../app/schemas.py) | `QueryResponse` (righe 18-30) |
| Test esistenti sull'euristica | [tests/test_evaluator.py](../tests/test_evaluator.py) | 4 test, solo su soglie |

### 6. Punti incerti o apparentemente incompleti

Elencati separatamente per non mescolarli con quanto è invece verificato sopra.

1. **Codice morto o non raggiungibile in `discharge_service.py`.** Esiste una **seconda**
   tabella di confidence, `_section_review_metadata`
   ([righe 564-575](../app/services/discharge_service.py#L564-L575)), con valori diversi dalla
   tabella del §3.1: non contempla `structured_derived`, `mock_structured_data`,
   `field_aware_rag`, `numeric_extractor`, `missing_after_search`, e tratta `mixed` come
   `0.75`. È invocata solo da `_markdown_sections_to_json` (riga 430) e da
   `_synthesize_sections_for_review` (riga 540). Nel flusso attuale:
   - `_markdown_sections_to_json` è raggiungibile solo se `sections is None` (riga 321), ma
     `_build_draft_json` è chiamato sempre passando `sections=synthesized_sections`;
   - `check_template_section_coverage` (riga 387) è raggiungibile solo se
     `template_source != "structured_json"` (riga 322-325), ma
     `load_structured_discharge_template_info` imposta sempre `"structured_json"`
     ([structured_discharge_template.py:92](../app/rag/structured_discharge_template.py#L92)) e
     il ramo alternativo solleva `ValueError` prima
     ([discharge_service.py:123-126](../app/services/discharge_service.py#L123-L126));
   - `_synthesize_sections_for_review` **non è chiamata da nessuna parte** nel repository.

   Non è chiaro se si tratti di residui di una versione markdown-based precedente o di
   percorsi previsti per un futuro fallback: **incerto**. Ai fini della tesi, la tabella che
   descrive il comportamento osservabile è quella del §3.1.

2. **Sintesi narrativa disattivata nel flusso di risposta.** A
   [discharge_service.py:170](../app/services/discharge_service.py#L170) si trova
   `synthesized_sections = draft_sections`, cioè un passthrough. Il modulo
   `synthesize_section_with_claude` è importato (riga 23) ma usato solo dentro
   `_synthesize_sections_for_review`, che non viene invocata. Se questo sia uno stato
   transitorio o una scelta deliberata di sicurezza, il codice non lo documenta: **incerto**.

3. **Il collegamento tra i due livelli di confidence esiste ma è una media grezza, non una
   misura di rischio clinico.** Da una revisione successiva del codice, il `confidence`
   top-level della lettera di dimissione è stato allineato a `overall_confidence` (§1.5,
   §3.2) invece di restare una costante `0.85`. Resta però vero che si tratta di una **media
   aritmetica non pesata** tra confidence di sezione e di campo, senza alcuna ponderazione
   per criticità clinica (una sezione anagrafica pesa quanto una diagnosi) né alcuna soglia
   che segnali esplicitamente "troppe sezioni incomplete". Il numero riportato è quindi più
   affidabile della costante precedente, ma non va letto come una probabilità calibrata di
   correttezza della bozza.

4. **Valori delle costanti non giustificati.** `0.75` come base del ramo agentico,
   `-0.30` per gli errori tool, `0.65` come tetto di incertezza, i valori `0.9/0.8/0.75/...`
   della tabella `_review_metadata` per sezione/campo, e i pesi
   `0.30/0.18/0.22/0.18/0.12` dello scoring evidenze non hanno nel repository alcun commento,
   docstring, test di calibrazione o riferimento a una validazione empirica. Vanno descritti
   come **parametri fissati a priori dallo sviluppatore**, non come valori calibrati.

5. **Nessun test copre i rami a valore fisso o la propagazione di `overall_confidence`.**
   `tests/test_evaluator.py` verifica solo `compute_confidence` e `build_quality_checks`. I
   valori `1.0` e `0.0` dei rami temporale/occupazione/identità paziente non sono coperti da
   test dedicati alla confidence, e non esiste un test che verifichi esplicitamente
   l'uguaglianza tra il `confidence` top-level della risposta dimissione e
   `draft_json.validation_summary.overall_confidence` (il test esistente,
   [tests/test_discharge_query_integration.py](../tests/test_discharge_query_integration.py),
   verifica solo che il valore osservato per un fixture specifico sia `0.65`, senza asserire
   la relazione generale tra i due campi).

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
|   +-- department_queries.py
|   +-- discharge_intent.py
|   +-- evaluator.py
|   +-- reference.py
|   +-- schemas.py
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
- `app/department_queries.py`: risoluzione deterministica delle query su posti letto/occupazione reparto, senza passare dal loop LLM.
- `app/discharge_intent.py`: riconoscimento delle richieste di bozza dimissione ed estrazione di `eventCode`/`eventId`/`patientId` dalla domanda.
- `app/evaluator.py`: euristica di `confidence` e generazione dei `quality_checks` per il ramo conversazionale agentico (vedi sezione "Response Quality Evaluation Mechanism").
- `app/reference.py`: caricamento cached dei valori canonici da `data/reference_data.json`, usati da normalizzazione e validazione.
- `app/schemas.py`: modelli Pydantic della richiesta/risposta API (`QueryRequest`, `QueryResponse`, `ToolCall`).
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

Oltre al retrieval narrativo, il workflow usa moduli dedicati di estrazione numerica, estrazione di fattori di rischio clinico, controlli di coerenza clinica, verifica di compatibilità temporale e profilazione automatica della policy di generazione — dettagliati nella sezione ["RAG sui diari clinici"](#rag-sui-diari-clinici) sopra.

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
Chi è stato l'ultimo ricoverato ? 
Chi c'è al reparto cuore? 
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
  "confidence": 0.65,
  "quality_checks": []
}
```

Per le lettere di dimissione possono essere presenti anche `draft_markdown`, `draft_json`, `draft_type`, `draft_format`, `workflow` e `workflow_steps`. Il valore di `confidence` corrisponde a `draft_json.validation_summary.overall_confidence` (vedi [sezione "Response Quality Evaluation Mechanism"](#response-quality-evaluation-mechanism), §1.5 e §3.2) e varia da bozza a bozza in base a quante sezioni sono strutturate/RAG-supportate rispetto a quante restano `manual_required`; `0.65` è il valore osservato per il fixture di test di riferimento, non una costante.

### Autenticazione

`POST /query` e `GET /query/stream` richiedono header:

```text
Authorization: Bearer <JWT_TOKEN>
```

La configurazione supporta:

- `JWT_SECRET` + `JWT_ALGORITHM` per token HMAC;
- `JWT_PUBLIC_KEY` + `JWT_ALGORITHM` per token firmati con chiave pubblica.

Dal JWT vengono estratti, se presenti, identificativo medico, ruolo e token aziendale opzionale. La memoria conversazionale è isolata per coppia `(doctor_id, conversation_id)`.

## Audit Logging

Distinto dal logging di debug (modulo `logging`, usato ad esempio in
`app.evaluator`, `app.services.discharge_service` e
`app.rag.discharge_narrative_synthesizer`), il backend mantiene un audit
log strutturato e persistente per le azioni clinicamente rilevanti, pensato
per restare consultabile nel tempo (chi ha fatto cosa, quando, su quale
paziente/evento, con quale esito) e non per il debug del processo in corso.

Il meccanismo è implementato in `app/audit.py` tramite la funzione
`audit_log(doctor_id, conversation_id, action_type, patient_id=None,
event_id=None, outcome="success", detail=None)`.

**Cosa registra.** Ogni chiamata scrive una riga JSON con i campi:

- `timestamp` — istante UTC in formato ISO 8601;
- `doctor_id` — identificativo del medico (dal JWT);
- `conversation_id` — identificativo della conversazione;
- `action_type` — tipo di azione (es. `run_query`, `mcp_tool:<nome_tool>`, `discharge_draft_generated`);
- `patient_id` — identificativo paziente, quando disponibile;
- `event_id` — identificativo evento, quando disponibile;
- `outcome` — `"success"` o `"error"`;
- `detail` — metadati strutturati aggiuntivi specifici dell'azione (mai testo libero, vedi sotto).

**Dove persiste.** Le righe vengono accodate (append-only, JSON Lines) al
file `logs/audit.jsonl` nella root del progetto; la cartella `logs/` viene
creata automaticamente se non esiste.

**Dove viene invocato nella pipeline:**

- `app/pipeline.py`, funzione `run_query` — registra un evento
  `run_query` per ogni richiesta gestita dalla pipeline: `outcome="error"`
  se `_run_query` solleva un'eccezione, `outcome="success"` con
  `detail={"iterations", "confidence", "tool_call_count"}` in caso contrario.
  Questo è il punto d'ingresso comune sia per `POST /query` sia per
  `GET /query/stream`.
- `app/agent.py`, funzione `call_mcp_tool_with_audit` — invocata da
  `app/pipeline.py` nel loop di esecuzione dei tool MCP, una volta per
  ogni tool chiamato dal modello. Registra un evento `mcp_tool:<nome_tool>`
  con `patient_id`/`event_id` (quando presenti negli argomenti normalizzati)
  e `outcome` pari a `"error"` se la chiamata MCP solleva un'eccezione o se
  il risultato ha `isError`, `"success"` altrimenti.
- `app/services/discharge_service.py`, funzione
  `handle_discharge_draft_request` — registra un evento
  `discharge_draft_generated` dopo la generazione di una bozza di lettera
  di dimissione, con `patient_id`, `event_id` e
  `detail={"event_code", "department"}`.

**Perché il testo libero della domanda non viene mai registrato.** `detail`
deve contenere solo identificativi e metadati strutturati (`patient_id`,
`event_id` e simili), mai la domanda (`question`) posta dal medico in linguaggio
naturale. La scelta è motivata dalla privacy: `GET /query/stream` riceve
`question` come parametro nella query string dell'URL (vedi sezione
[API](#api)), quindi il testo della domanda può già finire in punti come
log di webserver/proxy, cronologia del browser o strumenti di monitoring
di rete — scriverlo anche nell'audit log ne moltiplicherebbe l'esposizione
senza necessità, dato che gli identificativi strutturati sono sufficienti a
ricostruire chi ha fatto cosa.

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

Il progetto raccoglie attualmente **308 test** (verificabile con `pytest --collect-only -q`).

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
