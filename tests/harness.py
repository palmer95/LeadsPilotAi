"""Safe local test bench for the backend.

Importing this module BEFORE any backend module guarantees that a test run cannot
reach anything real:
  * every credential the backend reads is replaced with a dummy, so the values in
    .env are never used (load_dotenv does not override variables already set)
  * MongoDB is an in-memory fake
  * Google Calendar and SMTP are fakes that only record what they were asked to do
  * outgoing network connections raise an error
The AI answer step is replaced by a fixed reply, so nothing here costs money.
"""
import os
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = Path(os.environ.get("LP_BACKEND_DIR", ROOT / "backend"))

os.environ.update({
    "MONGO_URI": "mongodb://127.0.0.1:1/test",
    "OPENAI_API_KEY": "test-not-a-key",
    "OPENAI_CHAT_MODEL": "",
    "ANTHROPIC_API_KEY": "",
    "FLASK_SECRET_KEY": "test-secret-at-least-32-bytes-long",
    "ONBOARD_API_KEY": "test-onboard",
    "SMTP_SERVER": "smtp.test.invalid",
    "SMTP_PORT": "465",
    "SMTP_USER": "bot@example.com",
    "SMTP_PASS": "test",
    "FROM_EMAIL": "bot@example.com",
    "GOOGLE_CLIENT_ID": "test",
    "GOOGLE_CLIENT_SECRET": "test",
    "GOOGLE_REDIRECT_URI": "http://localhost/callback",
    "CONFIG_BASE_URL": "http://config.test.invalid",
    "FRONTEND_URL": "http://localhost",
    "SUPERADMIN_EMAILS": "",
    "REQUIRE_CHAT_CONSENT": "false",
    "RATE_LIMIT_STORAGE_URI": "memory://",
    "LANGCHAIN_TRACING_V2": "false",
    "LANGSMITH_TRACING": "false",
})
os.environ.pop("CHAT_RATE_LIMIT", None)
os.environ.pop("BOOKING_RATE_LIMIT", None)


def _blocked(*_args, **_kwargs):
    raise OSError("network access is blocked during tests")


socket.socket.connect = _blocked
socket.socket.connect_ex = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked

import mongomock  # noqa: E402
import pymongo  # noqa: E402

pymongo.MongoClient = lambda *a, **k: mongomock.MongoClient()

# admin_calendar.py writes app.log into the current directory.
import tempfile  # noqa: E402

os.chdir(tempfile.mkdtemp(prefix="lp-tests-"))
sys.path.insert(0, str(BACKEND))

import admin_calendar  # noqa: E402
import api_routes  # noqa: E402
import app as app_module  # noqa: E402
import config_utils  # noqa: E402
import core  # noqa: E402
import sales_agent  # noqa: E402

assert isinstance(core.client, mongomock.MongoClient), "tests must never use a real database"

flask_app = app_module.app
AI_REPLY = "[AI ANSWER]"
BROWSER = {"User-Agent": "Mozilla/5.0 (test)"}

# Two invented businesses, shaped like real client configs.
CONFIGS = {
    "sunrise-media": {
        "business_name": "Sunrise Test Media",
        "team_email": "team@sunrise.example.com",
        "sales_triggers": ["book a shoot", "quote", "schedule", "get started"],
        "qualifying_questions": [
            "What type of shoot are you looking for?",
            "Where is the property located?",
            "How many square feet is the space?",
            "When are you hoping to schedule it?",
        ],
        "packages": [
            {"name": "Standard Package", "price": "Starting at $100"},
            {"name": "MLS Package", "price": "Starting at $200"},
        ],
        "business_hours": {d: ["09:00", "17:00"] for d in
                           ["monday", "tuesday", "wednesday", "thursday", "friday"]},
    },
    "harbor-app": {
        "business_name": "Harbor Test App",
        "team_email": "team@harbor.example.com",
        "sales_triggers": ["subscribe", "add", "purchase"],
        "qualifying_questions": ["What type of business do you have"],
        "packages": [
            {"name": "Starter", "price": "199"},
            {"name": "Pro", "price": "399"},
        ],
    },
    "plain-co": {
        "business_name": "Plain Test Co",
        "team_email": "team@plain.example.com",
        "qualifying_questions": [],
        "packages": [],
    },
}


class FakeSMTP:
    sent = []
    fail = False

    def __init__(self, *a, **k):
        if FakeSMTP.fail:
            raise OSError("mail server down")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, *a):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeCalendar:
    """Stands in for the Google Calendar service object."""
    events_made = []
    busy = []       # list of (start, end) ISO strings
    fail = False

    def freebusy(self):
        return self

    def events(self):
        return self

    def query(self, body):
        from dateutil import parser

        def run():
            lo, hi = parser.isoparse(body["timeMin"]), parser.isoparse(body["timeMax"])
            hits = [{"start": s, "end": e} for s, e in FakeCalendar.busy
                    if parser.isoparse(s) < hi and parser.isoparse(e) > lo]
            return {"calendars": {"primary": {"busy": hits}}}
        return _Call(run)

    def insert(self, calendarId, body, sendUpdates):
        def run():
            if FakeCalendar.fail:
                raise RuntimeError("calendar down")
            FakeCalendar.events_made.append(body)
            return {"id": "evt"}
        return _Call(run)


sales_agent.smtplib.SMTP_SSL = FakeSMTP
admin_calendar.build = lambda *a, **k: FakeCalendar()
_real_answer_query = api_routes.answer_query


def restart():
    """What a server restart (or a second gunicorn worker) does: process memory is gone."""
    for name in ("_session_memory", "_vectorstore_cache"):
        cache = getattr(core, name, None)
        if cache is not None:
            cache.clear()
    try:
        import session_store
        session_store._local.clear()
    except ImportError:
        pass


def reset_all():
    restart()
    for name in core.db.list_collection_names():
        core.db[name].delete_many({})
    FakeSMTP.sent, FakeSMTP.fail = [], False
    FakeCalendar.events_made, FakeCalendar.busy, FakeCalendar.fail = [], [], False
    for cache in (core._config_cache, config_utils._config_cache):
        cache.clear()
        cache.update({slug: {**cfg, "slug": slug} for slug, cfg in CONFIGS.items()})
    api_routes.answer_query = lambda *a, **k: AI_REPLY
    try:
        from rate_limit import limiter
        limiter.reset()
    except ImportError:
        pass


def connect_calendar(company):
    core.clients_collection.insert_one({"slug": company, "calendar_tokens": {
        "token": "t", "refresh_token": "r", "token_uri": "u",
        "client_id": "c", "client_secret": "s", "scopes": []}})


def say(client, company, text, session="s1", ip="203.0.113.5"):
    return client.post("/api/chat", json={"company": company, "query": text, "session_id": session},
                       headers={**BROWSER, "X-Real-IP": ip})
