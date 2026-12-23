"""Offline regressions for appending a task through the desktop workflow."""

import json
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from daily_tracker.storage import TrackerStorage
from desktop_app import main as desktop
from schedule_engine import ScheduleEngine, UserSettings
from task_analyzer.models import Task


class AppendTaskRegression(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(TemporaryDirectory())
        self.db_path = Path(workspace) / "tracker.db"
        TrackerStorage(self.db_path)
        self.today = date.today()
        self.tomorrow = self.today + timedelta(days=1)
        desktop.set_schedule_hours(self.db_path, 4, 4, 4)

        self.enterContext(patch("schedule_engine.engine.warmup_cache"))
        self.enterContext(patch("schedule_engine.engine.is_holiday", return_value=False))
        self.enterContext(patch("schedule_engine.engine.is_workday", return_value=True))
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}))
        self.analyzer = self.enterContext(patch.object(desktop, "TaskAnalyzer"))
        self.enterContext(patch.object(desktop, "generate_plan_rationale", return_value=""))

        self.window = desktop.StickyWindow.__new__(desktop.StickyWindow)
        self.window.db_path = self.db_path
        self.window.root = Mock()
        self.window.tracker = SimpleNamespace(today=self.today)
        self.window.refresh = Mock()
        self.window.render_manage_tasks = Mock()
        self.status = Mock()

    def task(self, task_id, description, hours, deadline, **kwargs):
        return Task(
            id=task_id, description=description, task_type="writing",
            total_amount=hours, unit="pages", difficulty=3,
            estimated_hours=hours, unit_efficiency=1, efficiency_unit="pages_per_hour",
            deadline=deadline, **kwargs,
        )

    def seed(self, tasks, end, busy=0):
        settings = UserSettings(
            workday_hours=4, weekend_hours=4, holiday_hours=4,
            manual_busy={self.today.isoformat(): busy},
        )
        slots = ScheduleEngine(settings).generate(self.today, end)
        desktop.save_plan_snapshot(self.db_path, tasks, slots, desktop.build_plan(tasks, slots))

    def append(self, task):
        self.analyzer.return_value.analyze.return_value = SimpleNamespace(tasks=[task])
        self.window.create_or_import_task("Urgent: write 1 pages", "", self.status)
        self.window.refresh.assert_called_once()
        return json.loads(desktop.get_setting(self.db_path, "plan_snapshot"))["plan_json"]

    def test_competing_deadlines_warn_when_individual_tasks_fit(self):
        existing = self.task("existing", "Existing draft", 2, self.today)
        urgent = self.task("urgent", "Urgent response", 2, self.today)
        self.seed([existing], self.tomorrow)

        plan = self.append(urgent)
        due_today = plan["days"][0]["allocations"]
        self.assertLess(sum(item["amount"] for item in due_today), 4)
        for task in (existing, urgent):
            self.assertTrue(
                any(task.description in warning and "by deadline" in warning
                    for warning in plan["warnings"]),
                plan["warnings"],
            )
        self.assertEqual(
            self.status.set.call_args.args[0],
            desktop.tr(self.db_path, "done_with_warnings", action=desktop.tr(self.db_path, "imported"), count=1),
        )

    def test_existing_tasks_survive_infeasible_append_and_id_collision(self):
        existing = [
            self.task("task_001", "Original draft", 1, self.tomorrow, notes="keep notes"),
            self.task("task_002", "Original review", 1, self.tomorrow,
                      prerequisites=["task_001"]),
        ]
        self.seed(existing, self.tomorrow)
        urgent = self.task("task_001", "Urgent response", 10, self.today)

        plan = self.append(urgent)
        tasks, _ = desktop.load_plan_snapshot(self.db_path)
        self.assertEqual([t.to_dict() for t in tasks[:2]], [t.to_dict() for t in existing])
        self.assertEqual([t.id for t in tasks], ["task_001", "task_002", "task_003"])
        self.assertEqual(set(plan["progress"]), {"task_001", "task_002", "task_003"})
        self.assertGreater(plan["progress"]["task_003"]["remaining"], 0)

    def test_partially_busy_day_never_exceeds_net_capacity(self):
        self.seed([self.task("existing", "Existing draft", 3, self.tomorrow)], self.tomorrow, busy=2)
        plan = self.append(self.task("urgent", "Urgent response", 2, self.today))

        day = plan["days"][0]
        self.assertEqual(day["available_hours"], 2)
        self.assertGreater(day["total_allocated"], 0)
        self.assertLessEqual(day["total_allocated"], 1.8)
        self.assertTrue(any("Urgent response" in w for w in plan["warnings"]))

    def test_fully_busy_day_remains_blocked_when_schedule_extends(self):
        self.seed([self.task("existing", "Existing draft", 1, self.today)], self.today, busy=4)
        plan = self.append(self.task("urgent", "Urgent response", 1, self.tomorrow))

        _, slots = desktop.load_plan_snapshot(self.db_path)
        self.assertIn(self.tomorrow, slots)
        self.assertEqual(slots[self.today].manual_busy_hours, 4)
        self.assertEqual(slots[self.today].available_hours, 0)
        self.assertEqual(plan["days"][0]["allocations"], [])
        self.assertTrue(any(a["task_id"] == "urgent" for a in plan["days"][1]["allocations"]))

    def test_feasible_append_with_free_time_does_not_warn(self):
        self.seed([self.task("existing", "Existing draft", 1, self.tomorrow)], self.tomorrow)
        plan = self.append(self.task("urgent", "Urgent response", 1, self.today))

        self.assertEqual(plan["warnings"], [])
        self.assertEqual(plan["progress"]["urgent"]["remaining"], 0)
        self.assertEqual(
            self.status.set.call_args.args[0],
            desktop.tr(self.db_path, "done", action=desktop.tr(self.db_path, "imported"), count=1),
        )


if __name__ == "__main__":
    unittest.main()
