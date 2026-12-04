"""Unit tests for importer.py: parsing, column matching and row checking."""
from datetime import date, datetime, timedelta

import openpyxl
import pytest

from conftest import make_ticket, make_user
from importer import (
    ImportFileError, Sheet, auto_mapping, cell_text, check_file, create_tickets,
    header_labels, header_problem, mapping_problems, match_choice, parse_date_value,
    parse_ticket_ref, read_file,
)
from models import Sprint, Ticket, TicketHistory, db

HEADERS = ["Type", "Title", "Description", "Priority", "Status", "Owner", "Sprint",
           "Start Date", "End Date", "Linked Story"]


def sheet(*rows, headers=HEADERS, name="Tickets"):
    return Sheet(name, [list(headers)] + [list(r) for r in rows])


def row(type="", title="", description="", priority="", status="", owner="", sprint="",
        start="", end="", linked=""):
    return [type, title, description, priority, status, owner, sprint, start, end, linked]


def check(user, active, *sheets):
    return check_file(list(sheets), auto_mapping(sheets[0]), user, active)


# ---------- small parsers ----------

def test_cell_text():
    assert cell_text(None) == ""
    assert cell_text("  hi ") == "hi"
    assert cell_text(5.0) == "5"
    assert cell_text(5.5) == "5.5"
    assert cell_text(7) == "7"


@pytest.mark.parametrize("value, expected", [
    (datetime(2026, 12, 7, 0, 0), date(2026, 12, 7)),
    (date(2026, 12, 7), date(2026, 12, 7)),
    ("07/12/2026", date(2026, 12, 7)),   # day first
    ("7/12/2026", date(2026, 12, 7)),
    ("2026-12-07", date(2026, 12, 7)),
    ("", None),
    (None, None),
])
def test_parse_date_valid(value, expected):
    assert parse_date_value(value) == (expected, True)


@pytest.mark.parametrize("value", ["31/02/2026", "12/31/2026", "next week", "2026/12/07", 45000])
def test_parse_date_invalid(value):
    assert parse_date_value(value) == (None, False)


def test_match_choice_ignores_case():
    assert match_choice("defect", ["Story", "Defect"]) == "Defect"
    assert match_choice("IN PROGRESS", ["To Do", "In Progress"]) == "In Progress"
    assert match_choice("Bug", ["Story", "Defect"]) is None


def test_parse_ticket_ref():
    assert parse_ticket_ref("TKT-5") == 5
    assert parse_ticket_ref("tkt-12") == 12
    assert parse_ticket_ref("5") == 5
    assert parse_ticket_ref(5.0) == 5
    assert parse_ticket_ref("abc") is None
    assert parse_ticket_ref("99999999999999") is None  # would overflow the database


# ---------- column matching ----------

def test_auto_mapping_matches_headers_loosely():
    s = Sheet("S", [["TITLE", "start_date", "End-Date", "linked story", "Extra column", None]])
    m = auto_mapping(s)
    assert m["title"] == 0 and m["start_date"] == 1 and m["end_date"] == 2
    assert m["linked_story"] == 3
    assert m["type"] is None and m["owner"] is None


def test_auto_mapping_sample_headers():
    m = auto_mapping(sheet())
    assert [m[k] for k in ["type", "title", "description", "priority", "status", "owner",
                           "sprint", "start_date", "end_date", "linked_story"]] == list(range(10))


def test_mapping_problems():
    assert mapping_problems({"title": 0, "type": 1}) == []
    assert "Title" in mapping_problems({"title": None, "type": 1})[0]
    assert mapping_problems({"title": 0, "type": 0}) == ["Each column can only be used for one field."]


def test_header_labels_name_empty_headers():
    assert header_labels(Sheet("S", [["Title", None, "Type", None, None]])) == ["Title", "(column B)", "Type"]


def test_header_problem():
    assert header_problem([]) == "The file has no sheets."
    assert "empty" in header_problem([Sheet("S", [])])
    assert "empty" in header_problem([Sheet("S", [[None, ""], ["x", "y"]])])
    assert header_problem([sheet()]) is None


# ---------- reading files ----------

def test_read_xlsx_all_sheets_and_dates(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "First"
    ws.append(["Title", "Start Date"])
    ws.append(["A", datetime(2026, 12, 7)])
    ws2 = wb.create_sheet("Second")
    ws2.append(["Title", "Start Date"])
    ws2.append(["B", "07/12/2026"])
    path = tmp_path / "t.xlsx"
    wb.save(path)
    sheets = read_file(str(path))
    assert [s.name for s in sheets] == ["First", "Second"]
    assert sheets[0].rows[1] == ["A", datetime(2026, 12, 7)]
    assert sheets[1].rows[1] == ["B", "07/12/2026"]


def test_read_broken_xlsx(tmp_path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"this is not an excel file")
    with pytest.raises(ImportFileError):
        read_file(str(path))


def test_read_csv_utf8_with_bom(tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes("﻿Title,Type\nCafé login,Task\n".encode("utf-8"))
    sheets = read_file(str(path), "t.csv")
    assert sheets[0].name == "t.csv"
    assert sheets[0].rows == [["Title", "Type"], ["Café login", "Task"]]


def test_read_csv_windows_encoding_and_semicolons(tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes("Title;Type\nCafé;Task\n".encode("cp1252"))
    assert read_file(str(path))[0].rows == [["Title", "Type"], ["Café", "Task"]]


def test_read_csv_with_nul_bytes_does_not_crash(tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes(b"Title\n\x00\x00\n")
    try:
        read_file(str(path))
    except ImportFileError:
        pass


def test_read_unknown_extension(tmp_path):
    path = tmp_path / "t.xls"
    path.write_bytes(b"x")
    with pytest.raises(ImportFileError):
        read_file(str(path))


# ---------- checking rows ----------

def test_defaults_for_empty_values(manager, sprint):
    result = check(manager, sprint, sheet(row(title="Just a title")))
    r = result.good[0]
    assert (r.values["type"], r.values["priority"], r.values["status"]) == ("Task", "Medium", "To Do")
    assert r.values["sprint"] is None and r.values["owner"] is None
    assert r.notes == []


def test_values_are_matched_ignoring_case(manager, sprint):
    r = check(manager, sprint, sheet(row(type="defect", title="x", priority="CRITICAL",
                                         status="in review", sprint="sprint 1"))).good[0]
    assert (r.values["type"], r.values["priority"], r.values["status"]) == ("Defect", "Critical", "In Review")
    assert r.values["sprint"] is sprint


@pytest.mark.parametrize("field, value, message", [
    ("type", "Bug", "Type 'Bug' is not valid"),
    ("priority", "Urgent", "Priority 'Urgent' is not valid"),
    ("status", "Blocked", "Status 'Blocked' is not valid"),
])
def test_invalid_choices_are_problem_rows(manager, sprint, field, value, message):
    result = check(manager, sprint, sheet(row(title="x", **{field: value})))
    assert result.good == []
    assert message in result.skipped[0]["reasons"][0]


def test_title_required_and_max_length(manager, sprint):
    result = check(manager, sprint, sheet(row(description="no title"), row(title="x" * 201)))
    assert result.good == []
    assert result.skipped[0]["reasons"] == ["Title is empty."]
    assert "longer than 200" in result.skipped[1]["reasons"][0]


def test_owner_by_email_case_insensitive(manager, employee, sprint):
    r = check(manager, sprint, sheet(row(title="x", owner="EMP1@Example.com"))).good[0]
    assert r.values["owner"] is employee


def test_unknown_or_deactivated_owner_is_problem_row(manager, team, sprint):
    make_user(team, "Gone", "gone@example.com", active=False)
    result = check(manager, sprint, sheet(row(title="a", owner="nobody@example.com"),
                                          row(title="b", owner="gone@example.com")))
    assert result.good == []
    assert "not a known user" in result.skipped[0]["reasons"][0]
    assert "deactivated" in result.skipped[1]["reasons"][0]


def test_sprint_unknown_or_closed_is_problem_row(manager, sprint):
    db.session.add(Sprint(name="Sprint 0", start_date=date(2020, 1, 1), end_date=date(2020, 1, 14)))
    db.session.commit()
    result = check(manager, sprint, sheet(row(title="a", sprint="Sprint 99"),
                                          row(title="b", sprint="Sprint 0")))
    assert result.good == []
    assert "does not exist" in result.skipped[0]["reasons"][0]
    assert "not the active sprint (Sprint 1)" in result.skipped[1]["reasons"][0]


def test_sprint_row_dates_from_file_or_sprint(manager, sprint):
    result = check(manager, sprint, sheet(
        row(title="given", sprint="Sprint 1", start=datetime(2026, 12, 7), end="20/12/2026"),
        row(title="empty", sprint="Sprint 1"),
        row(title="half", sprint="Sprint 1", start="2026-12-08")))
    given, empty, half = [r.values for r in result.good]
    assert (given["start_date"], given["end_date"]) == (date(2026, 12, 7), date(2026, 12, 20))
    assert (empty["start_date"], empty["end_date"]) == (sprint.start_date, sprint.end_date)
    assert (half["start_date"], half["end_date"]) == (date(2026, 12, 8), sprint.end_date)


def test_bad_dates_are_problem_rows(manager, sprint):
    result = check(manager, sprint, sheet(
        row(title="a", sprint="Sprint 1", start="12/31/2026"),
        row(title="b", sprint="Sprint 1", start="20/12/2026", end="07/12/2026")))
    assert result.good == []
    assert "Start date '12/31/2026' is not a valid date" in result.skipped[0]["reasons"][0]
    assert result.skipped[1]["reasons"] == ["Start date is after the end date."]


def test_backlog_row_forced_to_do_and_dates_dropped(manager, sprint):
    r = check(manager, sprint, sheet(row(title="x", status="In Progress",
                                         start="not even a date", end="07/12/2026"))).good[0]
    assert r.values["status"] == "To Do"
    assert r.values["start_date"] is None and r.values["end_date"] is None
    assert len(r.notes) == 2


def test_employee_owner_and_sprint_ignored(employee, employee2, sprint):
    result = check(employee, sprint, sheet(row(title="x", owner="emp2@example.com", sprint="Sprint 1",
                                               status="Done", start="07/12/2026")))
    r = result.good[0]
    assert r.values["owner"] is None and r.values["sprint"] is None
    assert r.values["status"] == "To Do" and r.values["start_date"] is None
    assert "not a manager" in result.messages[0]


def test_employee_unknown_owner_is_not_a_problem(employee, sprint):
    assert len(check(employee, sprint, sheet(row(title="x", owner="nobody@example.com"))).good) == 1


def test_linked_story_rules(manager, sprint):
    story = make_ticket(manager, title="Story", type="Story")
    task = make_ticket(manager, title="Task")
    result = check(manager, sprint, sheet(
        row(type="Defect", title="ok key", linked=f"TKT-{story.id}"),
        row(type="Defect", title="ok number", linked=str(story.id)),
        row(type="Task", title="not a defect", linked=f"TKT-{story.id}"),
        row(type="Defect", title="points to task", linked=f"TKT-{task.id}"),
        row(type="Defect", title="missing", linked="TKT-9999"),
        row(type="Defect", title="garbage", linked="hello")))
    assert [r.values["linked_story"] for r in result.good] == [story, story]
    reasons = [s["reasons"][0] for s in result.skipped]
    assert "only allowed on Defects" in reasons[0]
    assert all("is not an existing Story" in r for r in reasons[1:])


def test_employee_cannot_link_story_of_other_team(employee, other_team_employee, sprint):
    story = make_ticket(other_team_employee, title="Beta story", type="Story")
    result = check(employee, sprint, sheet(row(type="Defect", title="x", linked=f"TKT-{story.id}")))
    assert result.good == []


def test_blank_rows_shown_and_grouped(manager, sprint):
    result = check(manager, sprint, sheet(row(title="a"), [None] * 10, [""] * 10, [None, "  "],
                                          row(title="b"), [None] * 10))
    assert len(result.good) == 2
    assert [(s["first"], s["last"], s["reasons"]) for s in result.skipped] == [
        (3, 5, ["Blank row."]), (7, 7, ["Blank row."])]
    assert result.skipped_count == 4


def test_extra_and_missing_columns(manager, sprint):
    s = Sheet("S", [["Title", "Notes", "Priority"], ["a", "ignored", "High"], ["b"], ["c", "x", "Low", "more", "cells"]])
    result = check(manager, sprint, s)
    assert [(r.title, r.values["priority"]) for r in result.good] == [("a", "High"), ("b", "Medium"), ("c", "Low")]


def test_row_numbers_and_sheets(manager, sprint):
    result = check(manager, sprint,
                   sheet(row(title="a"), row(type="Bug", title="bad"), name="One"),
                   sheet(row(title="c"), name="Two"),
                   sheet(row(title="d"), headers=["Something", "else"], name="Other"),
                   Sheet("Empty", []))
    assert [(r.sheet, r.row) for r in result.good] == [("One", 2), ("Two", 2)]
    assert (result.skipped[0]["sheet"], result.skipped[0]["first"]) == ("One", 3)
    assert any("'Other' was skipped" in m for m in result.messages)
    assert any("'Empty' is empty" in m for m in result.messages)


def test_no_active_sprint(manager):
    result = check(manager, None, sheet(row(title="x", sprint="Sprint 1"), row(title="y")))
    assert len(result.good) == 1
    assert "does not exist" in result.skipped[0]["reasons"][0]


def test_create_tickets_with_history(manager, employee, sprint):
    result = check(manager, sprint, sheet(
        row(type="Story", title="Imported", owner="emp1@example.com", sprint="Sprint 1", status="Done"),
        row(type="Bug", title="skipped")))
    created = create_tickets(result, manager)
    db.session.commit()
    assert len(created) == 1
    t = db.session.get(Ticket, created[0].id)
    assert (t.title, t.type, t.status, t.owner, t.creator, t.sprint) == (
        "Imported", "Story", "Done", employee, manager, sprint)
    history = TicketHistory.query.filter_by(ticket_id=t.id).all()
    assert [(h.action, h.new_value, h.changed_by) for h in history] == [("created", "Done", manager)]
