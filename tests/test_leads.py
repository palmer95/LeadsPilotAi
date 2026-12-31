"""The fixed lead set, plus wording checks that were not used while writing the fixes."""
import pytest
import harness as h
import sales_agent as sa
from run_leads import LEADS, run


@pytest.mark.parametrize("case", LEADS, ids=lambda c: c["id"])
def test_lead(case):
    problems, transcript = run(case)
    assert not problems, (problems, transcript)


@pytest.mark.parametrize("text", [
    "cancel", "Never mind", "nevermind.", "no thanks", "stop", "please cancel this", "actually, cancel",
    "I want to cancel", "forget it", "No, thank you!"])
def test_backing_out(text):
    assert sa.is_exit_intent(text)


@pytest.mark.parametrize("text", [
    "next to the bus stop", "Stopford", "nonstop events venue", "we can't cancel the open house on Friday",
    "One Stop Shop LLC", "Cancellation insurance broker", "no thanks to the last guy, we need new photos"])
def test_not_backing_out(text):
    assert not sa.is_exit_intent(text)


@pytest.mark.parametrize("text", [
    "What's included?", "how long does it take", "Do you travel?", "Before I answer, how much is it?",
    "ok but what areas do you cover?", "can you do weekends"])
def test_questions(text):
    assert sa.is_question(text)


@pytest.mark.parametrize("text", [
    "How about Tuesday?", "when the house is staged", "whatever works", "the lot where the barn is",
    "Next Tuesday?", "a dentist who does implants", "Somewhere near downtown"])
def test_answers_that_look_like_questions(text):
    assert not sa.is_question(text)


@pytest.mark.parametrize("text,email", [
    ("a.b@example.com", "a.b@example.com"), ("send to a@example.co.uk.", "a@example.co.uk"),
    ("<a@example.com>", "a@example.com"), ("a@example", None), ("a at example.com", None)])
def test_emails(text, email):
    assert sa.find_email(text) == email


@pytest.mark.parametrize("text,ok", [
    ("(805) 555-0101", True), ("8055550101", True), ("+1 805.555.0101", True), ("+353 1 555 0101", True),
    ("555-0101", False), ("12345", False), ("call me", False)])
def test_phones(text, ok):
    assert bool(sa.find_phone(text)) == ok


@pytest.mark.parametrize("text", ["2100 sq ft", "93101-1234", "12345 Test Rd 93101", "$1,250,000"])
def test_answers_are_not_mistaken_for_phones(text):
    assert sa.find_phone(text, strict=True) is None


@pytest.mark.parametrize("text,name", [
    ("I'm Avery Stone", "Avery Stone"), ("Avery Stone, avery@example.com", "Avery Stone"),
    ("this is O'Neil-Smith", "O'Neil-Smith"), ("李雷", "李雷"), ("12345", None), ("Iman Noor", "Iman Noor")])
def test_names(text, name):
    assert sa.find_name(text) == name


def test_three_tier_packages():
    cfg = {"packages": [{"name": n, "price": "1"} for n in ("Pro", "Pro Plus", "Basic Plan")]}
    s = sa.get_initial_state()
    assert sa.extract_package("give me pro plus", cfg, s) == "Pro Plus"
    assert sa.extract_package("pro please", cfg, s) == "Pro"
    assert sa.extract_package("basic", cfg, s) == "Basic Plan"
    assert sa.extract_package("which plan is best", cfg, s) is None
    assert sa.extract_package("basic or pro plus", cfg, s) is None


def test_package_from_earlier_question(client):
    h.say(client, "harbor-app", "Does Pro include analytics?")
    r = h.say(client, "harbor-app", "great, I want to purchase it").get_json()
    assert "Pro" in r["response"] and r["collecting_lead"]


def test_both_database_and_email_down_keeps_the_answers(client, monkeypatch):
    turns = ["I want to purchase Pro", "Dentist", "Avery Stone", "805-555-0101", "avery@example.com"]
    good = sa.leads_collection
    from run_leads import _DownCollection
    monkeypatch.setattr(sa, "leads_collection", _DownCollection())
    h.FakeSMTP.fail = True
    for t in turns:
        r = h.say(client, "harbor-app", t).get_json()
    assert "trouble" in r["response"] and "team@harbor.example.com" in r["response"]
    monkeypatch.setattr(sa, "leads_collection", good)
    h.FakeSMTP.fail = False
    r = h.say(client, "harbor-app", "try again").get_json()
    assert r["response"].startswith("Thanks!")
    assert h.core.leads_collection.find_one()["email"] == "avery@example.com"


def test_asking_the_price_again_never_uses_the_ai(client):
    """The AI's stored website text can hold old prices, so repeats use the client's settings."""
    for text in ["What are your prices?", "Do you have a Facebook page?", "What are your prices?", "how much is it?"]:
        reply = h.say(client, "harbor-app", text).get_json()["response"]
        if "Facebook" in text:
            assert "[AI ANSWER]" in reply
        else:
            assert "$199" in reply and "$399" in reply and "[AI ANSWER]" not in reply
