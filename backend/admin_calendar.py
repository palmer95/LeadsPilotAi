from functools import wraps
from zoneinfo import ZoneInfo
from flask import Blueprint, make_response, redirect, request, jsonify, current_app as app
import os
from google_auth_oauthlib.flow import Flow
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from datetime import datetime, timedelta, timezone
from dateutil import parser
from pytz import timezone as pytz_timezone
from config_utils import get_config
from bson import ObjectId
import logging
import base64
import json
import jwt
import googleapiclient.discovery
import pytz


local_tz = pytz_timezone("America/Los_Angeles")  # For Pacific Time, later pull this from client config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("app.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

from core import admin_users_collection, clients_collection, leads_collection
from rate_limit import limiter, BOOKING_RATE_LIMIT
from sales_agent import find_email, send_lead_email

bp = Blueprint('calendar', __name__, url_prefix='/api/admin/calendar')

SCOPES = ["https://www.googleapis.com/auth/calendar",
          "https://www.googleapis.com/auth/userinfo.email",
          "openid",
]



@bp.route("/oauth-start", methods=['GET', 'OPTIONS'])
def oauth_start():
    if request.method == 'OPTIONS':
        response = make_response()
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Authorization'
        return response

    logger.info(f"Request headers: {dict(request.headers)}")
    token = request.args.get('token')
    if not token:
        logger.error("Missing token in query parameter")
        return create_response({"error": "Missing token"}, 401)

    try:
        payload = jwt.decode(token, os.getenv('FLASK_SECRET_KEY'), algorithms=['HS256'])
        admin_user_id = payload.get('admin_user_id')
        if not admin_user_id:
            logger.error("No admin_user_id in token payload")
            return create_response({"error": "Invalid token"}, 401)
        logger.info(f"Token payload: {payload}")
    except jwt.ExpiredSignatureError:
        logger.error("Token expired")
        return create_response({"error": "Token expired"}, 401)
    except jwt.InvalidTokenError as e:
        logger.error(f"Invalid token: {str(e)}")
        return create_response({"error": "Invalid token"}, 401)

    logger.info("Starting OAuth process...")
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": os.environ["GOOGLE_CLIENT_ID"],
                "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                "redirect_uris": [os.environ["GOOGLE_REDIRECT_URI"]],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=SCOPES,
        redirect_uri=os.environ["GOOGLE_REDIRECT_URI"]
    )

    state_data = {
        "admin_user_id": admin_user_id,
        "random_state": os.urandom(16).hex()
    }
    state = base64.urlsafe_b64encode(json.dumps(state_data).encode()).decode()
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state
    )
    logger.info(f"Current state: {state}")
    logger.info(f"Redirecting to Google OAuth URL: {auth_url}")
    return redirect(auth_url)


@bp.route("/oauth-callback")
def oauth_callback():
    logger.info('In the OAuth callback')
    logger.info(f"Request protocol: {request.scheme}")
    logger.info(f"Request URL: {request.url}")  # Log the full callback URL to inspect query params
    
    state = request.args.get('state')
    code = request.args.get('code')
    
    
    logger.info(f"state in callback: {state}")
    logger.info(f"code in callback: {code}")


    if not state or not code:
        logger.error("Missing state or code in OAuth callback.")
        return "Missing state or code", 400

    try:
        state_data = json.loads(base64.urlsafe_b64decode(state).decode())
        admin_user_id = state_data.get("admin_user_id")
        if not admin_user_id:
            logger.error("No admin_user_id in state")
            return jsonify({"error": "invalid state"}), 400
    except Exception as e:
        logger.error(f"Error decoding state: {e}")
        return "Invalid state", 400

    # The rest of the OAuth logic remains the same
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": os.environ["GOOGLE_CLIENT_ID"],
                "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                "redirect_uris": [os.environ["GOOGLE_REDIRECT_URI"]],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=SCOPES,
        redirect_uri=os.environ["GOOGLE_REDIRECT_URI"]
    )

    # Fetch the token using the response from Google
    try:
        logger.info("Fetching token with the authorization response")
        flow.fetch_token(authorization_response=request.url)
        creds = flow.credentials
        logger.info(f"Successfully retrieved Google Calendar credentials: {creds.token[:10]}...")  # Log token start
    except Exception as e:
        logger.error(f"Error in fetching Google token: {e}")
        if "Scope has changed" in str(e):
            return redirect("https://www.leadspilotai.com/admin?error=calendar_scope_denied")
        return redirect("https://www.leadspilotai.com/admin?error=calendar_auth_failed")

    # Debug: Log credentials to verify successful authentication
    logger.info(f"Google credentials: {creds}")

    # Fetch the user document from MongoDB using the admin_id
    user = admin_users_collection.find_one({"_id": ObjectId(admin_user_id)})
    if not user:
        logger.error(f"User not found for admin ID: {admin_user_id}")
        return "User not found", 404

    # Fetch the client document associated with the user
    client = clients_collection.find_one({"_id": user['client_id']})
    if not client:
        logger.error(f"Client not found for user: {user['email']}")
        return "Client not found", 404

    # Prepare the calendar tokens to be saved
    calendar_tokens = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": creds.scopes
    }

    # Update the client document in MongoDB with the calendar tokens
    # result = clients_collection.update_one(
    #     {"_id": client['_id']},
    #     {"$set": {"calendar_tokens": calendar_tokens, "calendar_id": creds.id_token}}
    # )

    service = build("calendar", "v3", credentials=creds)
    calendar_list = service.calendarList().list().execute()
    primary_calendar = next((c for c in calendar_list["items"] if c.get("primary")), None)
    calendar_id = primary_calendar["id"] if primary_calendar else None


    logger.info(f"creds.id_token: {getattr(creds, 'id_token', None)}")
    result = clients_collection.update_one(
        {"_id": client['_id']},
        {"$set": {"calendar_tokens": calendar_tokens, "calendar_id": calendar_id}}
    )

    if result.matched_count == 0:
        logger.error(f"Failed to update client with calendar tokens. Client ID: {client['_id']}")
        return "Failed to save calendar tokens", 500

    # Debug: Log success and return redirect
    logger.info(f"Successfully updated calendar tokens for client: {client['_id']}")
    return redirect("https://www.leadspilotai.com/admin")


def create_response(data, status=200):
    response = make_response(jsonify(data), status)
    response.headers['Access-Control-Allow-Origin'] = 'https://www.leadspilotai.com'
    response.headers['Access-Control-Allow-Headers'] = 'Authorization, Content-Type'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'    
    return response

def get_business_hours(config):
    default_hours = {
        "monday": ["09:00", "17:00"],
        "tuesday": ["09:00", "17:00"],
        "wednesday": ["09:00", "17:00"],
        "thursday": ["09:00", "17:00"],
        "friday": ["09:00", "17:00"]
    }
    return config.get("business_hours", default_hours)

@bp.route("/slots", methods=["GET"])
def get_slots():
    company = request.args.get("company")
    if not company:
        return jsonify({"error": "Missing 'company' param"}), 400

    try:
        config = get_config(company)
    except Exception as e:
        logger.error(f"Failed to load config for {company}: {e}")
        return jsonify({"error": "Failed to load business config"}), 500

    # Use config-defined hours or fallback
    business_hours = get_business_hours(config)
    tz_local = pytz_timezone("America/Los_Angeles")
    now = datetime.now(tz_local)
    today = now.date()

    days_ahead = 7
    available_slots = []

    for i in range(days_ahead):
        day = today + timedelta(days=i)
        weekday_name = day.strftime("%A").lower()

        if weekday_name not in business_hours:
            continue  # skip weekends or undefined days

        open_str, close_str = business_hours[weekday_name]
        open_time = datetime.strptime(open_str, "%H:%M").time()
        close_time = datetime.strptime(close_str, "%H:%M").time()

        current = tz_local.localize(datetime.combine(day, open_time))
        end = tz_local.localize(datetime.combine(day, close_time))

        while current < end:
            if current > now:
                available_slots.append(current.isoformat())
            current += timedelta(minutes=30)

    return jsonify({"slots": available_slots})

@bp.route("/week", methods=["GET", "OPTIONS"])
def get_week_calendar():
    if request.method == "OPTIONS":
        response = make_response()
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        return response

    company = request.args.get("company")
    # This is the user's desired VIEWING date, which changes with prev/next clicks
    requested_start_str = request.args.get("currentTime")

    if not company or not requested_start_str:
        return jsonify({"error": "Missing required parameters"}), 400

    try:
        config = get_config(company)
        client = clients_collection.find_one({"slug": company})
        if not client or not client.get("calendar_tokens"):
            return jsonify({"error": "Calendar not connected"}), 404
        
        # Full credentials setup and refresh logic
        creds = Credentials(
            token=client["calendar_tokens"]["token"],
            refresh_token=client["calendar_tokens"]["refresh_token"],
            token_uri=client["calendar_tokens"]["token_uri"],
            client_id=client["calendar_tokens"]["client_id"],
            client_secret=client["calendar_tokens"]["client_secret"],
            scopes=client["calendar_tokens"]["scopes"]
        )
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            clients_collection.update_one({"_id": client["_id"]}, {"$set": {"calendar_tokens": {
                "token": creds.token,
                "refresh_token": creds.refresh_token,
                "token_uri": creds.token_uri,
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
                "scopes": creds.scopes
            }}})

    except Exception as e:
        logger.error(f"Error during setup for {company}: {e}")
        return jsonify({"error": "Failed to load business config or calendar credentials"}), 500

    service = build("calendar", "v3", credentials=creds)
    
    # --- FINAL, SIMPLIFIED, AND AUTHORITATIVE TIME LOGIC ---
    
    tz_local = pytz.timezone(config.get("timezone", "America/Los_Angeles"))
    
    # The server's understanding of "now". This is our non-negotiable source of truth.
    server_now = datetime.now(tz_local)
    
    # The date the user wants to start viewing from.
    requested_week_start = datetime.fromisoformat(requested_start_str.replace("Z", "+00:00")).astimezone(tz_local)
    
    business_hours = get_business_hours(config)
    all_available_slots = {}

    for i in range(7):
        # The day in the week we are currently checking
        day_to_check = (requested_week_start.date() + timedelta(days=i))

        # 1. First, completely skip any day that is in the past.
        if day_to_check < server_now.date():
            all_available_slots[day_to_check.isoformat()] = [] # Send back an empty list for past days
            continue

        weekday_name = day_to_check.strftime("%A").lower()
        if weekday_name not in business_hours:
            continue

        day_str = day_to_check.isoformat()
        all_available_slots[day_str] = []

        open_str, close_str = business_hours[weekday_name]
        business_open_time = tz_local.localize(datetime.combine(day_to_check, datetime.strptime(open_str, "%H:%M").time()))
        business_close_time = tz_local.localize(datetime.combine(day_to_check, datetime.strptime(close_str, "%H:%M").time()))
        
        # 2. Determine the correct start time for our query.
        # If it's today, the start time is now. If it's a future day, it's the start of business hours.
        query_start_time = server_now if day_to_check == server_now.date() else business_open_time

        # Ensure our query doesn't start before the business opens for the day
        query_start_time = max(business_open_time, query_start_time)

        # Skip this day entirely if our calculated start time is already past the closing time
        if query_start_time >= business_close_time:
            continue

        # 3. Make ONE clean API call to Google for the valid time window.
        try:
            freebusy_result = service.freebusy().query(body={
                "timeMin": query_start_time.isoformat(),
                "timeMax": business_close_time.isoformat(),
                "items": [{"id": "primary"}],
                "timeZone": str(tz_local)
            }).execute()
            busy_slots = freebusy_result["calendars"]["primary"].get("busy", [])
        except RefreshError as e:
            # Google no longer accepts the saved sign-in. Say so, instead of showing a
            # calendar with no open times: the widget then takes the visitor's details in chat.
            logger.error(f"CALENDAR SIGN-IN EXPIRED for {company}, reconnect it in the admin page: {e}")
            return jsonify({"error": "Calendar not connected"}), 404
        except Exception as e:
            logger.error(f"Error fetching free/busy for {company} on {day_to_check}: {e}")
            continue

        # 4. Generate only the valid slots and check them against the busy blocks.
        # Round up our start time to the next 30-minute interval to ensure clean slot generation.
        current_slot = query_start_time
        if current_slot.minute % 30 != 0:
            current_slot += timedelta(minutes=30 - current_slot.minute % 30)

        while current_slot < business_close_time:
            is_busy = False
            for busy in busy_slots:
                busy_start = parser.isoparse(busy['start'])
                busy_end = parser.isoparse(busy['end'])
                if current_slot < busy_end and (current_slot + timedelta(minutes=30)) > busy_start:
                    is_busy = True
                    break
            
            if not is_busy:
                all_available_slots[day_str].append(current_slot.isoformat())

            current_slot += timedelta(minutes=30)
            
    return jsonify({"calendar": all_available_slots, "startDate": requested_week_start.date().isoformat()})

def record_booking_lead(view):
    """Keep the visitor's details as a lead whether or not the calendar worked.

    Wraps book_appointment so its calendar code can stay exactly as it is.
    """
    @wraps(view)
    def wrapper():
        if request.method == "OPTIONS":
            return view()
        try:
            response = view()
        except Exception as e:
            logger.error(f"Booking crashed: {e}")
            response = create_response({"error": "Failed to book appointment"}, 500)
        # 400: details unusable. 409: slot taken, the visitor is picking another time.
        if response.status_code not in (400, 409):
            try:
                _save_booking_lead(request.get_json(silent=True) or {}, booked=response.status_code == 200)
            except Exception as e:
                logger.error(f"BOOKING LEAD NOT SAVED: {e}")
        return response
    return wrapper


def _save_booking_lead(data, booked):
    company, email = data["company"], find_email(data["email"])
    if not clients_collection.find_one({"slug": company}, {"_id": 1}):
        return  # not one of our clients
    lead = {
        "company_slug": company,
        "name": data["name"],
        "phone": str(data.get("phone") or ""),
        "email": email,
        "interested_package": "Phone call",
        "qualifying_answers": [{"question": "Notes", "answer": str(data.get("notes") or "")}],
        "appointment_time": data["slot"],
        "booking_status": "booked" if booked else "failed",
        "needs_review": not booked,
        "source": "calendar",
        "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    # A visitor retrying after a failure updates the same lead instead of adding more.
    result = leads_collection.update_one(
        {"company_slug": company, "email": email, "booking_status": "failed"},
        {"$set": lead}, upsert=True,
    )
    if not booked and result.upserted_id:
        # Google sends the invite for a real booking. Nothing would tell the team about this one.
        config = get_config(company)
        send_lead_email(
            company_name=config["business_name"],
            interested_package="Phone call",
            initial_message="Tried to book a call but the calendar failed. Please contact them.",
            full_qa="\n".join(f"{k}: {lead[k]}" for k in ("name", "phone", "email", "appointment_time")),
            to_email=config.get("team_email", ""),
        )


@bp.route("/book", methods=["POST", "OPTIONS"])
@limiter.limit(BOOKING_RATE_LIMIT, methods=["POST"])
@record_booking_lead
def book_appointment():
    if request.method == 'OPTIONS':
        response = make_response()
        response.status_code = 200
        response.headers['Access-Control-Allow-Origin'] = 'https://www.leadspilotai.com'
        response.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Authorization, Content-Type'
        return response

   

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    slot = data.get("slot")
    name = data.get("name")
    email = data.get("email")
    notes = data.get("notes", "")
    company = data.get("company")

    if not all(isinstance(v, str) and v.strip() for v in (slot, name, email, company)):
        return create_response({"error": "Missing or invalid fields"}, 400)
    if find_email(email) != email.strip():
        return create_response({"error": "Please enter a valid email address"}, 400)
    email = email.strip()

    # The calendar block below reads the clock time of the slot as Pacific time. Convert
    # first, so a slot offered in another time zone is booked at the right moment.
    try:
        slot_time = parser.isoparse(slot)
    except ValueError:
        return create_response({"error": "Missing or invalid fields"}, 400)
    if slot_time.tzinfo is None:
        slot_time = slot_time.replace(tzinfo=ZoneInfo("America/Los_Angeles"))
    slot_time = slot_time.astimezone(ZoneInfo("America/Los_Angeles"))
    if slot_time <= datetime.now(timezone.utc):
        return create_response({"error": "That time has already passed"}, 400)
    slot = slot_time.isoformat()

    phone = data.get("phone")
    if phone:
        notes = f"{notes}\nPhone: {phone}".strip()

    client_slug = company


    client = clients_collection.find_one({"slug": client_slug})
    if not client or not client.get("calendar_tokens"):
        return create_response({"error": "Calendar not connected"}, 404)

    creds = Credentials(
        token=client["calendar_tokens"]["token"],
        refresh_token=client["calendar_tokens"]["refresh_token"],
        token_uri=client["calendar_tokens"]["token_uri"],
        client_id=client["calendar_tokens"]["client_id"],
        client_secret=client["calendar_tokens"]["client_secret"],
        scopes=client["calendar_tokens"]["scopes"]
    )
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        clients_collection.update_one(
            {"_id": client['_id']},
            {"$set": {"calendar_tokens": {
                "token": creds.token,
                "refresh_token": creds.refresh_token,
                "token_uri": creds.token_uri,
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
                "scopes": creds.scopes
            }}}
        )

    logger.info(f"Raw slot from frontend: {slot}")

    service = build('calendar', 'v3', credentials=creds)

    # DO NOT TOUCH THIS BLOCK GETTING THIS WORKING WAS A NIGHTMARE IT WORKS NOW LEAVE IT ALONE
    try:
        # Slot from frontend is UTC — make it aware
        start = parser.isoparse(slot).replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        start = start.replace(minute=(start.minute // 30) * 30, second=0, microsecond=0)
        end = start + timedelta(minutes=30)

        # freebusy requires RFC3339 timestamp with 'Z'
        time_min = start.isoformat().replace('+00:00', 'Z')
        time_max = end.isoformat().replace('+00:00', 'Z')

        logger.info(f"timeMin: {time_min}, timeMax: {time_max}")

        # Confirm slot still free
        freebusy = service.freebusy().query(body={
            "timeMin": time_min,
            "timeMax": time_max,
            "items": [{"id": "primary"}]
        }).execute()

        if freebusy["calendars"]["primary"]["busy"]:
            return create_response({"error": "Slot is no longer available"}, 409)

        pacific = ZoneInfo("America/Los_Angeles")
        start_local = start.astimezone(pacific)
        #end_local = start.astimezone(pacific)
        end_local = end.astimezone(pacific)
        # Book the event
        event = {
            'summary': f'Phone call with {name}',
            'description': f'Email: {email}\nNotes: {notes}',
            'start': {
                'dateTime': start_local.isoformat(),
                'timeZone': 'America/Los_Angeles'
            },
            'end': {
                'dateTime': end_local.isoformat(),
                'timeZone': 'America/Los_Angeles'
            },
            'attendees': [{'email': email}],
        }

        # Double-check slot is still free before booking
        freebusy_check = service.freebusy().query(body={
            "timeMin": time_min,
            "timeMax": time_max,
            "items": [{"id": "primary"}]
        }).execute()

        if freebusy_check["calendars"]["primary"]["busy"]:
            return create_response({"error": "Slot just got taken"}, 409)

        service.events().insert(
            calendarId='primary',
            body=event,
            sendUpdates='all'
        ).execute()
        return create_response({"success": True})
    except Exception as e:
        logger.error(f"Error creating event: {e}")
        return create_response({"error": "Failed to book appointment"}, 500)

@bp.route("", methods=["GET", "OPTIONS"])
@bp.route("/", methods=["GET", "OPTIONS"])
def calendar_details():
    if request.method == 'OPTIONS':
        logger.info("Handling OPTIONS for calendar_details")
        response = make_response()
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Authorization'
        return response

    logger.info(f"Request headers: {dict(request.headers)}")
    auth_header = request.headers.get('Authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        logger.error("Missing or invalid Authorization header")
        return create_response({"error": "Missing or invalid token"}, 401)

    token = auth_header.split(' ')[1]
    try:
        payload = jwt.decode(token, os.getenv('FLASK_SECRET_KEY'), algorithms=['HS256'])
        client_slug = payload.get('admin_client_slug')
        if not client_slug:
            logger.error("Invalid token payload")
            return create_response({"error": "Invalid token"}, 401)
        logger.info(f"Token payload: {payload}")
    except jwt.ExpiredSignatureError:
        logger.error("Token expired")
        return create_response({"error": "Token expired"}, 401)
    except jwt.InvalidTokenError:
        logger.error("Invalid token")
        return create_response({"error": "Invalid token"}, 401)

    client = clients_collection.find_one({"slug": client_slug})
    if not client:
        logger.error(f"Client not found for slug: {client_slug}")
        return create_response({"error": "Client not found"}, 404)

    return create_response({"connected": _calendar_works(client)})


def _calendar_works(client) -> bool:
    """False when Google refuses the saved sign-in, so the admin page offers to reconnect."""
    tokens = client.get("calendar_tokens")
    if not tokens:
        return False
    creds = Credentials(**{k: tokens[k] for k in (
        "token", "refresh_token", "token_uri", "client_id", "client_secret", "scopes")})
    try:
        creds.refresh(Request())
    except RefreshError as e:
        logger.error(f"CALENDAR SIGN-IN EXPIRED for {client.get('slug')}: {e}")
        return False
    except Exception as e:
        logger.warning(f"Could not check the calendar for {client.get('slug')}: {e}")
    return True