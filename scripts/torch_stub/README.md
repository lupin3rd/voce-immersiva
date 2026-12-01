# packaging

Materiale **di build**, non parte del pacchetto installato dagli utenti.

## `torch_stub/`

Sostituto minimale di `torch` per la build del bundle. `RealtimeSTT` importa
torch solo per `torch.multiprocessing` e `torch.cuda.is_available()`; con
`faster-whisper` + Silero ONNX il framework non viene usato.

Misura: **−764 MB** su un virtualenv di 1,6 GB.

Come verificare che l'app giri senza torch reale:

```bash
# lo stub ombreggia il torch installato (PYTHONPATH viene prima di site-packages)
PYTHONPATH=scripts/torch_stub .venv/bin/python -c "
import torch
print(torch.__file__, torch.cuda.is_available())
from RealtimeSTT import AudioToTextRecorder
from RealtimeSTT.core.silero_vad import create_silero_vad_model
print('VAD:', create_silero_vad_model(backend='auto').backend)
"
# atteso: .../scripts/torch_stub/torch/__init__.py False
#         AudioToTextRecorder
#         VAD: raw_onnx
```

Nella build del bundle: `pip uninstall -y torch torchaudio`, poi copiare
`torch_stub/torch` in `site-packages` (o aggiungerla a `sys.path`).

> Non installare questo stub come dipendenza normale: un pacchetto chiamato
> `torch` che non è torch confonderebbe ogni altro strumento.
