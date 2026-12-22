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

    def test_normalize_voice_profile_metadata_strips_inaudible_and_normalizes(self):
        long_text = "Hola mundo " * 250  # > 2500 chars
        meta = AssistantApp._normalize_voice_profile_metadata(
            {
                "transcript": f"{long_text}[inaudible] gracias [Ruido]",
                "style": "Tono cercano y ágil con humor ligero.",
                "attitude_summary": "A" * 220,
                "register": "Cercano",
                "energy": "ALTA",
                "pace": "Rápido",
                "catchphrases": "vale, mira",
                "tts_style_tag": "Excited",
            }
        )
        self.assertNotIn("[inaudible]", meta["transcript"].lower())
        self.assertNotIn("[ruido]", meta["transcript"].lower())
        self.assertGreater(len(meta["transcript"]), 2000)
        self.assertEqual(len(meta["attitude_summary"]), 180)
        self.assertEqual(meta["register"], "cercano")
        self.assertEqual(meta["energy"], "alta")
        self.assertEqual(meta["pace"], "rapido")
        self.assertEqual(meta["catchphrases"], "vale, mira")
        self.assertEqual(meta["tts_style_tag"], "excited")

        bad_meta = AssistantApp._normalize_voice_profile_metadata(
            {
                "transcript": "hola",
                "style": "Estilo breve y calmado.",
                "register": "invalid",
                "energy": "extreme",
                "pace": "hyper",
                "tts_style_tag": "not a single tag",
            }
        )
        self.assertEqual(bad_meta["attitude_summary"], "Estilo breve y calmado.")
        self.assertEqual(bad_meta["register"], "")
        self.assertEqual(bad_meta["energy"], "")
        self.assertEqual(bad_meta["pace"], "")
        self.assertEqual(bad_meta["tts_style_tag"], "")

    def test_legacy_profile_migration_does_not_force_fish_free(self):
        app_no_key = self.make_app(
            profiles=[],
            voice_profile_name="Legacy",
            local_voice_audio="legacy.wav",
            elevenlabs_voice_id="",
            fish_api_key="",
        )
        self.assertEqual(app_no_key._voice_profiles()[0]["fish_free"], "")

        app_eleven = self.make_app(
            profiles=[],
            voice_profile_name="LegacyEL",
            local_voice_audio="legacy.wav",
            elevenlabs_voice_id="el_123",
            fish_api_key="fish_key_present",
        )
        self.assertEqual(app_eleven._voice_profiles()[0]["fish_free"], "")

        app_fish = self.make_app(
            profiles=[],
            voice_profile_name="LegacyFish",
            local_voice_audio="legacy.wav",
            elevenlabs_voice_id="",
            fish_api_key="fish_key_present",
        )
        self.assertEqual(app_fish._voice_profiles()[0]["fish_free"], "1")

    def test_align_engine_respects_profile_voice_id_over_fish_key(self):
        app = self.make_app(
            profiles=[
                {
                    "name": "ClonEL",
                    "audio": "el.wav",
                    "voice_id": "voice_123",
                    "fish_free": "",
                }
            ],
            voice_profile_name="ClonEL",
            local_voice_audio="el.wav",
            elevenlabs_voice_id="voice_123",
            fish_api_key="fish_key_present",
            tts_engine="auto",
        )
        app.fish_api_key_var = _FakeVar("fish_key_present")
        app.tts_engine_var.set("Auto")
        app._align_engine_for_voice_choice("ClonEL (perfil añadido)")
        self.assertIn("ElevenLabs", app.tts_engine_var.get())

        app_fish = self.make_app(
            profiles=[
                {
                    "name": "ClonFish",
                    "audio": "fish.wav",
                    "voice_id": "",
                    "fish_free": "1",
                }
            ],
            voice_profile_name="ClonFish",
            local_voice_audio="fish.wav",
            elevenlabs_voice_id="",
            fish_api_key="fish_key_present",
            tts_engine="auto",
        )
        app_fish.fish_api_key_var = _FakeVar("fish_key_present")
        app_fish.tts_engine_var.set("Auto")
        app_fish._align_engine_for_voice_choice("ClonFish (perfil añadido)")
        self.assertIn("Fish", app_fish.tts_engine_var.get())

    def test_refresh_voice_profiles_matches_by_voice_id_and_name(self):
        profiles = [
            {"name": "Uno", "audio": "uno.wav"},
            {"name": "Dos", "audio": "", "voice_id": "el_999"},
        ]
        app = self.make_app(
            profiles=profiles,
            voice_profile_name="OtroNombre",
            local_voice_audio="",
            elevenlabs_voice_id="el_999",
        )
        app.voice_profile_combo = _FakeCombo()
        app.voice_profile_preview = MagicMock()
        app._refresh_voice_profiles = AssistantApp._refresh_voice_profiles.__get__(app, AssistantApp)
        app._refresh_voice_profiles()
        self.assertTrue(app.voice_profile_choice_var.get().startswith("2. Dos"))

    def test_show_selected_voice_profile_includes_attitude_metadata(self):
        profile = {
            "name": "Nandi",
            "style": "Habla con tono relajado y frases cortas.",
            "attitude_summary": "Responde con cercanía y humor sutil.",
            "register": "cercano",
            "energy": "media",
            "pace": "normal",
            "catchphrases": "claro que sí",
        }
        app = self.make_app(profiles=[profile])
        app.voice_profile_preview = MagicMock()
        app._profile_choice_indices = {"1. Nandi  ·  estilo local": 0}
        app.voice_profile_choice_var.set("1. Nandi  ·  estilo local")
        app._show_selected_voice_profile()
        rendered = app.voice_profile_preview.configure.call_args.kwargs["text"]
        self.assertIn("Actitud: Responde con cercanía y humor sutil.", rendered)
        self.assertIn("Registro: cercano", rendered)
        self.assertIn("Energía: media", rendered)
        self.assertIn("Ritmo: normal", rendered)
        self.assertIn("Expresiones: claro que sí", rendered)
