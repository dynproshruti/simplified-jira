"""Integration tests: login, logout, change password, CSRF."""
from conftest import PASSWORD, login, make_user
from models import db


def test_pages_need_login(client):
    for url in ["/", "/admin", "/change-password"]:
        resp = client.get(url)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_login_ok_and_email_case_insensitive(client, employee):
    resp = login(client, "EMP1@Example.com")
    assert b"Employee 1 (Team Alpha)" in resp.data and b"<h1 class=\"h3 mb-0\">Board</h1>" in resp.data
    assert b"Logout" in resp.data


def test_login_wrong_password(client, employee):
    resp = login(client, "emp1@example.com", "nope-nope")
    assert b"Wrong email or password" in resp.data
    assert client.get("/").status_code == 302


def test_login_unknown_email(client, team):
    resp = login(client, "nobody@example.com")
    assert b"Wrong email or password" in resp.data


def test_deactivated_user_cannot_log_in(client, team):
    make_user(team, "Gone", "gone@example.com", active=False)
    resp = login(client, "gone@example.com")
    assert b"deactivated" in resp.data
    assert client.get("/").status_code == 302


def test_user_deactivated_while_logged_in_is_logged_out(client, employee):
    login(client, "emp1@example.com")
    employee.active = False
    db.session.commit()
    assert client.get("/").status_code == 302


def test_logout(client, employee):
    login(client, "emp1@example.com")
    resp = client.post("/logout", follow_redirects=True)
    assert b"logged out" in resp.data
    assert client.get("/").status_code == 302


def _change(client, current, new, confirm=None):
    return client.post("/change-password", data={
        "current_password": current, "new_password": new,
        "confirm_password": new if confirm is None else confirm,
    }, follow_redirects=True)


def test_change_password(client, employee):
    login(client, "emp1@example.com")
    resp = _change(client, PASSWORD, "NewPass456")
    assert b"Your password has been changed" in resp.data
    client.post("/logout")
    assert b"<h1 class=\"h3 mb-0\">Board</h1>" in login(client, "emp1@example.com", "NewPass456").data


def test_change_password_errors(client, employee):
    login(client, "emp1@example.com")
    assert b"current password is wrong" in _change(client, "wrong", "NewPass456").data
    assert b"at least 8 characters" in _change(client, PASSWORD, "short").data
    assert b"do not match" in _change(client, PASSWORD, "NewPass456", "Other4567").data
    db.session.refresh(employee)
    assert employee.check_password(PASSWORD)


def test_csrf_is_enforced(app, employee):
    """With CSRF on (as in the real app), a form post without a token is rejected."""
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        resp = app.test_client().post("/login", data={"email": "emp1@example.com", "password": PASSWORD})
        assert resp.status_code == 400
        assert b"form expired or was invalid" in resp.data
    finally:
        app.config["WTF_CSRF_ENABLED"] = False
