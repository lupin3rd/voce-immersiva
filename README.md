# voce immersiva

Prototipo: microfono → trascrizione italiana **in tempo reale** → profilo
lessicale ed emotivo di ogni parola, in una GUI minimale nel browser.

Nasce dal documento [`docs/analisi-voce-in-scena.md`](docs/analisi-voce-in-scena.md):
serve a rispondere con i numeri, non con le opinioni, a due domande.

1. **Quanto tardi arriva la parola?** (latency budget scenico: ~1 s per il testo)
2. **Che cosa si può dire di una parola mentre viene pronunciata?** (lessico,
   emozione, concretezza, frequenza, fonologia)

---

## Perché Python (e non Rust/Go/C++)

La domanda "quale linguaggio è più performante" qui è mal posta: **il costo non
è nel linguaggio, è nell'inferenza del modello**.

- `RealtimeSTT` è Python, ma il lavoro pesante lo fanno C++/C: CTranslate2
  (faster-whisper) per l'ASR, ONNX Runtime per il VAD, PyAudio/PortAudio per l'I/O.
  Python fa da orchestrazione: callback, code, WebSocket. Il suo overhead è
  dell'ordine dei **millisecondi**, contro i **centinaia di millisecondi** del
  modello. RISCRIVERE in Rust l'orchestrazione non sposta il numero che conta.
- Il collo di bottiglia reale è: (a) quanti token decodifica il modello, (b) la
  policy di ri-decodifica del buffer, (c) il VAD che decide quando chiudere la
  frase. Nessuna delle tre dipende dal linguaggio di alto livello.
- Per una **GUI che si aggiorna 5-20 volte al secondo** il browser è la scelta
  più economica e più veloce da iterare: WebSocket + DOM, zero framework,
  nessun toolkit nativo da compilare. Una GUI Qt sarebbe più lenta da
  sviluppare e non più reattiva.

Quindi: **Python per il motore, HTML/CSS/JS per il display, un solo processo.**
Se un giorno servisse una latenza garantita < 200 ms, la strada non è "riscrivere
in Rust" ma **cambiare motore** (Zipformer/sherpa-onnx streaming, o Parakeet su
GPU): a quel punto `app/pipeline.py` è l'unico file da rimpiazzare, perché è
l'unico che conosce RealtimeSTT.

---

## Numeri misurati (questa macchina, CPU)

i7-12700H, 20 thread, `faster-whisper tiny` + `int8`, microfono di sistema,
italiano, nessuna GPU (la RTX 3050 da 4 GB è rimasta spenta di proposito).

| Metrica | Valore | Come si legge |
|---|---|---|
| primo testo parziale dopo l'attacco della voce | **340–710 ms** | sotto il budget di ~1 s; dipende dal riscaldamento del modello di anteprima |
| testo finale dopo la fine della frase | **250–290 ms** (media 249) | l'utente non lo percepisce |
| RTF (calcolo / durata del parlato) | **0,05–0,08** | il 5-8% di un core: 12-20× più veloce del tempo reale |
| copertura lessicale su una frase di prova | **~60%** dei token (100% delle parole di contenuto) | vedi §Lessici |
| ritardo della **prima parola** di una frase di 8,7 s | **8,7 s** | è il numero che condanna l'ASR a blocchi, vedi §Ritardi |

Con `--model small` il finale scende a ~4-6% di WER (invece del ~15-25% di
`tiny`) al costo di ~3× il tempo di trascrizione: resta abbondantemente in
tempo reale. Il default `tiny` è una scelta di **velocità massima**, come
richiesto: serve a vedere il sistema girare, non a fare teatro.

> Avvertenza già scritta nel documento di analisi: con `tiny` un italiano
> corretto non è garantito. Su rumore di fondo il modello **allucina** (loop di
> frasi tipo "Odio, siccome…"). È un difetto noto di Whisper, non del
> prototipo. Con `--model small` il fenomeno si riduce molto.

---

## Come si usa

```bash
./scripts/setup.sh          # venv, torch CPU, RealtimeSTT, spaCy, lessici, whisper tiny+small
./start.sh --demo           # GUI con trascrizione simulata (nessun microfono)
./start.sh                  # microfono vero, tiny su CPU — accetta gli stessi flag di `voce`
./start.sh --mode reattivo  # niente analisi: una parola riconosciuta = un evento (minimo ritardo)
.venv/bin/voce --demo       # equivalente, senza lo script di avvio
.venv/bin/voce --model small                     # a bordo, offline
.venv/bin/voce --model small --realtime-model tiny  # qualita' sul finale, anteprima veloce
.venv/bin/voce --list-models                     # cosa e' a bordo, cosa si scarica
.venv/bin/voce --list-devices --mic 3
```

La GUI si apre su <http://127.0.0.1:8848>. `--no-browser` per non aprirla.

### Modelli disponibili

`--model` accetta un nome faster-whisper o una cartella con `model.bin`. Due
modelli sono **inclusi nel bundle** (nessuna rete al primo avvio), gli altri
sono nomi validi che faster-whisper scarica la prima volta e poi tiene in cache:

| nome | dove | ~peso | nota |
|---|---|---|---|
| `tiny` | bundle | 75 MB | default: massima velocità, italiano approssimativo |
| `small` | bundle | 486 MB | italiano accettabile, ~3× il tempo di `tiny` |
| `base` | download | 145 MB | poco più preciso di `tiny`, non vale il costo |
| `medium` | download | 1,5 GB | qualità alta, lento su CPU |
| `large-v3-turbo` / `turbo` | download | 1,6 GB | quasi `large`, ~4× più veloce: la scelta con GPU |
| `large-v3` / `large` | download | 3 GB | massima qualità, solo GPU |
| `*.en`, `distil-*` | download | — | addestrati sull'inglese: da evitare in italiano |

Il modello finale e quello di anteprima sono indipendenti: `small` sul finale e
`tiny` sull'anteprima è la combinazione che alza la qualità senza perdere
latenza (l'anteprima è quella che deve arrivare sotto il secondo).
`--list-models` dice quali sono già a bordo e quanto pesano davvero.

```bash
.venv/bin/voce --model small                # offline, il bundle lo contiene
.venv/bin/voce --model medium               # scarica al primo avvio (~1,5 GB)
.venv/bin/voce --model /percorso/modello    # cartella CTranslate2 tua
```

**Dalla GUI**: drawer «audio · instradamento» → *modello whisper*. Due tendine
(finale e anteprima) mostrano per ogni nome se è **a bordo** o **da scaricare**;
tutte le altre voci si possono provare da «altro nome o cartella». Il cambio
non richiede riavviare l'app: il server chiude il recognizer, carica i pesi e
riapre il microfono, e la GUI passa da «carico modelli…» a «in ascolto» (il
browser resta connesso). La scelta viene salvata in `settings.json`, quindi il
prossimo avvio riparte da quel modello anche senza `--model`.

### Console: avvio, stato, chiusura pulita

Con un terminale vero `voce` non si blocca: stampa il banner, aspetta che i
lessici e il modello siano pronti, poi mostra un blocco di stato e resta in
ascolto di un tasto.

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

| tasto | cosa fa |
|---|---|
| `q` | chiude: uvicorn ferma la lifespan → `Pipeline.stop()` (recorder + thread di trascrizione) e `Router.close()` (porta MIDI e socket OSC). Il tempo di chiusura viene stampato. |
| `b` | riapre la GUI nel browser |
| `s` | ripete il blocco di stato (utile se il modello stava ancora scaldando) |
| `?` | promemoria dei tasti |

`Ctrl+C`, `Ctrl+D` e `SIGTERM` fanno la stessa cosa di `q`: **nessun processo
lasciato a metà**. Durante il riscaldamento del modello la console scrive
`carico il modello… (Ns, una volta sola)` e non finge che sia tutto pronto.

Senza terminale (stdin in pipe, systemd, docker) la console non parte e si torna
a `uvicorn` bloccante con i segnali gestiti da lui: `--no-console` forza questo
comportamento anche da terminale.

| flag | default | note |
|---|---|---|
| `--model` | `tiny` | modello finale (faster-whisper): `tiny` e `small` sono a bordo, gli altri si scaricano al primo avvio |
| `--realtime-model` | `tiny` | modello dell'anteprima mentre parli |
| `--list-models` | — | elenca i modelli whisper (a bordo / da scaricare) ed esce |
| `--no-realtime` | — | disattiva l'anteprima: metà CPU, solo testo finale |
| `--device` | `cpu` | `cuda` + `--compute-type float16` se hai i runtime CUDA |
| `--vad-sensitivity` | `0.4` | alza se il VAD stacca le frasi, abbassa in stanze rumorose |
| `--silence` | `0.6` | silenzio (s) che chiude la frase |
| `--mic` | default | indice da `--list-devices` |
| `--gate` | `normal` | `normal` / `strict` / `loose` / `off` |
| `--logprob`, `--no-speech`, `--min-rms`, `--unknown-ratio` | preset | override puntuali del filtro |
| `--demo` | — | trascrizione finta, utile per lavorare sulla GUI |
| `--no-console` | — | niente prompt interattivo (systemd, docker, pipe) |
| `--no-outbound` | — | disattiva OSC/MIDI (solo GUI) |
| `--routing` | cartella dati utente | file di configurazione dell'instradamento |

La configurazione scrivibile (instradamento) va nella cartella dati utente
— `%LOCALAPPDATA%\voce-immersiva` su Windows, `~/.local/share/voce-immersiva`
su Linux — non accanto al pacchetto: in un bundle quella cartella è di sola
lettura. Override: `VOCE_ROUTING`, `VOCE_DATA`, `VOCE_LEXICONS`.
I lessici (sola lettura) restano in `data/lexicons` o in `VOCE_LEXICONS`.

Endpoint utili: `GET /health`, `POST /api/reset`, `WS /ws`,
`GET/PUT /api/routing`, `POST /api/routing/test`,
`GET/POST /api/audio` (dispositivi di ingresso).

### Scegliere l'ingresso audio dalla GUI

Non serve riavviare con `--mic`: il pannello **instradamento** (pulsante in
altro a destra) ha in cima la sezione **ingresso audio**.

- l'elenco si popola dal server e mostra **host API** e specifiche: su Windows
  lo stesso microfono compare più volte (MME, DirectSound, WASAPI) e questa è
  l'unica differenza visibile tra le voci;
- **aggiorna** rilegge i dispositivi: attacca la scheda USB, premi aggiorna,
  scegli — senza chiudere l'app;
- il cambio **riapre solo il microfono**, non il modello: l'executor whisper
  resta caldo (altrimenti ogni cambio costerebbe 5-10 s);
- **predefinito di sistema** torna al comportamento di `--mic` assente.

Da riga di comando l'elenco è lo stesso: `.venv/bin/voce --list-devices`.

> **Linux con PipeWire/PulseAudio**: scegli le voci **`default`** o **`pulse`**,
> non quelle `hw:`. Il mixer di sistema tiene già l'hardware e l'apertura diretta
> di una `hw:` si blocca; la GUI le marca come sconsigliate. Il cambio
dispositivo ora fa un **preflight con timeout**: se il device non si apre,
> risponde con un errore chiaro e **non** ripiega in silenzio sul predefinito.
> Diagnostica: `.venv/bin/python scripts/probe_audio.py --all --timeout 4`
> (mostra anche i livelli L/R: un canale muto significa mic sull'ingresso A o B).

Nel pannello audio ci sono un **meter del livello** (RMS/picco in dBFS) e un
**trim** da −24 a +24 dB applicato prima di VAD e ASR. Il trim è persistente
(`settings.json` nella cartella utente). La cattura apre il dispositivo in
**stereo** e fa il downmix: molte schede USB hanno il percorso mono a 16 kHz
che si apre ma restituisce solo zeri. Il dispositivo è identificato da
**host API + nome**, non dall'indice (che cambia tra un'enumerazione e l'altra).

Per capire perché una frase è stata scartata, senza microfono:

```bash
.venv/bin/python scripts/inspect_audio.py prova.wav          # preset normal
.venv/bin/python scripts/inspect_audio.py prova.wav --gate loose
```


---

## Cosa mostra la GUI

![La GUI di voce immersiva, in modalità demo](docs/img/gui.png)

- **Trascrizione live**: la frase in corso a caratteri grandi, le frasi chiuse
  sopra, in ordine.
- **Ogni parola è colorata** secondo l'emozione dominante (ItEM, 8 emozioni di
  Plutchik), con intensità proporzionale alla *salienza*. Le parole funzionali
  (articoli, preposizioni, ausiliari) restano grigie di proposito. Le parole
  rare hanno peso tipografico maggiore (frequenza SUBTLEX-IT).
- **Pannello "parola"**: lemma, parte del discorso, sillabe, le 8 emozioni con
  barre, e le norme psicologiche disponibili (valenza, arousal, dominanza,
  concretezza, immaginabilità, familiarità), frequenza zipf, durezza/morbidezza
  fonetica. Clicca una parola per bloccarla (`Esc` per tornare a "segue l'ultima").
- **Pannello "frase"**: emozione dominante aggregata, valenza/arousal/concretezza
  medie, quante parole il lessico conosce.
- **Barra in alto**: stato (in ascolto / parla / trascrivo), latenza del primo
  parziale, latenza media del finale, RTF, numero di frasi, e uno sparkline delle
  ultime latenze (verde < 700 ms, ambra < 1,2 s, rosso oltre).

### Filtro anti-allucinazione

Con `tiny` il modello inventa frasi su rumore, respiri, applausi. Il filtro
lavora su cinque segnali che arrivano da faster-whisper e dall'audio, e ogni
scarto viene **mostrato** (testo scartato + motivo + numeri) invece che nascosto:

| segnale | cosa misura | soglia `normal` |
|---|---|---|
| `rms` | energia del buffer | > 0,004 (~-48 dBFS) |
| `p_ns` | P(non parlato) del segmento | < 0,60 |
| `lp` | log-prob medio del decoder | > -0,85 |
| `cr` | compressione del testo (loop) | < 2,40 |
| `voc` | quota di parole fuori dal vocabolario d'uso (SUBTLEX) | < 0,20, applicata solo se `lp < -0,55` |

Preset: `--gate normal` (default), `--gate strict`, `--gate loose`, `--gate off`.
Le singole soglie si sovrascrivono: `--logprob -1.1`, `--min-rms 0.003`, ecc.

> **Stanza rumorosa**: se lo stato resta su "parla" anche in silenzio, il rumore
> di fondo tiene aperto il VAD. Abbassa la sensibilità (`--vad-sensitivity 0.3`)
> e accorcia il silenzio di chiusura (`--silence 0.4`).
>
> **Se domani spariscono frasi vere**, il motivo è quasi sempre `lp`: la GUI
> mostra il numero accanto a ogni frase accettata e accanto a ogni scarto. Se le
> frasi buone stanno intorno a -0,95, rilancia con `--gate loose` o
> `--logprob -1.1`. Il filtro è pensato per essere **visto e corretto**, non
> creduto sulla parola.

Misura di riferimento fatta con voce sintetica (espeak-ng, italiano, 6 frasi ×
2 velocità): `lp` va da **-0,66 a -1,03** anche quando la trascrizione è quasi
giusta. La voce sintetica è il caso peggiore (Whisper è addestrato su voce
umana), ma dice una cosa importante: **la soglia -0,85 va verificata sul campo**,
e `loose` (-1,15) esiste per questo.

### Ritardi per parola

Ogni parola riceve il timestamp di inizio/fine (`final_transcription_word_timestamps`
→ executor proprio → `metadata["words"]`) e il **ritardo di comparsa**:

```
ritardo(parola) = latenza_finale + (fine_utterance - inizio_parola)
```

Cioè: il testo finale arriva tutto insieme alla chiusura della frase, quindi la
**prima** parola di una frase lunga paga l'intera attesa. Misurato dal vivo su
rumore di stanza: prima parola **8.722 ms**, ultima **402 ms**. È la
dimostrazione numerica del §3.1 del documento (Whisper non è streaming) e la
ragione per cui, in scena, serve l'allineamento sul copione.

La GUI disegna questi ritardi su una striscia con le soglie percettive a
1 s / 2 s / 3 s; il pannello "parola" mostra ritardo e confidenza (`p`) della
parola selezionata.

### Come leggere i numeri emotivi

ItEM non è un classificatore: è una **similarità coseno** tra la parola e il
prototipo di ciascuna emozione. Per questo il valore assoluto conta meno del
*distacco* tra la prima e la seconda emozione:

- `salienza` alta + `distacco` alto → la parola è davvero emotiva
  (*paura* → paura 0,74; *gioia* → gioia 0,83)
- `salienza` ~0,3 e `distacco` ~0,02 → rumore: la GUI la lascia quasi neutra
  (*silenzio*, *freddo*, *tavolo*)

Mostrare i due numeri insieme è la scelta onesta: dice quando **non** fidarsi.

---

## Architettura

```
microfono ──► RealtimeSTT (thread)
                 ├── VAD Silero ONNX        "sta parlando / ha smesso"
                 ├── anteprima (tiny)       on_realtime_transcription_update
                 └── finale (tiny/small)    text()
                        │
                        │  emit(dict)  ← unico punto di uscita, thread-safe
                        ▼
                 coda asyncio ──► Analyzer (spaCy lemma+POS, ~3 ms/frase)
                        │              └── Lexicon: ItEM + ANEW-It + SUBTLEX
                        ├── WebSocket /ws  ──►  index.html (nessun framework)
                        └── Router ──► OSC (UDP) / MIDI CC (thread dedicato)
```

| file | ruolo |
|---|---|
| `app/pipeline.py` | unico file che conosce RealtimeSTT; metriche di latenza; fallback modello; modalità demo |
| `app/asr.py` | executor faster-whisper proprio: metriche di qualità + timing per parola + filtro |
| `app/audio_capture.py` | cattura nel processo principale: livello, trim, cambio dispositivo a caldo |
| `app/audio_devices.py` | elenco ingressi, chiavi stabili, probe con timeout in un processo figlio |
| `app/lexicons.py` | caricamento lessici, lemmatizzazione, fallback morfologico, aggregati |
| `app/text.py` | sillabe e tessitura consonantica (calcolate, nessun download) |
| `app/signals.py` | catalogo dei segnali instradabili, estrazione dal payload, rimappatura |
| `app/transport.py` | codifica OSC e uscita MIDI (`mido` opzionale) |
| `app/chords.py` | accordi per emozione e scene: default, sanificazione, emozione dominante |
| `app/outbound.py` | Router: binding, accordi, scene, persistenza, monitor dell'uscita, coda |
| `app/protocol.py` | contratto tipizzato degli eventi pipeline → server → GUI (`TypedDict`) |
| `app/events.py` | Hub dei client WebSocket, coda eventi asyncio, coalescing dei parziali |
| `app/api.py` | `ServerState`, endpoint HTTP/WebSocket, arricchimento eventi (`Processor`) |
| `app/server.py` | composizione FastAPI e lifespan: carica lessici, avvia pipeline o demo, chiude |
| `app/store.py` | lettura tollerante e scrittura atomica dei JSON di configurazione |
| `app/triggers.py` | regole parola → evento della modalità reattiva (+ persistenza) |
| `app/console.py` | console di regia: avvio in thread, blocco di stato, chiusura con un tasto |
| `app/static/` | GUI: `index.html`, `style.css`, `app.js` (modulo ES) + `logic.js` (funzioni pure) |
| `scripts/fetch_resources.py` | scarica e normalizza i lessici in TSV compatti |
| `scripts/test_outbound.py` | autotest di rimappatura, codifica OSC e routing (nessun hardware) |
| `scripts/make_pdf.py` | converte la guida in PDF A4 con copertina, indice, numeri di pagina e segnalibri |

Per rigenerare il PDF dopo aver modificato la guida:

```bash
.venv/bin/python scripts/make_pdf.py docs/guida-applicazione.md
```

Nessuna dipendenza nuova: usa il `chromium` di sistema (motore di stampa) via
DevTools. Ripiego automatico su `chromium --print-to-pdf` se `websockets` non
c'è: stesso PDF, senza numeri di pagina e segnalibri.

Il lemmatizzatore di spaCy per l'italiano è un *lookup* e sbaglia molti verbi
("correvano" → "esscorreve"). Per questo c'è un secondo strato di ricostruzione
morfologica per suffisso (`app/lexicons.py`, `INFINITIVE_RULES`): se il lemma di
spaCy non è nel lessico, si prova la forma ricostruita. Se manca del tutto il
modello spaCy, il programma funziona lo stesso (tokenizzatore banale, niente POS).

---

## Lessici

Tutti offline, deterministici, caricati in ~0,4 s, nessuna GPU.

| Risorsa | Cosa dà | Copertura | Licenza (verificata alla fonte) |
|---|---|---|---|
| [ItEM](https://github.com/Unipisa/ItEM) (Passaro & Lenci) | 8 emozioni di Plutchik per lemma | 29.999 lemmi | **nessuna licenza esplicita**: il repo non ha `LICENSE` e il README non ne parla → tutti i diritti riservati |
| [ANEW-It](https://osf.io/eu7a3/) (Montefinese et al. 2014) | valenza, arousal, dominanza, concretezza, immaginabilità, familiarità | 1.121 parole | **nessuna licenza sul progetto OSF**; l'articolo Springer ha solo la licenza TDM. Uso di ricerca, ridistribuzione da autorizzare |
| [SUBTLEX-IT](https://osf.io/zg7sc) (Gimenes & New) | frequenza d'uso (zipf) per forma e per lemma | 505.101 forme | **CC BY-NC-SA** (`license.txt` nel progetto OSF) → **non commerciale**, con attribuzione e share-alike |

> **Attenzione per la distribuzione.** Nessuno dei tre lessici può essere
> ridistribuito senza autorizzazione in un prodotto commerciale. SUBTLEX-IT
> consente la ridistribuzione solo **non commerciale**. Per un installer
> pubblico: non includere i lessici nel bundle, oppure ottieni un permesso
> scritto dagli autori. L'app funziona anche senza lessici (il profilo
> lessicale resta vuoto) e `scripts/fetch_resources.py` li scarica alla fonte
> su richiesta dell'utente. Vedi `scripts/bundle/README.md`.

I file grezzi stanno in `data/raw/`, quelli normalizzati in `data/lexicons/`
(entrambi fuori da git). Per aggiornarli: `python scripts/fetch_resources.py --force`.

**Perché mancano valenza/arousal su molte parole**: ANEW-It copre ~1.100 parole
scelte per esperimenti psicologici, non l'italiano intero. La GUI mostra `—`
invece di inventare un valore. Per estendere: aggiungere righe a
`data/lexicons/anew_it.tsv` (lemma, pos, valenza, arousal, dominanza,
concretezza, immaginabilità, familiarità, colfis) o sostituire il file con un
lessico più ampio — il loader non cambia.

---

## Instradamento OSC / MIDI

Ogni numero che il prototipo calcola può uscire verso un altro software
(Ableton, QLab, TouchDesigner, SuperCollider, Max…) senza toccare il codice:
si apre **instradamento** in alto a destra e si clicca. Nello stesso pannello
si scelgono il **modello whisper** e gli **accordi MIDI per emozione** (§Accordi).

![Il pannello instradamento, in modalità demo](docs/img/instradamento.png)

### Come si usa

1. `instradamento` → si apre il pannello con la lista dei **42 segnali** in tre
gruppi: `frase`, `parola`, `motore`.
2. Ogni riga ha il valore **live** a destra e due pastiglie: **OSC** e **MIDI**.
   Un click accende quel canale, due click accendono **entrambi**.
3. Acceso un canale, la riga mostra i suoi parametri.
4. `↗` manda una prova subito: è il modo per capire se il ricevente è in ascolto
   prima di andare in scena.

La configurazione si salva da sola nella cartella dati utente
(`routing.json`) e vale al riavvio.
Verifica senza microfono né hardware:

```bash
.venv/bin/python scripts/test_outbound.py     # rimappatura + OSC + routing + accordi
```

### Cosa esce

| | MIDI | OSC |
|---|---|---|
| messaggio | **Control Change** | messaggio con un `float32` |
| destinazione | porta scelta in alto + **canale 1–16** e **CC 0–127** per riga | **indirizzo** per riga (default `/voce/<gruppo>/<nome>`) e **porta** (0 = quella globale) |
| valore | rimappato sul range **1–127** | rimappato sul range **0–1** |
| range di origine | il range della fonte, es. valenza 1–9, emozione 0–1, ritardo 0–9000 ms |

Il range di origine e quello di destinazione sono entrambi modificabili per
riga: se un parametro vuole 0–127 invece di 1–127, o se vuoi invertirlo (9→1),
si cambiano i due numeri. Il valore è **tagliato** agli estremi, mai wrappato.
Un segnale che vale `null` (es. valenza di una parola fuori da ANEW-It) **non
viene spedito**: nessun valore inventato.

### Cosa è uscito davvero (monitor)

Accendere un canale dice che *dovrebbe* partire; il nastro **uscita · cosa
stiamo mandando**, in cima al drawer, dice che cosa è partito. Ogni riga è un
messaggio che il thread di uscita ha spedito: ora con i millisecondi,
indirizzo OSC e valore inviato, oppure canale/CC/valore MIDI, note on/off degli
accordi, ed errori (porta chiusa, host irraggiungibile — una volta sola, non a
ogni messaggio). In testa ci sono i totali, i messaggi al secondo e i due
pulsanti **pausa** (ferma il nastro, non la coda) e **pulisci**.

Il nastro è la prova che serve in scena: se un cavo MIDI è staccato o
l'indirizzo OSC non arriva, lo si vede qui prima di incolpare il ricevente.
Si legge da `GET /api/routing/log?since=N` (la GUI chiede solo le righe nuove),
con gli stessi `totals` e `backends` dello snapshot.

### Accordi per emozione (MIDI)

Un CC segue un numero, un accordo è un **evento**: quando la sensazione
prevalente cambia, partono N note sullo stesso canale, premute insieme e
spente dopo la durata scelta. È il pannello «accordo MIDI per emozione» nel
drawer, sotto i valori continui.

```json
"notes": {
  "enabled": true,
  "source": "sentence",        // "sentence" (frase chiusa) | "word" (parola in corso)
  "channel": 1,
  "velocity": 100,
  "velocity_mode": "fixed",    // "fixed" | "score" (segue l'intensità dell'emozione)
  "duration_ms": 700,
  "min_interval_ms": 400,
  "threshold": 0.0,            // manda solo se la dominante supera questa soglia (0..1)
  "retrigger": false,          // false = un accordo solo al *cambio* di emozione
  "overlap": "replace",        // "replace" | "add" | "latch" (vedi sotto)
  "transpose": 0,              // semitoni, -12..12 (adatta gli 8 accordi alla tonalità)
  "strum_ms": 0,               // 0 = note insieme; >0 = sfasate di N ms
  "programs": { "rabbia": { "on": true, "notes": [48, 54, 55, 61] }, ... }
}
```

Che cosa fa un accordo nuovo all'accordo che sta ancora suonando:

| `overlap` | comportamento | quando serve |
|---|---|---|
| `replace` *(default)* | spegne subito le note precedenti, poi suona | un accordo alla volta: il più leggibile |
| `add` | lascia morire il precedente alla sua durata | cluster che si addensano, pad che si sommano |
| `latch` | tiene premuto finché non arriva un altro accordo | accordi lunghi: `duration_ms` viene ignorato |

Con `latch` le note non si spengono da sole: c'è **lascia le note** nel pannello
(e `POST /api/routing/notes/release`) e comunque la chiusura dell'app manda i
`note_off` mancanti. `transpose` sposta tutte le note senza riscrivere le otto
liste; `strum_ms` sfalsa i `note_on` (accordo "strimpellato" invece che
perfettamente simultaneo).

Accordi di partenza (modificabili nota per nota nella GUI, fino a 8 note):

| emozione | note | perché |
|---|---|---|
| gioia | 60 64 67 72 | maggiore con l'ottava |
| tristezza | 57 60 64 67 | minore con la settima |
| rabbia | 48 54 55 61 | cluster basso con tritono e semitono |
| paura | 49 52 55 58 | settima diminuita |
| fiducia | 48 55 60 64 | quinta aperta, stabile |
| disgusto | 47 48 53 54 | seconda minore, acido |
| sorpresa | 72 78 84 85 | salto d'ottava e tritono in alto |
| attese | 43 50 55 60 | sospensione che non risolve |

### Scene: cambiare configurazione al volo

In live non si configura, si **cambia scena**. Una scena è una configurazione
accordi completa (canale, note per emozione, velocity, durata, comportamento,
trasposizione, arpeggio). Nel pannello, in cima agli accordi:

- **tendina** con le scene (numerate) + `carica` / `salva` / `elimina`;
- **tasti `1`–`9`** per richiamarle mentre si è sulla trascrizione, senza mouse
  (il tasto non scatta se stai scrivendo in un campo);
- il nome della scena attiva è accanto a «scena»; se modifichi qualcosa a mano
  diventa `modificata` (non sei più dentro la scena).

Cambiare scena **non** ricarica modello né microfono: sostituisce la `notes`,
manda i `note_off` di quello che stava suonando (mai un accordo appeso) e
azzera la memoria del trigger, così la stessa emozione può risuonare subito.
Le scene stanno in `scenes.json` nella cartella dati e valgono al riavvio.

Le due scene di partenza vengono da `mappatura_emozioni_midi.docx`:

| scena | canale | per ogni emozione |
|---|---|---|
| `accordi` | 3 | 4 note insieme (es. rabbia `37 44 50 53`, fiducia `58 62 65 72`) |
| `singole` | 4 | una nota fissa per emozione (es. rabbia `39`, sorpresa `89`) |

I nomi sono **corti per scelta**: massimo **8 caratteri**, perché in live si
leggono di sfuggita e si richiamano con un tasto. Si salvano addosso: `carica`
la scena, la modifichi, `salva` con lo stesso nome.
API: `GET /api/scenes`, `POST /api/scenes` (nome + eventuali note),
`POST /api/scenes/apply`, `POST /api/scenes/delete`.

Regole che evitano il synth che «mitraglia»:

1. **solo al cambio** di emozione dominante (`retrigger: false`); con `true`
   risuona a ogni frase;
2. **intervallo minimo** (default 400 ms) e **soglia** sull'intensità;
3. l'emozione dominante della frase è quella calcolata su tutte le parole di
   contenuto (`aggregate.emotion`), non la più recente;
4. le note vengono **spente** dopo `duration_ms`; alla chiusura dell'app i
   `note_off` pendenti partono comunque, così non resta un accordo appeso;
5. una lista di note vuota spegne quell'emozione; `on: false` la silenzia
   senza perdere le note salvate;
6. note che dopo la trasposizione uscirebbero da 0–127 vengono scartate: meglio
   un accordo più povero che una nota sbagliata.

`↗` su una riga suona quell'accordo subito (serve a provare il synth). La GUI
mostra l'ultimo accordo partito: emozione, note, velocity.

### Frequenza e parziali

I parziali arrivano molte volte al secondo. Ogni riga ha un `rate Hz` (default
20) e il **finale di frase passa sempre**. La casella «manda anche i parziali»
si può spegnere per lavorare solo sui valori definitivi: è la scelta giusta per
comandare una luce che non deve tremare.

### MIDI: cosa serve

```bash
uv pip install --python .venv/bin/python -e ".[io]"   # mido + python-rtmidi
```

Senza `mido`/`python-rtmidi` il programma parte lo stesso: OSC funziona, il
selettore della porta MIDI dice «mido non installato» e nessun invio viene
contato. Su Linux la porta può essere un dispositivo reale o una porta virtuale
(`snd-virmidi`, `aconnect`).

### Cosa non fa (ancora)

- MIDI: niente pitch-bend, NRPN o sysex (CC e accordi sì).
- OSC: solo un `float32` per messaggio, niente bundle, niente feedback in
  ingresso.
- Nessuna curva: la rimappatura è lineare.
- I valori «parola» seguono l'ultima parola di contenuto della frase in corso,
  non la parola cliccata nella trascrizione.
- Gli accordi non hanno memoria tra le frasi: due frasi con la stessa emozione
  fanno un solo accordo, a meno di `retrigger`.

---

## Due modalità: `analisi` e `reattivo`

Il percorso descritto fin qui è `analisi`: il parziale viene analizzato (spaCy +
lessici), la frase si chiude col silenzio, poi si calcolano i segnali. È preciso
ma **paga l'attesa della fine frase**: su questa macchina il finale arriva
**1,2–3,3 s** dopo l'ultima parola (con `small`), mentre il primo parziale è a
**340–700 ms**.

In scena a volte non serve sapere *quanto* è arrabbiato: serve sapere *che ha
detto «rabbia»*. La modalità `reattivo` fa solo quello:

| | `analisi` | `reattivo` |
|---|---|---|
| cosa decide l'uscita | lessici, segnali, frase chiusa | tabella di parole sul parziale |
| quando parte l'evento | al finale (1–3 s) | **appena la parola compare** (≈ parziale + 1 ms) |
| costo per parziale | spaCy + lessici (30–60 ms) | confronto di stringhe (µs) |
| segnali nei 42 canali | sì | no (il pannello sparisce) |
| accordi «per emozione» della frase | sì | no |
| trascrizione a schermo | con colori e numeri | testo semplice |

Si sceglie dai due pulsanti in cima al drawer (**analisi** / **reattivo**),
oppure all'avvio:

```bash
./start.sh --mode reattivo      # oppure: .venv/bin/voce --mode reattivo
```

La scelta vive in `settings.json` e vale al riavvio; il cambio dalla GUI è a
caldo (nessun modello ricaricato, nessun microfono riaperto).

### Regole parola → evento

Il pannello «modalità · parola → evento» contiene la tabella: ogni riga è una
riga compressa `parole → azione`, si apre per modificarla. Di partenza ci sono
le **otto emozioni** del documento, con le varianti che il riconoscimento in
tempo reale confonde più spesso:

```json
{
  "words": ["rabbia", "arrabbiato", "arrabbiata", "incazzato"],
  "action": { "kind": "notes", "notes": [37, 44, 50, 53], "channel": 3,
              "velocity": 100, "duration_ms": 900 },
  "cooldown_ms": 600,
  "retrigger": false
}
```

- `words`: parole **o frasi** intere, confrontate su testo normalizzato
  (minuscolo, senza accenti né punteggiatura).
- `action.kind`: `notes` (accordo/nota) oppure `cc` (canale + CC + valore).
- `retrigger`: di norma una regola parte **una volta per frase**; attivandolo
  riparte se la parola ricompare in una posizione nuova, non prima di
  `cooldown_ms`.
- `↗` su una riga manda l'azione subito, senza dire niente: si prova il synth.
- Il nastro «uscita» mostra le righe `TRG` accanto a `OSC`/`CC`/`NOTE`: quello
  che parte davvero, con il ritardo (`+N ms`) misurato dall'attacco della voce.

Le regole stanno in `triggers.json` nella cartella dati utente (accanto a
`routing.json`); `VOCE_TRIGGERS` punta altrove, utile per provare due
configurazioni senza toccare quella dello spettacolo. In `analisi` le regole
restano attive (sono gratuite): si possono usare insieme ai segnali.

---

## Limiti noti (da leggere prima di usarlo in scena)

1. **Il parziale non è un segnale affidabile.** Whisper non è streaming: il
   testo si riscrive mentre parli (Local Agreement). Va bene per un sottotitolo,
   non per comandare un'immagine che deve restare a schermo 2 s.
2. **Il finale arriva a fine frase** (VAD), non alla parola. Per la parola
   *sincronizzata* serve un allineamento forzato sul copione — il §4 del
   documento di analisi. Qui non c'è: questo prototipo misura il canale libero.
3. **Allucinazioni su silenzio/rumore.** Con `tiny` sono frequenti. Mitigazioni
   presenti: VAD Silero, dedupe dei parziali, filtro a cinque segnali (§Filtro).
   Mancano: plausibilità rispetto al copione (l'unico filtro davvero robusto).
4. **Copertura lessicale parziale.** Le parole di contenuto sono coperte bene;
   articoli, preposizioni, congiunzioni no — ed è voluto.
5. **I timestamp a livello di parola ci sono, ma arrivano tutti insieme**:
   servono a misurare il ritardo, non a ridurlo. Per ridurlo serve un motore
   streaming (sherpa-onnx) o l'allineamento forzato sul copione.
6. **La GUI non è una console di regia.** L'instradamento OSC/MIDI ora si
   configura a caldo (§Instradamento), ma soglie del filtro, pesi e ritardi
   restano nel codice.

---

## Prossimi passi (in ordine di rapporto valore/costo)

1. **Tarare il filtro sulla tua voce** (domani): una lettura, poi guardare `lp`
   delle frasi accettate e degli scarti; scegliere preset o soglie.
2. **`--model small` contro `tiny`**: ora è a bordo, quindi il confronto costa
   solo tempo (~3×), non un download. Latenza finale ancora sotto il secondo.
3. **Protocollo di misura**: N frasi lette, WER/CER e distribuzione dei ritardi
   per modello, salvati in CSV. Senza questo, ogni scelta resta un'impressione.
4. **Allineamento sul copione** (canale A/B del documento): wav2vec2/CTC
   italiano, posizione nel testo ±150-300 ms. È il punto di non ritorno.
5. **Registrazione dei log** (cosa ha sentito / cosa ha mostrato) per la
   rifinitura in prova e per lo "strato 4" (lo scarto).

---

## Distribuzione (Linux e Windows portable)

Esiste un pacchetto **onedir** autoconsistente che non richiede Python né torch
all'utente finale. La forma consigliata è **portable**: niente admin, niente
UAC, si copia su una chiavetta e si aggiorna sostituendo la cartella.

```bash
# Linux
./scripts/bundle/build.sh --zip   # -> dist/voce-linux-x86_64.tar.xz (~250 MB)
```

```powershell
# Windows (il build deve girare su Windows)
python scripts\bundle\build.py --zip   # -> dist\voce-windows-x86_64.zip
# poi: scompatta, doppio clic su "Avvia voce.bat"
```

Dentro ci sono Python, dipendenze native, lessici, modello spaCy e modelli
whisper `tiny` + `small`: il primo avvio è offline, compreso `--model small`.
Peso non compresso **~1,1 GB** (senza torch e PyAV, sostituiti da stub: ~890 MB
risparmiati). Con `--no-model` i modelli non vengono inclusi e il bundle scende
di ~561 MB (whisper scaricato al primo avvio); `--models tiny` tiene a bordo
solo il modello veloce.

Su Windows il pacchetto portable porta i dati in `dati\` accanto all'exe
(instradamento e log), non in `%LOCALAPPDATA%`: la cartella è trasferibile.
L'installer Inno Setup resta disponibile come extra opzionale.

Dettagli, trappole (PyAudio/PortAudio, `freeze_support`, doppio eseguibile
`voce`/`vocew`) e verifica offline:
[`scripts/bundle/README.md`](scripts/bundle/README.md).

---

## Sviluppo: test e lint

La logica pura (giudizio del filtro, lessici, fonologia, OSC, ciclo di vita del
recorder) è coperta da test che **non richiedono microfono né modello**:

```bash
.venv/bin/python -m pytest      # ~264 test, ~35 s (il grosso e' l'avvio dell'app nei test HTTP)
.venv/bin/python -m ruff check app tests scripts
node --test tests/js            # 10 test della logica pura della GUI (in alternativa: npm test)
```

I test della GUI stanno in `tests/js/logic.test.mjs` e girano con Node senza
dipendenze da installare: `tests/test_js_logic.py` li lancia dentro pytest (se
`node` non c'è, quel test si salta).

Per questo `app/asr.py` importa `RealtimeSTT` solo dentro `transcribe()` (i tipi
restano sotto `TYPE_CHECKING`): i test non tirano dentro `torch`. La CI
(`.github/workflows/ci.yml`) gira su **Ubuntu e Windows** con sole dipendenze
leggere (`numpy`, `pytest`, `fastapi`, `httpx`); i test HTTP si auto-saltano se
`fastapi` non c'è.

---

## Riferimenti

- Guida divulgativa (idee, componenti, uso teatrale) — [`docs/guida-applicazione.md`](docs/guida-applicazione.md)
  · versione PDF da condividere: [`docs/guida-applicazione.pdf`](docs/guida-applicazione.pdf)
- RealtimeSTT — <https://github.com/KoljaB/RealtimeSTT>
- faster-whisper (CTranslate2) — <https://github.com/SYSTRAN/faster-whisper>
- Analisi tecnica e drammaturgica del progetto — [`docs/analisi-voce-in-scena.md`](docs/analisi-voce-in-scena.md)

---

## Licenza

Il codice è distribuito con **GNU General Public License v3.0** (vedi
[`LICENSE`](LICENSE)): si può usare, studiare, modificare e ridistribuire, ma le
opere derivate restano GPL.

La licenza copre **il codice**, non le risorse che si scaricano con
`scripts/fetch_resources.py`: lessici e modelli hanno licenze proprie (SUBTLEX-IT
è **CC BY-NC-SA**, quindi non commerciale; ItEM e ANEW-It non dichiarano una
licenza) — la tabella nella sezione «Lessici e modelli» lo dice riga per riga.
