"""Database tables and the small pieces of logic that belong to them."""
from datetime import date, datetime, timedelta

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, or_
from sqlalchemy.orm import aliased
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

ROLES = ["manager", "employee"]
TICKET_TYPES = ["Feature", "Story", "Task", "Defect"]
PRIORITIES = ["Low", "Medium", "High", "Critical"]
STATUSES = ["To Do", "In Progress", "In Review", "Done"]
DONE = "Done"
TO_DO = "To Do"
BACKLOG = "Backlog"
BOARD_COLUMNS = [BACKLOG] + STATUSES
PRIORITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}

MIN_PASSWORD_LENGTH = 8
DEFAULT_SPRINT_LENGTH_DAYS = 14
MIN_SPRINT_LENGTH_DAYS = 1
MAX_SPRINT_LENGTH_DAYS = 90


def password_problem(password):
    """Return an error message if the password is not allowed, else None."""
    if len(password or "") < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    return None


class Team(db.Model):
    __tablename__ = "teams"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

    users = db.relationship("User", back_populates="team")


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False)  # stored lower-case
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="employee")
    team_id = db.Column(db.Integer, db.ForeignKey("teams.id"), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)

    team = db.relationship("Team", back_populates="users")

    @property
    def is_active(self):  # used by Flask-Login: inactive users cannot log in
        return self.active

    @property
    def is_manager(self):
        return self.role == "manager"

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password or "")


class Setting(db.Model):
    """Single row (id=1) with app-wide settings."""
    __tablename__ = "settings"
    id = db.Column(db.Integer, primary_key=True)
    sprint_length_days = db.Column(db.Integer, nullable=False, default=DEFAULT_SPRINT_LENGTH_DAYS)


class Sprint(db.Model):
    __tablename__ = "sprints"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)


class Ticket(db.Model):
    __tablename__ = "tickets"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    type = db.Column(db.String(20), nullable=False)
    priority = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="To Do")
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    creator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    sprint_id = db.Column(db.Integer, db.ForeignKey("sprints.id"), nullable=True)  # None = Backlog
    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    linked_story_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    owner = db.relationship("User", foreign_keys=[owner_id])
    creator = db.relationship("User", foreign_keys=[creator_id])
    sprint = db.relationship("Sprint")
    linked_story = db.relationship("Ticket", remote_side=[id])
    history = db.relationship(
        "TicketHistory", back_populates="ticket",
        cascade="all, delete-orphan", order_by="TicketHistory.id",
    )

    @property
    def key(self):
        return f"TKT-{self.id}"

    @property
    def team_id(self):
        """A ticket's team is its owner's team; unassigned = its creator's team."""
        return self.owner.team_id if self.owner is not None else self.creator.team_id

    @property
    def team(self):
        return self.owner.team if self.owner is not None else self.creator.team

    @property
    def column(self):
        return BACKLOG if self.sprint_id is None else self.status

    def is_overdue(self, today=None):
        """Overdue = end date has passed and the ticket is not Done."""
        today = today or date.today()
        return self.end_date is not None and self.end_date < today and self.status != DONE


class TicketHistory(db.Model):
    __tablename__ = "ticket_history"
    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False)
    # NULL = done by the system (automatic sprint rollover); shown as "System".
    changed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    action = db.Column(db.String(20), nullable=False)  # created / owner / status / sprint
    old_value = db.Column(db.String(200), nullable=True)
    new_value = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    ticket = db.relationship("Ticket", back_populates="history")
    changed_by = db.relationship("User")


def add_history(ticket, changed_by, action, old_value=None, new_value=None):
    db.session.add(TicketHistory(
        ticket=ticket, changed_by=changed_by, action=action,
        old_value=old_value, new_value=new_value,
    ))


def deactivate_user(user, changed_by):
    """Deactivate a user. Their unfinished tickets lose the owner and go to the
    Backlog (status To Do, no dates), each change logged in history.
    Done tickets keep them as owner. The caller commits."""
    user.active = False
    tickets = Ticket.query.filter(Ticket.owner_id == user.id, Ticket.status != DONE).all()
    for t in tickets:
        add_history(t, changed_by, "owner", user.name, None)
        t.owner = None
        if t.sprint is not None:
            add_history(t, changed_by, "sprint", t.sprint.name, "Backlog")
            t.sprint = None
        if t.status != "To Do":
            add_history(t, changed_by, "status", t.status, "To Do")
            t.status = "To Do"
        t.start_date = None
        t.end_date = None
    return tickets


# ---------- sprint ----------

def active_sprint(today=None):
    """The sprint whose dates include today (end day included), or None."""
    today = today or date.today()
    return (Sprint.query
            .filter(Sprint.start_date <= today, Sprint.end_date >= today)
            .order_by(Sprint.start_date.desc())
            .first())


def latest_sprint():
    return Sprint.query.order_by(Sprint.start_date.desc(), Sprint.id.desc()).first()


def lock_settings():
    """The settings row, locked until commit so two requests cannot roll over
    (or change the length) at the same time. Created with defaults if missing."""
    setting = db.session.query(Setting).filter_by(id=1).with_for_update().first()
    if setting is None:
        setting = Setting(id=1, sprint_length_days=DEFAULT_SPRINT_LENGTH_DAYS)
        db.session.add(setting)
        db.session.flush()
    return setting


def sprint_end(start, length_days):
    """End day is included: a 14-day sprint starting 3 Dec ends 16 Dec."""
    return start + timedelta(days=length_days - 1)


def next_sprint_name():
    n = Sprint.query.count() + 1
    while Sprint.query.filter_by(name=f"Sprint {n}").first() is not None:
        n += 1
    return f"Sprint {n}"


def new_sprint(start, length_days):
    s = Sprint(name=next_sprint_name(), start_date=start, end_date=sprint_end(start, length_days))
    db.session.add(s)
    db.session.flush()
    return s


def roll_over(today=None):
    """Make sure a sprint covers today. Every ended sprint is followed by a new
    one starting the next day (missed sprints are created too). Unfinished
    tickets move along, keeping their status and dates (empty dates are filled
    from the new sprint). Returns the sprints created. The caller commits."""
    today = today or date.today()
    current = latest_sprint()
    if current is not None and current.end_date >= today:
        return []  # quick check without a lock: nothing to do
    length = lock_settings().sprint_length_days
    current = latest_sprint()  # read again now that we hold the lock
    created = []
    if current is None:
        current = new_sprint(today, length)
        created.append(current)
    while current.end_date < today:
        nxt = new_sprint(current.end_date + timedelta(days=1), length)
        created.append(nxt)
        unfinished = Ticket.query.filter(Ticket.sprint_id == current.id, Ticket.status != DONE).all()
        for t in unfinished:
            add_history(t, None, "sprint", current.name, nxt.name)
            t.sprint = nxt
            if t.start_date is None:
                t.start_date = nxt.start_date
            if t.end_date is None:
                t.end_date = nxt.end_date
        db.session.flush()
        current = nxt
    return created


def set_sprint_length(text, today=None):
    """Change the sprint length (whole days, 1 to 90) and the active sprint's end
    date; rolls over at once if that end date is now past. Ticket dates are not
    changed. Returns an error message, or None. The caller commits."""
    text = str(text or "").strip()
    days = int(text) if text.isdigit() and len(text) <= 3 else None
    if days is None or not MIN_SPRINT_LENGTH_DAYS <= days <= MAX_SPRINT_LENGTH_DAYS:
        return (f"Sprint length must be a whole number of days between "
                f"{MIN_SPRINT_LENGTH_DAYS} and {MAX_SPRINT_LENGTH_DAYS}.")
    today = today or date.today()
    lock_settings().sprint_length_days = days
    current = active_sprint(today)
    if current is not None:
        current.end_date = sprint_end(current.start_date, days)
    roll_over(today)
    return None


# ---------- visibility ----------

def ticket_query_for_team(team_id):
    """Tickets belonging to a team (owner's team, or creator's team if unassigned)."""
    owner, creator = aliased(User), aliased(User)
    return (Ticket.query
            .outerjoin(owner, Ticket.owner_id == owner.id)
            .join(creator, Ticket.creator_id == creator.id)
            .filter(func.coalesce(owner.team_id, creator.team_id) == team_id))


def visible_tickets(user, team_id=None):
    """Query of tickets the user may see. Managers see all teams (optionally one team);
    employees only their own team."""
    if not user.is_manager:
        return ticket_query_for_team(user.team_id)
    if team_id is not None:
        return ticket_query_for_team(team_id)
    return Ticket.query


def board_tickets(user, sprint, team_id=None):
    """Backlog tickets plus the active sprint's tickets, sorted by priority then ID."""
    q = visible_tickets(user, team_id)
    if sprint is not None:
        q = q.filter(or_(Ticket.sprint_id.is_(None), Ticket.sprint_id == sprint.id))
    else:
        q = q.filter(Ticket.sprint_id.is_(None))
    return sorted(q.all(), key=lambda t: (PRIORITY_ORDER.get(t.priority, 99), t.id))


# ---------- permissions (checked on the server on every request) ----------

def can_view(user, ticket):
    """Managers see every ticket; employees only their own team's tickets.
    Anyone who can see a ticket may edit its normal fields."""
    return user.is_manager or ticket.team_id == user.team_id


def can_change_status(user, ticket):
    """Only the owner or a manager changes status (unassigned: manager only)."""
    return user.is_manager or (ticket.owner_id is not None and ticket.owner_id == user.id)


def can_set_owner(user):
    return user.is_manager


def can_delete(user):
    return user.is_manager


def move_problem(user, ticket, column, sprint):
    """Check a drag of `ticket` into board `column`. Returns an error message,
    or None if the move is allowed. `sprint` is the active sprint (or None)."""
    if column not in BOARD_COLUMNS:
        return "Unknown board column."
    if not can_view(user, ticket):
        return "You cannot move tickets of another team."
    if ticket.sprint_id is not None and (sprint is None or ticket.sprint_id != sprint.id):
        return "This ticket is in a sprint that is not active."
    if column == ticket.column:
        return None
    if column != BACKLOG and sprint is None:
        return "There is no active sprint."
    new_status = TO_DO if column == BACKLOG else column
    if ticket.status == DONE and new_status != DONE and not user.is_manager:
        return "Only a manager can move a ticket out of Done."
    if new_status != ticket.status and not can_change_status(user, ticket):
        if ticket.owner_id is None:
            return "An unassigned ticket can only change status by a manager."
        return "Only the ticket's owner or a manager can change its status."
    return None


# ---------- changes that write history ----------

def move_ticket(ticket, column, sprint, changed_by):
    """Apply an allowed move (check move_problem first). The caller commits."""
    if column == BACKLOG:
        if ticket.sprint is not None:
            add_history(ticket, changed_by, "sprint", ticket.sprint.name, BACKLOG)
            ticket.sprint = None
            ticket.start_date = None  # Backlog tickets have no dates
            ticket.end_date = None
        new_status = TO_DO
    else:
        if ticket.sprint is None:
            add_history(ticket, changed_by, "sprint", BACKLOG, sprint.name)
            ticket.sprint = sprint
            # Dates come from the sprint only if they are empty; never overwritten.
            if ticket.start_date is None:
                ticket.start_date = sprint.start_date
            if ticket.end_date is None:
                ticket.end_date = sprint.end_date
        new_status = column
    if new_status != ticket.status:
        add_history(ticket, changed_by, "status", ticket.status, new_status)
        ticket.status = new_status


def set_owner(ticket, owner, changed_by):
    """Change the owner (managers only - checked by the caller), with history."""
    if owner is ticket.owner:
        return
    add_history(ticket, changed_by, "owner",
                ticket.owner.name if ticket.owner else None,
                owner.name if owner else None)
    ticket.owner = owner


def change_type(ticket, new_type):
    """Story -> other type unlinks its Defects; Defect -> other clears its linked story."""
    if ticket.type == "Story" and new_type != "Story" and ticket.id is not None:
        Ticket.query.filter_by(linked_story_id=ticket.id).update({"linked_story_id": None})
    if new_type != "Defect":
        ticket.linked_story = None
    ticket.type = new_type


def delete_ticket(ticket):
    """Delete a ticket and its history. Deleting a Story unlinks its Defects.
    The caller commits."""
    Ticket.query.filter_by(linked_story_id=ticket.id).update({"linked_story_id": None})
    db.session.delete(ticket)
