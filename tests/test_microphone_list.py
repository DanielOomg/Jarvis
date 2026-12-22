import unittest

from asistente_voz.voice_stt import filter_microphone_devices


class MicrophoneListTests(unittest.TestCase):
    def test_excludes_aliases_and_prefers_wasapi(self):
        devices = [
            {"name": "Microsoft Sound Mapper - Input", "max_input_channels": 2, "hostapi": 0},
            {"name": "Microphone (USB Microphone)", "max_input_channels": 1, "hostapi": 0},
            {"name": "Controlador primario de captura de sonido", "max_input_channels": 2, "hostapi": 0},
            {"name": "Micrófono (USB Microphone)", "max_input_channels": 1, "hostapi": 1},
            {"name": "Mezcla estéreo (Realtek)", "max_input_channels": 2, "hostapi": 1},
            {"name": "Altavoces", "max_input_channels": 0, "hostapi": 1},
        ]
        self.assertEqual(filter_microphone_devices(devices, [{"name": "MME"}, {"name": "Windows WASAPI"}]),
                         [(3, "Micrófono (USB Microphone)")])

    def test_empty(self):
        self.assertEqual(filter_microphone_devices([]), [])
