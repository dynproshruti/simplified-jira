# Simple Team Task Tracker

A small task-tracking web app for one team, a simplified JIRA. A manager assigns
and tracks work; employees create tickets and move them across a board.

## Features

- **Login and users**: login by email, change your own password, red Logout button.
  Managers add, edit, deactivate and reset passwords for users, and manage teams on the Admin page.
- **Board**: columns Backlog, To Do, In Progress, In Review and Done. Tickets move by
  drag-and-drop between the Backlog and the active sprint. Every create, owner change,
  status change and sprint move is recorded in the ticket's history.
- **Sprints**: fixed-length sprints (14 days by default, set on the Admin page).
  When a sprint ends, unfinished tickets roll over to the next sprint automatically.
- **Excel / CSV import**: upload `.xlsx` or `.csv`, map columns to ticket fields,
  preview, then import. Rows with problems are listed with sheet, row number and reason.
- **Dashboard**: seven summary cards and charts (sprint progress, weekly created vs done,
  open by priority, open by type, work per employee), with sprint, team and employee filters.
- **Permissions enforced on the server**: only a manager sets owners, deletes tickets or
  moves tickets out of Done; inside the sprint only the owner or a manager changes status;
  employees only see their own team's tickets.

Ticket types: Feature, Story, Task, Defect (a Defect can link to a Story).
Priorities: Critical, High, Medium, Low.

## Tech stack

Python, Flask, Flask-Login, Flask-SQLAlchemy, PostgreSQL (psycopg), Flask-WTF (CSRF),
Jinja + Bootstrap 5, SortableJS, Chart.js, openpyxl, python-dotenv, pytest.
Bootstrap, SortableJS and Chart.js are stored locally in `static/` (no CDN).

## Project layout

| Path | What it holds |
|---|---|
| `app.py` | Flask app factory and routes |
| `models.py` | Database tables and ticket/sprint rules |
| `importer.py` | Excel/CSV parsing and row checks |
| `dashboard.py` | Dashboard counts and chart data |
| `seed.py` | Sample team, users, sprint and tickets |
| `templates/` | Jinja pages |
| `static/` | CSS, JavaScript and local libraries |
| `tests/` | pytest tests |
| `examples/` | Sample Excel file for import |

## Setup (Windows, PowerShell)

Requirements: Python 3.12+ and PostgreSQL 17.

1. Create the databases (one for the app, one for tests):

   ```powershell
   & "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -c "CREATE DATABASE task_tracker;"
   & "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -c "CREATE DATABASE task_tracker_test;"
   ```

2. Create a virtual environment and install the packages:

   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and fill in your database password and a secret key:

   ```powershell
   Copy-Item .env.example .env
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

4. Load the sample data and start the app:

   ```powershell
   python seed.py
   python app.py
   ```

   Open http://127.0.0.1:5000 in a browser.

### Sample logins

All use the password `ChangeMe123!` (change it after logging in):

- `manager@example.com` (manager)
- `emp1@example.com` (employee)
- `emp2@example.com` (employee)

## Running the tests

Tests use the separate `task_tracker_test` database (`TEST_DATABASE_URL` in `.env`),
never the real one.

```powershell
python -m pytest
```

## Notes

- Tables are created with `db.create_all()`; there is no migration tool yet.
- Never commit `.env`. It holds the database password and secret key.
