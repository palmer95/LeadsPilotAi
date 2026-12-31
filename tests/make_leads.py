"""Writes leads.json, the fixed set of made-up leads. Run only to change the set.

Every person here is invented: example.com addresses and 555-01xx phone numbers.
"""
import json
from pathlib import Path

S, H, P = "sunrise-media", "harbor-app", "plain-co"
Q4 = ["real estate", "12 Test Lane, Goleta", "2100", "next Tuesday"]


def person(n, first, last):
    return {"name": f"{first} {last}", "phone": f"805-555-01{n:02d}", "email": f"{first.lower()}@example.com"}


L = []


def lead(id, area, company, turns, why, **expect):
    L.append({"id": id, "area": area, "company": company, "why": why, "turns": turns, "expect": expect})


def contact(p):
    return [p["name"], p["phone"], p["email"]]


a = person(1, "Avery", "Stone")
lead("Q01", "qualification", S, ["I want to book the Standard Package", *Q4, *contact(a)],
     "Plain booking, start to finish", lead=a, package="Standard Package", answers=Q4)
a = person(2, "Blake", "Rivers")
lead("Q02", "qualification", H, ["I want to purchase Starter", "Dental office", *contact(a)],
     "Plain sign-up, start to finish", lead=a, package="Starter", answers=["Dental office"])
a = person(3, "Casey", "Moon")
lead("Q03", "qualification", H, ["I want to purchase Starter", "Bakery", a["name"], a["phone"], "casey at example", a["email"]],
     "Mistyped email is caught and asked again", lead=a, package="Starter")
a = person(4, "Devon", "Park")
lead("Q04", "qualification", H, ["I want to purchase Starter", "Gym", a["name"], "555-01", a["phone"], a["email"]],
     "Phone number with missing digits is asked again", lead=a, package="Starter")
a = person(5, "Emery", "Vale")
lead("Q05", "qualification", H, ["I want to purchase Starter", "Salon", f"My name is {a['name']}",
     f"you can reach me at {a['phone']}", f"it's {a['email']} thanks"],
     "Contact details wrapped in a sentence are saved clean", lead=a, package="Starter")
a = person(6, "Finley", "Cruz")
lead("Q06", "qualification", H, ["I want to purchase Starter", "Cafe", f"{a['name']}, {a['phone']}, {a['email']}"],
     "Name, phone and email all given in one message", lead=a, package="Starter")
a = person(7, "Gray", "Holt")
lead("Q07", "qualification", H, ["I want to purchase Starter", "Do you integrate with Zapier?", "Plumbing", *contact(a)],
     "A question in the middle is answered, not saved as the answer", lead=a, package="Starter",
     answers=["Plumbing"], reply_has={"1": "[AI ANSWER]"})
a = person(8, "Harper", "Quill")
lead("Q08", "qualification", S, ["I want to book the Standard Package", "real estate",
     "14 Stopford Street, near the bus stop", "1800", "Friday", *contact(a)],
     "An address containing 'stop' does not cancel the booking", lead=a, package="Standard Package")
a = person(9, "Indigo", "Marsh")
lead("Q09", "qualification", H, ["I want to purchase Starter", "Law firm", a["name"], "I'd rather not share my phone", a["email"]],
     "Visitor declines the phone question and is still saved", lead={**a, "phone": ""}, package="Starter")
lead("Q10", "qualification", S, ["I want to book the Standard Package", "never mind"],
     "Visitor backs out", no_lead=True, reply_has={"1": "No problem"})
lead("Q11", "qualification", H, ["I want to purchase Starter", "Florist", "Jordan Example", "cancel"],
     "Visitor backs out near the end", no_lead=True, reply_has={"3": "No problem"})
a = person(12, "Kai", "Lund")
lead("Q12", "qualification", P, ["I want to book", *contact(a)],
     "Client with no packages or questions set up yet", lead=a)
a = person(13, "Lane", "Moss")
lead("Q13", "qualification", H, ["I want to purchase Starter", "Vet clinic", a["name"], "+44 20 7946 0958", a["email"]],
     "International phone number is accepted", lead={**a, "phone": "+44 20 7946 0958"}, package="Starter")
a = person(14, "José", "Núñez")
a["email"] = "jose.nunez+site@example.com"
lead("Q14", "qualification", H, ["I want to purchase Starter", "Panadería", *contact(a)],
     "Accents and a plus sign in the email survive", lead=a, package="Starter")
a = person(15, "Marlow", "Finch")
lead("Q15", "qualification", H, ["I want to purchase Starter", "Spa", a["name"], a["phone"], "nope", "still no", "no email"],
     "Refuses an email: saved with the phone and marked for review", lead={**a, "email": ""}, package="Starter", review=True)

a = person(20, "Noel", "Birch")
lead("R01", "routing", S, ["I want to book the MLS Package", *Q4, *contact(a)],
     "Asks for MLS, must not be saved as Standard", lead=a, package="MLS Package")
a = person(21, "Oakley", "Reed")
lead("R02", "routing", H, ["I want to purchase Pro", "Realtor", *contact(a)],
     "Asks for Pro by name", lead=a, package="Pro", answers=["Realtor"])
a = person(22, "Perry", "Shaw")
lead("R03", "routing", S, ["I'd like a quote", "the MLS one", *Q4, *contact(a)],
     "Picks from the list", lead=a, package="MLS Package")
a = person(23, "Quinn", "Tate")
lead("R04", "routing", H, ["How much does it cost?", "Pro sounds good", "Bookshop", *contact(a)],
     "Sees prices, then says which one", lead=a, package="Pro", reply_has={"0": "$199"})
a = person(24, "Reese", "Usher")
lead("R05", "routing", H, ["What are your prices?", "yes", "Starter", "Bike shop", *contact(a)],
     "Says yes to 'does one of these sound good?'", lead=a, package="Starter")
a = person(25, "Sage", "Voss")
lead("R06", "routing", S, ["What does it cost?", "I want to book", "Standard", *Q4, *contact(a)],
     "Books after seeing prices without naming a package", lead=a, package="Standard Package")
a = person(26, "Tatum", "Wells")
lead("R07", "routing", H, ["I want to subscribe", "not sure yet", "still deciding", "Bakery", *contact(a)],
     "Undecided: asked once more, then saved as not decided", lead=a, package="Not decided yet", answers=["Bakery"])
a = person(27, "Umber", "Yates")
lead("R08", "routing", H, ["I want to subscribe", "What is the difference between Starter and Pro?", "Pro", "Bakery", *contact(a)],
     "Asks for a comparison before choosing", lead=a, package="Pro", reply_has={"1": "[AI ANSWER]"})
for i, (co, text, why) in enumerate([
    (S, "Do you have a Facebook page?", "'Facebook' is not a request to book"),
    (H, "What is your office address?", "'address' is not the 'add' trigger"),
    (S, "Do you serve Costa Mesa?", "'Costa' is not a price question"),
    (S, "How much time does a visit take?", "'How much time' is not a price question"),
    (S, "Are you open on Sundays?", "Ordinary question goes to the AI"),
], start=9):
    lead(f"R{i:02d}", "routing", co, [text], why, no_lead=True, reply_has={"0": "[AI ANSWER]"})
lead("R14", "routing", H, ["What are your prices?", "ok thanks, bye"], "Politely leaves after prices",
     no_lead=True, reply_lacks={"1": "Which package"})

a = person(40, "Vesper", "Zane")
lead("M01", "reliability", S, ["I want to book the Standard Package", *Q4, *contact(a)],
     "Server restarts halfway through", lead=a, package="Standard Package", answers=Q4)
L[-1]["restart_before"] = [3]
a = person(41, "Wren", "Abbott")
lead("M02", "reliability", H, ["I want to purchase Pro", "Dentist", *contact(a)],
     "Every message lands on a different server process", lead=a, package="Pro")
L[-1]["restart_before"] = [1, 2, 3, 4]
a = person(42, "Xen", "Barlow")
lead("M03", "reliability", H, ["I want to purchase Starter", "Dentist", *contact(a)],
     "Email server is down: lead is still in the database", lead=a, package="Starter", emails=0)
L[-1]["mail_down"] = True
a = person(43, "Yael", "Corbin")
lead("M04", "reliability", H, ["I want to purchase Starter", "Dentist", *contact(a)],
     "Database is down: the team still gets the email", db_down_email=True, contact=a)
L[-1]["db_down"] = True

Path(__file__).with_name("leads.json").write_text(json.dumps(L, indent=2, ensure_ascii=False) + "\n")
print(len(L), "leads")
