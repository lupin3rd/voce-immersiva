# voce immersiva — guida per chi entra da fuori

**Che cos'è questo documento.** Una spiegazione dell'applicazione così com'è
stata costruita, scritta per chi non conosce né il riconoscimento vocale né il
protocollo MIDI: cosa fa, con quali idee, con quali pezzi di software, e come si
può usare dentro uno spettacolo teatrale. Nessun codice.

Versione: 1.0 · Stato: prototipo funzionante, misurato su una macchina sola
(portatile, CPU, nessuna GPU).

---

## 1. In una frase

> Prendi quello che un attore dice, mentre lo dice: l'applicazione lo trasforma
> in testo, misura che cosa quelle parole sono (quanto sono emotive, quanto sono
> concrete, quanto sono rare), mostra tutto in una pagina web, e manda quegli
> stessi numeri a un altro software di scena via OSC o MIDI.

Il risultato praticabile è questo: **un attore parla, una luce, un video o un
suono si muovono perché ha parlato** — senza che nessuno schiacci un pulsante.
E, cosa altrettanto importante, con dei numeri che dicono *quanto tardi* è
arrivato quell'effetto, perché in teatro il ritardo è la differenza tra «la voce
ha prodotto questo» e «questo è un video che va avanti da solo».

---

## 2. Il problema, detto senza gergo

Se in scena una voce deve comandare qualcosa, ci sono tre orologi che devono
restare allineati:

| orologio | cosa misura | tolleranza | chi lo sente |
|---|---|---|---|
| **della parola** | quando l'attore dice la parola | 150–300 ms | l'attore (si autocorregge) |
| **dell'immagine** | quando il quadro/la luce cambia | 0,5–2 s | il pubblico (vede il nesso) |
| **della percezione** | quando il pubblico *registra* il nesso | 2–4 s | la sala |

Da qui due regole che hanno guidato tutto il progetto:

1. **Il budget di latenza è percettivo, non tecnico.** ~1 secondo per il testo,
   ~2 per un'immagine. Oltre i 3 secondi il pubblico smette di leggere «causa →
   effetto» e legge due eventi separati: la magia si rompe. Non è un dettaglio
   di ingegneria, è drammaturgia.
2. **Il ritardo regolare è stile, il ritardo irregolare è rumore.** Un sistema
   che risponde sempre 2 secondi dopo diventa un *commento* alla scena: una
   scelta registica legittima e potente. Un sistema che risponde a volte 0,3 e a
   volte 4 secondi è solo guasto.

Per questo il prototipo, prima di comandare qualunque cosa, **misura se stesso**:
dice quanto ci mette la prima parola, quanto ci mette la frase completa, quanto
costa in CPU. Le decisioni artistiche si prendono su quei numeri.

---

## 3. Le quattro idee portanti

### Idea 1 — Misurare, non opinare

Il prototipo nasce per rispondere con numeri a due domande che di solito si
discutono a intuito:

- *quanto tardi arriva la parola?*
- *che cosa si può dire di una parola mentre viene pronunciata?*

Ogni frase accettata porta con sé la sua latenza, e ogni frase **scartata** viene
mostrata con il motivo e i valori che l'hanno fatta scartare. Niente è nascosto:
se il sistema sbaglia, si vede *perché*.

### Idea 2 — La parola non è un valore, è un profilo

Una parola non «vale» un numero. Vale un insieme di misure, prese da lessici
scientifici italiani:

| misura | che cosa dice | esempio |
|---|---|---|
| **8 emozioni** (Plutchik) | quanto la parola somiglia a gioia, paura, rabbia… | *paura* → paura 0,74 |
| **valenza** | quanto è piacevole/spiacevole (1–9) | *tavolo* ≈ 5,8 |
| **arousal** | quanta energia/attivazione porta (1–9) | *fredda* ≈ 5,9 |
| **dominanza** | quanto è «potente» (1–9) | |
| **concretezza** | quanto è fisica o astratta (1–9) | *legno* alta, *idea* bassa |
| **immaginabilità, familiarità** | quanto è facile da figurare, quanto è comune (1–9) | |
| **frequenza d'uso** (zipf) | quanto è rara | *scricchiolava* è raro |
| **salienza e distacco** | quanto è *davvero* emotiva, e quanto la prima emozione stacca dalla seconda | |
| **fonologia** | durezza/morbidezza dei suoni | |

Il punto delicato, e la scelta più onesta del progetto: **la salienza da sola
mente**. «Silenzio» e «tavolo» hanno un'emozione dominante anche loro, ma con
salienza bassa e distacco quasi nullo. Per questo la GUI mostra sempre *due*
numeri insieme (quanto è emotiva, e quanto stacca dalla seconda emozione): dice
a chi guarda **quando non fidarsi**.

### Idea 3 — Il risultato utile non è il testo: sono i numeri

La trascrizione è il mezzo, non il fine. Il fine è poter dire: «in questa frase
l'arousal è salito a 7,2, la concretezza è bassa, l'emozione dominante è
tristezza». Sono valori che un altro software sa usare per muovere una luce o
un suono.

Da qui la scelta di progetto più importante per il teatro: **tutti i valori
calcolati sono instradabili verso l'esterno**, con un click, senza scrivere
codice (vedi §7).

### Idea 4 — La macchina deve dire quanto è affidabile

Un sistema che sbaglia in silenzio è inutilizzabile in scena. Il prototipo ha un
filtro anti-allucinazione (i modelli piccoli, su rumore, inventano frasi) basato
su cinque segnali: energia dell'audio, probabilità di «non parlato»,
confidenza del decoder, ripetitività del testo, quota di parole inesistenti.
Ogni scarto viene **mostrato** con testo, motivo e numeri. In teatro questo è
anche materiale: lo scarto tra ciò che l'attore ha detto e ciò che la macchina
ha creduto di sentire è, di per sé, una scena possibile.

---

## 4. Il viaggio di una frase

```
microfono
   │
   ▼
1. rilevatore di voce (VAD)  ── "sta parlando" / "ha smesso"
   │
   ├──▶ 2a. anteprima veloce  ──▶ testo provvisorio (si aggiorna mentre parli)
   │
   └──▶ 2b. trascrizione finale ──▶ testo definitivo + tempi di ogni parola
             │
             ▼
3. analisi linguistica (lemma, tipo di parola) + incrocio con i lessici
             │
             ▼
4. profilo di ogni parola + sintesi della frase (emozione, valenza, arousal…)
             │
             ├──▶ 5a. pagina web (WebSocket): testo colorato, pannelli, latenze
             └──▶ 5b. uscita OSC / MIDI verso il software di scena
```

Traduzione per chi non è del mestiere:

1. **Rilevatore di voce.** Un piccolo modello ascolta il microfono e decide solo
   due cose: c'è voce / non c'è. Non capisce le parole, ma è affidabile e
   gratuitamente veloce. Serve a tagliare il discorso in frasi.
2. **Trascrizione.** Un modello di riconoscimento vocale (Whisper, nella
   versione veloce `faster-whisper`) converte l'audio in testo. Ne girano due:
   uno piccolo e rapidissimo che produce un'**anteprima** mentre l'attore parla,
   e uno che produce il **testo definitivo** quando la frase si chiude.
3. **Analisi.** Un analizzatore grammaticale italiano riduce ogni parola alla
   sua forma base («scricchiolava» → «scricchiolare») e dice che tipo di parola
   è (verbo, nome, articolo…). Le parole «vuote» (articoli, preposizioni) vengono
   riconosciute e lasciate grigie: non hanno profilo emotivo, e fingere il
   contrario sarebbe disonesto.
4. **Profilo.** Ogni parola viene cercata in tre lessici scientifici italiani
   (§5) e riceve il suo pacchetto di misure. La frase riceve una sintesi.
5. **Uscita.** Tutto va alla pagina web (che si aggiorna in tempo reale) e, se
   acceso, ai canali OSC/MIDI.

Il punto da capire: **il testo definitivo arriva quando la frase è finita**. Non
è un difetto del prototipo, è come funziona Whisper (non è un sistema
«streaming»). Solo i sistemi che conoscono il copione in anticipo possono
mirare alla singola parola sincronizzata (§12).

---

## 5. I componenti software

Nessun pezzo è stato scelto per moda: ognuno ha un motivo e un'alternativa
scartata. La colonna «se manca» dice cosa succede davvero, non cosa dovrebbe
succedere.

### 5.1 Il motore (Python)

| componente | cosa fa | perché questo | se manca |
|---|---|---|---|
| **Python 3.11/3.12** | tiene insieme tutto | il costo non è nel linguaggio: l'asr lo fanno C++/C dentro le librerie. Riscrivere l'orchestrazione in Rust non sposta il numero che conta (la latenza del modello) | — |
| **RealtimeSTT 1.2** | orchestra microfono, VAD, anteprima, frase finale | è l'unico progetto maturo che fa *tutte* queste cose insieme in Python, con i callback che servono | niente anteprima: si riscrive `app/pipeline.py` |
| **faster-whisper / CTranslate2** | trascrizione vera e propria | Whisper «ufficiale» è lento; questa versione dichiara ~4× la velocità a parità di accuratezza e sta in CPU | niente testo |
| **Silero VAD (ONNX)** | decide quando l'attore parla e quando ha smesso | piccolo, affidabile, non serve GPU | si può usare l'energia del segnale, ma peggiora |
| **PyAudio / PortAudio** | legge il microfono | standard di fatto | niente audio |
| **spaCy + `it_core_news_sm`** | lemma e tipo di parola | 3 ms per frase, gira in locale, nessun servizio esterno | il programma funziona lo stesso, con un tokenizzatore banale e senza tipo di parola |
| **uv** | installa e isola le dipendenze | veloce, riproducibile | `pip` |

### 5.2 I lessici (le conoscenze)

Tutti offline, deterministici, caricati in ~0,4 s, nessuna chiamata a Internet in
scena.

| risorsa | cosa dà | copertura | licenza |
|---|---|---|---|
| **ItEM** (Università di Pisa) | le 8 emozioni di Plutchik per parola | 29.999 lemmi | CC BY-NC-SA |
| **ANEW-It** (Montefinese et al. 2014) | valenza, arousal, dominanza, concretezza, immaginabilità, familiarità | 1.121 parole | uso di ricerca |
| **SUBTLEX-IT** | frequenza d'uso (quanto una parola è rara) | 505.101 forme | CC BY-SA |

Nessuno di questi lessici «capisce» la frase: danno il valore **della parola**.
Per la frase il prototipo fa una media, e lo dice: è una semplificazione, non
un'interpretazione.

> **Perché ANEW-It copre solo ~1.100 parole**: è un lessico costruito per
> esperimenti psicologici, non per l'italiano intero. La GUI mostra `—` invece di
> inventare un valore. È una scelta: in scena un buco dichiarato è meglio di un
> numero falso.

### 5.3 Il display (la pagina web)

| componente | cosa fa | perché questo |
|---|---|---|
| **FastAPI + uvicorn** | serve la pagina e trasmette gli eventi | poche righe, asincrono, un solo processo |
| **WebSocket** | canale sempre aperto verso il browser | la pagina si aggiorna 5–20 volte al secondo senza polling |
| **HTML + CSS + JavaScript, zero framework** | disegna testo, pannelli, metriche | si apre in qualsiasi browser, si modifica in un minuto, niente da compilare o installare |

### 5.4 L'uscita verso la scena

| componente | cosa fa | perché questo | se manca |
|---|---|---|---|
| **OSC su UDP** (codificato a mano, ~20 righe) | manda un numero a un indirizzo, es. `/voce/sentence/arousal` = 0,71 | è il linguaggio di QLab, TouchDesigner, SuperCollider, Max, Pure Data. Nessuna dipendenza da installare | — (sempre disponibile) |
| **MIDI (Control Change)** via `mido` + `python-rtmidi` | manda un valore 1–127 su un canale, come un fader fisico | è il linguaggio di Ableton, luci DMX via converter, mixer digitali, qualsiasi tastiera | l'app parte lo stesso: OSC funziona, il MIDI si dichiara non disponibile |

### 5.5 Il controllo (la console)

La console di regia avvia tutto, attende che i modelli siano caldi, stampa un
blocco di stato leggibile e chiude l'applicazione con **un tasto**, fermando in
ordine il recognizer, la porta MIDI e i socket. È l'unico modo per essere sicuri
di non lasciare processi a metà durante una prova.

```
== stato
  server        in ascolto su 127.0.0.1:8848                        ok
  lessici       ItEM 29.999 · ANEW-It 1.121 · SUBTLEX 505.101       ok
  analizzatore  spacy:core_news_sm                                  ok
  modello       tiny · cpu · int8                                   pronto
  filtro        rms>0.004 · p_ns<0.6 · lp>-0.85 · cr<2.4            attivo
  OSC           127.0.0.1:9000                                      pronto
  MIDI          Midi Through:Midi Through Port-0 14:0               pronto

  premi q per chiudere · b apre la GUI · s ripete lo stato · ? aiuto
```

`q` chiude, `b` riapre la GUI nel browser, `s` ripete il blocco di stato.
`Ctrl+C` e la chiusura della finestra del terminale fanno la stessa cosa di `q`.


---

## 6. Che cosa si vede (la pagina web)

- **Il testo dal vivo**: la frase in corso a caratteri grandi, le frasi chiuse
  sopra. Ogni parola è colorata secondo l'emozione dominante, con intensità
  proporzionale alla salienza; le parole funzionali restano grigie; le parole
  rare hanno peso tipografico maggiore.
- **Pannello «parola»**: lemma, tipo, sillabe, le 8 emozioni con barre, le norme
  psicologiche, il ritardo con cui è comparsa, la confidenza.
- **Pannello «frase»**: emozione dominante aggregata, valenza/arousal/concretezza
  medie, quante parole il lessico conosce, i valori di qualità della
  trascrizione.
- **Striscia dei ritardi**: ogni parola è un punto sulla distanza tra quando è
  stata detta e quando è comparsa, con le soglie percettive a 1, 2, 3 secondi.
- **Barra in alto**: stato (in ascolto / parla / trascrivo), latenza del primo
  testo, latenza media della frase, costo di calcolo, numero di frasi, scarti.
- **Pannello «instradamento»** (§7): audio, **modello whisper**, valori OSC/MIDI
  e **accordi per emozione**.

![La GUI: trascrizione con parole colorate, pannello parola e pannello frase](img/gui.png)

*La pagina in modalità demo (`--demo`): le frasi sono simulate, i valori sono
calcolati davvero sui lessici. A sinistra il testo vivo, con ogni parola colorata
secondo l'emozione e più marcata se rara. A destra: la parola bloccata (`paura`,
salienza 0,74, valenza 3,5, ritardo 2.772 ms, confidenza 0,90), la sintesi della
frase, la striscia dei ritardi con le soglie a 1–2–3 s, e lo scarto mostrato con
i suoi numeri.*

Cliccando una parola la si «blocca» (il pannello smette di seguirla); `Esc`
torna a «segue l'ultima».

Questa pagina **non è la regia**: è la sala di controllo. Serve a capire cosa sta
succedendo e a decidere, non a fare lo spettacolo.

---

## 7. Cosa esce: i 42 valori instradabili

Dalla GUI si apre «instradamento» e si trova la lista di **42 valori** in tre
gruppi. Ogni riga ha il valore live a destra e due pastiglie cliccabili: **OSC**
e **MIDI**. Un click accende quel canale, due click accendono entrambi.

| gruppo | quanti | esempi |
|---|---|---|
| **frase** | 15 | le 8 emozioni aggregate, valenza, arousal, dominanza, concretezza, immaginabilità, familiarità, quota di parole note |
| **parola** | 21 | salienza, distacco, le 8 emozioni della parola, le 6 norme, frequenza (zipf), durezza/morbidezza, ritardo di comparsa, confidenza |
| **motore** | 6 | latenza del primo testo, latenza dell'ultima frase e media, costo di calcolo, numero di frasi, numero di scarti |

![Il pannello instradamento con due valori accesi, uno su OSC e uno su OSC+MIDI](img/instradamento.png)

*Il pannello «instradamento» (modalità demo). `arousal` acceso su **OSC e MIDI** (canale 3, CC 10,
range 1–9 → 1–127), `concretezza` sul solo OSC, `dominanza` spenta. Ogni riga ha i
suoi parametri: messaggio OSC, porta, canale e CC MIDI, range di partenza e di
arrivo.*

**Come escono**

| | MIDI | OSC |
|---|---|---|
| messaggio | Control Change | un messaggio con un numero decimale |
| destinazione | porta scelta + **canale 1–16** + **CC 0–127** per riga | **indirizzo** per riga (default `/voce/<gruppo>/<nome>`) + porta |
| valore | rimappato su **1–127** | rimappato su **0–1** |

Il range di partenza è quello vero della misura (es. valenza 1–9, emozione 0–1,
ritardo 0–15000 ms) ed è modificabile per riga, così come quello di arrivo: se un
parametro vuole 0–127 invece di 1–127, o se si vuole invertire (9→1), si cambiano
due numeri. Il valore è **tagliato** agli estremi, mai «girato». Un valore che
non esiste (es. valenza di una parola fuori dal lessico) **non viene spedito**.

I parziali (il testo provvisorio) arrivano molte volte al secondo: c'è un tetto
di frequenza per riga (default 20 al secondo) e la **frase finale passa sempre**.
La casella «manda anche i parziali» si può spegnere: è la scelta giusta per
comandare una luce che non deve tremare.

**Accordi per emozione (note, non CC)**

Un CC segue un numero che scorre; un accordo è un **evento**. Nel pannello
«accordo MIDI per emozione» ogni emozione ha una lista di note (default 4,
modificabili, massimo 8). Quando la sensazione prevalente **cambia**, quelle note
partono **insieme** sullo stesso canale con la velocity scelta e vengono spente
dopo `duration_ms`.

| emozione | note di partenza | perché |
|---|---|---|
| rabbia | 48 54 55 61 | cluster basso con tritono e semitono |
| gioia | 60 64 67 72 | maggiore con l'ottava |
| paura | 49 52 55 58 | settima diminuita |
| tristezza | 57 60 64 67 | minore con la settima |

Le altre (fiducia, disgusto, sorpresa, attese) hanno accordi analoghi, tutti
modificabili. Tre regole evitano l'effetto «mitraglia»: si suona **solo al
cambio** di emozione (`retrigger` spento), c'è un **intervallo minimo** e una
**soglia** sull'intensità. `↗` su una riga suona quell'accordo subito, senza
aspettare che venga detto. Alla chiusura i `note_off` pendenti partono comunque,
così non resta un accordo appeso nel synth.

In cima al pannello ci sono le **scene**: configurazioni complete degli accordi
che si caricano con un click o con i **tasti `1`–`9`** mentre si guarda la
trascrizione. Le due di partenza sono la mappatura scritta a mano: `accordi`
(canale 3, quattro note per emozione) e `singole` (canale 4, una nota fissa per
emozione). I nomi stanno in **8 caratteri**: si leggono di sfuggita e si
richiamano con un tasto. Cambiare scena non ricarica nulla: sostituisce solo la
configurazione degli accordi, lascia le note vecchie e riparte pulito. Per una
prova in scena basta: `1` = accordi, `2` = note singole, e le scene nuove si
salvano dalla stessa riga con `salva`.

Sotto, in «comportamento» (richiuso di default): cosa fa un accordo nuovo a
quello che sta ancora suonando — **sostituisci** (default, il più leggibile),
**aggiungi** (si sommano e decadono), **tieni premuto** (`latch`: dura finché non
cambia emozione, con il pulsante «lascia le note» per chiudere a mano) —, la
**trasposizione** in semitoni per adattare gli otto accordi alla tonalità del
brano, e l'**arpeggio** in millisecondi (0 = note perfettamente insieme).

**Esempi concreti di instradamento**

| quello che vuoi in scena | valore da accendere | destinazione tipica |
|---|---|---|
| la luce si scalda quando la frase è più «energica» | `frase · arousal` → MIDI ch 1, CC 10 | dimmer / console luci con ingresso MIDI |
| il fondo video diventa astratto quando la frase è astratta | `frase · concretezza` → OSC su TouchDesigner | `concretezza` 1–9 mappata 0–1 |
| il riverbero si apre solo sulle frasi «tese» | `frase · emozione paura` → OSC su Ableton/Max | 0–1 |
| il sistema si «accorge» che la parola è rara | `parola · frequenza zipf` → MIDI CC | valori bassi = parola rara |
| misurare il ritardo come materiale visivo | `motore · latenza finale` → OSC | numero di millisecondi (0–1 su 2000 ms) |
| mostrare in scena quanto la macchina è incerta | `parola · confidenza` → OSC | sotto una soglia: nessun effetto |
| accordo che cambia colore armonico quando la scena passa dalla calma alla collera | **accordo** `rabbia` → MIDI ch 1, 4 note | synth/pad: le note arrivano già insieme |
| campanello che suona solo quando la frase è davvero `sorpresa` | **accordo** `sorpresa` → soglia 0,5 | evita accordi su emozioni debolmente rilevate |

---

## 8. I numeri misurati (e come leggerli)

Misura su un portatile i7-12700H, CPU, modello `tiny`, italiano, nessuna GPU.

| metrica | valore | cosa significa in scena |
|---|---|---|
| primo testo provvisorio | **340–710 ms** | il pubblico non fa in tempo ad accorgersi che c'è un ritardo |
| testo definitivo dopo la fine della frase | **250–290 ms** | impercettibile |
| costo di calcolo (RTF) | **0,05–0,08** | il 5–8% di un core: la CPU non è il problema |
| copertura lessicale | **~60%** delle parole, **100%** delle parole di contenuto | articoli e preposizioni restano senza profilo: è voluto |
| ritardo della **prima parola** di una frase di 8,7 s | **8,7 s** | la frase intera arriva alla fine: è il numero che condanna l'uso «parola → immagine» |

Quest'ultima riga è la più importante da capire. Il testo definitivo arriva tutto
insieme quando la frase si chiude: la prima parola di una frase lunga paga
l'intera attesa. **Non è un bug**: è come funziona un riconoscitore che non
conosce il copione. Per la parola sincronizzata serve un'altra strada (§12).

---

## 9. Cinque modi di usarlo in uno spettacolo

### A. La voce che muove la luce (il più solido)

L'attore parla; l'arousal o la valenza della frase mandano un Control Change a
una console luci. Il cambio avviene **quando la frase si chiude**, cioè nel
silenzio: sembra intenzione, non sembra un bug.

- Serve: un computer, un microfono buono, la console luci con ingresso MIDI (o
  un converter).
- Rischio: la media di frase appiattisce. Se il testo è lirico, l'arousal varia
  poco: misura prima di decidere.
- Variante forte: mappare `emozione paura` su un parametro che *non* si sente
  sempre (un filtro, un riverbero), così la scena non «illumina la paura» ma la
  fa vibrare.

### B. Il testo come materia visiva

La pagina web proiettata: il pubblico vede le parole colorate mentre vengono
dette, e vede i numeri. Non è un sottotitolo, è un **commento misurato**.

- Serve: un proiettore, la pagina a schermo intero.
- Rischio: il testo provvisorio si riscrive mentre l'attore parla. Va bene per
  un effetto «macchina che ascolta», non per far leggere una battuta.
- Regia consigliata: la frase chiusa resta, il parziale è più tenue.

### C. La macchina tradita (lo scarto)

Si mostra anche ciò che il sistema **scarta** e perché: la frase che non ha
sentito, il rumore preso per parola, il livello di confidenza. Il pubblico vede
un sistema che cerca di capire e fallisce.

- Serve: solo la GUI, nessun altro software.
- Perché funziona: lo scarto tra intenzione e ricezione è il materiale teatrale
  più antico che esista, qui però è **visibile e misurato**.

### D. Il ritardo come scrittura

Si mappa la latenza (`motore · latenza finale`) su un parametro visibile: per
esempio l'ampiezza di una figura che «si gonfia» quanto più il sistema è in
ritardo, o un suono che accompagna l'attesa. Il ritardo non è più un difetto da
nascondere: è il tema.

- Serve: OSC verso un software video/audio.
- Regia consigliata: usarlo in una sola scena. Tre minuti di questo sono un
  saggio; dieci sono una tesi.

### E. La prova come misura (il modo meno spettacolare e più utile)

Prima di scegliere qualunque effetto, si fanno dieci frasi lette in prova e si
guardano i numeri: quanto varia l'arousal su *quel* testo? la concretezza
distingue le scene? il filtro scarta frasi buone?

- Serve: mezz'ora, il prototipo, il copione.
- Risultato: si scopre che su un testo teatrale tipico solo **6–10 misure**
  variano abbastanza da poter comandare qualcosa. Le altre sono sala di
  controllo, non leve di scena.

---

## 10. Come si prepara una prova (protocollo minimo)

1. **Avvio.** `.venv/bin/voce --demo` per prendere confidenza con la GUI senza
   microfono. Poi `.venv/bin/voce --model small` con il microfono vero.
2. **Microfono.** Un microfono vicino alla bocca batte qualsiasi modello più
   grande. Il riverbero della sala è il primo nemico.
3. **Soglie.** Si legge una pagina ad alta voce; si guardano le frasi accettate
   e quelle scartate con i loro numeri; se le frasi buone vengono scartate, si
   passa a un filtro più permissivo (`--gate loose`).
4. **Modello.** `tiny` per la velocità massima, `small` per la qualità (circa 3×
   il tempo di calcolo, ancora abbondantemente in tempo reale). Oltre a
   `voce --list-models`, il modello si cambia **dalla GUI** (pannello
   instradamento, «modello whisper») senza riavviare: la frase in corso si perde,
   il resto continua e la scelta resta salvata per il prossimo avvio.
5. **Misure.** Si annotano latenza del primo testo e della frase, e la
   distribuzione dei ritardi. Se la prima parola arriva dopo 5 secondi, nessun
   effetto «parola → immagine» è possibile su quel testo.
6. **Instradamento.** Si accende un valore alla volta, si prova con `↗`, si
   verifica che il ricevente risponda, e solo dopo si combina.
7. **Chiusura.** `q` nella console. Sempre. Anche tra una prova e l'altra.

---

## 11. Quello che non fa (da dire in sala, non nascondere)

| limite | conseguenza pratica |
|---|---|
| il testo provvisorio si riscrive mentre l'attore parla | inadatto a far leggere una battuta; adatto a un effetto «ascolto» |
| il testo definitivo arriva a fine frase | niente sincronizzazione sulla singola parola |
| il modello piccolo inventa frasi su rumore | serve il filtro; in stanze rumorose va tarato |
| i valori sono **della parola**, non della frase | la sintesi di frase è una media: dichiarata, non «capita» |
| non c'è analisi della prosodia (tono, volume, velocità) | «come lo dice» non è ancora misurato, solo «cosa dice» |
| non c'è memoria tra le repliche | lo «scarto rispetto alle prove» non è ancora possibile |
| non c'è allineamento sul copione | è il prossimo passo, e cambierebbe il progetto (§12) |
| le soglie del filtro non si cambiano dalla GUI | si cambiano da riga di comando, prima dello spettacolo |

---

## 12. Il passo che cambierebbe tutto (e perché non c'è ancora)

In teatro il testo è **noto in anticipo**. Se il sistema conosce il copione, non
deve «trascrivere»: deve capire *a che punto del copione è l'attore*. Il problema
cambia natura:

- da «errore di parola al 5–15%» a «posizione nel testo ±150–300 ms»;
- robustezza superiore di uno o due ordini di grandezza;
- la parola sincronizzata diventa possibile.

Il prototipo attuale misura il **canale libero** (l'improvvisazione, lo scarto dal
copione), che è il caso più difficile e il più onesto da misurare. L'allineamento
sul copione è la strada indicata come prossimo passo, non un lavoro fatto.

---

## 13. Glossario per non addetti

| termine | traduzione |
|---|---|
| **ASR** | riconoscimento automatico del parlato: audio → testo |
| **VAD** | rilevatore di attività vocale: dice solo «c'è voce / non c'è» |
| **token / parola** | unità di testo; qui «parola» significa una parola italiana |
| **lemma** | forma base di una parola: *scricchiolava* → *scricchiolare* |
| **latenza** | quanto tempo passa tra la causa e l'effetto |
| **RTF** | quanto tempo di calcolo serve per ogni secondo di parlato (0,06 = 6%) |
| **allucinazione** | quando il modello «sente» una frase che nessuno ha detto |
| **gate / filtro** | le regole che decidono se credere a una frase |
| **zipf** | misura di quanto una parola è comune (alta = comune) |
| **valenza / arousal** | quanto è piacevole / quanta energia porta |
| **OSC** | protocollo di messaggi per software creativi: indirizzo + numero |
| **MIDI CC** | messaggio musicale standard: canale + numero di controllo + valore 0–127 |
| **WebSocket** | canale sempre aperto tra server e browser |
| **CC 1–127** | il valore che il prototipo manda al MIDI, rimappato dal range della misura |

---

## 14. Requisiti per portarlo in teatro

- **Computer**: un portatile recente basta. Nessuna GPU necessaria; una GPU
  migliora il modello, non l'esperienza.
- **Microfono**: il fattore più importante di tutti. Vicino, direzionale, con
  poco riverbero. Un modello grande con un microfono lontano è peggio di un
  modello piccolo con un microfono vicino.
- **Rete**: solo locale (127.0.0.1). Nessun servizio cloud: dopo il primo
  download dei modelli e dei lessici, lo spettacolo funziona offline.
- **Uscita**: cavo MIDI/USB verso la console, oppure rete locale per OSC.
- **Persona**: qualcuno che sappia riavviare l'applicazione e leggere il blocco
  di stato. Non serve un programmatore.
- **Ripetibilità**: la stessa macchina, lo stesso microfono, le stesse soglie.
  In tournée questo è ciò che rende la scena identica ogni sera.

---

## 15. Come si avvia (comandi minimi)

```bash
./scripts/setup.sh                 # una volta: ambiente, modelli, lessici
.venv/bin/voce --demo              # GUI con trascrizione simulata
.venv/bin/voce                     # microfono, modello veloce
.venv/bin/voce --model small       # più qualità, ancora in tempo reale
.venv/bin/voce --list-models       # cosa è a bordo, cosa si scarica
```

La GUI si apre su <http://127.0.0.1:8848>. La console dice se è tutto a posto e
chiude con `q`.

![La console di regia in un terminale vero](img/console.png)

*La console in un terminale vero (modalità demo): banner di avvio, log delle librerie, blocco di
stato con `ok` / `pronto` / `attivo`, e i tasti disponibili. Niente da digitare,
niente da sapere a memoria: `q` e il programma si chiude in ordine.*

---

## 16. Dove sta cosa (per chi vuole leggere il codice)

| file | ruolo |
|---|---|
| `app/pipeline.py` | l'unico file che conosce il recognizer; latenze, modalità demo |
| `app/asr.py` | trascrizione, qualità, tempi di ogni parola, filtro |
| `app/lexicons.py` | caricamento lessici, lemma, sintesi di frase |
| `app/outbound.py` | i 42 valori, la rimappatura, OSC e MIDI |
| `app/console.py` | console di regia: stato, chiusura pulita |
| `app/server.py` | pagina web, WebSocket, API |
| `app/static/` | la GUI: un HTML, un CSS, un JS |
| `docs/analisi-voce-in-scena.md` | l'analisi drammaturgica da cui nasce il progetto |
| `README.md` | manuale tecnico e numeri aggiornati |
