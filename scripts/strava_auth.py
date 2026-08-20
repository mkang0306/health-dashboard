#!/usr/bin/env python3
"""Strava OAuth2 authorization flow.

Register your app at https://www.strava.com/settings/api
Set callback URL to http://localhost:8090/callback

Store STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET in .env.local

Usage:
  python scripts/strava_auth.py
"""
from __future__ import annotations
import json
import os
import sys
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / "data" / "strava_token.json"
CALLBACK_PORT = 8090
REDIRECT_URI = f"http://localhost:{CALLBACK_PORT}/callback"
AUTH_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/api/v3/oauth/token"


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class CallbackHandler(BaseHTTPRequestHandler):
    code: str | None = None

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if "code" in params:
            CallbackHandler.code = params["code"][0]
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Strava authorized! You can close this tab.</h2>")
        else:
            self.send_response(400)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            error = params.get("error", ["unknown"])[0]
            self.wfile.write(f"<h2>Authorization failed: {error}</h2>".encode())

    def log_message(self, format, *args):
        pass  # Suppress request logs


def main():
    _load_env()
    client_id = os.environ.get("STRAVA_CLIENT_ID")
    client_secret = os.environ.get("STRAVA_CLIENT_SECRET")

    if not client_id or not client_secret:
        print("Error: STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET must be set in .env.local", file=sys.stderr)
        print("\nSetup:", file=sys.stderr)
        print("1. Go to https://www.strava.com/settings/api", file=sys.stderr)
        print(f"2. Set Authorization Callback Domain to: localhost", file=sys.stderr)
        print("3. Add STRAVA_CLIENT_ID=xxx and STRAVA_CLIENT_SECRET=xxx to .env.local", file=sys.stderr)
        sys.exit(1)

    # Build authorization URL
    auth_params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "activity:read_all",
        "approval_prompt": "auto",
    }
    auth_url = f"{AUTH_URL}?" + "&".join(f"{k}={v}" for k, v in auth_params.items())

    print(f"Opening browser for Strava authorization...")
    print(f"URL: {auth_url}")
    webbrowser.open(auth_url)

    # Start callback server
    server = HTTPServer(("localhost", CALLBACK_PORT), CallbackHandler)
    print(f"Waiting for callback on port {CALLBACK_PORT}...")
    while CallbackHandler.code is None:
        server.handle_request()
    server.server_close()

    code = CallbackHandler.code
    print(f"Got authorization code, exchanging for token...")

    # Exchange code for token
    resp = requests.post(TOKEN_URL, data={
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
    })
    resp.raise_for_status()
    token_data = resp.json()

    # Save token
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token_data, indent=2))
    print(f"Token saved to {TOKEN_FILE}")
    print(f"Athlete: {token_data.get('athlete', {}).get('firstname', '')} {token_data.get('athlete', {}).get('lastname', '')}")


if __name__ == "__main__":
    main()
