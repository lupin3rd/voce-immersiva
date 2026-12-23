"""Motore ASR proprio sopra faster-whisper.

Perché non usare direttamente l'engine `faster_whisper` di RealtimeSTT: quello
restituisce solo il testo. A noi servono i numeri che permettono di decidere se
credere al testo (probabilità di non-parlato, log-prob, compressione, energia) e
i timestamp a livello di parola. RealtimeSTT accetta un `transcription_executor`
esterno che gira in un thread del processo principale e restituisce un
`TranscriptionResult` con `metadata` libero: da lì passa tutto.

Nessuna dipendenza dalla classe base di RealtimeSTT: basta un oggetto con
`transcribe(audio, language=..., use_prompt=..., **kwargs)`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # solo per i tipi: i test della logica pura non caricano torch
    from RealtimeSTT.engines import TranscriptionResult


@dataclass
class GateConfig:
    """Soglie del filtro anti-allucinazione. Tutte sovrascrivibili da CLI."""

    min_rms: float = 0.004  # ~-48 dBFS: sotto questo è solo rumore di stanza
    no_speech_prob: float = 0.60  # P(non parlato) per segmento
    logprob: float = -0.85  # confidenza media del decoder
    compression_ratio: float = 2.40  # testo ripetitivo (loop di allucinazione)
    min_chars: int = 2
    # plausibilita' lessicale: quota massima di parole fuori dal vocabolario
    # d'uso, applicata solo quando il decoder non e' sicuro
    max_unknown_ratio: float = 0.20
    unknown_zipf: float = 2.5
    enabled: bool = True


# solo lettere: le elisioni ("un'olica") si dividono, come farebbe un italiano
TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def unknown_ratio(text: str, lexicon, min_zipf: float = 2.5) -> float | None:
    """Quota di parole che non stanno nel vocabolario d'uso (SUBTLEX).

    Un testo allucinato e' pieno di non-parole; l'italiano vero, anche
    trascritto male, resta quasi sempre sotto il 10-15%.

    Senza un lessico di frequenza caricato non si puo' giudicare: ritorna
    None (non 1.0, che farebbe scartare ogni frase al gate).
    """
    tokens = TOKEN_RE.findall((text or "").lower())
    if not tokens or lexicon is None:
        return None
    if hasattr(lexicon, "load"):
        lexicon.load()
    form_zipf = getattr(lexicon, "form_zipf", None)
    lemma_zipf = getattr(lexicon, "lemma_zipf", None)
    if (form_zipf is not None or lemma_zipf is not None) and not form_zipf and not lemma_zipf:
        return None
    unknown = sum(1 for tok in tokens if (lexicon.zipf(tok) or 0.0) < min_zipf)
    return round(unknown / len(tokens), 3)


# Preset pronti: il default e' tarato su una stanza silenziosa con whisper tiny.
GATE_PRESETS: dict[str, dict] = {
    "normal": {},
    "strict": {
        "min_rms": 0.005,
        "no_speech_prob": 0.50,
        "logprob": -0.65,
        "compression_ratio": 2.2,
        "max_unknown_ratio": 0.15,
    },
    # voce sintetica, microfoni lontani, stanze riverberanti: il decoder resta
    # sotto -1 quasi sempre, quindi si allargano le maglie
    "loose": {
        "min_rms": 0.003,
        "no_speech_prob": 0.75,
        "logprob": -1.15,
        "compression_ratio": 2.6,
        "max_unknown_ratio": 0.32,
    },
}


def judge(
    text: str,
    meta: dict,
    gate: GateConfig,
    unknown: float | None = None,
) -> tuple[bool, str | None]:
    """Decide se un finale va mostrato. Ritorna (ok, motivo_dello_scarto).

    L'ordine dei controlli è quello che produce il messaggio più utile: prima il
    segnale (nessuno parlava), poi il testo (il modello si è incantato), infine
    la confidenza.
    """
    if not gate.enabled:
        return True, None

    clean = "".join(ch for ch in (text or "") if ch.isalnum())
    if len(clean) < gate.min_chars:
        return False, "testo vuoto"

    rms = meta.get("rms")
    if rms is not None and rms < gate.min_rms:
        return False, f"segnale basso (rms {rms:.4f})"

    ratio = meta.get("compression_ratio")
    if ratio is not None and ratio > gate.compression_ratio:
        return False, f"testo ripetitivo (compressione {ratio:.2f})"

    no_speech = meta.get("no_speech_prob")
    logprob = meta.get("avg_logprob")
    if no_speech is not None and no_speech > gate.no_speech_prob:
        return False, f"probabile silenzio (p_no_speech {no_speech:.2f})"
    if logprob is not None and logprob < gate.logprob:
        return False, f"bassa confidenza (logprob {logprob:.2f})"

    # ultimo filtro: decoder incerto + molte non-parole = allucinazione
    if (
        unknown is not None
        and unknown > gate.max_unknown_ratio
        and (logprob is None or logprob < -0.55)
    ):
        return False, f"parole implausibili ({unknown:.0%} fuori vocabolario)"

    return True, None


class WhisperExecutor:
    """Un modello faster-whisper che restituisce testo + metadati di qualità."""

    engine_name = "voce_faster_whisper"

    def __init__(
        self,
        model: str = "tiny",
        device: str = "cpu",
        compute_type: str = "int8",
        beam_size: int = 3,
        language: str = "it",
        initial_prompt: str | None = None,
        download_root: str | None = None,
    ) -> None:
        from faster_whisper import WhisperModel

        self.language = language
        self.beam_size = beam_size
        self.initial_prompt = initial_prompt
        self.model = WhisperModel(
            model_size_or_path=model,
            device=device,
            compute_type=compute_type,
            download_root=download_root,
        )

    def warmup(self) -> None:
        """Una decodifica breve per pagare il costo di inizializzazione all'avvio."""
        import numpy as np

        try:
            segments, _ = self.model.transcribe(
                np.zeros(8000, dtype=np.float32),
                language=self.language,
                beam_size=1,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            list(segments)  # la decodifica e' pigra: va consumata
        except Exception:  # pragma: no cover - solo riscaldamento
            pass

    def close(self) -> None:
        """Rilascia il modello: CTranslate2 libera la RAM quando l'oggetto sparisce."""
        self.model = None

    def transcribe(
        self,
        audio,
        language: str | None = None,
        use_prompt: bool = True,
        **options,
    ) -> TranscriptionResult:
        from RealtimeSTT.engines import TranscriptionInfo, TranscriptionResult

        # Le soglie native di faster-whisper *scartano* i segmenti: se le
        # lasciassimo attive perderemmo il motivo dello scarto. Le teniamo
        # permissive e giudichiamo noi, così la GUI può dire perché.
        segments, info = self.model.transcribe(
            audio,
            language=language or self.language,
            beam_size=self.beam_size,
            initial_prompt=self.initial_prompt if use_prompt else None,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
            compression_ratio_threshold=None,
            log_prob_threshold=None,
            no_speech_threshold=None,
        )

        texts: list[str] = []
        words: list[dict] = []
        logprobs: list[float] = []
        no_speech: list[float] = []
        ratios: list[float] = []

        for segment in segments:
            texts.append(segment.text)
            logprobs.append(segment.avg_logprob)
            no_speech.append(segment.no_speech_prob)
            ratios.append(segment.compression_ratio)
            for word in getattr(segment, "words", None) or []:
                words.append(
                    {
                        "w": word.word.strip(),
                        "start": round(word.start, 3),
                        "end": round(word.end, 3),
                        "p": round(getattr(word, "probability", 0.0), 3),
                    }
                )

        text = " ".join(texts).strip()
        seconds = len(audio) / 16000.0

        return TranscriptionResult(
            text=text,
            info=TranscriptionInfo(
                language=getattr(info, "language", None),
                language_probability=getattr(info, "language_probability", 0.0),
            ),
            metadata={
                "words": words,
                "audio_seconds": round(seconds, 3),
                "rms": round(_rms(audio), 5),
                "avg_logprob": round(sum(logprobs) / len(logprobs), 4) if logprobs else None,
                "no_speech_prob": round(max(no_speech), 4) if no_speech else None,
                "compression_ratio": round(max(ratios), 4) if ratios else None,
            },
        )


def _rms(audio) -> float:
    """Energia efficace del buffer (audio float32 -1..1)."""
    import numpy as np

    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(arr * arr)))
