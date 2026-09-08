# Capitolo 7 — Analisi statistiche aggiuntive

Generato: 2026-08-26. Dati grezzi completi: `data/eval_scenarios/chapter7_raw_data.json`
(15 scenari, sintesi narrativa reale Claude in entrambe le condizioni — parole
chiave e semantico — con zero fallback rule-based residui, verificato).
Script: `scripts/chapter7_data_collection.py` (raccolta dati, Fasi 1/3/5-strutturato/7)
e `scripts/chapter7_stats_analysis.py` (Fasi 3/5/6/7 automatiche).

Punti 5 (secondo annotatore) e 6 (latenza end-to-end) restano fuori scope,
già dichiarati come limiti — non trattati qui.

---

## 0. Riepilogo dei risultati già calcolati nelle fasi precedenti (per contesto)

| Misura | Parole chiave | Semantico |
|---|---|---|
| Esperimento 1 — Terapia consigliata (solo Cardio/Medicina, rendering dati strutturati) | 100% (21/21) | n/a (non toccato dal retrieval) |
| Esperimento 1 — Fattori di rischio (solo UTIC, rendering dati strutturati) | 100% (36/36) | n/a |
| Recall@5 aggregato (reason_for_admission + clinical_course, Day 2) | ~29,8% (15/54... nella run precedente) | ~78,4% |
| End-to-end fatti chiave, reason_for_admission (Day 3, run precedente) | 44,7% (21/47) | 55,3% |
| End-to-end fatti chiave, clinical_course (Day 3, run precedente) | 8,9% (4/45) | 13,3% |

Le due righe "Esperimento 1" sono un test di rendering tautologico (i dati
vengono ritrasferiti dal ground truth stesso in `data/therapies.json` /
`data/discharge_structured_mock_data.json`): 100% è il risultato atteso, non
un'evidenza di qualità del sistema — riportato qui solo per completezza.

Le righe successive sono i numeri già riportati in tesi da run precedenti.
Il rilancio consolidato di questa sessione (sotto) usa una run pulita più
recente (zero fallback verificato su tutte le 15×2 condizioni) e i numeri
per-fatto risultano leggermente diversi (naturale non-determinismo di Claude
reale + una correzione di un fallback di rete nella run precedente): li
riporto come nuova run di riferimento più affidabile per le fasi 2/4/5/6 sotto,
mantenendo la stessa direzione del risultato (semantico sistematicamente
migliore).

**Nuova run pulita (questa sessione), per-fatto:**

| Sezione | Parole chiave | Semantico |
|---|---|---|
| reason_for_admission | 42,6% (20/47) | 57,4% (27/47) |
| clinical_course | 11,1% (5/45) | 15,6% (7/45) |
| **Combinato** | **27,2% (25/92)** | **37,0% (34/92)** |

---

## FASE 2 — Precision / Recall / F1 dell'estrazione (fatti chiave)

**Metodologia.** Recall è quella già calcolata automaticamente sopra
(CORRETTO / (CORRETTO+SBAGLIATO) sui fatti attesi in `ground_truth_narrative.json`).
Precision è stata calcolata con **lettura manuale, frase per frase**, dei 60
testi completi generati (15 scenari × 2 sezioni × 2 metodi, meno 3 casi
`missing_after_search` con testo placeholder esclusi): per ciascuna frase
fattuale (escluse le frasi standard di chiusura tipo *"Il ricovero è pertanto
correlato alla necessità di..."*, template fisso ripetuto in quasi ogni testo
e non valutabile come contenuto specifico del caso), ho giudicato se
corrisponde ad almeno uno dei fatti attesi nel ground truth. Precision =
(frasi che corrispondono a un fatto atteso) / (frasi fattuali totali).

Questa è un'annotazione a **singolo revisore** (limite dichiarato, coerente
col punto 5 fuori scope) — non un conteggio automatico a parole chiave, per
evitare l'errore di misurare di nuovo un puro rendering.

| Metodo | Precision | Recall | F1 |
|---|---|---|---|
| Parole chiave | 37,0% (37/100 frasi) | 27,2% (25/92 fatti) | 31,4% |
| Semantico | 34,8% (47/135 frasi) | 37,0% (34/92 fatti) | 35,9% |

**Provenienza dei dati.** Recall è ricavata direttamente dal campo `per_fact`
(esiti CORRETTO/SBAGLIATO) in `data/eval_scenarios/chapter7_raw_data.json` —
dato grezzo persistito e riverificabile con uno script in qualsiasi momento.
Precision non ha un dato grezzo persistito a parte: è il risultato
dell'annotazione manuale frase-per-frase descritta sopra; sono stati salvati
solo gli aggregati finali (in questo file), non le classificazioni per-frase
sottostanti — un giudizio qualitativo già svolto, non ricalcolabile da uno
script.

**Osservazione.** Il semantico ha F1 più alto nonostante precision
leggermente più bassa: i testi semantici sono sistematicamente più lunghi e
dettagliati (135 frasi fattuali totali contro 100 del parole-chiave, su
identico numero di scenari), includendo più dettagli veri ma non
esplicitamente nella lista dei "fatti chiave" attesi (es. parametri vitali,
esiti di esami di controllo) — questo abbassa la precision in senso stretto
(rispetto alla lista dei fatti attesi) senza indicare invenzione di contenuto
(vedi Fase 4).

---

## FASE 3 — Metriche di retrieval (oltre a recall@5)

Calcolate automaticamente da `scripts/chapter7_stats_analysis.py` sugli stessi
27 scenario/sezione applicabili per metodo (3 scenario/sezione esclusi come
N/D: nessun chunk rilevante nel corpus per quel chunker, stessa convenzione
già usata per il recall@5).

| Metrica | Parole chiave | Semantico |
|---|---|---|
| Precision@5 (media per-query) | 32,3% | 21,5% |
| Recall@5 (micro) | 27,8% (15/54) | 78,4% (29/37) |
| Recall@5 (macro, media per-query) | 29,8% | 75,9% |
| F1@5 (media per-query) | 26,6% | 32,0% |
| MRR | 0,353 | 0,470 |
| nDCG@5 | 0,251 | 0,521 |

Precision@5 più bassa per il semantico è coerente con recall molto più alta:
il semantico recupera quasi tutti i chunk rilevanti disponibili (spesso
esauriti prima del quinto risultato), quindi il resto dei 5 slot è occupato da
chunk non rilevanti-per-i-fatti-attesi ma comunque pertinenti al paziente. MRR
e nDCG@5, che pesano l'ordinamento, favoriscono chiaramente il semantico su
entrambi gli assi.

---

## FASE 4 — Precision/hallucination rate sul testo finale

**Metodologia.** Per ciascuna delle stesse frasi fattuali della Fase 2, ho
verificato se il contenuto specifico della frase è riscontrabile in almeno uno
dei chunk di evidenza realmente usati dalla pipeline per quella sezione —
l'unione di (a) il top-5 misurato per la Fase 3 e (b)
`narrative_debug.accepted_evidence_preview`, il log interno della pipeline
reale che traccia i chunk effettivamente accettati durante la sintesi. Ho
usato l'unione delle due fonti perché **per la condizione parole chiave, la
sezione reason_for_admission risulta con 0 chunk accettati nel log interno in
12 scenari su 15**, pur producendo testo corretto: la sintesi in questi casi
ricade su evidenza recuperata ma non passata dalla soglia di accettazione
interna (percorso di fallback nel codice di produzione) — un log interno vuoto
non equivale quindi a "nessuna evidenza disponibile", ed è per questo che le
due fonti sono state combinate. Frasi non riscontrabili in nessuna delle due
fonti sono contate come "non supportate". 2 testi (entrambi condizione parole
chiave, reason_for_admission) sono stati esclusi dal denominatore perché
nessuna delle due fonti forniva alcuna evidenza da controllare (N/D genuino,
non zero automaticamente contato come non supportato).

| Metodo | Frasi non supportate / totale valutabile | Tasso |
|---|---|---|
| Parole chiave | 6/96 | 6,3% |
| Semantico | 7/135 | 5,2% |

**Nota di onestà metodologica.** "Non supportata dall'evidenza misurata" non
equivale a "falsa": diverse frasi non supportate erano comunque cliniche­mente
plausibili e in alcuni casi verificabili come vere in altre parti della
cartella clinica dello stesso paziente (es. dettagli anagrafici/anamnestici
recuperati da un'altra sezione). Il tasso misura la **tracciabilità** del
testo rispetto al proprio retrieval dichiarato, non la sua veridicità clinica
assoluta — è comunque la metrica corretta per un sistema RAG, dove la
tracciabilità (poter risalire da un'affermazione al documento sorgente) è
proprio ciò che giustifica l'uso del RAG invece della generazione libera.

Entrambi i metodi mostrano un tasso di frasi non supportate basso (5-6%): il
problema dominante del sistema, in questi dati, è la **copertura incompleta**
dei fatti attesi (recall basso, specialmente su clinical_course), non
l'invenzione di contenuto.

---

## FASE 5 — Calibrazione confidence vs correttezza

**Nota preliminare importante.** Per le sezioni narrative, `confidence` in
`_review_metadata()` (`app/rag/structured_discharge_template.py`) è un valore
**fisso per `source`** (es. `source=rag` → sempre 0,6; `source=mixed` → sempre
0,75), non una stima continua caso per caso. Il confronto sotto è quindi tra
bucket discreti di confidence, non una vera correlazione punto-per-punto.

I dati di calibrazione per i campi strutturati (terapia/fattori di rischio)
**non erano mai stati salvati** dalla run originale di
`evaluate_discharge_scenarios.py` (nessun campo confidence veniva raccolto in
quello script): sono stati ricalcolati in questa sessione con un rilancio
deterministico, senza alcuna chiamata Claude (stesso costo nullo, stessa
logica della run originale) — non è un nuovo giro di generazione narrativa.

| Categoria | n corretto | n sbagliato | confidence media (corretto) | confidence media (sbagliato) | Test |
|---|---|---|---|---|---|
| Strutturato — terapia | 21 | 0 | 0,900 | n/d | n/d (0 errori: accuratezza 100%, tautologico) |
| Strutturato — fattori di rischio | 36 | 0 | 0,550 | n/d | n/d (0 errori: accuratezza 100%, tautologico) |
| Narrativo — parole chiave | 25 | 67 | 0,720 | 0,613 | Mann-Whitney U=1192,5, p=0,0005 |
| Narrativo — semantico | 34 | 58 | 0,719 | 0,652 | Mann-Whitney U=1429,0, p=0,0000 |

Per le due categorie strutturate non c'è alcun errore nel campione (100%
accuratezza, atteso per un test di rendering tautologico): nessun confronto
possibile, riportato per completezza.

Per le sezioni narrative, la confidence media è significativamente più alta
nei casi corretti che in quelli sbagliati, per entrambi i metodi (p<0,001) —
nonostante la natura discreta/per-bucket del valore, il sistema **tende** a
essere più sicuro quando ha ragione, un segnale di calibrazione debole ma
presente. Il segnale è probabilmente guidato dal fatto che `source=mixed`
(confidence 0,75, usato per reason_for_admission) è correlato ad accuratezza
migliore di `source=rag` (confidence 0,6, usato per clinical_course) — quindi
la "calibrazione" osservata riflette in parte una differenza sistematica tra
sezioni più che una vera stima di incertezza caso per caso.

---

## FASE 6 — Test statistico appaiato: parole chiave vs semantico

**Per-fatto (McNemar esatto).**

n=92 fatti appaiati (reason_for_admission + clinical_course, 15 scenari):

| | Semantico corretto | Semantico sbagliato |
|---|---|---|
| **Parole chiave corretto** | 25 | 0 |
| **Parole chiave sbagliato** | 9 | 58 |

McNemar esatto (binomiale su 9 coppie discordanti, tutte a favore del
semantico): **p = 0,0039** (significativo a α=0,05).

**Recall@5 (bootstrap appaiato).**

n=27 scenario/sezione appaiati e applicabili in entrambe le condizioni:

- Parole chiave: media 29,8% — Semantico: media 75,9%
- Differenza osservata (semantico − parole chiave): **+46,2%**
- IC 95% bootstrap (10.000 resample): **[+21,9%, +68,1%]** — esclude lo zero.

**Conclusione onesta.** Con questo campione (15 scenari), sia il vantaggio
per-fatto sia quello di recall@5 del retrieval semantico risultano
statisticamente significativi. Va notato che tutte le 9 coppie discordanti
per-fatto vanno nella stessa direzione (mai il contrario): questo è un pattern
forte anche a campione ridotto, ma resta comunque un solo esperimento su un
dataset sintetico di 15 scenari — la significatività statistica non sostituisce
una validazione più ampia su dati reali.

---

## FASE 7 — Tempo di esecuzione del retrieval

| Metodo | Tempo medio per scenario (2 sezioni misurate) |
|---|---|
| Parole chiave | 48,1 s |
| Semantico | 17,6 s |

**Nota importante.** Gli embedding dei chunk erano già in cache da run
sperimentali precedenti (`.cache/semantic_retrieval_experiment_embeddings.pkl`):
il tempo "semantico" misurato qui riflette query encoding + ranking su
embedding già pronti, **non** il costo one-off di embedding dell'intero
corpus clinico (che va contabilizzato separatamente se si valuta un
deployment reale). Il tempo "parole chiave" più alto è verosimilmente dovuto
al pooling multi-target (una query per ogni sotto-campo della sezione, non
una sola) richiesto per replicare fedelmente il comportamento di produzione,
non a un costo computazionale intrinsecamente più oneroso del metodo lessicale.

---

## Riepilogo dei limiti di questa analisi (da citare esplicitamente in tesi)

1. Le Fasi 2 e 4 si basano su annotazione manuale a singolo revisore (stesso
   limite già dichiarato per il punto 5, secondo annotatore, fuori scope).
2. Il campione resta 15 scenari sintetici: la significatività statistica
   della Fase 6 non implica generalizzabilità a dati clinici reali.
3. La confidence esposta dal sistema è per-bucket (per `source`), non una
   vera stima continua — la Fase 5 lo riflette esplicitamente.
4. Il tempo di retrieval semantico (Fase 7) esclude il costo one-off di
   embedding dell'intero corpus, già ammortizzato dalla cache di run precedenti.
