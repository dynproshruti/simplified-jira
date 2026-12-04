"""Integration tests for the import pages (upload -> mapping -> preview -> import)."""
import io
import os
import shutil
from datetime import date

import openpyxl
import pytest

from conftest import login
from models import Sprint, Ticket, TicketHistory, db

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "examples", "sample_tickets.xlsx")


@pytest.fixture(autouse=True)
def upload_folder(app, tmp_path, monkeypatch):
    folder = tmp_path / "uploads"
    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", str(folder))
    return folder


def xlsx_bytes(rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(client, data, filename="tickets.xlsx"):
    return client.post("/import", data={"file": (io.BytesIO(data), filename)},
                       content_type="multipart/form-data")


def full_mapping(**overrides):
    m = {f"map_{k}": str(i) for i, k in enumerate(
        ["type", "title", "description", "priority", "status", "owner", "sprint",
         "start_date", "end_date", "linked_story"])}
    m.update(overrides)
    return m


def uploaded_files(folder):
    return os.listdir(folder) if os.path.exists(folder) else []


def test_import_requires_login(client):
    for url in ["/import", "/import/mapping", "/import/preview"]:
        resp = client.get(url)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    resp = client.post("/import/confirm")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_import_link_in_top_bar(client, employee):
    login(client, "emp1@example.com")
    assert 'href="/import"' in client.get("/").get_data(as_text=True)


def test_sample_file_full_flow_as_manager(client, team, manager, employee, employee2, upload_folder):
    # The sample file names "Sprint 1"; make that the active sprint.
    today = date.today()
    db.session.add(Sprint(name="Sprint 1", start_date=today, end_date=today.replace(year=today.year + 1)))
    db.session.commit()
    login(client, "manager@example.com")
    with open(SAMPLE, "rb") as f:
        resp = upload(client, f.read(), "sample_tickets.xlsx")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/import/mapping")
    assert len(uploaded_files(upload_folder)) == 1

    html = client.get("/import/mapping").get_data(as_text=True)
    assert "sample_tickets.xlsx" in html and '<option value="1" selected>Title</option>' in html

    resp = client.post("/import/mapping", data=full_mapping())
    assert resp.headers["Location"].endswith("/import/preview")
    html = client.get("/import/preview").get_data(as_text=True)
    assert "<strong>12</strong> row(s) will be imported" in html
    assert Ticket.query.count() == 0  # nothing imported by the preview

    html = client.post("/import/confirm").get_data(as_text=True)
    assert "12 ticket(s) imported" in html
    assert Ticket.query.count() == 12
    assert TicketHistory.query.filter_by(action="created").count() == 12
    assert uploaded_files(upload_folder) == []  # file deleted after import

    safari = Ticket.query.filter_by(title="Login button not working on Safari").one()
    assert (safari.type, safari.priority, safari.status, safari.owner) == (
        "Defect", "Critical", "In Progress", employee2)
    assert safari.sprint.name == "Sprint 1"
    assert (safari.start_date, safari.end_date) == (date(2026, 12, 8), date(2026, 12, 10))
    backlog = Ticket.query.filter_by(title="Notifications").one()
    assert backlog.sprint is None and backlog.owner is None and backlog.status == "To Do"


def test_employee_import_goes_to_backlog(client, employee, employee2, sprint):
    login(client, "emp1@example.com")
    data = xlsx_bytes([["Type", "Title", "Status", "Owner", "Sprint", "Start Date"],
                       ["Task", "Mine", "Done", "emp2@example.com", "Sprint 1", "07/12/2026"]])
    upload(client, data)
    client.post("/import/mapping", data={"map_type": "0", "map_title": "1", "map_status": "2",
                                         "map_owner": "3", "map_sprint": "4", "map_start_date": "5"})
    html = client.get("/import/preview").get_data(as_text=True)
    assert "not a manager" in html
    client.post("/import/confirm")
    t = Ticket.query.one()
    assert (t.owner, t.sprint, t.status, t.start_date, t.creator) == (None, None, "To Do", None, employee)
    assert t.team_id == employee.team_id


def test_problem_rows_are_listed_and_skipped(client, manager, sprint):
    login(client, "manager@example.com")
    data = xlsx_bytes([["Title", "Type", "Owner"],
                       ["Good one", "Task", ""],
                       ["Bad type", "Bug", ""],
                       [None, None, None],
                       ["Bad owner", "Task", "ghost@example.com"]])
    upload(client, data)
    client.post("/import/mapping", data={"map_title": "0", "map_type": "1", "map_owner": "2"})
    html = client.get("/import/preview").get_data(as_text=True)
    assert "Type &#39;Bug&#39; is not valid" in html
    assert "Blank row." in html and "ghost@example.com" in html
    html = client.post("/import/confirm").get_data(as_text=True)
    assert "1 ticket(s) imported" in html and "3 row(s) skipped" in html
    assert [t.title for t in Ticket.query.all()] == ["Good one"]


def test_csv_upload(client, employee):
    login(client, "emp1@example.com")
    resp = upload(client, b"Title,Priority\nFrom CSV,High\n", "list.csv")
    assert resp.headers["Location"].endswith("/import/mapping")
    client.post("/import/mapping", data={"map_title": "0", "map_priority": "1"})
    client.post("/import/confirm")
    t = Ticket.query.one()
    assert (t.title, t.priority) == ("From CSV", "High")


def test_rejects_wrong_type_and_broken_files(client, employee, upload_folder):
    login(client, "emp1@example.com")
    html = upload(client, b"x", "old.xls").get_data(as_text=True)
    assert "Only .xlsx and .csv files" in html
    html = upload(client, b"not excel", "broken.xlsx").get_data(as_text=True)
    assert "could not be read" in html
    html = upload(client, xlsx_bytes([[None, None], ["a", "b"]])).get_data(as_text=True)
    assert "must contain the column headers" in html
    html = client.post("/import", data={}, content_type="multipart/form-data").get_data(as_text=True)
    assert "Please choose a file." in html
    assert uploaded_files(upload_folder) == []


def test_file_too_large(app, client, employee, monkeypatch):
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 1000)
    login(client, "emp1@example.com")
    resp = upload(client, b"Title\n" + b"x" * 5000, "big.csv")
    assert resp.status_code == 413 and "too large" in resp.get_data(as_text=True)


def test_mapping_without_title_is_rejected(client, employee):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title", "Type"], ["a", "Task"]]))
    html = client.post("/import/mapping", data={"map_title": "", "map_type": "1"}).get_data(as_text=True)
    assert "Please choose the column that holds the Title." in html
    html = client.post("/import/mapping", data={"map_title": "0", "map_type": "0"}).get_data(as_text=True)
    assert "only be used for one field" in html
    # Out-of-range or garbage column numbers are treated as "not imported".
    resp = client.post("/import/mapping", data={"map_title": "0", "map_type": "99", "map_status": "x"})
    assert resp.headers["Location"].endswith("/import/preview")


def test_steps_without_upload_redirect(client, employee):
    login(client, "emp1@example.com")
    for resp in [client.get("/import/mapping"), client.get("/import/preview"),
                 client.post("/import/confirm")]:
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/import")


def test_preview_before_mapping_redirects(client, employee):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["a"]]))
    resp = client.get("/import/preview")
    assert resp.headers["Location"].endswith("/import/mapping")


def test_cancel_deletes_file(client, employee, upload_folder):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["a"]]))
    assert len(uploaded_files(upload_folder)) == 1
    client.post("/import/cancel")
    assert uploaded_files(upload_folder) == []
    assert client.get("/import/preview").status_code == 302
    assert Ticket.query.count() == 0


def test_new_upload_replaces_unfinished_one(client, employee, upload_folder):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["a"]]))
    upload(client, xlsx_bytes([["Title"], ["b"]]))
    assert len(uploaded_files(upload_folder)) == 1


def test_confirm_twice_imports_once(client, employee):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["a"]]))
    client.post("/import/mapping", data={"map_title": "0"})
    client.post("/import/confirm")
    resp = client.post("/import/confirm")  # e.g. browser refresh
    assert resp.status_code == 302
    assert Ticket.query.count() == 1


def test_missing_upload_file_is_handled(client, employee, upload_folder):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["a"]]))
    shutil.rmtree(upload_folder)
    resp = client.get("/import/mapping")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/import")


def test_titles_are_escaped(client, employee):
    login(client, "emp1@example.com")
    upload(client, xlsx_bytes([["Title"], ["<script>alert(1)</script>"]]))
    client.post("/import/mapping", data={"map_title": "0"})
    html = client.get("/import/preview").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
