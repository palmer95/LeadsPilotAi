"""Run every made-up lead through the real chat endpoint and print a scorecard.

    python tests/run_leads.py            all leads
    python tests/run_leads.py R01 Q07    just these, with the conversation shown
"""
import json
import logging
import re
import sys
from pathlib import Path

import harness as h

LEADS = json.loads(Path(__file__).with_name("leads.json").read_text())


def digits(s):
    return re.sub(r"\D", "", s or "")


class _DownCollection:
    def __getattr__(self, name):
        def fail(*a, **k):
            raise RuntimeError("database down")
        return fail


def run(case):
    """Returns (problems, transcript)."""
    h.reset_all()
    h.FakeSMTP.fail = case.get("mail_down", False)
    real = h.sales_agent.leads_collection
    if case.get("db_down"):
        h.sales_agent.leads_collection = _DownCollection()
    problems, transcript = [], []
    expect = case["expect"]
    client = h.flask_app.test_client()
    try:
        for i, text in enumerate(case["turns"]):
            if i in case.get("restart_before", []):
                h.restart()
            try:
                r = h.say(client, case["company"], text)
                reply = (r.get_json(silent=True) or {}).get("response", "")
                if r.status_code != 200:
                    problems.append(f"message {i + 1}: error {r.status_code}")
            except Exception as e:  # what a visitor sees as "Something went wrong!"
                reply = ""
                problems.append(f"message {i + 1}: crashed ({type(e).__name__}: {e})")
            transcript.append((text, reply))
    finally:
        h.sales_agent.leads_collection = real

    for i, want in expect.get("reply_has", {}).items():
        if want not in transcript[int(i)][1]:
            problems.append(f"reply {int(i) + 1} should contain {want!r}, got {transcript[int(i)][1][:70]!r}")
    for i, bad in expect.get("reply_lacks", {}).items():
        if bad in transcript[int(i)][1]:
            problems.append(f"reply {int(i) + 1} should not contain {bad!r}")

    saved = list(h.core.leads_collection.find({"company_slug": case["company"]}))
    if expect.get("no_lead"):
        if saved:
            problems.append("a lead was saved but should not have been")
    if "lead" in expect:
        if len(saved) != 1:
            problems.append(f"{len(saved)} leads saved, expected 1")
        else:
            got = saved[0]
            for key in ("name", "email"):
                if (got.get(key) or "") != expect["lead"][key]:
                    problems.append(f"{key} saved as {got.get(key)!r}, expected {expect['lead'][key]!r}")
            if digits(got.get("phone")) != digits(expect["lead"]["phone"]):
                problems.append(f"phone saved as {got.get('phone')!r}, expected {expect['lead']['phone']!r}")
            if "package" in expect and got.get("interested_package") != expect["package"]:
                problems.append(f"package saved as {got.get('interested_package')!r}, expected {expect['package']!r}")
            if "answers" in expect:
                answers = [q["answer"] for q in got.get("qualifying_answers", [])]
                if answers != expect["answers"]:
                    problems.append(f"answers saved as {answers}")
            if "review" in expect and bool(got.get("needs_review")) != expect["review"]:
                problems.append("lead with a missing contact detail is not marked for review")
        if len(h.FakeSMTP.sent) != expect.get("emails", 1):
            problems.append(f"{len(h.FakeSMTP.sent)} team emails sent, expected {expect.get('emails', 1)}")
        elif h.FakeSMTP.sent and h.FakeSMTP.sent[0]["To"] != h.CONFIGS[case["company"]]["team_email"]:
            problems.append("team email went to the wrong address")
    if expect.get("db_down_email"):
        body = h.FakeSMTP.sent[0].get_content() if h.FakeSMTP.sent else ""
        if expect["contact"]["email"] not in body:
            problems.append("lead lost: not in the database and no email sent")
    return problems, transcript


def main():
    logging.disable(logging.CRITICAL)
    pick = set(sys.argv[1:])
    totals = {}
    for case in LEADS:
        if pick and case["id"] not in pick:
            continue
        problems, transcript = run(case)
        ok, n = totals.get(case["area"], (0, 0))
        totals[case["area"]] = (ok + (not problems), n + 1)
        print(f"{'PASS' if not problems else 'FAIL'}  {case['id']}  {case['why']}")
        for p in problems:
            print(f"        {p}")
        if pick:
            for user, bot in transcript:
                print(f"        > {user}\n        < {bot}")
    print()
    for area, (ok, n) in totals.items():
        print(f"{area:15} {ok}/{n}")
    passed, total = sum(o for o, _ in totals.values()), sum(n for _, n in totals.values())
    print(f"{'total':15} {passed}/{total}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
