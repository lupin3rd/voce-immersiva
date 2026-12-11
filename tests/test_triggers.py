"""Regole parola → evento: la modalità «reattivo».

Il punto delicato non è mandare la nota (quello è mido): è *quando* mandarla.
Il parziale viene ri-decodificato molte volte al secondo e il testo riscritto,
quindi una regola che si ri-attiva a ogni aggiornamento sparerebbe un accordo
al secondo. Qui si verifica la memoria per frase, le varianti, il cooldown e
soprattutto che una parola assente non faccia partire niente.
"""

import pytest

from app.outbound import Router
from app.triggers import Engine, default_config, default_rules, normalise, sanitize, tokens


class FakeMidi:
    available = True
    ready = True
    open_name = "fake"
    last_error = None

    def __init__(self) -> None:
        self.ons: list[tuple[int, int, int]] = []
        self.offs: list[tuple[int, int]] = []
        self.ccs: list[tuple[int, int, int]] = []
        self.sent = 0

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        self.ons.append((channel, note, velocity))
        self.sent += 1

    def send_note_off(self, channel: int, note: int) -> None:
        self.offs.append((channel, note))
        self.sent += 1

    def send_cc(self, channel: int, cc: int, value: int) -> None:
        self.ccs.append((channel, cc, value))
        self.sent += 1

    def open(self, name) -> None:
        return None

    def ports(self) -> list[str]:
        return ["fake"]

    def close(self) -> None:
        return None


BASE_ACTION = {
    "kind": "notes",
    "notes": [60, 64],
    "channel": 3,
    "velocity": 100,
    "duration_ms": 800,
    "cc": 20,
    "value": 127,
}


def rule(words, *, action=None, **fields) -> dict:
    """`action` cambia l'azione, `fields` i campi della regola (retrigger...)."""
    merged = {**BASE_ACTION, **(action or {})}
    out = {"id": "prova", "label": "prova", "words": list(words), "action": merged}
    out.update(fields)
    return out


def test_normalise_ignora_maiuscole_accenti_e_punteggiatura() -> None:
    assert normalise("Perché?! Città, PERCHÉ.") == "perche citta perche"
    assert tokens("Ho  tanta   RABBIA!") == ["ho", "tanta", "rabbia"]


def test_le_regole_di_partenza_sono_le_otto_emozioni() -> None:
    rules = default_rules()
    assert len(rules) == 8
    assert {r["id"] for r in rules} >= {"gioia", "rabbia", "paura"}
    for item in rules:
        assert item["words"], f"{item['id']} senza parole"
        assert item["action"]["notes"], f"{item['id']} senza note"
    assert sanitize(default_config())["rules"] == rules


def test_una_parola_fa_partire_la_regola() -> None:
    engine = Engine({"rules": [rule(["rabbia", "arrabbiato"])]})
    fired = engine.feed("Adesso ho davvero tanta rabbia in corpo")
    assert [f["id"] for f in fired] == ["prova"]
    assert fired[0]["text"] == "rabbia"
    assert fired[0]["action"]["notes"] == [60, 64]


def test_varianti_e_frasi_intere() -> None:
    engine = Engine({"rules": [rule(["arrabbiato", "non ne posso piu"])]})
    assert engine.feed("sono molto arrabbiato")[0]["text"] == "arrabbiato"
    engine.reset()
    assert engine.feed("sai che non ne posso più, dai")[0]["text"] == "non ne posso piu"


def test_la_stessa_parola_non_riparte_a_ogni_parziale() -> None:
    engine = Engine({"rules": [rule(["paura"])]})
    assert engine.feed("ho paura")
    # il parziale cresce: la parola c'è ancora, ma l'evento è già partito
    assert engine.feed("ho paura di restare qui") == []
    assert engine.feed("ho paura di restare qui da sola") == []


def test_frase_nuova_la_regola_torna_disponibile() -> None:
    engine = Engine({"rules": [rule(["paura"])]})
    assert engine.feed("ho paura")
    engine.reset()
    assert engine.feed("che paura che mi fa")


def test_senza_parola_non_parte_niente() -> None:
    engine = Engine({"rules": [rule(["rabbia"])]})
    assert engine.feed("i bambini correvano felici verso il fuoco") == []


def test_retrigger_ripete_su_una_parola_nuova_rispettando_il_cooldown() -> None:
    engine = Engine({"rules": [rule(["adesso"], retrigger=True, cooldown_ms=500)]})
    assert engine.feed("adesso", now=10.0)
    # stessa occorrenza: niente
    assert engine.feed("adesso basta", now=10.1) == []
    # occorrenza nuova ma cooldown non passato
    assert engine.feed("adesso basta, adesso", now=10.2) == []
    # cooldown passato: riparte
    assert engine.feed("adesso basta, adesso davvero", now=11.0)


def test_la_regola_disattivata_non_parte() -> None:
    engine = Engine({"enabled": False, "rules": [rule(["rabbia"])]})
    assert engine.feed("rabbia") == []


def test_sanitize_scarta_le_regole_senza_parole_e_limita_i_valori() -> None:
    clean = sanitize(
        {
            "rules": [
                {"words": []},
                {"words": "  "},
                {"words": ["ok"], "action": {"kind": "notes", "notes": []}},
                {
                    "words": ["rabbia"],
                    "action": {"kind": "notes", "notes": [200, -1, 60, 60], "channel": 99},
                    "cooldown_ms": 99999,
                },
            ]
        }
    )
    assert len(clean["rules"]) == 1
    action = clean["rules"][0]["action"]
    assert action["notes"] == [60]  # fuori range scartate, doppioni tolti
    assert action["channel"] == 16  # tagliato, mai wrappato
    assert clean["rules"][0]["cooldown_ms"] == 10000


def test_sanitize_non_permette_due_id_uguali() -> None:
    clean = sanitize({"rules": [rule(["uno"]), {**rule(["due"]), "id": "prova"}]})
    ids = [r["id"] for r in clean["rules"]]
    assert len(ids) == len(set(ids)) == 2


def test_un_cc_e_un_accordo_non_si_confondono() -> None:
    engine = Engine({"rules": [rule(["rabbia"], action={"kind": "cc", "cc": 7, "value": 99})]})
    fired = engine.feed("rabbia")
    assert fired[0]["action"]["kind"] == "cc"


# --------------------------------------------------- il router manda davvero
@pytest.fixture()
def router():
    out = Router(path=None)
    out.osc.close()
    out.midi.close()
    out.midi = FakeMidi()
    yield out
    out.close()


def wait_for(predicate, timeout: float = 2.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta entro il timeout")


def test_router_fire_manda_le_note_della_regola(router: Router) -> None:
    result = router.fire(rule(["rabbia"], action={"notes": [48, 54], "velocity": 90}))
    assert result["ok"] is True
    wait_for(lambda: router.midi.ons)
    assert router.midi.ons == [(2, 48, 90), (2, 54, 90)]  # canale 3 → 2 (0-based)
    assert router.last_trigger["label"] == "prova"
    # l'evento è nel nastro del monitor, con il suo tipo
    wait_for(lambda: any(e["kind"] == "trigger" for e in router.tail(0)["entries"]))


def test_router_fire_manda_un_cc(router: Router) -> None:
    result = router.fire(rule(["rabbia"], action={"kind": "cc", "cc": 7, "value": 99, "channel": 2}))
    assert result["ok"] is True
    wait_for(lambda: router.midi.ccs)
    assert router.midi.ccs == [(1, 7, 99)]


def test_router_fire_senza_porta_midi_lo_dice() -> None:
    out = Router(path=None)
    out.midi.close()
    try:
        class Closed:
            available = True
            ready = False
            open_name = None
            last_error = "mido assente"
            sent = 0

            def send_note_on(self, *a) -> None:
                raise AssertionError("non deve mandare note")

            def send_note_off(self, *a) -> None:
                raise AssertionError("non deve mandare note")

            def send_cc(self, *a) -> None:
                raise AssertionError("non deve mandare un cc")

            def ports(self) -> list[str]:
                return []

            def open(self, name) -> None:
                return None

            def close(self) -> None:
                return None

        out.midi = Closed()
        result = out.fire(rule(["rabbia"]))
        assert result["ok"] is False
        assert "MIDI" in result["error"]
    finally:
        out.close()
