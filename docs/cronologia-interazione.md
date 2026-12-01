# Cronologia dell'interazione — come è nata *voce immersiva*

Ricostruzione di tutti i prompt che hanno portato all'applicazione, in ordine
cronologico, con quello che ogni richiesta ha prodotto. I testi sono **verbatim**
(compresi refusi e punteggiatura), perché servono a leggere l'evoluzione del
modo di chiedere, non a fare bella figura.

Fonte: i file di sessione in
`~/.pi/agent/sessions/--home-lupin3rd-repo-git-voce-immersiva--/`
(4 sessioni, 10 prompt utente, dal 28 novembre al 1º dicembre 2026).

---

## Il percorso in una tabella

| # | Quando | Prompt (sintesi) | Cosa è cambiato nel progetto |
|---|---|---|---|
| 1 | 28/11 21:19 | Analisi: voce dell'attore → interazioni. *Niente codice* | Documento di analisi: ASR, lessici italiani, latenze, uso teatrale |
| 2 | 28/11 21:54 | "Proviamo a scriverlo": RealtimeSTT + GUI minimale | Nasce l'applicazione (Python + browser), `docs/analisi-voce-in-scena.md` diventa il riferimento |
| 3 | 28/11 22:24 | "Ottima base di partenza" | Proposta dei 3 passi successivi a costo/valore decrescente |
| 4 | 28/11 22:25 | "Facciamo 1 e 2" | Gate anti-allucinazione + timestamp per parola in GUI |
| 5 | 29/11 09:52 | Instradamento OSC/MIDI cliccabile dalla GUI | Da "misuratore" a "strumento di scena": 42 valori instradabili, config persistita |
| 6 | 29/11 11:08 | Avvio e chiusura pulita da console | Console interattiva con stato leggibile e tasto di uscita |
| 7 | 29/11 15:43 | Guida .md per non tecnici | `docs/guida-applicazione.md`: idee, componenti, uso a teatro |
| 8 | 29/11 16:03 | Aggiungere screenshot | Tre immagini reali (GUI, instradamento, console) |
| 9 | 29/11 16:10 | Convertire in PDF | `docs/guida-applicazione.pdf` via Chromium/DevTools, `scripts/make_pdf.py` |
| 10 | 01/12 20:29 | Questo documento | Meta: ricostruzione della conversazione |

**Quattro fasi nette:** *pensare* (1) → *provare* (2–4) → *controllare la scena* (5–6) → *spiegare e condividere* (7–9). Il codice non compare mai prima che l'idea sia stata discussa e limitata.

---

## Sessione 1 — 28/11/2026, 21:19
### L'analisi, senza scrivere codice

> vorrei fare una analisi su come utilizzare una voce di un attore in scena per generare altre interazioni, quindi vorrei una tua analisi sulle possibilità di acquisizione e di trascrizione in tempo reale della voce (ad esempio RealtimeSTT ?) per poi approfondire il tuo studio per capire cosa si potrebbe fare con le parole (generare immagini?); quali valori potrei avere dalle pareole?? ci sono vocabolari italiani per comprendere l'intenzione delle parole dell'attore? (non scrivere codice, sono una analisi approfondita su cose potremmo fare a partire dalla lettura dell'attore

**Cosa chiede, in sostanza:** non un programma, ma una mappa. Tre domande dentro una:
acquisizione/trascrizione in tempo reale, cosa estrarre dalle parole, quali risorse
italiane esistono per leggere l'intenzione.

**Cosa ha prodotto:** `docs/analisi-voce-in-scena.md`. I punti che poi hanno
governato tutte le scelte successive:

- i **tre orologi** da tenere separati (parola ~150–300 ms, immagine 0,5–2 s,
  percezione 2–4 s) e la conseguenza: il budget è percettivo, non tecnico;
- il **ritardo regolare è stile, quello irregolare è rumore**;
- la parola non è un valore ma un **profilo** (valenza, arousal, concretezza,
  emozioni, salienza, astrattezza, frequenza d'uso, fonologia);
- il **rischio #1**: se l'immagine spiega il testo, l'attore diventa doppiatore di
  sé — contromisure: ritardo deliberato, incompletezza, sottrazione;
- il **criterio di non-ritorno**: se l'allineamento sul copione non funziona, il
  resto è decorazione.

Il "non scrivere codice" è la parte più importante del prompt: ha imposto di
decidere *cosa* prima di decidere *come*.

---

## Sessione 2 — 28/11/2026, 21:54 → 22:25
### Dal documento al prototipo, poi due miglioramenti mirati

> potremmo provare a scrivere un piccolo software con RealtimeSTT che prende l'audio e trascrive in tempo reale il testo, quindi usa il modello più veloce, vediamo cosa viene fuori, poi usiamo questi vocabolari italiani per avere informazioni in tempo reale sulle parole... che linguaggio conviene utilizzare? naturalmente scegli quello più performante, con una GUI minimale che mostra queste informazioni

**Cosa chiede:** qualcosa di **eseguibile domani**, col modello più veloce, la GUI
minima, e — decisione delegata — "scegli tu il linguaggio più performante".

**Cosa ha prodotto:** lo scheletro dell'applicazione.

| File | Ruolo |
|---|---|
| `app/pipeline.py` | riconoscitore + metriche di latenza (unico file accoppiato a RealtimeSTT) |
| `app/lexicons.py` | ItEM, ANEW-It, SUBTLEX-IT; lemma/POS con spaCy, fallback morfologico |
| `app/text.py` | sillabe e tessitura consonantica, calcolate |
| `app/server.py` | FastAPI + WebSocket |
| `app/static/` | GUI: un HTML, un CSS, un JS, zero framework |
| `scripts/` | `setup.sh` senza root, `fetch_resources.py` |

La risposta sul linguaggio è diventata un principio architetturale: **Python per
il motore, browser per la GUI**, perché il collo di bottiglia è nel modello
(CTranslate2, ONNX Runtime, PortAudio), non nell'orchestrazione — e la migrazione
sensata è cambiare *motore*, non linguaggio.

> ottima base di partenza

Il prompt più corto della serie, e uno dei più utili: è un **via libera** che
sposta l'iniziativa dall'utente all'assistente. La risposta è una lista
prioritizzata di tre passi per rapporto valore/costo:

1. gate anti-allucinazione (`no_speech_prob` + energia + lunghezza minima);
2. timestamp **per parola** in GUI;
3. protocollo di misura WER/CER per modello, con CSV.

> facciamo 1 e 2, così domani provo una lettura e vediamo come va

**Cosa chiede:** selezione, non riscrittura. **Cosa ha prodotto:** executor + gate
nel pipeline (`--no-speech-threshold`, preset `normal`/`loose`/`off`), striscia dei
ritardi con soglie 1 s / 2 s / 3 s, ritardo e confidenza per parola, conteggio
degli scarti. E l'avvertenza che accompagna tutto il resto del progetto: i numeri
misurati con voce sintetica **vanno verificati sulla voce vera**, non creduti.

---

## Sessione 3 — 29/11/2026, 09:52 → 16:10
### Dallo strumento di misura allo strumento di scena

> vorrei aggiungere ora la possibilità attraverso la gui di decidere cosa inviare tramite OSC o MIDI, cioè deve essere semplice per ognuno dei valori che vengono prodotti con un click abilitarne la spedizione tramite OSC o MIDI o entrambi, quindi deve essere possibile scegliere il canale MIDI ed il valore deve essere rimappato su un valore 1-127 oppure con OSC decidere porta e messaggio; sono stato chiaro?

**Cosa chiede:** il passaggio concettuale più grande di tutta la serie. Fino a qui
l'app *mostrava*; da qui l'app **manda**. Ogni valore diventa una riga
instradabile con due chip, `OSC` e `MIDI`; MIDI con canale 1–16, CC, valore
rimappato su 1–127; OSC con indirizzo e porta, valore float.

Il "sono stato chiaro?" è una richiesta di **verifica di comprensione prima
dell'implementazione**: la risposta riformula il requisito in comportamento
osservabile prima di toccare il codice.

**Cosa ha prodotto:** 42 valori instradabili (15 frase + 21 parola + 6 motore),
config persistita su file e applicabile a caldo, pulsante di prova, remapping
sorgente→destinazione modificabile.

> vorrei avere la possibilità di chiudere l'applicazione correttamente da console, quindi la console dovrebbe far partire il programma, e dirmi se è tutto ok e poi darmi la possibilità con un tasto di chiudere il software, ok?

**Cosa chiede:** un ciclo di vita, non una feature. Tre requisiti in una frase:
avvio, **diagnosi leggibile**, chiusura pulita con un tasto. La parola chiave è
"correttamente": niente processi orfani, niente audio rimasto aperto.

> prepara un file .md in cui descrizi l'applicazione realizzata finora con le idee utilizzate ed anche i componenti software che stiamo utilizzando, insomma un file che mi permetta di spiegare a delle persone che non conoscono questo tema in che modo questo applicativo e con che idea è stato corstruito ed come potremmo utilizzarlo dentro uno spettacolo teatrale

**Cosa chiede:** un cambio di destinatario. Non più "io e te che parliamo di
codice", ma **persone che non conoscono né ASR né MIDI**. Da qui la struttura per
domande e non per moduli: in una frase, il problema teatrale, le quattro idee
portanti, il viaggio di una frase, i componenti con "cosa fa / perché questo / se
manca", i 42 valori, sei esempi d'uso concreto.

**Cosa ha prodotto:** `docs/guida-applicazione.md`, ~500 righe, linkato dal README.

> vorrei aggiungere anche un paio di screenshots nel file md

**Cosa ha prodotto:** non mockup ma catture reali — GUI, pannello di
instradamento, console in un terminale X vero (`docs/img/*.png`).

> trasformami il file md in un PDF così posso condividerlo facilmente

**Cosa ha prodotto:** `docs/guida-applicazione.pdf`, 14 pagine A4, con copertina,
indice cliccabile, segnalibri annidati, piè di pagina numerato. Senza `pandoc` né
LaTeX: Chromium pilotato via DevTools da `scripts/make_pdf.py`.

Nota di onestà tecnica nella risposta: l'indice **non ha i numeri di pagina**,
perché Chromium non sa dove finirà una sezione prima di impaginare. Limite
dichiarato, non nascosto.

---

## Sessione 4 — 01/12/2026, 20:29
### Il ritorno sul processo

> puoi scrivere in un file .md tutti i prompt che ti ho dato per realizzare questa applicazione, voglio capire come si è evoluta la nostra interazione

L'ultimo prompt non riguarda l'applicazione: riguarda **il metodo**. Chiede di
trattare la conversazione come un artefatto da leggere — ed è ciò che state
leggendo.

---

## Come si è evoluta la richiesta

**1. Dal possibile al misurabile.** Il primo prompt chiede "cosa potremmo fare".
L'ultimo del secondo giorno chiede "domani provo una lettura e vediamo come va".
La domanda si sposta dallo spazio delle possibilità a un esperimento con una data.

**2. La delega diventa selettiva.** All'inizio la scelta tecnica è ceduta in blocco
("scegli quello più performante"). Poi si restringe: "facciamo 1 e 2", cioè
l'utente tiene per sé la decisione su *cosa* vale la pena e lascia all'assistente
il *come*.

**3. L'utente scrive da regista, non da sviluppatore.** I requisiti arrivano come
comportamenti percepiti — "con un click", "con un tasto", "che sia semplice" — e
non come specifiche di API. Le specifiche le ricostruisce l'assistente, e le fa
confermare prima di implementare ("sono stato chiaro?").

**4. Il confine dell'applicazione si allarga in tre direzioni.** Prima misura una
voce; poi la manda a un sistema di scena (OSC/MIDI); poi si prende cura del proprio
ciclo di vita (console); infine si spiega a chi non c'era. È lo stesso prodotto
visto da tre pubblici: l'attore, il tecnico, il pubblico.

**5. La documentazione non è un extra finale.** Il documento di analisi del primo
giorno ha vincolato le scelte di tutti i giorni successivi (ritardo deliberato,
profilo invece di valore, criterio di non-ritorno). La guida per non tecnici non è
un riassunto: è la stessa architettura raccontata a un altro destinatario.

**6. Il prompt più corto ha prodotto il salto più grande.** "Ottima base di
partenza" non contiene requisiti: contiene fiducia e un cambio di ruolo. Da lì è
uscita la priorizzazione che ha definito il giorno successivo.

---

## Cosa resta aperto

- Il **punto 3** della lista del 28/11 (protocollo di misura WER/CER per modello
  con CSV) non è mai stato chiesto: la validazione è rimasta quella manuale della
  prova dal vivo.
- I numeri di pagina nell'indice del PDF.
- L'allineamento sul copione (canale A del documento di analisi): la decisione di
  progetto che, se presa, cambierebbe il resto più di qualsiasi feature.
