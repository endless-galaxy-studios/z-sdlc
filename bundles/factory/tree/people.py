"""Who counts as CD: the one rule every factory trigger and context uses.

Usage: python3 -I people.py is-cd --login <login> --type <User|Bot|...>
       python3 -I people.py is-cd --login <login>
           exit 0: CD; 1: not CD; 2: the check itself failed (never read as "not CD"). With a login alone (a
           dispatch's requester, which carries no type), the user's type is looked up first; no such user is a
           plain no.
       python3 -I people.py annotate < items.json > annotated.json
           a JSON array of REST items (comments, reviews), each with `user` ({login, type}); each comes back with
           "cd": true or false. Exit 2 when a check failed: CD's words are never dropped silently.
Environment: GH_TOKEN (a read token), GH_REPO or GITHUB_REPOSITORY.

The rule: a reply (or a label) is CD's when its author is a person (`type` "User") whom the repository's collaborator
permission API says can push: admin, maintain or write. Who counts is who the repository's permissions let push:
one person's own organization, or the people an organization gives write. Never `author_association`: the workflow token can't see private organization membership, so a private member's
comments read as CONTRIBUTOR, and any collaborator's would count as CD's. The permission call is the one
revise_gate.sh and factory-release.yml already make with github.token. A 404 means not a collaborator: a plain no.
"""

import json
import os
import re
import subprocess
import sys


PUSH = frozenset({"admin", "maintain", "write"})
# A GitHub login (an Enterprise Managed User's has an underscore; an App's bot user ends in [bot]): anything else
# is no one, and never goes into an API path.
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}(?:\[bot\])?")


class Unknown(Exception):
    """The permission check failed: whether this is CD isn't known."""


class People:
    def __init__(self, permission):
        """permission(login) -> the permission name, or None for a 404 (not a collaborator); raises Unknown."""
        self.permission = permission
        self._seen = {}

    def is_cd(self, user):
        """Whether user ({login, type}) is CD. Raises Unknown when the permission check failed."""
        if not isinstance(user, dict) or user.get("type") != "User":
            return False
        login = user.get("login")
        if not isinstance(login, str) or not LOGIN.fullmatch(login):
            return False
        if login not in self._seen:
            self._seen[login] = self.permission(login) in PUSH
        return self._seen[login]


def gh_permission(repo):
    def permission(login):
        r = subprocess.run(["gh", "api", f"repos/{repo}/collaborators/{login}/permission", "--jq", ".permission"],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.strip() or None
        if "HTTP 404" in r.stderr:
            return None
        raise Unknown(f"the permission check for {login} failed: {r.stderr.strip()[:200]}")
    return permission


def gh_user(login):
    """The user named login, as {login, type}; None when there's no such user. Raises Unknown when the lookup
    failed."""
    if not LOGIN.fullmatch(login):
        return None
    r = subprocess.run(["gh", "api", f"users/{login}", "--jq", "[.login, .type] | @tsv"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        if "HTTP 404" in r.stderr:
            return None
        raise Unknown(f"looking up {login} failed: {r.stderr.strip()[:200]}")
    fields = r.stdout.strip().split("\t")
    if len(fields) != 2 or not all(fields):
        raise Unknown(f"looking up {login} gave {r.stdout.strip()[:100]!r}")
    return {"login": fields[0], "type": fields[1]}


def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    if argv[:1] == ["is-cd"]:
        args = dict(zip(argv[1::2], argv[2::2]))
        if len(argv) % 2 == 0 or not set(args) <= {"--login", "--type"} or "--login" not in args:
            print(__doc__.split("\n\n")[1], file=sys.stderr)
            return 2
        # An event's sender comes with its type; a dispatch's requester is a login alone, so its type is looked up.
        lookup = "--type" not in args
        user = {"login": args["--login"], "type": args.get("--type")}
    elif argv == ["annotate"]:
        try:
            items = json.load(sys.stdin)
        except ValueError as e:
            print(f"::error::people.py annotate: the items aren't JSON ({e})", file=sys.stderr)
            return 2
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            print("::error::people.py annotate: the items must be a JSON array of objects", file=sys.stderr)
            return 2
    else:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    if "/" not in repo:
        print("::error::people.py: no repository (GH_REPO or GITHUB_REPOSITORY)", file=sys.stderr)
        return 2
    try:
        people = People(gh_permission(repo))
        if argv[0] == "is-cd":
            if lookup:
                user = gh_user(user["login"])
            return 0 if people.is_cd(user) else 1
        print(json.dumps([{**item, "cd": people.is_cd(item.get("user"))} for item in items]))
        return 0
    except (Unknown, ValueError, OSError) as e:
        print(f"::error::people.py: {e}; whether this is CD isn't known, so nothing goes on as if it weren't", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
