# Bundle Linux/Windows

Costruisce un pacchetto **onedir** autoconsistente (Python, dipendenze, lessici,
modelli whisper `tiny` + `small`, modello spaCy) **senza torch e senza PyAV**: entrambi
sono sostituiti da stub in `scripts/torch_stub` e `scripts/av_stub`.

## Decisione: portable, non installer (Windows)

La versione consigliata per Windows è un **portable zip**: niente admin/UAC,
niente SmartScreen sull'installer, si aggiorna sostituendo la cartella, gira da
chiavetta USB. L'installer Inno Setup resta come extra opzionale.

Il bundle portable contiene, accanto a `vocew.exe`:

- `Avvia voce.bat` — doppio clic, avvia la GUI senza finestra console;
- `portable` — marcatore che sposta instradamento e log in `dati/` **accanto
  all'exe** (non in `%LOCALAPPDATA%`): la cartella è autosufficiente e
  trasferibile;
- `LEGGIMI.txt` — istruzioni.

## Linux

```bash
./scripts/bundle/build.sh --zip      # -> dist/voce-linux-x86_64.tar.xz
./dist/voce/voce --demo              # GUI senza microfono
```

Lo script:

1. crea `.bundle-venv` (separato da `.venv`, così PyInstaller non vede il torch
   dell'ambiente di sviluppo);
2. installa `RealtimeSTT` e `silero-vad` con `--no-deps` e compila **PyAudio
   dall'sdist** contro il PortAudio disponibile (un wheel in cache costruito
   altrove può non dichiarare `NEEDED libportaudio.so.2` e rompere l'audio);
3. scarica i lessici (`scripts/fetch_resources.py`) e i modelli whisper
   (`scripts/bundle/fetch_models.py` → `models/tiny`, `models/small`);
4. esegue PyInstaller con `PYTHONPATH=scripts/torch_stub`, così l'hook di torch
   vede lo stub e non raccoglie 764 MB di framework.

Su Debian/Ubuntu senza root, gli header PortAudio vengono estratti da
`scripts/portaudio.sh` in `.portaudio/`.

## Windows (portable)

```powershell
python scripts\bundle\build.py --zip    # -> dist\voce-windows-x86_64.zip
```

Il build deve girare **su Windows**: non si cross-compila. Poi: scompatta lo zip
e fai doppio clic su `Avvia voce.bat`. I dati restano in `dati\` nella cartella.

Su Windows non si compila nulla: `PyAudio`, `ctranslate2`, `onnxruntime`,
`python-rtmidi` e `soundfile` arrivano come wheel con le DLL dentro
(`ctranslate2.dll`, `onnxruntime/capi/*.dll`, `libsndfile_x64.dll`); PyAudio e
rtmidi sono statici (`_portaudio.pyd`, `_rtmidi.pyd`).

Il build produce **due** eseguibili:

- `voce.exe` — con console (stato, tasti, log a video);
- `vocew.exe` — **senza** finestra console: è quello che avvia `Avvia voce.bat`,
  stesso programma, GUI nel browser. I suoi stdout/stderr finiscono in
  `voce.log` (in `dati\` se portable, altrimenti in `%LOCALAPPDATA%\voce-immersiva`),
  così un avvio fallito è diagnosticabile.

## Installer (opzionale)

```powershell
ISCC.exe scripts\bundle\voce.iss        # -> dist\voce-immersiva-setup.exe
```

L'installer è **per-utente** (`PrivilegesRequired=lowest`, niente UAC) e crea
collegamenti su `vocew.exe`. Esclude i file del portable (`portable`, launcher,
LEGGIMI): un'installazione usa `%LOCALAPPDATA%` per i dati, non la cartella di
installazione.

- SmartScreen su un installer non firmato mostra un avviso; per una distribuzione
  pulita serve un certificato di firma del codice.
- Diversi antivirus segnalano i bundle PyInstaller come falsi positivi: è un
  problema noto del bootloader, non un'infezione.
- `freeze_support()` è già chiamato in `app/cli.py`: senza, il multiprocessing
  "spawn" di RealtimeSTT rilancerebbe l'app all'infinito.

## Cosa finisce nel bundle

| voce | peso |
|---|---|
| `spacy` + `it_core_news_sm` | ~131 MB |
| `models/tiny` + `models/small` (whisper incluso; omissibile con `--no-model`) | 561 MB |
| `ctranslate2` + libs | ~85 MB |
| `scipy` + libs | ~73 MB |
| `onnxruntime` | ~35 MB |
| `blis` (spaCy) | 39 MB |
| `libpython` | 32 MB |
| `numpy` + libs | ~37 MB |
| `thinc`, `tokenizers`, `hf_xet`, altri | ~50 MB |
| `data/lexicons` | 5 MB |
| torch, PyAV, uvloop | **stub / esclusi** (≈890 MB risparmiati) |

Totale `dist/voce`: **~1,1 GB** (era ~626 MB col solo `tiny`; ~1,4 GB con torch;
~767 MB prima di togliere PyAV). Senza modelli (`--no-model`) scende di 561 MB,
con `--models tiny` di 486 MB.

## Comandi

```bash
./scripts/bundle/build.sh                 # bundle onedir (tiny + small)
./scripts/bundle/build.sh --zip           # + archivio e SHA256SUMS.txt
./scripts/bundle/build.sh --models tiny   # solo il modello veloce (-486 MB)
./scripts/bundle/build.sh --no-model      # senza whisper (primo avvio online)
./scripts/bundle/build.sh --refresh-data  # riscarica lessici e modelli
```

`--zip` crea in `dist/`: `voce-linux-x86_64.tar.xz` (o `.zip` su Windows) e
`SHA256SUMS.txt`. La versione dell'app è `voce --version`.

## Verifica rapida

```bash
HF_HUB_OFFLINE=1 ./dist/voce/voce --no-console --no-browser --port 8899 &
curl -s localhost:8899/health      # mode live, ready true, lessici caricati
curl -s localhost:8899/api/audio   # dispositivi di ingresso
```

`HF_HUB_OFFLINE=1` dimostra che i modelli whisper vengono letti da `models/tiny`
e `models/small` e non scaricati:

```bash
HF_HUB_OFFLINE=1 ./dist/voce/voce --list-models   # tiny, small "a bordo"
HF_HUB_OFFLINE=1 ./dist/voce/voce --model small --no-console --no-browser --port 8899 &
curl -s localhost:8899/health                     # il finale usa small, nessun download
```

Per verificare il portable su Windows: controlla che dopo il primo avvio esista
`dati\routing.json` accanto a `vocew.exe`, e che **non** sia stata creata
`%LOCALAPPDATA%\voce-immersiva`.

## Note

- I modelli whisper `tiny` e `small` sono inclusi; `--model medium`,
  `large-v3`, `large-v3-turbo` scaricano a runtime nella cache Hugging Face.
- `libportaudio.so.2` è nel bundle; `libasound.so.2` viene dal sistema (o dal
  bundle se PyInstaller lo raccoglie). Su host con PipeWire/PulseAudio il
  backend ALSA/Pulse funziona tramite la libreria inclusa.
- Licenze: ItEM e ANEW-It **non hanno licenza** (tutti i diritti riservati),
  SUBTLEX-IT è **CC BY-NC-SA** (solo non commerciale). Per uso privato il bundle
  li include senza problemi; non spedirli in un installer pubblico senza
  permesso scritto.
