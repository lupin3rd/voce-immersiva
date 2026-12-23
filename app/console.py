"""Console di regia: avvia il server, dice se è tutto a posto, chiude con un tasto.

Perché esiste: `uvicorn.run()` blocca il terminale e non lascia modo di fermare
il programma in modo pulito se non con Ctrl+C (che può uccidere il processo
mentre il recognizer sta scrivendo). Qui invece:

- il server HTTP gira in un thread, il thread principale resta libero;
- la console interroga `/health` finché il modello è caldo e stampa un blocco
  di stato leggibile (server, lessici, analizzatore, modello, filtro, OSC/MIDI);
- `q` (o `Ctrl+C`, o `SIGTERM`) chiede a uvicorn di uscire, il che esegue lo
  shutdown della lifespan: `Pipeline.stop()` (recorder + thread di trascrizione)
  e `Router.close()` (porta MIDI, socket OSC). Solo dopo il processo esce.

Su un terminale vero basta **un tasto** (modalità cbreak: niente Invio). Se stdin
non è un tty (systemd, docker, pipe) la console non parte e si torna a uvicorn
bloccante; `--no-console` forza quel comportamento anche da terminale.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import signal
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import dataclass

# Le librerie audio/modello colorano i propri messaggi con sequenze ANSI. In una
# console di stato il colore non serve e una riga rossa sembra un guasto: le
# togliamo solo quando l'uscita e' un terminale.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class _Plain:
    def __init__(self, stream) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(_ANSI.sub("", text))

    def flush(self) -> None:
        self._stream.flush()

    def __getattr__(self, name):  # isatty, encoding, fileno...
        return getattr(self._stream, name)


# ------------------------------------------------------------------ tastiera
class Keys:
    """Un tasto alla volta dove possibile, una riga per volta come ripiego."""

    def __init__(self) -> None:
        self.single_key = False
        self._fd: int | None = None
        self._lines: queue.Queue[str] = queue.Queue()
        try:
            if sys.stdin is not None and sys.stdin.isatty():
                import termios  # noqa: F401  (solo per capire se il tasto singolo è possibile)
                import tty  # noqa: F401

                self._fd = sys.stdin.fileno()
                self.single_key = True
        except Exception:
            self._fd = None
            self.single_key = False
        if self._fd is None:
            threading.Thread(target=self._read_lines, name="keys", daemon=True).start()

    def _read_lines(self) -> None:
        try:
            for line in sys.stdin:
                self._lines.put((line.strip()[:1] or "q").lower())
        except Exception:
            pass

    @contextlib.contextmanager
    def cbreak(self):
        """Tasti senza Invio, ma Ctrl+C resta un segnale (ISIG non si tocca)."""
        if self._fd is None:
            yield
            return
        import termios
        import tty

        old = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        try:
            yield
        finally:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, old)

    def read(self, timeout: float) -> str | None:
        if self._fd is None:
            try:
                return self._lines.get(timeout=timeout)
            except queue.Empty:
                return None
        import select

        ready, _, _ = select.select([self._fd], [], [], timeout)
        if not ready:
            return None
        try:
            raw = os.read(self._fd, 1)
        except OSError:
            return None
        if not raw:
            return "q"  # EOF (stdin chiuso): non restare appesi
        return raw.decode("utf-8", "ignore").lower()


# ------------------------------------------------------------------- stato
@dataclass
class Health:
    mode: str
    state: str
    ready: bool
    clients: int
    lexicons: dict
    output_mode: str = "analisi"
    # modello vivo (dopo un cambio a caldo non e' quello di avvio)
    model: str = ""
    realtime_model: str = ""

    @property
    def warming(self) -> bool:
        return not self.ready and self.state in ("starting", "loading", "avvio")


def probe(host: str, port: int) -> Health | None:
    target = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    try:
        with urllib.request.urlopen(f"http://{target}:{port}/health", timeout=0.75) as res:
            data = json.loads(res.read())
    except Exception:
        return None
    return Health(
        mode=data.get("mode", "?"),
        state=data.get("state", "?"),
        ready=bool(data.get("ready")),
        clients=int(data.get("clients") or 0),
        lexicons=data.get("lexicons") or {},
        output_mode=data.get("output_mode") or "analisi",
        model=str(data.get("model") or ""),
        realtime_model=str(data.get("realtime_model") or ""),
    )


def _ok(flag: bool | None, yes: str = "ok", no: str = "ko", unknown: str = "—") -> str:
    if flag is None:
        return unknown
    return yes if flag else no


def status_block(app, config, host: str, port: int, health: Health) -> list[str]:
    """Righe allineate: cosa è a posto e cosa no, senza gergo."""
    router = getattr(app.state, "router", None)
    analyzer = getattr(app.state, "analyzer", None)
    lines: list[str] = []

    def row(label: str, value: str, verdict: str = "") -> None:
        lines.append(f"  {label:<14}{value:<52}{verdict}".rstrip())

    target = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    row("server", f"in ascolto su {target}:{port}", _ok(True, "ok"))
    if health.mode == "demo":
        row("modalità", "demo (trascrizione simulata, nessun microfono)", "ok")

    stats = health.lexicons or {}
    if stats:
        row(
            "lessici",
            f"ItEM {stats.get('item', 0):,}".replace(",", ".")
            + f" · ANEW-It {stats.get('anew', 0):,}".replace(",", ".")
            + f" · SUBTLEX {stats.get('subtlex_forms', 0):,}".replace(",", "."),
            _ok(True, "ok"),
        )
    else:
        row("lessici", "non caricati", "ko")

    row("analizzatore", getattr(analyzer, "model_name", None) or str(analyzer),
        _ok(analyzer is not None))

    if health.mode == "live":
        if health.output_mode == "reattivo":
            row("modalita'", "reattivo · parole → evento (nessuna analisi)", "attivo")
        else:
            row("modalita'", "analisi · lessici e segnali", "attivo")

    model_name = health.model or config.model
    realtime = health.realtime_model or config.realtime_model
    model = f"{model_name} / {realtime} · {config.device} · {config.compute_type}"
    if health.mode == "demo":
        row("modello", "non serve in demo")
    elif health.ready:
        row("modello", model, "pronto")
    elif health.state == "error":
        row("modello", model, "errore")
    else:
        row("modello", f"{model} · riscaldamento", "attesa")

    gate = config.gate
    if gate.enabled:
        row(
            "filtro",
            f"rms>{gate.min_rms} · p_ns<{gate.no_speech_prob}"
            f" · lp>{gate.logprob} · cr<{gate.compression_ratio}",
            "attivo",
        )
    else:
        row("filtro", "disattivato", "—")

    if router is None:
        row("uscita", "OSC/MIDI disattivati (--no-outbound)")
    else:
        osc = router.globals["osc"]
        row("OSC", f"{osc['host']}:{osc['port']}", _ok(True, "pronto"))
        midi = router.midi
        if not midi.available:
            row("MIDI", "mido non installato (solo OSC)", "—")
        elif midi.ready:
            row("MIDI", f"{midi.open_name}", "pronto")
        else:
            row("MIDI", "nessuna porta scelta (si sceglie nella GUI)", "—")

    return lines


# ------------------------------------------------------------------- avvio
def run(app, config, host: str, port: int, banner: list[str], *, open_browser: bool) -> int:
    # import locale: il modulo si puo' importare (e testare) senza uvicorn
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, name="http", daemon=True)
    keys = Keys()
    stop = {"asked": False}

    def ask_stop(*_args) -> None:
        stop["asked"] = True

    for name in ("SIGTERM", "SIGHUP"):
        with contextlib.suppress(Exception):
            signal.signal(getattr(signal, name), ask_stop)

    colored = sys.stdout is not None and sys.stdout.isatty()
    if colored:
        sys.stdout = _Plain(sys.stdout)

    print()
    for line in banner:
        print(line)
    print()

    thread.start()

    target = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{target}:{port}"

    health: Health | None = None
    reported = False
    wait_note = 0
    started = time.monotonic()
    no_answer = started
    browser_opened = False

    try:
        with keys.cbreak():
            while not stop["asked"]:
                if not thread.is_alive():
                    print("  il server si è fermato: guarda i messaggi qui sopra.")
                    return 1

                health = probe(host, port)

                if health is not None and not browser_opened and open_browser:
                    browser_opened = True
                    threading.Thread(
                        target=lambda: webbrowser.open(url), name="browser", daemon=True
                    ).start()

                if health is not None and not reported and not health.warming:
                    reported = True
                    print("== stato")
                    for line in status_block(app, config, host, port, health):
                        print(line)
                    if health.state == "error":
                        print("\n  il recognizer è in errore: la GUI resta raggiungibile,")
                        print("  ma non arriverà trascrizione. Dettagli nei log qui sopra.")
                    print()
                    hint = "premi q per chiudere" if keys.single_key else "scrivi q e Invio per chiudere"
                    print(f"  {hint} · b apre la GUI · s ripete lo stato · ? aiuto")
                    print()

                if health is None and time.monotonic() - no_answer > 10:
                    no_answer = time.monotonic()
                    print(f"  il server non risponde su {url} (continuo a provare)")

                if health is not None and health.warming:
                    elapsed = time.monotonic() - started
                    if elapsed - wait_note > 5:
                        wait_note = elapsed
                        print(f"  carico il modello… ({elapsed:.0f}s, una volta sola)")

                key = keys.read(timeout=0.2)
                if key is None:
                    continue
                if key in ("q", "\x03", "\x04"):  # q, Ctrl+C, Ctrl+D
                    stop["asked"] = True
                    break
                if key == "b":
                    print(f"  apro {url}")
                    threading.Thread(
                        target=lambda: webbrowser.open(url), name="browser", daemon=True
                    ).start()
                elif key == "s":
                    latest = probe(host, port) or health
                    if latest is None:
                        print("  server non raggiungibile")
                    else:
                        print("== stato")
                        for line in status_block(app, config, host, port, latest):
                            print(line)
                        print()
                elif key in ("?", "h"):
                    print("  q chiude · b apre la GUI · s ripete lo stato · ? questo aiuto")
                elif key in ("\r", "\n"):
                    continue
    except KeyboardInterrupt:
        stop["asked"] = True
    except Exception as exc:
        print(f"  console interrotta ({type(exc).__name__}: {exc})")

    print("\n  chiudo…")
    began = time.monotonic()
    server.should_exit = True
    thread.join(timeout=20)
    took = time.monotonic() - began
    if thread.is_alive():
        print("  il server non si è chiuso entro 20s: esco comunque.")
        return 1
    print(f"  chiuso in {took:.1f}s · GUI ferma · OSC/MIDI chiusi")
    return 0
