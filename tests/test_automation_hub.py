from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

from asistente_voz.automation_hub import (
    AutomationHub,
    QuickNotesStore,
    ScheduledTaskStore,
    SkillStore,
    TaskScheduler,
    UserProfileStore,
)
from asistente_voz.brain import CommandBrain
from asistente_voz.config import AssistantConfig
from asistente_voz.memory_store import JarvisMemoryStore


class TestAutomationHubStores(unittest.TestCase):
    def test_user_profile_store_template_and_prompt_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = UserProfileStore(tmpdir)
            initial = store.load()
            self.assertIn("## Quién soy", initial)
            self.assertIn("## Cómo quiero que me hable Jarvis", initial)
            self.assertIn("## Proyectos y prioridades", initial)
            self.assertIn("## Notas importantes", initial)
            # La plantilla vacía con solo comentarios no debe inyectarse al prompt
            self.assertEqual(store.get_prompt_context(), "")

            store.save(
                "## Quién soy\nSoy Daniel, ingeniero de software.\n\n"
                "## Cómo quiero que me hable Jarvis\nRespuestas breves y directas.\n"
            )
            ctx = store.get_prompt_context(max_chars=80)
            self.assertIn("Daniel", ctx)
            self.assertLessEqual(len(ctx), 80)

    def test_skill_store_defaults_crud_and_matching(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = SkillStore(tmpdir)
            defaults = store.list_skills()
            self.assertEqual(len(defaults), 2)
            slugs = {s.slug for s in defaults}
            self.assertEqual(slugs, {"modo-trabajo", "resumen-del-dia"})

            created = store.save_skill(
                name="Pausa Café",
                description="Anota una pausa y da la hora",
                triggers=["pausa café", "descanso rápido"],
                steps=["dame la hora", "anota pausa de café"],
                enabled=True,
            )
            self.assertEqual(created.slug, "pausa-cafe")

            # Coincidencia insensible a acentos y prefijos explícitos
            self.assertEqual(store.match_skill("ejecuta pausa cafe").slug, "pausa-cafe")
            self.assertEqual(store.match_skill("activa la skill pausa café").slug, "pausa-cafe")
            self.assertEqual(store.match_skill("usa la skill Pausa Cafe").slug, "pausa-cafe")
            self.assertEqual(store.match_skill("descanso rapido").slug, "pausa-cafe")

            # Deshabilitada no debe coincidir
            store.toggle_skill("pausa-cafe", False)
            self.assertIsNone(store.match_skill("ejecuta pausa cafe"))

            self.assertTrue(store.delete_skill("pausa-cafe"))
            self.assertIsNone(store.get_skill("pausa-cafe"))

    def test_scheduled_tasks_and_scheduler_trigger_once_per_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ScheduledTaskStore(tmpdir)
            defaults = store.list_tasks()
            self.assertEqual(len(defaults), 1)
            self.assertEqual(defaults[0].time_hhmm, "08:00")
            self.assertFalse(defaults[0].enabled)

            task = store.add_task("Chequeo tarde", "15:30", "dame mi resumen", enabled=True)
            triggered: list[str] = []
            scheduler = TaskScheduler(store, on_trigger=lambda t: triggered.append(t.id), interval_s=0.05)

            now_match = datetime(2026, 12, 20, 15, 30, 0)
            ran_first = scheduler.check_now(now_match)
            self.assertEqual([t.id for t in ran_first], [task.id])
            self.assertEqual(triggered, [task.id])

            # Misma fecha y hora no vuelve a disparar
            ran_second = scheduler.check_now(now_match)
            self.assertEqual(ran_second, [])
            self.assertEqual(triggered, [task.id])

            # Arrancar y detener el hilo daemon limpiamente
            scheduler.start()
            self.assertTrue(scheduler.is_running())
            scheduler.stop()
            self.assertFalse(scheduler.is_running())

            self.assertTrue(store.delete_task(task.id))

    def test_quick_notes_and_daily_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            hub = AutomationHub(tmpdir)
            n1 = hub.notes.add_note("Revisar PR")
            n2 = hub.notes.add_note("Comprar café")
            n3 = hub.notes.add_note("Llamar al cliente")
            n4 = hub.notes.add_note("Enviar reporte")
            self.assertEqual(len(hub.notes.list_notes()), 4)

            hub.tasks.add_task("Standup", "09:30", "resumen del día", enabled=True)
            summary = hub.build_daily_summary(now=datetime(2026, 12, 20, 9, 0, 0))
            self.assertEqual(summary["greeting"], "Buenos días")
            self.assertEqual(summary["active_tasks_count"], 1)
            self.assertEqual(summary["next_task"]["name"], "Standup")
            self.assertEqual(len(summary["recent_notes"]), 3)
            self.assertIn("Buenos días", summary["spoken_text"])
            self.assertIn("Standup", summary["spoken_text"])

            self.assertTrue(hub.notes.delete_note(n1["id"]))
            self.assertTrue(hub.notes.delete_note(n2["id"]))
            self.assertTrue(hub.notes.delete_note(n3["id"]))
            self.assertTrue(hub.notes.delete_note(n4["id"]))
            self.assertEqual(hub.notes.list_notes(), [])


class TestBrainAutomationIntegration(unittest.TestCase):
    def _make_brain(self, tmpdir: str) -> CommandBrain:
        cfg = AssistantConfig(ai_enabled=False)
        mem = JarvisMemoryStore(tmpdir)
        hub = AutomationHub(tmpdir)
        return CommandBrain(
            cfg,
            memory_store=mem,
            automation_hub=hub,
        )

    def test_brain_summary_notes_skills_and_user_profile_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            brain = self._make_brain(tmpdir)
            brain.automation_hub.profile.save("## Quién soy\nSoy Daniel.\n")

            ctx = brain.get_context_summary("hola")
            self.assertIn("Daniel", ctx["user_profile"])

            res_add = brain.handle("anota revisar pruebas unitarias")
            self.assertTrue(res_add.ok)
            self.assertEqual(res_add.action, "add_note")

            res_list = brain.handle("mis notas")
            self.assertTrue(res_list.ok)
            self.assertIn("revisar pruebas unitarias", res_list.message)

            res_summary = brain.handle("dame mi resumen")
            self.assertTrue(res_summary.ok)
            self.assertEqual(res_summary.action, "daily_summary")
            self.assertIn("revisar pruebas unitarias", res_summary.message)

            res_skills = brain.handle("qué rutinas tengo")
            self.assertTrue(res_skills.ok)
            self.assertEqual(res_skills.action, "list_skills")
            self.assertIn("Modo trabajo", res_skills.message)

            # Ejecuta la skill por defecto "Resumen del día" via trigger directo
            res_run = brain.handle("rutina diaria")
            self.assertTrue(res_run.ok)
            self.assertEqual(res_run.action, "run_skill")
            self.assertIn("Son las ", res_run.message)
            self.assertIn("revisar pruebas unitarias", res_run.message)

    def test_skill_recursion_guard_prevents_infinite_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            brain = self._make_brain(tmpdir)
            brain.automation_hub.skills.save_skill(
                name="Bucle Infinito",
                description="Se llama a sí misma",
                triggers=["bucle infinito"],
                steps=["ejecuta bucle infinito"],
                enabled=True,
                slug="bucle-infinito",
            )
            res = brain.handle("ejecuta bucle infinito")
            self.assertFalse(res.ok)
            self.assertEqual(brain._skill_depth, 0)
            self.assertEqual(res.details["steps"][0]["action"], "skill_recursion_blocked")


if __name__ == "__main__":
    unittest.main()
