# Controllo indipendente — 3 scenari (uno per reparto)

Nessun esito (CORRETTO/SBAGLIATO) riportato di proposito. Solo: nota originale, fatti attesi, testo generato (entrambe le condizioni: parole chiave e semantico).

---

## 1. Cardiologia Ragusa — GSO_2024003398 (scenario "deceduto")

### Nota clinica originale (documents/clinical_notes_raw/eval_scenarios/cardiologia_ragusa_scenario06.txt)

```
Data 22/03/2024 07:30
Paziente iperteso, dislipidemico, diabetico tipo 2, fumatore attivo, con pregresso infarto
miocardico 8 anni fa (angioplastica su coronaria destra), giunto in PS in condizioni critiche
per dolore toracico intenso insorto un'ora prima, seguito da rapido deterioramento emodinamico.
All'ingresso: paziente pallido, sudato, PA 75/45 mmHg, FC 118 bpm, SpO2 88% in O2 ad alti flussi.
Rantoli crepitanti diffusi su tutto l'ambito polmonare.
ECG: sopraslivellamento ST esteso in sede antero-settale-apicale.
Diagnosi: infarto miocardico acuto esteso anteriore con shock cardiogeno.
Si inizia infusione di Noradrenalina e Dobutamina, si esegue intubazione orotracheale per
insufficienza respiratoria ipossiemica.
Si esegue coronarografia urgente: occlusione trombotica del tratto prossimale dell'arteria
discendente anteriore, malattia coronarica trivasale.
Si esegue angioplastica primaria con impianto di stent medicato su discendente anteriore,
flusso finale TIMI 2.
Si posiziona contropulsatore aortico (IABP) per shock refrattario.
Si ricovera in Cardiologia/UTIC per prosecuzione delle cure intensive.

[...22-25/03/2024: shock cardiogeno refrattario a triplice supporto aminico, insufficienza
renale acuta oligurica, aritmie ventricolari ripetitive...]

Data 25/03/2024 02:15
Alle ore 01:50 comparsa di arresto cardiocircolatorio in fibrillazione ventricolare refrattaria.
Iniziata rianimazione cardiopolmonare secondo protocollo ACLS con defibrillazioni ripetute e
somministrazione di farmaci vasoattivi, senza ripristino di attività elettrica e meccanica
efficace. Alle ore 02:15, dopo 25 minuti di manovre rianimatorie senza risposta, si constata
il decesso del paziente.
```

### Fatti attesi (ground_truth_narrative.json → key_facts)

**reason_for_admission:**
- shock cardiogeno
- IMA esteso anteriore

**clinical_course:**
- angioplastica primaria su discendente anteriore
- contropulsatore aortico (IABP)
- decesso per arresto cardiocircolatorio refrattario

### Testo generato dal sistema

**reason_for_admission — condizione "parole chiave":**
> Il paziente è stato ricoverato presso la Cardiologia di Ragusa il 22 marzo 2024 per infarto miocardico acuto esteso anteriore complicato da shock cardiogeno refrattario. All'ingresso presentava un quadro clinico critico con compromissione emodinamica severa, che ha reso necessario il ricovero in regime di emergenza e il monitoraggio intensivo. È stato sottoposto a intervento di angioplastica coronarica primaria con impianto di stent sulla coronaria discendente anteriore nello stesso giorno di ammissione. Il ricovero è pertanto correlato alla necessità di gestione ospedaliera specialistica del quadro clinico acuto.

**reason_for_admission — condizione "semantico":**
> Il paziente è stato ricoverato presso la Cardiologia di Ragusa il 22 marzo 2024 in condizioni critiche per infarto miocardico acuto esteso anteriore con shock cardiogeno refrattario. Insorto all'improvviso con dolore toracico intenso seguito da rapido deterioramento emodinamico. All'ammissione presentava anamnesi significativa per ipertensione arteriosa, dislipidemia, diabete mellito tipo 2, fumo attivo e pregresso infarto miocardico trattato 8 anni prima con angioplastica coronarica. Il quadro clinico ha richiesto sedazione, intubazione e supporto emodinamico massimale con ricorso a contropulsazione aortica, nonostante il quale la situazione è rimasta refrattaria agli interventi terapeutici. Il ricovero è pertanto correlato alla necessità di gestione ospedaliera specialistica del quadro clinico acuto.

**clinical_course — condizione "parole chiave":**
> Il paziente è stato ricoverato il 22 marzo 2024 con diagnosi di infarto miocardico acuto esteso anteriore complicato da shock cardiogeno refrattario. Nella stessa data è stata eseguita angioplastica coronarica primaria con impianto di stent su arteria discendente anteriore. Nonostante l'intervento di rivascolarizzazione, il paziente ha sviluppato uno stato di shock cardiogeno refrattario, richiedendo sedazione e intubazione con supporto emodinamico massimale mediante noradrenalina e dobutamina associate a contropulsazione aortica. Nel corso della degenza si è verificato un progressivo peggioramento emodinamico caratterizzato da ipotensione refrattaria all'incremento del supporto aminico e da acidosi metabolica in ulteriore deterioramento. Nonostante l'escalation terapeutica con triplice supporto aminico, lo shock cardiogeno si è mantenuto refrattario a ogni intervento, determinando l'evoluzione fatale del caso. Nonostante la gestione intensiva, l'evento si è concluso con exitus.

**clinical_course — condizione "semantico":**
> Il paziente è stato ricoverato il 22 marzo 2024 presso la Cardiologia di Ragusa con diagnosi di infarto miocardico acuto esteso anteriore complicato da shock cardiogeno refrattario. È stato sottoposto a procedura di angioplastica coronarica primaria con impianto di stent sulla arteria discendente anteriore nella giornata del ricovero. Nonostante l'intervento di rivascolarizzazione e l'instaurazione di un supporto emodinamico massimale con dopamina, noradrenalina e dobutamina associato a contropulsazione aortica, il quadro clinico si è progressivamente deteriorato. Il paziente è stato mantenuto sedato e intubato. Tuttavia, lo shock cardiogeno ha persistito refrattario alla triplice terapia inotropa e al supporto meccanico. Dopo 25 minuti di manovre rianimatorie senza risposta, è stato constatato il decesso del paziente il 25 marzo 2024. È stata completata la documentazione relativa al decesso secondo le procedure previste.

---

## 2. UTIC Ragusa — GSO_2024006643 (scenario "dimesso", Takotsubo)

### Nota clinica originale (documents/clinical_notes_raw/eval_scenarios/utic_ragusa_scenario04.txt)

```
Data 01/08/2024 12:00
Paziente giunta in PS per dolore toracico intenso ad insorgenza improvvisa poco dopo aver
ricevuto una notizia di grave lutto familiare, associato a dispnea.
PA 155/90 mmHg, FC 105 bpm, SpO2 95% in aa.
ECG: sopraslivellamento ST in sede antero-laterale.
Troponina I elevata (850 ng/L).
Si esegue coronarografia urgente: albero coronarico indenne da lesioni significative, non
occlusioni.
Ventricolografia: acinesia medio-apicale con ballooning apicale caratteristico, ipercinesia
basale compensatoria.
Diagnosi: cardiomiopatia da stress (sindrome di Takotsubo).
Si ricovera in UTIC per monitoraggio.

Data 02/08/2024: Si inizia terapia con Bisoprololo a basso dosaggio e Ramipril.

Data 03/08/2024 09:15
Ecocardiogramma di controllo: persistente ballooning apicale con FE stimata 40%, in linea
con il quadro di Takotsubo.

Data 04/08/2024 09:00
Colloquio psicologico proposto vista la componente di stress emotivo scatenante.
Consulenza psicologica accettata dalla paziente.

Data 05/08/2024 09:30
Ecoscopia di controllo: miglioramento della cinetica apicale rispetto al controllo precedente.

Data 06/08/2024 09:30
Si dimette in buone condizioni cliniche generali con terapia domiciliare: Bisoprololo 1.25 mg,
Ramipril 2.5 mg. Indicato controllo cardiologico ambulatoriale con ecocardiogramma a
4-6 settimane. Consegnata lettera di dimissione ed indicazione al supporto psicologico
ambulatoriale.
```

### Fatti attesi (ground_truth_narrative.json → key_facts)

**reason_for_admission:**
- dolore toracico dopo grave stress emotivo
- sopraslivellamento ST
- coronarie indenni da lesioni significative

**clinical_course:**
- ballooning apicale (sindrome di Takotsubo)
- miglioramento della cinetica ventricolare
- consulenza psicologica

### Testo generato dal sistema

**reason_for_admission — condizione "parole chiave":**
> Il paziente è stato ricoverato presso l'Unità di Terapia Intensiva Cardiologica per dolore toracico acuto. L'esecuzione della coronarografia ha escluso la presenza di stenosi coronariche significative, mentre il quadro clinico e strumentale risultava compatibile con cardiomiopatia da stress (sindrome di Takotsubo) verosimilmente scatenata da stress emotivo. È stato necessario il ricovero in ambiente di monitoraggio intensivo per la valutazione diagnostica completa e il controllo clinico della sintomatologia. Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto.

**reason_for_admission — condizione "semantico":**
> Il paziente è stato ricoverato presso l'UTIC il 1° agosto 2024 a causa di dolore toracico intenso ad insorgenza improvvisa, insorto poco dopo aver ricevuto notizia di grave lutto familiare, associato a dispnea. Il quadro clinico era compatibile con cardiomiopatia da stress (sindrome di Takotsubo), confermato da coronarografia negativa per stenosi significative. Il ricovero in unità di terapia intensiva cardiologica era necessario per il monitoraggio emodinamico e il controllo della sintomatologia. Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto.

**clinical_course — condizione "parole chiave":**
> *(testo non generato — placeholder di sistema)*
> "da completare a cura del medico"
> — metadati: `source: missing_after_search`, `confidence: 0.25`, `evidence_level: low`, `safety_flags: [narrative_evidence_not_found, extended_narrative_not_generated, missing_after_structured_and_field_search]`

**clinical_course — condizione "semantico":**
> Il paziente è stato ricoverato presso l'Unità di Terapia Intensiva Cardiologica per dolore toracico, con successiva diagnosi di cardiomiopatia da stress in contesto di stress emotivo. Durante la degenza è stato mantenuto un monitoraggio telemetrico continuo per valutare il rischio aritmico nella fase acuta. L'attività elettrocardiografica ha mostrato progressivo miglioramento nel corso della degenza. L'ecocardiografia di controllo ha documentato miglioramento della cinetica apicale rispetto agli esami precedenti. Il paziente ha mantenuto stabilità emodinamica, con persistenza di lieve dolore toracico residuo al momento della dimissione.

---

## 3. Medicina Generale — GSO_2023006654 (scenario "dimesso", pielonefrite)

### Nota clinica originale (documents/clinical_notes_raw/eval_scenarios/medicina_generale_scenario03.txt)

```
Data 08/07/2023 16:45
Paziente giunto in PS per febbre elevata (TC 39.5 C) con brividi scuotenti, dolore lombare
destro e disuria da 2 giorni.
PA 105/65 mmHg, FC 102 bpm, SpO2 97% in aa.
Manovra di Giordano positiva a destra. Addome trattabile.
Esame urine: leucocituria e batteriuria significative. Esami ematici: leucocitosi neutrofila,
creatinina 1.8 mg/dL (basale non nota, verosimile danno renale acuto).
Diagnosi: pielonefrite acuta destra con danno renale acuto.
Si eseguono urinocoltura ed emocolture. Si inizia idratazione ev e terapia antibiotica
empirica con Piperacillina/Tazobactam 4.5 g x3/die ev.
Si ricovera in Medicina Generale.

Data 09/07/2023: Creatinina 1.5 mg/dL, in riduzione con l'idratazione.
Data 10/07/2023: Sfebbrato dalle ultime 18 ore. Creatinina 1.1 mg/dL.
Data 11/07/2023: Urinocoltura positiva per Escherichia coli sensibile alla terapia in atto.
Data 12/07/2023: Apiretico da 48 ore. Funzione renale rientrata nella norma
(creatinina 0.9 mg/dL). Si programma switch a terapia antibiotica orale.

Data 13/07/2023 09:30
Si dimette in buone condizioni cliniche generali con terapia domiciliare: Ciprofloxacina
500 mg x2/die per ulteriori 5 giorni. Indicato controllo delle urine e della funzione
renale dal medico curante a fine terapia antibiotica.
```

### Fatti attesi (ground_truth_narrative.json → key_facts)

**reason_for_admission:**
- febbre con brividi
- dolore lombare destro
- pielonefrite acuta
- danno renale acuto

**clinical_course:**
- terapia antibiotica (piperacillina/tazobactam)
- normalizzazione della funzione renale
- urinocoltura positiva per Escherichia coli

### Testo generato dal sistema

**reason_for_admission — condizione "parole chiave":**
> Il paziente è stato ricoverato in Medicina Generale il 08 luglio 2023 per pielonefrite acuta destra con danno renale acuto, complicata da sepsi da Escherichia coli. Il quadro clinico ha richiesto monitoraggio ospedaliero intensivo e trattamento antibiotico mirato per la gestione dell'infezione delle vie urinarie e il controllo della funzionalità renale. Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto.

**reason_for_admission — condizione "semantico":**
> Il paziente è stato ricoverato presso il Dipartimento di Medicina Generale per pielonefrite acuta destra con danno renale acuto, complicata da sepsi da Escherichia coli. All'accesso in Pronto Soccorso presentava febbre elevata (39,5 °C) con brividi, dolore lombare destro e disuria insorti due giorni prima del ricovero, quadro clinico che ha necessitato di ospedalizzazione e monitoraggio. Durante la degenza il dolore lombare ha mostrato progressivo miglioramento e la diuresi si è mantenuta adeguata. Il ricovero è pertanto correlato alla necessità di inquadramento e trattamento ospedaliero del quadro clinico acuto.

**clinical_course — condizione "parole chiave":**
> Il paziente è stato ricoverato in Medicina Generale in data 8 luglio 2023 con diagnosi di pielonefrite acuta destra associata a danno renale acuto e sepsi da Escherichia coli. Durante la degenza, il quadro clinico ha mostrato un andamento progressivamente favorevole. All'ingresso era presente febbre (temperatura corporea 38.1 °C) con dolore lombare. Nel corso della degenza il dolore lombare ha presentato un miglioramento graduale e sostenuto. La diuresi si è mantenuta valida durante l'ospedalizzazione. Le condizioni generali del paziente sono risultate compatibili con la dimissione in data 13 luglio 2023.

**clinical_course — condizione "semantico":**
> Il paziente è stato ricoverato il 08 luglio 2023 presso il reparto di Medicina Generale con diagnosi di pielonefrite acuta destra associata a danno renale acuto, complicata da sepsi da Escherichia coli. Durante la degenza di cinque giorni, il paziente ha mostrato un progressivo miglioramento clinico con ripresa della diuresi. Il dolore lombare, inizialmente presente, ha presentato ulteriore riduzione nel corso della ospedalizzazione. Le condizioni generali si sono stabilizzate, permettendo la dimissione del paziente in data 13 luglio 2023 in condizioni cliniche migliorate rispetto al ricovero.
