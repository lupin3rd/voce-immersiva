"""Contratto degli eventi tra pipeline, server e GUI.

Solo tipi (nessun codice a runtime): ``TypedDict`` con i campi che il server
aggiunge (``seq``, ``ts``, ``words``, ``aggregate``, ``signals``) e che la GUI
consuma. Serve a documentare il protocollo in un posto solo e a farlo
controllare dai test.
"""

# niente `from __future__ import annotations`: con le annotazioni stringa
# TypedDict non calcola __required_keys__/__optional_keys__ (NotRequired).
from typing import Literal, NotRequired, TypedDict

StateName = Literal[
    "starting", "loading", "listening", "recording", "transcribing", "error"
]


class StateEvent(TypedDict):
    type: Literal["state"]
    state: StateName
    seq: NotRequired[int]
    ts: NotRequired[int]


class Metrics(TypedDict, total=False):
    rejected: int
    partial_ms: float | None
    final_ms: float | None
    final_ms_avg: float | None
    speech_ms_avg: float | None
    rtf_avg: float | None
    utterances: int


class Quality(TypedDict, total=False):
    no_speech_prob: float | None
    avg_logprob: float | None
    compression_ratio: float | None
    rms: float | None
    unknown_ratio: float | None


class PartialEvent(TypedDict):
    type: Literal["partial"]
    text: str
    since_start_ms: float | None
    metrics: Metrics
    stabilized: NotRequired[bool]
    # aggiunti dal server prima della trasmissione
    seq: NotRequired[int]
    ts: NotRequired[int]
    words: NotRequired[list[dict]]
    aggregate: NotRequired[dict]
    signals: NotRequired[dict[str, float | None]]


class FinalEvent(TypedDict):
    type: Literal["final"]
    text: str
    final_ms: float | None
    speech_ms: float | None
    timings: list[dict]
    quality: Quality
    words: list[dict]
    metrics: Metrics
    close_partial: NotRequired[bool]
    aggregate: NotRequired[dict]
    signals: NotRequired[dict[str, float | None]]
    seq: NotRequired[int]
    ts: NotRequired[int]


class RejectedEvent(TypedDict):
    type: Literal["rejected"]
    text: str
    reason: str
    metric: Quality
    metrics: Metrics
    seq: NotRequired[int]
    ts: NotRequired[int]


class WarningEvent(TypedDict):
    type: Literal["warning"]
    message: str
    seq: NotRequired[int]
    ts: NotRequired[int]


class ErrorEvent(TypedDict):
    type: Literal["error"]
    message: str
    seq: NotRequired[int]
    ts: NotRequired[int]


class ModelReadyEvent(TypedDict):
    type: Literal["model_ready"]
    model: str
    realtime_model: str


class ModelFallbackEvent(TypedDict):
    type: Literal["model_fallback"]
    model: str
    realtime_model: str
    message: str


class ConfigEvent(TypedDict):
    type: Literal["config"]
    config: dict
    seq: NotRequired[int]
    ts: NotRequired[int]


class ModeEvent(TypedDict):
    type: Literal["mode"]
    mode: Literal["analisi", "reattivo"]


class ResetEvent(TypedDict):
    type: Literal["reset"]


class TriggerEvent(TypedDict):
    type: Literal["trigger"]
    seq: int
    id: str
    label: str
    text: str
    detail: str
    since_start_ms: float | None
    at: float


class ChordEvent(TypedDict):
    type: Literal["chord"]
    emotion: str
    score: float
    notes: list[int]
    velocity: int
    overlap: str
    seq: int


class ScenesEvent(TypedDict, total=False):
    type: Literal["scenes"]
    ok: bool
    active_scene: str | None
    scenes: dict
    notes: dict
    last_note: dict | None
    error: str


# Eventi generati dalla pipeline (prima dell'arricchimento del server)
PipelineEvent = (
    StateEvent
    | PartialEvent
    | FinalEvent
    | RejectedEvent
    | WarningEvent
    | ErrorEvent
    | ModelReadyEvent
    | ModelFallbackEvent
)

# Tutto quello che puo' uscire dal server verso la GUI
Event = (
    PipelineEvent
    | ConfigEvent
    | ModeEvent
    | ResetEvent
    | TriggerEvent
    | ChordEvent
    | ScenesEvent
)
