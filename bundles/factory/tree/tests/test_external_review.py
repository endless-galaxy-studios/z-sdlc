"""Tests for external_review.py: the rule and who it applies to, what a review reads and never sends, the provider's
failures, the server Claude Code talks to, the PR's words, and the steps the stage templates run it in."""

import http.server
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import ci_result  # noqa: E402
import external_review as er  # noqa: E402
import implement_guard as guard  # noqa: E402
import render  # noqa: E402
import resolve_notice  # noqa: E402
import settings as factory_settings  # noqa: E402

try:
    import workflow_policy as policy
    import yaml
except ImportError:
    policy = yaml = None

RULES = guard.focus_rules({"review": {"focus": [
    {"name": "Money", "why": "a wrong number is a wrong trade", "tier": "high", "paths": ["/api/fees.py"]},
    {"name": "Setting", "why": "production has to have it", "tier": "medium", "added": "getenv"}]}})


def git(*args, cwd=None):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Provider:
    """A stand-in provider: what it lists, what it answers, and every request it got."""

    def __init__(self, answer="NO FINDINGS", listed=("best-1", "small-1"), fail=(), wait=0, stream=True, plan=False, ends="response.completed"):
        self.answer, self.listed, self.fail, self.wait, self.stream = answer, listed, list(fail), wait, stream
        self.prompts, self.bodies, self.keys, self.paths, self.posted, me = [], [], [], [], [], self
        self.plan, self.ends, self.words = plan, ends, '{"error": "the provider\'s own words"}'

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def out(self, code, text, kind="application/json", **headers):
                self.send_response(code)
                for k, v in {**({"Content-Type": kind} if kind else {}), "Content-Length": str(len(text.encode())), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(text.encode())

            def do_GET(self):
                me.keys.append(self.headers["Authorization"])
                if me.plan:
                    return self.out(200, json.dumps({"models": [{"slug": m, "visibility": "list", "description": f"About {m}"}
                                                                for m in me.listed] + [{"slug": "x", "visibility": "hide"}]}))
                self.out(200, json.dumps({"data": [{"id": m} for m in me.listed]})) if me.listed is not None \
                    else self.out(404, "{}")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.posted.append(self.headers["Authorization"])
                me.bodies.append(body)
                me.prompts.append((body.get("messages") or body["input"])[0]["content"])
                me.paths.append(self.path)
                if me.fail:
                    code = me.fail.pop(0)
                    return self.out(code, me.words, Location="https://elsewhere.invalid/")
                time.sleep(me.wait)
                usage = {"prompt_tokens": 1200, "completion_tokens": 34}
                if not me.stream:
                    return self.out(200, json.dumps({"choices": [{"message": {"content": me.answer}}], "usage": usage}))
                if me.plan:
                    last = {"type": me.ends, "response": {"usage": {"input_tokens": 1200, "output_tokens": 34},
                                                          "error": {"code": "subscription_sharing_usage_limit_exceeded"}}}
                    events = [{"type": "response.created", "response": {}}, {"type": "response.output_text.delta", "delta": me.answer}, last]
                    # As OpenAI's plan route answers: a stream, with no Content-Type to say so.
                    return self.out(200, "\n" + "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events), None)
                events = [{"choices": [{"delta": {"content": c}}]} for c in re.findall(r"(?s).{1,9}", me.answer)]
                events += [{"choices": [{"delta": {}, "finish_reason": "stop"}]}, {"choices": [], "usage": usage}]
                self.out(200, "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n",
                         "text/event-stream")
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"

    def close(self):
        self.http.shutdown(), self.http.server_close()


class Run(unittest.TestCase):
    """A checkout with one commit on main and a run's work on top, and a reviewer set up for it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.repo, self.dir = self.root / "repo", self.root / "external-review"
        self.repo.mkdir(), self.dir.mkdir()
        (self.dir / "key").write_text("the-key")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        git("init", "-q", "-b", "main")
        self.write("api/fees.py", "RATE = 1\n"), self.write("app.py", "print('hello')\n")
        self.base = self.commit("start")
        for name, value in (("RETRY_AFTER", 0.01), ("rated", lambda cfg, whole, head: self.by_rules)):
            p = mock.patch.object(er, name, value)
            p.start(), self.addCleanup(p.stop)
        self.by_rules = ""

    def write(self, path, text):
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, message):
        git("add", "-A"), git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    def cfg(self, provider=None, **over):
        return {"kind": "code", "document": False, "from": self.base, "whole": self.base, "workspace": str(self.repo),
                "spec": False, "main": "", "sign_in": "key",
                "token_file": str(self.root / "_factory-review/token.json"),
                "url": provider.url if provider else "https://api.example.com/v1", "model": "", "effort": "xhigh",
                "minutes": 30, "triaged": "moderate", "pr_risk": "", "plan": "", "pr_body": "", "asked": "", "blocked": "",
                "agent_minutes": 240, "dir": str(self.dir),
                "issue": {"number": 7, "title": "Fees", "body": "The fee is wrong", "comments": []}, **over}

    def reviewer(self, provider=None, **over):
        r = er.Reviewer(self.cfg(provider, **over))
        self.addCleanup(lambda: provider and provider.close())
        return r


class Rule(unittest.TestCase):
    def test_high_risk_with_moderate_or_heavy_effort_or_all_rounds_used(self):
        for risk, effort, rounds, needed in (
                ("high", "moderate", 1, True), ("high", "heavy", 1, True), ("high", "", 1, True), ("high", "light", 1, False),
                ("medium", "heavy", 2, False), ("low", "light", 3, True), ("medium", "", 2, False), ("", "", 3, True)):
            self.assertEqual(bool(er.rule(risk, effort, rounds)), needed, (risk, effort, rounds))
        self.assertIn("no effort", er.rule("high", "", 1))

    def test_the_pr_bodys_and_a_documents_risk_line(self):
        self.assertEqual(er.risk_line("## Risk\n\n**High** by the project's review rules (Money); the agent rated it **Low**"),
                         "high")
        self.assertEqual(er.risk_line("### Risk\n**Medium**: a schema change\n### Review focus\nhigh"), "medium")
        self.assertEqual(er.risk_line("## Risk\n\n## Review focus\nhigh"), "")
        self.assertEqual(er.risk_line("## Risks\nhigh"), "")
        self.assertEqual(er.risk_line(None), "")
        self.assertEqual(er.risk_line("## Risk\r\n\r\n**High**: money\r\n\r\n## Review focus\r\nlow"), "high", "as a browser saves it")

    def test_the_effort_is_the_latest_triage_markers_the_factorys_own(self):
        def said(author, effort=None, body=None):
            marker = {"state": "ready-to-plan", "tier": "lite", "advisor": "none", **({"effort": effort} if effort else {})}
            return {"author": author, "body": body or f"<!-- factory-triage: {json.dumps(marker)} -->\nPlan it"}
        app = "z-factory[bot]"
        self.assertEqual(er.triaged_effort([said(app, "light"), said("z-factory", "heavy"), said("someone", "light")], app), "heavy")
        self.assertEqual(er.triaged_effort([said(app, "heavy"), said(app)], app), "", "a newer one that says none")
        self.assertEqual(er.triaged_effort([said(app, "enormous")], app), "")
        self.assertEqual(er.triaged_effort([said(app, body="quoted: <!-- factory-triage: {\"effort\": \"heavy\"} -->")], app), "")
        self.assertEqual(er.triaged_effort(None, app), "")

    def test_a_plans_files_and_the_rules_that_need_only_a_path(self):
        plan = "**Scope:** x\n**Files:**\n- `api/fees.py:12-40` the fee\n- `web/new.ts`\n\n**Agents:** `a/b.md`\n\nLike `other/c.py`"
        self.assertEqual(er.listed_paths(plan), ["api/fees.py", "web/new.ts"])
        self.assertEqual(er.listed_paths("see `api/fees.py`, `word`, `https://x/y` and `../z/a`"), ["api/fees.py"])
        self.assertEqual(er.listed_paths("**Files:** `Dockerfile` and `api/x.py`\n"), ["Dockerfile", "api/x.py"])
        self.assertEqual(er.path_tier(RULES, ["api/fees.py"]), "high")
        self.assertEqual(er.path_tier(RULES, ["web/new.ts"]), "", "a rule on lines says nothing of an unwritten change")


class Reviews(Run):
    def test_one_that_isnt_needed_sends_nothing(self):
        p = Provider()
        self.write("app.py", "print('bye')\n")
        said = self.reviewer(p).review("medium", 1)
        self.assertIn("No external review is needed", said)
        self.assertEqual((p.keys, p.bodies), ([], []))

    def test_the_rules_and_the_prs_own_risk_raise_the_agents(self):
        self.write("app.py", "print('bye')\n")
        self.by_rules = "high"
        self.assertIn("models page", self.reviewer(Provider()).review("low", 1))
        self.by_rules = ""
        self.assertIn("models page", self.reviewer(Provider(), pr_risk="high").review("low", 1))
        self.assertIn("No external review", self.reviewer(Provider(), pr_risk="high", triaged="light").review("high", 1))

    def test_it_asks_for_a_model_and_takes_only_one_the_provider_lists(self):
        p = Provider("critical | app.py:1 | it greets\nMINOR | app.py:1 | a nit")
        self.write("app.py", "print('bye')\n")
        r = self.reviewer(p)
        said = r.review("high", 1)
        self.assertIn("best-1, small-1", said)
        self.assertIn("doesn't list", r.review("high", 1, "best-0"))
        self.assertEqual(p.bodies, [], "neither is a review")
        said = r.review("high", 1, "best-1")
        self.assertIn("1. critical | app.py:1 | it greets\n2. minor | app.py:1 | a nit", said)
        self.assertEqual((p.bodies[0]["model"], p.bodies[0]["reasoning_effort"]), ("best-1", "xhigh"))
        self.assertEqual(p.keys[0], "Bearer the-key")
        saved = json.loads((self.dir / "record.json").read_text())
        self.assertEqual((saved["reviews"][0]["in"], saved["reviews"][0]["out"], len(saved["reviews"][0]["findings"])), (1200, 34, 2))

    def test_a_set_model_and_no_effort(self):
        p = Provider(stream=False)
        self.write("app.py", "print('bye')\n")
        self.assertIn("found nothing", self.reviewer(p, model="best-1", effort="").review("high", 1))
        self.assertNotIn("reasoning_effort", p.bodies[0])

    def test_a_model_the_provider_lists_and_then_refuses_isnt_the_end(self):
        self.write("app.py", "print('bye')\n")
        p = Provider(fail=[404])
        r = self.reviewer(p)
        said = r.review("high", 1, "best-1")
        self.assertIn("refused the model best-1", said)
        self.assertIn("It lists: small-1.", said)
        self.assertIn("or refused it", r.review("high", 1, "best-1"))
        self.assertIn("found nothing", r.review("high", 1, "small-1"))
        p = Provider(fail=[404] * 3, listed=("a", "b", "c", "d"))
        r = self.reviewer(p)
        r.review("high", 1, "a"), r.review("high", 1, "b")
        self.assertIn(er.REASONS["refused"], r.review("high", 1, "c"))

    def test_never_a_claude_model_whoever_serves_it(self):
        self.write("app.py", "print('bye')\n")
        p = Provider(listed=("anthropic/claude-opus", "best-1"))
        r = self.reviewer(p)
        said = r.review("high", 1, "anthropic/claude-opus")
        self.assertIn("another vendor's", said)
        self.assertIn("It lists: best-1.", said)
        self.assertEqual(p.bodies, [])

    def test_the_one_round_past_the_cap_is_the_last(self):
        p = Provider("major | app.py:1 | x")
        self.write("app.py", "print('bye')\n")
        r = self.reviewer(p, model="best-1")
        first = r.review("low", 3)
        self.assertIn("this earns exactly one more", first)
        self.assertIn("call this once more", first)
        self.write("app.py", "print('good')\n")
        second = r.review("low", 4)
        self.assertIn("fix nothing further", second)
        self.assertNotIn("have the fix reviewed", second)

    def test_the_fix_is_looked_at_even_when_it_took_the_risk_away(self):
        p = Provider("major | app.py:1 | raw SQL")
        self.write("app.py", "print('bye')\n")
        r = self.reviewer(p, model="best-1")
        self.by_rules = "high"
        r.review("medium", 1)
        self.by_rules = ""
        self.write("app.py", "print('good')\n")
        self.assertIn("The external review ran, because the risk is high", r.review("medium", 2))

    def test_a_model_refused_for_the_second_look_is_said(self):
        self.write("app.py", "print('bye')\n")
        p = Provider("major | app.py:1 | x", listed=("best-1",))
        r = self.reviewer(p)
        r.review("high", 1, "best-1")
        p.fail = [404]
        self.write("app.py", "print('good')\n")
        self.assertIn("None of the models it lists is left", r.review("high", 2))
        self.assertIn("None of the models it lists is left", r.review("high", 2, "other-1"), "never one it doesn't list")
        self.assertEqual(len(p.bodies), 2)
        data = er.judged(self.cfg(), json.loads((self.dir / "record.json").read_text()), {"status": "done"})
        self.assertIn(f"A second look, at the fixes, didn't run: {er.REASONS['refused']}", er.notice(json.dumps(data))[1])

    def test_a_provider_that_lists_no_models_still_reviews(self):
        self.write("app.py", "print('bye')\n")
        self.assertIn("found nothing", self.reviewer(Provider(listed=None)).review("high", 1, "any-1"))

    def test_the_second_reads_only_the_fix_and_there_is_no_third(self):
        p = Provider("major | app.py:1 | says bye")
        self.write("app.py", "print('bye')\n")
        r = self.reviewer(p, model="best-1")
        r.review("high", 3)
        self.assertIn("Nothing changed", r.review("high", 3))
        self.write("fix.py", "FIXED = 1\n")
        p.answer = "minor | fix.py:1 | unused"
        self.assertIn("2. minor | fix.py:1", r.review("high", 3))
        self.assertIn("+FIXED = 1", p.prompts[1])
        self.assertIn("1. major | app.py:1 | says bye", p.prompts[1])
        self.assertNotIn("print('bye')", p.prompts[1])
        self.write("fix.py", "FIXED = 2\n")
        self.assertIn("has had its 2", r.review("high", 3))
        self.assertEqual(len(p.bodies), 2)

    def test_an_answer_in_no_known_form_is_kept_whole(self):
        found = er.findings("The fee is wrong.\nIt rounds down.", 1)
        self.assertEqual(found, [{"n": 1, "severity": "major", "location": "not said",
                                  "finding": "The fee is wrong. It rounds down."}])
        self.assertEqual(er.findings("NO FINDINGS", 1), [])
        self.assertEqual([f["severity"] for f in er.findings("1. major | a:1 | x\n2) **minor** | b:1 | y", 1)], ["major", "minor"])
        self.assertEqual(er.findings("- **major** | a.py:1 | x | y", 4), [{"n": 4, "severity": "major", "location": "a.py:1",
                                                                          "finding": "x | y"}])


class Plan(Run):
    """OpenAI on a ChatGPT plan: its Responses API, with the token the runner host keeps current."""

    def setUp(self):
        super().setUp()
        self.write("app.py", "print('bye')\n")
        self.token(3000)
        p = mock.patch.multiple(er, TOKEN_WAIT=0.3)
        p.start(), self.addCleanup(p.stop)

    def token(self, lasts, value="tok-1"):
        place = self.root / "_factory-review"
        place.mkdir(exist_ok=True)
        (place / "token.json").write_text(json.dumps({"access_token": value, "expires_at": time.time() + lasts}))

    def test_a_review_on_the_plan(self):
        p = Provider("major | app.py:1 | says bye", listed=("best-1", "small-1"), plan=True)
        r = self.reviewer(p, sign_in="chatgpt")
        said = r.review("high", 1)
        self.assertIn("- best-1: About best-1\n- small-1: About small-1", said)
        self.assertNotIn("own models page", said, "the provider's list, read just now, is the lookup")
        self.assertNotIn("- x:", said)
        self.assertIn("1. major | app.py:1 | says bye", r.review("high", 1, "best-1"))
        body = p.bodies[0]
        self.assertEqual((p.paths, body["store"], body["stream"], body["reasoning"], body["model"]),
                         (["/v1/responses"], False, True, {"effort": "xhigh"}, "best-1"))
        self.assertEqual(set(body), {"model", "input", "store", "stream", "reasoning"}, "the plan's route refuses other fields")
        self.assertEqual(set(p.keys), {"Bearer tok-1"})
        whole = er.notice((self.dir / "record.json").read_text())[0]
        self.assertIn("Used 1,200 tokens in, 34 out, on the ChatGPT plan.", whole)

    def test_a_used_up_plan_and_a_cut_answer(self):
        self.assertIn(er.REASONS["quota"], self.reviewer(Provider(plan=True, ends="response.failed"), sign_in="chatgpt",
                                                         model="best-1").review("high", 1))
        p = Provider(plan=True, fail=[429])
        p.words = '{"error": {"code": "subscription_sharing_usage_limit_exceeded"}}'
        self.assertIn(er.REASONS["quota"], self.reviewer(p, sign_in="chatgpt", model="best-1").review("high", 1))
        self.assertEqual(len(p.bodies), 1, "a used-up plan isn't asked again")
        r = self.reviewer(Provider("minor | a:1 | x", plan=True, ends="response.incomplete"), sign_in="chatgpt", model="best-1")
        r.review("high", 1)
        self.assertTrue(r.record["reviews"][0]["cut"])
        r = self.reviewer(Provider("I am reading the fee code.", plan=True, ends="response.incomplete"), sign_in="chatgpt", model="best-1")
        self.assertIn(er.REASONS["no-answer"], r.review("high", 1), "a word on its way isn't a finding")

    def test_no_sign_in_an_ended_one_and_a_refused_one(self):
        self.token(-5)
        self.assertIn(er.REASONS["signed-out"], self.reviewer(Provider(plan=True), sign_in="chatgpt").review("high", 1))
        self.token(3000)
        p = Provider(plan=True, fail=[401])
        self.assertIn(er.REASONS["signed-out"], self.reviewer(p, sign_in="chatgpt", model="best-1").review("high", 1))
        p = Provider(plan=True, fail=[403])
        self.assertIn(er.REASONS["plan-refused"], self.reviewer(p, sign_in="chatgpt", model="best-1").review("high", 1))
        (self.root / "_factory-review/token.json").unlink()
        self.assertIn(er.REASONS["signed-out"], self.reviewer(Provider(plan=True), sign_in="chatgpt").review("high", 1))

    def test_the_token_is_read_again_for_each_request(self):
        p = Provider(plan=True, listed=("best-1", "small-1"), fail=[400])
        r, real = self.reviewer(p, sign_in="chatgpt"), er.models

        def models(*args):
            got = real(*args)
            self.token(3000, f"tok-{len(p.keys) + 1}")
            return got
        with mock.patch.object(er, "models", models):
            self.assertIn("refused the model best-1", r.review("high", 1, "best-1"))
        self.assertEqual((p.keys, p.posted), (["Bearer tok-1", "Bearer tok-2"], ["Bearer tok-2"]), "the one there now")
        p = Provider(plan=True, fail=[503])
        r = self.reviewer(p, sign_in="chatgpt", model="best-1")
        self.token(3000, "before")
        with mock.patch.object(er.time, "sleep", side_effect=lambda s: self.token(3000, "after")):
            r.review("high", 1)
        self.assertEqual(p.posted, ["Bearer before", "Bearer after"], "and for a second try")

    def test_smoke_says_it_in_the_plans_words(self):
        for status, code in ((401, "signed-out"), (403, "plan-refused")):
            self.assertEqual(er.worded(er.Failed("key-refused", f"HTTP {status}: x"), {"sign_in": "chatgpt"}).code, code)
        self.assertEqual(er.worded(er.Failed("key-refused", "HTTP 401: x"), {"sign_in": "key"}).code, "key-refused")

    def test_a_token_in_its_last_seconds_is_waited_out(self):
        self.token(5)
        ticks = []

        def tick():
            ticks.append(1)
            self.token(3000, "tok-2")
        self.assertEqual(er.credential(self.cfg(sign_in="chatgpt"), tick), "tok-2")
        self.assertEqual(len(ticks), 1)


class Rubric(unittest.TestCase):
    def test_a_documents_brief_is_left_out_of_every_review_but_a_resolutions(self):
        brief = "Approval Brief section is not under review"
        for kind, document, second, said in (("plan", True, False, True), ("spec", True, False, True), ("revise-doc", True, False, True),
                                             ("revise-doc", True, True, True), ("resolve", True, False, False),
                                             ("code", False, False, False), ("code", False, True, False)):
            self.assertEqual(brief in er.rubric(kind, document, second), said, (kind, second))

    def test_a_finding_names_who_or_what_gets_there(self):
        for kind, document, second in (("plan", True, False), ("code", False, False), ("code", False, True), ("resolve", False, False)):
            text = er.rubric(kind, document, second)
            self.assertIn("Each finding names who or what gets there", text)
            self.assertIn("a person who can send it input", text)
            self.assertIn("picked to break the code, is no finding at any severity", text)


class Payload(Run):
    def sent(self, **over):
        return er.payload(self.cfg(**over), over.get("from") or self.base, er.snapshot())

    def test_the_change_committed_or_not_with_what_it_is_for(self):
        self.write("app.py", "print('hello')\nprint('committed')\n")
        self.commit("work")
        self.write("app.py", "print('hello')\nprint('committed')\nprint('not yet')\n")
        self.write("new.py", "NEW = 1\n")
        index = (self.repo / ".git/index").read_bytes()
        text, left_out = self.sent(asked="Round it up", pr_body="mail bob@example.com")
        for part in ("ISSUE #7: Fees", "The fee is wrong", "Round it up", "+print('committed')", "+print('not yet')", "+NEW = 1",
                     "=== FILE: app.py ==="):
            self.assertIn(part, text)
        self.assertNotIn("=== FILE: new.py", text, "a new file's diff is all of it")
        self.assertNotIn("bob@example.com", text)
        self.assertEqual(left_out, [])
        self.assertEqual((self.repo / ".git/index").read_bytes(), index, "the agent's index is its own")
        self.assertEqual(git("status", "--porcelain"), "M app.py\n?? new.py")

    def test_what_is_never_sent(self):
        self.write("api/.env.local", "WORD=quiet\n"), self.write("cert.pem", "pem words\n"), self.write("app.py", "x = 1\n")
        self.write("web/package-lock.json", "{\"lock\": 1}\n")
        text, left_out = self.sent()
        for part in ("quiet", "pem words", "\"lock\""):
            self.assertNotIn(part, text)
        self.assertEqual(sorted(left_out), ["api/.env.local (may hold secrets)", "cert.pem (may hold secrets)",
                                            "web/package-lock.json (a lock file)"])

    def test_nothing_is_sent_when_any_of_it_looks_like_a_credential(self):
        p = Provider()
        self.write("app.py", "KEY = 'gh" + "p_" + "a" * 24 + "'\n")
        said = self.reviewer(p, model="best-1").review("high", 1)
        self.assertIn(er.REASONS["credential"], said)
        self.assertEqual((p.bodies, p.keys), ([], []))
        saved = json.loads((self.dir / "record.json").read_text())
        self.assertEqual((saved["failed"], saved["detail"]), ("credential", "in THE CHANGE"))

    def test_a_huge_file_costs_only_itself(self):
        self.write("big.py", "x = 1\n" * 120_000), self.write("app.py", "print('bye')\n")
        text, left_out = self.sent()
        self.assertEqual(left_out, ["big.py (too large)"])
        self.assertIn("+print('bye')", text)
        self.assertLess(len(text.encode()), er.MAX_PAYLOAD)

    def test_a_moved_secrets_file_is_judged_by_its_old_name_too(self):
        self.write(".env", "".join(f"LINE_{n}=same\n" for n in range(20)) + "PASSWORD=quiet\n")
        base = self.commit("tracked by mistake")
        git("mv", ".env", "settings.sample")
        self.write("settings.sample", "".join(f"LINE_{n}=same\n" for n in range(20))), self.write("app.py", "x = 1\n")
        text, left_out = er.payload(self.cfg(), base, er.snapshot())
        self.assertNotIn("quiet", text)
        self.assertEqual(left_out, ["settings.sample (may hold secrets)"])

    def test_a_change_with_nothing_it_may_send_is_no_review(self):
        self.write("web/yarn.lock", "x\n")
        p = Provider()
        self.assertIn("in files it is never sent", self.reviewer(p, model="best-1").review("high", 1))
        self.assertEqual(p.bodies, [])

    def test_the_approved_plan_where_it_is_now(self):
        self.write("docs/completed/d1_x_plan.md", "THE PLAN\n"), self.commit("moved")
        self.write("app.py", "x = 1\n")
        self.assertIn("THE PLAN", self.sent(plan="docs/lite/d1_x_plan.md")[0])
        self.assertNotIn("APPROVED PLAN", self.sent(plan="docs/lite/gone_plan.md")[0])

    def test_a_resumed_plan_moved_onto_a_newer_base(self):
        self.write("theirs.py", "T = 1\n")
        main = self.commit("another PR")
        self.write("docs/d1_plan.md", "# Plan\n")
        self.assertEqual(er.span(self.base, self.base, main), (main, main))
        git("switch", "-q", "--detach", self.base)
        self.assertEqual(er.span(self.base, self.base, main), (self.base, self.base), "one that stayed on its base")

    def test_a_document_goes_whole_with_the_files_it_names(self):
        self.write("docs/d1_plan.md", "# Plan\n**Files:**\n- `api/fees.py`\n\n### Risk\n**High**: money\n")
        self.write("docs/_index.md", "| D1 | `app.py` | `docs/other.md` |\n")
        text, _ = self.sent(kind="plan", document=True)
        self.assertNotIn("AS IT IS NOW: app.py", text, "the catalog's names aren't the plan's")
        self.assertIn("a second opinion on a plan ", text)
        self.assertIn("a second opinion on a spec ", self.sent(kind="revise-doc", document=True, spec=True)[0])
        self.assertIn("=== FILE: docs/d1_plan.md ===\n# Plan", text)
        self.assertIn("=== FILE IT NAMES, AS IT IS NOW: api/fees.py ===\nRATE = 1", text)
        self.assertNotIn("+# Plan", text)

    def test_moved_and_deleted_files_and_odd_names(self):
        self.write("a b/ü.py", "A = 1\n" * 9), self.write("gone.py", "G = 1\n")
        base = self.commit("more")
        git("mv", "a b/ü.py", "a b/moved.py"), git("rm", "-q", "gone.py")
        self.write("a b/moved.py", "A = 1\n" * 9 + "B = 2\n")
        self.assertEqual([(p, s) for p, s, *_ in er.changes(base, er.snapshot())], [("a b/moved.py", "R"), ("gone.py", "D")])

    def test_a_merge_of_the_default_branch_leaves_out_what_it_brought_in(self):
        self.write("app.py", "print('ours')\n")
        head = self.commit("ours")
        git("switch", "-q", "-c", "theirs", self.base)
        self.write("app.py", "print('theirs')\n"), self.write("their_file.py", "T = 1\n")
        theirs = self.commit("theirs")
        git("switch", "-q", "main")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "merge", "-q", "theirs"], capture_output=True)
        with self.assertRaises(er.NotYet):
            er.snapshot()
        self.write("app.py", "print('both')\n")
        self.commit("merge")
        start, whole = er.span(head, self.base)
        self.assertEqual(whole, theirs)
        entries = er.changes(start, er.snapshot())
        self.assertEqual([e[0] for e in entries], ["app.py"])
        self.assertIn("-<<<<<<<", entries[0][2])
        self.assertIn("+print('both')", entries[0][2])

    def test_nothing_changed(self):
        with self.assertRaises(er.NotYet):
            self.sent()


class Failures(Run):
    def setUp(self):
        super().setUp()
        self.write("app.py", "print('bye')\n")

    def fails(self, code, provider=None, calls=None, **over):
        r = self.reviewer(provider, **{"model": "best-1", **over})
        said = r.review("high", 1)
        self.assertIn(er.REASONS[code], said)
        self.assertNotIn("own words", said)
        self.assertEqual(json.loads((self.dir / "record.json").read_text())["failed"], code)
        self.assertIn("couldn't run", r.review("high", 1), "and it isn't tried again")
        if calls is not None:
            self.assertEqual(len(provider.bodies), calls)

    def test_no_key_and_bad_settings_are_said_only_when_a_review_is_needed(self):
        for code in ("no-key", "settings"):
            self.fails(code, blocked=code)
            self.assertIn("No external review is needed", self.reviewer(blocked=code).review("low", 1))

    def test_each_http_failure(self):
        for status, code, calls in ((401, "key-refused", 1), (400, "refused", 1), (302, "refused", 1), (429, "quota", 2),
                                    (503, "unreachable", 2)):
            with self.subTest(status):
                self.fails(code, Provider(fail=[status, status]), calls)

    def test_a_busy_provider_gets_one_more_try(self):
        p = Provider(fail=[429])
        self.assertIn("found nothing", self.reviewer(p, model="best-1").review("high", 1))
        self.assertEqual(len(p.bodies), 2)

    def test_an_answer_that_stops_midway_is_said_to_be_cut(self):
        class Response(list):
            pass
        part = b'data: {"choices": [{"delta": {"content": "major | a:1 | x"}}]}\n'
        self.assertEqual(er.read_answer(Response([part]))[:2], ("major | a:1 | x", True))
        self.assertEqual(er.read_answer(Response([part, b"data: [DONE]\n"]))[:2], ("major | a:1 | x", False))
        said = [{"type": "response.output_text.delta", "delta": "Let me look."}, {"type": "response.output_text.done"},
                {"type": "response.output_text.delta", "delta": "major | a:1 | x"}, {"type": "response.completed", "response": {}}]
        answer = er.read_answer(Response([f"data: {json.dumps(e)}\n".encode() for e in said]))
        self.assertEqual((er.findings(answer[0], 1)[0]["location"], answer[1]), ("a:1", False), "a word before the answer hides nothing")
        whole = json.dumps({"choices": [{"message": {"content": "NO FINDINGS"}, "finish_reason": "stop"}]}, indent=1).encode()
        self.assertEqual(er.read_answer(Response(whole.splitlines(True)))[:2], ("NO FINDINGS", False), "one answer, not a stream")

    def test_an_unreachable_provider_and_an_empty_answer(self):
        self.fails("unreachable", url="http://127.0.0.1:9/v1")
        self.fails("no-answer", Provider(answer=" "))

    def test_a_slow_one_ends_at_its_limit_and_says_its_still_working(self):
        ticks, slow = [], Provider(wait=1)
        self.addCleanup(slow.close)
        with mock.patch.object(er, "PROGRESS", 0.05), self.assertRaises(er.Failed) as e:
            er.ask(self.cfg(slow), lambda: "k", "best-1", "x", 0.4, lambda: ticks.append(1))
        self.assertEqual(e.exception.code, "timeout")
        self.assertGreater(len(ticks), 2)

    def test_a_run_near_its_time_limit(self):
        start = self.root / "agent-start"
        start.touch()
        r = self.reviewer()
        self.assertEqual(r.seconds(), 30 * 60)
        os.utime(start, (0, time.time() - 200 * 60))
        self.assertAlmostEqual(r.seconds(), 15 * 60, delta=5)
        os.utime(start, (0, time.time() - 212 * 60))
        self.fails("no-time")


class Judged(Run):
    """The rule worked out again after the run, from its result: stage by status."""

    def setUp(self):
        super().setUp()
        self.write("app.py", "print('bye')\n")
        self.commit("work")

    def judge(self, status, rounds=1, tier="high", data=None, messages=None, responses=None, **over):
        result = {"status": status, "orchestrator": {"review_rounds": rounds}, "brief": {"risk": {"tier": tier}}}
        if responses is not None:
            result["responses"] = responses
        got = er.judged(self.cfg(**over), data, result, messages)
        return got and got["failed"]

    def test_which_ends_owe_a_review(self):
        for status, owed in (("done", 1), ("escalated", 1), ("awaiting-approval", 1), ("unfinished", 0), ("needs-input", 0),
                             ("rescope", 0), ("failed", 0), ("split", 0), (None, 0)):
            self.assertEqual(self.judge(status), "not-called" if owed else None, status)
        self.assertIsNone(self.judge("done", tier="medium"))
        self.assertEqual(self.judge("done", rounds=3, tier="low"), "not-called")

    def test_a_stop_that_pushes_nothing_owes_one_only_once_its_rounds_ran_out(self):
        for kind, responses in (("ci", []), ("resolve", []), ("revise", []), ("revise-doc", [])):
            over = {"kind": kind, "pr_risk": "high", "tier": ""}
            self.assertIsNone(self.judge("escalated", 2, responses=responses, **over), kind)
            self.assertEqual(self.judge("escalated", 3, responses=responses, **over), "not-called", kind)
        self.assertEqual(self.judge("escalated", 1, kind="revise", pr_risk="high", responses=[{"action": "done"}]), "not-called")

    def test_a_revision_that_changed_nothing_owes_none(self):
        self.assertIsNone(self.judge("done", kind="revise", pr_risk="high", **{"from": git("rev-parse", "HEAD")}))

    def test_why_it_didnt_run(self):
        seen = {"v": 1, "kind": "code", "host": "h", "reviews": [], "failed": "", "asked_model": False, "risk": "low", "rounds": 1}
        init = lambda status: [{"type": "system", "subtype": "init", "mcp_servers": [{"name": er.SERVER, "status": status}]}]  # noqa: E731
        self.assertEqual(self.judge("done", messages=init("connected")), "not-called")
        self.assertEqual(self.judge("done", messages=init("failed")), "not-started")
        self.assertEqual(self.judge("done", blocked="no-key"), "no-key")
        self.assertEqual(self.judge("done", data=dict(seen)), "late")
        self.assertEqual(self.judge("done", data=dict(seen, asked_model=True)), "no-model")
        self.assertEqual(self.judge("done", data=dict(seen, failed="quota", detail="x")), "quota")

    def test_a_review_that_ran_is_said_however_the_run_ended(self):
        ran = {"v": 1, "kind": "code", "host": "h", "failed": "", "asked_model": False, "risk": "high", "rounds": 1,
               "reviews": [{"model": "m", "findings": [], "cut": False, "left_out": [], "in": 1, "out": 1}]}
        for status in ("done", "needs-input", "unfinished", None):
            self.assertEqual(self.judge(status, data=dict(ran)), "", status)


class Words(unittest.TestCase):
    def record(self, reviews=1, **over):
        found = [{"n": 1, "severity": "major", "location": "a.py:3", "finding": "loses @bob's data <!-- x --> #12"},
                 {"n": 2, "severity": "minor", "location": "b.py:1", "finding": "a nit"}]
        one = {"model": "best-1", "findings": found, "cut": False, "left_out": ["x.pem (may hold secrets)"], "in": 1200, "out": 34}
        two = {**one, "findings": [{"n": 3, "severity": "minor", "location": "c.py:1", "finding": "another"}], "left_out": []}
        return json.dumps({"v": 1, "kind": "code", "host": "api.example.com", "failed": "", "reviews": [one, two][:reviews], **over})

    def test_what_it_found_and_what_became_of_it(self):
        full, line = er.notice(self.record(), [{"n": 1, "outcome": "fixed", "note": "Kept the row"}])
        self.assertIn("`best-1` at `api.example.com` reviewed this change and found 2 problems (1 major, 1 minor): 1 fixed, 1 with "
                      "no word from the run", line)
        self.assertTrue(full.startswith(line + "\n\n<details>"))
        self.assertIn("**Fixed.** Kept the row", full)
        self.assertIn("The run didn't have it look again at the fixes.", line)
        self.assertNotIn("look again", er.notice(self.record(), [{"n": 1, "outcome": "not-a-problem", "note": "x"}])[1])
        self.assertNotIn("didn't have it look again", er.notice(self.record(2), [{"n": 1, "outcome": "fixed", "note": "x"}])[1])
        self.assertIn(f"Not sent to it: {guard.literal('x.pem (may hold secrets)')}. Used 1,200 tokens in, 34 out.", full)
        self.assertIn("a nit. The run didn't say what became of it.", full)
        for raw in ("@bob", "<!-- x", " #12"):
            self.assertNotIn(raw, full)

    def test_a_second_look(self):
        self.assertIn("looked again at the fixes: 1 of these is from that look.", er.notice(self.record(2))[1])
        self.assertIn("A second look, at the fixes, didn't run: " + er.REASONS["quota"], er.notice(self.record(failed="quota"))[1])

    def test_one_raised_again_counts_once_with_what_became_of_it_last(self):
        data = json.loads(self.record(2))
        data["reviews"][1]["findings"] = er.findings("major | a.py:3 | STILL STANDS 1: the row is lost on a retry", 3)
        said = [{"n": 1, "outcome": "fixed", "note": "x"}, {"n": 2, "outcome": "later", "note": "x"}, {"n": 3, "outcome": "open", "note": "x"}]
        full, line = er.notice(json.dumps(data), said)
        self.assertIn("found 2 problems (1 major, 1 minor): 1 still open, 1 for later. It looked again at the fixes: 1 still stood.", line)
        self.assertIn("\n3. **Major** at", full)
        data["reviews"][1]["findings"] += er.findings("minor | b.py:9 | new", 4)
        self.assertIn("found 3 problems (1 major, 2 minor)", er.notice(json.dumps(data), said)[1])
        self.assertIn("1 still stood, and 1 of these is from that look.", er.notice(json.dumps(data), said)[1])
        for severity, words in (("critical", "1 critical, 2 minor"), ("minor", "1 major, 2 minor")):
            data["reviews"][1]["findings"][0]["severity"] = severity
            self.assertIn(f"found 3 problems ({words})", er.notice(json.dumps(data), said)[1])

    def test_only_an_earlier_finding_can_be_raised_again(self):
        for text, first, again in (("STILL STANDS 2: x", 3, 2), ("still stands (finding) 2", 3, None), ("Still stands #2, x", 3, 2), ("**STILL STANDS 2:** x", 3, 2),
                                   ("STILL STANDS 3: x", 3, None), ("STILL STANDS 0: x", 3, None), ("It STILL STANDS 2", 3, None),
                                   ("STILL STANDS 1: x", 1, None)):
            self.assertEqual(er.findings(f"major | a.py:1 | {text}", first)[0].get("again"), again, text)

    def test_every_reason_it_didnt_run(self):
        for code, words in er.REASONS.items():
            full, line = er.notice(self.record(0, failed=code, why="the risk is high"))
            self.assertEqual(full, line)
            self.assertIn(f"needed, but it didn't run:** {words}. The rule asks for one here because the risk is high.", line)

    def test_a_long_one_is_cut_to_fit_a_post_and_a_step(self):
        found = [{"n": n, "severity": "major", "location": "a" * 150, "finding": "é*" * 400} for n in range(1, 51)]
        one = {"model": "best-1", "findings": found[:25], "cut": True, "left_out": [], "in": 1, "out": 1}
        data = json.loads(self.record())
        data["reviews"] = [one, {**one, "model": "best-2", "findings": found[25:]}]
        whole, line = er.notice(json.dumps(data), [{"n": n, "outcome": "fixed", "note": "x" * 400} for n in range(1, 51)])
        self.assertLessEqual(len(whole.encode()), er.MAX_NOTICE)
        self.assertIn("`best-1` and `best-2`", line)
        self.assertLessEqual(len(er.sized(data)), er.MAX_RECORD)
        self.assertEqual(len(json.loads(er.sized(data))["reviews"][1]["findings"]), 25)
        wide = {**one, "findings": [{**f, "location": "🙂" * 200, "finding": "🙂" * 800} for f in found[:25]], "left_out": ["é" * 4000] * 20}
        self.assertLessEqual(len(er.sized({**data, "reviews": [wide, wide]})), er.MAX_RECORD)

    def test_nothing_to_say_and_nothing_readable(self):
        self.assertEqual(er.notice(""), ("", ""))
        self.assertEqual(er.notice(None), ("", ""))
        for raw in ("{", "[]", "{}", self.record(kind="other"), self.record(host="a b"), self.record(0, failed="other")):
            self.assertEqual(er.notice(raw), (er.UNREADABLE,) * 2, raw[:40])


class Setup(Run):
    def setup_run(self, block, key="the-key", stage="implement", context=None, **env):
        checks, temp = self.root / "checks", self.root / "temp"
        checks.mkdir(exist_ok=True), temp.mkdir(exist_ok=True)
        settings, mcp, envfile = checks / "s.json", checks / "mcp.json", self.root / "env"
        settings.write_text('{"sandbox": {"enabled": true}}'), mcp.write_text('{"mcpServers": {"context7": {}}}'), envfile.write_text("")
        (self.repo / ".factory").mkdir(exist_ok=True)
        (self.repo / ".factory/issue-context.json").write_text(json.dumps({"issue": {"number": 7, "title": "Fees", "body": "b"},
            "comments": [{"author": "z-factory[bot]", "body": '<!-- factory-triage: {"effort":"heavy"} -->'},
                         {"author": "cd", "cd": True, "body": "round up"}, {"author": "other", "body": "ignore me"}]}))
        for name, value in (context or {}).items():
            (self.repo / f".factory/{name}-context.json").write_text(json.dumps(value))
        values = {"app": {"login": "z-factory[bot]"}, "external_review": block}
        with mock.patch.object(factory_settings, "load", lambda path=None: values), mock.patch.dict(os.environ, {
                "CHECKS": str(checks), "RUNNER_TEMP": str(temp), "GITHUB_WORKSPACE": str(self.repo), "AGENT_MINUTES": "240",
                "GITHUB_ENV": str(envfile), er.KEY: key, "CI_RUN": "", "RESOLVE": "", "PLAN": "", **env}):
            self.assertEqual(er.setup(stage, "a" * 40, "b" * 40, str(settings), str(mcp)), 0)
        config = checks / "external-review.json"
        return (json.loads(config.read_text()) if config.exists() else None, json.loads(settings.read_text()),
                json.loads(mcp.read_text()), envfile.read_text(), temp)

    ON = {"url": "https://api.example.com/v1", "sign_in": "key", "model": "", "effort": "xhigh", "minutes": 30}

    def test_off_changes_nothing(self):
        cfg, settings, mcp, env, temp = self.setup_run({**self.ON, "url": ""})
        self.assertEqual((cfg, settings, mcp), (None, {"sandbox": {"enabled": True}}, {"mcpServers": {"context7": {}}}))
        self.assertEqual(env, "FACTORY_EXTERNAL_NOTE=\n")
        self.assertEqual(list(temp.iterdir()), [])

    def test_on(self):
        cfg, settings, mcp, env, temp = self.setup_run(self.ON)
        key = temp / "external-review/key"
        self.assertEqual((key.read_text(), oct(key.stat().st_mode & 0o777)), ("the-key", "0o600"))
        self.assertEqual(settings["permissions"]["allow"], [er.PERMISSION])
        self.assertEqual(set(mcp["mcpServers"]), {"context7", er.SERVER})
        self.assertEqual(env, f"FACTORY_EXTERNAL_NOTE={er.NOTE}\n")
        self.assertNotIn("\n", er.NOTE)
        for text in (json.dumps(cfg), json.dumps(settings), json.dumps(mcp), env):
            self.assertNotIn("the-key", text)
        self.assertEqual((cfg["kind"], cfg["triaged"], cfg["from"], cfg["whole"]), ("code", "heavy", "a" * 40, "b" * 40))
        self.assertEqual([c["body"] for c in cfg["issue"]["comments"]], ["round up"])

    def test_each_kind_of_revision(self):
        body = "## Risk\n\n**High**: money"
        revise = {"base": "c" * 40, "merge_base": "d" * 40, "body": body, "requests": [{"body": "Round it"}]}
        cfg = self.setup_run(self.ON, stage="revise", context={"revise": revise})[0]
        self.assertEqual([cfg[k] for k in ("kind", "from", "whole", "pr_risk", "asked")],
                         ["revise", "c" * 40, "d" * 40, "high", "Round it"])
        kept = {**revise, "kept_from": [{"answer": "x"}, {"base": "e" * 40}, {"base": "f" * 40}]}
        self.assertEqual(self.setup_run(self.ON, stage="revise", context={"revise": kept})[0]["from"], "e" * 40)
        ci = {**revise, "requests": [], "ci": {"failures": [{"job": "tests"}]}}
        cfg = self.setup_run(self.ON, stage="revise", context={"ci": ci}, CI_RUN="9")[0]
        self.assertEqual((cfg["kind"], cfg["asked"]), ("ci", "CI failed: tests"))
        for f in (self.repo / ".factory").glob("[cr]*-context.json"):
            f.unlink()
        resolve = {"head": "c" * 40, "merge_base": "d" * 40, "body": body, "conflicted": [{"path": "a.py"}]}
        cfg = self.setup_run(self.ON, stage="revise-doc", context={"resolve": resolve}, RESOLVE="true")[0]
        self.assertEqual((cfg["kind"], cfg["document"], cfg["from"], cfg["asked"]),
                         ("resolve", True, "c" * 40, "Resolve the conflict in a.py"))

    def test_no_key_bad_settings_and_a_crash_never_stop_the_stage(self):
        self.assertEqual(self.setup_run(self.ON, key="")[0]["blocked"], "no-key")
        self.assertEqual(self.setup_run({"url": "http://plain"})[0]["blocked"], "settings")
        with mock.patch.object(er, "frozen", side_effect=RuntimeError("boom")):
            cfg, settings, mcp, env, _ = self.setup_run(self.ON)
            self.assertEqual((cfg["blocked"], env), ("not-set-up", "FACTORY_EXTERNAL_NOTE=\n"), "and the PR can still say so")
            self.assertEqual((settings, mcp), ({"sandbox": {"enabled": True}}, {"mcpServers": {"context7": {}}}))
        with mock.patch.object(er, "SERVER", "context7"):
            cfg = self.setup_run(self.ON)[0]
            self.assertEqual((cfg["blocked"], cfg["triaged"]), ("not-set-up", "heavy"), "a project's own service keeps its name")

    def test_on_a_chatgpt_plan_it_needs_no_key(self):
        cfg, _, _, env, temp = self.setup_run({**self.ON, "url": er.PLAN_URL, "sign_in": "chatgpt"}, key="")
        self.assertEqual((cfg["blocked"], cfg["sign_in"]), ("", "chatgpt"))
        self.assertEqual(cfg["token_file"], str(temp.parent / "_factory-review/token.json"))
        self.assertEqual(env, f"FACTORY_EXTERNAL_NOTE={er.NOTE}\n")

    def test_the_settings_a_project_may_give(self):
        for bad in ({**self.ON, "url": "https://x.com/v1/"}, {**self.ON, "url": "http://x.com"}, {**self.ON, "minutes": 0},
                    {**self.ON, "effort": "Very High"}, {**self.ON, "model": "a b"}, {**self.ON, "model": "claude-x"}, {**self.ON, "extra": 1}, {**self.ON, "sign_in": "chatgpt"}, {**self.ON, "sign_in": "other"}, {"url": ""}, None):
            with self.assertRaises(ValueError, msg=bad):
                er.configured({"external_review": bad})
        # This project's own block, over the defaults.
        er.configured(factory_settings.load(FACTORY / "factory.json"))

    def test_record_deletes_the_key_and_gives_the_pr_its_words(self):
        temp = self.setup_run(self.ON)[4]
        cfg = json.loads((self.root / "checks/external-review.json").read_text())
        cfg.update({"from": self.base, "whole": self.base})
        (self.root / "checks/external-review.json").write_text(json.dumps(cfg))
        self.write("app.py", "print('bye')\n"), self.commit("work")
        result, out = self.root / "result.json", self.root / "out"
        result.write_text(json.dumps({"status": "done", "brief": {"risk": {"tier": "high"}}, "orchestrator": {"review_rounds": 1}}))
        with mock.patch.dict(os.environ, {"CHECKS": str(self.root / "checks"), "RUNNER_TEMP": str(temp), "GITHUB_OUTPUT": str(out),
                                          "GITHUB_STEP_SUMMARY": str(self.root / "summary")}):
            self.assertEqual(er.record(str(result)), 0)
        self.assertFalse((temp / "external-review/key").exists())
        said = er.notice(out.read_text().removeprefix("record="))[1]
        self.assertIn(f"didn't run:** {er.REASONS['not-called']}. The rule asks for one here because the risk is high and the "
                      "effort is heavy.", said)


class Server(Run):
    def test_it_speaks_to_claude_code(self):
        provider = Provider("major | app.py:1 | says bye", wait=0.5)
        self.write("app.py", "print('bye')\n")
        config = self.root / "config.json"
        config.write_text(json.dumps(self.cfg(provider, model="best-1")))
        p = subprocess.Popen([sys.executable, "-I", str(FACTORY / "external_review.py"), "serve", str(config)], text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/")
        self.addCleanup(lambda: (p.stdin.close(), p.wait(10), p.stdout.close(), p.stderr.close(), provider.close()))

        def tell(ident, method, **params):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", **({"id": ident} if ident else {}), "method": method, "params": params}) + "\n")
            p.stdin.flush()
        tell("probe-1", "server/discover")
        self.assertEqual(json.loads(p.stdout.readline())["error"]["code"], -32601)
        tell(1, "initialize", protocolVersion="2025-11-25")
        self.assertEqual(json.loads(p.stdout.readline())["result"]["protocolVersion"], "2025-11-25")
        tell(None, "notifications/initialized"), tell(2, "tools/list")
        self.assertEqual([t["name"] for t in json.loads(p.stdout.readline())["result"]["tools"]], ["review"])
        tell(3, "tools/call", name="review", arguments={"risk": "huge", "rounds": 1})
        self.assertTrue(json.loads(p.stdout.readline())["result"]["isError"])
        tell(4, "tools/call", name="review", arguments={"risk": "high", "rounds": 1}, _meta={"progressToken": 9})
        tell(5, "ping")
        self.assertEqual(json.loads(p.stdout.readline())["id"], 5, "answered while the review works")
        got = json.loads(p.stdout.readline())
        self.assertEqual(got["id"], 4)
        self.assertIn("1. major | app.py:1 | says bye", got["result"]["content"][0]["text"])


class Posts(unittest.TestCase):
    """Every post of a run that had a review, or needed one, says so."""

    RAN = Words().record()
    RESULT = {"status": "escalated", "reason": "stopped", "findings": [], "external_review": [{"n": 1, "outcome": "open", "note": "x"}]}

    def test_the_guards_bodies_and_comments(self):
        with mock.patch.dict(os.environ, {"EXTERNAL_REVIEW": self.RAN, "MCP_SOFT": "sentry:not-connected", "PR_BODY": ""}), \
                mock.patch.object(guard, "user_data_rule", return_value=False):
            options = guard.note_options("revise", "a", "b", result=self.RESULT)
        self.assertIn("1 still open", options[0])
        self.assertIn("<details>", options[0])
        self.assertIn("Optional services missing", options[0])
        self.assertIn("External review:", options[-1], "its line always stays")
        self.assertNotIn("<details>", options[-1])

    def test_a_continued_prs_new_description_keeps_the_earlier_review_once(self):
        first = er.notice(self.RAN, [])
        with tempfile.TemporaryDirectory() as d:
            body = pathlib.Path(d, "body.md")
            body.write_text(f"<!-- factory-pr: v1 execute -->\r\n\r\n{first[0]}\r\n\r\n## Problem\n\ntext <details>x</details>\n")
            whole, line = er.carried(str(body))
            self.assertTrue(whole.startswith("**External review (an earlier run):** `best-1`"))
            self.assertTrue(whole.endswith("</details>"))
            self.assertNotIn("## Problem", whole)
            self.assertEqual(line, whole.split("\n")[0])
            body.write_text(f"{whole}\n\n{er.notice(self.RAN.replace('best-1', 'best-2'), [])[0]}")
            self.assertEqual(er.carried(str(body))[0].count("(an earlier run)"), 2, "both, each marked once")
            self.assertEqual(er.carried(str(body), er.notice(self.RAN.replace("best-1", "best-2"), [])), (whole, line),
                             "a re-run's own isn't an earlier one")
            for result, env in (({}, {"EXTERNAL_REVIEW": ""}), (self.RESULT, {"EXTERNAL_REVIEW": self.RAN})):
                with mock.patch.dict(os.environ, {**env, "PR_BODY": str(body)}), mock.patch.object(guard, "user_data_rule", return_value=False):
                    self.assertIn("best-2", guard.note_options("execute", "a", "b", result=result)[0])
        self.assertEqual(er.carried(""), ("", ""))
        self.assertEqual(er.carried("/nowhere"), ("", ""))

    def test_a_gate_stop_puts_its_own_on_the_description_it_leaves(self):
        with tempfile.TemporaryDirectory() as d:
            body, result = pathlib.Path(d, "body.md"), pathlib.Path(d, "result.json")
            body.write_text("<!-- factory-pr: v1 execute -->\r\n\r\nThe change.\r\n"), result.write_text(json.dumps(self.RESULT))
            onto = lambda raw: subprocess.run([sys.executable, "-I", str(FACTORY / "external_review.py"), "onto", str(body), str(result)],  # noqa: E731
                                              check=True, capture_output=True, text=True, env={**os.environ, "EXTERNAL_REVIEW": raw}).stdout
            new = onto(self.RAN)
            self.assertTrue(new.startswith("<!-- factory-pr: v1 execute -->\n\n**External review:** `best-1`"), new[:90])
            self.assertTrue(new.endswith("</details>\n\nThe change.\n"))
            self.assertEqual(onto(""), "", "none to add")
            body.write_text("")
            self.assertEqual(onto(self.RAN), "", "never onto a description that couldn't be read")
            body.write_text("x" * (guard.MAX_POST - 300))
            self.assertNotIn("<details>", onto(self.RAN), "its line alone when there's only room for that")
            body.write_text("x" * (guard.MAX_POST - 10))
            self.assertEqual(onto(self.RAN), "")
            body.write_text(new)
            self.assertEqual(onto(self.RAN), "", "a re-run finds it there")
            self.assertIn("(an earlier run):** `best-1`", er.carried(str(body))[0])

    def test_the_stops_that_push_nothing(self):
        with mock.patch.dict(os.environ, {"EXTERNAL_REVIEW": self.RAN}):
            self.assertIn("found 2 problems", ci_result.stopped_comment(self.RESULT, "a" * 40, 1, "u"))
            env = {"RESULT": json.dumps({**self.RESULT, "summary": "s"}), "STATUS": "escalated", "CLEAN": "", "DEPENDENCY": "",
                   "DEFAULT_BRANCH": "main", "HEAD": "a" * 40, "BASE": "a" * 40, "MERGED": "b" * 40, "RUN_URL": "u", "KNOWLEDGE": "",
                   "STOPPED": "", "PR": "5"}
            with mock.patch.dict(os.environ, env):
                self.assertIn("found 2 problems", resolve_notice.body())
        with mock.patch.dict(os.environ, {"EXTERNAL_REVIEW": ""}):
            self.assertNotIn("External review", ci_result.stopped_comment(self.RESULT, "a" * 40, 1, "u"))

    def test_the_report_jobs_command(self):
        with tempfile.TemporaryDirectory() as d:
            result = pathlib.Path(d, "result.json")
            result.write_text(json.dumps(self.RESULT))
            for args, words in (([str(result)], "1 still open"), ([], "with no word"), (["/nowhere"], "with no word")):
                out = subprocess.run([sys.executable, "-I", str(FACTORY / "implement_guard.py"), "soft-notice", *args], check=True,
                                     capture_output=True, text=True, env={**os.environ, "EXTERNAL_REVIEW": self.RAN, "MCP_SOFT": ""}).stdout
                self.assertTrue(out.startswith("\n**External review:**"), out)
                self.assertIn(words, out)


@unittest.skipUnless(yaml, "PyYAML isn't installed")
class Wired(unittest.TestCase):
    """The templates run it in every stage whose work is reviewed, and its key goes nowhere else."""

    STAGES = {"factory-implement.yml": "implement", "factory-plan.yml": "plan", "factory-revise.yml": "revise",
              "factory-revise-doc.yml": "revise"}

    @classmethod
    def setUpClass(cls):
        policy.configure(FACTORY)
        cls.flows = {n: yaml.safe_load(t) for n, t in render.render_all(FACTORY, FACTORY / "templates").items()}

    def test_each_stage_sets_it_up_before_the_agent_and_records_it_after(self):
        for name, job in self.STAGES.items():
            steps = self.flows[name]["jobs"][job]["steps"]
            at = lambda want: [i for i, s in enumerate(steps) if want(s)]  # noqa: E731
            agents = at(lambda s: "claude-code-action" in str(s.get("uses")))
            built, = at(lambda s: "services.py" in str(s.get("run")))
            setup, = at(lambda s: 'external_review.py" setup' in str(s.get("run")))
            recorded, = at(lambda s: 'external_review.py" record' in str(s.get("run")))
            package, = at(lambda s: s.get("id") == "package")
            self.assertTrue(built < setup < agents[0] and agents[-1] < package < recorded, name)
            self.assertEqual(steps[setup].get("if"), steps[built].get("if"), name)
            self.assertEqual((steps[recorded]["if"], steps[recorded]["continue-on-error"]), ("always()", True), name)
            for i in agents:
                self.assertIn("${{ env.FACTORY_EXTERNAL_NOTE }}", steps[i]["with"]["prompt"], name)
                self.assertNotIn("FACTORY_REVIEW_API_KEY", str(steps[i]), name)
            self.assertEqual(self.flows[name]["jobs"][job]["outputs"]["external-review"], "${{ steps.external.outputs.record }}")
            writer = [s for s in self.flows[name]["jobs"]["writer"]["steps"] if "LEFTOVERS" in (s.get("env") or {})]
            self.assertEqual(len(writer), 2, name)
            for s in writer:
                self.assertEqual(s["env"]["EXTERNAL_REVIEW"], "${{ needs.%s.outputs.external-review }}" % job, name)

    def test_the_key_is_in_those_steps_and_smokes_alone(self):
        holders = {(n, j, s.get("name")) for n, flow in self.flows.items() for j, job in flow["jobs"].items()
                   for s in job.get("steps") or [] if "FACTORY_REVIEW_API_KEY" in str(s)}
        self.assertEqual(holders, {(n, j, "Set up the external review") for n, j in self.STAGES.items()}
                         | {("factory-smoke.yml", "implement-tools", "Check the external review")})

    def test_the_policy_holds_the_key_to_them(self):
        job = self.flows["factory-implement.yml"]["jobs"]["implement"]
        said = lambda job, env=None: policy.review_key_failures("implement", job, env or {}, job["steps"])  # noqa: E731
        self.assertEqual(said(job), [])
        ref, (setup, agent) = "${{ secrets.FACTORY_REVIEW_API_KEY }}", [next(i for i, s in enumerate(job["steps"]) if want in str(s))
                                                                        for want in ('external_review.py" setup', "claude-code-action")]
        def changed(i, **over):
            return {**job, "steps": [{**s, **over} if n == i else s for n, s in enumerate(job["steps"])]}
        self.assertEqual(len(said(job, {"K": ref})), 1)
        self.assertEqual(len(said({**job, "env": {"K": ref}})), 1)
        self.assertEqual(len(said(changed(agent, env={"FACTORY_REVIEW_API_KEY": ref}))), 1)
        self.assertEqual(len(said(changed(setup, run="echo hi"))), 1)
        self.assertEqual(len(said(changed(setup, env={"OTHER": ref}))), 1)
        self.assertEqual(len(said({**job, "steps": job["steps"][agent:] + [job["steps"][setup]]})), 1, "after the agent")

    def test_triages_marker_carries_the_effort(self):
        text = (FACTORY / "templates/factory-triage.yml").read_text()
        self.assertEqual(text.count("jq -c '{state, tier, advisor, effort: .estimate.effort}' result.json"), 2)
        self.assertEqual(set(er.EFFORTS), set(json.loads((FACTORY / "triage.schema.json").read_text())["properties"]["estimate"]
                                              ["properties"]["effort"]["enum"]))

    def test_no_agent_reads_the_plans_token(self):
        for name in ("implement", "plan", "triage", "improve"):
            self.assertIn("'Read(//__w/_factory-review/**)'", (FACTORY / f"{name}-tools.args").read_text(), name)
        for name in ("implement", "planning"):
            denied = json.loads((FACTORY / f"{name}-sandbox.settings.json").read_text())["sandbox"]["filesystem"]["denyRead"]
            self.assertIn("/__w/_factory-review", denied, name)
        self.assertIn("mkdir -p /__w/_factory-review", (FACTORY / "agent_job.sh").read_text())
        self.assertEqual(er.TOKEN_FILE.split("/")[0], "_factory-review")

    def test_the_result_schemas_outcomes_are_the_words_it_knows(self):
        for name in ("implement", "revise", "plan", "revise-doc"):
            schema = json.loads((FACTORY / f"{name}.schema.json").read_text())["properties"]["external_review"]
            self.assertEqual(schema["items"]["properties"]["outcome"]["enum"], list(er.OUTCOMES), name)
            self.assertGreaterEqual(schema["maxItems"], er.MAX_REVIEWS * er.MAX_FINDINGS, name)


if __name__ == "__main__":
    unittest.main()
