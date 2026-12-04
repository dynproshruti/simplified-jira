"""End-to-end flow with Flask's test client: log in, create a ticket, the manager
assigns it, and it moves through the statuses to Done."""
from conftest import login
from models import Ticket, db


def test_full_ticket_flow(client, sprint, manager, employee):
    # Employee logs in and creates a ticket.
    resp = login(client, "emp1@example.com")
    assert b"Board" in resp.data
    client.post("/tickets/new", data={"title": "Build login page", "type": "Story", "priority": "High"})
    t = Ticket.query.one()
    assert (t.status, t.sprint_id, t.owner_id) == ("To Do", None, None)

    # Employee drags it into the sprint (anyone may), but cannot start it while unassigned.
    assert client.post(f"/tickets/{t.id}/move", json={"column": "To Do"}).get_json()["ok"]
    assert client.post(f"/tickets/{t.id}/move", json={"column": "In Progress"}).status_code == 403
    client.post("/logout")

    # Manager assigns it to the employee.
    login(client, "manager@example.com")
    client.post(f"/tickets/{t.id}", data={
        "title": t.title, "type": "Story", "priority": "High", "owner_id": str(employee.id),
        "start_date": sprint.start_date.isoformat(), "end_date": sprint.end_date.isoformat(),
    })
    client.post("/logout")

    # The owner moves it through the statuses to Done.
    login(client, "emp1@example.com")
    for column in ["In Progress", "In Review", "Done"]:
        resp = client.post(f"/tickets/{t.id}/move", json={"column": column})
        assert resp.get_json() == {"ok": True}, column

    # Done is final for the employee.
    assert client.post(f"/tickets/{t.id}/move", json={"column": "In Review"}).status_code == 403

    db.session.refresh(t)
    assert (t.status, t.owner, t.sprint) == ("Done", employee, sprint)
    assert [(h.action, h.new_value) for h in t.history] == [
        ("created", "To Do"), ("sprint", "Sprint 1"), ("owner", "Employee 1"),
        ("status", "In Progress"), ("status", "In Review"), ("status", "Done"),
    ]
