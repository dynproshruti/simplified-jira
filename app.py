"""Simple Team Task Tracker - Flask routes."""
import os
import re
import time
import uuid
from datetime import date
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for,
)
from flask_login import (
    LoginManager, current_user, login_required, login_user, logout_user,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import func

from dashboard import ALL_SPRINTS, dashboard_data, employee_choices
from importer import (
    ALLOWED_EXTENSIONS, FIELDS, MANAGER_ONLY_FIELDS, ImportFileError, auto_mapping, check_file,
    create_tickets, header_labels, header_problem, mapping_problems, read_file,
)
from models import (
    BOARD_COLUMNS, DEFAULT_SPRINT_LENGTH_DAYS, MAX_SPRINT_LENGTH_DAYS, MIN_SPRINT_LENGTH_DAYS,
    PRIORITIES, ROLES, STATUSES, TICKET_TYPES, TO_DO, Setting, Sprint, Team, Ticket, User,
    active_sprint, add_history, board_tickets, can_delete, can_set_owner, can_view,
    change_type, db, deactivate_user, delete_ticket, move_problem, move_ticket,
    password_problem, roll_over, set_owner, set_sprint_length, visible_tickets,
)

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Please log in to continue."
login_manager.login_message_category = "warning"

MAX_UPLOAD_MB = 5
UPLOAD_NAME_RE = re.compile(r"[0-9a-f]{32}\.(xlsx|csv)")  # names we give uploaded files
UPLOAD_MAX_AGE_SECONDS = 24 * 60 * 60  # abandoned uploads are removed after a day


@login_manager.user_loader
def load_user(user_id):
    user = db.session.get(User, int(user_id))
    # A user deactivated while logged in is logged out on their next request.
    return user if user is not None and user.active else None


def create_app(database_url=None, **config):
    """Build the app. Settings come from .env; tests pass their own database URL."""
    load_dotenv()
    secret_key = os.environ.get("SECRET_KEY")
    database_url = database_url or os.environ.get("DATABASE_URL")
    if not secret_key or not database_url:
        raise RuntimeError("SECRET_KEY and DATABASE_URL must be set in .env (see .env.example).")

    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secret_key,
        SQLALCHEMY_DATABASE_URI=database_url,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
        UPLOAD_FOLDER=os.path.join(app.root_path, "uploads"),
    )
    app.config.update(config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    register_routes(app)
    return app


def manager_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_manager:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def parse_id(text):
    """An id typed in a form or URL, or None if it is not a sensible whole number
    (very long numbers would overflow the database integer and crash)."""
    text = (text or "").strip()
    return int(text) if text.isdigit() and len(text) <= 9 else None


def get_by_id(model, text):
    row_id = parse_id(text)
    return db.session.get(model, row_id) if row_id is not None else None


def find_user_by_email(email):
    return User.query.filter(func.lower(User.email) == (email or "").strip().lower()).first()


def check_user_fields(name, email, role, team_id, editing_user=None):
    """Validate the Admin user fields. Returns (errors, team)."""
    errors = []
    if not name:
        errors.append("Name is required.")
    if not email or "@" not in email:
        errors.append("A valid email is required.")
    else:
        existing = find_user_by_email(email)
        if existing is not None and existing is not editing_user:
            errors.append("Another user already has that email.")
    if role not in ROLES:
        errors.append("Role must be manager or employee.")
    team = get_by_id(Team, team_id)
    if team is None:
        errors.append("Please choose a team.")
    return errors, team


def parse_date(text):
    """Parse a YYYY-MM-DD date from a date input. Returns (date or None, ok)."""
    text = (text or "").strip()
    if not text:
        return None, True
    try:
        return date.fromisoformat(text), True
    except ValueError:
        return None, False


def owner_choices():
    """Active users a manager may pick as owner (all teams)."""
    return User.query.filter_by(active=True).order_by(User.name).all()


def story_choices(user, exclude=None):
    """Stories the user may link a Defect to."""
    q = visible_tickets(user).filter(Ticket.type == "Story")
    if exclude is not None:
        q = q.filter(Ticket.id != exclude.id)
    return q.order_by(Ticket.id).all()


def ticket_form_values(ticket=None):
    if ticket is None:
        return {"title": "", "description": "", "type": "Task", "priority": "Medium",
                "owner_id": "", "linked_story_id": "", "start_date": "", "end_date": ""}
    return {
        "title": ticket.title, "description": ticket.description,
        "type": ticket.type, "priority": ticket.priority,
        "owner_id": str(ticket.owner_id or ""),
        "linked_story_id": str(ticket.linked_story_id or ""),
        "start_date": ticket.start_date.isoformat() if ticket.start_date else "",
        "end_date": ticket.end_date.isoformat() if ticket.end_date else "",
    }


def read_ticket_form(ticket):
    """Validate the submitted ticket form. `ticket` is None when creating.
    Returns (values, errors, cleaned); cleaned holds the parsed objects."""
    f = request.form
    values = {k: f.get(k, "").strip() for k in ticket_form_values()}
    values["description"] = f.get("description", "")
    errors, cleaned = [], {}

    if not values["title"]:
        errors.append("Title is required.")
    elif len(values["title"]) > 200:
        errors.append("Title must be at most 200 characters.")
    if values["type"] not in TICKET_TYPES:
        errors.append("Please choose a valid type.")
    if values["priority"] not in PRIORITIES:
        errors.append("Please choose a valid priority.")

    # Owner: only a manager sets it. For anyone else the field is ignored.
    if can_set_owner(current_user):
        owner = None
        if values["owner_id"]:
            owner = get_by_id(User, values["owner_id"])
            if owner is None or not owner.active:
                errors.append("Please choose an active user as owner.")
                owner = None
        cleaned["owner"] = owner

    # Linked story: only for Defects, must be a Story the user can see.
    story = None
    if values["type"] == "Defect" and values["linked_story_id"]:
        sid = values["linked_story_id"].upper().removeprefix("TKT-")
        story = get_by_id(Ticket, sid)
        if (story is None or story.type != "Story" or not can_view(current_user, story)
                or (ticket is not None and story.id == ticket.id)):
            errors.append("The linked story must be an existing Story.")
            story = None
    cleaned["linked_story"] = story

    # Dates: only sprint tickets have dates. Backlog tickets keep none.
    if ticket is not None and ticket.sprint_id is not None:
        start, ok1 = parse_date(values["start_date"])
        end, ok2 = parse_date(values["end_date"])
        if not ok1 or not ok2:
            errors.append("Dates must be valid dates.")
        elif start and end and start > end:
            errors.append("Start date cannot be after end date.")
        cleaned["start_date"], cleaned["end_date"] = start, end
    return values, errors, cleaned


def register_routes(app):

    # ---------- errors ----------

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403,
                               message="You do not have permission to do that."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(413)
    def too_large(e):
        return render_template("error.html", code=413,
                               message=f"The file is too large (maximum {MAX_UPLOAD_MB} MB)."), 413

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        if request.is_json:
            return jsonify(ok=False, error="Your session expired. Please reload the page."), 400
        return render_template("error.html", code=400,
                               message="The form expired or was invalid. Please go back, reload the page and try again."), 400

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template("error.html", code=500,
                               message="Something went wrong on the server. Please try again."), 500

    # ---------- sprint rollover (checked on every request) ----------

    @app.before_request
    def sprint_rollover():
        if request.endpoint == "static":
            return
        if roll_over():
            db.session.commit()

    # ---------- login / logout / password ----------

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("home"))
        email = ""
        if request.method == "POST":
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")
            user = find_user_by_email(email)
            if user is None or not user.check_password(password):
                flash("Wrong email or password.", "danger")
            elif not user.active:
                flash("This account has been deactivated. Please contact your manager.", "danger")
            else:
                login_user(user)
                return redirect(url_for("home"))
        return render_template("login.html", email=email)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("login"))

    @app.route("/change-password", methods=["GET", "POST"])
    @login_required
    def change_password():
        if request.method == "POST":
            current = request.form.get("current_password", "")
            new = request.form.get("new_password", "")
            confirm = request.form.get("confirm_password", "")
            problem = password_problem(new)
            if not current_user.check_password(current):
                flash("Your current password is wrong.", "danger")
            elif problem:
                flash(problem, "danger")
            elif new != confirm:
                flash("The new passwords do not match.", "danger")
            else:
                current_user.set_password(new)
                db.session.commit()
                flash("Your password has been changed.", "success")
                return redirect(url_for("home"))
        return render_template("change_password.html")

    # ---------- board ----------

    @app.route("/")
    @login_required
    def home():
        sprint = active_sprint()
        team_id, teams = None, []
        if current_user.is_manager:
            teams = Team.query.order_by(Team.name).all()
            team_id = parse_id(request.args.get("team_id"))
        columns = {c: [] for c in BOARD_COLUMNS}
        for t in board_tickets(current_user, sprint, team_id):
            columns[t.column].append(t)
        return render_template("board.html", sprint=sprint, columns=columns,
                               teams=teams, team_id=team_id, today=date.today())

    @app.route("/tickets/<int:ticket_id>/move", methods=["POST"])
    @login_required
    def ticket_move(ticket_id):
        ticket = db.session.get(Ticket, ticket_id)
        if ticket is None:
            return jsonify(ok=False, error="This ticket no longer exists. Please reload the page."), 404
        data = request.get_json(silent=True) or {}
        column = data.get("column")
        sprint = active_sprint()
        problem = move_problem(current_user, ticket, column, sprint)
        if problem:
            return jsonify(ok=False, error=problem), 403
        move_ticket(ticket, column, sprint, changed_by=current_user)
        db.session.commit()
        return jsonify(ok=True)

    # ---------- dashboard ----------

    @app.route("/dashboard")
    @login_required
    def dashboard():
        active = active_sprint()
        sprints = Sprint.query.order_by(Sprint.start_date.desc(), Sprint.id.desc()).all()
        choice = request.args.get("sprint", "")
        sprint = ALL_SPRINTS if choice == ALL_SPRINTS else (get_by_id(Sprint, choice) or active or ALL_SPRINTS)
        team_id = employee_id = None
        teams, employees = [], []
        if current_user.is_manager:  # employees never get team/employee filters
            teams = Team.query.order_by(Team.name).all()
            team_id = parse_id(request.args.get("team_id"))
            if team_id not in {t.id for t in teams}:
                team_id = None
            employees = employee_choices(team_id)
            employee_id = parse_id(request.args.get("employee_id"))
            if employee_id not in {u.id for u in employees}:
                employee_id = None
        data = dashboard_data(current_user, sprint, active, team_id, employee_id)
        charts = {  # handed to static/dashboard.js as JSON
            "priority": data["by_priority"],
            "type": data["by_type"],
            "statuses": STATUSES,
            "employees": data["per_employee"],
            "progress": data["progress"],
            "trend": [{"week": r["week"].strftime("%d %b"), "created": r["created"], "done": r["done"]}
                      for r in data["trend"]],
        }
        return render_template(
            "dashboard.html", data=data, charts=charts, sprints=sprints, active=active,
            sprint=sprint, all_sprints=ALL_SPRINTS, teams=teams, team_id=team_id,
            employees=employees, employee_id=employee_id,
        )

    # ---------- tickets ----------

    def form_context(ticket, values):
        return dict(ticket=ticket, values=values, types=TICKET_TYPES, priorities=PRIORITIES,
                    owners=owner_choices() if can_set_owner(current_user) else [],
                    stories=story_choices(current_user, exclude=ticket))

    @app.route("/tickets/new", methods=["GET", "POST"])
    @login_required
    def ticket_new():
        if request.method == "POST":
            values, errors, cleaned = read_ticket_form(None)
            if errors:
                for msg in errors:
                    flash(msg, "danger")
                return render_template("ticket_new.html", **form_context(None, values))
            ticket = Ticket(title=values["title"], description=values["description"],
                            type=values["type"], priority=values["priority"], status=TO_DO,
                            creator=current_user, linked_story=cleaned["linked_story"])
            db.session.add(ticket)
            add_history(ticket, current_user, "created", None, TO_DO)
            if cleaned.get("owner") is not None:
                set_owner(ticket, cleaned["owner"], changed_by=current_user)
            db.session.commit()
            flash(f"{ticket.key} created in the Backlog.", "success")
            return redirect(url_for("home"))
        return render_template("ticket_new.html", **form_context(None, ticket_form_values()))

    @app.route("/tickets/<int:ticket_id>", methods=["GET", "POST"])
    @login_required
    def ticket_view(ticket_id):
        ticket = db.session.get(Ticket, ticket_id) or abort(404)
        if not can_view(current_user, ticket):
            abort(403)
        if request.method == "POST":
            values, errors, cleaned = read_ticket_form(ticket)
            if errors:
                for msg in errors:
                    flash(msg, "danger")
                return render_template("ticket.html", **form_context(ticket, values))
            ticket.title = values["title"]
            ticket.description = values["description"]
            ticket.priority = values["priority"]
            change_type(ticket, values["type"])
            if ticket.type == "Defect":
                ticket.linked_story = cleaned["linked_story"]
            if "start_date" in cleaned:
                ticket.start_date, ticket.end_date = cleaned["start_date"], cleaned["end_date"]
            if "owner" in cleaned:
                set_owner(ticket, cleaned["owner"], changed_by=current_user)
            db.session.commit()
            flash(f"{ticket.key} saved.", "success")
            if not can_view(current_user, ticket):  # e.g. assigned to another team
                return redirect(url_for("home"))
            return redirect(url_for("ticket_view", ticket_id=ticket.id))
        return render_template("ticket.html", **form_context(ticket, ticket_form_values(ticket)))

    @app.route("/tickets/<int:ticket_id>/delete", methods=["POST"])
    @login_required
    def ticket_delete(ticket_id):
        if not can_delete(current_user):
            abort(403)
        ticket = db.session.get(Ticket, ticket_id) or abort(404)
        key = ticket.key
        delete_ticket(ticket)
        db.session.commit()
        flash(f"{key} deleted.", "success")
        return redirect(url_for("home"))

    # ---------- Admin (managers only) ----------

    @app.route("/admin")
    @manager_required
    def admin():
        users = User.query.order_by(User.active.desc(), User.name).all()
        teams = Team.query.order_by(Team.name).all()
        setting = db.session.get(Setting, 1)
        return render_template(
            "admin.html", users=users, teams=teams, roles=ROLES, sprint=active_sprint(),
            sprint_length=setting.sprint_length_days if setting else DEFAULT_SPRINT_LENGTH_DAYS,
            min_length=MIN_SPRINT_LENGTH_DAYS, max_length=MAX_SPRINT_LENGTH_DAYS)

    @app.route("/admin/sprint-length", methods=["POST"])
    @manager_required
    def admin_sprint_length():
        problem = set_sprint_length(request.form.get("sprint_length_days", ""))
        if problem:
            db.session.rollback()
            flash(problem, "danger")
        else:
            db.session.commit()
            sprint = active_sprint()
            days = db.session.get(Setting, 1).sprint_length_days
            flash(f"Sprint length set to {days} days. {sprint.name} now runs "
                  f"{sprint.start_date:%d %b %Y} to {sprint.end_date:%d %b %Y}.", "success")
        return redirect(url_for("admin"))

    @app.route("/admin/users/new", methods=["POST"])
    @manager_required
    def admin_add_user():
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "")
        team_id = request.form.get("team_id", "")
        password = request.form.get("password", "")
        errors, team = check_user_fields(name, email, role, team_id)
        problem = password_problem(password)
        if problem:
            errors.append(problem)
        if errors:
            for msg in errors:
                flash(msg, "danger")
            return redirect(url_for("admin"))
        user = User(name=name, email=email, role=role, team=team, active=True)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"User {name} added.", "success")
        return redirect(url_for("admin"))

    @app.route("/admin/users/<int:user_id>/edit", methods=["GET", "POST"])
    @manager_required
    def admin_edit_user(user_id):
        user = db.session.get(User, user_id) or abort(404)
        teams = Team.query.order_by(Team.name).all()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            role = request.form.get("role", "")
            team_id = request.form.get("team_id", "")
            active = request.form.get("active") == "on"
            errors, team = check_user_fields(name, email, role, team_id, editing_user=user)
            if user.id == current_user.id:
                if role != "manager":
                    errors.append("You cannot remove your own manager role.")
                if not active:
                    errors.append("You cannot deactivate your own account.")
            if errors:
                for msg in errors:
                    flash(msg, "danger")
                return render_template("admin_user_edit.html", user=user, teams=teams, roles=ROLES)
            user.name, user.email, user.role, user.team = name, email, role, team
            moved = []
            if user.active and not active:
                moved = deactivate_user(user, changed_by=current_user)
            elif not user.active and active:
                user.active = True
            db.session.commit()
            msg = f"User {user.name} saved."
            if moved:
                msg += f" {len(moved)} unfinished ticket(s) moved to the Backlog without an owner."
            flash(msg, "success")
            return redirect(url_for("admin"))
        return render_template("admin_user_edit.html", user=user, teams=teams, roles=ROLES)

    @app.route("/admin/users/<int:user_id>/reset-password", methods=["POST"])
    @manager_required
    def admin_reset_password(user_id):
        user = db.session.get(User, user_id) or abort(404)
        password = request.form.get("password", "")
        problem = password_problem(password)
        if problem:
            flash(problem, "danger")
        else:
            user.set_password(password)
            db.session.commit()
            flash(f"Password for {user.name} has been reset.", "success")
        return redirect(url_for("admin_edit_user", user_id=user.id))

    @app.route("/admin/teams/new", methods=["POST"])
    @manager_required
    def admin_add_team():
        name = request.form.get("name", "").strip()
        if not name:
            flash("Team name is required.", "danger")
        elif Team.query.filter(func.lower(Team.name) == name.lower()).first():
            flash("A team with that name already exists.", "danger")
        else:
            db.session.add(Team(name=name))
            db.session.commit()
            flash(f"Team {name} added.", "success")
        return redirect(url_for("admin"))

    @app.route("/admin/teams/<int:team_id>/rename", methods=["POST"])
    @manager_required
    def admin_rename_team(team_id):
        team = db.session.get(Team, team_id) or abort(404)
        name = request.form.get("name", "").strip()
        clash = Team.query.filter(func.lower(Team.name) == name.lower(), Team.id != team.id).first()
        if not name:
            flash("Team name is required.", "danger")
        elif clash:
            flash("A team with that name already exists.", "danger")
        else:
            team.name = name
            db.session.commit()
            flash(f"Team renamed to {name}.", "success")
        return redirect(url_for("admin"))

    @app.route("/admin/teams/<int:team_id>/delete", methods=["POST"])
    @manager_required
    def admin_delete_team(team_id):
        team = db.session.get(Team, team_id) or abort(404)
        if team.users:
            flash(f"Team {team.name} still has {len(team.users)} user(s) "
                  "(including deactivated ones). Move them to another team first.", "danger")
        else:
            db.session.delete(team)
            db.session.commit()
            flash(f"Team {team.name} deleted.", "success")
        return redirect(url_for("admin"))


    # ---------- Excel / CSV import ----------
    # The uploaded file stays in uploads/ (under a random name) while the user
    # goes through mapping and preview; it is deleted after the import or on cancel.

    def upload_path(name):
        return os.path.join(app.config["UPLOAD_FOLDER"], name)

    def remove_upload():
        state = session.pop("import", None)
        if state and UPLOAD_NAME_RE.fullmatch(state.get("file", "")):
            try:
                os.remove(upload_path(state["file"]))
            except OSError:
                pass

    def remove_old_uploads():
        folder = app.config["UPLOAD_FOLDER"]
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if UPLOAD_NAME_RE.fullmatch(name) and time.time() - os.path.getmtime(path) > UPLOAD_MAX_AGE_SECONDS:
                    os.remove(path)
            except OSError:
                pass

    def load_import():
        """The upload in progress as (state, sheets), or None if there is none."""
        state = session.get("import")
        if not isinstance(state, dict) or not UPLOAD_NAME_RE.fullmatch(state.get("file", "")):
            return None
        path = upload_path(state["file"])
        if not os.path.exists(path):
            return None
        try:
            return state, read_file(path, state.get("name"))
        except ImportFileError:
            return None

    def no_upload():
        session.pop("import", None)
        flash("Please upload a file first.", "warning")
        return redirect(url_for("import_upload"))

    @app.route("/import", methods=["GET", "POST"])
    @login_required
    def import_upload():
        if request.method == "POST":
            file = request.files.get("file")
            filename = (file.filename or "").strip()[-100:] if file else ""
            ext = os.path.splitext(filename)[1].lower()
            if not filename:
                flash("Please choose a file.", "danger")
            elif ext not in ALLOWED_EXTENSIONS:
                flash("Only .xlsx and .csv files can be imported.", "danger")
            else:
                remove_upload()  # a previous, unfinished import
                os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
                remove_old_uploads()
                name = uuid.uuid4().hex + ext
                file.save(upload_path(name))
                try:
                    problem = header_problem(read_file(upload_path(name), filename))
                except ImportFileError as e:
                    problem = str(e)
                if problem:
                    os.remove(upload_path(name))
                    flash(problem, "danger")
                else:
                    session["import"] = {"file": name, "name": filename, "mapping": None}
                    return redirect(url_for("import_mapping"))
        return render_template("import_upload.html", max_mb=MAX_UPLOAD_MB)

    @app.route("/import/mapping", methods=["GET", "POST"])
    @login_required
    def import_mapping():
        loaded = load_import()
        if loaded is None:
            return no_upload()
        state, sheets = loaded
        headers = header_labels(sheets[0])
        mapping = state.get("mapping") or auto_mapping(sheets[0])
        if request.method == "POST":
            mapping = {}
            for key, _ in FIELDS:
                idx = parse_id(request.form.get("map_" + key))
                mapping[key] = idx if idx is not None and idx < len(headers) else None
            errors = mapping_problems(mapping)
            if not errors:
                state["mapping"] = mapping
                session["import"] = state
                return redirect(url_for("import_preview"))
            for msg in errors:
                flash(msg, "danger")
        return render_template("import_mapping.html", state=state, fields=FIELDS,
                               headers=headers, mapping=mapping,
                               manager_only=MANAGER_ONLY_FIELDS, sheet_count=len(sheets))

    @app.route("/import/preview")
    @login_required
    def import_preview():
        loaded = load_import()
        if loaded is None:
            return no_upload()
        state, sheets = loaded
        if not state.get("mapping"):
            return redirect(url_for("import_mapping"))
        check = check_file(sheets, state["mapping"], current_user, active_sprint())
        return render_template("import_preview.html", state=state, check=check)

    @app.route("/import/confirm", methods=["POST"])
    @login_required
    def import_confirm():
        loaded = load_import()
        if loaded is None:
            return no_upload()
        state, sheets = loaded
        if not state.get("mapping"):
            return redirect(url_for("import_mapping"))
        # Checked again: users, sprints or stories may have changed since the preview.
        check = check_file(sheets, state["mapping"], current_user, active_sprint())
        created = create_tickets(check, current_user)
        db.session.commit()
        remove_upload()
        return render_template("import_result.html", state=state, check=check, created=created)

    @app.route("/import/cancel", methods=["POST"])
    @login_required
    def import_cancel():
        remove_upload()
        flash("Import cancelled.", "info")
        return redirect(url_for("home"))


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        db.create_all()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
