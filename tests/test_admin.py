"""Integration tests for the Admin page (manager only)."""
from datetime import date

import pytest

from conftest import PASSWORD, login, make_user
from models import Sprint, Team, Ticket, User, db

ADMIN_POSTS = [
    "/admin/users/new", "/admin/users/1/edit", "/admin/users/1/reset-password",
    "/admin/teams/new", "/admin/teams/1/rename", "/admin/teams/1/delete",
]


def test_employee_is_rejected_from_admin(client, manager, employee):
    login(client, "emp1@example.com")
    assert client.get("/admin").status_code == 403
    assert client.get(f"/admin/users/{manager.id}/edit").status_code == 403
    for url in ADMIN_POSTS:
        assert client.post(url, data={"name": "x", "password": "Hacked1234"}).status_code == 403
    db.session.refresh(manager)
    assert manager.check_password(PASSWORD)


def test_admin_link_only_for_managers(client, manager, employee):
    login(client, "emp1@example.com")
    assert b'href="/admin"' not in client.get("/").data
    client.post("/logout")
    login(client, "manager@example.com")
    assert b'href="/admin"' in client.get("/").data


@pytest.fixture
def as_manager(client, manager):
    login(client, "manager@example.com")
    return client


def test_add_user(as_manager, team):
    resp = as_manager.post("/admin/users/new", data={
        "name": "New Person", "email": "New@Example.com", "role": "employee",
        "team_id": str(team.id), "password": "FirstPass1",
    }, follow_redirects=True)
    assert b"User New Person added" in resp.data
    u = User.query.filter_by(email="new@example.com").one()
    assert u.active and u.team is team and u.check_password("FirstPass1")


@pytest.mark.parametrize("form, message", [
    ({"name": "", "email": "a@b.com", "role": "employee", "password": "FirstPass1"}, b"Name is required"),
    ({"name": "A", "email": "bad", "role": "employee", "password": "FirstPass1"}, b"valid email"),
    ({"name": "A", "email": "EMP1@example.com", "role": "employee", "password": "FirstPass1"}, b"already has that email"),
    ({"name": "A", "email": "a@b.com", "role": "boss", "password": "FirstPass1"}, b"Role must be"),
    ({"name": "A", "email": "a@b.com", "role": "employee", "password": "short"}, b"at least 8 characters"),
])
def test_add_user_validation(as_manager, team, employee, form, message):
    resp = as_manager.post("/admin/users/new", data={**form, "team_id": str(team.id)}, follow_redirects=True)
    assert message in resp.data
    assert User.query.count() == 2


def test_add_user_needs_a_team(as_manager):
    resp = as_manager.post("/admin/users/new", data={
        "name": "A", "email": "a@b.com", "role": "employee", "team_id": "999", "password": "FirstPass1",
    }, follow_redirects=True)
    assert b"choose a team" in resp.data


def test_edit_user(as_manager, employee):
    beta = Team(name="Team Beta")
    db.session.add(beta)
    db.session.commit()
    resp = as_manager.post(f"/admin/users/{employee.id}/edit", data={
        "name": "Renamed", "email": "renamed@example.com", "role": "manager",
        "team_id": str(beta.id), "active": "on",
    }, follow_redirects=True)
    assert b"User Renamed saved" in resp.data
    db.session.refresh(employee)
    assert (employee.name, employee.email, employee.role, employee.team) == (
        "Renamed", "renamed@example.com", "manager", beta)


def test_manager_cannot_demote_or_deactivate_self(as_manager, manager, team):
    for data, message in [
        ({"role": "employee", "active": "on"}, b"cannot remove your own manager role"),
        ({"role": "manager"}, b"cannot deactivate your own account"),
    ]:
        resp = as_manager.post(f"/admin/users/{manager.id}/edit", data={
            "name": "Manager", "email": "manager@example.com", "team_id": str(team.id), **data,
        })
        assert message in resp.data
    db.session.refresh(manager)
    assert manager.role == "manager" and manager.active


def test_manager_can_deactivate_another_manager(as_manager, team):
    other = make_user(team, "Other Mgr", "other@example.com", role="manager")
    as_manager.post(f"/admin/users/{other.id}/edit", data={
        "name": "Other Mgr", "email": "other@example.com", "role": "manager", "team_id": str(team.id),
    })
    db.session.refresh(other)
    assert other.active is False


def test_deactivate_via_admin_moves_tickets(as_manager, manager, employee, team):
    sprint = Sprint(name="Test Sprint", start_date=date(2026, 12, 3), end_date=date(2026, 12, 16))
    t = Ticket(title="Work", type="Task", priority="Low", status="In Review",
               creator=manager, owner=employee, sprint=sprint)
    db.session.add_all([sprint, t])
    db.session.commit()
    resp = as_manager.post(f"/admin/users/{employee.id}/edit", data={
        "name": employee.name, "email": employee.email, "role": "employee", "team_id": str(team.id),
    }, follow_redirects=True)
    assert b"1 unfinished ticket(s) moved to the Backlog" in resp.data
    db.session.refresh(t)
    assert t.owner is None and t.sprint is None and t.status == "To Do"


def test_reactivate_user(as_manager, team):
    gone = make_user(team, "Gone", "gone@example.com", active=False)
    as_manager.post(f"/admin/users/{gone.id}/edit", data={
        "name": "Gone", "email": "gone@example.com", "role": "employee",
        "team_id": str(team.id), "active": "on",
    })
    db.session.refresh(gone)
    assert gone.active


def test_reset_password(as_manager, employee):
    resp = as_manager.post(f"/admin/users/{employee.id}/reset-password",
                           data={"password": "Reset1234"}, follow_redirects=True)
    assert b"has been reset" in resp.data
    db.session.refresh(employee)
    assert employee.check_password("Reset1234")
    resp = as_manager.post(f"/admin/users/{employee.id}/reset-password",
                           data={"password": "short"}, follow_redirects=True)
    assert b"at least 8 characters" in resp.data


def test_teams_add_rename_delete(as_manager, team):
    as_manager.post("/admin/teams/new", data={"name": "Team Beta"})
    beta = Team.query.filter_by(name="Team Beta").one()
    resp = as_manager.post("/admin/teams/new", data={"name": "team beta"}, follow_redirects=True)
    assert b"already exists" in resp.data

    as_manager.post(f"/admin/teams/{beta.id}/rename", data={"name": "Team Gamma"})
    db.session.refresh(beta)
    assert beta.name == "Team Gamma"
    resp = as_manager.post(f"/admin/teams/{beta.id}/rename", data={"name": "Team Alpha"}, follow_redirects=True)
    assert b"already exists" in resp.data

    as_manager.post(f"/admin/teams/{beta.id}/delete")
    assert db.session.get(Team, beta.id) is None


def test_cannot_delete_team_with_users(as_manager, team):
    resp = as_manager.post(f"/admin/teams/{team.id}/delete", follow_redirects=True)
    assert b"still has 1 user" in resp.data
    assert db.session.get(Team, team.id) is not None


def test_missing_user_gives_404(as_manager):
    assert as_manager.get("/admin/users/9999/edit").status_code == 404
