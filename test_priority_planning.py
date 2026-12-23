"""Regression coverage for the priority scheduler and desktop lifecycle."""

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from daily_tracker import DailyTracker
from desktop_app import main as desktop
from schedule_engine.models import DailySlot
from task_analyzer.models import Task


class PriorityPlanningTests(unittest.TestCase):
    def setUp(self):
        self.today = date.today()
        self.workspace = self.enterContext(TemporaryDirectory())
        self.db = Path(self.workspace) / "tracker.db"
        self.tracker = DailyTracker(str(self.db), calendar_day=True)

    def task(self, ident, hours, *, rank=1, kind="static", end=0, start=0):
        return Task(
            ident, ident, "project", hours, "h", 2, hours, 1, "hours_per_hour",
            deadline=None if end is None else self.today + timedelta(days=end),
            start_date=self.today + timedelta(days=start),
            planning_mode="time", schedule_kind=kind, priority=rank,
        )

    def slots(self, *capacities):
        return {
            day: DailySlot(day, day.strftime("%a"), True, False,
                           base_hours=capacity, available_hours=capacity)
            for index, capacity in enumerate(capacities)
            for day in [self.today + timedelta(days=index)]
        }

    def test_daily_utilization_is_watered_across_window(self):
        work = self.task("project", 6, end=3)
        slots = self.slots(2, 4, 4, 2)
        plan = desktop.build_plan([work], slots)
        hours = [day.total_allocated_hours for day in plan.days]
        self.assertAlmostEqual(sum(hours), 6)
        for actual, target in zip(hours, [1, 2, 2, 1]):
            self.assertAlmostEqual(actual, target, delta=0.2)

    def test_earlier_constraint_does_not_frontload_remaining_work(self):
        urgent_date = self.task("today", 2, rank=3)
        broad_window = self.task("project", 4, rank=0, end=3)
        slots = self.slots(2.25, 4, 4, 2)
        plan = desktop.build_plan([urgent_date, broad_window], slots)
        self.assertAlmostEqual(plan.days[0].total_allocated_hours, 2, delta=0.04)
        self.assertGreater(plan.days[-1].total_allocated_hours, 0.6)
        self.assertFalse(plan.warnings)

    def test_conflict_keeps_urgency_without_changing_static_type(self):
        urgent = self.task("urgent", 3, rank=0)
        ordinary = self.task("ordinary", 3, rank=1)
        plan = desktop.build_plan([ordinary, urgent], self.slots(4 / 0.9))
        self.assertAlmostEqual(plan.progress[urgent.id].completed, 3)
        self.assertAlmostEqual(plan.progress[ordinary.id].completed, 1)
        self.assertTrue(any("ordinary" in warning and "2.00h" in warning for warning in plan.warnings))
        self.assertTrue(ordinary.has_hard_deadline)

    def test_no_conflict_makes_ranks_irrelevant(self):
        early = self.task("early", 3, rank=2)
        late = self.task("late", 3, rank=0, end=1)
        slots = self.slots(4 / 0.9, 4 / 0.9)
        first = desktop.build_plan([early, late], slots).to_dict()
        early.priority, late.priority = 0, 1
        self.assertEqual(first, desktop.build_plan([early, late], slots).to_dict())

    def test_soft_target_can_move_behind_feasible_static_deadline(self):
        hard = self.task("hard", 3, rank=2)
        soft = self.task("soft", 3, rank=0, kind="dynamic")
        plan = desktop.build_plan([hard, soft], self.slots(4 / 0.9, 4 / 0.9))
        self.assertAlmostEqual(plan.progress[hard.id].completed, 3)
        self.assertAlmostEqual(plan.progress[soft.id].completed, 3)
        self.assertTrue(any(a.task_id == soft.id for a in plan.days[1].allocations))
        self.assertFalse(any(a.task_id == hard.id for a in plan.days[1].allocations))

    def test_zero_can_repeat_and_insertion_stays_unique(self):
        old = self.task("old", 1)
        urgent = self.task("urgent", 1, rank=0)
        new = self.task("new", 1, rank=None)
        urgent2 = self.task("urgent2", 1, rank=0)
        desktop.set_setting(self.db, "priority_auto", "off")
        desktop.set_setting(self.db, "priority_insert", "back")
        self.assertTrue(desktop.rank_on_import(self.db, [old, urgent], [new, urgent2], set(), "", "deepseek"))
        self.assertEqual([old.priority, urgent.priority, new.priority, urgent2.priority], [1, 0, 2, 0])

    def test_invalid_ai_rank_falls_back_to_user_insertion(self):
        desktop.set_setting(self.db, "priority_auto", "on")
        old = self.task("old", 1)
        new = self.task("new", 1, rank=None)
        with patch.object(desktop, "LLMClient") as client:
            client.return_value.chat_json.return_value = {"order": ["old", "old"]}
            self.assertFalse(desktop.rank_on_import(self.db, [old], [new], set(), "", "openai"))
            self.assertEqual([new.priority, old.priority], [1, 2])
            client.return_value.chat_json.return_value = {"order": ["old", "new"]}
            self.assertTrue(desktop.rank_on_import(self.db, [old], [new], set(), "", "openai"))
            self.assertEqual([old.priority, new.priority], [1, 2])

    def test_static_requires_deadline_and_has_one_grace_day(self):
        task = self.task("fixed", 1)
        self.assertIsNone(task.deadline_status(self.today))
        self.assertEqual(task.deadline_status(self.today + timedelta(days=1)), "deadline_grace")
        self.assertEqual(task.deadline_status(self.today + timedelta(days=2)), "deadline_overdue")
        task.deadline = None
        with self.assertRaisesRegex(ValueError, "requires a deadline"):
            Task.from_dict(task.to_dict())

    def test_extension_preserves_type_priority_and_original_date(self):
        task = self.task("fixed", 1, rank=0)
        slots = self.slots(4)
        desktop.save_plan_snapshot(self.db, [task], slots, desktop.build_plan([task], slots))
        window = desktop.StickyWindow.__new__(desktop.StickyWindow)
        window.db_path, window.tracker = self.db, self.tracker
        window.root, window.manage_window = Mock(), None
        window.refresh, window.render_manage_tasks = Mock(), Mock()
        next_day = self.today + timedelta(days=1)
        with patch.object(desktop.simpledialog, "askstring", return_value=next_day.isoformat()), \
             patch.object(desktop, "build_schedule", return_value=self.slots(4, 4)):
            window.change_deadline(task.id)
        tasks, _ = desktop.load_plan_snapshot(self.db)
        changed = tasks[0]
        self.assertEqual(changed.deadline, next_day)
        self.assertEqual(changed.deadline_history, [self.today.isoformat()])
        self.assertEqual((changed.schedule_kind, changed.priority), ("static", 0))

    def test_checked_completion_is_archived_once_and_leaves_queue(self):
        task = self.task("done", 1, rank=1)
        other = self.task("other", 1, rank=2)
        slots = self.slots(4)
        desktop.save_plan_snapshot(self.db, [task, other], slots, desktop.build_plan([task, other], slots))
        state = self.tracker.get_or_create_today(desktop.build_plan([task, other], slots), [task, other])
        self.assertTrue(self.tracker.record_actual(state, task.id, 1))
        window = desktop.StickyWindow.__new__(desktop.StickyWindow)
        window.db_path, window.tracker = self.db, self.tracker
        self.assertEqual(window.work_completed([task, other])[task.id], 1)
        self.assertEqual(window.work_completed([task, other])[task.id], 1)
        self.assertEqual(window.archived_ids(), {task.id})
        self.assertEqual([t.id for t in desktop.priority_queue([task, other], window.archived_ids())], [other.id])
        self.assertEqual(len(self.tracker.storage.completed_tasks()), 1)


if __name__ == "__main__":
    unittest.main()
