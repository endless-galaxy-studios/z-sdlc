#!/usr/bin/env python3
"""The external review's ChatGPT sign-in, kept on the runner host (process/factory.md § The external review): one login,
renewed here and nowhere else, and a current access token left where each runner's jobs can read it. Run as root by a
systemd timer (setup-review-login.sh installs both).

Usage: python3 -I review_login.py renew <config.json>
       python3 -I review_login.py import <config.json> < login.json

config.json (root's): {"login": "/etc/factory-review/login.json", "runners": [{"user": "factory-runner", "home": "..."}]}
login.json: what review_sign_in.py saved on the computer with the browser: client_id, refresh_token, access_token and
when they end. An import replaces the login that was there.

OpenAI's access tokens last an hour, and each renewal replaces the renewing token too: a second copy of the login that
renewed itself would end this one, so jobs get only the access token. It's renewed once OpenAI allows it, a few minutes
before it ends, so with the timer's one-minute step a job never waits long for one that lasts. Each runner's goes to
<home>/_work*/_factory-review/token.json, which its job containers see as /__w/_factory-review/token.json: root's, and
readable by the runner's group. Files are replaced whole, so a reader never sees half of one.

A login OpenAI has ended (signed out, or unused for 30 days) is marked, its tokens are taken away and every run after
exits 1, so the unit shows as failed and the PRs say there's no sign-in; signing in again and importing it ends that.
Any other failure keeps the token there is and is tried again a minute later. No token is ever printed.
"""

import fcntl
import json
import os
import pathlib
import pwd
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
DIRECTORY = "_factory-review"
# The errors that end a login (developers.openai.com/siwc, Errors and recovery); any other is tried again.
ENDED = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated",
         "refresh_token_reused", "invalid_client"}
ROOM = 32_768  # bytes set aside for a renewed login before the old one is spent; one is a few thousand
EARLY = 360  # renew this long before the end when OpenAI didn't say when it may be


class Ended(Exception):
    """OpenAI has ended the login: a person signs in again."""


def write(path, data, mode, group=0):
    """data as JSON at path, replaced whole; root's, and the group's to read when mode says so."""
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    if os.geteuid() == 0:
        os.chown(part, 0, group)
    os.chmod(part, mode)
    os.replace(part, path)


def tidy(login):
    """A login with only what renewing needs, checked. Raises ValueError."""
    for key in ("client_id", "refresh_token", "access_token"):
        if not isinstance(login.get(key), str) or not login[key].strip():
            raise ValueError(f"the login has no {key}")
    saved, lasts = login.get("saved_at"), login.get("expires_in")
    if not isinstance(saved, (int, float)) or not isinstance(lasts, (int, float)):
        raise ValueError("the login doesn't say when its token ends")
    early = login.get("earliest_refresh_at")
    return {"client_id": login["client_id"], "refresh_token": login["refresh_token"], "access_token": login["access_token"],
            "expires_at": saved + lasts, "renew_at": early if isinstance(early, (int, float)) else saved + lasts - EARLY}


def recover(path):
    """A renewed login that was saved whole and never put in place (a crash, or a rename that failed) is put there now: it
    is the only one that still renews."""
    place = path.with_name(path.name + ".next")
    try:
        if json.loads(place.read_text())["renew_at"]:
            os.replace(place, path)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # none, or only the room set aside for one


def renewed(login, now):
    """The login with new tokens. Raises Ended, or OSError or ValueError when it's worth another try."""
    form = {"grant_type": "refresh_token", "client_id": login["client_id"], "refresh_token": login["refresh_token"],
            "resource": RESOURCE}
    request = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(), headers={
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "software-factory"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            new = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read(4000))
        except ValueError:
            error = {}
        code = error.get("error") if isinstance(error, dict) else None
        code = code.get("code") if isinstance(code, dict) else code
        if code in ENDED:
            raise Ended(code) from None
        raise OSError(f"HTTP {e.code}" + (f", {code}" if isinstance(code, str) and code.replace("_", "").isalnum() else "")) from None
    # An hour, as OpenAI documents, when it doesn't say: the old renewing token is spent, so the new one is never dropped.
    return tidy({**login, "expires_in": 3600, **{k: new[k] for k in ("access_token", "refresh_token", "expires_in") if new.get(k)},
                 "earliest_refresh_at": new.get("earliest_refresh_at"), "saved_at": now})


def works(config):
    """Each runner's work directories, with the group its jobs read as."""
    for runner in config["runners"]:
        group = pwd.getpwnam(runner["user"]).pw_gid
        for work in sorted(pathlib.Path(runner["home"]).glob("_work*")):
            if work.is_dir() and not work.is_symlink():
                yield work, group


def set_aside(path):
    """Room on the disk for the new login, taken before the old one is spent, so a disk that fills meanwhile can't lose it."""
    place = path.with_name(path.name + ".next")
    with os.fdopen(os.open(place, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(b" " * ROOM)
        f.flush()
        os.fsync(f.fileno())
    return place


def keep(place, path, login):
    """The new login written over that room (spaces after JSON are still JSON), then put in the old one's place."""
    data = json.dumps(login).encode()
    with os.fdopen(os.open(place, os.O_WRONLY), "wb") as f:
        f.write(data.ljust(ROOM))
        f.flush()
        os.fsync(f.fileno())
    os.replace(place, path)


def deliver(config, login):
    """The access token to every runner: (how many got it, why any didn't). One that can't take it costs only itself."""
    n, failed = 0, []
    for work, group in works(config):
        place = work / DIRECTORY
        try:
            place.mkdir(mode=0o750, exist_ok=True)
            if os.geteuid() == 0:
                os.chown(place, 0, group)
            os.chmod(place, 0o750)
            write(place / "token.json", {"access_token": login["access_token"], "expires_at": login["expires_at"]}, 0o640, group)
            n += 1
        except OSError as e:
            failed.append(f"{work}: {e}")
    return n, failed


def take_away(config):
    for work, _ in works(config):
        (work / DIRECTORY / "token.json").unlink(missing_ok=True)


def renew(config, now=None):
    """One pass: (exit code, what to say)."""
    now = time.time() if now is None else now
    path = pathlib.Path(config["login"])
    recover(path)
    if not path.exists():
        return 1, "no ChatGPT sign-in here yet: run review_sign_in.py on a computer with a browser, then setup-review-login.sh"
    login = json.loads(path.read_text())
    if login.get("ended"):
        take_away(config)
        return 1, f"the ChatGPT sign-in has ended ({login['ended']}): sign in again"
    said, code = "", 0
    if now >= login["renew_at"]:
        try:
            place = set_aside(path)
            login = renewed(login, now)
            keep(place, path, login)
            said = f"renewed, until {time.strftime('%H:%M', time.localtime(login['expires_at']))}"
        except Ended as e:
            write(path, {**login, "ended": str(e)}, 0o600)
            take_away(config)
            return 1, f"the ChatGPT sign-in has ended ({e}): sign in again"
        except (OSError, ValueError, KeyError, TypeError) as e:
            said, code = f"couldn't renew it, and will try again: {e}", 1
    if login["expires_at"] <= now:
        take_away(config)
        return 1, said or "the token has ended"
    n, failed = deliver(config, login)
    if failed:
        return 1, "; ".join(filter(None, [said, "couldn't leave the token for " + ", ".join(failed)]))
    if not n:
        return 1, "no runner has a work directory yet, so no job can read the token"
    return code, said


def main(argv):
    if len(argv) != 2 or argv[0] not in ("renew", "import"):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    config = json.loads(pathlib.Path(argv[1]).read_text())
    with open(config["login"] + ".lock", "w") as lock:
        # One at a time: two renewals of one login would end it.
        fcntl.flock(lock, fcntl.LOCK_EX)
        if argv[0] == "import":
            # Only that: a renewal here could spend the login and then fail, and importing the same file again would put
            # the spent one back.
            try:
                path = pathlib.Path(config["login"])
                new = tidy(json.load(sys.stdin))
                path.with_name(path.name + ".next").unlink(missing_ok=True)  # an earlier login's, never put over this one
                write(path, new, 0o600)
            except (ValueError, AttributeError, OSError) as e:
                print(f"ERROR: {e}", file=sys.stderr)
                return 1
            print("The sign-in is imported.")
            return 0
        code, said = renew(config)
    if said:
        print(said, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
