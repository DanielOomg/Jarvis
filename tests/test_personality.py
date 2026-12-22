from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from asistente_voz.automation_hub import UserProfileStore
from asistente_voz.deepseek_client import (
    _SUPPORTED_KINDS,
    _build_local_system_prompt,
    _build_system_prompt,
    _compact_local_context,
)
from asistente_voz.personality import (
    VALID_REGISTERS,
    build_light_memory_rules,
    build_personality_prompt,
    build_stance_and_boundaries_rules,
    build_voice_register_rules,
    format_natural_greeting,
    normalize_register,
)


class PersonalityModuleTests(unittest.TestCase):
    def test_normalize_register_valid_and_synonyms(self) -> None:
        self.assertEqual(VALID_REGISTERS, ("cercano", "directo", "neutro", "formal"))
        self.assertEqual(normalize_register("cercano"), "cercano")
        self.assertEqual(normalize_register("Informal"), "cercano")
        self.assertEqual(normalize_register("  breve "), "directo")
        self.assertEqual(normalize_register("serio"), "formal")
        self.assertEqual(normalize_register("profesional"), "formal")
        self.assertEqual(normalize_register("cálido"), "cercano")
        self.assertEqual(normalize_register("al grano"), "directo")
        self.assertEqual(normalize_register("equilibrado"), "neutro")
        self.assertEqual(normalize_register("inventado"), "")
        self.assertEqual(normalize_register(""), "")

    def test_voice_register_rules_include_anti_fake_and_style(self) -> None:
        rules = build_voice_register_rules(register="directo", voice_style="tranquilo y preciso")
        self.assertIn("1 a 3 frases", rules)
        self.assertIn("sin markdown", rules.lower())
        self.assertIn("directo al grano", rules.lower())
        self.assertIn("entusiasmo falso", rules.lower())
        self.assertIn("tranquilo y preciso", rules)

    def test_stance_and_boundaries_rules(self) -> None:
        rules = build_stance_and_boundaries_rules()
        self.assertIn("honesto", rules.lower())
        self.assertIn("actions", rules)
        self.assertIn("arriesgada", rules.lower())
        self.assertIn("sin sermones", rules.lower())

    def test_light_memory_rules_empty_and_populated(self) -> None:
        self.assertEqual(build_light_memory_rules(None), "")
        self.assertEqual(build_light_memory_rules({}), "")
        self.assertEqual(
            build_light_memory_rules({"user_nickname": "", "nicknames": {}, "recurring_topics": []}),
            "",
        )

        rules = build_light_memory_rules(
            {
                "user_nickname": "Alex",
                "nicknames": {
                    "mi hermano": {"alias": "mi hermano", "target": "Nico"},
                    "el jefe": "Carlos",
                },
                "recurring_topics": ["Python", {"topic": "música"}],
            }
        )
        self.assertIn("Alex", rules)
        self.assertIn('"mi hermano" -> Nico', rules)
        self.assertIn('"el jefe" -> Carlos', rules)
        self.assertIn("Python", rules)
        self.assertIn("música", rules)
        self.assertIn("no lo repitas en cada frase", rules.lower())

    def test_build_personality_prompt_full_vs_compact(self) -> None:
        mem = {
            "user_nickname": "Alex",
            "preferred_register": "directo",
            "nicknames": {"mi hermano": {"alias": "mi hermano", "target": "Nico"}},
            "recurring_topics": ["Python", "guitarra"],
        }
        full = build_personality_prompt("Jarvis", voice_style="sereno", light_memory=mem, compact=False)
        compact = build_personality_prompt("Jarvis", voice_style="sereno", light_memory=mem, compact=True)

        for prompt in (full, compact):
            self.assertIn("Jarvis", prompt)
            self.assertIn("Alex", prompt)
            self.assertIn("Nico", prompt)
            self.assertIn("Python", prompt)
            self.assertIn("directo", prompt.lower())
            self.assertIn("actions", prompt)
            self.assertIn("sereno", prompt)

        self.assertLess(len(compact), len(full))

    def test_format_natural_greeting(self) -> None:
        with_nick = format_natural_greeting("Jarvis", "Alex")
        without_nick = format_natural_greeting("Jarvis", "")
        self.assertIn("Alex", with_nick)
        self.assertIn("Jarvis", without_nick)
        self.assertNotIn("!", with_nick)
        self.assertNotIn("!", without_nick)

    def test_system_prompts_preserve_json_and_supported_kinds(self) -> None:
        mem = {
            "user_nickname": "Alex",
            "preferred_register": "formal",
            "recurring_topics": ["finanzas"],
        }
        cloud_prompt = _build_system_prompt("Jarvis", voice_style="sobrio", light_memory=mem)
        self.assertIn("json", cloud_prompt.lower())
        for kind in _SUPPORTED_KINDS:
            self.assertIn(kind, cloud_prompt)
        self.assertIn("Alex", cloud_prompt)
        self.assertIn("finanzas", cloud_prompt)
        self.assertIn("sobrio", cloud_prompt)
        self.assertIn("usted", cloud_prompt.lower())

        local_prompt = _build_local_system_prompt("Jarvis", voice_style="sobrio", light_memory=mem)
        self.assertIn("JSON", local_prompt)
        self.assertIn("Alex", local_prompt)
        self.assertIn("finanzas", local_prompt)
        self.assertIn("sobrio", local_prompt)
        self.assertLess(len(local_prompt), len(cloud_prompt))

    def test_compact_local_context_preserves_memory_and_light_memory(self) -> None:
        ctx = {
            "active_browser": "chrome",
            "memory_facts": [f"old-{i}" for i in range(10)],
            "memory": {
                "remembered_facts": [f"fact-{i}" for i in range(10)],
                "light_memory": {
                    "user_nickname": "Alex",
                    "preferred_register": "cercano",
                    "nicknames": {f"k{i}": {"alias": f"k{i}", "target": f"v{i}"} for i in range(7)},
                    "recurring_topics": [f"topic-{i}" for i in range(7)],
                },
            },
            "user_profile": "x" * 500,
        }
        compact = _compact_local_context(ctx)
        self.assertEqual(compact["active_browser"], "chrome")
        self.assertEqual(len(compact["memory_facts"]), 8)
        self.assertEqual(len(compact["memory"]["remembered_facts"]), 6)
        self.assertEqual(compact["memory"]["light_memory"]["user_nickname"], "Alex")
        self.assertEqual(compact["memory"]["light_memory"]["preferred_register"], "cercano")
        self.assertEqual(len(compact["memory"]["light_memory"]["nicknames"]), 5)
        self.assertEqual(len(compact["memory"]["light_memory"]["recurring_topics"]), 5)
        self.assertEqual(len(compact["user_profile"]), 300)

    def test_default_user_md_template_detected_as_empty(self) -> None:
        template_path = Path(r"c:\Users\Usuario\Desktop\Jarvis\packaging\defaults\data\USER.md")
        with tempfile.TemporaryDirectory() as tmp:
            store = UserProfileStore(tmp)
            shutil.copy2(template_path, store.file_path)
            self.assertEqual(store.get_prompt_context(), "")


if __name__ == "__main__":
    unittest.main()
