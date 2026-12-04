"""Create the tables and sample data. Safe to run again: existing data is skipped.

Run:  .\\venv\\Scripts\\python.exe seed.py
"""
from datetime import date, timedelta

from models import (
    DEFAULT_SPRINT_LENGTH_DAYS, Setting, Sprint, Team, Ticket, User, add_history, db,
)

SEED_PASSWORD = "ChangeMe123!"
SEED_USERS = [
    ("Manager", "manager@example.com", "manager"),
    ("Employee 1", "emp1@example.com", "employee"),
    ("Employee 2", "emp2@example.com", "employee"),
]


def seed(today=None):
    """Insert seed data that does not exist yet. Must run inside an app context.
    Returns a list of lines describing what happened."""
    today = today or date.today()
    report = []
    db.create_all()

    team = Team.query.filter_by(name="Team Alpha").first()
    if team is None:
        team = Team(name="Team Alpha")
        db.session.add(team)
        report.append("Created team Team Alpha.")
    else:
        report.append("Team Alpha already exists - skipped.")

    users = {}
    for name, email, role in SEED_USERS:
        user = User.query.filter_by(email=email).first()
        if user is None:
            user = User(name=name, email=email, role=role, team=team, active=True)
            user.set_password(SEED_PASSWORD)
            db.session.add(user)
            report.append(f"Created user {email}.")
        else:
            report.append(f"User {email} already exists - skipped.")
        users[email] = user

    setting = db.session.get(Setting, 1)
    if setting is None:
        setting = Setting(id=1, sprint_length_days=DEFAULT_SPRINT_LENGTH_DAYS)
        db.session.add(setting)
        report.append(f"Set sprint length to {DEFAULT_SPRINT_LENGTH_DAYS} days.")

    sprint = Sprint.query.filter_by(name="Sprint 1").first()
    if sprint is None:
        sprint = Sprint(name="Sprint 1", start_date=today,
                        end_date=today + timedelta(days=setting.sprint_length_days - 1))
        db.session.add(sprint)
        report.append(f"Created Sprint 1 ({sprint.start_date} to {sprint.end_date}).")
    else:
        report.append("Sprint 1 already exists - skipped.")

    db.session.flush()

    if Ticket.query.first() is not None:
        report.append("Tickets already exist - skipped sample tickets.")
    else:
        mgr, e1, e2 = users["manager@example.com"], users["emp1@example.com"], users["emp2@example.com"]
        # (type, title, priority, status, owner, in_sprint)
        samples = [
            ("Feature", "Customer self-service portal", "High", "In Progress", mgr, True),
            ("Story", "User can reset password from login page", "High", "In Progress", e1, True),
            ("Story", "Show order history on profile page", "Medium", "To Do", e2, True),
            ("Task", "Set up staging database", "Medium", "Done", e1, True),
            ("Task", "Write API documentation for orders endpoint", "Low", "In Review", e2, True),
            ("Defect", "Login button not working on Safari", "Critical", "In Progress", e2, True),
            ("Story", "Export order history to PDF", "Low", "To Do", None, False),
            ("Defect", "Profile photo upload fails above 2 MB", "Medium", "To Do", None, False),
        ]
        created = []
        for ttype, title, priority, status, owner, in_sprint in samples:
            t = Ticket(
                type=ttype, title=title, description="", priority=priority, status=status,
                owner=owner, creator=mgr,
                sprint=sprint if in_sprint else None,
                start_date=sprint.start_date if in_sprint else None,
                end_date=sprint.end_date if in_sprint else None,
            )
            db.session.add(t)
            add_history(t, mgr, "created", None, status)
            created.append(t)
        created[5].linked_story = created[1]  # Safari defect -> reset-password story
        report.append(f"Created {len(created)} sample tickets.")

    db.session.commit()
    return report


if __name__ == "__main__":
    from app import create_app

    app = create_app()
    with app.app_context():
        for line in seed():
            print(line)
    print(f"Done. Seed users log in with password {SEED_PASSWORD}")
