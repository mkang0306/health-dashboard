#!/usr/bin/env python3
"""Whoop OAuth2 authorization flow.

First run:  Opens browser for user consent, runs local callback server,
            exchanges auth code for tokens, saves to .cache/whoop_token.json.
Refresh:    Called with --refresh to silently refresh an expired access token.

Usage:
  python scripts/whoop_auth.py            # initial authorization
  python scripts/whoop_auth.py --refresh   # refresh token silently
"""
from __future__ import annotations
import json
import os
import secrets
import sys
import time
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlencode, parse_qs, urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / ".cache" / "whoop_token.json"
CALLBACK_PORT = 8080
REDIRECT_URI = f"http://localhost:{CALLBACK_PORT}/callback"

AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
SCOPES = "read:recovery read:sleep read:workout read:cycles read:profile read:body_measurement offline"


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

    client_id = os.environ.get("WHOOP_CLIENT_ID")
    client_secret = os.environ.get("WHOOP_CLIENT_SECRET")
    if not client_id or not client_secret:
        print("Error: WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET must be set in .env.local")
        sys.exit(1)
    return client_id, client_secret


def _exchange_code(code: str, client_id: str, client_secret: str) -> dict:
    resp = requests.post(TOKEN_URL, data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    return resp.json()


def refresh_token() -> dict:
    """Refresh access token using stored refresh token. Returns updated token data."""
    client_id, client_secret = _load_env()
    token_data = json.loads(TOKEN_FILE.read_text())

    resp = requests.post(TOKEN_URL, data={
        "grant_type": "refresh_token",
        "refresh_token": token_data["refresh_token"],
        "client_id": client_id,
        "client_secret": client_secret,
    })
    resp.raise_for_status()
    new_data = resp.json()
    new_data["obtained_at"] = time.time()
    # Atomic write: Whoop rotates refresh tokens, so a partial/raced write loses auth
    tmp = TOKEN_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(new_data, indent=2))
    tmp.replace(TOKEN_FILE)
    return new_data


def get_valid_token() -> str:
    """Return a valid access token, refreshing if needed."""
    if not TOKEN_FILE.exists():
        print("No token found. Run: python scripts/whoop_auth.py")
        sys.exit(1)

    token_data = json.loads(TOKEN_FILE.read_text())
    obtained = token_data.get("obtained_at", 0)
    expires_in = token_data.get("expires_in", 3600)

    if time.time() > obtained + expires_in - 300:
        if "refresh_token" not in token_data:
            print("Token expired and no refresh token available. Run: python scripts/whoop_auth.py", file=sys.stderr)
            sys.exit(1)
        token_data = refresh_token()
        print("Token refreshed", file=sys.stderr)

    return token_data["access_token"]


def authorize():
    """Run the full OAuth2 authorization code flow."""
    client_id, client_secret = _load_env()

    state = secrets.token_urlsafe(32)
    auth_params = urlencode({
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPES,
        "state": state,
    })
    auth_url = f"{AUTH_URL}?{auth_params}"

    captured_code = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            qs = parse_qs(urlparse(self.path).query)
            if "code" in qs:
                captured_code["code"] = qs["code"][0]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Authorization successful! You can close this tab.")
            else:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing authorization code.")

        def log_message(self, format, *args):
            pass

    print(f"Opening browser for Whoop authorization...")
    webbrowser.open(auth_url)

    server = HTTPServer(("localhost", CALLBACK_PORT), CallbackHandler)
    server.timeout = 120
    while "code" not in captured_code:
        server.handle_request()

    if "code" not in captured_code:
        print("Timed out waiting for authorization")
        sys.exit(1)

    print("Got authorization code, exchanging for tokens...")
    token_data = _exchange_code(captured_code["code"], client_id, client_secret)
    token_data["obtained_at"] = time.time()

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2))
    print(f"Token saved to {TOKEN_FILE}")


if __name__ == "__main__":
    _load_env()
    if "--refresh" in sys.argv:
        refresh_token()
        print("Token refreshed successfully")
    else:
        authorize()
