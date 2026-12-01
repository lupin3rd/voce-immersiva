# La voce dell'attore come sorgente di interazione scenica

**Analisi tecnica e drammaturgica — nessun codice, solo mappa delle possibilità**

Versione: 0.1 · Progetto: `voce-immersiva` · Stato: analisi esplorativa

---

## 0. Sintesi esecutiva — cinque tesi

1. **La domanda vera non è "come trascrivo", ma "quanto tardi può arrivare l'immagine senza che il pubblico perda il nesso di causa"**. Il budget di latenza non è tecnico, è percettivo: ~1 s per il testo, ~2 s per un'immagine, oltre i 3 s il nesso si rompe e lo spettatore legge due eventi separati invece di uno.
2. **RealtimeSTT è un buon punto di partenza ma non è la soluzione**: è un ottimo *orchestratore* (VAD, wake word, anteprima in tempo reale, trascrizione finale), ma la trascrizione finale arriva tipicamente **dopo** che l'attore ha finito la frase — cioè troppo tardi per l'uso scenico "parola → immagine sincronizzata".
3. **La scorciatoia che cambia il progetto: il testo è noto in anticipo.** In teatro non serve la trascrizione *open vocabulary*, serve il **riconoscimento del punto del copione** (*script-following* / allineamento forzato). Questo sposta la precisione da "errore di parola al 5-15%" a "posizione nel testo ±150-300 ms", con una robustezza di uno o due ordini di grandezza superiore. L'ASR libero serve solo per l'improvvisazione e per gli scarti dal copione — e gli scarti sono drammaturgicamente interessanti.
4. **Le "parole" non producono *un* valore, ne producono cinque strati**: prosodia, lessico, grammatica dell'intenzione, discorso, e — il più teatrale di tutti — lo **scarto** tra ciò che è scritto e come viene detto. Le risorse italiane per gli strati 1-2 esistono e sono mature (ItEM, FEEL-IT, Sentix, ELIta, OpeNER, EMOVO); per gli strati 3-4 non esiste nulla di pronto e va costruito a mano, ma è poca cosa e diventa l'autorialità dello spettacolo.
5. **La pipeline "naive" (parla → Whisper → GPT → Stable Diffusion → proiezione) è documentata e funziona, ma latenza ~20 s** (caso *SHIFT HAPPENS*, 2023): in scena è inguardabile. La strada praticabile è **pre-renderizzare offline uno spazio visivo finito e in scena limitarsi a *navigarlo*** — la latenza diventa una dissolvenza, non un rendering. Questo risolve insieme latenza, determinismo (tournée riproducibile) e autorialità.

---

## 1. Prima della tecnica: cosa deve succedere in scena

Tre orologi diversi devono restare allineati.

| Orologio | Cosa misura | Tolleranza | Chi lo sente |
|---|---|---|---|
| **Orologio della parola** | quando l'attore dice la parola | 150-300 ms | l'attore (autocoscienza) |
| **Orologio dell'immagine** | quando il quadro cambia | 0,5-2 s | il pubblico (nesso causale) |
| **Orologio della percezione** | quando il pubblico *registra* il nesso | 2-4 s | la sala (memoria di lavoro) |

La conseguenza pratica: **si può essere in ritardo di mezzo secondo sull'attore senza che nessuno se ne accorga, ma non si può essere in ritardo di quattro secondi sull'immagine**, perché a quel punto il pubblico smette di leggere "la voce ha prodotto questo" e comincia a leggere "questo è un video che va avanti". Il nesso causale è la materia prima dello spettacolo; la latenza è ciò che lo distrugge.

Da qui una prima regola di progetto, controintuitiva:

> **Non sincronizzare sull'attacco della parola. Sincronizza sul respiro.**
> La voce di scena ha una punteggiatura naturale (il respiro, la sospensione) che è già un clock affidabile, gratuito e drammaturgicamente significante. Un cambio di quadro che avviene *nel silenzio* sembra intenzione; un cambio che avviene *a metà parola* sembra un bug.

E una seconda regola:

> **La latenza visibile è un linguaggio, non un difetto.** Un sistema che reagisce con 2 s di ritardo costante diventa un *commento*: l'immagine non illustra, replica. È una scelta registica legittima (e potente). Ma deve essere *costante*: la latenza irregolare è rumore, la latenza regolare è stile.

---

## 2. Acquisizione del segnale

### 2.1 La catena reale

```
attore → microfono → preamplificatore/ADC (96-192 kHz o 48 kHz)
        → (denoise opzionale) → VAD → motore ASR → testo + timestamp
```

Ogni anello introduce ritardo e modi di fallire.

### 2.2 Il microfono: dove si vince o si perde tutto

Un motore ASR eccellente con un microfono sbagliato produce risultati peggiori di un motore mediocre con un microfono giusto. Le variabili che contano, in ordine:

1. **Distanza dalla bocca.** Ogni raddoppio di distanza costa ~6 dB di segnale diretto contro il riverbero che resta costante. Oltre ~50-70 cm in una sala teatrale il rapporto diretto/riverberato crolla e l'ASR peggiora più di quanto qualsiasi modello possa recuperare.
2. **Direttività.** Un panoramico a condensatore largamente aperto "suona" bene in sala e "sente" male l'ASR: cattura il pubblico, il ritorno, la sala. Un ipercardioide o un fucile stretto (o un headset/lavaliere) è la scelta giusta per la macchina, anche se esteticamente visibile.
3. **Il conflitto estetico.** L'attore vuole libertà di movimento; l'ASR vuole un punto di ripresa fisso. Le soluzioni note: due microfoni (uno per la sala, uno nascosto per la macchina, con merge a valle), oppure un lavalieri e un de-esser/denoiser, oppure — la più teatrale — **accettare che il movimento produca perdita di segnale e trattare la perdita come parte della partitura** (l'attore esce dal cono e il sistema "non lo sente più": è drammaturgia, se è scritto).
4. **Il monitoraggio.** Se il sistema emette suono in sala, i microfoni lo risentono: loop chiuso, allucinazioni, feedback. Regola: il segnale per l'ASR deve essere pre-fader e, se c'è uscita audio, va attenuato o gated durante l'ascolto.

### 2.3 Il problema del riverbero

I teatri sono ambienti riverberanti (RT60 1-2 s in sale "calde"). Il riverbero non è rumore, è *segnale ritardato*: confonde i confini di parola e allunga artificialmente le vocali. Effetti misurati nell'uso reale: errori che si concentrano sulle **consonanti finali** e sulle **parole brevi** (articoli, preposizioni, clitici) — cioè esattamente le parole che in italiano portano la grammatica, non il senso. Questo è un bene: il contenuto semantico (nomi, verbi) sopravvive meglio. È un argomento a favore di feature *lessicali* (nomi/verbi) e non *sintattiche*.

Rimedi, in ordine di efficacia reale:
- microfono più vicino (il rimedio numero uno, sempre);
- de-riverbero neurale leggero in tempo reale (c'è, ma introduce 20-60 ms e può "mangiare" le code delle parole: cautela);
- **nessun de-riverbero** se si usa l'allineamento sul copione (vedi §4): allinea bene anche su segnale degradato.

### 2.4 VAD e il respiro

Il rilevatore di attività vocale è il vero metronomo del sistema. Le opzioni note (Silero VAD, WebRTC VAD, TEN VAD) funzionano bene ma hanno un difetto scenico: **tagliano sui respiri e sulle pause retoriche**, esattamente i punti in cui la regia vuole che succeda qualcosa.

Due conseguenze progettuali:
- la soglia di VAD va abbassata al minimo e va aggiunto un **ritardo di chiusura** (150-400 ms) per non spezzare le frasi;
- il "fine frase" non va dedotto dal silenzio, ma dalla **punteggiatura prevista dal copione** (§4). Il respiro dell'attore è già nel testo.

---

## 3. Trascrizione: le famiglie di approcci

### 3.1 Mappa delle opzioni

| Famiglia | Esempi | Latenza tipica | Qualità IT | Note sceniche |
|---|---|---|---|---|
| **Whisper a blocchi** ("pseudo-streaming") | faster-whisper, whisper.cpp, WhisperX, **RealtimeSTT** | 1,5-4 s (dipende dalla policy) | molto buona (WER ~4-8% su parlato pulito) | non è streaming: ri-decodifica il buffer. Ottimo per il *finale*, tardivo per il *live* |
| **Streaming reale (transducer)** | sherpa-onnx Zipformer, Vosk (Kaldi), Nemotron streaming | 300-700 ms | buona (modelli IT dedicati, WER ~5-10%) | vero streaming, RTF bassissimo, gira su CPU. Testo "che cresce" invece di "che si corregge" |
| **Modelli forti non-streaming** | NVIDIA Parakeet-TDT 0.6B v3 (25 lingue EU, IT a **3,00% WER su FLEURS**) | 1-2 s (chunked, right-context 2 s) | eccellente | necessita GPU; non è un modello streaming per progetto |
| **Cloud real-time** | Deepgram, AssemblyAI, Speechmatics, Azure/Google | 300-800 ms + rete | eccellente | **dipendenza da rete in teatro = rischio inaccettabile**; da valutare solo con failover locale |

Nota tecnica importante: **Whisper non è un modello streaming**. È addestrato su finestre di 30 s con attenzione causale *interna* alla finestra. Ogni "streaming" basato su Whisper è una politica di ri-decodifica di un buffer (la più diffusa è *Local Agreement*: si accettano le parole su cui due decodifiche consecutive concordano). Questo produce due effetti caratteristici che vanno conosciuti prima di progettare:
- il testo **si riscrive** (le parole cambiano sotto gli occhi): va bene per un sottotitolo, è destabilizzante come segnale di controllo;
- la latenza **cresce** con la lunghezza del buffer se non si tronca con cura.

### 3.2 RealtimeSTT: cosa fa bene, cosa non fa

**Fa bene** (ed è per questo che è la scelta naturale come punto di partenza):
- orchestra VAD + wake word + motore ASR in un unico flusso;
- supporta un **modello "di anteprima"** (es. `tiny`/`base`) che decodifica a intervalli fissi mentre l'attore parla, e un **modello principale** che produce la trascrizione definitiva;
- engine selezionabili (faster-whisper per default, altri via extra), quindi si può cambiare motore senza riscrivere l'architettura;
- callback "on partial" e "on final": la distinzione **parziale/definitivo** è esattamente l'interfaccia di cui ha bisogno la regia (il parziale muove un'immagine, il definitivo la "fissa").

**Non fa** (e sono i punti che decidono il progetto):
- non dà garanzie sul *timing*: il "finale" arriva alla chiusura del VAD, quindi a fine frase;
- l'anteprima è per natura instabile e sbagliata: **non è un segnale affidabile per comandare immagini** che devono restare a schermo ≥ 2 s (l'immagine arriverebbe su una parola che poi cambia);
- non è pensato per un testo noto: non ha nozione di "posizione nel copione";
- su testi poetici/verseggiati e su nomi propri, la resa italiana peggiora sensibilmente (il modello è addestrato su parlato generico: telegiornale, YouTube, interviste).

**Verdetto**: RealtimeSTT è il modo giusto per **provare in due giorni** se l'idea regge (prototipo di validazione), ed è probabilmente il modo sbagliato per **andare in scena**. Non per difetto del progetto, ma per la natura del problema (vedi §4).

### 3.3 Il problema delle allucinazioni

I modelli Whisper soffrono di un difetto noto e rilevante in teatro: **su silenzio, respiri, applausi o musica producono testo inventato** (a volte intere frasi, a volte loop di una parola ripetuta). In un'applicazione conversazionale è un fastidio; in scena è un evento: il sistema "sente" una frase che l'attore non ha detto e genera un'immagine.

Rimedi:
- **gating** sulla probabilità di non-parlato (no-speech prob) e sull'energia;
- **plausibilità rispetto al copione** (§4): se il testo riconosciuto non è compatibile con nessuna posizione del copione ±N parole, si scarta;
- **ripetizione**: scartare output identici al precedente;
- accettare l'allucinazione come materiale — ma solo se **scelta e ripetibile**, non se casuale.

### 3.4 Numeri di riferimento (ordini di grandezza onesti)

Benchmark pubblici su italiano, parlato pulito:

| Modello | WER (FLEURS IT) | RTF | Note |
|---|---|---|---|
| Parakeet-TDT 0.6B v3 | 3,00% | molto basso (GPU) | CC-BY-4.0, word-level timestamps |
| Whisper large-v3 | ~4-6% | 1-2x | non streaming |
| Whisper large-v3-turbo | ~5-7% | ~1,2x | 4 decoder layers, più veloce |
| Distillazioni IT di large-v3 | ~4-5% | ~0,7x | qualità variabile, licenze da verificare |
| Zipformer/Vosk streaming | 5-10% (CER/WER) | 0,03-0,06 | CPU, 320-640 ms di chunk |

Attenzione: **FLEURS è parlato letto, pulito, con audio da studio**. In teatro, con riverbero e distanza, il WER reale può raddoppiare o triplicare. Queste cifre servono a ordinare le scelte, non a promettere prestazioni.

---

## 4. La scorciatoia che cambia il progetto: il testo è noto

Questa è, a mio parere, l'intuizione portante da cui dipende tutto il resto.

In teatro **il testo esiste prima della performance**. Non è una conversazione: è un copione. Quindi il problema non è "capire parole arbitrarie", è **"sapere dove sono nel testo"** — un problema enormemente più facile, più preciso e più robusto, noto in letteratura come *script following*, *forced alignment* o *keyword spotting sul copione*.

### 4.1 Perché è un cambio di regime

| | ASR libero (RealtimeSTT) | Allineamento sul copione |
|---|---|---|
| Spazio di ricerca | 100.000+ parole | 1 posizione tra N (migliaia) |
| Errore tipico | 1 parola su 15 sbagliata | 0 (non può inventare parole non nel testo) |
| Precisione temporale | ±300-800 ms | ±20-100 ms (word-level) |
| Latenza | 1,5-4 s | 150-400 ms (con finestra di lookahead) |
| Rumore/riverbero | degrado rapido | degrado lento (basta un frammento riconoscibile) |
| Testo non previsto | gestito | **non gestito → serve fallback** |

Il punto chiave: l'allineamento non deve "capire" la frase, deve solo **riconoscere abbastanza indizi** per sapere che siamo alla battuta 214. Una parola su tre ben riconosciuta basta. Poeticamente: il sistema non ascolta il senso, ascolta la **posizione**.

### 4.2 Come si fa (tre famiglie, senza codice)

1. **Allineamento forzato acustico** — un modello acustico (wav2vec2/MMS/CTC) allineato al copione tokenizzato. Precisione di parola eccellente; richiede di gestire l'incremento (finestra scorrevole, aggiornamento quando arriva audio nuovo). È la via "classica" e la più precisa.
2. **Inseguimento testuale (text tracking)** — l'ASR produce testo rumoroso, e un algoritmo di allineamento di stringhe (tipo diff/DTW su parole o su fonemi) trova la posizione più probabile nel copione. Molto tollerante agli errori; più semplice; latenza più bassa (basta un match parziale).
3. **Riconoscimento di "ancore"** — si scelgono a tavolino 50-150 "parole-ancora" per l'intero spettacolo (nomi propri, parole rare, parole lunghe), e si fa solo keyword spotting su quelle. Ultra-robusto, ultra-economico, latenza minima. Meno preciso tra un'ancora e l'altra, ma **si possono mettere le ancore esattamente dove la regia vuole i cambi di quadro**: la granularità diventa una scelta artistica, non un limite tecnico.

### 4.3 L'architettura ibrida (la mia raccomandazione)

Due canali in parallelo, sullo stesso segnale:

- **canale A — posizione nel copione** (allineamento): decide *quando* cambiare, con precisione di 100 ms. È il canale "di regia".
- **canale B — ASR libero**: produce il testo reale, che serve per (a) rilevare gli **scarti dal copione** (improvvisazione, errori, variazioni: materiale drammaturgico prezioso), (b) alimentare le feature lessicali quando il copione non basta, (c) gestire le parti improvvisate.

Il confronto tra A e B è di per sé un'informazione: **la distanza tra ciò che è scritto e ciò che è detto**. Questa è, secondo me, la feature più teatrale di tutto il sistema (§5.5).

---

## 5. Cosa c'è dentro le parole: cinque strati di "valore"

La domanda "quali valori posso avere dalle parole" ha due letture, e vanno tenute separate:

- **valori misurabili** (feature numeriche estraibili in tempo reale), che è la lettura tecnica;
- **valore drammaturgico** (cosa merita di comandare qualcosa in scena), che è la lettura registica.

Do prima la mappa delle feature, poi il criterio per scremarle.

### 5.1 Strato 0 — Prosodia (non è "parole", ma è la voce)

Prima ancora del testo, la voce porta:

| Feature | Estrazione | Costo | Affidabilità live |
|---|---|---|---|
| energia / intensità | RMS, dBFS | ~0 | alta |
| altezza (F0) e suo movimento | pitch tracking | basso | alta |
| velocità d'eloquio (parole/min) | dai timestamp | ~0 | alta |
| pause: durata, densità, posizione | VAD | ~0 | alta |
| ritmo/regolarità | derivata dei timestamp | ~0 | media |
| qualità della voce (tesa/rilassata, breathy) | openSMILE eGeMAPS | basso | media |
| emozione dal *suono* | modelli SER (EMOVO è il riferimento italiano: 6 attori, 14 frasi, 7 stati) | medio | media-bassa |

Perché conta: **la prosodia è il canale dell'intenzione, il testo è il canale del contenuto**. "Non ho paura" detto piano e detto forte sono due frasi diverse. Qualunque sistema che guardi solo al testo è sordo all'attore.

Nota realistica: la SER (speech emotion recognition) in tempo reale su attori che *recitano* emozioni è affidabile meno di quanto si speri — gli attori producono pattern acustici "da manuale" ma anche ambigui e volontariamente contraddittori. Va usata come **tendenza su finestre di 3-5 s**, non come evento puntuale.

### 5.2 Strato 1 — Lessico: le proprietà delle singole parole

Qui esistono risorse italiane mature, e la maggior parte sono **liste di parole con punteggi**, cioè esattamente ciò che serve (nessun modello, nessuna GPU, latenza zero, comportamento deterministico — un enorme vantaggio in teatro).

| Proprietà | Cosa misura | Risorsa italiana | Uso scenico |
|---|---|---|---|
| **Concretezza / imageability** | quanto una parola evoca un'immagine mentale | norme di Barca-Burani-Arduino (~1000 nomi), Della Rosa et al. (417 parole), norme di concretezza italiane | **la feature più importante per generare immagini**: "tavolo" 6.9, "giustizia" 2.1 |
| **Valenza / arousal / dominanza** | piacere, attivazione, controllo | ANEW-It (Montefinese et al., 1128 parole), Sentix 3.0 | colore, temperatura, movimento |
| **Emozione di Plutchik (8)** | gioia, tristezza, rabbia, paura, fiducia, disgusto, sorpresa, attesa | **ItEM** (lessico ad alta copertura, Unipisa) | tinta, saturazione, tipo di forma |
| **Polarità** | positivo/negativo | OpeNER IT (~24.000 lemmi), Sentix, ELIta (6.905 voci) | direzione della composizione |
| **Frequenza d'uso** | quanto è comune | CoLFIS, SUBTLEX-IT | rarità = stranezza visiva |
| **Età di acquisizione** | quanto è "infantile" | norme italiane (Barca et al.) | registro, naïveté |
| **Fonologia** | sonorità, plosive, vocali aperte/chiuse, lunghezza, accento | calcolabile | **texture**: una frase di plosive produce un'immagine "dura", una di liquide "morbida" |
| **Morfologia** | radice, alterati (diminutivi/accrescitivi), derivazione | analizzatore morfologico IT | "casetta" vs "casa" vs "casone" |
| **Categoria grammaticale** | nome/verbo/aggettivo | POS tagger IT | verbo = azione/movimento; nome = oggetto; aggettivo = qualità |

**Il punto forte di questo strato**: è *spiegabile* e *deterministico*. Due spettacoli identici danno immagini identiche. In tournée questo non è un lusso, è un requisito.

**Il punto debole**: le liste coprono qualche migliaio di parole. Un testo teatrale può contenerne migliaia, ma le parole portatrici di senso sono poche centinaia. Quindi: **nessun problema reale**, basta progettare il comportamento di fallback per le parole fuori lista (ereditano dal contesto, o non comandano nulla — che è spesso la scelta giusta).

### 5.3 Strato 2 — Grammatica dell'intenzione

Qui si trova, secondo me, il vero salto di qualità rispetto a "sentiment analysis".

Non serve classificare "l'intento" come farebbe un chatbot (previsione meteo / allarme / musica). Serve classificare **l'atto linguistico** (Austin, Searle): *che cosa la frase fa*, non *che cosa dice*.

Tassonomia proponibile per la scena (10-14 classi, da adattare allo spettacolo):

| Atto | Esempio | Effetto scenico naturale |
|---|---|---|
| **Domanda** | "Chi sei?" | il sistema mostra / si apre / cerca |
| **Ordine / imperativo** | "Vieni qui." | il sistema obbedisce, cambia stato bruscamente |
| **Divieto / negazione** | "Non guardare." | il sistema vela, si ritira, si spegne (la negazione è potentissima visivamente) |
| **Nomina / identificazione** | "Questo è X." | lega un'immagine a un nome (memoria) |
| **Promessa / futuro** | "Tornerò." | il sistema pre-figura, anticipa |
| **Confessione / ammissione** | "L'ho fatto io." | il sistema rivela uno strato nascosto |
| **Accusa / minaccia** | "Sei tu." | il sistema si fa aggressivo, satura |
| **Lamento / elegia** | "Non c'è più." | il sistema dissolve, perde pezzi |
| **Invocazione / vocativo** | "Oh notte..." | il sistema si rivolge altrove, cambia indirizzo |
| **Ripetizione / eco** | (iterazione) | il sistema accumula |
| **Ironia / negazione del senso letterale** | "Che meraviglia." (detto a rovescio) | il sistema mostra il contrario: **massima resa, massima difficoltà** |
| **Silenzio / sospensione** | la pausa | il sistema **non** fa nulla: il silenzio è un comando |

Le marche grammaticali che identificano questi atti sono **poche e calcolabili**: modo verbale (imperativo, condizionale, congiuntivo), persona (io/tu/lui), tempo (futuro, passato prossimo), polarità (negazione), tipo di frase (interrogativa, esclamativa), presenza di vocativi ("o"), clitici, "se" ipotetico. Un analizzatore morfologico italiano basta; non serve un LLM.

Vantaggio enorme: **è veloce e spiegabile**. Svantaggio: **l'ironia non è grammaticale**.

### 5.4 Strato 3 — Discorso: ciò che nessuna parola dice da sola

| Feature | Cosa rivela | Come si calcola |
|---|---|---|
| **Topic / campo semantico** | di cosa si sta parlando | embedding di frase + clustering su un vocabolario costruito a tavolino per lo spettacolo |
| **Entità** (persone, luoghi, oggetti) | chi/cosa è in scena | NER italiano + lista curata |
| **Ripetizione / eco** | ossessione, rituale | confronto con finestra precedente |
| **Novità / sorpresa** | lo scarto informativo | distanza dall'embedding medio recente |
| **Deriva semantica** | come cambia il discorso nel tempo | distanza tra finestre |
| **Densità lessicale** | ricchezza | type/token ratio su finestra |
| **Registro** | alto/basso, aulico/colloquiale | frequenza media + liste |
| **Rima / assonanza / allitterazione** | tessitura fonica | fonetica |

La **ripetizione** merita attenzione: in teatro la ripetizione è struttura (tema, refrain, rituale). Un sistema che "si accorge" della terza occorrenza della stessa parola e *allora* cambia qualcosa produce un effetto che il pubblico sente come intelligenza. È probabilmente il comportamento più economico e più efficace di tutto il repertorio.

### 5.5 Strato 4 — Lo scarto: il valore più teatrale

Qui c'è la mia tesi più forte, e non ha bisogno di nessuna risorsa lessicale.

> Il valore più interessante non è cosa dice la voce, né come lo dice: è **la differenza tra i due**.

Un attore bravo produce sistematicamente uno scarto tra il testo e la sua esecuzione: dice "va tutto bene" con un ritmo che non va bene; dice "ti amo" con l'energia sbagliata; dice una lista e la dice come una preghiera.

Se il sistema ha (a) il copione con le sue attese implicite e (b) la prosodia reale, allora **lo scarto è misurabile**:

```
scarto = f( prosodia_reale , prosodia_attesa_dal_testo )
```

dove "attesa" può essere: il valore neutro di quelle parole (valenza/arousal lessicale), oppure la versione delle prove, oppure la versione della recita precedente.

Effetti possibili:
- **contraddizione misurata** → l'immagine mostra l'opposto del testo (ironia automatica, ma *fondata su una misura*, non su un'euristica);
- **deriva dalle prove** → la tournée diventa un grafico: lo spettacolo cambia e il sistema lo registra;
- **scarto tra attori** (se ce ne sono due) → due immagini che litigano.

Questo strato non ha bisogno di dizionari: ha bisogno di **memoria** (registrare le repliche) e di un **riferimento**. È anche il più "autoriale": nessun dataset lo contiene, quindi è per forza tuo.

### 5.6 Il test del valore: quali misure meritano di comandare la scena

Non tutte le feature estraibili meritano di diventare un evento visibile. Criterio a tre domande (tutte devono essere "sì"):

1. **Varia?** Se la feature è quasi costante durante lo spettacolo, non può comandare nulla (esempio: la valenza media di un testo lirico è spesso piatta).
2. **È percepibile?** Se il pubblico non può vedere la differenza tra "alto" e "basso" di quella feature, la misura è decorativa.
3. **È stabile?** Se oscilla più velocemente di quanto l'immagine possa seguire (flicker), distrugge invece di significare.

Applicando il filtro, con un testo teatrale tipico, sopravvivono circa 6-10 feature. Le candidate più robuste, in ordine: **concretezza**, **energia/arousal**, **negazione**, **imperativo**, **ripetizione**, **densità di pause**, **entità nuove**, **deriva del topic**. Le altre sono sale di controllo, non leve di scena.

---

## 6. Intenzione: cosa esiste in italiano (e cosa no)

### 6.1 Perché i dataset di "intent" non servono

La ricerca SLU (spoken language understanding) ha dataset di intenti per assistenti vocali (allarmi, sveglie, meteo). Sono **domini chiusi e commerciali**, in inglese per la quasi totalità; per l'italiano non esiste un dataset SLU pubblico paragonabile (l'italiano non è incluso nei benchmark multilingua più usati come MultiATIS++ né in SLURP). Adattare un dataset di sveglie alla scena di Amleto è un non-problema mal posto.

La strada corretta è diversa: **definire a tavolino la tassonomia di atti dello spettacolo** (10-14 classi, §5.3) e classificarla con strumenti generali.

### 6.2 Le risorse italiane che esistono davvero

**Lessici affettivi (usabili subito, offline, deterministici)**
- **ItEM** — lessico emotivo italiano ad alta copertura, punteggi per le 8 emozioni di Plutchik (gioia, tristezza, rabbia, paura, fiducia, disgusto, sorpresa, attesa). Università di Pisa. → *la mia prima scelta per le emozioni lessicali.*
- **Sentix 3.0** (+ derivate MAL/WMAL) — lessico di polarità italiano, con varianti morfologiche e di frequenza. → polarità robusta su testi reali.
- **ELIta** (ILC-CNR, 2024) — 6.905 voci italiano (parole ed emoji) con annotazione emotiva. → utile per un registro più "quotidiano".
- **OpeNER Italian Sentiment Lexicon** — ~24.293 lemmi con polarità, derivato da ItalWordNet. → copertura ampia, licenza aperta.
- **ANEW-It** (Montefinese et al., 2014) — 1.128 parole con valenza, arousal, dominanza. → la base per l'asse "eccitazione", il più utile visivamente.
- **Norme di concretezza/imageability italiane** (Barca-Burani-Arduino; Della Rosa et al.) — ~400-1.100 parole. → **la feature chiave per generare immagini**; copertura limitata ma altissima qualità.

**Corpora e modelli addestrati**
- **FEEL-IT** (Bianchi, Nozza, Hovy, 2021) — benchmark italiano su Twitter con 4 emozioni (rabbia, paura, gioia, tristezza) + sentiment; modello disponibile pubblicamente. → un classificatore pronto, ma addestrato su social: registro sbagliato per la scena, da usare con diffidenza.
- **EVALITA / EMit 2023** — shared task "Emotions in Italian": il panorama italiano più aggiornato su emozioni nel testo, con dataset e baseline. → da leggere come stato dell'arte, non da usare direttamente.
- **EMOVO** — corpus di parlato emotivo italiano: 6 attori professionisti, 14 frasi, 7 stati (disgusto, paura, rabbia, gioia, sorpresa, tristezza, neutro), 588 file. → l'unico riferimento italiano serio per la **voce** emotiva; piccolo, ma fatto con attori, quindi pertinente.
- **ItalWordNet / PAROLE-SIMPLE-CLIPS** — risorse semantico-lessicali: relazioni tra sensi, iperonimi, meronimi. → se si vuole un albero di concetti per la navigazione visiva (es. "cane" → "animale" → "essere vivente").

**Modelli generali utili**
- classificazione **zero-shot** in italiano con modelli NLI multilingue (mDeBERTa-XNLI e simili): si dichiarano le classi in linguaggio naturale e si ottiene un punteggio, **senza addestrare nulla**. Costo: ~20-80 ms su GPU, ~200-400 ms su CPU.
- **embedding di frase** multilingue/italiani: servono per topic, similarità, deriva.
- **LLM locale** (7-14B, quantizzato) come "regista lento": una chiamata ogni 5-15 s, non a ogni parola. Utile per decisioni di alto livello ("di cosa sta parlando adesso?"), inutilizzabile come trigger di parola.

### 6.3 Cosa NON esiste (e va costruito)

- un dizionario italiano **parola → immagine** (associazioni visive); non esiste, va scritto, ed è **la parte artistica del progetto**;
- una tassonomia di **atti linguistici** annotata in italiano per il parlato teatrale: non esiste;
- un corpus di **recitazione** italiano annotato per prosodia/intenzione: EMOVO è il più vicino ma è recitato *fuori* scena, senza corpo, senza pubblico, senza arco.

Nota: questa assenza non è un ostacolo, è la ragione per cui il progetto ha senso. Se esistesse il dizionario "parola → immagine giusta", lo spettacolo lo farebbe chiunque.

---

## 7. Dalle parole alle immagini: quattro strategie

### 7.1 Strategia A — Illustrazione letterale (la pipeline naive)

`testo → LLM → prompt → diffusion`

Cosa succede: il testo riconosciuto viene riassunto in un prompt, il prompt genera un'immagine, l'immagine va in proiezione.

| Passo | Latenza realistica |
|---|---|
| ASR (fine frase) | 1,5-4 s |
| LLM → prompt | 0,3-1,5 s |
| Diffusion (SDXL, 25-30 step) | 2-4 s |
| Diffusion turbo/veloce (SDXL-Turbo, Flux-schnell, 1-4 step) | 0,3-1,5 s |
| Trasferimento + proiezione | ~0,1 s |
| **Totale realistica** | **4-8 s** (veloce) / **10-25 s** (classica) |

Conferma sul campo: il sistema *SHIFT HAPPENS* (2023) — Whisper → GPT → Stable Diffusion, ~20 righe di glue code — dichiarava **~20 secondi** per immagine. Funziona come installazione, non come scena.

**Verdetto: sconsigliata come modalità live.** Ha tre difetti fatali: troppo lenta, non deterministica (la stessa frase dà immagini diverse: niente tournée riproducibile), e — il peggiore — **l'immagine è sempre un'illustrazione del testo**, quindi il pubblico guarda lo schermo per capire cosa ha detto l'attore. La voce diventa un telecomando, il teatro diventa un videoclip.

### 7.2 Strategia B — Dizionario visivo chiuso (nessuna AI generativa in scena)

Si costruisce a tavolino un **vocabolario visivo finito**: 50-500 elementi (immagini, texture, frammenti video, campi di colore), ciascuno legato a una parola, a un concetto o a un atto linguistico. In scena il sistema non genera: **seleziona e compone**.

| | |
|---|---|
| Latenza | 0-200 ms (una dissolvenza) |
| Determinismo | totale |
| Costo | basso (nessuna GPU in scena) |
| Autorialità | alta (il vocabolario è una scrittura) |
| Limite | il vocabolario è chiuso: nessuna sorpresa |

È la strategia più "teatrale" nel senso nobile: si comporta come una **partitura di luci** o un **disegno luci** — qualcuno l'ha scritto, e in scena si esegue. La macchina non improvvisa: **suona**.

Variante potente: il vocabolario è chiuso ma **la combinazione è aperta**. Con 200 elementi e 4 strati sovrapponibili (fondo, figura, texture, colore) le combinazioni possibili sono enormi, pur restando deterministico.

### 7.3 Strategia C — Spazio latente navigabile (pre-renderizzato)

La sintesi tra A e B, ed è la mia raccomandazione.

1. **Offline, in prova**: si genera (o si gira, o si dipinge) un grande archivio di immagini/video a partire dal copione — migliaia di frame, ore di materiale. Qui la latenza non conta: si può usare il modello migliore, con 50 step, upscaling, correzioni a mano.
2. **Offline**: ogni elemento dell'archivio viene **indicizzato** — non solo con un prompt, ma con il suo vettore semantico e le sue proprietà (concretezza, valenza, arousal, topic).
3. **In scena**: il sistema calcola il vettore della parola/frase e **interpola tra gli elementi più vicini** dell'archivio, a 25-60 fps, con dissolvenze.

| | |
|---|---|
| Latenza | 50-300 ms (interpolazione) |
| Determinismo | alto (seed fissi, traiettorie fissate in prova) |
| Qualità visiva | altissima (materiale curato) |
| Costo in scena | una GPU modesta o solo CPU |
| Limite | serve un lavoro di pre-produzione serio |

Vantaggi decisivi:
- **la latenza è strutturalmente bassa**: non si rende nulla, si mescola;
- **si può provare e correggere**: in prova si vede esattamente cosa succederà in scena (requisito di regia);
- **la tournée è riproducibile**: stesso spettacolo, stesse immagini;
- **l'attore può pilotare il movimento**, non solo il cambio: la parola diventa una *velocità*, una *direzione*, una *temperatura* dentro uno spazio già esistente. È la differenza tra "cliccare slide" e "suonare uno strumento".

### 7.4 Strategia D — Il malinteso produttivo

Non è una pipeline, è una scelta estetica: **si usa l'errore di trascrizione come materiale**.

L'italiano è una lingua straordinariamente adatta, per la sua struttura fonologica: elisioni, raddoppiamenti, omofonie, confini di parola ambigui ("l'ago"/"lago", "è l'una"/"eluna", "c'è"/"ce", "l'arena"/"la rena"). Un riconoscitore costretto a lavorare "male" (modello piccolo, vocabolario ridotto, nessun modello linguistico) produce **traduzioni omofoniche** sistematiche.

Effetti:
- un sistema che "fraintende" l'attore in modo coerente diventa un **personaggio**: l'interprete sordo, il demone ottuso, il doppio;
- si può controllare la "sordità" come un parametro (quanto è sorda? su cosa? dove?);
- è ripetibile se si fissa il modello: la stessa sordità ogni sera.

È la strategia più rischiosa e più interessante: trasforma il difetto tecnico in drammaturgia. Da tenere come **modalità disponibile**, non come default.

### 7.5 Latenze: tabella comparativa

| Strategia | Latenza | Ripetibilità | Qualità | Costo produttivo | Presenza scenica |
|---|---|---|---|---|---|
| A — generativa live | 4-25 s | bassa | variabile | basso | illusionistica, fragile |
| B — dizionario chiuso | <0,2 s | totale | alta | alto (autoriale) | da partitura |
| C — latente pre-renderizzato | 0,05-0,3 s | alta | altissima | altissimo (pre-produzione) | da strumento |
| D — malinteso | 0,5-2 s | media | volutamente bassa | basso | da personaggio |

### 7.6 Il rischio drammaturgico principale

Va detto chiaramente, perché è il modo più comune in cui questi progetti falliscono: **se l'immagine spiega il testo, il pubblico guarda l'immagine**. E l'attore diventa un doppiatore di se stesso.

Tre contromisure, in ordine di efficacia:

1. **Ritardo deliberato**: l'immagine arriva 2-4 s *dopo* la parola. Non illustra: commenta, come una memoria che si forma. Il pubblico è costretto a tornare all'attore.
2. **Incompletezza**: l'immagine non mostra "il tavolo", mostra *un* tavolo, o l'ombra di un tavolo, o il vuoto dove dovrebbe esserci. La concretezza lessicale guida la *scelta*, non la *descrizione*.
3. **Sottrazione**: il sistema può anche **togliere** invece di aggiungere (spegnere, velare, cancellare). Un sistema che reagisce cancellando è più teatrale di uno che reagisce riempiendo — e tecnicamente molto più facile.

---

## 8. Trappole e modi di fallire (elenco operativo)

| # | Trappola | Perché succede | Contromisura |
|---|---|---|---|
| 1 | **Il sistema sente se stesso** | uscita audio in sala + microfono aperto | segnale pre-fader, gating, ducking, o nessun audio in scena |
| 2 | **Allucinazione su silenzio/applauso** | Whisper inventa su non-parlato | no-speech prob + plausibilità sul copione + filtro ripetizioni |
| 3 | **Flicker** | feature che oscillano più veloci dell'immagine | isteresi (soglie asimmetriche) + durata minima di 1,5-2 s per quadro |
| 4 | **Testo che si riscrive** | ri-decodifica del buffer | non comandare mai immagini su output "parziale"; solo su "definitivo" o su allineamento |
| 5 | **Deriva dello spettacolo** | modelli non deterministici, cache diverse | pre-rendering, seed fissi, versioni bloccate (pin), archivio locale |
| 6 | **Dipendenza dalla rete** | cloud ASR/generazione | tutto locale; la rete è un optional, mai un requisito |
| 7 | **Overfitting alla prova** | si prova in camerino, si va in scena in sala | provare *nella sala*, con i microfoni definitivi, con il pubblico (o rumore simulato) |
| 8 | **L'attore che recita per la macchina** | il sistema premia certe parole | non mostrare il feedback all'attore in prova; oppure mostrarlo solo a comando |
| 9 | **Complessità ingestibile in tournée** | troppi pezzi mobili | una sola macchina, un solo processo, avvio in <60 s, fallback manuale |
| 10 | **"Effetto demo"** | tutto funziona nei primi 90 s, poi annoia | progettare l'arco: la prima volta stupisce, la decima deve significare qualcosa |

---

## 9. Etica, diritti, privacy

Punti da chiarire **prima** della produzione, non dopo:

1. **La voce è dato personale.** Registrare l'attore richiede consenso informato, e il consenso va esteso alla durata di conservazione. Se la voce viene usata per identificare (impronta vocale) diventa dato biometrico: regime più stretto. Per uso artistico la base giuridica tipica è il consenso, ma l'informativa deve essere esplicita.
2. **Il pubblico.** Se un microfono capta la sala, si trattano dati di spettatori. Anche solo "captare" senza conservare va dichiarato; conservare richiede base giuridica. Soluzione semplice: microfoni direzionali stretti sull'attore + nessuna registrazione della sala.
3. **Il testo.** Se si mette in scena un testo protetto, la generazione di opere derivate (immagini) dal testo può ricadere nel diritto di elaborazione: va verificata la licenza/autorizzazione. Testi in pubblico dominio (o scritti per lo spettacolo) evitano il problema.
4. **Trasparenza.** Immagini sintetiche in scena: valutare se e come dichiararlo (locandina, programma di sala, eventuale cartello). Non è solo obbligo: è **materiale drammaturgico** — svelare il meccanismo è una scelta registica forte.
5. **L'attore come autore.** Se il sistema impara dalla voce (modello addestrato, clone, timbro), servono accordi chiari su diritti e uso successivo. La questione "chi firma lo spettacolo" va decisa prima, non dopo.
6. **Da verificare con un consulente**: le formulazioni sopra sono orientative, il quadro normativo (GDPR, AI Act, diritto d'autore italiano) va confermato caso per caso.

---

## 10. Fattibilità: allestimento minimo

**Ipotesi "prototipo di validazione" (2-3 settimane, per rispondere alla domanda "funziona in scena?")**
- 1 microfono ipercardioide o lavalieri + interfaccia audio decente;
- 1 portatile con GPU consumer (8-16 GB VRAM) oppure CPU recente;
- RealtimeSTT con faster-whisper (small/medium) per il canale libero;
- allineamento sul copione con un modello CTC/wav2vec2 (canale di regia);
- strategia B (dizionario visivo chiuso) con 50-100 elementi, proiettore;
- misurazione: latenza per parola, WER nella sala reale, numero di falsi positivi su silenzio.

**Ipotesi "spettacolo" (mesi)**
- doppio microfono (sala + macchina) o lavalieri + de-noise;
- macchina dedicata in sala (una sola), tutto offline, avvio automatico, fallback manuale su partitura preregistrata;
- archivio visivo pre-renderizzato (strategia C) con indice semantico;
- console di regia: parametri modificabili in prova (soglie, ritardi, pesi, "sordità");
- log di ogni replica (cosa ha sentito, cosa ha mostrato) → materiale per la rifinitura e per lo strato 4.

**Costi nascosti che nessuno preventiva**: la pre-produzione visiva (è il costo maggiore), le prove con la macchina (servono attori disposti a un partner stupido e lento), e il tempo di taratura in sala (almeno 2-3 giorni di solo setup audio).

---

## 11. Roadmap con criteri di go / no-go

| Fase | Obiettivo | Durata | Criterio di GO |
|---|---|---|---|
| **0. Misura** | capire quanto fa male la sala | 3-5 giorni | si ottiene WER < 15% e latenza parola < 400 ms nella sala, con l'attore vero |
| **1. Posizione** | allineamento sul copione funzionante | 1-2 settimane | errore di posizione < 1 parola nel 95% dei casi; recupero dopo salto di battuta |
| **2. Partitura** | dizionario visivo + regole di cambio (strategia B) | 2-4 settimane | 5 persone vedono 3 minuti e *non* guardano solo lo schermo |
| **3. Strumento** | spazio latente navigabile (strategia C) | 4-8 settimane | l'attore riesce a "pilotare" un parametro continuo senza spiegazioni |
| **4. Doppio** | modalità malinteso / scarto / sistema che risponde | ? | il pubblico ride/si inquieta *con* l'attore, non dello spettacolo |

Il punto di non ritorno è la fase 1: **se l'allineamento sul copione non funziona, tutto il resto è decorazione**. Vale la pena misurarlo prima di scrivere qualsiasi altra cosa.

---

## 12. Riferimenti verificati

**Trascrizione / ASR**
- RealtimeSTT (KoljaB) — architettura, engine, anteprima realtime: <https://github.com/KoljaB/RealtimeSTT> · <https://github.com/KoljaB/RealtimeSTT/blob/master/docs/transcription-engines.md>
- faster-whisper (CTranslate2): <https://github.com/SYSTRAN/faster-whisper>
- NVIDIA Parakeet-TDT 0.6B v3 (25 lingue EU, IT 3,00% WER su FLEURS, word timestamps, CC-BY-4.0): <https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3>
- Benchmark ASR su italiano (Parakeet 5,4% WER / RTF 0,041; Whisper Turbo 6,3% / 1,217): <https://github.com/RisorseArtificiali/anti-vocale/blob/main/scripts/benchmark/README.md>
- sherpa-onnx streaming Zipformer (RTF ~0,035, chunk 320-640 ms): <https://k2-fsa.github.io/sherpa/onnx/pretrained_models/online-transducer/zipformer-transducer-models.html>
- ASR Leaderboard multilingue (include italiano): <https://arxiv.org/html/2510.06961v4>

**Risorse italiane per il testo**
- ItEM — lessico emotivo italiano, 8 emozioni di Plutchik: <https://github.com/Unipisa/ItEM>
- FEEL-IT (Bianchi, Nozza, Hovy 2021): <https://aclanthology.org/2021.wassa-1.8/> · <https://github.com/milanlproc/feel-it>
- ELIta — Emotion Lexicon for Italian, 6.905 voci (ILC-CNR, 2024): <https://dspace-clarin-it.ilc.cnr.it/items/88cbe366-6add-4128-9d8c-b9c0b57c18f1>
- OpeNER Italian Sentiment Lexicon (24.293 lemmi): <https://dspace-clarin-it.ilc.cnr.it/items/55b5fcd3-1aa9-45f7-9002-51973c22b9c8>
- Sentix 3.0 e risorse affettive italiane in LOD: <https://aclanthology.org/2025.clicit-1.39>
- Rassegna dei lessici affettivi per l'italiano (AILC): <https://www.ai-lc.it/lessici-affettivi-per-litaliano/>
- ItalWordNet (CNR-ILC): <https://www.ilc.cnr.it/progetti/italwordnet-2/>
- EMit @ EVALITA 2023 (emozioni in italiano): <http://www.di.unito.it/~tutreeb/emit23/index.html>

**Voce emotiva italiana**
- EMOVO — Italian Emotional Speech Database (6 attori, 14 frasi, 7 stati, 588 file): <https://aclanthology.org/L14-1478/> · <https://www.lrec-conf.org/proceedings/lrec2014/pdf/591_Paper.pdf>

**Precedenti artistici (parlato → immagine in scena)**
- SHIFT HAPPENS (2023), Whisper → GPT → Stable Diffusion, **~20 s per immagine**: <https://chrischowen.com/work/shift-happens/>
- Fluks — installazione generativa speech-to-image: <https://www.syver.space/work/fluks>
- Moment Factory × Third Rail Projects, GenAI e teatro immersivo (SIGGRAPH Talks '25): <https://dl.acm.org/doi/full/10.1145/3721239.3734125>
- Visual theatrical improvisation alongside AI image generators (ICCC'24): <https://computationalcreativity.net/iccc24/papers/ICCC24_paper_158.pdf>
- Speech2Pro — proiezioni in-situ guidate dalla voce per la scena: <https://doi.org/10.1016/j.ijhcs.2026.103949>

---

## 13. Domande aperte (da decidere insieme)

1. **Il testo è noto?** Se lo spettacolo ha un copione fisso, il progetto è il §4 e l'ASR è un optional. Se è improvvisato, cambia tutto e i tempi si allungano.
2. **Chi ha l'autorità?** Il sistema esegue una partitura scritta (B) o è un co-attore che reagisce (A/C)? Sono due spettacoli diversi.
3. **Cosa deve fare l'immagine: illustrare, contraddire, ricordare, o sparire?** La risposta determina la strategia, non il contrario.
4. **Un attore o più?** Con due voci serve la diarizzazione e il gioco cambia (due flussi visivi in dialogo).
5. **Il pubblico deve sapere?** Svelare o nascondere il meccanismo è una scelta drammaturgica che condiziona l'intera estetica.
6. **Quanto conta la riproducibilità?** Se lo spettacolo va in tournée, la generazione live è quasi esclusa.
7. **C'è un testo/autore da rispettare?** Determina vincoli di diritti e di fedeltà.
8. **Qual è la durata?** 10 minuti di installazione e 60 minuti di spettacolo hanno requisiti di robustezza diversi di un ordine di grandezza.
