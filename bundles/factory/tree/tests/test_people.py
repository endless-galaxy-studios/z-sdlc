"""Tests for people.py: who counts as CD. The repository's permission check (admin, maintain or write), or the App CD's
sessions work as; no other bot; never author_association; a failed check is never read as "not CD"."""

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import people  # noqa: E402
from test_revise_gate import FAKE_GH  # noqa: E402

CD = {"login": "cd", "type": "User"}


def perms(table):
    calls = []

    def permission(login):
        calls.append(login)
        value = table.get(login)
        if isinstance(value, Exception):
            raise value
        return value
    return permission, calls


class Rule(unittest.TestCase):
    def test_the_permission_check_when_no_id_is_set(self):
        permission, calls = perms({"cd": "admin", "m": "maintain", "w": "write", "t": "triage", "r": "read"})
        p = people.People(permission)
        for login, want in (("cd", True), ("m", True), ("w", True), ("t", False), ("r", False), ("nobody", False)):
            with self.subTest(login=login):
                self.assertEqual(p.is_cd({"login": login, "type": "User"}), want)
        p.is_cd(CD)
        self.assertEqual(calls.count("cd"), 1, "one check a login")

    def test_a_private_member_counts(self):
        # The workflow token reads a private organization member's comments as CONTRIBUTOR; the permission API
        # doesn't care.
        permission, _ = perms({"cd": "admin"})
        self.assertTrue(people.People(permission).is_cd({**CD, "author_association": "CONTRIBUTOR"}))

    def test_no_bot_without_the_setting(self):
        permission, _ = perms({"app[bot]": "admin"})
        p = people.People(permission, sessions="")
        self.assertFalse(p.is_cd({"login": "app[bot]", "type": "Bot"}))
        self.assertFalse(p.is_session({"login": "app[bot]", "type": "Bot"}))
        sessions = people.People(lambda login: "admin", "Sessions[bot]")
        for user, want in (({"login": "sessions[bot]", "type": "Bot"}, True), ({"login": "sessions[bot]", "type": "User"}, False),
                           (CD, False), (None, False), ({"type": "Bot"}, False)):
            self.assertEqual(sessions.is_session(user), want)
        self.assertFalse(p.is_cd({"login": "", "type": "Bot"}))
        self.assertFalse(p.is_cd(None))
        self.assertFalse(p.is_cd({"login": "cd"}), "no type: not a person")

    def test_the_sessions_app_is_cd_and_no_other_bot(self):
        permission, calls = perms({})
        p = people.People(permission, sessions="acme-agent-sessions[bot]")
        for login, kind, want in (("acme-agent-sessions[bot]", "Bot", True), ("Acme-Agent-Sessions[bot]", "Bot", True),
                                  ("acme-factory[bot]", "Bot", False), ("acme-agent-sessions", "Bot", False),
                                  ("acme-agent-sessions[bot]", "User", False), (None, "Bot", False)):
            with self.subTest(login=login, kind=kind):
                self.assertEqual(p.is_cd({"login": login, "type": kind}), want)
        self.assertEqual(calls, ["acme-agent-sessions[bot]"], "a bot's is no permission check")

    def test_the_sessions_app_is_factory_jsons(self):
        for found, want in (({}, ""), ({"sessions": {}}, ""), ({"sessions": {"login": "s[bot]"}}, "s[bot]")):
            with self.subTest(found=found), mock.patch.object(people.settings, "load", return_value=found):
                self.assertEqual(people.sessions_login(), want)
        # Never the wrong one quietly: a person's login there would make every bot of that name CD.
        for wrong in ("cd", ["s[bot]"], "a/b[bot]"):
            found = {"sessions": {"login": wrong}}
            with self.subTest(wrong=wrong), mock.patch.object(people.settings, "load", return_value=found):
                with self.assertRaises(ValueError):
                    people.sessions_login()

    def test_a_failed_check_is_not_a_no(self):
        permission, _ = perms({"cd": people.Unknown("HTTP 502")})
        with self.assertRaises(people.Unknown):
            people.People(permission).is_cd(CD)



class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.fixture = root / "fixture.json"
        self.fixture.write_text(json.dumps({"repos/o/r/collaborators/cd/permission": {"permission": "admin"},
                                            "repos/o/r/collaborators/r/permission": {"permission": "read"},
                                            "users/cd": CD, "users/r": {"id": 43, "login": "r", "type": "User"},
                                            "users/app[bot]": {"id": 5, "login": "app[bot]", "type": "Bot"}}))
        (root / "gh.log").write_text("")
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH_FIXTURE": str(self.fixture),
                    "FAKE_GH_LOG": str(root / "gh.log"), "GH_REPO": "o/r"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_people(self, *args, stdin=None):
        return subprocess.run([sys.executable, "-I", str(FACTORY / "people.py"), *args], input=stdin, env=self.env,
                              capture_output=True, text=True)

    def test_is_cd(self):
        # An event's sender: its login and type, as the event gives them; no user lookup.
        self.assertEqual(self.run_people("is-cd", "--login", "cd", "--type", "User").returncode, 0)
        self.assertEqual(self.run_people("is-cd", "--login", "r", "--type", "User").returncode, 1)
        self.assertEqual(self.run_people("is-cd", "--login", "stranger", "--type", "User").returncode, 1, "a 404: no")
        self.assertEqual(self.run_people("is-cd", "--login", "cd", "--type", "Bot").returncode, 1)
        # This repository's own settings: its sessions App is CD, its factory App never is.
        own = people.settings.load()
        sessions = (own.get("sessions") or {}).get("login")
        if sessions:
            self.assertEqual(self.run_people("is-cd", "--login", sessions, "--type", "Bot").returncode, 0)
        self.assertEqual(self.run_people("is-cd", "--login", own["app"]["login"], "--type", "Bot").returncode, 1)

    def test_a_login_alone_is_looked_up(self):
        # A dispatch's requester (revise, the gate retry) is a login: its type comes from the users API.
        self.assertEqual(self.run_people("is-cd", "--login", "cd").returncode, 0)
        self.assertEqual(self.run_people("is-cd", "--login", "r").returncode, 1)
        self.assertEqual(self.run_people("is-cd", "--login", "nobody").returncode, 1, "no such user: a plain no")
        self.assertEqual(self.run_people("is-cd", "--login", "app[bot]").returncode, 1, "a bot, whatever it may do")
        self.assertTrue(people.LOGIN.fullmatch("cd_shortcode"), "an Enterprise Managed User's login")
        self.assertEqual(pathlib.Path(self.env["FAKE_GH_LOG"]).read_text(), "", "nothing written")

    def test_a_login_that_isnt_one_is_no_one(self):
        # Never put into an API path: refused before any call.
        self.fixture.write_text("not json")  # any call would fail, and exit 2
        for login in ("../orgs/o", "a/b", "-x", "_x", "", "a" * 40, "cd?x=1"):
            with self.subTest(login=login):
                self.assertEqual(self.run_people("is-cd", "--login", login).returncode, 1)
                self.assertEqual(self.run_people("is-cd", "--login", login, "--type", "User").returncode, 1)

    def test_a_failed_lookup_exits_2(self):
        data = json.loads(self.fixture.read_text())
        data["users/cd"] = "not a user"
        self.fixture.write_text(json.dumps(data))
        r = self.run_people("is-cd", "--login", "cd")
        self.assertEqual(r.returncode, 2)
        self.assertIn("looking up cd gave", r.stderr)

    def test_a_failed_check_exits_2(self):
        self.fixture.write_text("not json")  # the fake gh fails on every call, as an API error would
        r = self.run_people("is-cd", "--login", "cd", "--type", "User")
        self.assertEqual(r.returncode, 2)
        self.assertIn("isn't known", r.stderr)

    def test_annotate(self):
        items = [{"id": 1, "user": CD, "body": "a"}, {"id": 2, "user": {"login": "r", "type": "User"}},
                 {"id": 3, "user": {"login": "app[bot]", "type": "Bot"}}]
        r = self.run_people("annotate", stdin=json.dumps(items))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([(i["id"], i["cd"]) for i in json.loads(r.stdout)], [(1, True), (2, False), (3, False)])
        self.assertEqual(json.loads(r.stdout)[0]["body"], "a")

    def test_annotate_fails_rather_than_drop(self):
        self.fixture.write_text("not json")
        r = self.run_people("annotate", stdin=json.dumps([{"user": CD}]))
        self.assertEqual((r.returncode, r.stdout, r.stderr.startswith("::error::")), (2, "", True))

    def test_usage(self):
        for args, stdin in ((["is-cd"], None), (["is-cd", "--type", "User"], None), (["who"], None),
                            (["is-cd", "--id", "1", "--login", "cd"], None),
                            (["annotate"], "{}"), (["annotate"], "nope")):
            with self.subTest(args=args):
                self.assertEqual(self.run_people(*args, stdin=stdin).returncode, 2)



@unittest.skipUnless(importlib.util.find_spec("yaml"), "needs PyYAML")
class ResumeStep(unittest.TestCase):
    """Resume's check, run as GitHub runs a step (bash -e): a reply that isn't CD's ends the job quietly, and only a
    failed check, or a claim that isn't a comment's ID, fails it (which posts the failure report)."""

    def test_each_answer(self):
        import yaml
        workflow = yaml.safe_load((FACTORY.parent / "workflows" / "factory-resume.yml").read_text())
        script = [s for s in workflow["jobs"]["resume"]["steps"] if s.get("id") == "cd"][0]["run"]
        for code, want, claim in ((0, (0, "cd=true"), "901"), (1, (0, "cd=false"), "901"), (2, (1, ""), "901"),
                                  (0, (1, ""), "901 x")):
            with self.subTest(code=code, claim=claim), tempfile.TemporaryDirectory() as tmp:
                d = pathlib.Path(tmp)
                (d / "python3").write_text(f"#!/bin/bash\nexit {code}\n")
                (d / "python3").chmod(0o755)
                (d / "out").write_text("")
                env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(d / "out"),
                       "GITHUB_STEP_SUMMARY": os.devnull, "AUTHOR": "a", "CLAIM": claim, "ISSUE_NUMBER": "7"}
                r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], env=env,
                                   capture_output=True, text=True)
                self.assertEqual((r.returncode, (d / "out").read_text().strip()), want, r.stderr)


class NoAuthorAssociation(unittest.TestCase):
    def test_no_trigger_or_filter_decides_by_it(self):
        # It was the rule in three places: resume's condition, revise's requests and implement's report-back.
        pattern = re.compile(r'IN\(\\?"OWNER"|\["OWNER"')
        for path in [*FACTORY.glob("templates/*.yml"), *FACTORY.glob("*.sh"), *FACTORY.glob("*.py")]:
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(), pattern)

    def test_no_skill_reads_cd_by_role(self):
        # The skills read CD's comments by the context's `cd` flag, which the context no longer pairs with a role.
        skills = FACTORY.parents[1] / ".claude" / "skills"
        for name in ("sdlc-triage", "sdlc-implement", "sdlc-reproduce", "sdlc-revise", "sdlc-reply"):
            path = skills / name / "SKILL.md"
            if path.is_file():
                with self.subTest(skill=name):
                    text = path.read_text()
                    self.assertNotRegex(text, r"OWNER, MEMBER or COLLABORATOR|author_association|authorAssociation")


if __name__ == "__main__":
    unittest.main()
