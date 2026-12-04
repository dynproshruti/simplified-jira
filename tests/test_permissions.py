"""Unit tests for ticket permission rules, moves and overdue logic."""
from datetime import date, timedelta

from conftest import make_ticket
from models import (
    Sprint, Ticket, active_sprint, can_change_status, can_delete, can_set_owner,
    can_view, change_type, db, delete_ticket, move_problem, move_ticket,
)


# ---------- visibility / simple rules ----------

def test_ticket_team_is_owner_team_else_creator_team(manager, employee, other_team_employee):
    t = make_ticket(employee)
    assert t.team_id == employee.team_id
    t.owner = other_team_employee
    assert t.team_id == other_team_employee.team_id


def test_can_view(manager, employee, other_team_employee):
    mine = make_ticket(employee)
    theirs = make_ticket(other_team_employee)
    assert can_view(employee, mine)
    assert not can_view(employee, theirs)
    assert can_view(manager, theirs)  # managers see all teams


def test_only_manager_sets_owner_and_deletes(manager, employee):
    assert can_set_owner(manager) and can_delete(manager)
    assert not can_set_owner(employee) and not can_delete(employee)


def test_can_change_status(manager, employee, employee2):
    owned = make_ticket(employee, owner=employee)
    unassigned = make_ticket(employee)
    assert can_change_status(employee, owned)
    assert not can_change_status(employee2, owned)
    assert can_change_status(manager, owned)
    assert not can_change_status(employee, unassigned)
    assert can_change_status(manager, unassigned)


# ---------- move_problem ----------

def test_anyone_moves_backlog_to_sprint_todo(sprint, employee, employee2):
    t = make_ticket(employee, owner=employee)
    assert move_problem(employee2, t, "To Do", sprint) is None


def test_backlog_to_in_progress_needs_status_right(sprint, manager, employee, employee2):
    t = make_ticket(employee, owner=employee)
    assert move_problem(employee2, t, "In Progress", sprint) is not None
    assert move_problem(employee, t, "In Progress", sprint) is None
    assert move_problem(manager, t, "Done", sprint) is None


def test_unassigned_in_sprint_only_manager(sprint, manager, employee):
    t = make_ticket(employee, sprint=sprint)
    assert "manager" in move_problem(employee, t, "In Progress", sprint)
    assert move_problem(manager, t, "In Progress", sprint) is None
    # moving an unassigned To Do ticket back to the Backlog is not a status change
    assert move_problem(employee, t, "Backlog", sprint) is None


def test_sprint_to_backlog_rules(sprint, manager, employee, employee2):
    t = make_ticket(employee, owner=employee, sprint=sprint, status="In Progress")
    assert move_problem(employee2, t, "Backlog", sprint) is not None
    assert move_problem(employee, t, "Backlog", sprint) is None
    t.status = "Done"
    assert move_problem(employee, t, "Backlog", sprint) is not None
    assert move_problem(manager, t, "Backlog", sprint) is None


def test_only_manager_moves_out_of_done(sprint, manager, employee):
    t = make_ticket(employee, owner=employee, sprint=sprint, status="Done")
    assert "Only a manager" in move_problem(employee, t, "In Review", sprint)
    assert move_problem(manager, t, "In Review", sprint) is None


def test_owner_can_mark_done(sprint, employee, employee2):
    t = make_ticket(employee, owner=employee, sprint=sprint, status="In Review")
    assert move_problem(employee, t, "Done", sprint) is None
    assert move_problem(employee2, t, "Done", sprint) is not None


def test_move_rejects_other_team_unknown_column_and_no_sprint(sprint, employee, other_team_employee):
    t = make_ticket(other_team_employee, owner=other_team_employee)
    assert move_problem(employee, t, "To Do", sprint) is not None
    mine = make_ticket(employee, owner=employee)
    assert move_problem(employee, mine, "Nowhere", sprint) is not None
    assert move_problem(employee, mine, None, sprint) is not None
    assert move_problem(employee, mine, "To Do", None) == "There is no active sprint."


def test_move_rejects_ticket_in_closed_sprint(sprint, manager, employee):
    old = Sprint(name="Sprint 0", start_date=date(2020, 1, 1), end_date=date(2020, 1, 14))
    db.session.add(old)
    t = make_ticket(employee, owner=employee, sprint=old)
    assert move_problem(manager, t, "Done", sprint) is not None


# ---------- move_ticket ----------

def test_move_into_sprint_fills_empty_dates_only(sprint, employee):
    t = make_ticket(employee, owner=employee)
    move_ticket(t, "To Do", sprint, employee)
    assert (t.sprint, t.start_date, t.end_date) == (sprint, sprint.start_date, sprint.end_date)

    kept = make_ticket(employee, owner=employee, end_date=date(2030, 5, 5))
    move_ticket(kept, "In Progress", sprint, employee)
    assert kept.start_date == sprint.start_date
    assert kept.end_date == date(2030, 5, 5)  # never overwritten
    assert kept.status == "In Progress"


def test_move_to_backlog_resets_status_and_dates(sprint, employee):
    t = make_ticket(employee, owner=employee)
    move_ticket(t, "In Progress", sprint, employee)
    db.session.commit()
    move_ticket(t, "Backlog", sprint, employee)
    db.session.commit()
    assert t.sprint is None and t.status == "To Do"
    assert t.start_date is None and t.end_date is None
    actions = [(h.action, h.old_value, h.new_value) for h in t.history]
    assert actions == [
        ("sprint", "Backlog", "Sprint 1"), ("status", "To Do", "In Progress"),
        ("sprint", "Sprint 1", "Backlog"), ("status", "In Progress", "To Do"),
    ]


# ---------- overdue / sprint / type changes ----------

def test_overdue():
    today = date(2026, 12, 4)
    t = Ticket(status="In Progress", end_date=date(2026, 12, 3))
    assert t.is_overdue(today)
    t.end_date = today  # ends today: not overdue yet
    assert not t.is_overdue(today)
    t.end_date, t.status = date(2026, 12, 1), "Done"
    assert not t.is_overdue(today)
    assert not Ticket(status="To Do", end_date=None).is_overdue(today)


def test_active_sprint_includes_end_day():
    s = Sprint(name="S", start_date=date(2026, 12, 3), end_date=date(2026, 12, 16))
    db.session.add(s)
    db.session.commit()
    assert active_sprint(date(2026, 12, 16)) == s
    assert active_sprint(date(2026, 12, 3)) == s
    assert active_sprint(date(2026, 12, 17)) is None


def test_story_to_other_type_unlinks_defects(employee):
    story = make_ticket(employee, type="Story")
    defect = make_ticket(employee, type="Defect", linked_story=story)
    change_type(story, "Task")
    db.session.commit()
    db.session.refresh(defect)
    assert defect.linked_story_id is None


def test_defect_to_other_type_clears_link(employee):
    story = make_ticket(employee, type="Story")
    defect = make_ticket(employee, type="Defect", linked_story=story)
    change_type(defect, "Task")
    assert defect.linked_story is None


def test_delete_story_unlinks_defects_and_deletes_history(manager, employee):
    from models import TicketHistory, add_history
    story = make_ticket(employee, type="Story")
    defect = make_ticket(employee, type="Defect", linked_story=story)
    add_history(story, employee, "created", None, "To Do")
    db.session.commit()
    delete_ticket(story)
    db.session.commit()
    db.session.refresh(defect)
    assert defect.linked_story_id is None
    assert TicketHistory.query.count() == 0
