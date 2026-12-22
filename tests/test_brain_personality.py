from __future__ import annotations

import tempfile
import unittest
from unittest.mock import MagicMock

from asistente_voz.brain import CommandBrain
from asistente_voz.config import AssistantConfig
from asistente_voz.memory_store import JarvisMemoryStore
from asistente_voz.models import ActionResult


class TestBrainPersonalityAndLightMemory(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.config = AssistantConfig(assistant_name="Jarvis")
        self.memory_store = JarvisMemoryStore(self._tmpdir.name)
        self.browser_controller = MagicMock()
        self.browser_controller.search_web.return_value = ActionResult(
            True, "Buscando...", "web_search"
        )
        self.system_controller = MagicMock()
        self.system_controller.execute.return_value = ActionResult(
            True, "Son las 12:00.", "system_time"
        )
        self.brain = CommandBrain(
            self.config,
            browser_controller=self.browser_controller,
            system_controller=self.system_controller,
            memory_store=self.memory_store,
        )

    def test_set_user_nickname_natural_phrases(self) -> None:
        for phrase, expected in (
            ("llámame Alex", "Alex"),
            ("puedes llamarme Dani", "Dani"),
            ("dime Sam", "Sam"),
            ("mi apodo es Leo", "Leo"),
            ("quiero que me llames Nico", "Nico"),
        ):
            with self.subTest(phrase=phrase):
                res = self.brain.handle(phrase)
                self.assertTrue(res.ok)
                self.assertEqual(res.action, "set_nickname")
                self.assertIn(expected, res.message)
                self.assertEqual(
                    self.memory_store.get_light_memory()["user_nickname"], expected
                )

    def test_dime_commands_do_not_hijack_nickname(self) -> None:
        for phrase in (
            "dime la hora",
            "dime qué tiempo hace",
            "dime mis notas",
            "dime un chiste",
            "dime tu memoria",
            "dime por favor",
            "dime algo curioso",
        ):
            with self.subTest(phrase=phrase):
                intent = self.brain.parse_intent(phrase)
                self.assertNotEqual(intent.kind, "set_nickname")

        self.assertEqual(self.memory_store.get_light_memory()["user_nickname"], "")
        time_intent = self.brain.parse_intent("dime la hora")
        self.assertEqual(time_intent.kind, "system_control")
        self.assertEqual(time_intent.target, "time")

    def test_set_preferred_register(self) -> None:
        cases = [
            ("háblame más directo", "directo"),
            ("háblame de forma formal", "formal"),
            ("háblame más cercano", "cercano"),
            ("cambia tu tono a neutro", "neutro"),
            ("háblame breve", "directo"),
            ("cambia tu estilo a profesional", "formal"),
        ]
        for phrase, expected in cases:
            with self.subTest(phrase=phrase):
                res = self.brain.handle(phrase)
                self.assertTrue(res.ok)
                self.assertEqual(res.action, "set_register")
                self.assertIn(expected, res.message)
                self.assertEqual(
                    self.memory_store.get_light_memory()["preferred_register"],
                    expected,
                )

    def test_passive_topic_recording_respects_defer_and_commit(self) -> None:
        res, commit = self.brain.prepare_turn(
            "estoy haciendo un bot en Python para automatizar tareas"
        )
        self.assertTrue(res.ok)
        # Antes de commit() no debe haberse persistido aún
        self.assertEqual(self.memory_store.get_light_memory()["recurring_topics"], [])

        commit()
        topics = self.memory_store.get_light_memory()["recurring_topics"]
        self.assertGreaterEqual(len(topics), 1)
        self.assertIn("bot en Python", topics[0]["topic"])

        # En búsqueda web también registra el tema limpio tras commit
        self.brain.handle("busca tutoriales de Rust en Google")
        topics_after = self.memory_store.get_light_memory()["recurring_topics"]
        topic_texts = [t["topic"].lower() for t in topics_after]
        self.assertTrue(any("rust" in t for t in topic_texts), topic_texts)

    def test_passive_topic_ignores_greetings_and_short_commands(self) -> None:
        self.brain.handle("hola")
        self.brain.handle("gracias")
        self.brain.handle("ok")
        self.brain.handle("qué hora es")
        self.assertEqual(self.memory_store.get_light_memory()["recurring_topics"], [])

    def test_recall_and_forget_include_light_memory(self) -> None:
        self.memory_store.set_user_nickname("Alex")
        self.memory_store.set_preferred_register("directo")
        self.memory_store.set_nickname("mi hermano", "Nico")
        self.memory_store.record_recurring_topic("programación en Python")

        recall = self.brain.handle("qué recuerdas")
        self.assertTrue(recall.ok)
        self.assertIn("Alex", recall.message)
        self.assertIn("directo", recall.message)
        self.assertIn("mi hermano", recall.message)
        self.assertIn("Nico", recall.message)
        self.assertIn("programación en Python", recall.message)

        forget_nick = self.brain.handle("olvida Alex")
        self.assertTrue(forget_nick.ok)
        self.assertTrue(forget_nick.details.get("removed_light"))
        self.assertEqual(self.memory_store.get_light_memory()["user_nickname"], "")

        forget_topic = self.brain.handle("olvida programación en Python")
        self.assertTrue(forget_topic.ok)
        self.assertEqual(self.memory_store.get_light_memory()["recurring_topics"], [])

    def test_local_smalltalk_uses_nickname_naturally(self) -> None:
        res_plain = self.brain.handle("hola")
        self.assertTrue(res_plain.ok)
        self.assertIn("Jarvis", res_plain.message)

        self.memory_store.set_user_nickname("Alex")
        res_nick = self.brain.handle("hola")
        self.assertTrue(res_nick.ok)
        self.assertIn("Alex", res_nick.message)

    def test_call_gemini_passes_active_voice_profile_attitude(self) -> None:
        from unittest.mock import patch

        self.config.gemini_api_key = "fake-gem-key"
        self.config.voice_profile_name = "Pirata"
        self.config.voice_profiles = [
            {
                "name": "Pirata",
                "style": "Voz ronca y divertida.",
                "attitude_summary": "Alegre, teatral y directa.",
                "register": "cercano",
                "catchphrases": "al abordaje",
            }
        ]
        captured: dict[str, str] = {}

        def fake_build_prompt(**kwargs):
            captured.update({k: str(v) for k, v in kwargs.items()})
            return "sys-prompt"

        with (
            patch("asistente_voz.brain.build_personality_prompt", side_effect=fake_build_prompt),
            patch("asistente_voz.brain.urllib.request.urlopen", side_effect=OSError("no net")),
        ):
            self.brain._call_gemini("hola")

        self.assertEqual(captured.get("voice_attitude"), "Alegre, teatral y directa.")
        self.assertEqual(captured.get("voice_register"), "cercano")
        self.assertEqual(captured.get("voice_catchphrases"), "al abordaje")
        self.assertEqual(captured.get("voice_style"), "Voz ronca y divertida.")


if __name__ == "__main__":
    unittest.main()
