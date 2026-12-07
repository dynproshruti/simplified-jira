# Simple Team Task Tracker (simplified JIRA)

A small task-tracking web app for one team: a manager assigns and tracks work,
employees create and move tickets. Keep everything simple. This is not a full
JIRA clone.

Stack (fixed): Python + Flask, Flask-Login, werkzeug.security password hashes,
PostgreSQL via Flask-SQLAlchemy + psycopg, Jinja templates + Bootstrap,
SortableJS + Chart.js only, openpyxl, Flask-WTF (CSRF only), python-dotenv,
pytest. Tables are created with `db.create_all()` (no migration tool yet).

Files: `app.py` (routes), `models.py` (tables), `seed.py`, `templates/`,
`static/`, `.env`, `requirements.txt`.

---

## Progress

Update this section at the end of every step.

| Step | What | Status | Notes |
|---|---|---|---|
| 0 | Working practices setup (CLAUDE.md, .gitignore, .env.example, settings) | Done | Decisions confirmed, settings.json approved, git initialised (no commits). Example files are in `examples/`. |
| 1 | Setup, DB connection, .env, models, seed.py, login, change password, Admin page | Done | 33 tests pass. venv on Python 3.14 (psycopg 3.3.9 OK). Bootstrap 5.3.3 in `static/bootstrap/`. `create_app(database_url, **config)` factory in app.py; tests use TEST_DATABASE_URL only. Deactivation clears Backlog tickets' dates. Home page is a placeholder until step 2. |
| 2 | Board (create/edit/drag/delete) and ticket history | Done | 80 tests pass; user checked all drag/assign/delete flows in the browser. Rules live in `models.py` (`move_problem`, `can_*`, `move_ticket`); drag = POST `/tickets/<id>/move` JSON with `X-CSRFToken`. SortableJS 1.15.6 in `static/sortable/`. Board reloads after a successful drag. Form ids go through `parse_id`/`get_by_id` (no overflow crashes). |
| 3 | Sprints and automatic rollover | Done | 100 tests pass; user checked it in the browser. `roll_over()` / `set_sprint_length()` in `models.py`; rollover runs in `before_request` with a `SELECT ... FOR UPDATE` lock on the settings row. Sprint length form on Admin (`POST /admin/sprint-length`). `ticket_history.changed_by_id` is now nullable: the existing `task_tracker` DB needs a one-time `ALTER TABLE ticket_history ALTER COLUMN changed_by_id DROP NOT NULL;` (`create_all` does not alter existing tables). |
| 4 | Excel import with column mapping | Done | 163 tests pass; user checked it in the browser. Parsing/checking in `importer.py` (no Flask); routes `/import` -> `/import/mapping` -> `/import/preview` -> `/import/confirm` (+ `/import/cancel`) in app.py. Upload state in `session["import"]`; rows are re-checked at confirm. Uploads max 5 MB (`MAX_CONTENT_LENGTH`). |
| 5 | Dashboard with cards, charts and filters | Done | 186 tests pass; user checked it in the browser. Counting in `dashboard.py` (no Flask); route `GET /dashboard` with `sprint` (id or `all`), `team_id`, `employee_id` query params (manager-only filters; bad values fall back to defaults). Chart data passed as `|tojson` in a `<script type="application/json">`, drawn by `static/dashboard.js`. Chart.js 4.4.1 in `static/chart/`. |
| 6 | Glass look (approved from a preview page) | Done | 191 tests pass; user checked it in the browser. All styling in `static/glass.css` (loaded after Bootstrap; no layout or logic changes). Templates use `badge-soft` + `pri-*`/`tone-*` and `badge-type` + `type-*` classes, `kpi-dot dot-*` on dashboard cards. Chart colours and Chart.js defaults at the top of `static/dashboard.js`. `tests/test_style.py` checks the HTML hooks. |

---

## Working rules

1. **One build step per session.** When a step is done and the user confirms
   it works, remind them to start a fresh session (`/clear`) before the next
   step. Never start a step until the user says so (e.g. "start step 1").
2. **Keep it simple.** No new layers, libraries or abstractions unless they
   solve a real problem in this app. If one seems needed, ask first.
3. **Hard rules are enforced on the server** in the route code, on every
   request, never only by hiding things in the page:
   - only a manager sets a ticket's owner;
   - anyone in the team may move a ticket between the Backlog and the active
     sprint (by dragging); tickets can only go into the active sprint;
   - inside the sprint, only the ticket's owner or a manager changes its
     status; an unassigned ticket in the sprint can only be moved by a manager;
   - only the owner or a manager marks a ticket Done; only a manager moves a
     ticket out of Done;
   - only a manager deletes tickets;
   - employees can only see and edit tickets of their own team;
   - manager-only pages (Admin) reject non-managers.
   *(Adapted to the decisions below — the reviewer was removed. Confirmed by user.)*
4. **Excel import uses defensive parsing.** Never crash on missing columns,
   extra columns, blank rows, wrong date formats, unknown names, or invalid
   type/priority/status values. Never silently drop a row: every skipped row
   is shown with its sheet, row number and reason.
5. **Security.**
   - All settings (DATABASE_URL, SECRET_KEY) come from `.env`. Nothing is
     hardcoded.
   - Separate `.env` values for local and (later) hosted environments.
   - SQLAlchemy queries only; never build SQL from strings.
   - Jinja auto-escaping stays on; never use `|safe` on user-entered text.
   - CSRF protection on every form and on the drag-and-drop requests.
6. **Testing (pytest), written in each step, not at the end.**
   - Unit tests for logic: permission checks, sprint rollover, overdue
     calculation, story defect count, Excel column auto-matching and row
     validation.
   - Integration tests against a SEPARATE test PostgreSQL database
     (`task_tracker_test`, URL in `.env` as `TEST_DATABASE_URL`), never the
     real `task_tracker` database.
   - One end-to-end flow test using Flask's test client (no browser
     automation): log in, create ticket, manager assigns it, move it through
     the statuses to Done.
   - pytest is listed in `requirements.txt`.
   - Run all tests at the end of each step and show the results. A step is
     not finished if any test fails.
7. **Self-review at the end of every step.** Before saying a step is done,
   check and report: no hardcoded settings; proper error handling (no
   unhandled crashes, clear messages); tests written and passing; the
   server-side permission rules in rule 3 are enforced.
8. If code becomes messy or duplicated, say so and propose a small clean-up
   before adding the next feature.
9. If something keeps going wrong, fix it by adding a clearer rule to this
   file, not by starting over.
10. Never guess or invent requirements. If something is unclear or missing,
    ask. Before each step, list the files that will be created or changed.
    After each step, give Windows PowerShell commands to run and test it.
    These commands always start with "stop the running server (Ctrl+C) and
    start it again": a running `app.py` keeps serving the old code until it
    is restarted (this caused a "nothing changed" scare after step 2).

---

## Decisions

### Environment and database
- Windows, PowerShell. Python 3.14.3 (if psycopg fails on 3.14, install 3.12 or 3.13).
- Use a `venv` (setup commands to be given in step 1).
- PostgreSQL 17.9 on `localhost:5432`, user `postgres`, database `task_tracker`
  (not created yet; give the commands). PostgreSQL 16 on port 5433 is left alone.
- `psql` is not on PATH. Call it as
  `& "C:\Program Files\PostgreSQL\17\bin\psql.exe" ...` (one line, starting with `&`).
- Bootstrap, SortableJS and Chart.js are stored locally in `static/` (no CDN).
- Excel: openpyxl only (no pandas, no xlrd).
- Flask-WTF is used only for CSRF protection, not its form classes.
- python-dotenv loads `.env`. The hosted environment (later) uses `.env.production`.
- Test database: `task_tracker_test` on the same PostgreSQL 17 (`TEST_DATABASE_URL`).
- Git is used in this folder. Never commit unless the user asks.
- Claude Code permissions are in `.claude/settings.json` (approved by user):
  `.env` / `.env.production` can't be read or edited, destructive DB commands are denied.

### Users, passwords and teams
- More than one manager is allowed. All managers have full powers and see all teams.
- A manager cannot deactivate or demote their own account.
- The manager types a new user's first password in the Admin form.
- Password rule (first password, reset, own change): at least 8 characters.
- Login is by email (case-insensitive).
- Users can change their own password (a "Change password" page, linked from the top bar).
- Managers can reset a user's password.
- Admin can edit a user's name, email, role, team and active flag.
- Teams can be added, renamed and deleted. Deleting a team that still has users is blocked.
- The manager belongs to a team.
- Users are deactivated, never deleted. A deactivated user cannot log in and is
  hidden from owner dropdowns and dashboard charts. Their unfinished tickets
  lose their owner and move to the Backlog (with a history row). Their Done
  tickets keep them as owner.
- A red Logout button in the top bar.

### Tickets
- The reviewer is removed from the project entirely (no `reviewer_id`, not in
  forms, not in Excel import).
- IDs shown as `TKT-1`, `TKT-2`, ...
- Required: title, type, priority. New tickets start with status To Do.
- Feature is only a label (no links to Stories).
- `linked_story_id` is only for Defects and must point to a Story. Anyone may
  set it, when creating or later when editing.
- Changing a Story to another type unlinks its Defects. Changing a Defect to
  another type clears its linked story.
- Ticket dates are filled from the sprint's dates when the ticket enters a
  sprint, only if they are empty. They are never overwritten and stay
  editable. Backlog tickets have no dates. A rolled-over ticket keeps its old
  end date (so it shows as Overdue).
- Overdue = end_date has passed and status is not Done.
- A ticket's team = its owner's team; an unassigned ticket belongs to its
  creator's team.
- History rows are written for create, owner assignment, status changes and
  sprint/Backlog moves. Edits of title, description, priority or dates are not logged.

### Permissions
- Employees see only their own team's tickets. Managers see all teams.
- Anyone in the team can edit title, description, type, priority, dates and linked story.
- Only a manager sets the owner.
- Anyone can drag tickets between the Backlog and the active sprint.
  There is no sprint dropdown in the ticket form.
- Inside the sprint, only the owner or a manager can change a ticket's status.
  An unassigned ticket in the sprint can only be moved by a manager.
- Only the owner or a manager marks Done. Done is final, except a manager can
  move a ticket out of Done.
- Only a manager can delete tickets. Deleting a ticket deletes its history.
  Deleting a Story unlinks its Defects.
- A forbidden drag: the card snaps back and a red message appears at the top of the board.

### Board
- Columns: Backlog, To Do, In Progress, In Review, Done.
- Shows only the active sprint plus the Backlog. No page for closed sprints.
- Backlog tickets have status To Do and no sprint.
- Tickets can only be put into the active sprint.
- Status changes only by dragging cards (no status field in the ticket form).
- Dragging a ticket from the Backlog into To Do: anyone in the team. Into
  In Progress / In Review / Done: also needs the status rule (owner or manager;
  unassigned needs a manager).
- Dragging a sprint ticket to the Backlog resets it to To Do and clears its
  dates. A To Do ticket: anyone. Other statuses: owner or manager. Done: manager only.
- Managers get a "Team" filter on the board (default "All teams").
- Cards are sorted by priority (Critical first), then ID. No manual ordering.
- Until step 3, the active sprint = the sprint whose dates include today.

### Sprints
- Default sprint length: 14 days, end day included (start 3 Dec -> end 16 Dec).
  Stored in the `settings` table (single row).
- `seed.py` creates "Sprint 1" starting today.
- Changing the sprint length also changes the current sprint's end date. If
  the new end date is already past, the sprint rolls over immediately.
- Rollover repeats until there is a sprint covering today (missed sprints are
  created too). Names increment automatically ("Sprint 2", "Sprint 3", ...).
- Unfinished (not Done) tickets move to the next sprint and keep their status.
- "Today" = the laptop/server's local date. A sprint ending today is still active today.
- Rollover is checked at the start of every request (no background job). The
  next sprint starts the day after the previous one ends.
- If no sprint exists at all, "Sprint 1" starting today is created automatically.
- Rollover history rows have no user (`changed_by_id` is NULL) and show "System".
- Managers change the sprint length on the Admin page: whole days, 1 to 90.
  Changing it does not change any ticket's dates.

### Excel import
- File types: `.xlsx` (openpyxl) and `.csv` (Python's built-in csv module). No `.xls`.
- The header is always the first row. All sheets are imported, using one column
  mapping built from the first sheet's headers. A sheet with different headers
  is skipped with a message.
- Importable fields: type, title, description, priority, status, owner, sprint,
  start date, end date, linked story.
- Owner is matched by email, case-insensitive.
- Empty values get defaults: type Task, priority Medium, status To Do.
- Sprint is matched by name, case-insensitive. Empty = Backlog. Only the active
  sprint is accepted; an unknown or closed sprint makes it a problem row.
- Rows going to the Backlog are forced to status To Do.
- Dates accepted: DD/MM/YYYY (day first), YYYY-MM-DD, and real Excel date cells.
- Linked story is optional: `TKT-5` or `5`. If it does not point to an existing
  Story, it is a problem row.
- Problem rows are skipped; the rest are imported.
- If the uploader is not a manager, the owner and sprint columns are ignored
  and tickets go to the Backlog.
- Imported tickets get a "created" history row.
- The uploaded file is kept in `uploads/` between the upload, mapping and
  preview screens, and deleted after the import.
- Unknown or deactivated owner email (manager upload) = problem row.
- Linked story on a row that is not a Defect = problem row. The story must
  be one the uploader can see.
- Rows going to the Backlog: dates are dropped (note in preview), not a problem.
- Any logged-in user can import. Max file size 5 MB.
- Headers are auto-matched ignoring case/spaces/underscores; the user can change
  the mapping. Title must be mapped. Values (type/priority/status) ignore case.
- Blank title, title over 200 chars, start after end, bad date = problem row.
- Blank rows are listed as skipped (runs of blank rows grouped).
- CSV: UTF-8, fallback Windows-1252; delimiter `,` `;` or tab from the header line.
- No duplicate check: importing the same file twice creates tickets twice.
- Abandoned uploads older than a day are deleted on the next upload.

### Dashboard
- Employees see only their own numbers, with only the sprint filter.
  Managers get sprint, team and employee filters.
- Default filter: the active sprint; any sprint can be picked from the dropdown.
- Open = any status except Done (Backlog tickets count as open).
- Sprint progress chart counts tickets. "All sprints" shows one bar per sprint (done vs remaining).
- Managers who own tickets appear in the "work per employee" chart.
  Deactivated users do not appear.
- Seven cards: Total, Open, Done (with % done), Overdue, Critical/High open,
  Open defects, Avg open age (days since created, open tickets only).
- Charts: sprint progress (done vs remaining, stacked bars), weekly created vs
  moved to Done (from history; weeks start Monday; a sprint's weeks, or the last
  8 weeks for "All sprints"), open by priority (donut), open by type (donut),
  work per employee (stacked by status; managers only, only active users who
  own at least one of the filtered tickets).
- Backlog tickets are counted for the active sprint and "All sprints", not when
  an older sprint is picked. The sprint progress chart never counts the Backlog.
- An employee's "own numbers" = tickets they own. A manager picking an employee
  sees that employee's owned tickets.
- Not built from the reference screenshot: upload/template/print buttons, tabs,
  "Reopened", "Aged > SLA days", stories-with-defect-count table (user chose not to).

### Look (glassmorphism, step 6)
- Approved by the user from a preview page. Light only (no dark mode).
- Background: soft blue-grey with navy / steel blue / slate patches (no violet or pink).
- Frosted translucent panels, 16px corners (12px on ticket cards), pill buttons,
  blue-to-violet gradient primary button, frosted top bar with dark text.
- Priority badges: soft tinted pills. Critical red, High amber, Medium blue, Low teal.
- Type badges: neutral tag with a coloured dot. Feature violet, Story green, Task blue, Defect red.
- Dashboard cards: a coloured dot before the label instead of a coloured left edge.
- Charts use the badge colours. Red only for Critical / Defect / Overdue. Status is a
  blue scale (To Do light -> In Review dark) with green for Done; Remaining is light slate.
  Chart colours were checked for colour-blind readers; keep that if they change.

### Seed data
- Team "Team Alpha"; `manager@example.com`, `emp1@example.com`,
  `emp2@example.com`; password `ChangeMe123!` for all three; "Sprint 1"
  starting today; about 8 sample tickets of mixed types and statuses.
- Running `seed.py` again skips data that already exists.

---

## Examples to work from

Use these as the pattern to follow instead of inventing formats.

- Sample Excel file (for step 4): `examples/sample_tickets.xlsx`.
- Reference dashboard screenshot (for step 5): `examples/Screenshot 2026-11-16 170836.png`.
- Read each file at the start of its step. If it conflicts with the Decisions
  above, ask the user before building.

---

## Later (hosting)

Record only; do nothing about these yet.
- Add Flask-Migrate before the first hosted deployment; make database changes
  through it, with tests run before and after.
- Separate SECRET_KEY and database password for the hosted environment.
- Regular database backups with pg_dump.
- Basic error logging, and a simple way for users to report problems.
