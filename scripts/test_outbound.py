"""Autotest dell'instradamento: rimappatura, codifica OSC, sanificazione.

    .venv/bin/python scripts/test_outbound.py

Non serve microfono, non serve browser, non serve un ricevente: i pacchetti
OSC vengono spediti a un socket UDP aperto qui dentro e riletti. Il MIDI si
verifica solo se `mido` c'e' e se esiste una porta (anche virtuale).
"""

from __future__ import annotations

import json
import socket
import struct
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.outbound import Router, default_notes, extract, osc_message, remap

FAILED = 0


def check(name: str, got, want) -> None:
    global FAILED
    ok = got == want
    if not ok:
        FAILED += 1
    print(f"{'ok  ' if ok else 'FAIL'}  {name}: {got!r}" + ("" if ok else f" != {want!r}"))


def close_to(name: str, got: float, want: float, tol: float = 1e-4) -> None:
    global FAILED
    ok = abs(got - want) <= tol
    if not ok:
        FAILED += 1
    print(f"{'ok  ' if ok else 'FAIL'}  {name}: {got:.4f}" + ("" if ok else f" != {want:.4f}"))


# ------------------------------------------------------------------ rimappa
close_to("remap centro 1..9 -> 1..127", remap(5.0, 1, 9, 1, 127), 64.0)
close_to("remap massimo", remap(9.0, 1, 9, 1, 127), 127.0)
close_to("remap sotto il minimo (clamp, no wrap)", remap(-3.0, 1, 9, 1, 127), 1.0)
close_to("remap sopra il massimo (clamp)", remap(99.0, 1, 9, 1, 127), 127.0)
close_to("remap normalizzato 0..1", remap(4.55, 1, 9, 0, 1), 0.44375)

# ---------------------------------------------------------------------- OSC
packet = osc_message("/voce/sentence/arousal", 0.44375)
check("OSC: indirizzo padded a 4 byte", packet[:24], b"/voce/sentence/arousal\x00\x00")
check("OSC: typetag float", packet[24:28], b",f\x00\x00")
close_to("OSC: float32 big-endian", struct.unpack(">f", packet[28:])[0], 0.44375)
check("OSC: indirizzo lungo 4 multiplo", osc_message("/abc", 1.0), b"/abc\x00\x00\x00\x00,f\x00\x00?\x80\x00\x00")

# ----------------------------------------------------------------- estrazione
event = {
    "aggregate": {
        "words": 4,
        "known": 3,
        "emotions": {"gioia": 0.5},
        "valence": 6.0,
        "arousal": 4.0,
    },
    "words": [
        {"emotion": {"score": 0.2, "gap": 0.05}, "zipf": 3.0, "t": {"delay_ms": 900.0, "p": -0.3}},
        {"emotion": {"score": 0.7, "gap": 0.2}, "zipf": 5.0, "valence": 7.0},
    ],
    "metrics": {"final_ms": 250.0, "rtf_avg": 0.07, "utterances": 3},
}
values = extract(event)
close_to("estrazione: emozione di frase", values["sentence.emotion.gioia"], 0.5)
close_to("estrazione: parole note", values["sentence.known_ratio"], 0.75)
close_to("estrazione: ultima parola con valore", values["word.salience"], 0.7)
close_to("estrazione: zipf dell'ultima parola", values["word.zipf"], 5.0)
close_to("estrazione: risale all'ultima parola col dato", values["word.delay_ms"], 900.0)
check("estrazione: campo assente = None", values["word.dominance"], None)
close_to("estrazione: metrica", values["engine.final_ms"], 250.0)

# ------------------------------------------------------------------ router
tmp = Path(tempfile.mkdtemp()) / "routing.json"
router = Router(tmp)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", 0))
sock.settimeout(1.0)
port = sock.getsockname()[1]

snapshot = router.apply(
    {
        "osc": {"host": "127.0.0.1", "port": port},
        "midi": {"port": ""},
        "send_partials": True,
        "bindings": {
            "sentence.arousal": {
                "osc": {"on": True, "min": 0.0, "max": 1.0},
                "midi": {"on": True, "channel": "99", "cc": "x"},  # sporco di proposito
            },
            "word.zipf": {"osc": {"on": True, "address": "/voce/zipf"}},
        },
    }
)
bad = snapshot["bindings"]["sentence.arousal"]["midi"]
check("sanificazione: canale fuori range", bad["channel"], 16)
check("sanificazione: cc non numerico", bad["cc"], 0)
check("sanificazione: range MIDI di default", (bad["min"], bad["max"]), (1, 127))

event = {"type": "final", "signals": {"sentence.arousal": 4.55, "word.zipf": 3.0}}
router.process(event)
received = {}
deadline = time.time() + 1.0
while time.time() < deadline and len(received) < 2:
    try:
        raw, _ = sock.recvfrom(2048)
    except TimeoutError:
        break
    address = raw.split(b"\x00")[0].decode()
    received[address] = round(struct.unpack(">f", raw[-4:])[0], 5)
check("router: due messaggi (uno per segnale acceso)", len(received), 2)
close_to("router: arousal rimappato 0..1", received.get("/voce/sentence/arousal", -1), 0.44375)
close_to("router: indirizzo per riga", received.get("/voce/zipf", -1), 3.0 / 8.0)

# parziali spenti: il finale passa, il parziale no
router.apply({"osc": {"host": "127.0.0.1", "port": port}, "send_partials": False,
              "bindings": {"sentence.arousal": {"osc": {"on": True}}}})
router.process({"type": "partial", "signals": {"sentence.arousal": 2.0}})
router.process({"type": "final", "signals": {"sentence.arousal": 8.0}})
timeout = time.time() + 1.0
seen = 0
while time.time() < timeout:
    try:
        sock.recvfrom(2048)
        seen += 1
    except TimeoutError:
        break
check("router: senza parziali arriva solo il finale", seen, 1)

saved = json.loads(tmp.read_text("utf-8"))
check("persistenza: solo i binding toccati", sorted(saved["bindings"]), ["sentence.arousal"])

# rate limit: 20 Hz -> al massimo ~1 messaggio in 20 ms
router.apply({"osc": {"host": "127.0.0.1", "port": port}, "send_partials": True,
              "bindings": {"sentence.arousal": {"osc": {"on": True}}}})
for _ in range(50):
    router.process({"type": "partial", "signals": {"sentence.arousal": 5.0}})
time.sleep(0.2)
burst = 0
while True:
    try:
        sock.recvfrom(2048)
        burst += 1
    except TimeoutError:
        break
# 50 parziali in pochi ms, con rate 20 Hz: deve passarne uno, non cinquanta
check("router: rate limit sui parziali", 1 <= burst <= 3, True)

# -------------------------------------------------------------------- accordi
# Un accordo non è un valore che scorre: è un evento. Qui si verifica che
# parta al cambio di emozione dominante e che le note vengano spente.
class _FakeMidi:
    available = True
    ready = True
    open_name = "fake"
    last_error = None

    def __init__(self) -> None:
        self.ons = []
        self.offs = []
        self.sent = 0

    def send_note_on(self, channel, note, velocity) -> None:
        self.ons.append((channel, note, velocity))

    def send_note_off(self, channel, note) -> None:
        self.offs.append((channel, note))

    def send_cc(self, channel, cc, value) -> None:
        pass

    def open(self, name) -> None:
        pass

    def ports(self):
        return []

    def close(self) -> None:
        pass


chords = Router(path=None)
fake = _FakeMidi()
chords.midi = fake
chords.notes = default_notes()
chords.notes.update({"enabled": True, "min_interval_ms": 0, "duration_ms": 60,
                     "programs": {"rabbia": {"on": True, "notes": [48, 54, 55, 61]}}})
chord_event = {"type": "final", "aggregate": {"emotion": {"name": "rabbia", "score": 0.8}},
               "words": [], "signals": {}}
chords.process(chord_event)
deadline = time.monotonic() + 2
while time.monotonic() < deadline and len(fake.offs) < 4:
    time.sleep(0.01)
check("accordo rabbia: 4 note insieme", [note for _, note, _ in fake.ons], [48, 54, 55, 61])
check("accordo: velocity globale", sorted({v for _, _, v in fake.ons}), [100])
check("accordo: note spente dopo la durata", sorted(note for _, note in fake.offs),
      [48, 54, 55, 61])
chords.process(chord_event)
time.sleep(0.15)
check("accordo: stessa emozione non ritriggera", len(fake.ons), 4)
chords.close()

router.close()
sock.close()
print()
print("FALLITI" if FAILED else "tutto ok", FAILED or "")
sys.exit(1 if FAILED else 0)
