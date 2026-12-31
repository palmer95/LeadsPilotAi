# rate_limit.py
#
# Caps how often one visitor can call the endpoints that cost money or send email.

import ipaddress
import logging
import os

from flask import jsonify, request
from flask_limiter import Limiter

logger = logging.getLogger(__name__)

CHAT_RATE_LIMIT = os.getenv("CHAT_RATE_LIMIT", "20 per minute;200 per hour")
BOOKING_RATE_LIMIT = os.getenv("BOOKING_RATE_LIMIT", "5 per minute;20 per hour")


def client_ip() -> str:
    """The visitor's address.

    Behind Railway request.remote_addr is Railway's own proxy, so limiting on it would
    put every visitor of every client in one bucket. Railway's public edge sets
    X-Real-IP itself and replaces any copy the caller sends.
    """
    raw = (request.headers.get("X-Real-IP") or request.remote_addr or "unknown").strip()
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return request.remote_addr or "unknown"
    if ip.version == 6:
        # One home or office gets a whole /64, so count it as one visitor.
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


# Counters live in each gunicorn worker by default, so the real ceiling is the limit
# times the number of workers. Set RATE_LIMIT_STORAGE_URI (Redis, for example) to share them.
limiter = Limiter(
    key_func=client_ip,
    storage_uri=os.getenv("RATE_LIMIT_STORAGE_URI", "memory://"),
    default_limits=[],
    swallow_errors=True,   # a broken limiter must not take the chat down
)


def too_many_requests(_error):
    logger.warning("Rate limit hit on %s", request.path)
    message = "You're sending messages a little too quickly. Please wait a minute and try again."
    return jsonify({"error": message, "response": message}), 429
