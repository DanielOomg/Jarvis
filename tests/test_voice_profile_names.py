import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from asistente_voz.gui import AssistantApp


class _FakeVar:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _FakeCombo:
    def __init__(self, values=()):
        self.values = list(values)

    def cget(self, key):
        if key == "values":
            return tuple(self.values)
        raise KeyError(key)

    def configure(self, **kwargs):
        if "values" in kwargs:
            self.values = list(kwargs["values"])


class VoiceProfileNameTests(unittest.TestCase):
    def make_app(self, profiles=None, **config_overrides):
        app = AssistantApp.__new__(AssistantApp)
        app.root = None
        defaults = dict(
            voice_profiles=profiles if profiles is not None else [{"name": "Nandi"}, {"name": "Otro"}],
            voice_profile_name="",
            local_voice_audio="",
            local_voice_transcript="",
            voice_style="",
            elevenlabs_voice_id="",
            tts_engine="auto",
            tts_voice="es-MX-JorgeNeural",
        )
        defaults.update(config_overrides)
        app.config = SimpleNamespace(**defaults)
        app.config_path = "config.json"
        app.voice_profile_choice_var = _FakeVar("")
        app.voice_profile_name_var = _FakeVar(app.config.voice_profile_name)
        app.tts_engine_var = _FakeVar("")
        app.tts_voice_var = _FakeVar(app.config.tts_voice)
        app.settings_feedback_var = _FakeVar("")
        app.tts_voice_combo = _FakeCombo(["Nandi (perfil añadido)", "es-MX-JorgeNeural"])
        app._profile_choice_indices = {}
        app._propagate_config = MagicMock()
        app._rebuild_voice_cards = MagicMock()
        app._refresh_voice_profiles = MagicMock()
        return app

    def test_unique_and_replace(self):
        app = self.make_app()
        self.assertEqual(app._resolve_voice_profile_name("Nueva"), ("Nueva", None))
        with patch("asistente_voz.gui.messagebox.askyesnocancel", return_value=True):
            self.assertEqual(app._resolve_voice_profile_name(" nAnDi "), ("nAnDi", 0))

    def test_rename_and_cancel(self):
        app = self.make_app()
        with patch("asistente_voz.gui.messagebox.askyesnocancel", return_value=False), patch("asistente_voz.gui.simpledialog.askstring", return_value="Nueva"):
            self.assertEqual(app._resolve_voice_profile_name("Nandi"), ("Nueva", None))
        with patch("asistente_voz.gui.messagebox.askyesnocancel", return_value=None):
            self.assertIsNone(app._resolve_voice_profile_name("Nandi"))

    def test_activate_profile_updates_voice_label_and_cards(self):
        profiles = [
            {"name": "Nandi", "audio": "nandi.wav", "fish_free": "1"},
            {"name": "Vale", "audio": "vale.wav", "fish_free": "1"},
        ]
        app = self.make_app(
            profiles=profiles,
            voice_profile_name="Nandi",
            local_voice_audio="nandi.wav",
            tts_engine="fish_free",
            tts_voice="Nandi (perfil añadido)",
        )
        app.voice_profile_choice_var.set("2. Vale  ·  Fish Audio gratis")
        app._profile_choice_indices = {
            "1. Nandi  ·  Fish Audio gratis": 0,
            "2. Vale  ·  Fish Audio gratis": 1,
        }

        with patch("asistente_voz.gui.save_config"):
            app._activate_selected_voice_profile()

        self.assertEqual(app.config.voice_profile_name, "Vale")
        self.assertEqual(app.config.tts_voice, "Vale (perfil añadido)")
        self.assertEqual(app.tts_voice_var.get(), "Vale (perfil añadido)")
        self.assertEqual(app.tts_voice_combo.values, ["Vale (perfil añadido)", "es-MX-JorgeNeural"])
        app._rebuild_voice_cards.assert_called_once_with(["Vale (perfil añadido)", "es-MX-JorgeNeural"])

    def test_rename_active_profile_updates_voice_label_and_cards(self):
        profiles = [{"name": "Nandi", "audio": "nandi.wav", "fish_free": "1"}]
        app = self.make_app(
            profiles=profiles,
            voice_profile_name="Nandi",
            local_voice_audio="nandi.wav",
            tts_engine="fish_free",
            tts_voice="Nandi (perfil añadido)",
        )
        app.voice_profile_choice_var.set("1. Nandi  ·  Fish Audio gratis")
        app._profile_choice_indices = {"1. Nandi  ·  Fish Audio gratis": 0}

        with patch("asistente_voz.gui.simpledialog.askstring", return_value="Vale"), patch(
            "asistente_voz.gui.save_config"
        ):
            app._rename_voice_profile()

        self.assertEqual(app.config.voice_profile_name, "Vale")
        self.assertEqual(app.config.tts_voice, "Vale (perfil añadido)")
        self.assertEqual(app.tts_voice_var.get(), "Vale (perfil añadido)")
        self.assertEqual(app.tts_voice_combo.values, ["Vale (perfil añadido)", "es-MX-JorgeNeural"])
        app._rebuild_voice_cards.assert_called_once_with(["Vale (perfil añadido)", "es-MX-JorgeNeural"])

    def test_delete_active_profile_removes_stale_label_and_rebuilds_cards(self):
        profiles = [{"name": "Nandi", "audio": "nandi.wav", "fish_free": "1"}]
        app = self.make_app(
            profiles=profiles,
            voice_profile_name="Nandi",
            local_voice_audio="nandi.wav",
            tts_engine="fish_free",
            tts_voice="Nandi (perfil añadido)",
        )
        app.voice_profile_choice_var.set("1. Nandi  ·  Fish Audio gratis")
        app._profile_choice_indices = {"1. Nandi  ·  Fish Audio gratis": 0}

        with patch("asistente_voz.gui.messagebox.askyesno", return_value=True), patch(
            "asistente_voz.gui.save_config"
        ):
            app._delete_voice_profile()

        self.assertEqual(app.config.tts_voice, "es-MX-JorgeNeural")
        self.assertEqual(app.tts_voice_var.get(), "es-MX-JorgeNeural")
        self.assertEqual(app.tts_voice_combo.values, ["es-MX-JorgeNeural"])
        app._rebuild_voice_cards.assert_called_once_with(["es-MX-JorgeNeural"])

    def test_voice_choice_for_config_heals_stale_profile_label(self):
        app = self.make_app(
            voice_profile_name="Vale",
            local_voice_audio="vale.wav",
            tts_engine="fish_free",
            tts_voice="Nandi (perfil añadido)",
        )
        self.assertEqual(app._voice_choice_for_config(), "Vale (perfil añadido)")
