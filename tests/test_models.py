"""Unit tests for model logic: passwords, deactivation, seed."""
from datetime import date

from conftest import make_user
from models import Setting, Sprint, Team, Ticket, TicketHistory, User, deactivate_user, password_problem, db
from seed import seed


def test_password_rule():
    assert password_problem("1234567") is not None
    assert password_problem("") is not None
    assert password_problem(None) is not None
    assert password_problem("12345678") is None


def test_password_is_hashed(employee):
    assert employee.password_hash != "Password123"
    assert employee.check_password("Password123")
    assert not employee.check_password("wrong")


def test_ticket_key(manager):
    t = Ticket(title="x", type="Task", priority="Low", creator=manager)
    db.session.add(t)
    db.session.commit()
    assert t.key == f"TKT-{t.id}"


def _ticket(creator, owner, status, sprint=None):
    t = Ticket(title=f"{status} ticket", type="Task", priority="Medium", status=status,
               creator=creator, owner=owner, sprint=sprint,
               start_date=sprint.start_date if sprint else None,
               end_date=sprint.end_date if sprint else None)
    db.session.add(t)
    return t


def test_deactivate_moves_unfinished_tickets_to_backlog(manager, employee):
    sprint = Sprint(name="Sprint 1", start_date=date(2026, 12, 3), end_date=date(2026, 12, 16))
    db.session.add(sprint)
    in_progress = _ticket(manager, employee, "In Progress", sprint)
    backlog = _ticket(manager, employee, "To Do")
    done = _ticket(manager, employee, "Done", sprint)
    db.session.commit()

    deactivate_user(employee, changed_by=manager)
    db.session.commit()

    assert employee.active is False
    assert in_progress.owner is None and in_progress.sprint is None
    assert in_progress.status == "To Do"
    assert in_progress.start_date is None and in_progress.end_date is None
    assert backlog.owner is None
    # Done tickets keep their owner and sprint
    assert done.owner is employee and done.sprint is sprint and done.status == "Done"

    actions = {(h.action, h.old_value, h.new_value) for h in in_progress.history}
    assert ("owner", "Employee 1", None) in actions
    assert ("sprint", "Sprint 1", "Backlog") in actions
    assert ("status", "In Progress", "To Do") in actions
    assert [h.action for h in backlog.history] == ["owner"]
    assert done.history == []


def test_seed_creates_data_and_is_safe_to_rerun():
    today = date(2026, 12, 3)
    seed(today=today)
    seed(today=today)  # second run must not duplicate anything

    assert Team.query.count() == 1
    assert User.query.count() == 3
    assert User.query.filter_by(email="manager@example.com").one().is_manager
    assert User.query.filter_by(email="emp1@example.com").one().check_password("ChangeMe123!")
    assert db.session.get(Setting, 1).sprint_length_days == 14
    sprint = Sprint.query.one()
    assert (sprint.name, sprint.start_date, sprint.end_date) == ("Sprint 1", today, date(2026, 12, 16))

    tickets = Ticket.query.all()
    assert len(tickets) == 8
    assert {t.type for t in tickets} == {"Feature", "Story", "Task", "Defect"}
    assert {t.status for t in tickets} == {"To Do", "In Progress", "In Review", "Done"}
    for t in tickets:
        if t.sprint is None:  # Backlog: To Do, no dates
            assert t.status == "To Do" and t.start_date is None and t.end_date is None
    for t in tickets:
        if t.linked_story is not None:
            assert t.type == "Defect" and t.linked_story.type == "Story"
    assert TicketHistory.query.filter_by(action="created").count() == 8
