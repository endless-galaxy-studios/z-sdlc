"""Tests for host/review_login.py and host/review_sign_in.py (process/factory.md § The external review): one ChatGPT login,
renewed in one place, and a current token for each runner's jobs."""

import http.server
import importlib.util
import io
import json
import os
import pathlib
import pwd
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HOST = pathlib.Path(__file__).resolve().parents[1] / "host"


def load(name):
    spec = importlib.util.spec_from_file_location(name, HOST / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


login = load("review_login")
sign_in = load("review_sign_in")


class OpenAI:
    """A stand-in token endpoint: each renewing token works once."""

    def __init__(self):
        self.live, self.n, self.fail, me = "r-0", 0, None, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                me.form = form
                if me.fail:
                    code, body = me.fail
                elif form["refresh_token"] != me.live:
                    code, body = 400, {"error": {"code": "refresh_token_reused"}}
                else:
                    me.n += 1
                    me.live = f"r-{me.n}"
                    code, body = 200, {"access_token": f"a-{me.n}", "refresh_token": me.live, "expires_in": 3600,
                                       "earliest_refresh_at": int(time.time()) + 3240}
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())
        self.http = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/token"

    def close(self):
        self.http.shutdown(), self.http.server_close()


class Host(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.works = [self.root / p for p in ("runner/_work", "runner/_work-2", "planner/_work-1")]
        for w in self.works:
            w.mkdir(parents=True)
        (self.root / "runner/actions-runner").mkdir()
        me = pwd.getpwuid(os.getuid()).pw_name
        self.config = {"login": str(self.root / "login.json"), "runners": [{"user": me, "home": str(self.root / h)} for h in ("runner", "planner")]}
        (self.root / "config.json").write_text(json.dumps(self.config))
        self.openai = OpenAI()
        self.addCleanup(self.openai.close)
        p = mock.patch.object(login, "TOKEN_URL", self.openai.url)
        p.start(), self.addCleanup(p.stop)

    def run_it(self, command, given=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(json.dumps(given))):
            code = login.main([command, str(self.root / "config.json")])
        return code, out.getvalue() + err.getvalue()

    def saved(self, age=0):
        now = int(time.time()) - age
        return {"client_id": "oaiapp_1", "refresh_token": "r-0", "access_token": "a-0", "expires_in": 3600, "saved_at": now,
                "earliest_refresh_at": now + 3240, "id_token": "who", "subject": "me"}

    def tokens(self):
        return [json.loads(p.read_text())["access_token"] if (p := w / "_factory-review/token.json").is_file() else None for w in self.works]

    def test_an_import_reaches_every_runner_and_keeps_only_what_renewing_needs(self):
        code, said = self.run_it("import", self.saved())
        self.assertEqual((code, said), (0, "The sign-in is imported.\n"))
        self.assertEqual((self.tokens(), self.run_it("renew")), ([None] * 3, (0, "")))
        self.assertEqual(self.tokens(), ["a-0"] * 3)
        kept = pathlib.Path(self.config["login"])
        self.assertEqual((oct(kept.stat().st_mode & 0o777), set(json.loads(kept.read_text()))),
                         ("0o600", {"client_id", "refresh_token", "access_token", "expires_at", "renew_at"}))
        given = self.works[0] / "_factory-review/token.json"
        self.assertEqual((oct(given.stat().st_mode & 0o777), set(json.loads(given.read_text()))), ("0o640", {"access_token", "expires_at"}))
        self.assertEqual(self.openai.n, 0, "nothing to renew yet")

    def test_it_renews_once_its_allowed_and_not_before(self):
        self.run_it("import", self.saved(age=3000))
        self.assertEqual((self.run_it("renew"), self.openai.n), ((0, ""), 0))
        self.run_it("import", self.saved(age=3300))
        self.assertEqual(self.openai.n, 0, "an import never spends the login")
        self.assertEqual(self.run_it("renew")[0], 0)
        self.assertEqual((self.openai.n, self.tokens()), (1, ["a-1"] * 3))
        self.assertEqual((self.openai.form["client_id"], self.openai.form["resource"]), ("oaiapp_1", login.RESOURCE))
        self.assertEqual(self.run_it("renew"), (0, ""), "the new one is good for most of an hour")
        held = json.loads(pathlib.Path(self.config["login"]).read_text())
        self.assertEqual(held["refresh_token"], "r-1", "the spent one is replaced")
        code, _ = login.renew(self.config, held["renew_at"] + 1)
        self.assertEqual((code, self.openai.n, self.tokens()[0]), (0, 2, "a-2"))

    def test_a_disk_that_wont_save_never_spends_the_login(self):
        self.run_it("import", self.saved(age=3300))
        with mock.patch.object(login, "set_aside", side_effect=OSError("disk full")):
            code, said = login.renew(self.config)
        self.assertEqual((code, said.split(";")[0], self.openai.n), (1, "couldn't renew it, and will try again: disk full", 0))
        kept, sizes = pathlib.Path(self.config["login"]), []
        real = login.renewed

        def renewed(*args):
            sizes.append(kept.with_name("login.json.next").stat().st_size)
            return real(*args)
        # A disk that fills while OpenAI answers: the room was taken before, and nothing else needs to grow.
        with mock.patch.object(login, "renewed", renewed), mock.patch.object(login, "write", side_effect=OSError("disk full")):
            login.renew(self.config)
        self.assertEqual((json.loads(kept.read_text())["refresh_token"], kept.stat().st_size, sizes), ("r-1", login.ROOM, [login.ROOM]))
        self.assertEqual(oct(kept.stat().st_mode & 0o777), "0o600")
        self.assertEqual((self.run_it("renew")[0], self.tokens()), (0, ["a-1"] * 3), "and the runners get it next time")

    def test_a_renewed_login_that_never_got_into_place_is_put_there(self):
        self.run_it("import", self.saved(age=3300))
        kept, real = pathlib.Path(self.config["login"]), os.replace

        def replace(a, b):
            if str(a).endswith(".next"):
                raise OSError("no")
            return real(a, b)
        with mock.patch.object(login.os, "replace", replace):
            self.assertEqual(self.run_it("renew")[0], 1)
        self.assertEqual((json.loads(kept.read_text())["refresh_token"], self.openai.n), ("r-0", 1), "spent, and still in place")
        self.assertEqual((self.run_it("renew")[0], self.tokens(), self.openai.n), (0, ["a-1"] * 3, 1))
        self.assertEqual(json.loads(kept.read_text())["refresh_token"], "r-1")
        kept.with_name("login.json.next").write_text(kept.read_text().replace("r-1", "r-old"))
        self.run_it("import", self.saved()), self.run_it("renew")
        self.assertEqual(json.loads(kept.read_text())["refresh_token"], "r-0", "never over a newer sign-in")

    def test_a_failure_that_may_pass_keeps_the_token_there_is(self):
        self.run_it("import", self.saved()), self.run_it("renew")
        self.openai.fail = (503, {"detail": "later"})
        code, said = login.renew(self.config, time.time() + 3300)
        self.assertEqual((code, said, self.tokens()[0]), (1, "couldn't renew it, and will try again: HTTP 503", "a-0"))
        self.assertEqual(login.renew(self.config, time.time() + 4000)[0], 1)
        self.assertEqual(self.tokens(), [None] * 3, "one that has ended goes")
        self.openai.fail = None
        self.assertEqual((login.renew(self.config, time.time() + 4000)[0], self.tokens()[0]), (0, "a-1"))

    def test_one_runner_that_cant_take_it_costs_only_itself(self):
        self.run_it("import", self.saved())
        (self.works[1] / "_factory-review").write_text("in the way")
        code, said = self.run_it("renew")
        self.assertEqual((code, self.tokens()), (1, ["a-0", None, "a-0"]))
        self.assertIn("couldn't leave the token for", said)

    def test_a_login_openai_ended_says_so_until_the_next_one(self):
        self.run_it("import", self.saved()), self.run_it("renew")
        self.openai.live = "r-other"
        code, said = login.renew(self.config, time.time() + 3300)
        self.assertEqual((code, said), (1, "the ChatGPT sign-in has ended (refresh_token_reused): sign in again"))
        self.assertEqual(self.tokens(), [None] * 3)
        self.openai.live = "r-0"
        self.assertEqual(login.renew(self.config)[0], 1, "it isn't tried again")
        self.assertEqual(self.openai.n, 0)
        self.run_it("import", self.saved()), self.run_it("renew")
        self.assertEqual(self.tokens(), ["a-0"] * 3)

    def test_no_login_yet_and_one_thats_no_login(self):
        self.assertEqual(self.run_it("renew")[0], 1)
        for bad in ({}, {**self.saved(), "refresh_token": ""}, {**self.saved(), "expires_in": None}, [], None):
            code, said = self.run_it("import", bad)
            self.assertEqual((code, said.startswith("ERROR:")), (1, True), bad)
        self.assertFalse(pathlib.Path(self.config["login"]).exists())

    def test_no_token_is_ever_printed(self):
        said = "".join(self.run_it(*a)[1] for a in (("import", self.saved(age=3300)), ("renew",)))
        for token in ("a-0", "a-1", "r-0", "r-1"):
            self.assertNotIn(token, said)


class SignIn(unittest.TestCase):
    def test_moved_takes_the_tokens_and_keeps_the_registration(self):
        with tempfile.TemporaryDirectory() as d:
            store = pathlib.Path(d, "plan.json")
            store.write_text(json.dumps({"client_id": "oaiapp_1", "ext_agent_host_id": "urn:uuid:1", "refresh_token": "r", "access_token": "a", "id_token": "i"}))
            with mock.patch.object(sign_in, "STORE", store), mock.patch("sys.argv", ["x", "--moved"]), redirect_stdout(io.StringIO()):
                self.assertEqual(sign_in.main(), 0)
            self.assertEqual(json.loads(store.read_text()), {"client_id": "oaiapp_1", "ext_agent_host_id": "urn:uuid:1"})
            self.assertEqual(oct(store.stat().st_mode & 0o777), "0o600")

    def test_setup_is_bash_and_wants_root(self):
        script = HOST / "setup-review-login.sh"
        subprocess.run(["bash", "-n", str(script)], check=True)
        if os.geteuid() != 0:
            r = subprocess.run(["bash", str(script)], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stderr), (1, "ERROR: run as root\n"))


if __name__ == "__main__":
    unittest.main()
