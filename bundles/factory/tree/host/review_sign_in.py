#!/usr/bin/env python3
"""Sign in to ChatGPT for the factory's external review (process/factory.md § The external review), on a computer with a
browser. It opens the browser to approve "Software Factory", keeps the login in a file only you can read, and proves it
with one harmless request on the plan. Then copy that file to the runner host and give it to setup-review-login.sh, which
keeps it renewed from there on.

Usage: python3 review_sign_in.py            sign in
       python3 review_sign_in.py --moved    once the runner host has the login: take the tokens out of this copy

The login goes to ~/.config/software-factory/chatgpt-plan.json. It prints no token and sends no code. Run it again to sign
in again: it uses the same registration, which --moved keeps, so ChatGPT's app settings show the factory once. The flow is OpenAI's for open-
source and self-hosted tools (developers.openai.com/siwc/token-sharing-open-source): a loopback callback, PKCE and no
client secret. Only the file on the runner host is ever renewed: two copies renewing themselves would end the login.
"""

import base64
import hashlib
import http.server
import json
import os
import pathlib
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser

AUTH = os.environ.get("SIWC_AUTH", "https://auth.openai.com")
API = os.environ.get("SIWC_API", "https://api.openai.com/v1")
STORE = pathlib.Path(os.environ.get("SIWC_STORE", pathlib.Path.home() / ".config/software-factory/chatgpt-plan.json"))
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
WAIT = 300
GOT = {}


def save(data):
    STORE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = STORE.with_suffix(".part")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f, indent=1)
    os.replace(part, STORE)


def call(url, form=None, token=None, body=None):
    headers = {"User-Agent": "software-factory"}
    data = None
    if form is not None:
        data, headers["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=120)
    except urllib.error.HTTPError as e:
        sys.exit(f"FAILED: {url.split('?')[0]} answered HTTP {e.code}: {e.read(600).decode('utf-8', 'replace')}")
    except OSError as e:
        sys.exit(f"FAILED: couldn't reach {url.split('?')[0]}: {e}")


class Callback(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path != "/auth/callback":
            self.send_response(404)
            self.end_headers()
            return
        GOT.update({k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Done. You can close this tab and go back to the terminal.")


def main():
    if sys.argv[1:] == ["--moved"]:
        held = json.loads(STORE.read_text())
        save({k: held[k] for k in ("client_id", "ext_agent_host_id") if k in held})
        print("The tokens are gone from this computer.")
        return 0
    if sys.argv[1:]:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    old = json.loads(STORE.read_text()) if STORE.exists() else {}
    host_id = old.get("ext_agent_host_id") or f"urn:uuid:{uuid.uuid4()}"
    save({**old, "ext_agent_host_id": host_id})
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    GOT.clear()

    server = http.server.HTTPServer(("127.0.0.1", 0), Callback)
    server.timeout = 1
    redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
    query = {"client_id": old.get("client_id") or "dynamic_agent_client", "ext_agent_host_id": host_id, "response_type": "code",
             "redirect_uri": redirect, "scope": SCOPES, "resource": "https://api.openai.com/v1", "state": state, "nonce": nonce,
             "code_challenge_method": "S256",
             "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()}
    if not old.get("client_id"):
        query["agent_name_hint"] = "Software Factory"
    elif old.get("declined"):
        query["prompt"] = "consent"  # plan usage wasn't allowed last time: without this, ChatGPT doesn't ask again
    url = f"{AUTH}/api/accounts/authorize?{urllib.parse.urlencode(query)}"
    print("Opening your browser. Sign in with the ChatGPT account whose plan you want to use, and allow plan usage.", flush=True)
    if os.environ.get("SIWC_NO_BROWSER"):
        print(url, flush=True)
    elif not webbrowser.open(url):
        print(f"Open this yourself: {url}", flush=True)
    end = time.time() + WAIT
    while not GOT and time.time() < end:
        server.handle_request()
    if not GOT:
        sys.exit(f"FAILED: no answer from the browser in {WAIT // 60} minutes. Run it again when you're ready.")
    if GOT.get("state") != state:
        sys.exit("FAILED: the browser's answer wasn't for this sign-in. Run it again.")
    if GOT.get("error"):
        sys.exit(f"FAILED: ChatGPT said {GOT['error']}: {GOT.get('error_description', '')}")
    client = old.get("client_id") or GOT.get("client_id")
    if not client or client == "dynamic_agent_client":
        sys.exit("FAILED: ChatGPT gave no client ID for this app.")
    tokens = json.load(call(f"{AUTH}/api/accounts/oauth/token", form={"grant_type": "authorization_code", "client_id": client,
        "code": GOT["code"], "code_verifier": verifier, "redirect_uri": redirect, "resource": "https://api.openai.com/v1"}))
    part = tokens["id_token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    audience = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    if claims.get("iss") != "https://auth.openai.com" or client not in audience or claims.get("nonce") != nonce or claims["exp"] < time.time():
        sys.exit("FAILED: the identity token doesn't match this sign-in.")
    scopes = (tokens.get("scope") or GOT.get("scope") or "").split()
    save({"issuer": claims["iss"], "subject": claims["sub"], "client_id": client, "ext_agent_host_id": host_id, "id_token": tokens["id_token"],
          "access_token": tokens["access_token"], "refresh_token": tokens.get("refresh_token"), "scopes": scopes,
          "expires_in": tokens.get("expires_in"), "earliest_refresh_at": tokens.get("earliest_refresh_at"), "saved_at": int(time.time())})
    print(f"Signed in. The token lasts {tokens.get('expires_in', 0) // 60} minutes; renewable: {bool(tokens.get('refresh_token'))}.", flush=True)
    if "chatgpt.tokens.use.direct" not in scopes:
        save({"client_id": client, "ext_agent_host_id": host_id, "declined": True})
        sys.exit("FAILED: signed in, but plan usage wasn't allowed. Run it again and leave 'Use your ChatGPT plan' on.")
    listed = json.load(call(f"{API}/models", token=tokens["access_token"]))
    names = [m.get("slug") or m.get("id") for m in listed.get("models") or listed.get("data") or [] if m.get("visibility", "list") == "list"]
    print("Models on your plan:", ", ".join(names) or "none listed", flush=True)
    model = next((m for m in names if "astra" in m), names[0] if names else sys.exit("FAILED: no model to try"))
    text, done, usage = "", False, {}
    with call(f"{API}/responses", token=tokens["access_token"], body={"model": model, "store": False, "stream": True,
              "reasoning": {"effort": "low"}, "input": [{"role": "user", "content": "Say exactly: Hello from your plan."}]}) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            event = json.loads(line[5:])
            if event.get("type") == "response.output_text.delta":
                text += event["delta"]
            elif event.get("type") in ("response.failed", "response.incomplete", "error"):
                sys.exit(f"FAILED: {json.dumps(event.get('response', {}).get('error') or event.get('error') or event)[:500]}")
            elif event.get("type") == "response.completed":
                done, usage = True, event["response"].get("usage") or {}
    if not done:
        sys.exit("FAILED: the answer stopped before it finished.")
    print(f"{model} answered: {text!r} ({usage.get('input_tokens')} tokens in, {usage.get('output_tokens')} out)")
    print(f"That request used your ChatGPT plan. Next: copy {STORE} to the runner host, run\n  sudo bash setup-review-login.sh <the copy>\n"
          "there, then here: python3 review_sign_in.py --moved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
