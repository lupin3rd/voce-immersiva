# Bundle Linux/Windows

Costruisce un'eseguibile **onedir** autoconsistente (Python, dipendenze, lessici,
modello whisper `tiny`, modello spaCy) **senza torch**.

## Linux

```bash
./scripts/bundle/build.sh          # -> dist/voce/voce
./dist/voce/voce --demo            # GUI senza microfono
tar -cJf voce-linux-x86_64.tar.xz -C dist voce
```

Lo script:

1. crea `.bundle-venv` (separato da `.venv`, così PyInstaller non vede il torch
   dell'ambiente di sviluppo);
2. installa `RealtimeSTT` e `silero-vad` con `--no-deps` e compila **PyAudio
   dall'sdist** contro il PortAudio disponibile (un wheel in cache costruito
   altrove può non dichiarare `NEEDED libportaudio.so.2` e rompere l'audio);
3. scarica i lessici (`scripts/fetch_resources.py`) e il modello whisper
   (`scripts/bundle/fetch_models.py` → `models/tiny`);
4. esegue PyInstaller con `PYTHONPATH=scripts/torch_stub`, così l'hook di torch
   vede lo stub e non raccoglie 764 MB di framework.

Su Debian/Ubuntu senza root, gli header PortAudio vengono estratti da
`scripts/portaudio.sh` in `.portaudio/`.

## Windows

```powershell
python scripts\bundle\build.py          # -> dist\voce\voce.exe
Compress-Archive -Path dist\voce -DestinationPath voce-windows-x86_64.zip
ISCC.exe scripts\bundle\voce.iss        # -> dist\voce-immersiva-setup.exe
```

Su Windows non si compila nulla: `PyAudio`, `ctranslate2`, `onnxruntime`,
`python-rtmidi` e `soundfile` arrivano come wheel con le DLL dentro
(`ctranslate2.dll`, `onnxruntime/capi/*.dll`, `libsndfile_x64.dll`); PyAudio e
rtmidi sono statici (`_portaudio.pyd`, `_rtmidi.pyd`).

Il build produce **due** eseguibili:

- `voce.exe` — con console (stato, tasti, log a video);
- `vocew.exe` — **senza** finestra console: è quello che aprono i collegamenti,
  stesso programma, GUI nel browser. I suoi stdout/stderr finiscono in
  `%LOCALAPPDATA%\voce-immersiva\voce.log`, così un avvio fallito è
  diagnosticabile.

Il build deve girare **su Windows**: non si cross-compila.

- `voce.iss` installa **per-utente** (`PrivilegesRequired=lowest`, niente UAC) e
  crea collegamenti su `vocew.exe`: doppio clic → si apre la GUI, nessuna
  finestra nera.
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
| `models/tiny` (whisper incluso) | 75 MB |
| `scipy` | ~43 MB |
| `onnxruntime` | ~35 MB |
| `numpy` | ~14 MB |
| `data/lexicons` | 5 MB |
| torch | **8 KB** (stub) |

Totale `dist/voce`: **~745 MB** (contro ~1,4 GB con torch).

## Verifica rapida

```bash
HF_HUB_OFFLINE=1 ./dist/voce/voce --no-console --no-browser --port 8899 &
curl -s localhost:8899/health      # mode live, ready true, lessici caricati
curl -s localhost:8899/api/audio   # dispositivi di ingresso
```

`HF_HUB_OFFLINE=1` dimostra che il modello whisper viene letto da `models/tiny`
e non scaricato.

## Note

- Il modello whisper `tiny` è incluso; `--model small` scarica a runtime nella
  cache Hugging Face.
- `libportaudio.so.2` è nel bundle; `libasound.so.2` viene dal sistema (o dal
  bundle se PyInstaller lo raccoglie). Su host con PipeWire/PulseAudio il
  backend ALSA/Pulse funziona tramite la libreria inclusa.
- Licenze: ItEM e ANEW-It non hanno licenza (tutti i diritti riservati), SUBTLEX-IT
  è CC BY-NC-SA (solo non commerciale). Non spedire i lessici in un installer
  pubblico senza permesso scritto. La frase seguente è il promemoria originale:
  verificare il permesso di ridistribuzione dei tre lessici.
