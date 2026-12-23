"""Trasporto verso il mondo: pacchetti OSC e porte MIDI.

OSC e' codificato a mano (~20 righe: stringa padded a 4 byte + typetag `,f` +
float32 big-endian). MIDI usa `mido` se c'e'; se manca, l'app parte lo stesso e
la GUI dice cosa installare.
"""

from __future__ import annotations

import logging
import socket
import struct

log = logging.getLogger("voce.outbound")

# ----------------------------------------------------------------------- OSC
def _osc_pad(raw: bytes) -> bytes:
    return raw + b"\x00" * (4 - len(raw) % 4)


def osc_message(address: str, value: float) -> bytes:
    """OSC 1.0: indirizzo padded, typetag `,f`, float32 big-endian."""
    return _osc_pad(address.encode("utf-8")) + _osc_pad(b",f") + struct.pack(">f", float(value))


class OscOut:
    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self.sent = 0
        self.last_error: str | None = None

    def send(self, host: str, port: int, address: str, value: float) -> bool:
        try:
            self._sock.sendto(osc_message(address, value), (host, int(port)))
            self.sent += 1
            self.last_error = None
            return True
        except Exception as exc:  # porta sbagliata, host irrisolvibile, rete
            self.last_error = f"{type(exc).__name__}: {exc}"
            return False

    def close(self) -> None:
        try:
            self._sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------------- MIDI
class MidiOut:
    """Wrapper tollerante su mido: senza mido/python-rtmidi la GUI lo dice."""

    def __init__(self) -> None:
        self._mido = None
        self._port = None
        self._port_name: str | None = None
        self.last_error: str | None = None
        self.sent = 0
        try:
            # import locale: dipendenza opzionale, non deve rompere l'avvio
            import mido

            self._mido = mido
        except Exception as exc:
            self.last_error = (
                f"mido assente: installa con `pip install mido python-rtmidi` ({type(exc).__name__})"
            )

    @property
    def available(self) -> bool:
        return self._mido is not None

    @property
    def ready(self) -> bool:
        return self._port is not None

    @property
    def open_name(self) -> str | None:
        return self._port_name

    def ports(self) -> list[str]:
        if self._mido is None:
            return []
        try:
            return list(self._mido.get_output_names())
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return []

    def open(self, name: str | None) -> None:
        if self._mido is None or not name:
            return
        if self._port is not None and self._port_name == name:
            return
        self.close()
        try:
            self._port = self._mido.open_output(name)
            self._port_name = name
            self.last_error = None
            log.debug("MIDI out: %s", name)
        except Exception as exc:
            self._port = None
            self._port_name = None
            self.last_error = f"{type(exc).__name__}: {exc}"

    def send_cc(self, channel: int, cc: int, value: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("control_change", channel=channel, control=cc, value=value)
            )
            self.sent += 1
            self.last_error = None
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("note_on", channel=channel, note=note, velocity=velocity)
            )
            self.sent += 1
            self.last_error = None
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"

    def send_note_off(self, channel: int, note: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("note_off", channel=channel, note=note, velocity=0)
            )
            self.sent += 1
            self.last_error = None
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"

    def close(self) -> None:
        if self._port is not None:
            try:
                self._port.close()
            except Exception:
                pass
        self._port = None
        self._port_name = None


