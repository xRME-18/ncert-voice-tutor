"""Start a realtime voice call on the ChatGPT (Codex) subscription.

Uses the login that the Codex CLI stores in ~/.codex/auth.json and the same
endpoint the Codex CLI uses for voice. The token is only read, never refreshed:
if it has expired, log in again with `codex login`.

This endpoint is private to Codex and marked alpha, so a Codex update can change it.
"""

import base64
import json
import os
import time
from pathlib import Path

import httpx

CALLS_URL = "https://chatgpt.com/backend-api/codex/realtime/calls?intent=quicksilver&architecture=avas"
MODEL = "gpt-live-1-codex"
VOICES = ("juniper", "maple", "spruce", "ember", "vale", "breeze", "arbor", "sol", "cove")


class CodexAuthError(RuntimeError):
    pass


def _auth_path() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"


def _claims(jwt: str) -> dict:
    payload = jwt.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def load_login() -> tuple[str, str, float]:
    """Return (access token, ChatGPT account id, expiry timestamp) from the Codex CLI login."""
    path = _auth_path()
    if not path.exists():
        raise CodexAuthError(f"No Codex login found at {path}. Install the Codex CLI and run `codex login` with your ChatGPT account.")
    auth = json.loads(path.read_text())
    if auth.get("auth_mode") != "chatgpt" or not (auth.get("tokens") or {}).get("access_token"):
        raise CodexAuthError("Codex is not logged in with a ChatGPT account. Run `codex login` and choose 'Sign in with ChatGPT'.")
    token = auth["tokens"]["access_token"]
    claims = _claims(token)
    account_id = claims.get("https://api.openai.com/auth", {}).get("chatgpt_account_id")
    if not account_id:
        raise CodexAuthError("The Codex login token has no ChatGPT account id. Run `codex login` again.")
    expires = float(claims.get("exp", 0))
    if expires < time.time() + 60:
        raise CodexAuthError("Your Codex login has expired. Run `codex login`, then start the lesson again.")
    return token, account_id, expires


async def create_call(client: httpx.AsyncClient, offer_sdp: str, instructions: str, voice: str) -> str:
    """Create the WebRTC call and return the server's SDP answer."""
    token, account_id, _ = load_login()
    session = {
        "model": MODEL,
        "instructions": instructions,
        "audio": {"output": {"voice": voice}},
        "delegation": {"type": "client"},
    }
    r = await client.post(
        CALLS_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "chatgpt-account-id": account_id,
            "OpenAI-Alpha": "quicksilver=v2",
            "originator": "ncert_tutor",
            "User-Agent": "ncert-tutor/0.1",
        },
        json={"sdp": offer_sdp, "session": session},
        timeout=30,
    )
    if r.status_code in (401, 403):
        raise CodexAuthError(f"ChatGPT rejected the Codex login ({r.status_code}). Run `codex login` and try again.")
    if r.status_code != 201:
        raise RuntimeError(f"Voice call failed: HTTP {r.status_code}: {r.text[:500]}")
    return r.text
