from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from asistente_voz.automation_hub import UserProfileStore
from asistente_voz.config import AssistantConfig, get_active_voice_profile
from asistente_voz.deepseek_client import (
    DeepSeekClient,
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

    def test_get_active_voice_profile_matching_and_optional_keys(self) -> None:
        p1 = {
            "name": "Energetic Host",
            "audio": r"C:\Voices\host.wav",
            "style": "Voz rápida y entusiasta.",
            "voice_id": "el_123",
            "attitude_summary": "Habla con energía y humor ligero.",
            "register": "cercano",
            "energy": "high",
            "pace": "fast",
            "catchphrases": "vamos allá, ojo al dato",
            "tts_style_tag": "excited",
        }
        p2 = {
            "name": "Calm Reader",
            "audio": r"C:\Voices\calm.wav",
            "voice_id": "el_456",
            "style": "Pausado y sereno.",
        }
        cfg_by_name = AssistantConfig(
            voice_profile_name="energetic host",
            voice_profiles=[p1, p2],
        )
        matched_name = get_active_voice_profile(cfg_by_name)
        self.assertEqual(matched_name["name"], "Energetic Host")
        self.assertEqual(matched_name["attitude_summary"], "Habla con energía y humor ligero.")
        self.assertEqual(matched_name["tts_style_tag"], "excited")

        cfg_by_audio = AssistantConfig(
            local_voice_audio=r"c:/voices/calm.wav",
            voice_profiles=[p1, p2],
        )
        self.assertEqual(get_active_voice_profile(cfg_by_audio)["name"], "Calm Reader")

        cfg_by_vid = AssistantConfig(
            elevenlabs_voice_id="el_123",
            voice_profiles=[p1, p2],
        )
        self.assertEqual(get_active_voice_profile(cfg_by_vid)["name"], "Energetic Host")

        cfg_none = AssistantConfig(
            voice_profile_name="Missing",
            voice_profiles=[p1, p2],
        )
        self.assertEqual(get_active_voice_profile(cfg_none), {})

    def test_voice_attitude_priority_and_catchphrases(self) -> None:
        full = build_personality_prompt(
            "Jarvis",
            voice_style="Sarcástico, ágil y con mucha chispa.",
            voice_attitude="Responde con humor ácido y energía alta.",
            voice_catchphrases="bueno bueno, ojo al dato",
            compact=False,
        )
        self.assertIn("Prioridad de actitud de voz", full)
        self.assertIn("Responde con humor ácido y energía alta.", full)
        self.assertIn("bueno bueno, ojo al dato", full)
        self.assertIn("actions", full)
        self.assertIn("sin markdown", full.lower())

        compact = build_personality_prompt(
            "Jarvis",
            voice_style="Sarcástico, ágil y con mucha chispa.",
            voice_attitude="Responde con humor ácido y energía alta.",
            voice_catchphrases="bueno bueno, ojo al dato",
            compact=True,
        )
        self.assertIn("Prioriza la actitud del perfil de voz", compact)
        self.assertNotIn("Tono claro, natural y sobrio.", compact)
        self.assertIn("Responde con humor ácido y energía alta.", compact)
        self.assertIn("bueno bueno, ojo al dato", compact)
        self.assertIn("actions", compact)

    def test_compact_mode_prefers_attitude_and_trims_at_sentence_boundary(self) -> None:
        long_style = (
            "Primera frase bastante larga con detalles sobre la cadencia, el ritmo y la expresividad del hablante. "
            "Segunda frase que describe cómo sube la entonación en preguntas y mantiene un aire muy cercano. "
            "Tercera frase que debería conservarse entera porque entra dentro del límite razonable de compacto. "
            "Cuarta frase adicional muy extensa para forzar el recorte inteligente en límite de oración sin cortar palabras."
        )
        # Prefer attitude_summary when provided
        with_attitude = build_personality_prompt(
            "Jarvis",
            voice_style=long_style,
            voice_attitude="Actitud breve, directa y chispeante.",
            compact=True,
        )
        self.assertIn("Actitud breve, directa y chispeante.", with_attitude)
        self.assertNotIn("Primera frase bastante larga", with_attitude)

        # Without attitude_summary, trim cleanly at sentence boundary up to ~360 chars
        without_attitude = build_personality_prompt(
            "Jarvis",
            voice_style=long_style,
            compact=True,
        )
        persona_line = next(
            line for line in without_attitude.splitlines() if line.startswith("Actitud y estilo de voz:")
        )
        content = persona_line.split(": ", 1)[1]
        self.assertGreater(len(content), 200)
        self.assertLessEqual(len(content), 360)
        self.assertTrue(content.endswith("."), content)

    def test_register_falls_back_to_voice_register_and_memory_overrides(self) -> None:
        inferred = build_personality_prompt(
            "Jarvis",
            voice_register="cercano",
            light_memory={},
            compact=True,
        )
        self.assertIn("Registro cercano", inferred)

        overridden = build_personality_prompt(
            "Jarvis",
            voice_register="cercano",
            light_memory={"preferred_register": "formal"},
            compact=True,
        )
        self.assertIn("Registro formal", overridden)
        self.assertNotIn("Registro cercano", overridden)

    def test_ask_text_simple_and_stream_reply_propagate_voice_attitude(self) -> None:
        from unittest.mock import patch

        cfg = AssistantConfig(
            assistant_name="Jarvis",
            ai_enabled=True,
            ai_provider="groq",
            ai_api_key="test-key",
            voice_profile_name="Chispa",
            voice_style="Ágil y juguetón.",
            voice_profiles=[
                {
                    "name": "Chispa",
                    "style": "Ágil y juguetón.",
                    "attitude_summary": "Tono bromista, enérgico y sin rigidez.",
                    "register": "cercano",
                    "catchphrases": "qué tal crack",
                }
            ],
        )
        client = DeepSeekClient(cfg)

        captured_simple: dict[str, object] = {}

        def fake_post(payload: dict, api_key: str, endpoint_url=None):
            captured_simple["messages"] = payload["messages"]
            return {"choices": [{"message": {"content": "Hola!"}}]}

        with patch.object(client, "_post_chat_with_retry", side_effect=fake_post):
            ok, reply = client.ask_text_simple("Hola")
        self.assertTrue(ok)
        self.assertEqual(reply, "Hola!")
        sys_msg = captured_simple["messages"][0]["content"]  # type: ignore[index]
        self.assertIn("Tono bromista, enérgico y sin rigidez.", sys_msg)
        self.assertIn("qué tal crack", sys_msg)
        self.assertIn("cercano", sys_msg.lower())

        captured_stream: dict[str, object] = {}

        def fake_stream(url, payload, **kwargs):
            captured_stream["messages"] = payload["messages"]
            yield "Hola "
            yield "mundo"

        with patch("asistente_voz.deepseek_client.stream_openai_compat_chat", side_effect=fake_stream):
            chunks = list(client.stream_reply("Hola"))
        self.assertEqual("".join(chunks), "Hola mundo")
        stream_sys = captured_stream["messages"][0]["content"]  # type: ignore[index]
        self.assertIn("Tono bromista, enérgico y sin rigidez.", stream_sys)
        self.assertIn("qué tal crack", stream_sys)
        self.assertIn("cercano", stream_sys.lower())


if __name__ == "__main__":
    unittest.main()
