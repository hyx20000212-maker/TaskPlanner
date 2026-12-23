"""Allocate flexible work with deadline feasibility and balanced daily utilization."""
from collections import deque
from dataclasses import dataclass
from datetime import timedelta

from planning_engine.models import DailyPlan, PlanResult, TaskAllocation, TaskProgress

EPS = 1e-7


@dataclass
class Edge:
    target: int
    reverse: int
    capacity: float
    cost: float


class Network:
    def __init__(self, size):
        self.edges = [[] for _ in range(size)]

    def add(self, a, b, capacity, cost=0.0):
        edge = Edge(b, len(self.edges[b]), capacity, cost)
        self.edges[b].append(Edge(a, len(self.edges[a]), 0.0, -cost))
        self.edges[a].append(edge)
        return edge

    def fill(self, source, sink):
        """Use shortest residual paths so earlier assignments can move to other days."""
        delivered = 0.0
        while True:
            distance = [float("inf")] * len(self.edges)
            distance[source] = 0.0
            parents = [None] * len(self.edges)
            queue = deque([source])
            queued = {source}
            while queue:
                current = queue.popleft()
                queued.remove(current)
                if current == sink:
                    continue
                for edge in self.edges[current]:
                    score = distance[current] + edge.cost
                    if edge.target == source or edge.capacity <= EPS or score + EPS >= distance[edge.target]:
                        continue
                    distance[edge.target] = score
                    parents[edge.target] = (current, edge)
                    if edge.target not in queued:
                        queue.append(edge.target)
                        queued.add(edge.target)
            if parents[sink] is None:
                return delivered
            path = []
            cursor = sink
            while cursor != source:
                current, edge = parents[cursor]
                path.append(edge)
                cursor = current
            quantity = min(edge.capacity for edge in path)
            for edge in path:
                edge.capacity -= quantity
                self.edges[edge.target][edge.reverse].capacity += quantity
            delivered += quantity


def allocate(jobs, days, already_used, *, ranked=False, smooth=False, stages=()):
    """Return (hours per job/day, totals per job) for the provided date windows."""
    source = len(jobs) + len(days)
    sink = source + 1
    network = Network(sink + 1)
    day_edges = {}
    for day_index, day in enumerate(days):
        capacity = day.available_hours * 0.90
        occupied = already_used[day.date]
        remaining = max(0.0, capacity - occupied)
        target = len(jobs) + day_index
        if smooth and remaining > EPS:
            # Marginal cost rises as a day's percentage of usable capacity rises.
            # Twenty equal capacity bands let free capacity spread over the window.
            bands = 20
            for band in range(bands):
                network.add(target, sink, remaining / bands,
                            (occupied + (band + 0.5) * remaining / bands) / capacity)
        else:
            network.add(target, sink, remaining)
    for index, (_, hours, first, last) in enumerate(jobs):
        for day_index, day in enumerate(days):
            if first <= day.date <= last:
                day_edges[index, day_index] = network.add(index, len(jobs) + day_index, min(hours, 4.0))

    requests = []
    for index, (_, hours, _, _) in enumerate(jobs):
        request = network.add(source, index, hours)
        requests.append(request)
        if ranked or index + 1 in stages:
            network.fill(source, sink)
            # Freeze completed quantities while residual edges can still move their dates.
            for previous, pending in enumerate(requests):
                if isinstance(pending, Edge):
                    requests[previous] = pending.capacity
                    pending.capacity = 0.0
    network.fill(source, sink)
    totals = [hours - (request.capacity if isinstance(request, Edge) else request)
              for (_, hours, _, _), request in zip(jobs, requests)]
    allocations = {
        key: network.edges[edge.target][edge.reverse].capacity
        for key, edge in day_edges.items()
        if network.edges[edge.target][edge.reverse].capacity > EPS
    }
    return allocations, totals


def compact_small_fragments(work, days, already_used):
    """Move a few minutes into another allocation of the same task if space allows."""
    used = [already_used[day.date] for day in days]
    for (_, day_index), hours in work.items():
        used[day_index] += hours
    for (job_index, day_index), hours in sorted(list(work.items()), key=lambda entry: entry[1]):
        if hours >= 0.10 or work.get((job_index, day_index)) != hours:
            continue
        for target, day in enumerate(days):
            existing = work.get((job_index, target), 0.0)
            if (target == day_index or existing < 0.10 or existing + hours > 4.0 + EPS
                    or used[target] + hours > day.available_hours * 0.90 + EPS):
                continue
            work[job_index, target] = existing + hours
            del work[job_index, day_index]
            used[target] += hours
            used[day_index] -= hours
            break


def plan_flexible(tasks, slots, baseline, order=None):
    if not tasks:
        return baseline
    days = baseline.days or [DailyPlan(day, slot.day_of_week, slot.available_hours)
                            for day, slot in sorted(slots.items())]
    first_day, last_day = days[0].date, days[-1].date
    base_hours = {day.date: day.total_allocated_hours for day in days}
    jobs = []
    for task in tasks:
        start = max(first_day, task.start_date or first_day)
        end = task.deadline or start + timedelta(days=6)
        if task.is_recurring:
            jobs.extend((task, task.total_amount / task.unit_efficiency, day.date, day.date)
                        for day in days if day.date <= end and task.occurs_on(day.date))
        else:
            jobs.append((task, task.total_amount / task.unit_efficiency, start, end))
    jobs.sort(key=lambda job: (job[3], job[2], job[0].id))
    hard = [job for job in jobs if job[0].has_hard_deadline or job[0].is_recurring]
    flexible = [job for job in jobs if not job[0].has_hard_deadline and not job[0].is_recurring]
    soft = [job for job in flexible if job[0].deadline]
    open_ended = [job for job in flexible if not job[0].deadline]

    _, hard_totals = allocate(hard, days, base_hours)
    if any(total + EPS < job[1] for total, job in zip(hard_totals, hard)):
        manual_order = order or {task.id: index for index, task in enumerate(tasks)}
        hard.sort(key=lambda job: (
            job[0].priority if job[0].priority is not None else float("inf"),
            job[3], manual_order.get(job[0].id, len(tasks)),
        ))
        _, hard_totals = allocate(hard, days, base_hours, ranked=True)
    committed = [(task, total, first, last)
                 for (task, _, first, last), total in zip(hard, hard_totals)]
    admissions = committed + soft + open_ended
    _, quotas = allocate(admissions, days, base_hours, stages=(len(hard), len(hard) + len(soft)))
    jobs = hard + soft + open_ended
    totals = hard_totals + quotas[len(hard):]
    balanced = [(task, total, first, last) for (task, _, first, last), total in zip(jobs, totals)]
    work, _ = allocate(balanced, days, base_hours, smooth=True)
    compact_small_fragments(work, days, base_hours)

    progress = dict(baseline.progress)
    warnings = list(baseline.warnings)
    demand = {task.id: task.total_amount for task in tasks if not task.is_recurring}
    for task, hours, _, _ in jobs:
        if task.is_recurring:
            demand[task.id] = demand.get(task.id, 0.0) + hours * task.unit_efficiency
    for task in tasks:
        progress[task.id] = TaskProgress(task.id, task.description, task.task_type,
                                          demand.get(task.id, 0.0), task.unit)

    def add_work(items, assigned):
        for (index, day_index), hours in assigned.items():
            task = items[index][0]
            amount = hours * task.unit_efficiency
            days[day_index].allocations.append(TaskAllocation(
                task.id, task.description, task.task_type, amount, task.unit, hours, task.difficulty,
            ))
            state = progress[task.id]
            state.completed += amount
            state.total_hours += hours

    add_work(jobs, work)
    late = []
    for (task, requested, start, end), total in zip(jobs, totals):
        shortfall = requested - total
        if shortfall <= EPS:
            continue
        if task.deadline or task.is_recurring:
            warnings.append(f"Task '{task.description}' has {shortfall:.2f}h not scheduled by deadline ({end}).")
        if task.deadline and not task.has_hard_deadline and not task.is_recurring:
            late.append((task, shortfall, max(start, end + timedelta(days=1)), last_day))
    if late:
        occupied = {day.date: day.total_allocated_hours for day in days}
        _, late_totals = allocate(late, days, occupied)
        late_balanced = [(task, total, start, end)
                         for (task, _, start, end), total in zip(late, late_totals)]
        late_work, _ = allocate(late_balanced, days, occupied, smooth=True)
        add_work(late, late_work)
    return PlanResult(days=days, progress=progress, warnings=warnings)
