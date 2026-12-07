"""Step 6: the glass look is loaded and the pages use its classes.
Only checks the HTML hooks; how it looks is checked in the browser."""
from datetime import date, timedelta

from conftest import login, make_ticket


def test_glass_stylesheet_is_loaded_after_bootstrap(client, employee):
    html = login(client, employee.email).get_data(as_text=True)
    assert html.index("bootstrap.min.css") < html.index("glass.css")
    assert 'class="glass-body"' in html
    assert "glass-nav" in html
    assert "bg-dark" not in html


def test_glass_stylesheet_is_served(client):
    resp = client.get("/static/glass.css")
    assert resp.status_code == 200
    assert b".badge.badge-soft" in resp.data
    resp.close()


def test_board_uses_soft_priority_and_type_badges(client, employee, sprint):
    make_ticket(employee, title="Overdue defect", type="Defect", priority="Critical", status="In Progress",
                owner=employee, sprint=sprint, end_date=date.today() - timedelta(days=1))
    make_ticket(employee, title="Backlog story", type="Story", priority="Low")
    login(client, employee.email)
    html = client.get("/").get_data(as_text=True)
    assert 'class="badge badge-type type-defect"' in html
    assert 'class="badge badge-type type-story"' in html
    assert 'class="badge badge-soft pri-critical"' in html
    assert 'class="badge badge-soft pri-low"' in html
    assert 'class="badge badge-soft tone-red">Overdue' in html
    assert "backlog-column" in html
    assert "text-bg-" not in html


def test_ticket_page_uses_soft_badges(client, employee):
    t = make_ticket(employee, title="Plain task")
    login(client, employee.email)
    html = client.get(f"/tickets/{t.id}").get_data(as_text=True)
    assert 'class="badge badge-soft tone-slate">To Do' in html
    assert "text-bg-" not in html


def test_dashboard_cards_use_coloured_dots(client, employee, sprint):
    login(client, employee.email)
    html = client.get("/dashboard").get_data(as_text=True)
    for colour in ("slate", "blue", "green", "red", "amber"):
        assert f"kpi-dot dot-{colour}" in html
    assert "border-start" not in html
