"""Enumerazione dei dispositivi di ingresso: filtro, default, etichetta.

Nessuna scheda audio richiesta: si inietta un finto modulo PyAudio.
"""

from app.audio_devices import InputDevice, describe, list_input_devices


class FakePyAudio:
    def __init__(self, devices, default_index=1, host_apis=None):
        self._devices = devices
        self._default = default_index
        self._hosts = host_apis or {0: "ALSA", 1: "PulseAudio"}
        self.terminated = False

    def PyAudio(self):
        return self

    def get_device_count(self):
        return len(self._devices)

    def get_device_info_by_index(self, index):
        return self._devices[index]

    def get_host_api_info_by_index(self, index):
        return {"name": self._hosts.get(index, "")}

    def get_default_input_device_info(self):
        if self._default is None:
            raise OSError("nessun ingresso")
        return self._devices[self._default]

    def terminate(self):
        self.terminated = True


DEVICES = [
    {"index": 0, "name": "Altoparlanti", "maxInputChannels": 0,
     "defaultSampleRate": 44100.0, "hostApi": 0},
    {"index": 1, "name": "Microfono interno", "maxInputChannels": 1,
     "defaultSampleRate": 48000.0, "hostApi": 0},
    {"index": 2, "name": "Scarlett 2i2 USB", "maxInputChannels": 2,
     "defaultSampleRate": 44100.0, "hostApi": 1},
]


def test_only_input_devices_listed() -> None:
    fake = FakePyAudio(DEVICES, default_index=1)
    devices = list_input_devices(fake)
    assert [d.name for d in devices] == ["Microfono interno", "Scarlett 2i2 USB"]


def test_default_is_marked_and_others_are_not() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=2))
    assert [d.default for d in devices] == [False, True]


def test_host_api_name_is_resolved() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=1))
    assert devices[1].host_api == 1
    assert devices[1].host_api_name == "PulseAudio"


def test_terminate_is_always_called() -> None:
    fake = FakePyAudio(DEVICES, default_index=1)
    list_input_devices(fake)
    assert fake.terminated is True


def test_missing_default_does_not_raise() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=None))
    assert all(not d.default for d in devices)
    assert len(devices) == 2


def test_label_contains_host_api_and_specs() -> None:
    device = InputDevice(2, "Scarlett 2i2 USB", 2, 44100, 1, "WASAPI", True)
    label = device.label()
    assert "Scarlett" in label and "WASAPI" in label
    assert "2ch" in label and "44100" in label and "predefinito" in label


def test_describe_none_and_unknown() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=1))
    assert describe(None, devices) is None
    assert describe(99, devices) is None
    assert describe(2, devices)["name"] == "Scarlett 2i2 USB"
