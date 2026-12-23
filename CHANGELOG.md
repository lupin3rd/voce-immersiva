# Changelog

Tutte le modifiche rilevanti del progetto. Formato basato su
[Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e versioni
[SemVer](https://semver.org/lang/it/).

## [0.2.0] - 2026-12-24

Release di stabilità: corregge i bug trovati nell'analisi del codice,
irrobustisce audio/outbound/server e riorganizza il codice in moduli piccoli.

### Correzioni

- **Note della scena** (`app/outbound.py`, `app/chords.py`): `routing.json`
  salva anche la scena attiva; al riavvio le note modificate a mano non
  vengono più sovrascritte dalla scena vecchia.
- **Frase ripetuta** (`app/pipeline.py`): `_last_final` si azzera a ogni
  frase; dire due volte la stessa frase produce due finali.
- **Modello non valido** (`app/pipeline.py`, `app/api.py`): il modello si
  salva in `settings.json` solo dopo il caricamento (`model_ready`); se il
  caricamento fallisce si torna all'ultima coppia funzionante con
  `model_fallback`, invece di lasciare l'app non avviabile.
- **Lessici assenti** (`app/asr.py`, `app/lexicons.py`): senza lessici
  `unknown_ratio` ritorna `None` (prima 1.0 faceva scartare ogni frase al
  gate); warning esplicito se i TSV mancano.
- **API** (`app/api.py`, `app/triggers.py`): `PUT /api/triggers` senza
  `rules` risponde 400 (non cancella più le regole); `PUT /api/routing`
  aggiorna solo le sezioni presenti e ignora sezioni di tipo sbagliato
  (niente 500).
- **WebSocket** (`app/api.py`): controllo `Origin` sulla stessa origine;
  una pagina web qualsiasi non può più leggere il trascritto.
- **Cattura audio** (`app/audio_capture.py`): generazioni di cattura (un
  thread vecchio non sovrascrive lo stato nuovo), timeout di `start()` che
  ferma il thread, stream chiuso se la lettura fallisce.
- **Probe audio** (`app/audio_devices.py`): `probe_input_device_safe` legge
  la coda con timeout (niente falsi "terminato senza risultato").
- **Coda outbound** (`app/outbound.py`): con la coda piena si scarta un
  valore continuo, mai note o `release` (niente note appese nel synth).
- **Audio switch** (`app/api.py`): se il dispositivo nuovo non apre, si
  torna a quello precedente.
- **Monitor uscita** (`app/outbound.py`): nastro ed errori sotto lock;
  `close()` smaltisce la coda prima di chiudere socket/MIDI; `tail()` espone
  `oldest` così la GUI vede i buchi dopo una pausa lunga.
- **Persistenza** (`app/store.py`, `app/paths.py`): scritture atomiche per
  routing, scene, regole e impostazioni; `settings.update` serializzato.

### GUI

- Riga live svuotata e pannelli aggiornati anche su finale senza parole.
- Nastro dell'uscita senza duplicati dopo un riavvio del server.
- Alla riconnessione la GUI ricarica routing, audio, modello e regole.
- Parziali disegnati al massimo una volta per frame; aggiornamento del DOM
  solo per i valori cambiati.
- Righe degli accordi riusate (niente perdita di focus durante gli eventi).
- Le regole senza parole (bozze) non vengono inviate al server.
- Riga live esclusa dagli annunci degli screen reader (`aria-live="off"`).

### Novità

- **Protocollo eventi tipizzato** (`app/protocol.py`): `TypedDict` per tutti
  gli eventi pipeline → server → GUI, verificati dai test.
- **Stato del server** (`app/api.py`): `ServerState` e `Processor`
  separano stato, arricchimento eventi ed endpoint.
- `/health` espone il modello vivo (`model`, `realtime_model`); la console
  di regia mostra il modello effettivo dopo un cambio a caldo.
- **Modulo ES per la GUI**: `app/static/logic.js` raccoglie le funzioni pure;
  `app.js` è un modulo ES.
- **Test con Node**: `tests/js/logic.test.mjs` (`node --test tests/js` /
  `npm test`), eseguiti anche da pytest se `node` è disponibile.

### Refactor

- `app/outbound.py` diviso in `signals.py` (catalogo segnali, extract,
  remap), `transport.py` (OSC/MIDI), `chords.py` (accordi e scene),
  `store.py` (persistenza), lasciando il `Router` in `outbound.py`.
- `app/server.py` ridotto a composizione + lifespan; gli endpoint HTTP in
  `api.py`, il fan-out degli eventi in `events.py`.
- `consume_events` accorpa i parziali superati; broadcast parallelo con
  timeout breve.
- `Analyzer` con cache per `(word, lemma, pos)` protetta da lock;
  `restart_model` serializzato e chiusura esplicita del vecchio executor.
- `scripts/bundle/build.py`: test che presidia la copertura delle
  dipendenze di `pyproject.toml`.
- README: mappa dei moduli aggiornata e istruzioni per i test Node.

### Test

- Suite pytest: 268 test (da ~227), inclusi test di regressione per tutti i
  bug corretti, `test_console.py`, `test_store.py`, `test_protocol.py`.
- 10 test Node per la logica pura della GUI.

## [0.1.0] - 2026-12-01

Prototipo iniziale: microfono → trascrizione italiana in tempo reale →
profilo lessicale ed emotivo per parola, GUI nel browser, uscita OSC/MIDI,
due modalità (`analisi` e `reattivo`), bundle Linux/Windows portable.
