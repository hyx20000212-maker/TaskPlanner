"""Offline coverage for reminder and workload lifecycles."""

from datetime import date, time, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from daily_tracker import DailyTracker
from desktop_app import main as desktop
from schedule_engine.models import DailySlot
from task_analyzer.analyzer import TaskAnalyzer
from task_analyzer.models import Task


class TaskBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.today = date.today()
        self.tomorrow = self.today + timedelta(days=1)
        self.db = Path(self.enterContext(TemporaryDirectory())) / "tracker.db"
        self.tracker = DailyTracker(str(self.db), calendar_day=True)

    def task(self, task_id, mode="goal", **overrides):
        values = dict(
            id=task_id, task_type="reading", description=task_id, unit="pages",
            total_amount=8, difficulty=2, estimated_hours=4, unit_efficiency=2,
            efficiency_unit="pages_per_hour", planning_mode=mode, start_date=self.today,
        )
        values.update(overrides)
        return Task(**values)

    def slots(self, count=2, hours=4):
        return {
            day: DailySlot(day, day.strftime("%a"), True, False, base_hours=hours, available_hours=hours)
            for day in (self.today + timedelta(days=i) for i in range(count))
        }

    def window(self):
        window = desktop.StickyWindow.__new__(desktop.StickyWindow)
        window.db_path = self.db
        window.tracker = self.tracker
        window.root = Mock()
        window.refresh = Mock()
        window.render_manage_tasks = Mock()
        window.get_modal_parent = Mock()
        window.tray = None
        return window

    def mock_schedule(self):
        self.enterContext(patch("schedule_engine.engine.warmup_cache"))
        self.enterContext(patch("schedule_engine.engine.is_holiday", return_value=False))
        self.enterContext(patch("schedule_engine.engine.is_workday", return_value=True))

    def test_reminder_does_not_reserve_time_and_signs_in_on_busy_day(self):
        reminder = self.task("reminder", "reminder", task_type="chore")
        work = self.task("reading", deadline=self.today)
        slots = self.slots(count=1, hours=0)
        plan = desktop.build_plan([reminder, work], slots)
        self.assertEqual(plan.days[0].allocations, [])
        self.assertNotIn(reminder.id, plan.progress)
        self.assertEqual(len(plan.warnings), len(desktop.build_plan([work], slots).warnings))

        state = self.tracker.get_or_create_today(plan, [reminder, work])
        self.assertEqual([item.task_id for item in state.tasks], ["reminder"])
        self.tracker.select_tier(state, "reminder", "challenge")
        self.tracker.force_settle_today()
        record = self.tracker.storage.get_day_record(self.today)
        self.assertEqual(record.tasks_completed[0]["outcome"], "done")
        self.assertEqual(record.total_hours_completed, 0)

    def test_skipped_weekly_reminder_only_ends_that_occurrence(self):
        task = self.task("reminder", "reminder", recurrence="weekly")
        state = self.tracker.get_or_create_today(desktop.build_plan([task], self.slots()), [task])
        self.assertEqual(len(state.tasks), 1)
        self.tracker.force_settle_today()
        record = self.tracker.storage.get_day_record(self.today)
        self.assertEqual(record.tasks_completed[0]["outcome"], "skipped")
        self.assertFalse(task.occurs_on(self.tomorrow))
        self.assertTrue(task.occurs_on(self.today + timedelta(days=7)))

    def test_one_time_reminder_expires_and_time_is_preserved_in_snapshot(self):
        reminder = self.task("one", "reminder", reminder_time=time(9, 15))
        desktop.save_plan_snapshot(self.db, [reminder], self.slots(), desktop.build_plan([reminder], self.slots()))
        tasks, _ = desktop.load_plan_snapshot(self.db)
        self.assertTrue(tasks[0].occurs_on(self.today))
        self.assertFalse(tasks[0].occurs_on(self.tomorrow))
        self.assertEqual(tasks[0].reminder_time, time(9, 15))

    def test_explicit_workload_dates_are_enforced(self):
        task = self.task("bounded", start_date=self.tomorrow, deadline=self.tomorrow, estimated_hours=10, total_amount=20)
        result = desktop.build_plan([task], self.slots(3))
        self.assertFalse(result.days[0].allocations)
        self.assertTrue(result.days[1].allocations)
        self.assertFalse(result.days[2].allocations)
        self.assertTrue(any("by deadline" in item for item in result.warnings))

    def test_open_time_routine_has_no_invented_deadline_and_rolls(self):
        task = self.task("practice", "time", recurrence="daily", start_date=self.tomorrow, estimated_hours=0.5)
        desktop.prepare_imported_tasks([task], self.today)
        desktop.apply_soft_deadlines([task], self.today)
        self.assertIsNone(task.deadline)
        self.assertEqual(task.total_amount, 0.5)
        self.assertEqual(desktop.planning_end([task], self.today), self.tomorrow + timedelta(days=6))
        plan = desktop.build_plan([task], self.slots(12))
        scheduled = [d for d in plan.days if d.allocations]
        self.assertEqual(len(scheduled), 7)
        self.assertEqual(scheduled[0].allocations[0].hours, 0.5)
        self.assertEqual(scheduled[-1].date, self.tomorrow + timedelta(days=6))

    def test_settled_progress_reduces_unfinished_work_and_ignores_repeats(self):
        goal = self.task("finite")
        recurring = self.task("repeat", recurrence="daily", suggested_daily_hours=0.5)
        result = desktop.build_plan([goal, recurring], self.slots(1), {"finite": 8, "repeat": 80})
        self.assertNotIn(goal.id, result.progress)
        self.assertGreater(result.progress[recurring.id].completed, 0)
        partial = desktop.build_plan([goal], self.slots(1), {"finite": 6})
        self.assertEqual(partial.progress[goal.id].total_amount, 2)
        self.assertEqual(partial.days[0].allocations[0].hours, 1)

    def test_open_stop_persists_without_erasing_checked_occurrence(self):
        self.mock_schedule()
        task = self.task("reminder", "reminder", recurrence="daily")
        slots = self.slots(1)
        desktop.save_plan_snapshot(self.db, [task], slots, desktop.build_plan([task], slots))
        state = self.tracker.get_or_create_today(desktop.build_plan([task], slots), [task])
        self.tracker.select_tier(state, task.id, "challenge")

        self.window().stop_task(task.id)
        tasks, slots = desktop.load_plan_snapshot(self.db)
        self.assertTrue(tasks[0].stopped)
        self.assertFalse(tasks[0].occurs_on(self.tomorrow))
        updated = self.tracker.get_or_create_today(desktop.build_plan(tasks, slots), tasks)
        self.assertEqual(updated.tasks[0].selected_tier, "challenge")

    def test_paused_reminder_is_suppressed_and_can_resume(self):
        self.mock_schedule()
        task = self.task("paused", "reminder", recurrence="weekly")
        slots = self.slots(1)
        desktop.save_plan_snapshot(self.db, [task], slots, desktop.build_plan([task], slots))
        window = self.window()
        window.change_task_status(task.id, paused=True)
        tasks, _ = desktop.load_plan_snapshot(self.db)
        self.assertFalse(tasks[0].occurs_on(self.today))
        window.change_task_status(task.id, paused=False)
        tasks, _ = desktop.load_plan_snapshot(self.db)
        self.assertTrue(tasks[0].occurs_on(self.today))

    def test_actual_quantity_is_reconciled_and_settled_once(self):
        task = self.task("reading", deadline=self.tomorrow)
        plan = desktop.build_plan([task], self.slots())
        state = self.tracker.get_or_create_today(plan, [task])
        self.assertTrue(self.tracker.record_actual(state, task.id, 2.5))
        self.assertFalse(self.tracker.record_actual(state, task.id, 3))
        rebuilt = self.tracker.get_or_create_today(plan, [task])
        self.assertEqual(rebuilt.tasks[0].actual_amount, 2.5)
        self.tracker.force_settle_today()
        self.tracker.force_settle_today()
        self.assertEqual(self.tracker.storage.get_settled_amounts(self.tomorrow), {task.id: 2.5})
        result = desktop.build_plan([task], self.slots(), self.tracker.storage.get_settled_amounts(self.tomorrow))
        self.assertEqual(result.progress[task.id].total_amount, 5.5)

    def test_goal_milestones_are_binary_and_dependencies_remap(self):
        first = self.task("first", task_type="milestone")
        second = self.task("second", task_type="milestone", prerequisites=["first"])
        desktop.prepare_imported_tasks([first, second], self.today)
        self.assertNotEqual(first.id, "first")
        self.assertEqual(second.prerequisites, [first.id])
        self.assertEqual(first.total_amount, 1)
        plan = desktop.build_plan([first, second], self.slots())
        state = self.tracker.get_or_create_today(plan, [first, second])
        self.assertEqual([item.task_id for item in state.tasks], [first.id])
        self.assertTrue(state.tasks[0].is_binary)

    def test_desktop_import_confirms_inferred_dates_before_saving(self):
        self.mock_schedule()
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}))
        analyzer = self.enterContext(patch.object(desktop, "TaskAnalyzer"))
        ask = self.enterContext(patch.object(desktop.messagebox, "askokcancel", side_effect=[False, True]))
        analyzer.return_value.analyze.side_effect = [
            SimpleNamespace(tasks=[self.task("one", "reminder", start_date=None)], warnings=[]),
            SimpleNamespace(tasks=[self.task("two", "reminder", start_date=None)], warnings=[]),
        ]
        rationale = self.enterContext(patch.object(desktop, "generate_plan_rationale"))
        window = self.window()
        status = Mock()
        window.create_or_import_task("提醒我交表", "", status)
        self.assertEqual(desktop.load_plan_snapshot(self.db), (None, None))
        window.create_or_import_task("提醒我交表", "", status)
        tasks, _ = desktop.load_plan_snapshot(self.db)
        self.assertEqual(tasks[0].start_date, self.today)
        self.assertEqual(tasks[0].total_amount, 0)
        self.assertEqual(ask.call_count, 2)
        rationale.assert_not_called()

    def test_analyzer_accepts_structured_modes_and_ignores_model_stop_flag(self):
        llm = Mock()
        llm.chat_json.return_value = {
            "tasks": [{
                "id": "one", "description": "提醒交表", "task_type": "chore",
                "planning_mode": "reminder", "recurrence": "weekly", "stopped": True,
            }],
        }
        analyzer = TaskAnalyzer.__new__(TaskAnalyzer)
        analyzer.llm = llm
        tasks = analyzer.analyze("每周五提醒交表").tasks
        self.assertTrue(tasks[0].is_reminder)
        self.assertFalse(tasks[0].stopped)
        self.assertEqual(tasks[0].recurrence, "weekly")
        self.assertIn("planning_mode", llm.chat_json.call_args.kwargs["system_prompt"])

    def test_legacy_snapshot_loads_with_existing_duration(self):
        data = self.task("old", "legacy", task_type="chore").to_dict()
        for key in ("planning_mode", "reminder_time", "dates_inferred", "stopped", "paused"):
            del data[key]
        desktop.set_setting(self.db, "plan_snapshot", json.dumps({"tasks": [data], "slots": {}}))
        tasks, _ = desktop.load_plan_snapshot(self.db)
        self.assertEqual(tasks[0].planning_mode, "legacy")
        self.assertEqual(tasks[0].estimated_hours, 4)
        self.assertFalse(tasks[0].is_reminder)


if __name__ == "__main__":
    unittest.main()
