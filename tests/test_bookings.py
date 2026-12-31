"""Calendar bookings against a fake Google Calendar."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from dateutil import parser
import harness as h

CO = "sunrise-media"
LA = ZoneInfo("America/Los_Angeles")
_days = datetime.now(LA) + timedelta(days=7)
_days += timedelta(days=(7 - _days.weekday()) % 7)      # a Monday at least a week out
SLOT = _days.replace(hour=10, minute=0, second=0, microsecond=0)


def book(client, ip="203.0.113.9", **over):
    body = {"slot": SLOT.isoformat(), "name": "Avery Stone", "email": "avery@example.com",
            "phone": "805-555-0101", "notes": "Gate code needed", "company": CO, **over}
    return client.post("/api/admin/calendar/book", json=body, headers={"X-Real-IP": ip})


@pytest.fixture(autouse=True)
def calendar():
    h.connect_calendar(CO)


def leads():
    return list(h.core.leads_collection.find())


def test_booking_reaches_calendar_and_leads(client):
    assert book(client).status_code == 200
    [event] = h.FakeCalendar.events_made
    assert parser.isoparse(event["start"]["dateTime"]) == SLOT
    assert parser.isoparse(event["end"]["dateTime"]) == SLOT + timedelta(minutes=30)
    assert "805-555-0101" in event["description"] and "Gate code" in event["description"]
    [lead] = leads()
    assert (lead["booking_status"], lead["phone"], lead["company_slug"]) == ("booked", "805-555-0101", CO)


def test_slot_from_another_time_zone_keeps_its_moment(client):
    ny = SLOT.astimezone(ZoneInfo("America/New_York"))
    assert book(client, slot=ny.isoformat()).status_code == 200
    assert parser.isoparse(h.FakeCalendar.events_made[0]["start"]["dateTime"]) == SLOT


def test_utc_slot_keeps_its_moment(client):
    utc = SLOT.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")
    assert book(client, slot=utc).status_code == 200
    assert parser.isoparse(h.FakeCalendar.events_made[0]["start"]["dateTime"]) == SLOT


def test_taken_slot_is_refused(client):
    h.FakeCalendar.busy = [(SLOT.isoformat(), (SLOT + timedelta(minutes=30)).isoformat())]
    assert book(client).status_code == 409
    assert not h.FakeCalendar.events_made and not leads()


@pytest.mark.parametrize("over", [
    {"slot": (datetime.now(LA) - timedelta(days=1)).isoformat()}, {"slot": "soon"}, {"email": "avery at example"},
    {"email": ""}, {"name": ""}, {"company": {"$ne": None}}, {"email": ["a@example.com"]}])
def test_bad_requests_are_refused(client, over):
    assert book(client, **over).status_code == 400
    assert not h.FakeCalendar.events_made and not leads()


def test_calendar_failure_still_keeps_the_visitor(client):
    h.FakeCalendar.fail = True
    assert book(client).status_code == 500
    assert book(client).status_code == 500
    [lead] = leads()
    assert lead["booking_status"] == "failed" and lead["needs_review"]
    assert len(h.FakeSMTP.sent) == 1        # one email, not one per retry
    h.FakeCalendar.fail = False
    assert book(client).status_code == 200
    assert [x["booking_status"] for x in leads()] == ["booked"]


def test_calendar_not_connected_still_keeps_the_visitor(client):
    h.core.clients_collection.update_one({"slug": CO}, {"$unset": {"calendar_tokens": 1}})
    assert book(client).status_code == 404
    assert leads()[0]["booking_status"] == "failed"


def test_unknown_company_saves_nothing(client):
    assert book(client, company="nobody").status_code == 404
    assert not leads()


def test_booking_rate_limit(client):
    codes = [book(client, email=f"a{i}@example.com").status_code for i in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429] * 2


def test_offered_slots_are_open_future_and_not_busy(client):
    h.FakeCalendar.busy = [(SLOT.isoformat(), (SLOT + timedelta(hours=1)).isoformat())]
    r = client.get("/api/admin/calendar/week", query_string={"company": CO, "currentTime": SLOT.isoformat()})
    day = r.get_json()["calendar"][SLOT.date().isoformat()]
    times = [parser.isoparse(s).strftime("%H:%M") for s in day]
    assert times[0] == "09:00" and times[-1] == "16:30"
    assert "10:00" not in times and "10:30" not in times and "11:00" in times


def _expire_google_sign_in(monkeypatch):
    from google.auth.exceptions import RefreshError

    def refuse(*a, **k):
        raise RefreshError("invalid_grant: Bad Request")
    monkeypatch.setattr(h.FakeCalendar, "query", lambda self, body: h._Call(refuse))
    monkeypatch.setattr(h.admin_calendar.Credentials, "refresh", refuse)


def test_expired_google_sign_in_is_not_shown_as_a_full_calendar(client, monkeypatch):
    """404 makes the widget take the visitor's details in chat."""
    _expire_google_sign_in(monkeypatch)
    r = client.get("/api/admin/calendar/week", query_string={"company": CO, "currentTime": SLOT.isoformat()})
    assert r.status_code == 404


def test_expired_google_sign_in_offers_reconnect_in_admin(client, monkeypatch):
    import os
    import jwt
    token = jwt.encode({"admin_client_slug": CO}, os.environ["FLASK_SECRET_KEY"], algorithm="HS256")

    def connected():
        r = client.get("/api/admin/calendar/", headers={"Authorization": f"Bearer {token}"})
        return r.get_json()["connected"]
    monkeypatch.setattr(h.admin_calendar.Credentials, "refresh", lambda *a: None)
    assert connected()
    _expire_google_sign_in(monkeypatch)
    assert not connected()
