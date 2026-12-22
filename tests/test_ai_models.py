from asistente_voz.config import AssistantConfig, load_config
from asistente_voz.deepseek_client import DeepSeekClient


def test_retired_groq_model_is_migrated(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"ai_provider":"groq","ai_model":"llama-3.1-8b-instant"}', encoding="utf-8")
    config = load_config(path)
    assert config.ai_model == "openai/gpt-oss-20b"


def test_retired_groq_model_is_migrated_at_runtime():
    config = AssistantConfig(ai_provider="groq", ai_model="llama-3.3-70b-versatile")
    assert DeepSeekClient(config).get_active_model() == "openai/gpt-oss-20b"
