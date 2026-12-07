"""Dashboard numbers. No Flask here: the route in app.py picks the filters,
these functions choose the tickets and count them."""
from datetime import date, timedelta

from sqlalchemy import func, or_

from models import (
    DONE, PRIORITIES, STATUSES, TICKET_TYPES, Sprint, Ticket, TicketHistory, User, db,
    visible_tickets,
)

ALL_SPRINTS = "all"
TREND_WEEKS_ALL = 8  # weeks shown in the weekly chart when "All sprints" is picked
HIGH_PRIORITIES = ("Critical", "High")


def dashboard_tickets(user, sprint, active, team_id=None, employee_id=None):
    """Tickets counted on the dashboard.

    - Employees: only tickets they own (team/employee filters are ignored).
    - Managers: all teams, or one team, or one employee's owned tickets.
    - `sprint` is a Sprint or ALL_SPRINTS. Backlog tickets are included for the
      active sprint and for "All sprints", not for an older sprint.
    """
    if user.is_manager:
        q = visible_tickets(user, team_id)
        if employee_id is not None:
            q = q.filter(Ticket.owner_id == employee_id)
    else:
        q = Ticket.query.filter(Ticket.owner_id == user.id)
    if sprint != ALL_SPRINTS:
        if active is not None and sprint.id == active.id:
            q = q.filter(or_(Ticket.sprint_id == sprint.id, Ticket.sprint_id.is_(None)))
        else:
            q = q.filter(Ticket.sprint_id == sprint.id)
    return q.order_by(Ticket.id).all()


def done_dates(tickets):
    """{ticket id: date it was last moved to Done}, from ticket history.
    Only tickets that are Done now are included."""
    ids = [t.id for t in tickets if t.status == DONE]
    if not ids:
        return {}
    rows = (db.session.query(TicketHistory.ticket_id, func.max(TicketHistory.created_at))
            .filter(TicketHistory.ticket_id.in_(ids),
                    TicketHistory.action == "status",
                    TicketHistory.new_value == DONE)
            .group_by(TicketHistory.ticket_id)
            .all())
    return {ticket_id: when.date() for ticket_id, when in rows}


def card_numbers(tickets, today):
    """The seven number cards. Open = any status except Done (Backlog counts as open)."""
    open_tickets = [t for t in tickets if t.status != DONE]
    total, done = len(tickets), len(tickets) - len(open_tickets)
    ages = [(today - t.created_at.date()).days for t in open_tickets]
    return {
        "total": total,
        "open": len(open_tickets),
        "done": done,
        "done_pct": round(100 * done / total) if total else 0,
        "overdue": sum(1 for t in tickets if t.is_overdue(today)),
        "high_open": sum(1 for t in open_tickets if t.priority in HIGH_PRIORITIES),
        "defects_open": sum(1 for t in open_tickets if t.type == "Defect"),
        "avg_open_age": round(sum(ages) / len(ages), 1) if ages else None,
    }


def count_open_by(tickets, field, values):
    """Open tickets counted by `field` (e.g. priority), in the order of `values`."""
    counts = {v: 0 for v in values}
    for t in tickets:
        if t.status != DONE and getattr(t, field) in counts:
            counts[getattr(t, field)] += 1
    return counts


def work_per_employee(tickets):
    """Per owner: number of tickets in each status. Only active users who own
    at least one of the tickets appear (managers included). Sorted by name."""
    rows = {}
    for t in tickets:
        if t.owner is None or not t.owner.active:
            continue
        counts = rows.setdefault(t.owner.id, {"name": t.owner.name, **{s: 0 for s in STATUSES}})
        counts[t.status] += 1
    return sorted(rows.values(), key=lambda r: r["name"].lower())


def sprint_progress(tickets, sprint):
    """Done vs remaining tickets per sprint. One sprint, or (ALL_SPRINTS) one bar
    per sprint, oldest first. Backlog tickets are not in a sprint, so not counted."""
    sprints = Sprint.query.order_by(Sprint.start_date, Sprint.id).all() if sprint == ALL_SPRINTS else [sprint]
    rows = []
    for s in sprints:
        in_sprint = [t for t in tickets if t.sprint_id == s.id]
        done = sum(1 for t in in_sprint if t.status == DONE)
        rows.append({"name": s.name, "done": done, "remaining": len(in_sprint) - done})
    return rows


def week_start(day):
    return day - timedelta(days=day.weekday())  # Monday


def weekly_trend(tickets, finished_on, sprint, today):
    """Tickets created and tickets moved to Done, per week (weeks start Monday).
    One sprint: the weeks of that sprint. All sprints: the last 8 weeks."""
    if sprint == ALL_SPRINTS:
        last = week_start(today)
        first = last - timedelta(weeks=TREND_WEEKS_ALL - 1)
    else:
        first, last = week_start(sprint.start_date), week_start(sprint.end_date)
    weeks = []
    w = first
    while w <= last:
        weeks.append(w)
        w += timedelta(weeks=1)
    created = {w: 0 for w in weeks}
    done = {w: 0 for w in weeks}
    for t in tickets:
        w = week_start(t.created_at.date())
        if w in created:
            created[w] += 1
        if t.id in finished_on:
            w = week_start(finished_on[t.id])
            if w in done:
                done[w] += 1
    return [{"week": w, "created": created[w], "done": done[w]} for w in weeks]


def employee_choices(team_id=None):
    """Active users a manager can pick in the employee filter."""
    q = User.query.filter_by(active=True)
    if team_id is not None:
        q = q.filter_by(team_id=team_id)
    return q.order_by(User.name).all()


def dashboard_data(user, sprint, active, team_id=None, employee_id=None, today=None):
    """Everything the dashboard page shows."""
    today = today or date.today()
    tickets = dashboard_tickets(user, sprint, active, team_id, employee_id)
    return {
        "cards": card_numbers(tickets, today),
        "by_priority": count_open_by(tickets, "priority", list(reversed(PRIORITIES))),
        "by_type": count_open_by(tickets, "type", TICKET_TYPES),
        "per_employee": work_per_employee(tickets) if user.is_manager else [],
        "progress": sprint_progress(tickets, sprint),
        "trend": weekly_trend(tickets, done_dates(tickets), sprint, today),
    }
