import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from asistente_voz.gui import AssistantApp


class StartupChecksTests(unittest.TestCase):
    def make_app(self):
        app = AssistantApp.__new__(AssistantApp)
        app.config = SimpleNamespace(ai_enabled=True, ai_provider="groq", gemini_api_key="")
        app.ai_client = Mock()
        app.ai_client.has_api_key.return_value = True
        app.elevenlabs_api_key_var = Mock()
        app.elevenlabs_api_key_var.get.return_value = "configured"
        app.fish_api_key_var = Mock()
        app.fish_api_key_var.get.return_value = "configured"
        app.ai_status_var, app.elevenlabs_status_var = Mock(), Mock()
        app.fish_status_var, app.gemini_voice_status_var = Mock(), Mock()
        app._on_test_ai = Mock()
        app._test_elevenlabs_connection = Mock()
        app._test_fish_connection = Mock()
        return app

    def test_configured_services_checked(self):
        app = self.make_app()
        app._check_configured_apis_on_startup()
        app._on_test_ai.assert_called_once()
        app._test_elevenlabs_connection.assert_called_once()
        app._test_fish_connection.assert_called_once()

    def test_missing_keys_do_not_make_requests(self):
        app = self.make_app()
        app.ai_client.has_api_key.return_value = False
        app.elevenlabs_api_key_var.get.return_value = ""
        app.fish_api_key_var.get.return_value = ""
        app._check_configured_apis_on_startup()
        app._on_test_ai.assert_not_called()
        app._test_elevenlabs_connection.assert_not_called()
        app._test_fish_connection.assert_not_called()
