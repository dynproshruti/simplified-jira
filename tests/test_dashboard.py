"""Step 5: dashboard numbers, filters and the /dashboard page."""
import json
import re
from datetime import date, datetime, timedelta

from conftest import login, make_ticket, make_user
from dashboard import (
    ALL_SPRINTS, card_numbers, count_open_by, dashboard_data, dashboard_tickets, done_dates,
    sprint_progress, week_start, weekly_trend, work_per_employee,
)
from models import Sprint, add_history, db

TODAY = date.today()


def old_sprint():
    s = Sprint(name="Sprint 0", start_date=TODAY - timedelta(days=30), end_date=TODAY - timedelta(days=17))
    db.session.add(s)
    db.session.commit()
    return s


def page_charts(html):
    m = re.search(r'<script type="application/json" id="dashboard-data">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


# ---------- unit: card numbers ----------

def test_cards_count_open_done_overdue_and_rates(employee, sprint):
    yesterday = TODAY - timedelta(days=1)
    tickets = [
        make_ticket(employee, status="Done", end_date=yesterday, sprint=sprint),       # done, not overdue
        make_ticket(employee, status="In Progress", end_date=yesterday, sprint=sprint,
                    priority="Critical", type="Defect"),                                # overdue
        make_ticket(employee, status="To Do", end_date=TODAY, sprint=sprint, priority="High"),  # due today: not overdue
        make_ticket(employee, priority="Low"),                                          # Backlog: open
    ]
    c = card_numbers(tickets, TODAY)
    assert c["total"] == 4
    assert c["open"] == 3
    assert c["done"] == 1
    assert c["done_pct"] == 25
    assert c["overdue"] == 1
    assert c["high_open"] == 2
    assert c["defects_open"] == 1


def test_cards_average_open_age(employee):
    tickets = [
        make_ticket(employee, created_at=datetime.now() - timedelta(days=4)),
        make_ticket(employee, created_at=datetime.now() - timedelta(days=1)),
        make_ticket(employee, status="Done", created_at=datetime.now() - timedelta(days=100)),  # not open
    ]
    assert card_numbers(tickets, TODAY)["avg_open_age"] == 2.5


def test_cards_with_no_tickets():
    c = card_numbers([], TODAY)
    assert c == {"total": 0, "open": 0, "done": 0, "done_pct": 0, "overdue": 0,
                 "high_open": 0, "defects_open": 0, "avg_open_age": None}


def test_count_open_by_priority_ignores_done(employee):
    tickets = [make_ticket(employee, priority="High"), make_ticket(employee, priority="High"),
               make_ticket(employee, priority="High", status="Done"), make_ticket(employee, priority="Low")]
    counts = count_open_by(tickets, "priority", ["Critical", "High", "Medium", "Low"])
    assert counts == {"Critical": 0, "High": 2, "Medium": 0, "Low": 1}
    assert list(counts) == ["Critical", "High", "Medium", "Low"]


# ---------- unit: work per employee ----------

def test_work_per_employee_includes_managers_and_skips_deactivated(manager, employee, team):
    gone = make_user(team, "Gone User", "gone@example.com", active=False)
    tickets = [
        make_ticket(employee, owner=employee, status="In Progress"),
        make_ticket(employee, owner=employee, status="Done"),
        make_ticket(employee, owner=manager, status="To Do"),
        make_ticket(employee, owner=gone, status="Done"),
        make_ticket(employee),  # unassigned
    ]
    rows = work_per_employee(tickets)
    assert [r["name"] for r in rows] == ["Employee 1", "Manager"]
    assert rows[0]["In Progress"] == 1 and rows[0]["Done"] == 1 and rows[0]["To Do"] == 0
    assert rows[1]["To Do"] == 1


# ---------- unit: sprint progress ----------

def test_sprint_progress_one_sprint_excludes_backlog(employee, sprint):
    tickets = [make_ticket(employee, sprint=sprint, status="Done"),
               make_ticket(employee, sprint=sprint, status="In Review"),
               make_ticket(employee)]  # Backlog
    assert sprint_progress(tickets, sprint) == [{"name": "Sprint 1", "done": 1, "remaining": 1}]


def test_sprint_progress_all_sprints_one_bar_each_oldest_first(employee, sprint):
    old = old_sprint()
    tickets = [make_ticket(employee, sprint=old, status="Done"),
               make_ticket(employee, sprint=sprint, status="To Do")]
    assert sprint_progress(tickets, ALL_SPRINTS) == [
        {"name": "Sprint 0", "done": 1, "remaining": 0},
        {"name": "Sprint 1", "done": 0, "remaining": 1},
    ]


# ---------- unit: weekly trend ----------

def test_weekly_trend_counts_created_and_done_per_week(employee, sprint):
    this_week = week_start(TODAY)
    last_week = this_week - timedelta(weeks=1)
    t1 = make_ticket(employee, created_at=datetime.combine(last_week, datetime.min.time()), status="Done")
    t2 = make_ticket(employee, created_at=datetime.now())
    rows = weekly_trend([t1, t2], {t1.id: TODAY}, ALL_SPRINTS, TODAY)
    assert len(rows) == 8
    assert rows[-1] == {"week": this_week, "created": 1, "done": 1}
    assert rows[-2] == {"week": last_week, "created": 1, "done": 0}


def test_weekly_trend_for_a_sprint_covers_its_weeks(sprint):
    rows = weekly_trend([], {}, sprint, TODAY)
    assert rows[0]["week"] == week_start(sprint.start_date)
    assert rows[-1]["week"] == week_start(sprint.end_date)


def test_done_dates_use_last_move_to_done(employee, sprint):
    done = make_ticket(employee, sprint=sprint, status="Done")
    reopened = make_ticket(employee, sprint=sprint, status="In Progress")
    add_history(done, employee, "status", "In Review", "Done")
    add_history(reopened, employee, "status", "In Review", "Done")  # later moved out of Done
    db.session.commit()
    assert done_dates([done, reopened]) == {done.id: TODAY}


# ---------- unit: which tickets are counted ----------

def test_employee_sees_only_tickets_they_own(employee, employee2, sprint):
    mine = make_ticket(employee2, owner=employee, sprint=sprint)
    make_ticket(employee, owner=employee2, sprint=sprint)  # created by them, owned by someone else
    make_ticket(employee)  # unassigned, created by them
    assert dashboard_tickets(employee, sprint, sprint) == [mine]


def test_employee_filters_are_ignored(employee, employee2, sprint):
    mine = make_ticket(employee, owner=employee, sprint=sprint)
    make_ticket(employee, owner=employee2, sprint=sprint)
    assert dashboard_tickets(employee, sprint, sprint, employee_id=employee2.id) == [mine]


def test_backlog_included_for_active_and_all_but_not_old_sprint(manager, employee, sprint):
    old = old_sprint()
    backlog = make_ticket(employee)
    in_active = make_ticket(employee, sprint=sprint)
    in_old = make_ticket(employee, sprint=old, status="Done")
    assert dashboard_tickets(manager, sprint, sprint) == [backlog, in_active]
    assert dashboard_tickets(manager, old, sprint) == [in_old]
    assert dashboard_tickets(manager, ALL_SPRINTS, sprint) == [backlog, in_active, in_old]


def test_manager_team_and_employee_filters(manager, employee, employee2, other_team_employee, sprint):
    alpha1 = make_ticket(employee, owner=employee, sprint=sprint)
    alpha2 = make_ticket(employee, owner=employee2, sprint=sprint)
    beta = make_ticket(other_team_employee, sprint=sprint)
    assert dashboard_tickets(manager, sprint, sprint) == [alpha1, alpha2, beta]
    assert dashboard_tickets(manager, sprint, sprint, team_id=employee.team_id) == [alpha1, alpha2]
    assert dashboard_tickets(manager, sprint, sprint, team_id=other_team_employee.team_id) == [beta]
    assert dashboard_tickets(manager, sprint, sprint, employee_id=employee2.id) == [alpha2]


def test_dashboard_data_hides_per_employee_for_employees(employee, sprint):
    make_ticket(employee, owner=employee, sprint=sprint)
    assert dashboard_data(employee, sprint, sprint)["per_employee"] == []


# ---------- integration: the page ----------

def test_dashboard_requires_login(client):
    r = client.get("/dashboard")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_employee_page_has_only_sprint_filter_and_own_numbers(client, employee, employee2, sprint):
    make_ticket(employee, owner=employee, sprint=sprint, priority="Critical")
    make_ticket(employee, owner=employee2, sprint=sprint, priority="High")
    login(client, "emp1@example.com")
    r = client.get("/dashboard")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'name="sprint"' in html
    assert 'name="team_id"' not in html and 'name="employee_id"' not in html
    assert "Work per employee" not in html
    charts = page_charts(html)
    assert charts["priority"]["Critical"] == 1 and charts["priority"]["High"] == 0
    assert charts["employees"] == []


def test_employee_cannot_use_manager_filters_by_url(client, employee, other_team_employee, sprint):
    make_ticket(other_team_employee, owner=other_team_employee, sprint=sprint, type="Defect")
    login(client, "emp1@example.com")
    r = client.get(f"/dashboard?team_id={other_team_employee.team_id}&employee_id={other_team_employee.id}")
    charts = page_charts(r.get_data(as_text=True))
    assert charts["type"]["Defect"] == 0


def test_manager_page_has_all_filters_and_default_active_sprint(client, manager, employee, sprint):
    old_sprint()
    make_ticket(employee, owner=employee, sprint=sprint, status="Done")
    login(client, "manager@example.com")
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'name="team_id"' in html and 'name="employee_id"' in html
    assert re.search(rf'<option value="{sprint.id}" selected>\s*Sprint 1 \(active\)', html)
    charts = page_charts(html)
    assert charts["progress"] == [{"name": "Sprint 1", "done": 1, "remaining": 0}]
    assert charts["employees"][0]["name"] == "Employee 1"


def test_manager_all_sprints_shows_one_bar_per_sprint(client, manager, sprint):
    old_sprint()
    login(client, "manager@example.com")
    charts = page_charts(client.get("/dashboard?sprint=all").get_data(as_text=True))
    assert [r["name"] for r in charts["progress"]] == ["Sprint 0", "Sprint 1"]


def test_bad_filter_values_fall_back_to_defaults(client, manager, sprint):
    login(client, "manager@example.com")
    for query in ["sprint=abc", "sprint=99999999999999", "team_id=-1&employee_id=x",
                  "team_id=123456&employee_id=999999"]:
        r = client.get("/dashboard?" + query)
        assert r.status_code == 200, query
        assert page_charts(r.get_data(as_text=True))["progress"][0]["name"] == "Sprint 1"


def test_employee_filter_from_another_team_is_dropped(client, manager, employee, other_team_employee, sprint):
    make_ticket(employee, owner=employee, sprint=sprint)
    login(client, "manager@example.com")
    r = client.get(f"/dashboard?team_id={employee.team_id}&employee_id={other_team_employee.id}")
    charts = page_charts(r.get_data(as_text=True))
    assert [e["name"] for e in charts["employees"]] == ["Employee 1"]


def test_names_are_escaped_in_chart_data(client, manager, team, sprint):
    bad = make_user(team, "</script><b>x", "bad@example.com")
    make_ticket(bad, owner=bad, sprint=sprint)
    login(client, "manager@example.com")
    html = client.get("/dashboard").get_data(as_text=True)
    assert "</script><b>x" not in html
    assert page_charts(html)["employees"][0]["name"] == "</script><b>x"
