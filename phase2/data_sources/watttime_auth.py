"""
WattTime API token cache with 25-minute auto-refresh.
Prevents hitting the 30-minute token expiry and 20 req/min login limit.
"""
import os
import json
import time
import requests
from requests.auth import HTTPBasicAuth

# ---- CONFIG ----
USERNAME = os.getenv("WATTTIME_USERNAME", "AgastyaNambi")
PASSWORD = os.getenv("WATTTIME_PASSWORD", "#1FinalCloud")
LOGIN_URL = "https://api.watttime.org/login"

CACHE_FILE = os.path.expanduser("~/.watttime_token.json")
TOKEN_LIFETIME = 25 * 60  # 25 minutes (5 min safety buffer before 30-min expiry)
# ----------------


def load_cached_token():
    """Return (token, created_at) if cache exists, else (None, None)."""
    if not os.path.exists(CACHE_FILE):
        return None, None
    try:
        with open(CACHE_FILE, "r") as f:
            data = json.load(f)
        return data.get("token"), data.get("created_at")
    except (json.JSONDecodeError, OSError):
        return None, None


def save_token(token):
    """Persist token + creation timestamp to disk."""
    with open(CACHE_FILE, "w") as f:
        json.dump({"token": token, "created_at": time.time()}, f)
    os.chmod(CACHE_FILE, 0o600)  # owner read/write only


def get_token(force_refresh=False):
    """
    Return a valid token.
    Re-login only if:
      - no cached token, OR
      - force_refresh=True, OR
      - cached token is older than TOKEN_LIFETIME
    """
    token, created_at = load_cached_token()

    if not force_refresh and token and created_at:
        age = time.time() - created_at
        if age < TOKEN_LIFETIME:
            return token

    print("[WattTime] Requesting new token...")
    rsp = requests.get(LOGIN_URL, auth=HTTPBasicAuth(USERNAME, PASSWORD), timeout=15)
    rsp.raise_for_status()
    token = rsp.json()["token"]
    save_token(token)
    print("[WattTime] New token saved.")
    return token


def api_get(url, params=None):
    """
    GET request with cached bearer token. Auto-refreshes once on 401.
    """
    token = get_token()
    headers = {"Authorization": f"Bearer {token}"}
    rsp = requests.get(url, headers=headers, params=params, timeout=15)

    if rsp.status_code == 401:
        print("[WattTime] Token expired/invalid. Re-logging in once...")
        token = get_token(force_refresh=True)
        headers = {"Authorization": f"Bearer {token}"}
        rsp = requests.get(url, headers=headers, params=params, timeout=15)

    rsp.raise_for_status()
    return rsp.json()