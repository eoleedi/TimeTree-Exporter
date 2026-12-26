"""
Constants for timetree_exporter
"""

API_BASEURI = "https://timetreeapp.com/api/v1"
API_V2_BASEURI = "https://timetreeapp.com/api/v2"
API_USER_AGENT = "web/2.1.0/en"
SESSION_COOKIE_DOMAIN = "timetreeapp.com"
# Error code TimeTree returns (with HTTP 400) when the session is missing or invalid
UNAUTHENTICATED_ERROR_CODE = -493
ATTACHMENT_TIMEOUT = (10, 60)
