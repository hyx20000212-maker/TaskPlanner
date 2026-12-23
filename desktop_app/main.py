"""Lightweight desktop shell MVP for the Task Planner Agent.

Run:
    python -m desktop_app.main

MVP scope:
    - System tray icon with show/hide, refresh, opacity, delete current tasks, exit
    - Small always-on-top sticky-note window implemented with tkinter
    - Reads existing tracker.db plan_snapshot
    - Shows today's tasks and supports min/ideal/challenge check-in
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
import threading
from dataclasses import replace
from uuid import uuid4
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

from PIL import ImageTk
import pystray

from desktop_app.art import PALETTE as COLORS, icon, tray_icon
from daily_tracker import DailyTracker
from daily_tracker.storage import TrackerStorage
from doc_parser import parse_document
from planning_engine.models import PlanResult
from planning_engine.balanced import plan_flexible
from planning_engine import PlanningEngine
from schedule_engine import ScheduleEngine, UserSettings
from schedule_engine.models import DailySlot
from task_analyzer import TaskAnalyzer, decompose_goal, generate_plan_rationale
from task_analyzer.models import Task
from task_analyzer.llm_client import LLMClient


if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys.executable).resolve().parent
else:
    ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT_DIR / "tracker.db"


DESKTOP_TEXT = {
    "zh": {
        "title": "今日任务",
        "settings": "设置",
        "set_language": "设置语言",
        "set_nickname": "设置昵称",
        "user_settings": "用户设置",
        "system_settings": "系统设置",
        "settle_settings": "每日结算时间",
        "settle_prompt": "结算前可以勾选或撤销当天签到。",
        "settle_error": "请输入有效时间，例如 00:00 或 02:00。",
        "new_task": "新建任务",
        "nickname": "昵称",
        "nickname_placeholder": "用户",
        "greeting_morning": "早上好，{nickname}。",
        "greeting_noon": "中午好，{nickname}。",
        "greeting_evening": "晚上好，{nickname}。",
        "pin_window": "固定窗口",
        "unpin_window": "取消固定",
        "set_opacity": "透明度",
        "adjust_schedule": "调整日程",
        "save": "保存",
        "saved": "已保存。",
        "review": "回顾",
        "yesterday_review": "昨日回顾",
        "progress_review": "当前进度",
        "no_review": "暂无可回顾内容。",
        "view_ai_rationale": "查看 AI 分析",
        "no_rationale": "暂无 AI 分析记录。",
        "ai_analysis_title": "AI 规划分析",
        "opacity": "透明度",
        "language": "语言",
        "zh": "中文",
        "en": "English",
        "workday_h": "工作日 h",
        "weekend_h": "周末 h",
        "holiday_h": "节假日 h",
        "create_import": "创建 / 导入任务",
        "task_placeholder": "例如：新增任务，两周内完成论文初稿 5000 字。\n也可以只写目标：周末要考英语，请帮我安排复习。\n日常任务：每天背 100 个单词。",
        "choose_file": "选择文件",
        "run_import": "生成 / 导入并重规划",
        "manage_tasks": "任务管理",
        "delete_tasks": "删除所有任务",
        "delete_one": "删除",
        "no_saved_tasks": "当前没有可管理的任务。",
        "task_deleted": "已删除任务并重新规划。",
        "recurring_tag": "每日",
        "close_settings": "关闭设置",
        "close_app": "关闭程序",
        "refresh": "刷新",
        "empty_plan": "还没有当前计划。\n点击右上角“设置”，输入或选择任务文件，\n即可在桌面程序里创建计划。",
        "progress": "进度：{done}/{total}",
        "selected": "已选择：{tier}",
        "daily_quote_title": "今日鸡汤",
        "greeting_title": "今日问候",
        "tier_min": "最低",
        "tier_ideal": "理想",
        "tier_challenge": "挑战",
        "mark_done": "完成",
        "done_check": "已完成",
        "confirm_delete_title": "确认删除",
        "confirm_delete_body": "确定要删除当前计划和今天的任务清单吗？\n历史打卡记录会保留。",
        "file_title": "选择任务文件",
        "file_documents": "任务文档",
        "file_all": "所有文件",
        "need_input": "请输入任务描述，或选择 PDF/Word/TXT/MD 文件。",
        "missing_key": "未检测到 API Key。请先设置 DEEPSEEK_API_KEY 环境变量。",
        "bad_hours": "每日可用时间必须是数字。",
        "stop_task": "停止",
        "rank_settings": "优先级设置",
        "rank_auto": "新增任务时由 AI 自动排序",
        "rank_note": "自动排序参考手动顺序，新增任务时可能调整。",
        "rank_front": "新任务放队首",
        "rank_back": "新任务放队尾",
        "rank_fallback": "AI 排序未返回有效顺序，已按设置插入。",
        "rank_urgent": "紧急 0",
        "rank_normal": "取消紧急",
        "rank_up": "上移",
        "rank_down": "下移",
        "static_task": "静态",
        "dynamic_task": "动态",
        "extend_deadline": "延期",
        "deadline_grace": "待处理",
        "deadline_overdue": "已逾期",
        "deadline_date_prompt": "请输入新截止日期，格式 YYYY-MM-DD",
        "completed_history": "已完成任务",
        "complete_late": "补登完成",
        "completion_date_prompt": "请输入实际完成日期，格式 YYYY-MM-DD",
        "invalid_date": "日期无效，请检查格式和日期范围。",
        "hide_note": "隐藏",
        "actual_short": "实际量",
        "pause_task": "暂停",
        "resume_task": "恢复",
        "paused_task": "已暂停",
        "actual_amount": "记录实际完成量",
        "stopped_task": "已停止",
        "reminder_label": "提醒",
        "open_ended": "无截止日期",
        "confirm_dates": "确认任务日期",
        "confirm_dates_body": "请确认以下推定日期。取消将保留原计划，你可以补充日期后重新提交。",
        "cancelled_dates": "已取消，请补充日期后重新提交。",
        "reminder_expired": "已放弃",
        "reminder_completed": "已签到",
        "parsing_file": "正在解析文件...",
        "analyzing": "AI 正在分析新任务...",
        "created": "创建",
        "imported": "导入",
        "done": "已{action} {count} 个任务并生成计划。",
        "done_with_warnings": "已{action} {count} 个任务并保存计划，但有排程风险，请检查截止日期和可用时间。",
        "failed": "生成失败：{error}",
        "tray_title": "任务规划智能体",
        "tray_toggle": "显示/隐藏便签",
    },
    "en": {
        "stop_task": "Stop",
        "rank_settings": "Priority settings",
        "rank_auto": "Automatically rank new tasks with AI",
        "rank_note": "AI uses your manual order as a reference and may reorder it after imports.",
        "rank_front": "Insert new tasks first",
        "rank_back": "Insert new tasks last",
        "rank_fallback": "AI returned no valid order. Applied your insertion setting.",
        "rank_urgent": "Urgent 0",
        "rank_normal": "Clear urgent",
        "rank_up": "Move up",
        "rank_down": "Move down",
        "static_task": "Static",
        "dynamic_task": "Dynamic",
        "extend_deadline": "Extend",
        "deadline_grace": "Pending decision",
        "deadline_overdue": "Overdue",
        "deadline_date_prompt": "Enter the new deadline (YYYY-MM-DD)",
        "completed_history": "Completed tasks",
        "complete_late": "Record completion",
        "completion_date_prompt": "Enter the actual completion date (YYYY-MM-DD)",
        "invalid_date": "Check the date format and allowable date range.",
        "hide_note": "Hide",
        "actual_short": "Actual",
        "pause_task": "Pause",
        "resume_task": "Resume",
        "paused_task": "Paused",
        "actual_amount": "Record actual amount",
        "stopped_task": "Stopped",
        "reminder_label": "Reminder",
        "open_ended": "No deadline",
        "confirm_dates": "Confirm task dates",
        "confirm_dates_body": "Review the proposed dates. Cancel to keep the current plan and edit the request.",
        "cancelled_dates": "Cancelled. Update the dates and submit again.",
        "reminder_expired": "Skipped",
        "reminder_completed": "Checked in",
        "title": "Today's Tasks",
        "settings": "Settings",
        "set_language": "Language",
        "set_nickname": "Nickname",
        "user_settings": "User settings",
        "system_settings": "System settings",
        "settle_settings": "Daily cutoff",
        "settle_prompt": "Check or undo today's tasks until the cutoff.",
        "settle_error": "Enter a time in HH:MM format, such as 00:00 or 02:00.",
        "new_task": "New task",
        "nickname": "Nickname",
        "nickname_placeholder": "User",
        "greeting_morning": "Good morning, {nickname}.",
        "greeting_noon": "Good afternoon, {nickname}.",
        "greeting_evening": "Good evening, {nickname}.",
        "pin_window": "Pin Window",
        "unpin_window": "Unpin Window",
        "set_opacity": "Opacity",
        "adjust_schedule": "Schedule Hours",
        "save": "Save",
        "saved": "Saved.",
        "review": "Review",
        "yesterday_review": "Yesterday",
        "progress_review": "Progress",
        "no_review": "Nothing to review yet.",
        "view_ai_rationale": "View AI Analysis",
        "no_rationale": "No AI analysis record.",
        "ai_analysis_title": "AI Plan Analysis",
        "opacity": "Opacity",
        "language": "Language",
        "zh": "中文",
        "en": "English",
        "workday_h": "Workday h",
        "weekend_h": "Weekend h",
        "holiday_h": "Holiday h",
        "create_import": "Create / Import Tasks",
        "task_placeholder": "Example: New task: finish a 5,000-word paper draft within two weeks.\nYou can also write a goal: I have an English exam this weekend, plan my review.\nDaily routine: memorize 100 words every day.",
        "choose_file": "Choose File",
        "run_import": "Generate / Import and Replan",
        "manage_tasks": "Manage Tasks",
        "delete_tasks": "Delete All Tasks",
        "delete_one": "Delete",
        "no_saved_tasks": "No saved tasks to manage.",
        "task_deleted": "Task deleted and plan regenerated.",
        "recurring_tag": "Daily",
        "close_settings": "Close Settings",
        "close_app": "Exit App",
        "refresh": "Refresh",
        "empty_plan": "No current plan yet.\nOpen Settings, type a task or choose a file,\nand create a plan inside the desktop app.",
        "progress": "Progress: {done}/{total}",
        "selected": "Selected: {tier}",
        "daily_quote_title": "Daily Motivation",
        "greeting_title": "Today's Greeting",
        "tier_min": "Minimum",
        "tier_ideal": "Ideal",
        "tier_challenge": "Challenge",
        "mark_done": "Done",
        "done_check": "Completed",
        "confirm_delete_title": "Confirm Delete",
        "confirm_delete_body": "Delete the current plan and today's task list?\nHistory records will be kept.",
        "file_title": "Choose Task File",
        "file_documents": "Task documents",
        "file_all": "All files",
        "need_input": "Enter a task description, or choose a PDF/Word/TXT/MD file.",
        "missing_key": "No API Key detected. Set the DEEPSEEK_API_KEY environment variable first.",
        "bad_hours": "Daily available hours must be numbers.",
        "parsing_file": "Parsing file...",
        "analyzing": "AI is analyzing the new task...",
        "created": "created",
        "imported": "imported",
        "done": "{action} {count} task(s) and generated the plan.",
        "done_with_warnings": "Saved the plan for {count} {action} task(s) with scheduling warnings. Check deadlines and available time.",
        "failed": "Generation failed: {error}",
        "tray_title": "Task Planner Agent",
        "tray_toggle": "Show/Hide Sticky Note",
    },
}


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    conn.commit()
    return conn


def get_setting(db_path: Path, key: str, default: str = "") -> str:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT value FROM user_settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else default


def set_setting(db_path: Path, key: str, value: str):
    conn = _connect(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO user_settings (key, value) VALUES (?, ?)",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def get_language(db_path: Path) -> str:
    lang = get_setting(db_path, "desktop_language", "zh")
    return lang if lang in DESKTOP_TEXT else "zh"


def set_language(db_path: Path, lang: str):
    if lang in DESKTOP_TEXT:
        set_setting(db_path, "desktop_language", lang)


def get_nickname(db_path: Path) -> str:
    default = DESKTOP_TEXT[get_language(db_path)]["nickname_placeholder"]
    return get_setting(db_path, "desktop_nickname", default).strip() or default


def set_nickname(db_path: Path, nickname: str):
    set_setting(db_path, "desktop_nickname", nickname.strip() or DESKTOP_TEXT[get_language(db_path)]["nickname_placeholder"])


def tr(db_path: Path, key: str, **kwargs) -> str:
    lang = get_language(db_path)
    text = DESKTOP_TEXT[lang].get(key, DESKTOP_TEXT["zh"].get(key, key))
    return text.format(**kwargs) if kwargs else text


def styled_button(parent: tk.Widget, text: str, command, **kwargs) -> tk.Button:
    bg = kwargs.pop("bg", COLORS["button"])
    fg = kwargs.pop("fg", COLORS["ink"])
    activebackground = kwargs.pop("activebackground", COLORS["button_active"])
    activeforeground = kwargs.pop("activeforeground", fg)
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=activebackground,
        activeforeground=activeforeground,
        font=("Microsoft YaHei UI", 10, "bold"),
        relief="flat",
        borderwidth=0,
        highlightthickness=0,
        cursor="hand2",
        **kwargs,
    )





def _slot_from_dict(data: dict) -> DailySlot:
    slot_data = dict(data)
    if isinstance(slot_data.get("date"), str):
        slot_data["date"] = date.fromisoformat(slot_data["date"])
    return DailySlot(**slot_data)


def save_plan_snapshot(db_path: Path, tasks: list[Task], slots: dict[date, DailySlot], plan: PlanResult):
    payload = {
        "tasks": [task.to_dict() for task in tasks],
        "slots": {day.isoformat(): slot.to_dict() for day, slot in slots.items()},
        "plan_json": plan.to_dict(),
    }
    conn = _connect(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO user_settings (key, value) VALUES (?, ?)",
            ("plan_snapshot", json.dumps(payload, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()


def load_plan_snapshot(db_path: Path) -> tuple[list[Task] | None, dict[date, DailySlot] | None]:
    if not db_path.exists():
        return None, None
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT value FROM user_settings WHERE key = ?",
            ("plan_snapshot",),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None, None
    data = json.loads(row["value"])
    tasks = [Task.from_dict(item) for item in data.get("tasks", [])]
    slots = {
        date.fromisoformat(day): _slot_from_dict(slot)
        for day, slot in data.get("slots", {}).items()
    }
    return tasks, slots


def clear_current_tasks(db_path: Path, current_day: date):
    conn = _connect(db_path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS checkin_state (
                date TEXT PRIMARY KEY,
                phase1_done INTEGER DEFAULT 0,
                phase2_done INTEGER DEFAULT 0,
                greeting_shown INTEGER DEFAULT 0,
                tasks_json TEXT DEFAULT '[]',
                phase1_time TEXT,
                phase2_time TEXT
            )
        """)
        conn.execute("DELETE FROM user_settings WHERE key = ?", ("plan_snapshot",))
        conn.execute("DELETE FROM checkin_state WHERE date = ?", (current_day.isoformat(),))
        conn.commit()
    finally:
        conn.close()


def build_existing_tasks_context(tasks: list[Task] | None) -> str:
    if not tasks:
        return ""
    lines = ["Existing tasks already in the user's plan:"]
    for task in tasks:
        deadline = task.deadline.isoformat() if task.deadline else "none"
        recurrence = task.recurrence or "none"
        lines.append(
            f"- {task.description}; type={task.task_type}; amount={task.total_amount:g} {task.unit}; "
            f"deadline={deadline}; recurrence={recurrence}"
        )
    return "\n".join(lines)


def build_schedule(
    start: date,
    end: date,
    workday_hours: float = 2.0,
    weekend_hours: float = 6.0,
    holiday_hours: float = 4.0,
    manual_busy: dict[str, float] | None = None,
) -> dict[date, DailySlot]:
    settings = UserSettings(
        workday_hours=workday_hours,
        weekend_hours=weekend_hours,
        holiday_hours=holiday_hours,
        manual_busy=manual_busy or {},
    )
    return ScheduleEngine(settings).generate(start, end)


def build_plan(
    tasks: list[Task], slots: dict[date, DailySlot],
    completed: dict[str, float] | None = None,
) -> PlanResult:
    completed = completed or {}
    planning_tasks = []
    for task in tasks:
        if task.stopped or task.paused or task.is_reminder:
            continue
        if task.planning_mode in ("time", "goal") and not task.is_recurring:
            amount = max(0.0, task.total_amount - completed.get(task.id, 0.0))
            if amount <= 1e-6:
                continue
            task = replace(task, total_amount=amount, estimated_hours=amount / task.unit_efficiency)
        planning_tasks.append(task)
    if not planning_tasks:
        return PlanResult()
    # Legacy allocations and prerequisite chains retain their existing constraints.
    dependent_ids = {task.id for task in planning_tasks if task.prerequisites}
    dependent_ids.update(dependency for task in planning_tasks for dependency in task.prerequisites)
    constrained = [task for task in planning_tasks if not task.is_rankable or task.id in dependent_ids]
    flexible = [task for task in planning_tasks if task.is_rankable and task.id not in dependent_ids]
    baseline = (PlanningEngine(constrained, slots, max_tasks_per_day=2, buffer_ratio=0.10).plan()
                if constrained else PlanResult())
    return plan_flexible(flexible, slots, baseline)


def priority_queue(tasks: list[Task], completed_ids: set[str]) -> list[Task]:
    return sorted(
        (task for task in tasks if task.is_rankable and task.priority != 0
         and not task.stopped and not task.paused and task.id not in completed_ids),
        key=lambda task: task.priority if task.priority is not None else float("inf"),
    )


def assign_priorities(queue: list[Task]) -> None:
    for rank, task in enumerate(queue, 1):
        task.priority = rank


def rank_on_import(db_path, existing, added, completed, api_key, provider) -> bool:
    if not any(task.is_rankable for task in added):
        return True
    old = priority_queue(existing, completed)
    new = priority_queue(added, completed)
    queue = new + old if get_setting(db_path, "priority_insert", "front") == "front" else old + new
    success = True
    if len(queue) > 1 and get_setting(db_path, "priority_auto", "on") == "on":
        entries = [
            dict(id=task.id, description=task.description,
                 deadline=task.deadline.isoformat() if task.deadline else None,
                 static=task.has_hard_deadline, estimated_hours=task.estimated_hours,
                 manual_rank=task.priority)
            for task in queue
        ]
        by_id = {task.id: task for task in queue}
        try:
            response = LLMClient(api_key=api_key, provider=provider).chat_json(
                system_prompt=(
                    "Rank these quantified tasks for use only during a planning conflict. "
                    "Use the manual rank as reference. Importance is independent of the due date. "
                    "Return JSON with order: an array containing every supplied id exactly once."
                ),
                user_prompt=json.dumps(entries, ensure_ascii=False),
            )
            ids = response.get("order")
            if not isinstance(ids, list) or len(ids) != len(by_id) or set(ids) != set(by_id):
                raise ValueError("Invalid task order")
            queue = [by_id[key] for key in ids]
        except (RuntimeError, ValueError, TypeError, AttributeError):
            success = False
    assign_priorities(queue)
    return success


def prepare_imported_tasks(tasks: list[Task], today: date) -> list[Task]:
    if len({task.id for task in tasks}) != len(tasks):
        raise ValueError("Duplicate task IDs in model output")
    new_ids = {task.id: uuid4().hex for task in tasks if task.planning_mode != "legacy"}
    for task in tasks:
        if task.planning_mode == "legacy":
            continue
        task.id = new_ids[task.id]
        task.prerequisites = [new_ids.get(item, item) for item in task.prerequisites]
        if task.start_date is None:
            task.start_date = task.deadline if task.is_reminder and task.deadline else today
            task.dates_inferred = task.dates_inferred or task.deadline is None
        if task.is_rankable:
            task.schedule_kind = task.schedule_kind or ("static" if task.deadline else "dynamic")
            if task.schedule_kind == "static" and task.deadline is None:
                raise ValueError(f"Static task requires a deadline: {task.description}")
        if task.deadline and task.start_date > task.deadline:
            raise ValueError(f"Start date is after the deadline: {task.description}")
        if task.is_reminder:
            task.total_amount = task.estimated_hours = task.unit_efficiency = 0.0
            task.task_type = "chore"
        elif task.planning_mode == "time":
            if not math.isfinite(task.estimated_hours) or task.estimated_hours <= 0:
                raise ValueError(f"Missing positive time budget: {task.description}")
            task.task_type = "other" if task.is_chore else task.task_type
            task.unit = "h"
            task.total_amount = task.estimated_hours
            task.unit_efficiency = 1.0
            task.suggested_daily_hours = task.estimated_hours if task.is_recurring else 0.0
        else:
            task.task_type = "other" if task.is_chore else task.task_type
            if task.is_milestone:
                task.total_amount = 1.0
                if task.estimated_hours > 0:
                    task.unit_efficiency = 1.0 / task.estimated_hours
            if (not math.isfinite(task.total_amount) or task.total_amount <= 0
                    or not math.isfinite(task.unit_efficiency) or task.unit_efficiency <= 0):
                raise ValueError(f"Missing measurable goal or effort estimate: {task.description}")
    return tasks


def planning_end(tasks: list[Task], today: date) -> date:
    active = [task for task in tasks if not task.stopped and not task.paused and not task.is_reminder]
    targets = [today]
    for task in active:
        if task.deadline is not None:
            targets.append(task.deadline)
            if task.schedule_kind == "dynamic":
                targets.append(max(today, task.start_date or today) + timedelta(days=6))
        else:
            targets.append(max(today, task.start_date or today) + timedelta(days=6))
    return max(targets)


def apply_soft_deadlines(tasks: list[Task], planning_start: date | None = None) -> list[Task]:
    start = planning_start or date.today()
    typed_daily_hours = {
        "memorize": 1.0,
        "exercise": 1.0,
        "reading": 1.0,
        "writing": 1.5,
        "project": 1.5,
        "other": 1.0,
    }
    existing_deadlines = [task.deadline for task in tasks if task.deadline]
    current_horizon = max(existing_deadlines, default=start + timedelta(days=21))

    for task in tasks:
        if task.planning_mode != "legacy" or task.is_recurring:
            continue
        if task.deadline is not None:
            continue
        base_daily = typed_daily_hours.get(task.task_type, 1.0)
        difficulty_boost = max(0, task.difficulty - 3) * 0.25
        target_daily_hours = min(2.5, base_daily + difficulty_boost)
        estimated_hours = max(task.estimated_hours, 1.0)
        desired_days = max(3, math.ceil(estimated_hours / target_daily_hours))
        desired_days = min(desired_days, 30)
        soft_deadline = min(start + timedelta(days=desired_days), current_horizon + timedelta(days=7))
        if soft_deadline <= start:
            soft_deadline = start + timedelta(days=3)
        task.deadline = soft_deadline
        days = max(1, (soft_deadline - start).days)
        task.suggested_daily_hours = max(task.suggested_daily_hours, estimated_hours / days)
        note = f"No explicit DDL; added a soft deadline at {soft_deadline.isoformat()} for steady daily progress."
        task.notes = f"{task.notes} {note}".strip() if task.notes else note
    return tasks


def merge_tasks(existing: list[Task], new_tasks: list[Task]) -> list[Task]:
    merged = list(existing)
    existing_ids = {task.id for task in merged}
    next_idx = len(merged) + 1
    for task in new_tasks:
        if task.id in existing_ids:
            task.id = f"task_{next_idx:03d}"
        while task.id in existing_ids:
            next_idx += 1
            task.id = f"task_{next_idx:03d}"
        existing_ids.add(task.id)
        merged.append(task)
        next_idx += 1
    return merged


def ensure_slots_cover_tasks(
    slots: dict[date, DailySlot],
    tasks: list[Task],
    workday_hours: float = 2.0,
    weekend_hours: float = 6.0,
    holiday_hours: float = 4.0,
    *,
    planning_day: date | None = None,
) -> dict[date, DailySlot]:
    today = planning_day or date.today()
    latest_deadline = planning_end(tasks, today)
    kept = {day: slot for day, slot in slots.items() if today <= day <= latest_deadline}
    if kept and len(kept) == (latest_deadline - today).days + 1:
        return kept
    extended = build_schedule(today, latest_deadline, workday_hours, weekend_hours, holiday_hours)
    # Keep persisted availability, including any manual busy hours.
    extended.update(kept)
    return extended


def get_schedule_hours(db_path: Path) -> tuple[float, float, float]:
    def read_float(key: str, default: float) -> float:
        raw = get_setting(db_path, key, str(default))
        try:
            return max(0.0, float(raw))
        except ValueError:
            return default

    return (
        read_float("desktop_workday_hours", 2.0),
        read_float("desktop_weekend_hours", 6.0),
        read_float("desktop_holiday_hours", 4.0),
    )


def set_schedule_hours(db_path: Path, workday: float, weekend: float, holiday: float):
    set_setting(db_path, "desktop_workday_hours", str(workday))
    set_setting(db_path, "desktop_weekend_hours", str(weekend))
    set_setting(db_path, "desktop_holiday_hours", str(holiday))


class StickyWindow:
    def __init__(self, root: tk.Tk, db_path: Path):
        self.root = root
        self.db_path = db_path
        self.tracker = DailyTracker(str(db_path), checkbox_ui=True)
        self.state = None
        self.active_plan = PlanResult()
        self.settings_window: tk.Toplevel | None = None
        self.preferences_window: tk.Toplevel | None = None
        self.language_window: tk.Toplevel | None = None
        self.nickname_window: tk.Toplevel | None = None
        self.opacity_window: tk.Toplevel | None = None
        self.create_window: tk.Toplevel | None = None
        self.manage_window: tk.Toplevel | None = None
        self.schedule_window: tk.Toplevel | None = None
        self.review_window: tk.Toplevel | None = None
        self.tray = None
        self.drag_x = 0
        self.drag_y = 0
        self.is_pinned = get_setting(self.db_path, "sticky_pinned", "off") == "on"
        self.pointer_inside = True
        self.task_canvas: tk.Canvas | None = None
        self.note_assets = {
            "clip": ImageTk.PhotoImage(icon("clip", size=26), master=root),
            "pinned": ImageTk.PhotoImage(icon("clip", selected=True, size=26), master=root),
            "unchecked": ImageTk.PhotoImage(icon("check"), master=root),
            "checked": ImageTk.PhotoImage(icon("check", selected=True), master=root),
            "plus": ImageTk.PhotoImage(icon("plus", size=18), master=root),
            "fold": ImageTk.PhotoImage(icon("fold", size=21), master=root),
        }

        self.root.title(tr(self.db_path, "title"))
        self.root.geometry("380x330+120+120")
        self.root.overrideredirect(True)
        self.root.configure(bg=COLORS["paper"])
        self.root.resizable(False, False)
        self.root.attributes("-topmost", self.is_pinned)
        self.root.bind("<Escape>", lambda _event: self.hide())
        self.root.protocol("WM_DELETE_WINDOW", self.close_app)

        self.root.bind("<Enter>", self._handle_mouse_enter)
        self.root.bind("<Leave>", self._handle_mouse_leave)
        self.apply_opacity()
        self.last_reminder_scan = None
        self.refresh()
        self.root.after(15000, self.poll_reminders)

    def poll_reminders(self):
        now = datetime.now()
        minute = now.replace(second=0, microsecond=0)
        if self.last_reminder_scan != minute:
            previous = self.last_reminder_scan
            self.last_reminder_scan = minute
            tasks, _ = load_plan_snapshot(self.db_path)
            day = self.tracker.checkin_day(now)
            due = []
            for task in tasks or []:
                if task.is_reminder:
                    scheduled = self.tracker.reminder_due(task, day)
                    if scheduled and scheduled <= now and (previous is None or previous < scheduled):
                        due.append(task)
            if self.state is None or self.state.date != day or due or previous is None or previous.date() != now.date():
                self.refresh()
                if self.tray and self.tray.icon.HAS_NOTIFICATION:
                    for task in due:
                        if not any(item.task_id == task.id and item.selected_tier for item in self.state.tasks):
                            self.tray.icon.notify(task.description, tr(self.db_path, "reminder_label"))
        self.root.after(15000, self.poll_reminders)

    def apply_opacity(self):
        opacity_text = get_setting(self.db_path, "sticky_opacity", "95")
        opacity = int(opacity_text) if opacity_text.isdigit() else 95
        if self.is_pinned and not self.pointer_inside:
            opacity = max(20, opacity // 2)
        self.root.attributes("-alpha", max(20, min(100, opacity)) / 100)

    def set_opacity_percent(self, value: int):
        set_setting(self.db_path, "sticky_opacity", str(value))
        self.apply_opacity()

    def _handle_mouse_enter(self, _event=None):
        self.pointer_inside = True
        self.apply_opacity()

    def _handle_mouse_leave(self, _event=None):
        self.root.after(120, self._dim_if_pointer_left)

    def _dim_if_pointer_left(self):
        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()
        left = self.root.winfo_rootx()
        top = self.root.winfo_rooty()
        right = left + self.root.winfo_width()
        bottom = top + self.root.winfo_height()
        self.pointer_inside = left <= x <= right and top <= y <= bottom
        self.apply_opacity()

    def get_modal_parent(self) -> tk.Tk | tk.Toplevel:
        if self.preferences_window and self.preferences_window.winfo_exists():
            return self.preferences_window
        if self.settings_window and self.settings_window.winfo_exists():
            return self.settings_window
        return self.root

    def close_modal_window(self, window: tk.Toplevel):
        if window and window.winfo_exists():
            window.destroy()

    def prepare_modal_window(
        self, window: tk.Toplevel, parent: tk.Tk | tk.Toplevel | None = None,
        *, size: tuple[int, int] | None = None,
    ):
        modal_parent = parent or self.root
        previous_grab = modal_parent.grab_current()
        window.withdraw()
        window.transient(modal_parent)
        parent_disabled = False
        try:
            modal_parent.attributes("-disabled", True)
            parent_disabled = True
        except tk.TclError:
            pass

        released = False

        def release_modal():
            nonlocal released
            if released:
                return
            released = True
            try:
                window.grab_release()
            except tk.TclError:
                pass
            if parent_disabled:
                try:
                    modal_parent.attributes("-disabled", False)
                    modal_parent.lift()
                    modal_parent.focus_force()
                    if previous_grab is modal_parent:
                        modal_parent.grab_set()
                except tk.TclError:
                    pass

        def close_window():
            release_modal()
            window.destroy()

        def on_destroy(event):
            if event.widget is window:
                release_modal()

        window.protocol("WM_DELETE_WINDOW", close_window)
        window.bind("<Destroy>", on_destroy, add="+")

        def show_centered():
            if not window.winfo_exists() or not modal_parent.winfo_exists():
                return
            window.update_idletasks()
            width, height = size or (window.winfo_reqwidth(), window.winfo_reqheight())
            parent_x, parent_y = modal_parent.winfo_rootx(), modal_parent.winfo_rooty()
            center_x = parent_x + modal_parent.winfo_width() // 2
            center_y = parent_y + modal_parent.winfo_height() // 2
            x, y = center_x - width // 2, center_y - height // 2
            # Keep popups inside the screen when the parent's center is on it.
            desktop_width, desktop_height = window.winfo_screenwidth(), window.winfo_screenheight()
            on_screen = 0 <= center_x < desktop_width and 0 <= center_y < desktop_height

            def place(left, top):
                if on_screen:
                    left = min(max(left, 0), max(0, desktop_width - width))
                    top = min(max(top, 0), max(0, desktop_height - height))
                window.geometry(f"{width}x{height}+{left}+{top}")
                return left, top

            frame_x, frame_y = place(x, y)
            window.deiconify()
            window.lift()
            window.grab_set()
            window.focus_force()

            def align_client():
                # Windows supplies the title-bar offsets when it maps the frame.
                if window.winfo_viewable():
                    dx = window.winfo_rootx() - frame_x
                    dy = window.winfo_rooty() - frame_y
                    if 0 <= dx <= 80 and 0 <= dy <= 100:
                        place(x - dx, y - dy)

            window.after(25, align_client)

        window.after_idle(show_centered)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self):
        self.root.withdraw()

    def close_app(self):
        self.root.quit()
        self.root.destroy()

    def toggle(self):
        if self.root.state() == "withdrawn":
            self.refresh()
            self.show()
        else:
            self.hide()

    def current_greeting(self) -> str:
        hour = datetime.now().hour
        if hour < 11:
            key = "greeting_morning"
        elif hour < 18:
            key = "greeting_noon"
        else:
            key = "greeting_evening"
        return tr(self.db_path, key, nickname=get_nickname(self.db_path))

    def toggle_pin(self):
        self.is_pinned = not self.is_pinned
        set_setting(self.db_path, "sticky_pinned", "on" if self.is_pinned else "off")
        self.root.attributes("-topmost", self.is_pinned)
        self.render()
        self._dim_if_pointer_left()

    def refresh(self):
        tasks, slots = load_plan_snapshot(self.db_path)
        if tasks:
            hours = get_schedule_hours(self.db_path)
            current_slots = ensure_slots_cover_tasks(slots or {}, tasks, *hours, planning_day=self.tracker.today)
            self.tracker.settle_past_days()
            completed = self.work_completed(tasks)
            before_rank = [task.priority for task in tasks]
            assign_priorities(priority_queue(tasks, self.archived_ids()))
            plan = build_plan(tasks, current_slots, completed)
            if current_slots != slots or before_rank != [task.priority for task in tasks]:
                save_plan_snapshot(self.db_path, tasks, current_slots, plan)
            self.active_plan = plan
            self.state = self.tracker.get_or_create_today(plan=plan, tasks=tasks)
        else:
            self.active_plan = PlanResult()
            self.state = self.tracker.get_or_create_today()
        self.render()

    def archived_ids(self):
        return {entry["task"]["id"] for entry in TrackerStorage(self.db_path).completed_tasks()}

    def work_completed(self, tasks=None):
        storage = TrackerStorage(self.db_path)
        today = self.tracker.today
        completed = storage.get_settled_amounts(today)
        archived = self.archived_ids()
        if tasks is None:
            tasks, _ = load_plan_snapshot(self.db_path)
        defer_until_settlement = getattr(self.tracker, "checkbox_ui", False)
        state = None if defer_until_settlement else storage.get_checkin_state(today)
        amounts = {}
        if state:
            for item in state.tasks:
                if item.selected_tier:
                    tier = "ideal" if item.selected_tier == "checked" else item.selected_tier
                    amounts[item.task_id] = (item.actual_amount if tier == "actual"
                                             else getattr(item, f"tier_{tier}"))
        for task in tasks or []:
            if not task.is_rankable or task.is_recurring:
                continue
            if task.id in archived:
                completed[task.id] = task.total_amount
            elif completed.get(task.id, 0) + (amounts.get(task.id) or 0) >= task.total_amount - 1e-7:
                day = (storage.completion_date(task.id, task.total_amount, today)
                       if defer_until_settlement else today)
                storage.archive_task(task, day or today)
                completed[task.id] = task.total_amount
        return completed

    def save_task_changes(self, tasks, slots):
        slots = ensure_slots_cover_tasks(slots or {}, tasks, *get_schedule_hours(self.db_path), planning_day=self.tracker.today)
        completed = self.work_completed(tasks)
        assign_priorities(priority_queue(tasks, self.archived_ids()))
        save_plan_snapshot(self.db_path, tasks, slots, build_plan(tasks, slots, completed))
        self.refresh()
        self.render_manage_tasks()

    def change_rank(self, task_id, offset=None):
        tasks, slots = load_plan_snapshot(self.db_path)
        if not tasks:
            return
        current = next((task for task in tasks if task.id == task_id), None)
        archived = self.archived_ids()
        if (current is None or not current.is_rankable or current.id in archived
                or current.stopped or current.paused):
            return
        if offset is None:
            current.priority = None if current.priority == 0 else 0
        elif current.priority == 0:
            urgent = [task for task in tasks if task.priority == 0 and task.is_rankable
                      and task.id not in archived and not task.stopped and not task.paused]
            index = urgent.index(current)
            if not 0 <= index + offset < len(urgent):
                return
            left, right = tasks.index(current), tasks.index(urgent[index + offset])
            tasks[left], tasks[right] = tasks[right], tasks[left]
        else:
            queue = priority_queue(tasks, archived)
            index = next((i for i, task in enumerate(queue) if task.id == task_id), None)
            if index is None or not 0 <= index + offset < len(queue):
                return
            queue[index], queue[index + offset] = queue[index + offset], queue[index]
            assign_priorities(queue)
        self.save_task_changes(tasks, slots)

    def change_deadline(self, task_id, complete=False):
        tasks, slots = load_plan_snapshot(self.db_path)
        task = next((task for task in tasks or [] if task.id == task_id), None)
        if task is None or not task.is_rankable or not task.has_hard_deadline or task.deadline is None:
            return
        parent = self.manage_window if self.manage_window and self.manage_window.winfo_exists() else self.root
        title = tr(self.db_path, "complete_late" if complete else "extend_deadline")
        prompt = tr(self.db_path, "completion_date_prompt" if complete else "deadline_date_prompt")
        today = date.today()
        default = today if complete else max(today, task.deadline + timedelta(days=1))
        raw = simpledialog.askstring(title, prompt, initialvalue=default.isoformat(), parent=parent)
        if raw is None:
            return
        try:
            selected = date.fromisoformat(raw.strip())
            if complete:
                if not (task.start_date or date.min) <= selected <= today:
                    raise ValueError
                TrackerStorage(self.db_path).archive_task(task, selected)
            else:
                if selected <= task.deadline or selected < today:
                    raise ValueError
                task.deadline_history = [*task.deadline_history, task.deadline.isoformat()]
                task.deadline = selected
        except ValueError:
            messagebox.showerror(title, tr(self.db_path, "invalid_date"), parent=parent)
            return
        self.save_task_changes(tasks, slots)

    def open_completed_tasks(self):
        window = tk.Toplevel(self.root)
        window.title(tr(self.db_path, "completed_history"))
        window.configure(bg=COLORS["paper"])
        self.prepare_modal_window(window, self.manage_window or self.get_modal_parent(), size=(480, 420))
        view = tk.Text(window, bg=COLORS["card"], fg=COLORS["ink"], wrap="word",
                       font=("Microsoft YaHei UI", 10), relief="flat", padx=12, pady=12)
        view.pack(fill="both", expand=True, padx=14, pady=14)
        records = TrackerStorage(self.db_path).completed_tasks()
        for entry in records:
            task = Task.from_dict(entry["task"])
            dates = " → ".join([*task.deadline_history, *([task.deadline.isoformat()] if task.deadline else [])])
            view.insert("end", f"{entry['date']}  {task.description}\n{task.total_amount:g} {task.unit}")
            if dates:
                view.insert("end", f"  ·  {dates}")
            view.insert("end", "\n\n")
        if not records:
            view.insert("end", tr(self.db_path, "no_review"))
        view.configure(state="disabled")

    def open_rank_settings(self):
        window = tk.Toplevel(self.root)
        window.title(tr(self.db_path, "rank_settings"))
        window.configure(bg=COLORS["paper"], padx=16, pady=14)
        parent = self.manage_window or self.get_modal_parent()
        self.prepare_modal_window(window, parent)
        automatic = tk.BooleanVar(value=get_setting(self.db_path, "priority_auto", "on") == "on")
        insertion = tk.StringVar(value=get_setting(self.db_path, "priority_insert", "front"))
        tk.Checkbutton(window, text=tr(self.db_path, "rank_auto"), variable=automatic,
                       bg=COLORS["paper"], fg=COLORS["ink"]).pack(anchor="w")
        tk.Label(window, text=tr(self.db_path, "rank_note"), wraplength=300, justify="left",
                 bg=COLORS["paper"], fg=COLORS["muted"]).pack(anchor="w", pady=(0, 8))
        for code in ("front", "back"):
            tk.Radiobutton(window, text=tr(self.db_path, f"rank_{code}"), variable=insertion, value=code,
                           bg=COLORS["paper"], fg=COLORS["ink"]).pack(anchor="w")

        def save():
            set_setting(self.db_path, "priority_auto", "on" if automatic.get() else "off")
            set_setting(self.db_path, "priority_insert", insertion.get())
            window.destroy()

        styled_button(window, text=tr(self.db_path, "save"), command=save).pack(fill="x", pady=(8, 0))

    def delete_current_tasks(self):
        confirmed = messagebox.askyesno(
            tr(self.db_path, "confirm_delete_title"),
            tr(self.db_path, "confirm_delete_body"),
            parent=self.root,
        )
        if confirmed:
            clear_current_tasks(self.db_path, self.tracker.today)
            self.refresh()
            if self.manage_window and self.manage_window.winfo_exists():
                self.manage_window.destroy()
                self.manage_window = None

    def delete_one_task(self, task_id: str):
        tasks, slots = load_plan_snapshot(self.db_path)
        if not tasks:
            return
        remaining = [task for task in tasks if task.id != task_id]
        if not remaining:
            clear_current_tasks(self.db_path, self.tracker.today)
        else:
            workday, weekend, holiday = get_schedule_hours(self.db_path)
            updated_tasks = apply_soft_deadlines(remaining)
            updated_slots = ensure_slots_cover_tasks(slots or {}, updated_tasks, workday, weekend, holiday, planning_day=self.tracker.today)
            completed = self.work_completed()
            plan = build_plan(updated_tasks, updated_slots, completed)
            save_plan_snapshot(self.db_path, updated_tasks, updated_slots, plan)

        self.refresh()
        self.render_manage_tasks()

    def stop_task(self, task_id: str):
        self.change_task_status(task_id, stopped=True, paused=False)

    def change_task_status(self, task_id: str, **changes):
        tasks, slots = load_plan_snapshot(self.db_path)
        if not tasks:
            return
        updated = [replace(task, **changes) if task.id == task_id else task for task in tasks]
        hours = get_schedule_hours(self.db_path)
        slots = ensure_slots_cover_tasks(slots or {}, updated, *hours, planning_day=self.tracker.today)
        completed = self.work_completed()
        save_plan_snapshot(self.db_path, updated, slots, build_plan(updated, slots, completed))
        self.refresh()
        self.render_manage_tasks()

    def open_manage_tasks(self):
        if self.manage_window and self.manage_window.winfo_exists():
            self.manage_window.lift()
            self.manage_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.manage_window = window
        window.title(tr(self.db_path, "manage_tasks"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(650, 700))
        self.render_manage_tasks()

    def open_create_import_tasks(self, parent=None):
        if self.create_window and self.create_window.winfo_exists():
            self.create_window.lift()
            self.create_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.create_window = window
        window.title(tr(self.db_path, "create_import"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, parent or self.get_modal_parent(), size=(500, 430))

        tk.Label(
            window,
            text=tr(self.db_path, "create_import"),
            bg=COLORS["paper"],
            fg=COLORS["ink"],
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(anchor="w", padx=14, pady=(12, 8))

        task_text = tk.Text(window, height=8, wrap="word")
        task_text.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        task_text.insert("1.0", tr(self.db_path, "task_placeholder"))

        selected_file_var = tk.StringVar(value="")
        file_row = tk.Frame(window, bg=COLORS["paper"])
        file_row.pack(fill="x", padx=14, pady=(0, 8))
        styled_button(
            file_row,
            text=tr(self.db_path, "choose_file"),
            command=lambda: self.choose_task_file(selected_file_var),
        ).pack(side="left")
        tk.Label(
            file_row,
            textvariable=selected_file_var,
            bg=COLORS["paper"],
            fg=COLORS["muted"],
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(8, 0))

        status_var = tk.StringVar(value="")
        tk.Label(
            window,
            textvariable=status_var,
            bg=COLORS["paper"],
            fg=COLORS["muted"],
            wraplength=430,
        ).pack(fill="x", padx=14, pady=(0, 8))

        styled_button(
            window,
            text=tr(self.db_path, "run_import"),
            command=lambda: self.create_or_import_task(
                task_text.get("1.0", "end").strip(),
                selected_file_var.get(),
                status_var,
            ),
        ).pack(fill="x", padx=14, pady=(0, 14))

    def render_manage_tasks(self):
        window = self.manage_window
        if not window or not window.winfo_exists():
            return
        for child in window.winfo_children():
            child.destroy()

        tk.Label(
            window,
            text=tr(self.db_path, "manage_tasks"),
            bg=COLORS["paper"],
            fg=COLORS["ink"],
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(anchor="w", padx=14, pady=(12, 8))

        tasks, _slots = load_plan_snapshot(self.db_path)
        if not tasks:
            tk.Label(
                window,
                text=tr(self.db_path, "no_saved_tasks"),
                bg=COLORS["paper"],
                fg=COLORS["muted"],
                font=("Microsoft YaHei UI", 11),
            ).pack(expand=True)
        else:
            list_shell = tk.Frame(window, bg=COLORS["paper"])
            list_shell.pack(fill="both", expand=True, padx=14, pady=(0, 10))
            canvas = tk.Canvas(list_shell, bg=COLORS["paper"], highlightthickness=0)
            scroll = tk.Scrollbar(list_shell, command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            list_frame = tk.Frame(canvas, bg=COLORS["paper"])
            view = canvas.create_window(0, 0, window=list_frame, anchor="nw")
            list_frame.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.bind("<Configure>", lambda event: canvas.itemconfigure(view, width=event.width))
            archived = self.archived_ids()
            ranks = {task.id: index for index, task in enumerate(priority_queue(tasks, archived), 1)}
            visible_tasks = [task for task in tasks if task.id not in archived]
            visible_tasks.sort(key=lambda task: 0 if task.priority == 0 else ranks.get(task.id, len(tasks) + 1))
            for task in visible_tasks:
                row = tk.Frame(list_frame, bg=COLORS["card"], highlightbackground=COLORS["paper_dark"], highlightthickness=1)
                row.pack(fill="x", pady=4)
                tag = f" · {tr(self.db_path, 'recurring_tag')}" if task.is_recurring else ""
                deadline = task.deadline.isoformat() if task.deadline else tr(self.db_path, "open_ended")
                if task.is_reminder:
                    due = task.start_date or task.deadline
                    when = due.isoformat() if due else ""
                    if task.reminder_time:
                        when += " " + task.reminder_time.strftime("%H:%M")
                    details = f"{tr(self.db_path, 'reminder_label')} · {when}"
                    if due and due < date.today() and not task.is_recurring:
                        checkin = self.tracker.storage.get_checkin_state(due)
                        checked = checkin and any(
                            item.task_id == task.id and item.selected_tier for item in checkin.tasks
                        )
                        result = "reminder_completed" if checked else "reminder_expired"
                        details += f" · {tr(self.db_path, result)}"
                else:
                    details = f"{task.total_amount:g} {task.unit} · {deadline}"
                if task.stopped:
                    details += f" · {tr(self.db_path, 'stopped_task')}"
                elif task.paused:
                    details += f" · {tr(self.db_path, 'paused_task')}"
                if task.is_rankable:
                    kind = "static_task" if task.has_hard_deadline else "dynamic_task"
                    rank = tr(self.db_path, "rank_urgent") if task.priority == 0 else ranks.get(task.id, "—")
                    details = f"{tr(self.db_path, kind)} · {rank} · {details}"
                    status = task.deadline_status(date.today())
                    if status:
                        details += f" · {tr(self.db_path, status)}"
                text = f"{task.description}\n{details}{tag}"
                tk.Label(
                    row,
                    text=text,
                    bg=COLORS["card"],
                    fg=COLORS["ink"],
                    anchor="w",
                    justify="left",
                    wraplength=300,
                    font=("Microsoft YaHei UI", 10, "bold"),
                ).pack(side="left", fill="x", expand=True, padx=8, pady=8)
                if task.is_rankable and not task.stopped:
                    controls = tk.Frame(row, bg=COLORS["card"])
                    controls.pack(side="right", padx=5, pady=4)
                    label = "rank_normal" if task.priority == 0 else "rank_urgent"
                    styled_button(controls, text=tr(self.db_path, label),
                                  command=lambda task_id=task.id: self.change_rank(task_id)).grid(row=0, column=0)
                    if not task.paused and (task.priority == 0 or task.id in ranks):
                        for column, (label, step) in enumerate((("rank_up", -1), ("rank_down", 1)), 1):
                            styled_button(controls, text=tr(self.db_path, label),
                                          command=lambda task_id=task.id, step=step:
                                              self.change_rank(task_id, step)).grid(row=0, column=column)
                    if task.has_hard_deadline:
                        styled_button(controls, text=tr(self.db_path, "extend_deadline"),
                                      command=lambda task_id=task.id: self.change_deadline(task_id)).grid(row=1, column=0)
                        if task.deadline_status(date.today()) and not task.is_recurring:
                            styled_button(controls, text=tr(self.db_path, "complete_late"),
                                          command=lambda task_id=task.id:
                                              self.change_deadline(task_id, complete=True)).grid(row=1, column=1)
                if not task.stopped and (task.is_rankable or task.is_recurring or (not task.is_reminder and task.deadline is None)):
                    styled_button(
                        row, text=tr(self.db_path, "stop_task"),
                        command=lambda task_id=task.id: self.stop_task(task_id), width=5,
                    ).pack(side="right", padx=4, pady=8)
                    styled_button(
                        row, text=tr(self.db_path, "resume_task" if task.paused else "pause_task"),
                        command=lambda task_id=task.id, paused=task.paused:
                            self.change_task_status(task_id, paused=not paused),
                        width=6,
                    ).pack(side="right", padx=4, pady=8)
                else:
                    styled_button(
                        row, text=tr(self.db_path, "delete_one"),
                        command=lambda task_id=task.id: self.delete_one_task(task_id), width=8,
                    ).pack(side="right", padx=8, pady=8)

        bottom = tk.Frame(window, bg=COLORS["paper"])
        bottom.pack(fill="x", padx=14, pady=(0, 14))
        styled_button(bottom, text=tr(self.db_path, "new_task"),
                      command=lambda: self.open_create_import_tasks(window)).pack(fill="x", pady=(0, 8))
        styled_button(bottom, text=tr(self.db_path, "rank_settings"),
                      command=self.open_rank_settings).pack(fill="x", pady=(0, 8))
        styled_button(bottom, text=tr(self.db_path, "completed_history"), command=self.open_completed_tasks).pack(fill="x", pady=(0, 8))
        styled_button(bottom, text=tr(self.db_path, "delete_tasks"), command=self.delete_current_tasks).pack(fill="x", pady=(0, 8))
        styled_button(bottom, text=tr(self.db_path, "close_settings"), command=lambda: self.close_modal_window(window)).pack(fill="x")

    def open_language_settings(self):
        if self.language_window and self.language_window.winfo_exists():
            self.language_window.lift()
            self.language_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.language_window = window
        window.title(tr(self.db_path, "set_language"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(300, 180))

        tk.Label(window, text=tr(self.db_path, "set_language"), bg=COLORS["paper"], fg=COLORS["ink"], font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=14, pady=(12, 12))
        lang_var = tk.StringVar(value=get_language(self.db_path))

        def change_language():
            set_language(self.db_path, lang_var.get())
            self.refresh()
            if self.tray:
                self.tray.refresh_menu()
            if self.settings_window and self.settings_window.winfo_exists():
                self.settings_window.destroy()
                self.settings_window = None

        for code in ("zh", "en"):
            tk.Radiobutton(
                window,
                text=DESKTOP_TEXT[get_language(self.db_path)][code],
                value=code,
                variable=lang_var,
                command=change_language,
                bg=COLORS["paper"],
                fg=COLORS["ink"],
                activebackground=COLORS["paper"],
                selectcolor=COLORS["card"],
                font=("Microsoft YaHei UI", 11, "bold"),
            ).pack(anchor="w", padx=18, pady=4)

    def open_nickname_settings(self):
        if self.nickname_window and self.nickname_window.winfo_exists():
            self.nickname_window.lift()
            self.nickname_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.nickname_window = window
        window.title(tr(self.db_path, "set_nickname"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(330, 190))

        tk.Label(window, text=tr(self.db_path, "set_nickname"), bg=COLORS["paper"], fg=COLORS["ink"], font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=14, pady=(12, 12))
        nickname_var = tk.StringVar(value=get_nickname(self.db_path))
        tk.Entry(window, textvariable=nickname_var).pack(fill="x", padx=14, pady=(0, 10))
        status_var = tk.StringVar(value="")
        tk.Label(window, textvariable=status_var, bg=COLORS["paper"], fg=COLORS["muted"]).pack(fill="x", padx=14, pady=(0, 8))

        def save_nickname():
            set_nickname(self.db_path, nickname_var.get())
            status_var.set(tr(self.db_path, "saved"))
            self.refresh()

        styled_button(window, text=tr(self.db_path, "save"), command=save_nickname).pack(fill="x", padx=14, pady=(0, 14))

    def open_opacity_settings(self):
        if self.opacity_window and self.opacity_window.winfo_exists():
            self.opacity_window.lift()
            self.opacity_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.opacity_window = window
        window.title(tr(self.db_path, "set_opacity"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(360, 180))

        tk.Label(window, text=tr(self.db_path, "set_opacity"), bg=COLORS["paper"], fg=COLORS["ink"], font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=14, pady=(12, 12))
        opacity_value = int(get_setting(self.db_path, "sticky_opacity", "95"))
        opacity_scale = tk.Scale(
            window,
            from_=40,
            to=100,
            orient="horizontal",
            resolution=5,
            bg=COLORS["paper"],
            highlightthickness=0,
            command=lambda value: self.set_opacity_percent(int(float(value))),
        )
        opacity_scale.set(opacity_value)
        opacity_scale.pack(fill="x", padx=14, pady=(0, 12))

    def open_schedule_settings(self):
        if self.schedule_window and self.schedule_window.winfo_exists():
            self.schedule_window.lift()
            self.schedule_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.schedule_window = window
        window.title(tr(self.db_path, "adjust_schedule"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(380, 230))

        tk.Label(window, text=tr(self.db_path, "adjust_schedule"), bg=COLORS["paper"], fg=COLORS["ink"], font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=14, pady=(12, 12))
        workday_h, weekend_h, holiday_h = get_schedule_hours(self.db_path)
        hours_vars = {
            "workday": tk.StringVar(value=str(workday_h)),
            "weekend": tk.StringVar(value=str(weekend_h)),
            "holiday": tk.StringVar(value=str(holiday_h)),
        }
        hours_frame = tk.Frame(window, bg=COLORS["paper"])
        hours_frame.pack(fill="x", padx=14, pady=(0, 14))
        for label, key in ((tr(self.db_path, "workday_h"), "workday"), (tr(self.db_path, "weekend_h"), "weekend"), (tr(self.db_path, "holiday_h"), "holiday")):
            block = tk.Frame(hours_frame, bg=COLORS["paper"])
            block.pack(side="left", expand=True, fill="x", padx=2)
            tk.Label(block, text=label, bg=COLORS["paper"], fg=COLORS["ink"]).pack(anchor="w")
            tk.Entry(block, textvariable=hours_vars[key], width=8).pack(fill="x")

        status_var = tk.StringVar(value="")
        tk.Label(window, textvariable=status_var, bg=COLORS["paper"], fg=COLORS["muted"]).pack(fill="x", padx=14, pady=(0, 8))

        def save_hours():
            try:
                workday = max(0.0, float(hours_vars["workday"].get()))
                weekend = max(0.0, float(hours_vars["weekend"].get()))
                holiday = max(0.0, float(hours_vars["holiday"].get()))
            except ValueError:
                status_var.set(tr(self.db_path, "bad_hours"))
                return
            set_schedule_hours(self.db_path, workday, weekend, holiday)
            tasks, existing_slots = load_plan_snapshot(self.db_path)
            if tasks:
                today = self.tracker.today
                busy = {day.isoformat(): slot.manual_busy_hours for day, slot in (existing_slots or {}).items()
                        if slot.manual_busy_hours}
                slots = build_schedule(today, planning_end(tasks, today), workday, weekend, holiday, busy)
                completed = self.work_completed()
                plan = build_plan(tasks, slots, completed)
                save_plan_snapshot(self.db_path, tasks, slots, plan)
                self.refresh()
            status_var.set(tr(self.db_path, "saved"))

        styled_button(window, text=tr(self.db_path, "save"), command=save_hours).pack(fill="x", padx=14, pady=(0, 14))

    def open_review(self):
        if self.review_window and self.review_window.winfo_exists():
            self.review_window.lift()
            self.review_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.review_window = window
        window.title(tr(self.db_path, "review"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.get_modal_parent(), size=(420, 410))

        tk.Label(window, text=tr(self.db_path, "review"), bg=COLORS["paper"], fg=COLORS["ink"], font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=14, pady=(12, 8))
        lang = get_language(self.db_path)
        yesterday = self.tracker.get_yesterday_summary(lang)
        tasks, _slots = load_plan_snapshot(self.db_path)
        progress = self.tracker.get_progress_summary(tasks or [], lang) if tasks else ""
        content = []
        if self.active_plan.warnings:
            content.append("\n".join(self.active_plan.warnings))
        if yesterday:
            content.append(f"{tr(self.db_path, 'yesterday_review')}\n{yesterday}")
        if progress:
            content.append(f"{tr(self.db_path, 'progress_review')}\n{progress}")
        text = "\n\n".join(content) if content else tr(self.db_path, "no_review")
        review = tk.Text(window, bg=COLORS["card"], fg=COLORS["ink"], wrap="word",
                         relief="flat", padx=10, pady=10, font=("Microsoft YaHei UI", 10))
        review.insert("1.0", text)
        review.configure(state="disabled")
        review.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        # ── "View AI Analysis" button ────────────────────────────
        def show_rationale():
            rationale = self._load_rationale()
            if rationale:
                self._show_rationale(rationale, parent=window)
            else:
                messagebox.showinfo(
                    tr(self.db_path, "ai_analysis_title"),
                    tr(self.db_path, "no_rationale"),
                    parent=window,
                )

        styled_button(
            window,
            text=tr(self.db_path, "view_ai_rationale"),
            command=show_rationale,
        ).pack(fill="x", padx=14, pady=(0, 10))

    def open_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            self.settings_window.focus_force()
            return

        window = tk.Toplevel(self.root)
        self.settings_window = window
        window.title(tr(self.db_path, "settings"))
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, self.root, size=(360, 248))

        title = tk.Label(
            window,
            text=tr(self.db_path, "settings"),
            bg=COLORS["paper"],
            fg=COLORS["ink"],
            font=("Microsoft YaHei UI", 16, "bold"),
        )
        title.pack(anchor="w", padx=14, pady=(12, 12))

        buttons = [
            ("user_settings", self.open_user_settings),
            ("system_settings", self.open_system_settings),
            ("manage_tasks", self.open_manage_tasks),
        ]
        for key, command in buttons:
            styled_button(window, text=tr(self.db_path, key), command=command).pack(fill="x", padx=14, pady=(0, 10))

    def open_preferences(self, key, options):
        if self.preferences_window and self.preferences_window.winfo_exists():
            self.preferences_window.lift()
            return
        parent = self.get_modal_parent()
        window = tk.Toplevel(self.root)
        self.preferences_window = window
        window.title(tr(self.db_path, key))
        window.configure(bg=COLORS["paper"], padx=18, pady=16)
        self.prepare_modal_window(window, parent)
        tk.Label(window, text=tr(self.db_path, key), bg=COLORS["paper"], fg=COLORS["ink"],
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w", pady=(0, 12))
        for label, command in options:
            styled_button(window, text=tr(self.db_path, label), command=command, padx=20, pady=6).pack(
                fill="x", pady=(0, 8),
            )

    def open_user_settings(self):
        self.open_preferences("user_settings", [
            ("settle_settings", self.open_settlement_settings),
            ("set_nickname", self.open_nickname_settings),
            ("adjust_schedule", self.open_schedule_settings),
        ])

    def open_system_settings(self):
        self.open_preferences("system_settings", [
            ("set_language", self.open_language_settings),
            ("set_opacity", self.open_opacity_settings),
        ])

    def open_settlement_settings(self):
        parent = self.get_modal_parent()
        title = tr(self.db_path, "settle_settings")
        raw = simpledialog.askstring(
            title, tr(self.db_path, "settle_prompt"), parent=parent,
            initialvalue=self.tracker.storage.settlement_time.strftime("%H:%M"),
        )
        if raw is None:
            return
        try:
            cutoff = datetime.strptime(raw.strip(), "%H:%M").time()
        except ValueError:
            messagebox.showerror(title, tr(self.db_path, "settle_error"), parent=parent)
            return
        self.tracker.storage.settlement_time = cutoff
        self.refresh()

    def choose_task_file(self, selected_file_var: tk.StringVar):
        file_path = filedialog.askopenfilename(
            parent=self.create_window or self.root,
            title=tr(self.db_path, "file_title"),
            filetypes=(
                (tr(self.db_path, "file_documents"), "*.pdf *.docx *.txt *.md"),
                ("PDF", "*.pdf"),
                ("Word", "*.docx"),
                ("Text", "*.txt *.md"),
                (tr(self.db_path, "file_all"), "*.*"),
            ),
        )
        if file_path:
            selected_file_var.set(file_path)

    def create_or_import_task(
        self,
        raw_text: str,
        file_path: str,
        status_var: tk.StringVar,
    ):
        if not raw_text and not file_path:
            status_var.set(tr(self.db_path, "need_input"))
            return
        api_key = os.environ.get("DEEPSEEK_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            status_var.set(tr(self.db_path, "missing_key"))
            return

        workday, weekend, holiday = get_schedule_hours(self.db_path)
        lang = get_language(self.db_path)

        try:
            if file_path:
                status_var.set(tr(self.db_path, "parsing_file"))
                self.root.update_idletasks()
                doc = parse_document(file_path)
                analyze_input = f"{doc.raw_text}\n\n{raw_text}" if raw_text else doc.raw_text
            else:
                analyze_input = raw_text

            existing_tasks, existing_slots = load_plan_snapshot(self.db_path)
            existing_context = build_existing_tasks_context(existing_tasks)

            status_var.set(tr(self.db_path, "analyzing"))
            self.root.update_idletasks()
            provider = "deepseek" if os.environ.get("DEEPSEEK_API_KEY") else "openai"

            # ── Detect goal vs. quantified task ────────────────────
            is_goal = self._is_goal_input(analyze_input)

            if is_goal:
                full_input = analyze_input
                if existing_context:
                    full_input = f"{existing_context}\n\nUser's new goal:\n{analyze_input}"
                result = decompose_goal(full_input, api_key=api_key, provider=provider, language=lang)
                new_tasks = result.get("tasks", [])
                goal_rationale = result.get("rationale", "")
                analysis_warnings = result.get("warnings", [])
            else:
                full_input = analyze_input
                if existing_context:
                    full_input = f"{existing_context}\n\nUser's new request to turn into schedulable tasks:\n{analyze_input}"
                analyzer = TaskAnalyzer(api_key=api_key, provider=provider)
                analysis = analyzer.analyze(full_input, language=lang)
                new_tasks = analysis.tasks
                goal_rationale = ""
                analysis_warnings = getattr(analysis, "warnings", [])

            if not new_tasks:
                error = "\n".join(analysis_warnings) or "No tasks extracted"
                status_var.set(tr(self.db_path, "failed", error=error))
                return

            prepare_imported_tasks(new_tasks, date.today())
            inferred = [task for task in new_tasks if task.dates_inferred]
            if inferred:
                details = "\n".join(
                    f"{task.description}: {task.start_date} → {task.deadline or tr(self.db_path, 'open_ended')}"
                    for task in inferred
                )
                if not messagebox.askokcancel(
                    tr(self.db_path, "confirm_dates"),
                    tr(self.db_path, "confirm_dates_body") + "\n\n" + details,
                    parent=self.get_modal_parent(),
                ):
                    status_var.set(tr(self.db_path, "cancelled_dates"))
                    return
            archived = {entry["task"]["id"] for entry in TrackerStorage(self.db_path).completed_tasks()}
            ranked = rank_on_import(self.db_path, existing_tasks or [], new_tasks, archived, api_key, provider)
            if not ranked:
                analysis_warnings = [*analysis_warnings, tr(self.db_path, "rank_fallback")]
            merged = apply_soft_deadlines(merge_tasks(existing_tasks or [], new_tasks))
            slots = ensure_slots_cover_tasks(existing_slots or {}, merged, workday, weekend, holiday, planning_day=self.tracker.today)
            action = tr(self.db_path, "imported" if existing_tasks else "created")
            completed = self.work_completed(merged)
            plan = build_plan(merged, slots, completed)

            # ── Generate plan rationale via LLM ────────────────────
            schedule_text = self._summarize_plan(plan)
            workload_tasks = [
                task for task in merged if not task.is_reminder and not task.stopped and not task.paused
            ]
            if workload_tasks and any(not task.is_reminder for task in new_tasks):
                try:
                    plan.rationale = generate_plan_rationale(
                        tasks=workload_tasks,
                        schedule_summary=schedule_text,
                        warnings=plan.warnings,
                        api_key=api_key,
                        provider=provider,
                        language=lang,
                    )
                except Exception:
                    plan.rationale = goal_rationale or ""

            save_plan_snapshot(self.db_path, merged, slots, plan)
            set_schedule_hours(self.db_path, workday, weekend, holiday)
            status_key = "done_with_warnings" if plan.warnings else "done"
            status = tr(self.db_path, status_key, action=action, count=len(new_tasks))
            status_var.set("\n".join([status, *analysis_warnings]))
            self.refresh()
            self.render_manage_tasks()

            # ── Show rationale popup ───────────────────────────────
            if plan.rationale:
                self._show_rationale(plan.rationale)
        except Exception as exc:
            status_var.set(tr(self.db_path, "failed", error=exc))

    @staticmethod
    def _is_goal_input(text: str) -> bool:
        """Heuristic: detect if input is a vague goal vs a quantified task or short chore."""
        import re
        goal_keywords = [
            "入门", "学会", "掌握", "做一个", "开发", "手搓", "搭建",
            "学习", "准备", "备考", "复习", "通过",
            "learn", "build", "create", "master", "study", "prepare",
            "develop", "make a", "get started",
        ]
        if re.search(r'提醒|每天|每周|每星期|\b(remind|daily|weekly|every)\b', text.lower()):
            return False
        has_quantity = bool(re.search(
            r'\d+\s*(个|篇|页|道|题|小时|分钟|米|公里|km|words|pages|problems|hours|minutes|h\b)',
            text.lower()
        ))
        # Very short inputs (<=8 words) with no goal keywords are chores / simple tasks
        has_goal_word = any(kw in text.lower() for kw in goal_keywords)
        return has_goal_word and not has_quantity

    @staticmethod
    def _summarize_plan(plan: PlanResult) -> str:
        """Build a text summary of the daily plan for rationale generation."""
        lines = []
        for day in plan.days:
            if not day.allocations:
                continue
            tasks_str = "; ".join(
                f"{a.description} ({a.hours:.1f}h)" for a in day.allocations
            )
            lines.append(f"{day.date} ({day.day_of_week}): {tasks_str}")
        if not lines:
            return "No allocations in the plan."
        return "\n".join(lines[:14])  # Limit to avoid token overflow

    def _show_rationale(self, text: str, parent: tk.Toplevel | None = None):
        """Display the planning rationale in a popup window."""
        window = tk.Toplevel(self.root)
        window.title("AI Plan Explanation")
        window.configure(bg=COLORS["paper"])
        window.attributes("-topmost", True)
        self.prepare_modal_window(window, parent or self.get_modal_parent(), size=(480, 400))

        tk.Label(
            window,
            text="Plan Reasoning",
            bg=COLORS["paper"],
            fg=COLORS["ink"],
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(anchor="w", padx=14, pady=(12, 8))

        frame = tk.Frame(window, bg=COLORS["paper"])
        frame.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        text_widget = tk.Text(
            frame,
            wrap="word",
            bg=COLORS["card"],
            fg=COLORS["ink"],
            font=("Microsoft YaHei UI", 10),
            relief="flat",
            borderwidth=0,
        )
        text_widget.insert("1.0", text)
        text_widget.configure(state="disabled")
        text_widget.pack(fill="both", expand=True)

        styled_button(
            window,
            text="OK",
            command=lambda: self.close_modal_window(window),
        ).pack(fill="x", padx=14, pady=(0, 14))

    def _load_rationale(self) -> str:
        """Load the plan rationale from the saved plan snapshot."""
        if not self.db_path.exists():
            return ""
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT value FROM user_settings WHERE key = ?",
                ("plan_snapshot",),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return ""
        try:
            data = json.loads(row["value"])
            plan_json = data.get("plan_json", {})
            return plan_json.get("rationale", "")
        except (json.JSONDecodeError, KeyError):
            return ""

    def render(self):
        self.root.title(tr(self.db_path, "title"))
        for child in self.root.winfo_children():
            child.destroy()

        ribbon = tk.Frame(self.root, bg=COLORS["accent"], height=4)
        ribbon.pack(fill="x")
        header = tk.Frame(self.root, bg=COLORS["paper"])
        header.pack(fill="x", padx=16, pady=(12, 8))
        clip = tk.Button(
            header, image=self.note_assets["pinned" if self.is_pinned else "clip"], command=self.toggle_pin,
            bg=COLORS["button"] if self.is_pinned else COLORS["paper"],
            activebackground=COLORS["button_active"], bd=0, highlightthickness=0,
            relief="flat", cursor="hand2", padx=3, pady=3, takefocus=True,
        )
        clip.pack(side="left", padx=(0, 8))
        clip.bind("<Return>", lambda _event: self.toggle_pin())
        label = "unpin_window" if self.is_pinned else "pin_window"
        clip.bind("<Enter>", lambda _event: self._handle_mouse_enter())
        clip_caption = tk.Label(header, bg=COLORS["paper"], fg=COLORS["muted"],
                                text=tr(self.db_path, label), font=("Microsoft YaHei UI", 8))
        clip_caption.pack(side="left")
        styled_button(header, text=tr(self.db_path, "hide_note"), command=self.hide, width=5).pack(side="right", padx=(4, 0))
        styled_button(header, text=tr(self.db_path, "settings"), command=self.open_settings).pack(side="right")

        heading = tk.Frame(self.root, bg=COLORS["paper"])
        heading.pack(fill="x", padx=16, pady=(0, 7))
        title = tk.Label(heading, text=tr(self.db_path, "title"), bg=COLORS["paper"],
                         fg=COLORS["ink"], font=("Microsoft YaHei UI", 17, "bold"))
        title.pack(side="left")
        day = tk.Label(heading, text=self.state.date.isoformat() if self.state else "",
                       bg=COLORS["paper"], fg=COLORS["muted"], font=("Microsoft YaHei UI", 9))
        day.pack(side="right", anchor="s", pady=2)
        for handle in (ribbon, header, heading, title, day, clip_caption):
            handle.bind("<ButtonPress-1>", self._start_drag)
            handle.bind("<B1-Motion>", self._drag)

        self.render_due_tasks()

        body = tk.Frame(self.root, bg=COLORS["paper"])
        body.pack(fill="x", padx=12, pady=6)
        self.task_canvas = None

        if not self.state or not self.state.tasks:
            empty = tk.Label(
                body,
                text=tr(self.db_path, "empty_plan"),
                bg=COLORS["paper"],
                fg=COLORS["muted"],
                justify="center",
                font=("Microsoft YaHei UI", 11),
            )
            empty.pack(expand=True)
        else:
            canvas = tk.Canvas(body, bg=COLORS["paper"], highlightthickness=0, borderwidth=0)
            scrollbar = tk.Scrollbar(body, orient="vertical", command=canvas.yview)
            scroll_frame = tk.Frame(canvas, bg=COLORS["paper"])
            window_id = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
            canvas.configure(yscrollcommand=scrollbar.set)
            canvas.pack(side="left", fill="x", expand=True)
            self.task_canvas = canvas

            def update_scroll_region(_event=None):
                canvas.configure(scrollregion=canvas.bbox("all"))
                canvas.itemconfigure(window_id, width=canvas.winfo_width())

            canvas.bind("<Configure>", update_scroll_region)
            scroll_frame.bind("<Configure>", update_scroll_region)
            canvas.bind("<MouseWheel>", self._on_task_scroll)
            scroll_frame.bind("<MouseWheel>", self._on_task_scroll)

            for item in self.state.tasks:
                self._render_task_card(scroll_frame, item)

            self.root.update_idletasks()
            # Keep the note compact; longer lists scroll.
            card_count = len(self.state.tasks)
            fixed_card_height = max(47, max(
                (child.winfo_reqheight() + 9 for child in scroll_frame.winfo_children()), default=47,
            ))
            body_height = min(card_count, 4) * fixed_card_height + 4
            canvas.configure(height=body_height)
            if card_count > 4:
                scrollbar.pack(side="right", fill="y")
            else:
                scrollbar.pack_forget()

            done = sum(1 for item in self.state.tasks if item.selected_tier)
            footer = tk.Label(
                self.root,
                text=tr(self.db_path, "progress", done=done, total=len(self.state.tasks)),
                bg=COLORS["paper"],
                fg=COLORS["muted"],
            )
            footer.pack(fill="x", padx=12, pady=(0, 4))

        bottom = tk.Frame(self.root, bg=COLORS["paper"])
        bottom.pack(fill="x", padx=16, pady=(0, 8))
        corner = tk.Label(self.root, image=self.note_assets["fold"], bg=COLORS["paper"], bd=0)
        corner.place(relx=1, rely=1, anchor="se")
        create = styled_button(
            bottom, text=tr(self.db_path, "new_task"), image=self.note_assets["plus"], compound="left",
            command=self.open_create_import_tasks, bg=COLORS["accent"], activebackground=COLORS["accent_hover"],
            fg=COLORS["card"], padx=10, pady=5,
        )
        create.pack(side="left", fill="x", expand=True, padx=(0, 6))
        review = styled_button(bottom, text=tr(self.db_path, "review"), command=self.open_review, padx=10, pady=5)
        review.pack(side="left", padx=(0, 5))
        refresh = styled_button(bottom, text=tr(self.db_path, "refresh"), command=self.refresh, padx=10, pady=5)
        refresh.pack(side="left")
        self.adjust_window_height()

    def render_due_tasks(self):
        tasks, _ = load_plan_snapshot(self.db_path)
        if not tasks:
            return
        today = date.today()
        archived = self.archived_ids()
        due = [
            task for task in tasks
            if task.is_rankable and task.has_hard_deadline and task.deadline
            and task.id not in archived and not task.stopped and not task.paused
            and 0 <= (today - task.deadline).days <= 1
        ]
        if not due:
            return
        task = due[0]
        bar = tk.Frame(self.root, bg=COLORS["button"])
        bar.pack(fill="x", padx=16, pady=(0, 4))
        label = tr(self.db_path, task.deadline_status(today) or "static_task")
        tk.Label(bar, text=f"{label} · {task.description}", bg=COLORS["button"],
                 fg=COLORS["ink"], wraplength=150, justify="left").pack(side="left", padx=7, pady=4)
        styled_button(bar, text=tr(self.db_path, "extend_deadline"),
                      command=lambda: self.change_deadline(task.id)).pack(side="right", padx=4)
        if task.deadline_status(today) and not task.is_recurring:
            styled_button(bar, text=tr(self.db_path, "complete_late"),
                          command=lambda: self.change_deadline(task.id, complete=True)).pack(side="right")
        if len(due) > 1:
            styled_button(bar, text=f"+{len(due) - 1}", command=self.open_manage_tasks).pack(side="right")

    def _on_task_scroll(self, event):
        if self.task_canvas:
            self.task_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def adjust_window_height(self):
        self.root.update_idletasks()
        requested = self.root.winfo_reqheight() + 3
        screen_limit = max(260, min(1040, self.root.winfo_screenheight() - 80))
        height = min(max(235, requested), screen_limit)
        self.root.geometry(f"380x{height}")

    def _render_task_card(self, parent: tk.Widget, item):
        checked = bool(item.selected_tier)
        background = COLORS["checked_paper"] if checked else COLORS["card"]
        row = tk.Frame(parent, bg=background, highlightbackground=COLORS["paper_dark"], highlightthickness=1)
        row.pack(fill="x", pady=4)
        toggle = tk.Button(
            row, image=self.note_assets["checked" if checked else "unchecked"],
            command=lambda: self.toggle_checkin(item.task_id),
            bg=background, activebackground=background, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=background, highlightcolor=COLORS["green"],
            cursor="hand2", takefocus=True, padx=4, pady=4,
        )
        toggle.pack(side="left", padx=(8, 2), pady=6)
        toggle.bind("<Return>", lambda _event: self.toggle_checkin(item.task_id))
        label = tk.Label(
            row, text=item.description, bg=background, fg=COLORS["green" if checked else "ink"],
            justify="left", anchor="w", wraplength=285, font=("Microsoft YaHei UI", 10, "bold"),
        )
        if item.checkin_mode != "reminder" and item.tier_ideal > 0:
            amount = tk.Label(row, text=f"{item.tier_ideal:.3g} {item.unit}", bg=background,
                              fg=COLORS["muted"], font=("Microsoft YaHei UI", 9))
            amount.pack(side="right", padx=8)
        label.pack(side="left", fill="both", expand=True, padx=(2, 10), pady=8)
        label.bind("<Button-1>", lambda _event: self.toggle_checkin(item.task_id))
        for child in (row, toggle, label):
            child.bind("<MouseWheel>", self._on_task_scroll)

    def toggle_checkin(self, task_id: str):
        if self.state and self.tracker.toggle_checkin(self.state, task_id):
            offset = self.task_canvas.yview()[0] if self.task_canvas else 0.0
            self.refresh()
            if self.task_canvas and offset:
                self.task_canvas.yview_moveto(offset)
        elif self.state and self.state.date != self.tracker.today:
            self.refresh()

    def _start_drag(self, event):
        if self.is_pinned:
            return
        # Drag only from header area — buttons/settings already excluded
        self.drag_x = event.x
        self.drag_y = event.y

    def _drag(self, event):
        if self.is_pinned:
            return
        x = self.root.winfo_pointerx() - self.drag_x
        y = self.root.winfo_pointery() - self.drag_y
        self.root.geometry(f"+{x}+{y}")

class TrayController:
    def __init__(self, sticky: StickyWindow):
        self.sticky = sticky
        self.sticky.tray = self
        self.icon = pystray.Icon(
            "task_planner_agent",
            tray_icon(),
            tr(self.sticky.db_path, "tray_title"),
            self._menu(),
        )

    def _menu(self):
        return pystray.Menu(
            pystray.MenuItem(tr(self.sticky.db_path, "tray_toggle"), self._toggle),
            pystray.MenuItem(tr(self.sticky.db_path, "refresh"), self._refresh),
            pystray.MenuItem(tr(self.sticky.db_path, "settings"), self._open_settings),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(tr(self.sticky.db_path, "close_app"), self._quit),
        )

    def refresh_menu(self):
        self.icon.title = tr(self.sticky.db_path, "tray_title")
        self.icon.menu = self._menu()
        self.icon.update_menu()

    def run(self):
        thread = threading.Thread(target=self.icon.run, daemon=True)
        thread.start()

    def _call_ui(self, func):
        self.sticky.root.after(0, func)

    def _toggle(self, _icon=None, _item=None):
        self._call_ui(self.sticky.toggle)

    def _refresh(self, _icon=None, _item=None):
        self._call_ui(self.sticky.refresh)

    def _open_settings(self, _icon=None, _item=None):
        self._call_ui(self.sticky.open_settings)

    def _quit(self, _icon=None, _item=None):
        self.icon.stop()
        self._call_ui(self.sticky.close_app)


def main():
    root = tk.Tk()
    sticky = StickyWindow(root, DEFAULT_DB)
    tray = TrayController(sticky)
    tray.run()
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
