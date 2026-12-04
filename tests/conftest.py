"""Shared test setup. Tests ALWAYS use TEST_DATABASE_URL (task_tracker_test)."""
import os
import sys

import pytest
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
from models import Team, User, db  # noqa: E402

PASSWORD = "Password123"


def _test_database_url():
    load_dotenv()
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.exit("TEST_DATABASE_URL is not set in .env", returncode=1)
    if not url.rstrip("/").endswith("/task_tracker_test") or url == os.environ.get("DATABASE_URL"):
        pytest.exit("TEST_DATABASE_URL must point to the task_tracker_test database", returncode=1)
    return url


@pytest.fixture(scope="session")
def app():
    return create_app(database_url=_test_database_url(), TESTING=True, WTF_CSRF_ENABLED=False)


@pytest.fixture(autouse=True)
def clean_db(app):
    """Every test starts with empty tables."""
    with app.app_context():
        db.drop_all()
        db.create_all()
        yield
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def team():
    t = Team(name="Team Alpha")
    db.session.add(t)
    db.session.commit()
    return t


def make_user(team, name, email, role="employee", active=True):
    u = User(name=name, email=email, role=role, team=team, active=active)
    u.set_password(PASSWORD)
    db.session.add(u)
    db.session.commit()
    return u


@pytest.fixture
def manager(team):
    return make_user(team, "Manager", "manager@example.com", role="manager")


@pytest.fixture
def employee(team):
    return make_user(team, "Employee 1", "emp1@example.com")


def login(client, email, password=PASSWORD):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)


# ---------- step 2: sprint and ticket helpers ----------

@pytest.fixture
def sprint():
    """An active sprint covering today."""
    from datetime import date, timedelta
    from models import Sprint
    today = date.today()
    s = Sprint(name="Sprint 1", start_date=today - timedelta(days=2), end_date=today + timedelta(days=11))
    db.session.add(s)
    db.session.commit()
    return s


@pytest.fixture
def employee2(team):
    return make_user(team, "Employee 2", "emp2@example.com")


@pytest.fixture
def other_team_employee():
    other = Team(name="Team Beta")
    db.session.add(other)
    db.session.commit()
    return make_user(other, "Beta Person", "beta@example.com")


def make_ticket(creator, title="A ticket", type="Task", priority="Medium", status="To Do",
                owner=None, sprint=None, **extra):
    from models import Ticket
    t = Ticket(title=title, type=type, priority=priority, status=status, creator=creator,
               owner=owner, sprint=sprint, **extra)
    db.session.add(t)
    db.session.commit()
    return t
