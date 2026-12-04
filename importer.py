"""Excel / CSV import: reading files, matching columns and checking rows.

Defensive by design: a bad file becomes an ImportFileError with a clear message,
and a bad row becomes a problem row (listed with its sheet, row number and
reason). Nothing here should ever crash on user data, and no row is dropped
silently.
"""
import csv
import io
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime

import openpyxl
from openpyxl.utils import get_column_letter

from models import (
    PRIORITIES, STATUSES, TICKET_TYPES, TO_DO, Sprint, Ticket, User,
    add_history, db, visible_tickets,
)

ALLOWED_EXTENSIONS = (".xlsx", ".csv")
MAX_TITLE_LENGTH = 200

# (field key, label shown on the mapping screen). Headers are matched to the
# key ignoring case, spaces, underscores and other punctuation.
FIELDS = [
    ("type", "Type"),
    ("title", "Title"),
    ("description", "Description"),
    ("priority", "Priority"),
    ("status", "Status"),
    ("owner", "Owner (email)"),
    ("sprint", "Sprint"),
    ("start_date", "Start date"),
    ("end_date", "End date"),
    ("linked_story", "Linked story"),
]
FIELD_KEYS = [key for key, _ in FIELDS]
REQUIRED_FIELDS = ["title"]
MANAGER_ONLY_FIELDS = ["owner", "sprint"]


class ImportFileError(Exception):
    """The file cannot be read at all. The message is shown to the user."""


@dataclass
class Sheet:
    name: str
    rows: list  # list of lists of cell values; rows[0] is the header row


# ---------- reading files ----------

def read_file(path, display_name=None):
    """Read an .xlsx or .csv file into a list of Sheets."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xlsx":
        return _read_xlsx(path)
    if ext == ".csv":
        return [Sheet(display_name or "CSV", _read_csv(path))]
    raise ImportFileError("Only .xlsx and .csv files can be imported.")


def _read_xlsx(path):
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # openpyxl raises many kinds of errors for broken files
        raise ImportFileError("This file could not be read as an Excel (.xlsx) file.") from e
    try:
        return [Sheet(ws.title, [list(r) for r in ws.iter_rows(values_only=True)])
                for ws in wb.worksheets]
    except Exception as e:
        raise ImportFileError("This Excel file is damaged and could not be read.") from e
    finally:
        wb.close()  # releases the file so it can be deleted on Windows


def _read_csv(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # Excel on Windows often saves CSV as Windows-1252
        text = raw.decode("cp1252", errors="replace")
    first_line = text.split("\n", 1)[0]
    delimiter = max([",", ";", "\t"], key=first_line.count)  # "," when none is found
    try:
        return [list(r) for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]
    except csv.Error as e:
        raise ImportFileError("This CSV file could not be read.") from e


def header_problem(sheets):
    """An error message if the file has no usable header row, else None."""
    if not sheets:
        return "The file has no sheets."
    if not header_key(sheets[0]):
        return "The first row of the first sheet must contain the column headers, but it is empty."
    return None


# ---------- cell values ----------

def cell_text(value):
    """A cell value as trimmed text ('' for empty). 5.0 becomes '5'."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize(text):
    return re.sub(r"[^a-z0-9]", "", cell_text(text).lower())


def parse_date_value(value):
    """A real date cell, DD/MM/YYYY or YYYY-MM-DD. Returns (date or None, ok)."""
    if isinstance(value, datetime):
        return value.date(), True
    if isinstance(value, date):
        return value, True
    text = cell_text(value)
    if not text:
        return None, True
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date(), True
        except ValueError:
            pass
    return None, False


def match_choice(text, choices):
    """The allowed value matching text (any case), or None."""
    for choice in choices:
        if choice.lower() == text.lower():
            return choice
    return None


def parse_ticket_ref(text):
    """'TKT-5' or '5' -> 5. None if it is not a sensible ticket number."""
    text = cell_text(text).upper().removeprefix("TKT-").strip()
    return int(text) if text.isdigit() and len(text) <= 9 else None


# ---------- column mapping ----------

def header_key(sheet):
    """Normalised header names (trailing empty cells removed), used to compare sheets."""
    if not sheet.rows:
        return []
    names = [normalize(v) for v in sheet.rows[0]]
    while names and not names[-1]:
        names.pop()
    return names


def header_labels(sheet):
    """Header texts for the mapping dropdowns. Empty headers get a column letter."""
    labels = []
    for i in range(len(header_key(sheet))):
        text = cell_text(sheet.rows[0][i])
        labels.append(text or f"(column {get_column_letter(i + 1)})")
    return labels


def auto_mapping(sheet):
    """{field key: column index or None}, matching headers like 'Start Date' to start_date."""
    names = header_key(sheet)
    return {key: names.index(normalize(key)) if normalize(key) in names else None
            for key in FIELD_KEYS}


def mapping_problems(mapping):
    errors = []
    labels = dict(FIELDS)
    for key in REQUIRED_FIELDS:
        if mapping.get(key) is None:
            errors.append(f"Please choose the column that holds the {labels[key]}.")
    used = [i for i in mapping.values() if i is not None]
    if len(used) != len(set(used)):
        errors.append("Each column can only be used for one field.")
    return errors


# ---------- checking rows ----------

@dataclass
class RowResult:
    sheet: str
    row: int  # row number as shown in Excel (the header is row 1)
    blank: bool = False
    title: str = ""
    values: dict = field(default_factory=dict)  # cleaned values for a new ticket
    problems: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.blank and not self.problems


@dataclass
class ImportCheck:
    rows: list
    messages: list  # whole-file messages (skipped sheets, ignored columns)

    @property
    def good(self):
        return [r for r in self.rows if r.ok]

    @property
    def skipped(self):
        """Skipped rows for display: dicts with sheet, first, last, reasons.
        Runs of blank rows are grouped into one entry."""
        out = []
        for r in self.rows:
            if r.ok:
                continue
            prev = out[-1] if out else None
            if (r.blank and prev and prev["blank"] and prev["sheet"] == r.sheet
                    and prev["last"] == r.row - 1):
                prev["last"] = r.row
                continue
            out.append({"sheet": r.sheet, "first": r.row, "last": r.row, "blank": r.blank,
                        "title": r.title, "reasons": ["Blank row."] if r.blank else r.problems})
        return out

    @property
    def skipped_count(self):
        return sum(1 for r in self.rows if not r.ok)


class _Lookups:
    """Database lookups, loaded once per check instead of once per row."""

    def __init__(self, user, sprint):
        self.user = user
        self.active_sprint = sprint
        self.users = {u.email.lower(): u for u in User.query.all()}
        self.sprints = {s.name.lower(): s for s in Sprint.query.all()}
        self.stories = {t.id: t for t in
                        visible_tickets(user).filter(Ticket.type == "Story").all()}


def check_file(sheets, mapping, user, sprint):
    """Check every data row of every sheet. `sprint` is the active sprint (or None)."""
    messages = []
    if not user.is_manager and any(mapping.get(k) is not None for k in MANAGER_ONLY_FIELDS):
        messages.append("You are not a manager, so the Owner and Sprint columns are ignored "
                        "and all tickets go to the Backlog.")
    lookups = _Lookups(user, sprint)
    first_header = header_key(sheets[0]) if sheets else []
    rows = []
    for sheet in sheets:
        if not sheet.rows or not header_key(sheet):
            messages.append(f"Sheet '{sheet.name}' is empty and was skipped.")
            continue
        if header_key(sheet) != first_header:
            messages.append(f"Sheet '{sheet.name}' was skipped: its column headers are "
                            "different from the first sheet's.")
            continue
        for number, cells in enumerate(sheet.rows[1:], start=2):
            rows.append(check_row(sheet.name, number, cells, mapping, lookups))
    return ImportCheck(rows=rows, messages=messages)


def check_row(sheet_name, row_number, cells, mapping, lookups):
    r = RowResult(sheet=sheet_name, row=row_number)
    if all(cell_text(c) == "" for c in cells):
        r.blank = True
        return r

    def raw(key):
        idx = mapping.get(key)
        return cells[idx] if idx is not None and idx < len(cells) else None

    def text(key):
        return cell_text(raw(key))

    # Title, type, priority, status
    r.title = text("title")
    if not r.title:
        r.problems.append("Title is empty.")
    elif len(r.title) > MAX_TITLE_LENGTH:
        r.problems.append(f"Title is longer than {MAX_TITLE_LENGTH} characters.")

    def choice(key, label, choices, default):
        value = text(key)
        if not value:
            return default
        found = match_choice(value, choices)
        if found is None:
            r.problems.append(f"{label} '{value}' is not valid (use {', '.join(choices)}).")
        return found

    ticket_type = choice("type", "Type", TICKET_TYPES, "Task")
    priority = choice("priority", "Priority", PRIORITIES, "Medium")
    status = choice("status", "Status", STATUSES, TO_DO)

    # Owner and sprint: managers only (ignored for everyone else).
    owner = sprint = None
    if lookups.user.is_manager:
        email = text("owner")
        if email:
            owner = lookups.users.get(email.lower())
            if owner is None:
                r.problems.append(f"Owner '{email}' is not a known user email.")
            elif not owner.active:
                r.problems.append(f"Owner '{email}' is a deactivated user.")
                owner = None
        sprint_name = text("sprint")
        if sprint_name:
            sprint = lookups.sprints.get(sprint_name.lower())
            active = lookups.active_sprint
            if sprint is None:
                r.problems.append(f"Sprint '{sprint_name}' does not exist.")
            elif active is None or sprint.id != active.id:
                r.problems.append(f"Sprint '{sprint_name}' is not the active sprint"
                                  + (f" ({active.name})." if active else "."))
                sprint = None

    # Dates: only sprint tickets have them; empty dates come from the sprint.
    start = end = None
    if sprint is None:
        if status is not None and status != TO_DO:
            r.notes.append(f"Status '{status}' changed to To Do (Backlog tickets are always To Do).")
            status = TO_DO
        if text("start_date") or text("end_date"):
            r.notes.append("Dates dropped (Backlog tickets have no dates).")
    else:
        start, ok_start = parse_date_value(raw("start_date"))
        end, ok_end = parse_date_value(raw("end_date"))
        for ok, label, key in ((ok_start, "Start date", "start_date"), (ok_end, "End date", "end_date")):
            if not ok:
                r.problems.append(f"{label} '{text(key)}' is not a valid date "
                                  "(use DD/MM/YYYY or YYYY-MM-DD).")
        if start and end and start > end:
            r.problems.append("Start date is after the end date.")
        start = start or sprint.start_date
        end = end or sprint.end_date

    # Linked story: Defects only, must be an existing Story the uploader can see.
    story = None
    ref = text("linked_story")
    if ref and ticket_type is not None:
        if ticket_type != "Defect":
            r.problems.append(f"Linked story is only allowed on Defects (this row is a {ticket_type}).")
        else:
            story = lookups.stories.get(parse_ticket_ref(ref))
            if story is None:
                r.problems.append(f"Linked story '{ref}' is not an existing Story.")

    r.values = {
        "title": r.title, "description": text("description"), "type": ticket_type,
        "priority": priority, "status": status, "owner": owner, "sprint": sprint,
        "start_date": start, "end_date": end, "linked_story": story,
    }
    return r


# ---------- creating tickets ----------

def create_tickets(check, user):
    """Create a ticket (with a 'created' history row) for every good row.
    Returns the new tickets. The caller commits."""
    created = []
    for r in check.good:
        ticket = Ticket(creator=user, **r.values)
        db.session.add(ticket)
        add_history(ticket, user, "created", None, ticket.status)
        created.append(ticket)
    db.session.flush()
    return created
