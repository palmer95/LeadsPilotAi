# sales_agent.py
#
# The lead flow: spot buying intent, pick the package, ask the client's qualifying
# questions, collect contact details, then save the lead and email the team.
#
# Handlers are stateless. Each takes the visitor's state and returns
# (response_dict, new_state). State is stored by session_store.py, so it must stay
# plain JSON-style data (dicts, lists, strings, numbers).

import copy
import logging
import os
import re
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from core import leads_collection

logger = logging.getLogger(__name__)

# Returned as the response when the message is a question for the AI, not the flow.
INFORMATIONAL = "__INFORMATIONAL_QUERY__"
UNDECIDED_PACKAGE = "Not decided yet"
SMTP_TIMEOUT_SECONDS = 15

CONTACT_QUESTIONS = {
    "name": "Perfect. And what is your full name?",
    "phone": "Got it. And what's the best phone number to reach you at?",
    "email": "Thank you. Finally, what's the best email address to reach you at?",
}
CONTACT_RETRY = {
    "name": "Sorry, I didn't catch your name. What should the team call you?",
    "phone": "That number looks incomplete. Could you send it again with the area code? "
             "If you'd rather not share one, just say \"skip\".",
    "email": "That email address doesn't look quite right. Could you type it again, like name@example.com?",
}


# ───────────────────────────────────────────────────────────────
# 1) State
# ───────────────────────────────────────────────────────────────
def get_initial_state():
    """Returns a clean state dictionary for a new session."""
    return {
        "state": "idle",            # idle, engaged, booking
        "asking": None,             # package, qualifier, name, phone, email, save
        "retries": 0,               # times the current question has been repeated
        "answers": [],              # [{"question", "answer"}] for the qualifying questions
        "contact": {},              # name / phone / email ("" means declined)
        "contact_issues": [],       # contact fields the team should double-check
        "interested_package": None,
        "last_mentioned_package": None,
    }


def reset_sales_state():
    """Convenience function to get a fresh state."""
    return get_initial_state()


# ───────────────────────────────────────────────────────────────
# 2) Intent detection
# ───────────────────────────────────────────────────────────────
QUESTION_START_RE = re.compile(
    r"^(?:hi|hey|hello|ok|okay|and|but|so|wait|also|actually|sorry|quick question|before (?:that|i answer))?[\s,:.-]*"
    r"(?:what|what's|whats|which|how|why|where|who|do you|does|did you|can you|could you|"
    r"are you|are there|is there|is it|is this|will you|would you|tell me)\b",
    re.IGNORECASE,
)
QUESTION_INSIDE_RE = re.compile(
    r"\b(?:how (?:much|many|long|does|do)|what (?:is|are|does)|what's|do you|does|can you|are you|is there|"
    r"are there|who|why)\b[^?]*\?",
    re.IGNORECASE,
)
# "How about Tuesday?" is an answer phrased as a question.
SUGGESTION_RE = re.compile(r"^\W*(?:how|what) about\b", re.IGNORECASE)


def is_question(text: str) -> bool:
    """True when the visitor is asking something rather than answering."""
    text = text.strip()
    if SUGGESTION_RE.match(text):
        return False
    return bool(QUESTION_START_RE.match(text) or QUESTION_INSIDE_RE.search(text))


EXIT_RE = re.compile(
    r"^(?:no|ok|okay|actually|please|sorry|hey|um+)?[\s,.]*(?:i (?:want|would like|need) to |i'd like to |let's |can (?:we|you) )?"
    r"(?:cancel|never ?mind|no,? thanks|no,? thank you|stop|quit|forget (?:it|about it))"
    r"(?:\s+(?:it|this|that|please|the (?:booking|chat|order)|my (?:booking|order)|thanks|asking.*))*[\s.!]*$",
    re.IGNORECASE,
)


def is_exit_intent(text: str) -> bool:
    """The whole message must mean 'stop'. 'Near the bus stop' or 'Stopford Street' must not."""
    return bool(EXIT_RE.match(text.strip()))


AFFIRMATIVE_RE = re.compile(
    r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|sounds (?:good|great)|let'?s (?:do it|go|start)|absolutely|definitely|"
    r"i'?m (?:ready|interested)|please do|yes please)\b",
    re.IGNORECASE,
)
SIGN_OFF_RE = re.compile(r"\b(?:thanks|thank you|bye|later|not now|no)\b", re.IGNORECASE)


def is_affirmative(text: str) -> bool:
    return bool(AFFIRMATIVE_RE.match(text)) and not SIGN_OFF_RE.search(text) and not is_question(text)


def _has_phrase(phrase: str, text: str) -> bool:
    """Whole-word match, so 'add' is not found in 'address' or 'book' in 'Facebook'."""
    return bool(re.search(rf"(?<!\w){re.escape(phrase.lower())}(?:s|ing)?(?!\w)", text.lower()))


# Words that appear in package names but don't tell packages apart.
GENERIC_PACKAGE_WORDS = {"package", "packages", "plan", "plans", "tier", "service", "services",
                         "bundle", "option", "the", "and", "with", "for", "our"}


def find_packages(text: str, config: dict) -> list[str]:
    """Names of every package the text clearly refers to."""
    names = [p["name"] for p in config.get("packages", [])]
    # Longest names first, removing each match, so "Pro Plus" isn't also read as "Pro".
    found, rest = [], text.lower()
    for name in sorted(names, key=len, reverse=True):
        if _has_phrase(name, rest):
            found.append(name)
            rest = re.sub(rf"(?<!\w){re.escape(name.lower())}", " ", rest)

    words = {n: set(re.findall(r"\w+", n.lower())) - GENERIC_PACKAGE_WORDS for n in names}
    for name in names:
        shared = set().union(*(w for n, w in words.items() if n != name)) if len(names) > 1 else set()
        distinctive = {w for w in words[name] - shared if len(w) > 1}
        if name not in found and any(_has_phrase(w, rest) for w in distinctive):
            found.append(name)
    return found


def extract_package(text: str, config: dict, state: dict) -> str | None:
    """The one package the text refers to, or None when there is none or it is ambiguous."""
    found = find_packages(text, config)
    if len(found) == 1:
        return found[0]
    if not found and state.get("last_mentioned_package") and re.search(r"\b(?:that|it|this)\b", text.lower()):
        return state["last_mentioned_package"]
    return None


PRICING_RE = re.compile(
    r"\b(?:costs?|prices?|priced|pricing)\b|"
    r"\bhow much\b(?!\s+(?:time|space|notice|experience|longer|advance|room|training|work|setup|of\b))",
    re.IGNORECASE,
)


def is_pricing_inquiry(text: str) -> bool:
    return bool(PRICING_RE.search(text))


def is_sales_trigger(text: str, config: dict) -> bool:
    triggers = config.get("sales_triggers", []) + ["book", "purchase", "schedule", "get started"]
    return any(_has_phrase(t, text) for t in triggers)


# ───────────────────────────────────────────────────────────────
# 3) Contact details
# ───────────────────────────────────────────────────────────────
EMAIL_RE = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\(?\d[\d\s().-]{7,}\d")
# Stricter form used outside the phone question, so "2500 93101-1234" is not a phone.
US_PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
DECLINE_RE = re.compile(
    r"\b(?:skip|rather not|prefer not|don'?t (?:have|want)|do not (?:have|want)|no (?:phone|email|number)|none|n/?a|nope|no|pass)\b",
    re.IGNORECASE,
)
NAME_LEAD_IN_RE = re.compile(
    r"^\W*(?:(?:hi|hello|hey|sure|ok|okay|yes)[\s,]+)*"
    r"(?:my (?:full )?name is|my name'?s|name is|name:|i am|i'm|this is|it'?s|call me)\s+",
    re.IGNORECASE,
)


def find_email(text: str) -> str | None:
    m = EMAIL_RE.search(text)
    return m.group(0).strip(".'") if m else None


def find_phone(text: str, strict: bool = False) -> str | None:
    m = (US_PHONE_RE if strict else PHONE_RE).search(text)
    if not m:
        return None
    count = len(re.sub(r"\D", "", m.group(0)))
    # Fewer than 10 digits is only plausible with an explicit country code.
    if not (10 <= count <= 15 or (m.group(0).startswith("+") and count >= 8)):
        return None
    return m.group(0).strip()


def find_name(text: str) -> str | None:
    """What is left of the message once contact details and lead-ins are removed."""
    text = EMAIL_RE.sub(" ", text)
    text = PHONE_RE.sub(" ", text)
    text = NAME_LEAD_IN_RE.sub("", text)
    text = re.split(r"[,;\n]|\band (?:my|you can)\b", text.strip(" ,;.-\n"))[0].strip(" ,;.-")
    if not text or len(text) > 80 or not re.search(r"[^\W\d_]", text):
        return None
    return text


def _collect_contact(user_input: str, state: dict) -> str | None:
    """Store any contact details found in the message.

    Returns None when the current question has been answered (or declined), otherwise
    the text to ask again with.
    """
    asking, contact = state["asking"], state["contact"]
    email = find_email(user_input)
    phone = find_phone(user_input, strict=asking != "phone")
    if email:
        contact.setdefault("email", email)
    if phone:
        contact.setdefault("phone", phone)
    if asking == "name":
        name = find_name(user_input)
        if name:
            contact["name"] = name

    if asking in contact:
        return None

    declined = asking != "name" and bool(DECLINE_RE.search(user_input))
    # An email is how the team replies, so ask once more before accepting a refusal.
    if declined and asking == "phone":
        contact["phone"] = ""
        return None

    # Two repeats at most. Losing the lead is worse than an imperfect detail, so keep
    # whatever was typed and flag it for the team.
    if state["retries"] >= 2:
        contact[asking] = "" if declined else user_input.strip()[:200]
        state["contact_issues"].append(asking)
        return None
    state["retries"] += 1
    return CONTACT_RETRY[asking]


# ───────────────────────────────────────────────────────────────
# 4) Email
# ───────────────────────────────────────────────────────────────
def send_lead_email(company_name, interested_package, initial_message, full_qa, to_email) -> bool:
    """Email the client's team about a lead. Returns True only if it was sent."""
    SMTP_SERVER = os.getenv("SMTP_SERVER")
    SMTP_PORT = int(os.getenv("SMTP_PORT", 465))
    SMTP_USER = os.getenv("SMTP_USER")
    SMTP_PASS = os.getenv("SMTP_PASS")
    FROM_EMAIL = os.getenv("FROM_EMAIL", SMTP_USER)

    if not (SMTP_SERVER and SMTP_USER and SMTP_PASS and to_email):
        logger.warning("Mail config incomplete, skipping email")
        return False

    msg = EmailMessage()
    msg["Subject"] = f"New lead for {company_name}"
    msg["From"] = FROM_EMAIL
    msg["To"] = to_email

    body = f"""
New lead for {company_name}
Time (UTC): {datetime.now(timezone.utc).replace(tzinfo=None).isoformat()}

Interested package: {interested_package or 'N/A'}
Initial message: {initial_message or 'N/A'}

All answers:
{full_qa}
"""
    msg.set_content(body.strip())

    try:
        with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS) as smtp:
            smtp.login(SMTP_USER, SMTP_PASS)
            smtp.send_message(msg)
        logger.info("Lead email sent to %s", to_email)
        return True
    except Exception as e:
        logger.error("Failed to send lead email: %s", e)
        return False


# ───────────────────────────────────────────────────────────────
# 5) Handlers: each returns (response_dictionary, new_state_dictionary)
# ───────────────────────────────────────────────────────────────
def _price_lines(config: dict) -> str:
    lines = []
    for p in config.get("packages", []):
        price = str(p.get("price", "")).strip()
        if re.fullmatch(r"[\d,.]+", price):
            price = f"${price}"
        lines.append(f"{p['name']}: {price}")
    return "\n".join(lines)


def handle_pricing_inquiry(config: dict, state: dict) -> tuple[dict, dict]:
    """Show pricing and move to 'engaged'. With no packages set up, let the AI answer."""
    if not config.get("packages"):
        return {"response": INFORMATIONAL}, state

    new_state = copy.deepcopy(state)
    new_state["state"] = "engaged"
    text = "Here’s our starting pricing:\n" + _price_lines(config)
    text += "\n\nDoes one of these sound good? If so, I can help you book a time."
    return {"response": text}, new_state


def _package_question(config: dict) -> str:
    options = "\n".join(p["name"] for p in config["packages"])
    return "Which package would you like to get started with? We offer:\n" + options


def _current_question(config: dict, state: dict) -> str:
    asking = state["asking"]
    if asking == "package":
        return _package_question(config)
    if asking == "qualifier":
        return config["qualifying_questions"][len(state["answers"])]
    return CONTACT_QUESTIONS[asking]


def _next_step(config: dict, state: dict) -> str | None:
    """Point state at the next thing to ask. Returns the question, or None when done."""
    state["retries"] = 0
    if config.get("packages") and not state["interested_package"]:
        state["asking"] = "package"
    elif len(state["answers"]) < len(config.get("qualifying_questions") or []):
        state["asking"] = "qualifier"
    else:
        missing = [f for f in ("name", "phone", "email") if f not in state["contact"]]
        if not missing:
            state["asking"] = "save"
            return None
        state["asking"] = missing[0]
    return _current_question(config, state)


def start_sales_flow(config: dict, state: dict, user_input: str | None = None) -> tuple[dict, dict]:
    """Begin the lead flow, asking for a package first if we don't know it."""
    new_state = copy.deepcopy(state)
    new_state["state"] = "booking"
    text = user_input or ""
    named = find_packages(text, config)
    pkg = extract_package(text, config, new_state)
    if not pkg and not named:
        pkg = new_state.get("last_mentioned_package")
    new_state["interested_package"] = pkg

    question = _next_step(config, new_state)
    if pkg:
        text = f"Great! To get started with the **{pkg}** package, I just have a few quick questions. First, {question}"
    elif new_state["asking"] == "package":
        text = question
    else:
        text = f"Great! I just have a few quick questions. First, {question[0].lower() + question[1:]}" \
            if new_state["asking"] == "qualifier" else "Great! What is your full name?"
    return {"response": text}, new_state


def continue_sales_flow(user_input: str, config: dict, state: dict, qa_response: str = None) -> tuple[dict, dict]:
    """Handle a message from a visitor who has seen pricing or is part-way through the flow.

    May return INFORMATIONAL, in which case the caller gets an answer from the AI and
    calls again with qa_response set.
    """
    new_state = copy.deepcopy(state)

    # The visitor's question has been answered: pick up where we left off.
    if qa_response is not None:
        if new_state["state"] == "booking":
            follow_up = "Back to getting you set up: " + _current_question(config, new_state)
        else:
            follow_up = "If you’re ready to book, just let me know which package you're interested in!"
        return {"response": qa_response + "\n\n" + follow_up}, new_state

    if is_exit_intent(user_input):
        return {"response": "No problem—happy to help with anything else."}, reset_sales_state()

    if new_state["state"] == "engaged":
        return _continue_engaged(user_input, config, new_state)
    if new_state["state"] == "booking":
        return _continue_booking(user_input, config, new_state)
    return {"response": "How can I help you today?"}, reset_sales_state()


def _continue_engaged(user_input: str, config: dict, state: dict) -> tuple[dict, dict]:
    pkg = extract_package(user_input, config, state)
    if pkg:
        state["last_mentioned_package"] = pkg
    if is_sales_trigger(user_input, config) or is_affirmative(user_input):
        return start_sales_flow(config, state, user_input)
    # "Pro sounds good" answers "does one of these sound good?"; "is Pro monthly?" does not.
    if find_packages(user_input, config) and pkg and not is_question(user_input) and "?" not in user_input:
        return start_sales_flow(config, state, user_input)
    # Asked again, prices still come from the client's settings, never from the AI,
    # whose stored website text can be out of date.
    if is_pricing_inquiry(user_input):
        return handle_pricing_inquiry(config, state)
    return {"response": INFORMATIONAL}, state


def _continue_booking(user_input: str, config: dict, state: dict) -> tuple[dict, dict]:
    asking = state["asking"]

    if asking != "save":
        # A question deserves an answer, and must not be stored as one. Contact details
        # win: "can you email me at a@b.com" answers the email question.
        gives_contact = find_email(user_input) or find_phone(user_input, strict=True)
        if is_question(user_input) and not gives_contact:
            if is_pricing_inquiry(user_input) and config.get("packages"):
                return {"response": "Here’s our starting pricing:\n" + _price_lines(config)
                        + "\n\nBack to getting you set up: " + _current_question(config, state)}, state
            return {"response": INFORMATIONAL}, state

        if asking == "package":
            pkg = extract_package(user_input, config, state)
            if not pkg and state["retries"] < 1:
                state["retries"] += 1
                return {"response": "No problem. Which of these is closest to what you need? "
                        "If you're not sure, just say so and the team will help you choose:\n"
                        + "\n".join(p["name"] for p in config["packages"])}, state
            state["interested_package"] = pkg or UNDECIDED_PACKAGE
        elif asking == "qualifier":
            state["answers"].append({"question": _current_question(config, state), "answer": user_input})
        else:
            retry = _collect_contact(user_input, state)
            if retry:
                return {"response": retry}, state

        question = _next_step(config, state)
        if question:
            return {"response": question}, state

    return _finalize(config, state)


def _finalize(config: dict, state: dict) -> tuple[dict, dict]:
    """Save the lead and email the team. Only report success if at least one worked."""
    contact, qualifiers = state["contact"], state["answers"]
    issues = list(state["contact_issues"])
    lead = {
        "company_slug": config.get("slug", "unknown"),
        "name": contact.get("name", ""),
        "phone": contact.get("phone", ""),
        "email": contact.get("email", ""),
        "interested_package": state["interested_package"],
        "qualifying_answers": qualifiers,
        "needs_review": bool(issues),
        "source": "chat",
        "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }

    saved = False
    try:
        leads_collection.insert_one(lead)
        saved = True
    except Exception as e:
        logger.error("LEAD NOT SAVED to the database for %s: %s", lead["company_slug"], e)

    details = qualifiers + [{"question": k.capitalize(), "answer": contact.get(k) or "(not given)"}
                            for k in ("name", "phone", "email")]
    full_qa = "\n\n".join(f"{q['question']}\n→ {q['answer']}" for q in details)
    if issues:
        full_qa += "\n\nPlease double-check: " + ", ".join(issues)
    if not saved:
        full_qa += "\n\nThis lead could not be saved to your dashboard. This email is the only copy."

    emailed = send_lead_email(
        company_name=config["business_name"],
        interested_package=state.get("interested_package"),
        initial_message=qualifiers[0]["answer"] if qualifiers else "N/A",
        full_qa=full_qa,
        to_email=config.get("team_email", ""),
    )

    if saved and not emailed:
        logger.error("Lead for %s is in the database but the team was NOT emailed", lead["company_slug"])
    if not saved and not emailed:
        # Keep everything the visitor typed; their next message tries again.
        state["asking"] = "save"
        team = config.get("team_email")
        reach = f", or email the team at {team}" if team else ""
        return {"response": "I'm having trouble passing your details along right now. "
                f"Please send me any message in a minute to try again{reach}."}, state

    return {"response": "Thanks! Our team will reach out shortly to finalize everything."}, reset_sales_state()
