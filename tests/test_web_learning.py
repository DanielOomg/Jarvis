import tempfile
import unittest
from unittest.mock import patch

from asistente_voz.brain import CommandBrain
from asistente_voz.config import AssistantConfig
from asistente_voz.memory_store import JarvisMemoryStore


class WebLearningTests(unittest.TestCase):
    def test_learning_refresh_and_forget(self):
        sources = [{"title": "Marte", "text": "Un planeta.", "url": "https://es.wikipedia.org/wiki/Marte"}]
        with tempfile.TemporaryDirectory() as directory:
            store = JarvisMemoryStore(directory)
            brain = CommandBrain(AssistantConfig(), memory_store=store)
            with patch("asistente_voz.brain.search_references", return_value=sources):
                self.assertTrue(brain.handle("investiga y aprende sobre Marte").ok)
            self.assertEqual(len(store.get_web_knowledge("háblame de Marte")), 1)
            self.assertTrue(brain.handle("explica lo aprendido sobre Marte").ok)
            self.assertTrue(brain.handle("olvida lo aprendido sobre Marte").ok)
            self.assertFalse(store.get_web_knowledge())

    def test_refresh_does_not_restore_deleted_topic(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JarvisMemoryStore(directory)
            sources = [{"title": "Marte", "text": "Planeta", "url": "https://es.wikipedia.org/wiki/Marte"}]
            store.save_web_knowledge("Marte", sources)
            date = store.get_web_knowledge()[0]["updated_at"]
            store.forget_web_knowledge("Marte")
            store.refresh_web_knowledge("Marte", date, sources)
            self.assertFalse(store.get_web_knowledge())
