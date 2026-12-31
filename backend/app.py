# app.py (Final Version - Manual CORS)

import os
from urllib.parse import urlparse
from flask import Flask, request, jsonify, make_response
from dotenv import load_dotenv
import logging
from werkzeug.middleware.proxy_fix import ProxyFix

# --- Setup ---
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)
load_dotenv()

# --- App & DB Initialization ---
app = Flask(__name__)
from core import db

# --- THE FINAL CORS SOLUTION (MANUAL & EXPLICIT) ---
@app.after_request
def after_request(response):
    origin = request.headers.get('Origin')
    
    trusted_origins = [
        "https://www.leadspilotai.com",
        "https://virtourmedia.com",
        "http://localhost:3000"
    ]

    # Dynamically check if the origin is trusted or in the client DB
    if origin in trusted_origins:
        response.headers.set('Access-Control-Allow-Origin', origin)
    elif origin:
        try:
            # Match the request origin against the client's stored domain.
            # Origin arrives as a full URL (e.g. "https://www.clientsite.com");
            # clients store a bare hostname, so compare on hostname (with/without www).
            hostname = urlparse(origin).hostname or origin
            candidates = {origin, hostname, hostname.removeprefix("www.")}
            client_doc = db['clients'].find_one({"domain": {"$in": list(candidates)}})
            if client_doc:
                response.headers.set('Access-Control-Allow-Origin', origin)
        except Exception as e:
            logger.error(f"Database lookup for CORS failed: {e}")

    response.headers.set('Access-Control-Allow-Headers', 'Content-Type,Authorization')
    response.headers.set('Access-Control-Allow-Methods', 'GET,PUT,POST,DELETE,OPTIONS')
    response.headers.set('Access-Control-Allow-Credentials', 'true')
    return response

@app.route('/api/<path:path>', methods=['OPTIONS'])
def handle_preflight(path):
    # This dedicated route handles the browser's preflight check.
    # The @after_request function above will add the correct headers to this empty response.
    return '', 204
# --- END OF CORS SOLUTION ---


# --- Other App Configurations ---
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.secret_key = os.getenv("FLASK_SECRET_KEY")

from rate_limit import limiter, too_many_requests
limiter.init_app(app)
app.register_error_handler(429, too_many_requests)


# --- Blueprints ---
from onboard import bp as onboard_bp
from admin_auth import bp as admin_auth_bp
from admin_calendar import bp as calendar_bp
from admin_routes import bp as admin_routes_bp
from api_routes import bp as api_bp
from training_routes import bp as training_bp
from analytics_routes import bp as analytics_bp
from service_routes import bp as service_bp

app.register_blueprint(onboard_bp)
app.register_blueprint(admin_auth_bp)
app.register_blueprint(calendar_bp)
app.register_blueprint(admin_routes_bp)
app.register_blueprint(api_bp)
app.register_blueprint(training_bp)
app.register_blueprint(analytics_bp)
app.register_blueprint(service_bp)
