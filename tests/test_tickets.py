"""Integration tests for the board, ticket pages and drag moves (test database)."""
from datetime import date

from conftest import login, make_ticket
from models import Ticket, TicketHistory, db


def move(client, ticket, column):
    return client.post(f"/tickets/{ticket.id}/move", json={"column": column})


# ---------- board ----------

def test_board_requires_login(client):
    resp = client.get("/")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_board_shows_backlog_and_active_sprint_only(client, sprint, employee):
    from models import Sprint
    old = Sprint(name="Sprint 0", start_date=date(2020, 1, 1), end_date=date(2020, 1, 14))
    db.session.add(old)
    make_ticket(employee, title="Backlog item")
    make_ticket(employee, title="Sprint item", sprint=sprint, status="In Review")
    make_ticket(employee, title="Old sprint item", sprint=old)
    login(client, "emp1@example.com")
    html = client.get("/").get_data(as_text=True)
    assert "Backlog item" in html and "Sprint item" in html
    assert "Old sprint item" not in html


def test_employee_board_hides_other_teams(client, sprint, employee, other_team_employee):
    make_ticket(other_team_employee, title="Secret beta work")
    login(client, "emp1@example.com")
    assert "Secret beta work" not in client.get("/").get_data(as_text=True)


def test_manager_team_filter(client, sprint, manager, employee, other_team_employee):
    make_ticket(employee, title="Alpha work")
    make_ticket(other_team_employee, title="Beta work")
    login(client, "manager@example.com")
    html = client.get("/").get_data(as_text=True)
    assert "Alpha work" in html and "Beta work" in html
    html = client.get(f"/?team_id={employee.team_id}").get_data(as_text=True)
    assert "Alpha work" in html and "Beta work" not in html


def test_board_without_active_sprint(client, employee):
    # Since step 3 a sprint always exists; the only way to have none active is a
    # sprint that starts in the future (e.g. the computer's date was changed back).
    from datetime import timedelta
    from models import Sprint
    db.session.add(Sprint(name="Future", start_date=date.today() + timedelta(days=5),
                          end_date=date.today() + timedelta(days=18)))
    make_ticket(employee, title="Lonely")
    login(client, "emp1@example.com")
    html = client.get("/").get_data(as_text=True)
    assert "no active sprint" in html and "Lonely" in html


def test_user_text_is_escaped(client, employee):
    make_ticket(employee, title="<script>alert(1)</script>")
    login(client, "emp1@example.com")
    html = client.get("/").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ---------- create ----------

def test_employee_creates_ticket_in_backlog(client, employee, manager):
    login(client, "emp1@example.com")
    resp = client.post("/tickets/new", data={
        "title": "New thing", "type": "Task", "priority": "High",
        "owner_id": str(manager.id),  # ignored: only a manager sets the owner
    }, follow_redirects=True)
    assert b"created in the Backlog" in resp.data
    t = Ticket.query.one()
    assert (t.status, t.sprint_id, t.owner_id, t.creator_id) == ("To Do", None, None, employee.id)
    assert [h.action for h in t.history] == ["created"]


def test_create_requires_title_and_valid_choices(client, employee):
    login(client, "emp1@example.com")
    resp = client.post("/tickets/new", data={"title": "", "type": "Epic", "priority": "Urgent"})
    html = resp.get_data(as_text=True)
    assert "Title is required." in html and "valid type" in html and "valid priority" in html
    assert Ticket.query.count() == 0


def test_manager_creates_with_owner(client, manager, employee):
    login(client, "manager@example.com")
    client.post("/tickets/new", data={"title": "Assigned", "type": "Story",
                                      "priority": "Low", "owner_id": str(employee.id)})
    t = Ticket.query.one()
    assert t.owner == employee
    assert [h.action for h in t.history] == ["created", "owner"]


def test_owner_must_be_active(client, manager, team):
    from conftest import make_user
    gone = make_user(team, "Gone", "gone@example.com", active=False)
    login(client, "manager@example.com")
    resp = client.post("/tickets/new", data={"title": "x", "type": "Task",
                                             "priority": "Low", "owner_id": str(gone.id)})
    assert b"active user" in resp.data and Ticket.query.count() == 0


def test_defect_link_must_be_story(client, employee):
    task = make_ticket(employee, type="Task")
    story = make_ticket(employee, type="Story")
    login(client, "emp1@example.com")
    resp = client.post("/tickets/new", data={"title": "Bug", "type": "Defect", "priority": "High",
                                             "linked_story_id": str(task.id)})
    assert b"existing Story" in resp.data
    client.post("/tickets/new", data={"title": "Bug", "type": "Defect", "priority": "High",
                                      "linked_story_id": str(story.id)})
    assert Ticket.query.filter_by(title="Bug").one().linked_story == story


def test_cannot_link_story_of_other_team(client, employee, other_team_employee):
    story = make_ticket(other_team_employee, type="Story")
    login(client, "emp1@example.com")
    resp = client.post("/tickets/new", data={"title": "Bug", "type": "Defect", "priority": "High",
                                             "linked_story_id": str(story.id)})
    assert b"existing Story" in resp.data


# ---------- view / edit ----------

def test_edit_fields(client, sprint, employee, employee2):
    t = make_ticket(employee2, owner=employee2, sprint=sprint)
    login(client, "emp1@example.com")  # same team, not the owner: may still edit fields
    resp = client.post(f"/tickets/{t.id}", data={
        "title": "Renamed", "description": "More detail", "type": "Story", "priority": "Critical",
        "start_date": "2026-12-01", "end_date": "2026-12-20",
    }, follow_redirects=True)
    assert b"saved" in resp.data
    db.session.refresh(t)
    assert (t.title, t.type, t.priority) == ("Renamed", "Story", "Critical")
    assert (t.start_date, t.end_date) == (date(2026, 12, 1), date(2026, 12, 20))
    assert t.owner == employee2  # employee's edit never touches the owner


def test_edit_rejects_bad_dates(client, sprint, employee):
    t = make_ticket(employee, sprint=sprint)
    login(client, "emp1@example.com")
    base = {"title": "x", "type": "Task", "priority": "Low"}
    resp = client.post(f"/tickets/{t.id}", data={**base, "start_date": "2026-12-20", "end_date": "2026-12-01"})
    assert b"Start date cannot be after end date" in resp.data
    resp = client.post(f"/tickets/{t.id}", data={**base, "start_date": "not-a-date"})
    assert b"valid dates" in resp.data


def test_backlog_ticket_dates_are_ignored(client, employee):
    t = make_ticket(employee)
    login(client, "emp1@example.com")
    client.post(f"/tickets/{t.id}", data={"title": "x", "type": "Task", "priority": "Low",
                                          "start_date": "2026-12-01", "end_date": "2026-12-20"})
    db.session.refresh(t)
    assert t.start_date is None and t.end_date is None


def test_employee_cannot_set_owner_by_edit(client, employee, employee2):
    t = make_ticket(employee)
    login(client, "emp1@example.com")
    client.post(f"/tickets/{t.id}", data={"title": "x", "type": "Task", "priority": "Low",
                                          "owner_id": str(employee.id)})
    db.session.refresh(t)
    assert t.owner_id is None


def test_manager_assigns_owner_with_history(client, manager, employee):
    t = make_ticket(employee)
    login(client, "manager@example.com")
    client.post(f"/tickets/{t.id}", data={"title": t.title, "type": "Task", "priority": "Low",
                                          "owner_id": str(employee.id)})
    db.session.refresh(t)
    assert t.owner == employee
    h = TicketHistory.query.filter_by(ticket_id=t.id, action="owner").one()
    assert (h.old_value, h.new_value) == (None, "Employee 1")


def test_employee_cannot_see_or_edit_other_team_ticket(client, employee, other_team_employee):
    t = make_ticket(other_team_employee)
    login(client, "emp1@example.com")
    assert client.get(f"/tickets/{t.id}").status_code == 403
    assert client.post(f"/tickets/{t.id}", data={"title": "hacked", "type": "Task",
                                                 "priority": "Low"}).status_code == 403
    db.session.refresh(t)
    assert t.title != "hacked"


def test_missing_ticket_is_404(client, employee):
    login(client, "emp1@example.com")
    assert client.get("/tickets/999").status_code == 404
    assert move(client, Ticket(id=999), "To Do").status_code == 404


def test_ticket_page_shows_history(client, sprint, employee):
    t = make_ticket(employee, owner=employee)
    login(client, "emp1@example.com")
    move(client, t, "To Do")
    html = client.get(f"/tickets/{t.id}").get_data(as_text=True)
    assert "History" in html and "Sprint 1" in html


# ---------- delete ----------

def test_only_manager_deletes(client, manager, employee):
    t = make_ticket(employee)
    login(client, "emp1@example.com")
    assert client.post(f"/tickets/{t.id}/delete").status_code == 403
    assert db.session.get(Ticket, t.id) is not None
    client.post("/logout")
    login(client, "manager@example.com")
    resp = client.post(f"/tickets/{t.id}/delete", follow_redirects=True)
    assert b"deleted" in resp.data
    db.session.expire_all()
    assert db.session.get(Ticket, t.id) is None


def test_delete_button_only_for_manager(client, manager, employee):
    t = make_ticket(employee)
    login(client, "emp1@example.com")
    assert b"Delete ticket" not in client.get(f"/tickets/{t.id}").data


# ---------- drag moves via the JSON endpoint ----------

def test_move_ok_and_forbidden(client, sprint, employee, employee2):
    t = make_ticket(employee, owner=employee)
    login(client, "emp2@example.com")
    assert move(client, t, "To Do").get_json() == {"ok": True}
    resp = move(client, t, "In Progress")
    assert resp.status_code == 403 and resp.get_json()["ok"] is False
    db.session.refresh(t)
    assert (t.sprint_id, t.status) == (sprint.id, "To Do")
    assert (t.start_date, t.end_date) == (sprint.start_date, sprint.end_date)


def test_move_bad_payload(client, sprint, employee):
    t = make_ticket(employee, owner=employee)
    login(client, "emp1@example.com")
    resp = client.post(f"/tickets/{t.id}/move", data="not json")
    assert resp.status_code == 403 and resp.get_json()["ok"] is False


def test_move_other_team_ticket_forbidden(client, sprint, employee, other_team_employee):
    t = make_ticket(other_team_employee, owner=other_team_employee)
    login(client, "emp1@example.com")
    assert move(client, t, "To Do").status_code == 403


def test_move_requires_csrf_token(sprint, employee):
    """With CSRF switched on (as in real use), a move without the token is refused."""
    from app import create_app
    from conftest import _test_database_url
    app = create_app(database_url=_test_database_url(), TESTING=True)
    t = make_ticket(employee, owner=employee)
    c = app.test_client()
    with app.app_context():
        resp = c.post(f"/tickets/{t.id}/move", json={"column": "To Do"})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False


def test_huge_or_bad_ids_do_not_crash(client, manager, employee):
    login(client, "manager@example.com")
    for bad in ["99999999999999999999", "abc", "-1"]:
        resp = client.post("/tickets/new", data={"title": "x", "type": "Defect", "priority": "Low",
                                                 "owner_id": bad, "linked_story_id": bad})
        assert resp.status_code == 200 and b"active user" in resp.data
        assert client.get(f"/?team_id={bad}").status_code == 200
    assert Ticket.query.count() == 0
