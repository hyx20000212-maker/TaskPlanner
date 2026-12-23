"""Reversible desktop check-in and local-time settlement regressions."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from daily_tracker import DailyTracker
from desktop_app import main as desktop
from planning_engine.models import DailyPlan, PlanResult, TaskAllocation
from task_analyzer.models import Task


class DesktopCheckinTests(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(TemporaryDirectory())) / "tracker.db"
        self.tracker = DailyTracker(str(self.db), checkbox_ui=True)
        self.day = date(2026, 12, 20)
        self.task = Task("task", "Read six pages", "reading", 6, "pages", 2, 2, 3,
                         "pages_per_hour", planning_mode="goal")
        daily = DailyPlan(self.day, "Sun", 4, [TaskAllocation("task", "Read six pages", "reading", 6, "pages", 2)])
        self.plan = PlanResult(days=[daily])

    def at(self, moment):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return moment
        return patch("daily_tracker.tracker.datetime", Clock)

    def test_default_is_midnight(self):
        self.assertEqual(self.tracker.storage.settlement_time, time())
        self.assertEqual(self.tracker.checkin_day(datetime(2026, 12, 21, 0)), self.day + timedelta(days=1))

    def test_check_can_be_undone_without_archiving_then_settles_at_cutoff(self):
        self.tracker.storage.settlement_time = time(2, 15)
        window = desktop.StickyWindow.__new__(desktop.StickyWindow)
        window.tracker, window.db_path = self.tracker, self.db
        with self.at(datetime(2026, 12, 21, 1, 59)):
            state = self.tracker.get_or_create_today(self.plan, [self.task])
            self.assertEqual(state.date, self.day)
            self.assertTrue(self.tracker.toggle_checkin(state, self.task.id))
            self.assertEqual(self.tracker.storage.get_checkin_state(self.day).tasks[0].selected_tier, "checked")
            self.assertEqual(window.work_completed([self.task]), {})
            self.assertEqual(window.archived_ids(), set())
            self.assertTrue(self.tracker.toggle_checkin(state, self.task.id))
            self.assertIsNone(self.tracker.storage.get_checkin_state(self.day).tasks[0].selected_tier)
            self.assertTrue(self.tracker.toggle_checkin(state, self.task.id))
        with self.at(datetime(2026, 12, 21, 2, 15)):
            self.assertFalse(self.tracker.toggle_checkin(state, self.task.id))
            self.tracker.settle_past_days()
            self.tracker.settle_past_days()
            self.assertEqual(window.work_completed([self.task]), {self.task.id: 6})
            record = self.tracker.storage.get_day_record(self.day)
            self.assertEqual((record.tasks_completed[0]["amount"], record.total_hours_completed), (6, 2))
            self.assertEqual(self.tracker.storage.completed_tasks()[0]["date"], self.day.isoformat())

    def test_unchecked_records_no_work(self):
        with self.at(datetime(2026, 12, 20, 23)):
            state = self.tracker.get_or_create_today(self.plan, [self.task])
            self.tracker.toggle_checkin(state, self.task.id)
            self.tracker.toggle_checkin(state, self.task.id)
        with self.at(datetime(2026, 12, 21, 0)):
            self.tracker.settle_past_days()
            record = self.tracker.storage.get_day_record(self.day)
            self.assertEqual(record.tasks_completed[0]["amount"], 0)

    def test_later_cutoff_does_not_reopen_settled_day(self):
        self.tracker.storage.set_last_settlement_date(self.day)
        self.tracker.storage.settlement_time = time(3)
        self.assertEqual(self.tracker.checkin_day(datetime(2026, 12, 21, 1)), self.day + timedelta(days=1))

    def test_early_reminder_fires_before_previous_checkin_day_settles(self):
        self.tracker.storage.settlement_time = time(2)
        reminder = Task("r", "Reminder", "chore", 0, "", 1, 0, 0, "",
                        start_date=self.day + timedelta(days=1), planning_mode="reminder",
                        reminder_time=time(0, 45))
        with self.at(datetime(2026, 12, 21, 0, 44)):
            self.assertFalse(self.tracker.get_or_create_today(PlanResult(), [reminder]).tasks)
        with self.at(datetime(2026, 12, 21, 0, 46)):
            state = self.tracker.get_or_create_today(PlanResult(), [reminder])
            self.assertEqual([item.task_id for item in state.tasks], ["r"])
            self.assertEqual(state.date, self.day)


if __name__ == "__main__":
    unittest.main()
