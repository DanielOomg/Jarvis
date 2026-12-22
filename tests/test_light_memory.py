from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from asistente_voz.memory_store import JarvisMemoryStore


class LightMemoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)
        self.store = JarvisMemoryStore(self.base_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_backwards_compatibility_without_light_memory_field(self) -> None:
        legacy_payload = {
            "learned_phrases": {
                "modo trabajo": {
                    "trigger": "modo trabajo",
                    "command": "abre vs code",
                    "uses": 2,
                    "updated_at": "2025-01-01T10:00:00",
                }
            },
            "facts": [{"id": 1, "text": "Me gusta el cafe", "created_at": "2025-01-01T10:00:00"}],
            "preferences": {"theme": "dark"},
            "web_knowledge": {},
        }
        (self.base_dir / "jarvis_memory.json").write_text(
            json.dumps(legacy_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        light = self.store.get_light_memory()
        self.assertEqual(
            light,
            {
                "user_nickname": "",
                "nicknames": {},
                "recurring_topics": [],
                "preferred_register": "",
            },
        )
        summary = self.store.get_summary()
        self.assertEqual(summary["phrases_count"], 1)
        self.assertEqual(summary["facts_count"], 1)
        self.assertEqual(summary["light_memory"], light)

        ctx = self.store.get_prompt_context()
        self.assertNotIn("light_memory", ctx)

    def test_user_nickname_clean_truncate_and_clear(self) -> None:
        saved = self.store.set_user_nickname("  Alex   Perez  ")
        self.assertEqual(saved, "Alex Perez")
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "Alex Perez")

        long_name = "A" * 60
        saved_long = self.store.set_user_nickname(long_name)
        self.assertEqual(len(saved_long), 40)
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "A" * 40)

        cleared = self.store.set_user_nickname("   ")
        self.assertEqual(cleared, "")
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "")

    def test_nicknames_crud_and_max_cap_drops_oldest(self) -> None:
        self.assertFalse(self.store.set_nickname("", "Nico"))
        self.assertFalse(self.store.set_nickname("mi hermano", ""))

        for i in range(1, 11):
            self.assertTrue(self.store.set_nickname(f"alias {i}", f"Persona {i}"))

        nicks = self.store.get_light_memory()["nicknames"]
        self.assertEqual(len(nicks), 8)
        self.assertNotIn("alias 1", nicks)
        self.assertNotIn("alias 2", nicks)
        for i in range(3, 11):
            self.assertEqual(nicks[f"alias {i}"]["target"], f"Persona {i}")

        # Verify get_light_memory returns a deep copy
        nicks["alias 3"]["target"] = "MUTADO"
        self.assertEqual(
            self.store.get_light_memory()["nicknames"]["alias 3"]["target"],
            "Persona 3",
        )

    def test_recurring_topics_increment_sort_and_cap(self) -> None:
        self.assertEqual(self.store.record_recurring_topic("   "), {})

        long_topic = "Desarrollo de " + ("Python " * 12)
        entry = self.store.record_recurring_topic(long_topic)
        self.assertLessEqual(len(entry["topic"]), 60)
        self.assertEqual(entry["count"], 1)

        # Fresh store for clean sorting assertions
        self.store.clear_all()
        for i in range(1, 10):
            self.store.record_recurring_topic(f"Tema {i}")
        # Increment Tema 2 twice and Tema 5 once
        self.store.record_recurring_topic("tema 2")
        self.store.record_recurring_topic("TEMA 2")
        self.store.record_recurring_topic("Tema 5")

        topics = self.store.get_light_memory()["recurring_topics"]
        self.assertEqual(len(topics), 8)
        self.assertEqual(topics[0]["topic"].lower(), "tema 2")
        self.assertEqual(topics[0]["count"], 3)
        self.assertEqual(topics[1]["topic"].lower(), "tema 5")
        self.assertEqual(topics[1]["count"], 2)

    def test_preferred_register_and_synonyms(self) -> None:
        self.assertEqual(self.store.set_preferred_register("informal"), "cercano")
        self.assertEqual(self.store.get_light_memory()["preferred_register"], "cercano")

        self.assertEqual(self.store.set_preferred_register("breve"), "directo")
        self.assertEqual(self.store.set_preferred_register("serio"), "formal")
        self.assertEqual(self.store.set_preferred_register("profesional"), "formal")
        self.assertEqual(self.store.set_preferred_register("neutro"), "neutro")

        # Invalid value does not overwrite existing valid register
        self.assertEqual(self.store.set_preferred_register("inventado"), "")
        self.assertEqual(self.store.get_light_memory()["preferred_register"], "neutro")

        # Empty string clears
        self.assertEqual(self.store.set_preferred_register(""), "")
        self.assertEqual(self.store.get_light_memory()["preferred_register"], "")

    def test_forget_light_memory(self) -> None:
        self.store.set_user_nickname("Alex")
        self.store.set_nickname("mi hermano", "Nico")
        self.store.record_recurring_topic("Python")
        self.store.record_recurring_topic("Musica")
        self.store.set_preferred_register("directo")

        self.assertFalse(self.store.forget_light_memory(""))
        self.assertFalse(self.store.forget_light_memory("inexistente"))

        self.assertTrue(self.store.forget_light_memory("apodo"))
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "")

        self.assertTrue(self.store.forget_light_memory("Nico"))
        self.assertEqual(self.store.get_light_memory()["nicknames"], {})

        self.assertTrue(self.store.forget_light_memory("python"))
        remaining_topics = [t["topic"] for t in self.store.get_light_memory()["recurring_topics"]]
        self.assertEqual(remaining_topics, ["Musica"])

        self.assertTrue(self.store.forget_light_memory("registro"))
        self.assertEqual(self.store.get_light_memory()["preferred_register"], "")

    def test_defer_changes_and_apply_changes(self) -> None:
        with self.store.defer_changes() as ops:
            self.store.set_user_nickname("Sam")
            self.store.set_nickname("mi profe", "Laura")
            self.store.record_recurring_topic("Astronomia")
            self.store.set_preferred_register("informal")
            # Visible inside deferred context
            self.assertEqual(self.store.get_light_memory()["user_nickname"], "Sam")

        # Not yet persisted outside deferred context
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "")
        self.assertEqual(self.store.get_light_memory()["preferred_register"], "")
        self.assertEqual(len(ops), 4)

        self.store.apply_changes(ops)
        light = self.store.get_light_memory()
        self.assertEqual(light["user_nickname"], "Sam")
        self.assertEqual(light["preferred_register"], "cercano")
        self.assertEqual(light["nicknames"]["mi profe"]["target"], "Laura")
        self.assertEqual(light["recurring_topics"][0]["topic"], "Astronomia")

    def test_prompt_context_compaction_and_summary(self) -> None:
        self.store.set_user_nickname("Alex")
        self.store.set_preferred_register("cercano")
        for i in range(1, 7):
            self.store.set_nickname(f"alias {i}", f"Target {i}")
        for i in range(1, 5):
            self.store.record_recurring_topic(f"Unico {i}")

        ctx = self.store.get_prompt_context()
        lm = ctx["light_memory"]
        self.assertEqual(lm["user_nickname"], "Alex")
        self.assertEqual(lm["preferred_register"], "cercano")
        self.assertLessEqual(len(lm["nicknames"]), 5)
        # No topic has count >= 2, so at most 3 most recent
        self.assertEqual(len(lm["recurring_topics"]), 3)
        self.assertTrue(all(isinstance(t, str) for t in lm["recurring_topics"]))

        # Now add topics with count >= 2
        for i in range(1, 7):
            self.store.record_recurring_topic(f"Frecuente {i}")
            self.store.record_recurring_topic(f"Frecuente {i}")

        ctx2 = self.store.get_prompt_context()
        lm2 = ctx2["light_memory"]
        self.assertEqual(len(lm2["recurring_topics"]), 5)
        self.assertTrue(all(t.startswith("Frecuente") for t in lm2["recurring_topics"]))

        summary = self.store.get_summary()
        self.assertIn("light_memory", summary)
        self.assertEqual(summary["light_memory"]["user_nickname"], "Alex")
        summary["light_memory"]["user_nickname"] = "MUTADO"
        self.assertEqual(self.store.get_light_memory()["user_nickname"], "Alex")

    def test_default_packaged_json_includes_light_memory(self) -> None:
        default_json = (
            Path(__file__).resolve().parents[1]
            / "packaging"
            / "defaults"
            / "data"
            / "jarvis_memory.json"
        )
        data = json.loads(default_json.read_text(encoding="utf-8"))
        self.assertIn("light_memory", data)
        self.assertEqual(
            data["light_memory"],
            {
                "user_nickname": "",
                "nicknames": {},
                "recurring_topics": [],
                "preferred_register": "",
            },
        )


if __name__ == "__main__":
    unittest.main()
