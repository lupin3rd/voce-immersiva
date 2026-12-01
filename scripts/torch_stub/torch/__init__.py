"""Stub minimale di ``torch`` per la build senza dipendenze inutili.

Perché esiste
-------------
``RealtimeSTT`` importa ``torch`` a livello di modulo (``core/initialization.py``
e ``core/runtime.py``) e ne usa solo due cose:

* ``torch.multiprocessing`` → è il multiprocessing standard;
* ``torch.cuda.is_available()`` → con un'app CPU è sempre ``False``.

L'ASR usa ``faster-whisper``/CTranslate2 e il VAD usa ONNX Runtime: il tensor
framework non viene mai eseguito. Installare ``torch`` costa ~764 MB (il 46% del
virtualenv) per due import.

Come si usa
-----------
Solo in fase di build del bundle, **mai** in un'installazione normale:

    PYTHONPATH=scripts/torch_stub python -c "import torch; ..."

oppure, nel build PyInstaller: ``pip uninstall -y torch torchaudio`` e copiare
questa cartella in ``site-packages``.

Perché serve ``Tensor``
-----------------------
``scipy`` sonda ``torch.Tensor`` quando il modulo ``torch`` è importabile
(``scipy/_lib/array_api_compat``). Senza la classe segnaposto l'import di scipy
fallisce con ``AttributeError``.
"""

from __future__ import annotations

import multiprocessing as _mp
import sys

__version__ = "0.0.0+voce-stub"


class Tensor:
    pass


class cuda:
    @staticmethod
    def is_available() -> bool:
        # Nessun runtime CUDA: l'app è CPU-first (faster-whisper int8).
        return False

    @staticmethod
    def device_count() -> int:
        return 0


# RealtimeSTT fa `import torch.multiprocessing as mp`: serve un sottomodulo vero,
# non solo un attributo, quindi lo registriamo in sys.modules.
multiprocessing = _mp
sys.modules[__name__ + ".multiprocessing"] = _mp
