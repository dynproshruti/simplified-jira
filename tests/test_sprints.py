"""Step 3: sprints, automatic rollover and the sprint length setting."""
from datetime import date, timedelta

from conftest import login, make_ticket
from models import (
    Setting, Sprint, Ticket, TicketHistory, active_sprint, db, roll_over, set_sprint_length,
)

D = date(2026, 12, 3)  # a fixed "today" for the unit tests


def make_sprint(name, start, length=14):
    s = Sprint(name=name, start_date=start, end_date=start + timedelta(days=length - 1))
    db.session.add(s)
    db.session.commit()
    return s


def set_length(days):
    db.session.add(Setting(id=1, sprint_length_days=days))
    db.session.commit()


# ---------- unit: rollover ----------

def test_no_rollover_while_sprint_is_active():
    s1 = make_sprint("Sprint 1", D)
    assert roll_over(D + timedelta(days=13)) == []  # the end day is still active
    assert Sprint.query.count() == 1
    assert active_sprint(D + timedelta(days=13)) == s1


def test_rollover_creates_next_sprint_the_day_after(manager):
    set_length(14)
    make_sprint("Sprint 1", D)
    created = roll_over(D + timedelta(days=14))
    db.session.commit()
    assert [s.name for s in created] == ["Sprint 2"]
    s2 = created[0]
    assert s2.start_date == D + timedelta(days=14)
    assert s2.end_date == D + timedelta(days=27)
    assert active_sprint(D + timedelta(days=14)) == s2


def test_rollover_creates_missed_sprints(manager):
    set_length(7)
    make_sprint("Sprint 1", D, length=7)
    today = D + timedelta(days=25)  # Sprint 2: +7..+13, Sprint 3: +14..+20, Sprint 4: +21..+27
    created = roll_over(today)
    db.session.commit()
    assert [s.name for s in created] == ["Sprint 2", "Sprint 3", "Sprint 4"]
    assert active_sprint(today).name == "Sprint 4"


def test_rollover_uses_current_sprint_length_setting(manager):
    set_length(10)
    make_sprint("Sprint 1", D, length=14)
    s2 = roll_over(D + timedelta(days=14))[0]
    assert (s2.end_date - s2.start_date).days == 9


def test_rollover_moves_unfinished_tickets_and_keeps_status_and_dates(manager, employee):
    set_length(14)
    s1 = make_sprint("Sprint 1", D)
    t_doing = make_ticket(manager, "doing", status="In Progress", owner=employee, sprint=s1,
                          start_date=s1.start_date, end_date=s1.end_date)
    t_done = make_ticket(manager, "done", status="Done", owner=employee, sprint=s1,
                         start_date=s1.start_date, end_date=s1.end_date)
    t_backlog = make_ticket(manager, "backlog")
    today = D + timedelta(days=14)
    s2 = roll_over(today)[0]
    db.session.commit()

    assert t_doing.sprint == s2
    assert t_doing.status == "In Progress"
    assert t_doing.end_date == s1.end_date  # keeps the old end date ...
    assert t_doing.is_overdue(today)       # ... so it shows as Overdue
    assert t_done.sprint == s1             # Done tickets stay in the closed sprint
    assert t_backlog.sprint is None        # Backlog is untouched

    rows = TicketHistory.query.filter_by(ticket_id=t_doing.id, action="sprint").all()
    assert [(r.old_value, r.new_value, r.changed_by_id) for r in rows] == [("Sprint 1", "Sprint 2", None)]
    assert TicketHistory.query.filter_by(ticket_id=t_done.id).count() == 0


def test_rollover_fills_empty_dates_from_new_sprint(manager):
    set_length(14)
    s1 = make_sprint("Sprint 1", D)
    t = make_ticket(manager, "no dates", sprint=s1)  # dates were cleared by hand
    s2 = roll_over(D + timedelta(days=14))[0]
    assert (t.start_date, t.end_date) == (s2.start_date, s2.end_date)


def test_rollover_through_missed_sprints_moves_ticket_to_the_last(manager):
    set_length(7)
    s1 = make_sprint("Sprint 1", D, length=7)
    t = make_ticket(manager, "t", sprint=s1, start_date=s1.start_date, end_date=s1.end_date)
    roll_over(D + timedelta(days=15))
    db.session.commit()
    assert t.sprint.name == "Sprint 3"


def test_rollover_creates_sprint_1_when_there_is_none():
    created = roll_over(D)
    db.session.commit()
    assert [(s.name, s.start_date, s.end_date) for s in created] == [
        ("Sprint 1", D, D + timedelta(days=13))]  # default length 14 days
    assert db.session.get(Setting, 1).sprint_length_days == 14


def test_rollover_name_skips_names_already_used():
    set_length(14)
    make_sprint("Sprint 2", D)  # odd existing name; next must not clash
    created = roll_over(D + timedelta(days=14))
    assert created[0].name == "Sprint 3"


# ---------- unit: sprint length ----------

def test_set_sprint_length_changes_current_sprint_end():
    set_length(14)
    s1 = make_sprint("Sprint 1", D)
    problem = set_sprint_length(21, D + timedelta(days=3))
    db.session.commit()
    assert problem is None
    assert db.session.get(Setting, 1).sprint_length_days == 21
    assert s1.end_date == D + timedelta(days=20)


def test_set_sprint_length_does_not_change_ticket_dates(manager):
    set_length(14)
    s1 = make_sprint("Sprint 1", D)
    t = make_ticket(manager, "t", sprint=s1, start_date=s1.start_date, end_date=s1.end_date)
    set_sprint_length(21, D)
    assert t.end_date == D + timedelta(days=13)


def test_shorter_length_with_past_end_rolls_over_immediately(manager):
    set_length(14)
    s1 = make_sprint("Sprint 1", D)
    t = make_ticket(manager, "t", status="In Review", sprint=s1,
                    start_date=s1.start_date, end_date=s1.end_date)
    today = D + timedelta(days=10)
    set_sprint_length(7, today)  # Sprint 1 now ends D+6, already past
    db.session.commit()
    assert s1.end_date == D + timedelta(days=6)
    current = active_sprint(today)
    assert current.name == "Sprint 2"
    assert (current.start_date, current.end_date) == (D + timedelta(days=7), D + timedelta(days=13))
    assert t.sprint == current and t.status == "In Review"


def test_sprint_length_must_be_1_to_90():
    set_length(14)
    make_sprint("Sprint 1", D)
    for bad in ["0", "91", "-3", "abc", "", "7.5", "99999999999999"]:
        assert set_sprint_length(bad, D) is not None, bad
    assert db.session.get(Setting, 1).sprint_length_days == 14
    assert set_sprint_length("1", D) is None
    assert set_sprint_length(" 90 ", D) is None


# ---------- integration: routes ----------

def test_request_triggers_rollover(client, manager, employee):
    today = date.today()
    old = make_sprint("Sprint 1", today - timedelta(days=20), length=14)  # ended 7 days ago
    t = make_ticket(manager, "carry me", status="In Progress", owner=employee, sprint=old,
                    start_date=old.start_date, end_date=old.end_date)
    login(client, "emp1@example.com")
    page = client.get("/").get_data(as_text=True)
    current = active_sprint()
    assert current is not None and current.name == "Sprint 2"
    assert "Sprint 2" in page and "carry me" in page
    assert db.session.get(Ticket, t.id).sprint_id == current.id


def test_fresh_database_gets_sprint_1(client, employee):
    login(client, "emp1@example.com")
    page = client.get("/").get_data(as_text=True)
    assert "Sprint 1" in page
    assert active_sprint().start_date == date.today()


def test_history_shows_system_for_rollover(client, manager, employee):
    today = date.today()
    old = make_sprint("Sprint 1", today - timedelta(days=20), length=14)
    t = make_ticket(manager, "carry me", owner=employee, sprint=old,
                    start_date=old.start_date, end_date=old.end_date)
    login(client, "emp1@example.com")
    client.get("/")
    page = client.get(f"/tickets/{t.id}").get_data(as_text=True)
    assert "System" in page


def test_manager_changes_sprint_length_on_admin(client, manager, sprint):
    login(client, "manager@example.com")
    resp = client.post("/admin/sprint-length", data={"sprint_length_days": "20"},
                       follow_redirects=True)
    assert resp.status_code == 200
    assert db.session.get(Setting, 1).sprint_length_days == 20
    s = db.session.get(Sprint, sprint.id)
    assert s.end_date == s.start_date + timedelta(days=19)
    assert "Sprint length set to 20 days" in resp.get_data(as_text=True)


def test_invalid_sprint_length_shows_message(client, manager, sprint):
    login(client, "manager@example.com")
    resp = client.post("/admin/sprint-length", data={"sprint_length_days": "200"},
                       follow_redirects=True)
    assert "between 1 and 90" in resp.get_data(as_text=True)
    setting = db.session.get(Setting, 1)
    assert setting is None or setting.sprint_length_days == 14
    s = db.session.get(Sprint, sprint.id)
    assert (s.end_date - s.start_date).days == 13  # unchanged


def test_employee_cannot_change_sprint_length(client, employee, sprint):
    login(client, "emp1@example.com")
    resp = client.post("/admin/sprint-length", data={"sprint_length_days": "5"})
    assert resp.status_code == 403
    setting = db.session.get(Setting, 1)
    assert setting is None or setting.sprint_length_days == 14


def test_admin_page_shows_sprint_settings(client, manager, sprint):
    login(client, "manager@example.com")
    page = client.get("/admin").get_data(as_text=True)
    assert "Sprint settings" in page and 'name="sprint_length_days"' in page
