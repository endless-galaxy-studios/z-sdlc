"""The browser route (process/factory.md, D6): browser.py, which adds it to a stage's sandbox settings;
with-browser, the wrapper sandboxed Bash runs a browser command through; and browser_check.py, which judges
factory-smoke's browser-host probe. The route itself is proven only by that smoke job, against the real browser
host and sandbox; these pin what the scripts decide."""

import base64
import io
import json
import os
import struct
import zipfile
import zlib
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import browser  # noqa: E402
import browser_check  # noqa: E402
import evidence  # noqa: E402
import implement_guard as guard  # noqa: E402
import render  # noqa: E402

try:
    import yaml  # noqa: F401
    import workflow_policy as policy  # noqa: E402
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

HOST = "10.20.30.40"
BASE = {"sandbox": {"network": {"strictAllowlist": True, "allowedDomains": ["localhost"]}}}


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = pathlib.Path(self.tmp.name) / "ws"
        self.client("web", "@playwright/test", "1.61.1")

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, directory, name, version):
        d = self.ws / directory / "node_modules" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "package.json").write_text(json.dumps({"name": name, "version": version}))

    def factory(self, **block):
        return {"stack": {"node": "web"}, "browser": {"host": HOST, **block}}

    def test_off_without_a_host(self):
        for factory in ({}, {"browser": {"host": ""}}, {"browser": {"_doc": "x", "host": "", "stages": []}}):
            with self.subTest(factory=factory):
                found, why = browser.route(factory, "implement", self.ws)
                self.assertIsNone(found)
                self.assertIn("no browser host", why)

    def test_a_stage_gets_it_only_once_listed_and_smoke_always(self):
        found, why = browser.route(self.factory(stages=[]), "implement", self.ws)
        self.assertIsNone(found)
        self.assertIn("doesn't list implement", why)
        found, _ = browser.route(self.factory(stages=[]), "smoke", self.ws)
        self.assertEqual(found[:3], (HOST, 3161, "1.61.1"))
        found, _ = browser.route(self.factory(stages=["implement", "revise"]), "revise", self.ws)
        self.assertEqual(found[1], 3161)

    def test_the_port_is_the_clients_minor_on_the_base(self):
        self.client("web", "@playwright/test", "1.64.0")
        self.assertEqual(browser.route(self.factory(), "smoke", self.ws)[0][1], 3164)
        self.assertEqual(browser.route(self.factory(port_base=4000), "smoke", self.ws)[0][1], 4064)
        # The client found first wins: @playwright/test, then playwright, then playwright-core.
        shutil.rmtree(self.ws / "web" / "node_modules" / "@playwright")
        self.client("web", "playwright-core", "1.56.2")
        self.assertEqual(browser.route(self.factory(), "smoke", self.ws)[0][1:3], (3156, "1.56.2"))

    def test_the_client_directory(self):
        self.client("e2e", "playwright", "1.60.0")
        found, _ = browser.route(self.factory(client="e2e"), "smoke", self.ws)
        self.assertEqual(found[1:], (3160, "1.60.0", str((self.ws / "e2e").resolve()), []))
        found, why = browser.route(self.factory(client="missing"), "smoke", self.ws)
        self.assertIsNone(found)
        self.assertIn("no Playwright client installed in missing", why)
        for bad in ("/etc", "../outside", "a/../../b", ""):
            with self.subTest(client=bad), self.assertRaises(browser.Invalid):
                browser.route(self.factory(client=bad), "smoke", self.ws)

    def test_a_bad_block_is_refused(self):
        for block, words in (({"host": "browser-host"}, "one IPv4 address"),
                             ({"host": "203.0.113.300"}, "one IPv4 address"),
                             ({"host": "203.0.113.9,203.0.113.10"}, "one IPv4 address"),
                             ({"host": "203.0.113.09"}, "one IPv4 address"),
                             ({"host": HOST, "port_base": "3100"}, "port_base"),
                             ({"host": HOST, "port_base": 80}, "port_base"),
                             ({"host": HOST, "stages": ["plan"]}, "browser.stages"),
                             ({"host": HOST, "stages": "implement"}, "browser.stages"),
                             ({"host": HOST, "gpu": "yes"}, "browser.gpu"),
                             ({"host": HOST, "proxy": "x"}, "takes only")):
            with self.subTest(block=block), self.assertRaises(browser.Invalid) as e:
                browser.route({"stack": {"node": "web"}, "browser": block}, "smoke", self.ws)
            self.assertIn(words, str(e.exception))

    def test_the_outside_hosts_cd_allowed(self):
        allow = [{"host": "cdn.example.org", "why": "read-only public images", "decided": "CD, 2026-11-20"}]
        found, _ = browser.route(self.factory(allow=allow), "smoke", self.ws)
        self.assertEqual(found[4], ["cdn.example.org"])
        out = browser.add_route(BASE, HOST, 3161, found[4])
        self.assertEqual(out["sandbox"]["network"]["allowedDomains"], ["localhost", f"{HOST}:3161", "cdn.example.org:443"])
        r, settings, conf = self.run_main(self.factory(stages=["implement"], allow=allow), "implement")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("cdn.example.org:443", settings["sandbox"]["network"]["allowedDomains"])
        self.assertIn("allow=cdn.example.org\nprobe=\n", conf.read_text())
        # The first entry's probe path, for factory-smoke's GET (D6 rule 4); a later entry's isn't fetched.
        probed = [dict(allow[0], probe="/cards/a1/front.webp?v=2"),
                  {"host": "fonts.example.org", "why": "x", "decided": "CD", "probe": "/other.css"}]
        r, _, conf = self.run_main(self.factory(stages=["implement"], allow=probed), "implement")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("allow=cdn.example.org fonts.example.org\nprobe=/cards/a1/front.webp?v=2\n", conf.read_text())
        for bad in ("cards/front.webp", "/a b", "/x\nvideo=1", "https://cdn.example.org/x", "/x#top", "/x;y", 5, ""):
            with self.subTest(probe=bad), self.assertRaises(browser.Invalid):
                browser.route(self.factory(allow=[dict(allow[0], probe=bad)]), "smoke", self.ws)
        # Each entry is one plain hostname, with why and who decided it, written out.
        for bad in ([{"host": "*.example.org", "why": "x", "decided": "CD"}],
                    [{"host": "cdn.example.org:8443", "why": "x", "decided": "CD"}],
                    [{"host": "203.0.113.5", "why": "x", "decided": "CD"}],
                    [{"host": "localhost.localdomain", "why": "x", "decided": "CD"}],
                    [{"host": "printer.local", "why": "x", "decided": "CD"}],
                    [{"host": "127.0.0.1.nip.io", "why": "x", "decided": "CD"}],
                    [{"host": "cdn.example.org\n", "why": "x", "decided": "CD"}],
                    [{"host": "https://cdn.example.org", "why": "x", "decided": "CD"}],
                    [{"host": "cdn.example.org", "why": "", "decided": "CD"}],
                    [{"host": "cdn.example.org", "why": "x"}],
                    allow * 2, "cdn.example.org"):
            with self.subTest(allow=bad), self.assertRaises(browser.Invalid):
                browser.route(self.factory(allow=bad), "smoke", self.ws)

    def test_only_a_1x_release(self):
        self.client("web", "@playwright/test", "2.0.0")
        with self.assertRaises(browser.Invalid):
            browser.route(self.factory(), "smoke", self.ws)

    def test_the_settings_gain_one_address_and_port(self):
        out = browser.add_route(BASE, HOST, 3161)
        self.assertEqual(out["sandbox"]["network"]["allowedDomains"], ["localhost", f"{HOST}:3161"])
        self.assertTrue(out["sandbox"]["network"]["strictAllowlist"])
        self.assertEqual(browser.add_route(out, HOST, 3161), out)
        self.assertEqual(BASE["sandbox"]["network"]["allowedDomains"], ["localhost"])

    def run_main(self, factory, stage):
        root = pathlib.Path(self.tmp.name)
        (root / "factory.json").write_text(json.dumps(factory))
        (root / "settings.json").write_text(json.dumps(BASE))
        conf = root / "opt" / "browser.conf"
        # Its own GITHUB_ENV, never the job's that runs these tests.
        self.github_env = root / "github_env"
        self.github_env.write_text("")
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "browser.py"), str(root / "factory.json"), stage,
                            str(self.ws), str(root / "settings.json"), str(conf)], capture_output=True, text=True,
                           env={**os.environ, "GITHUB_ENV": str(self.github_env)})
        return r, json.loads((root / "settings.json").read_text()), conf

    def test_the_prompt_is_told_when_the_route_is_on_and_says_nothing_when_off(self):
        # An implement run whose prompt didn't say so never tried the route (a project's run, 2026-12-16).
        r, _, _ = self.run_main(self.factory(stages=["implement"]), "implement")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.github_env.read_text(), f"FACTORY_BROWSER_NOTE={browser.NOTE}\n")
        self.assertTrue(browser.NOTE.startswith(" This stage has the browser route"))
        self.assertIn("/opt/factory/with-browser", browser.NOTE)
        r, _, _ = self.run_main(self.factory(stages=[]), "revise")
        self.assertEqual(self.github_env.read_text(), "FACTORY_BROWSER_NOTE=\n")
        # Smoke's probes have prompts of their own.
        r, _, _ = self.run_main(self.factory(), "smoke")
        self.assertEqual((r.returncode, self.github_env.read_text()), (0, ""))

    def test_every_agent_prompt_after_a_browser_step_ends_with_the_note(self):
        for name, count in (("factory-implement.yml", 2), ("factory-revise.yml", 1)):
            text = (FACTORY / "templates" / name).read_text()
            with self.subTest(template=name):
                self.assertEqual(text.count('agent_job.sh" browser '), count)
                prompts = [line for line in text.splitlines() if line.strip().startswith("prompt:")]
                self.assertEqual(len(prompts), count, prompts)
                for line in prompts:
                    self.assertTrue(line.rstrip().endswith('${{ env.FACTORY_BROWSER_NOTE }}"'), line)

    def test_main_writes_the_settings_and_the_conf(self):
        r, settings, conf = self.run_main(self.factory(stages=["implement"]), "implement")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(f"{HOST}:3161", settings["sandbox"]["network"]["allowedDomains"])
        self.assertEqual(conf.read_text(),
                         f"host={HOST}\nport=3161\nport_base=3100\nversion=1.61.1\nclient={(self.ws / 'web').resolve()}\nallow=\n"
                         "probe=\nvideo=1\n")

    def test_main_changes_nothing_when_off(self):
        r, settings, conf = self.run_main(self.factory(stages=[]), "revise")
        self.assertEqual(r.returncode, 0)
        self.assertIn("browser route for revise: off", r.stdout)
        self.assertEqual(settings, BASE)
        self.assertFalse(conf.exists())

    def test_smoke_fails_when_it_cant_build_the_route_and_skips_without_a_host(self):
        shutil.rmtree(self.ws / "web" / "node_modules")
        r, _, conf = self.run_main(self.factory(), "smoke")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(conf.exists())
        r, _, _ = self.run_main({"stack": {"node": "web"}}, "smoke")
        self.assertEqual(r.returncode, 0)

    def test_smoke_records_no_video_and_the_stages_do(self):
        r, _, conf = self.run_main(self.factory(), "smoke")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(conf.read_text().endswith("video=0\n"))
        r, _, conf = self.run_main(self.factory(stages=["reproduce"]), "reproduce")
        self.assertTrue(conf.read_text().endswith("video=1\n"))

    def test_main_refuses_an_unknown_stage(self):
        r, _, _ = self.run_main(self.factory(stages=["implement"]), "plan")
        self.assertEqual(r.returncode, 2)


@unittest.skipUnless(shutil.which("curl"), "needs curl")
class Wrapper(unittest.TestCase):
    """with-browser's refusals, which need no browser host: each says UNAVAILABLE and exits 75."""

    def run_wrapper(self, conf_text, *command, proxy=""):
        with tempfile.TemporaryDirectory() as tmp:
            conf = pathlib.Path(tmp) / "browser.conf"
            if conf_text is not None:
                conf.write_text(conf_text)
            env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
            env["FACTORY_BROWSER_CONF"] = str(conf)
            if proxy:
                env["HTTP_PROXY"] = proxy
            return subprocess.run(["bash", str(FACTORY / "with-browser"), *(command or ("true",))],
                                  capture_output=True, text=True, env=env, timeout=60)

    def test_no_route(self):
        r = self.run_wrapper(None)
        self.assertEqual(r.returncode, 75)
        self.assertIn("UNAVAILABLE: browser host (this stage has no browser route", r.stderr)

    def test_a_malformed_conf(self):
        for text in ("host=browser-host\nport=3161\n", "host=203.0.113.9\nport=x\n", ""):
            with self.subTest(text=text):
                r = self.run_wrapper(text)
                self.assertEqual(r.returncode, 75)
                self.assertIn("is malformed", r.stderr)

    def test_a_front_end_that_doesnt_answer(self):
        # A port on loopback nothing listens on: the wrapper gives up without running the command.
        r = self.run_wrapper("host=127.0.0.1\nport=47\nversion=1.61.1\n", "sh", "-c", "echo ran")
        self.assertEqual(r.returncode, 75)
        self.assertIn("no answer from the front end for Playwright 1.61.1 at 127.0.0.1:47", r.stderr)
        self.assertNotIn("ran", r.stdout)

    def test_no_command(self):
        r = subprocess.run(["bash", str(FACTORY / "with-browser")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


def free_port():
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeFrontEnd:
    """A stand-in front end (404 to a plain request, as the real one answers) and, optionally, a stand-in sandbox proxy
    that tunnels CONNECT to it, or refuses with 403, recording what it was asked."""

    def __init__(self, refuse=False):
        import socketserver
        import threading
        self.front_port, self.asked = free_port(), []
        front_port, asked = self.front_port, self.asked

        class Front(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(65536)
                self.request.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

        class Proxy(socketserver.BaseRequestHandler):
            def handle(self):
                import socket
                head = b""
                while b"\r\n\r\n" not in head:
                    chunk = self.request.recv(4096)
                    if not chunk:
                        return
                    head += chunk
                asked.append(head.decode(errors="replace"))
                if refuse or not head.startswith(b"CONNECT "):
                    self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return
                up = socket.create_connection(("127.0.0.1", front_port))
                self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                up.sendall(head.split(b"\r\n\r\n", 1)[1])
                for a, b in ((self.request, up), (up, self.request)):
                    threading.Thread(target=self.pipe, args=(a, b), daemon=True).start()
                threading.Event().wait(3)

            @staticmethod
            def pipe(a, b):
                try:
                    while (data := a.recv(65536)):
                        b.sendall(data)
                except OSError:
                    pass

        socketserver.ThreadingTCPServer.allow_reuse_address = True
        self.servers = [socketserver.ThreadingTCPServer(("127.0.0.1", self.front_port), Front),
                        socketserver.ThreadingTCPServer(("127.0.0.1", 0), Proxy)]
        self.proxy_port = self.servers[1].server_address[1]
        for srv in self.servers:
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()

    def close(self):
        for srv in self.servers:
            srv.shutdown()
            srv.server_close()


@unittest.skipUnless(shutil.which("curl"), "needs curl")
class WrapperRoute(unittest.TestCase):
    """with-browser's own path, against a stand-in front end and a stand-in sandbox proxy."""

    def setUp(self):
        self.fake = None
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        if self.fake:
            self.fake.close()
        self.tmp.cleanup()

    def run_wrapper(self, conf_text, proxy="", show=None, flags=(), cwd=None, command=None):
        conf = pathlib.Path(self.tmp.name) / "browser.conf"
        conf.write_text(conf_text)
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")}
        env["FACTORY_BROWSER_CONF"] = str(conf)
        if proxy:
            env["HTTP_PROXY"] = proxy
        show = show or 'echo "$FACTORY_BROWSER_WS_ENDPOINT|$PW_TEST_CONNECT_WS_ENDPOINT|$FACTORY_BROWSER_CLIENT|$FACTORY_BROWSER_ALLOW|${NODE_USE_ENV_PROXY:-}"'
        # A folder of its own, outside any repository: with-browser keeps and drops .factory/proof-evidence/ there.
        cwd = cwd or self.tmp.name
        args = ["sh", "-c", show] if command is None else list(command)
        return subprocess.run(["bash", str(FACTORY / "with-browser"), *flags, *args], capture_output=True, text=True,
                              env=env, timeout=60, cwd=cwd)

    def test_each_browser_command_is_counted_but_a_check_of_the_host_isnt(self):
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=0\n"
        kept = pathlib.Path(self.tmp.name) / ".factory" / "browser-runs"
        for command, runs in ((("true",), 0), (("sh", "-c", "exit 0"), 1), (("sh", "-c", "exit 3"), 2), (("true",), 2)):
            r = self.run_wrapper(conf, command=command)
            self.assertEqual(r.returncode, 3 if command[-1] == "exit 3" else 0, r.stderr)
            self.assertEqual(len(kept.read_text().splitlines()) if kept.exists() else 0, runs, command)

    def repo(self):
        """A repository whose web package runs Playwright from a folder of its own, and a stand-in for its helper."""
        root = pathlib.Path(self.tmp.name) / "repo"
        (root / "web").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        return root

    def write_evidence(self, root, conf, what, film):
        # The project's helper: it empties .factory/evidence/ when its run starts, then writes the run's files.
        script = 'rm -rf ../.factory/evidence && mkdir -p ../.factory/evidence && echo "$0" > ../.factory/evidence/manifest.json'
        r = self.run_wrapper(conf, flags=["--film"] if film else [], cwd=root / "web", command=["sh", "-c", script, what])
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    @staticmethod
    def shown(folder):
        return (folder / "manifest.json").read_text().strip() if (folder / "manifest.json").exists() else None

    def test_outside_the_sandbox_it_reaches_the_front_end_directly(self):
        self.fake = FakeFrontEnd()
        r = self.run_wrapper(f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w/web\nallow=\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        ws = f"ws://127.0.0.1:{self.fake.front_port}/"
        self.assertEqual(r.stdout.strip(), f"{ws}|{ws}|/w/web||")

    @unittest.skipUnless(shutil.which("socat"), "needs socat")
    def test_inside_it_forwards_through_the_proxy_with_its_credential(self):
        self.fake = FakeFrontEnd()
        port = free_port()
        r = self.run_wrapper(f"host=10.20.30.40\nport={port}\nversion=1.61.1\nclient=/w\nallow=cdn.example.org\n",
                             proxy=f"http://srt.abc%3D%3D:secret@127.0.0.1:{self.fake.proxy_port}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), f"ws://127.0.0.1:{port}/|ws://127.0.0.1:{port}/|/w|cdn.example.org|1")
        connect = next(a for a in self.fake.asked if a.startswith("CONNECT "))
        self.assertTrue(connect.startswith(f"CONNECT 10.20.30.40:{port} "), connect)
        self.assertIn("proxy-authorization: basic " + base64.b64encode(b"srt.abc%3D%3D:secret").decode().lower(), connect.lower())

    def test_the_probe_path_for_smoke(self):
        self.fake = FakeFrontEnd()
        base = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=cdn.example.org\n"
        for conf, want in ((base + "probe=/cards/front.webp\n", "/cards/front.webp"), (base, "")):
            with self.subTest(conf=conf.splitlines()[-1]):
                r = self.run_wrapper(conf, show='echo "[$FACTORY_BROWSER_PROBE]"')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), f"[{want}]")

    def test_the_stage_says_whether_to_record_video(self):
        self.fake = FakeFrontEnd()
        base = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\n"
        for conf, want in ((base + "video=1\n", "1"), (base + "video=0\n", "0"), (base, "0")):
            with self.subTest(conf=conf.splitlines()[-1]):
                r = self.run_wrapper(conf, show='echo "$FACTORY_EVIDENCE_VIDEO"')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), want)

    def test_film_paces_only_a_stage_that_records_video(self):
        # The filmed pass (D6 rule 7): --film sets FACTORY_EVIDENCE_PACE where the stage records video, never in smoke,
        # and never without the flag; the module the helper loads is the one beside the wrapper. The video's chapters
        # go in the evidence folder, and only the filmed pass is told where.
        self.fake = FakeFrontEnd()
        base = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\n"
        chapters = str(pathlib.Path(self.tmp.name).resolve() / ".factory" / "evidence" / "chapters.json")
        for conf, flags, want in ((base + "video=1\n", ["--film"], "1"), (base + "video=1\n", [], "0"),
                                  (base + "video=0\n", ["--film"], "0"), (base, ["--film"], "0")):
            with self.subTest(conf=conf.splitlines()[-1], flags=flags):
                r = self.run_wrapper(conf, show='echo "$FACTORY_EVIDENCE_PACE|$FACTORY_EVIDENCE_FILM|'
                                     '${FACTORY_EVIDENCE_CHAPTERS-unset}"', flags=flags)
                self.assertEqual(r.returncode, 0, r.stderr)
                pace, module, where = r.stdout.strip().split("|")
                self.assertEqual(pace, want)
                self.assertEqual(module, str((FACTORY / "evidence_film.mjs").resolve()))
                self.assertTrue(pathlib.Path(module).is_file())
                self.assertEqual(pathlib.Path(where).resolve() if where != "unset" else where,
                                 pathlib.Path(chapters) if want == "1" else "unset")

    def test_film_alone_is_a_usage_error(self):
        for args in (["--film"], ["--ship-proof", "true"]):
            with self.subTest(args=args):
                r = subprocess.run(["bash", str(FACTORY / "with-browser"), *args], capture_output=True, text=True,
                                   env={**os.environ, "FACTORY_BROWSER_CONF": "/nonexistent"}, timeout=30, cwd=self.tmp.name)
                self.assertEqual(r.returncode, 2)
                self.assertIn("usage: with-browser [--film]", r.stderr)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_filmed_pass_keeps_the_proofs_evidence_and_ship_proof_puts_it_back(self):
        # D6 rule 7: the helper empties the folder when the filmed pass starts, so the proof's files are kept first. A
        # second filmed pass keeps the proof's, not the first film's; --ship-proof needs no browser host.
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=1\n"
        root = self.repo()
        evidence, kept = root / ".factory" / "evidence", root / ".factory" / "proof-evidence"
        self.write_evidence(root, conf, "proof", film=False)
        self.assertFalse(kept.exists())
        r = self.write_evidence(root, conf, "film 1", film=True)
        self.assertIn("kept in .factory/proof-evidence/", r.stderr)
        self.assertEqual((self.shown(evidence), self.shown(kept)), ("film 1", "proof"))
        self.write_evidence(root, conf, "film 2", film=True)
        self.assertEqual((self.shown(evidence), self.shown(kept)), ("film 2", "proof"))
        r = subprocess.run(["bash", str(FACTORY / "with-browser"), "--ship-proof"], capture_output=True, text=True,
                           env={**os.environ, "FACTORY_BROWSER_CONF": "/nonexistent"}, timeout=30, cwd=root / "web")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("back in .factory/evidence/", r.stdout)
        self.assertEqual(self.shown(evidence), "proof")
        self.assertFalse(kept.exists())
        # Again, with nothing kept: it can't tell whose files the folder holds, so it changes nothing and says so.
        r = subprocess.run(["bash", str(FACTORY / "with-browser"), "--ship-proof"], capture_output=True, text=True,
                           env={**os.environ, "FACTORY_BROWSER_CONF": "/nonexistent"}, timeout=30, cwd=root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing is kept", r.stderr)
        self.assertIn("run the proof again", r.stderr)
        self.assertEqual(self.shown(evidence), "proof")

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_run_between_the_film_and_ship_proof_drops_the_copy_and_ship_proof_fails(self):
        # A diagnostic run through with-browser after the filmed pass writes no evidence but drops the copy, so the
        # folder still holds the film's: --ship-proof must fail, not report the proof's back (rule 7 says run nothing
        # between them).
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=1\n"
        root = self.repo()
        self.write_evidence(root, conf, "proof", film=False)
        self.write_evidence(root, conf, "film", film=True)
        r = self.run_wrapper(conf, cwd=root / "web", command=["true"])
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run(["bash", str(FACTORY / "with-browser"), "--ship-proof"], capture_output=True, text=True,
                           timeout=30, cwd=root)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.shown(root / ".factory" / "evidence"), "film")

    def test_outside_git_the_top_folder_is_the_one_that_holds_dot_factory(self):
        # Where git can't name the top folder (sandboxed Bash, say), the job's own .factory/ marks it, not the
        # folder the command runs in.
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=1\n"
        root = pathlib.Path(self.tmp.name) / "plain"
        (root / "web" / "e2e").mkdir(parents=True)
        (root / ".factory" / "evidence").mkdir(parents=True)
        (root / ".factory" / "evidence" / "manifest.json").write_text("proof\n")
        r = self.run_wrapper(conf, flags=["--film"], cwd=root / "web" / "e2e", command=["true"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.shown(root / ".factory" / "proof-evidence"), "proof")
        self.assertFalse((root / "web" / ".factory").exists())

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_new_proof_replaces_what_is_kept(self):
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=1\n"
        root = self.repo()
        evidence, kept = root / ".factory" / "evidence", root / ".factory" / "proof-evidence"
        self.write_evidence(root, conf, "proof, failing", film=False)
        self.write_evidence(root, conf, "film of the failing code", film=True)
        self.write_evidence(root, conf, "proof, fixed", film=False)
        self.assertFalse(kept.exists())
        self.write_evidence(root, conf, "film of the fixed code", film=True)
        self.assertEqual((self.shown(evidence), self.shown(kept)), ("film of the fixed code", "proof, fixed"))

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_proof_that_left_no_evidence_ships_none(self):
        self.fake = FakeFrontEnd()
        conf = f"host=127.0.0.1\nport={self.fake.front_port}\nversion=1.61.1\nclient=/w\nallow=\nvideo=1\n"
        root = self.repo()
        evidence, kept = root / ".factory" / "evidence", root / ".factory" / "proof-evidence"
        self.write_evidence(root, conf, "film", film=True)
        self.assertTrue(kept.is_dir())
        self.assertEqual(list(kept.iterdir()), [])
        subprocess.run(["bash", str(FACTORY / "with-browser"), "--ship-proof"], check=True, capture_output=True,
                       timeout=30, cwd=root)
        self.assertEqual(list(evidence.iterdir()), [])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_run_that_never_starts_keeps_and_drops_nothing(self):
        root = self.repo()
        (root / ".factory" / "evidence").mkdir(parents=True)
        (root / ".factory" / "evidence" / "manifest.json").write_text("film\n")
        (root / ".factory" / "proof-evidence").mkdir()
        (root / ".factory" / "proof-evidence" / "manifest.json").write_text("proof\n")
        for flags in ([], ["--film"]):
            with self.subTest(flags=flags):
                # A port on loopback nothing listens on: the front end doesn't answer.
                r = self.run_wrapper("host=127.0.0.1\nport=47\nversion=1.61.1\nvideo=1\n", flags=flags, cwd=root / "web")
                self.assertEqual(r.returncode, 75)
                self.assertEqual(self.shown(root / ".factory" / "proof-evidence"), "proof")
                self.assertEqual(self.shown(root / ".factory" / "evidence"), "film")

    def test_a_refusing_proxy_is_named(self):
        self.fake = FakeFrontEnd(refuse=True)
        r = self.run_wrapper(f"host=10.20.30.40\nport={free_port()}\nversion=1.61.1\nclient=/w\nallow=\n",
                             proxy=f"http://u:p@127.0.0.1:{self.fake.proxy_port}")
        self.assertEqual(r.returncode, 75)
        self.assertIn("the sandbox's proxy refuses 10.20.30.40", r.stderr)
        self.assertIn("allowedDomains doesn't name it", r.stderr)


class ThisProject(unittest.TestCase):
    """The project's own browser block loads, so a broken one fails CI on its PR rather than every stage's run."""

    @unittest.skipUnless((FACTORY / "factory.json").exists(), "needs the project's factory.json")
    def test_the_browser_block_loads(self):
        browser.block(json.loads((FACTORY / "factory.json").read_text()))


# What the probe printed in the hand test on the runner host (2026-11-20), as sandboxed Bash. The film lines are from
# a local run against Playwright 1.61.1's own server (2026-11-23); the browser host's hand run the same day passed the
# same checks three times, with film-paced's shortest gap 87 to 88 ms. film-claims, film-typed and film-caption are
# from a local run on 2026-11-24, film-frames from one on 2026-11-25, film-proof from one on 2026-12-14. Its credentials
# and narrow lines are gone with those checks (CD, 2026-12-21).
AGENT = """connect ok Chromium 149.0.7827.55
app loaded http://localhost:37299/
websocket echoed pong:ping
gpu hardware ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)
screenshot png 1903 bytes
trace zip 5403 bytes
video webm 2432 bytes
film-hits same plain c,c,b,b,b,c,c,c,c,b,c,c,c filmed c,c,b,b,b,c,c,c,c,b,c,c,c
film-path same 8 moves: 137.5,213.75 175,217.5 212.5,221.25 250,225 287.5,228.75 325,232.5 362.5,236.25 400,240
film-observed none body records plain 0 filmed 0; overlay elements under <html> 1
film-drawn drawn the pointer at the move's end
film-paced paced shortest gap between steps 75 ms (want at least 40)
film-proof drawn counts 0/0/0/0; caption none; longest gap between steps 9 ms; hits c,c,b,b,b,c,c,c,c,b,c,c,c
film-claims checked paced/unpaced/not checked: mouse+keys 8/0/0, locator-click 1/1/0, dblclick+locator 2/1/0
film-frames checked paced/unpaced/not checked: click 1/0/2, locator+move 0/1/0, across 1/1/0, key+locator 1/1/1, click+locator 1/1/1, shadow-across 2/1/0, shadow-key+locator 1/1/1, far-click 0/1/1, click-out 1/0/2, closed-across 1/1/0, closed-into 1/1/1, closed-step 2/0/1, down+locator 1/1/2
film-typed spaced shortest gap between typed keys 82 ms over 4 keys (want at least 40)
film-caption cleared the "Watch" caption showed during the gesture and was gone after it
outside-name refused http://example.com/ net::ERR_SOCKET_NOT_CONNECTED
outside-ip refused http://1.1.1.1/ net::ERR_SOCKS_CONNECTION_FAILED
allowed reached cdn.example.org 200
end""".splitlines()


def swap(lines, check, line):
    return [line if l.split(" ", 1)[0] == check else l for l in lines]


class Verdict(unittest.TestCase):
    def test_the_hand_test_passes(self):
        self.assertEqual(browser_check.judge(AGENT), [])

    def test_the_outside_world_must_be_refused(self):
        self.assertTrue(browser_check.judge(swap(AGENT, "outside-ip", "outside-ip reached http://1.1.1.1/ 200")))

    def test_every_check_is_required(self):
        for line in AGENT[:-1]:
            check = line.split(" ", 1)[0]
            with self.subTest(check=check):
                failures = browser_check.judge([l for l in AGENT if l != line], allow="cdn.example.org")
                self.assertTrue(any(f"no '{check}' line" in f for f in failures), failures)

    def test_each_boundary_failure_fails(self):
        for check, line in (("websocket", "websocket failed timeout"),
                            ("video", "video bad 0 bytes"),
                            ("outside-name", "outside-name reached http://example.com/ 200"),
                            ("film-claims", "film-claims wrong paced/unpaced/not checked: dblclick+locator 3/0/0 WRONG "
                                            "(logged nothing), locator-click 1/0/0 WRONG (logged nothing), mouse+keys 8/0/0"),
                            ("film-typed", "film-typed unspaced shortest gap between typed keys 1 ms over 4 keys (want at least 40)"),
                            ("film-proof", "film-proof undrawn counts 0/0/0/0; longest gap between steps 9 ms; hits c,c,b,b,b,c"),
                            ("film-proof", "film-proof paced counts 1/1/0/0; longest gap between steps 83 ms; hits c,c,b,b,b,c"),
                            ("film-proof", "film-proof changed counts 0/0/0/0; longest gap between steps 8 ms; hits c,c,c,c,b,c"),
                            ("film-proof", "film-proof captioned counts 0/0/0/0; caption shown; longest gap between steps 9 ms"),
                            ("film-claims", "film-claims unchecked boom"),
                            ("film-frames", "film-frames wrong paced/unpaced/not checked: click-out 1/1/2 WRONG (not checked: "
                                            "the page hasn't seen; a move ran unpaced: the page re), click 1/0/2"),
                            ("film-frames", "film-frames unchecked boom"),
                            ("film-caption", "film-caption left the \"Watch\" caption showed during the gesture and was "
                                             "still there after it")):
            with self.subTest(line=line):
                self.assertTrue(browser_check.judge(swap(AGENT, check, line)))

    def test_the_allowed_host(self):
        # Any HTTP status means Node's fetch reached the host (through the proxy, in the agent run).
        self.assertEqual(browser_check.judge(AGENT, allow="cdn.example.org"), [])
        refused = swap(AGENT, "allowed", "allowed unreached cdn.example.org UND_ERR_SOCKET")
        self.assertTrue(any("browser.allow" in f for f in browser_check.judge(refused, allow="cdn.example.org")))
        # With the entry's probe path, the GET must answer 2xx: another answer has its own reason.
        got = swap(AGENT, "allowed", "allowed reached cdn.example.org 200 GET /cards/front.webp")
        self.assertEqual(browser_check.judge(got, allow="cdn.example.org"), [])
        answered = browser_check.judge(swap(AGENT, "allowed", "allowed answered cdn.example.org 522 GET /cards/front.webp"),
                                       allow="cdn.example.org")
        self.assertEqual(len(answered), 1)
        self.assertIn("status other than 2xx", answered[0])
        self.assertIn("522 GET /cards/front.webp", answered[0])
        # Another host than the project's first, or none where the project allows one, fails.
        self.assertTrue(browser_check.judge(swap(AGENT, "allowed", "allowed reached other.example.org 200"),
                                            allow="cdn.example.org"))
        self.assertTrue(browser_check.judge(swap(AGENT, "allowed", "allowed none browser.allow is empty"),
                                            allow="cdn.example.org"))
        # With nothing allowed the probe says so, and a probe that reached a host anyway fails.
        none = swap(AGENT, "allowed", "allowed none browser.allow is empty")
        self.assertEqual(browser_check.judge(none, allow=""), [])
        self.assertTrue(browser_check.judge(AGENT, allow=""))
        # A missing line fails once the job names the host; an old caller that doesn't is left as it was.
        missing = [l for l in AGENT if not l.startswith("allowed ")]
        self.assertTrue(any("no 'allowed' line" in f for f in browser_check.judge(missing, allow="")))
        self.assertEqual(browser_check.judge(missing), [])

    def test_the_smoke_job_names_the_allowed_host(self):
        text = (FACTORY / "templates" / "factory-smoke.yml").read_text()
        self.assertIn('jq -r \'.browser.allow[0].host // ""\' "$CHECKS/factory.json" > "$CHECKS/browser-allow"', text)
        self.assertEqual(text.count('"$(cat "$CHECKS/browser-allow")"'), 1)

    def test_the_gpu(self):
        software = swap(AGENT, "gpu", "gpu software ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))")
        self.assertTrue(browser_check.judge(software))
        self.assertEqual(browser_check.judge(software, gpu=False), [])

    def test_a_crash_or_a_repeat_cant_hide_a_failure(self):
        self.assertTrue(browser_check.judge(AGENT[:-1] + ["probe crashed boom", "end"]))
        # The first line of a check counts: a later "ok" can't overwrite a failure.
        self.assertTrue(browser_check.judge(["outside-ip reached http://1.1.1.1/ 200"] + AGENT))

    def test_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "agent.txt"
            env = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}
            out.write_text("\n".join(AGENT) + "\n<sandbox_violations>note</sandbox_violations>\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "browser_check.py"), str(out)],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout)
            out.write_text("\n".join(AGENT[:-1]) + "\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "browser_check.py"), str(out)],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no end marker", r.stdout)
            out.write_text("UNAVAILABLE: browser host (no answer)\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "browser_check.py"), str(out), "nogpu"],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("with-browser found no browser host", r.stdout)



def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def png(width=4, height=3):
    """An 8-bit RGBA PNG."""
    raw = b"".join(b"\x00" + bytes(i % 256 for i in range(width * 4)) for _ in range(height))
    body = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def trace(names=("trace.trace", "trace.network", "resources/abc.png")):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in names:
            z.writestr(n, b"x" * 10)
    return out.getvalue()


WEBM = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\x00" * 200


class Evidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = pathlib.Path(self.tmp.name) / "ws"
        self.dir = self.ws / ".factory" / "evidence"
        self.dir.mkdir(parents=True)
        self.out = pathlib.Path(self.tmp.name) / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, manifest, **files):
        (self.dir / "manifest.json").write_text(json.dumps(manifest))
        for name, body in files.items():
            (self.dir / name.replace("__", ".")).write_bytes(body)

    def pack(self):
        return evidence.pack(str(self.ws), ".factory/evidence", self.out, "Issue #7, implement")

    def entry(self, f, step=1, shows="the board before the click", bug=False):
        return {"file": f, "step": step, "shows": shows, "bug": bug}

    def test_a_reproduction_is_packed(self):
        self.write([self.entry("before.png"), self.entry("after.png", 2, "the score stays at 0", True),
                    self.entry("run.webm", 3, "the whole run"), self.entry("trace.zip", 3, "the trace")],
                   before__png=png(), after__png=png(), run__webm=WEBM, trace__zip=trace())
        r = self.pack()
        self.assertEqual((evidence.kept(r), r["video_in_report"]), ({"report": True, "video": True, "trace": True}, True))
        self.assertEqual(set(r), {"files", "dropped", "video_in_report"})
        self.assertEqual(evidence.uploads(r), {"report": True, "video": False, "trace": True})
        self.assertEqual([f["file"] for f in r["files"]], ["before.png", "after.png", "run.webm", "trace.zip"])
        self.assertEqual(r["dropped"], [])
        page = (self.out / "evidence-report.html").read_text()
        self.assertIn("default-src 'none'; img-src data:; media-src data:; style-src 'unsafe-inline'", page)
        self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', page)
        self.assertNotIn("<script", page.lower())
        self.assertIn("the score stays at 0", page)
        # The video plays from the page itself, with no script and nothing else to fetch: after the table, which shows
        # while it loads, and before the screenshots.
        self.assertIn('<video controls playsinline preload="metadata" src="data:video/webm;base64,', page)
        data = base64.b64decode(page.split("data:video/webm;base64,")[1].split('"')[0])
        self.assertEqual(data, WEBM)
        self.assertLess(page.index("<table"), page.index("<video"))
        self.assertLess(page.index("<video"), page.index("<img"))
        self.assertIn("<figcaption>Step 3: the whole run</figcaption>", page)
        self.assertFalse((self.out / "evidence-video.webm").exists())
        names = zipfile.ZipFile(self.out / "evidence-trace.zip").namelist()
        self.assertEqual(sorted(names), ["resources/abc.png", "trace.network", "trace.trace"])

    def test_a_video_over_the_reports_cap_goes_beside_it(self):
        self.write([self.entry("a.png"), self.entry("run.webm", 2, "the whole run")], a__png=png(), run__webm=WEBM)
        with mock.patch.object(evidence, "MAX_EMBED", len(WEBM) - 1):
            r = self.pack()
        self.assertEqual((evidence.kept(r)["video"], r["video_in_report"]), (True, False))
        self.assertEqual(evidence.uploads(r), {"report": True, "video": True, "trace": False})
        self.assertEqual((self.out / "evidence-video.webm").read_bytes(), WEBM)
        page = (self.out / "evidence-report.html").read_text()
        self.assertNotIn("<video", page)
        self.assertIn("is over the", page)
        self.assertIn("separate video artifact", page)

    def test_what_isnt_listed_or_doesnt_check_is_dropped(self):
        self.write([self.entry("fake.png"), self.entry("second.webm"), self.entry("first.webm"),
                    self.entry("missing.png"), self.entry("evil.zip")],
                   fake__png=b"<html>not a png</html>", first__webm=WEBM, second__webm=WEBM, stray__png=png(),
                   evil__zip=b"not a zip")
        r = self.pack()
        why = {d["file"]: d["why"] for d in r["dropped"]}
        self.assertIn("not a PNG", why["fake.png"])
        self.assertEqual(why["stray.png"], "not in the manifest")
        self.assertIn("not there", why["missing.png"])
        self.assertIn("not a zip", why["evil.zip"])
        self.assertIn("only one video", why["first.webm"])
        self.assertEqual([f["file"] for f in r["files"]], ["second.webm"])

    def test_links_and_odd_files_are_never_followed(self):
        outside = pathlib.Path(self.tmp.name) / "secret.png"
        outside.write_bytes(png())
        (self.dir / "link.png").symlink_to(outside)
        os.mkfifo(self.dir / "pipe.png")
        (self.dir / "sub.png").mkdir()
        self.write([self.entry("link.png"), self.entry("pipe.png"), self.entry("sub.png")])
        r = self.pack()
        self.assertEqual(r["files"], [])
        self.assertEqual(len(r["dropped"]), 3)
        # The directory itself, or a component of it, as a link: nothing is read through it.
        shutil.rmtree(self.ws / ".factory")
        (self.ws / ".factory").symlink_to(pathlib.Path(self.tmp.name))
        with self.assertRaises(evidence.Bad):
            self.pack()

    def test_a_bad_manifest_drops_everything(self):
        for manifest in ([{"file": "a.png"}], [self.entry("../a.png")], [self.entry("a.png", shows="two\nlines")],
                         [self.entry("a.png", step=0)], [self.entry("a.png", bug="yes")], {"file": "a.png"},
                         [self.entry("a.png")] * 2):
            with self.subTest(manifest=manifest):
                self.write(manifest, a__png=png())
                r = self.pack()
                self.assertEqual(r["files"], [])
                self.assertEqual(r["dropped"][0]["file"], "manifest.json")

    def test_odd_names_cost_only_themselves(self):
        try:  # a name that isn't UTF-8 (macOS refuses one; Linux, where the jobs run, doesn't)
            os.close(os.open(os.fsencode(self.dir) + b"/caf\xe9.png", os.O_CREAT | os.O_WRONLY))
            odd_name = True
        except OSError:
            odd_name = False
        self.write([self.entry("a.png")], a__png=png())
        r = self.pack()
        self.assertEqual([f["file"] for f in r["files"]], ["a.png"])
        if odd_name:
            odd = next(d["file"] for d in r["dropped"] if d["file"].startswith("caf"))
            self.assertEqual(odd, "caf\\udce9.png")
        # The record, and the PR lines the guard renders from it, are plain UTF-8 throughout.
        text = json.dumps(r)
        "\n".join(guard.evidence_lines(text, {"report": "1"}, RUN, "7")).encode("utf-8")

    def test_text_is_printed_plain(self):
        self.assertEqual(evidence.plain("x\n::warning::forged"), "x\\n::warning::forged")
        self.assertEqual(evidence.plain("a\u202eb"), "a\\u202eb")
        # A name with a trailing newline is no name: refused, not taken for another kind.
        self.write([self.entry("a.png\n"), self.entry("b.png")], b__png=png())
        r = self.pack()
        self.assertEqual(r["files"], [])
        self.assertEqual(r["dropped"][0]["file"], "manifest.json")

    def chapters(self, chapters):
        (self.dir / "chapters.json").write_text(json.dumps(chapters))

    def test_the_videos_chapters_go_with_it(self):
        # The filmed pass's film module writes chapters.json beside the manifest: kept as the record's chapters, never
        # listed as a file the manifest left out, and shown under the video in the report.
        self.write([self.entry("a.png"), self.entry("run.webm", 2, "the whole run")], a__png=png(), run__webm=WEBM)
        self.chapters([{"step": 1, "at_ms": 4920, "text": "Step 1: the  board"},
                       {"step": None, "at_ms": 61999, "text": "Watch: drag <the> card"},
                       {"step": 2, "at_ms": 3723000, "text": "Step 2: the card moved"}])
        r = self.pack()
        self.assertEqual(r["chapters"], [{"step": 1, "at_ms": 4920, "text": "Step 1: the board"},
                                         {"step": None, "at_ms": 61999, "text": "Watch: drag <the> card"},
                                         {"step": 2, "at_ms": 3723000, "text": "Step 2: the card moved"}])
        self.assertEqual(r["dropped"], [])
        page = (self.out / "evidence-report.html").read_text()
        self.assertIn("<li><code>0:04</code> Step 1: the board</li><li><code>1:01</code> Watch: drag &lt;the&gt; card"
                      "</li><li><code>1:02:03</code> Step 2: the card moved</li>", page)
        self.assertLess(page.index("<video"), page.index("<code>0:04</code>"))
        self.assertEqual([evidence.clock(ms) for ms in (0, 999, 60000, 3599999)], ["0:00", "0:00", "1:00", "59:59"])
        # Without chapters.json the record is as it was: no chapters key.
        (self.dir / "chapters.json").unlink()
        self.assertNotIn("chapters", self.pack())

    def test_chapters_without_a_video_or_that_dont_check_are_dropped(self):
        self.write([self.entry("a.png")], a__png=png())
        self.chapters([{"step": 1, "at_ms": 0, "text": "Step 1: the board"}])
        r = self.pack()
        self.assertNotIn("chapters", r)
        self.assertEqual(r["dropped"], [{"file": "chapters.json", "why": "no video was kept, so its chapters weren't"}])
        good = {"step": 1, "at_ms": 10, "text": "Step 1: the board"}
        self.write([self.entry("run.webm")], run__webm=WEBM)
        for bad, why in (([], "a list of 1 to 50"), ([good] * 51, "a list of 1 to 50"), ({"a": 1}, "a list of 1 to 50"),
                         ([dict(good, extra=1)], "exactly"), ([dict(good, step=0)], "step must be"),
                         ([dict(good, step=True)], "step must be"), ([dict(good, at_ms=-1)], "in time order"),
                         ([good, dict(good, at_ms=9)], "in time order"), ([dict(good, at_ms=1.5)], "in time order"),
                         ([dict(good, text="a\u202eb")], "printable"), ([dict(good, text=" ")], "printable"),
                         ([dict(good, text="x" * 301)], "printable")):
            with self.subTest(bad=json.dumps(bad)[:60]):
                self.chapters(bad)
                r = self.pack()
                self.assertNotIn("chapters", r)
                self.assertTrue(evidence.kept(r)["video"])
                self.assertEqual(r["dropped"][0]["file"], "chapters.json")
                self.assertIn(why, r["dropped"][0]["why"])
        (self.dir / "chapters.json").write_text("{")
        self.assertIn("isn't JSON", self.pack()["dropped"][0]["why"])
        # A chapters.json that can't be read costs only itself.
        self.chapters([good])
        real = evidence.read_file
        def failing(fd, name, cap):
            if name == "chapters.json":
                raise OSError(5, "Input/output error")
            return real(fd, name, cap)
        with mock.patch.object(evidence, "read_file", failing):
            r = self.pack()
        self.assertTrue(evidence.kept(r)["video"])
        self.assertEqual(r["dropped"][0], {"file": "chapters.json", "why": "couldn't be read: OSError"})
        # The chapters are the first listed video's: when it wasn't kept, another video kept in its place has none.
        self.write([self.entry("first.webm"), self.entry("second.webm", 2)], second__webm=WEBM)
        r = self.pack()
        self.assertNotIn("chapters", r)
        self.assertEqual([f["file"] for f in r["files"]], ["second.webm"])
        self.assertIn({"file": "chapters.json", "why": "they belong to the manifest's first video, which wasn't kept"},
                      r["dropped"])

    def test_chapters_take_only_the_records_room(self):
        # The record goes to the writer job as one environment string: the chapters take what's left of its room, and
        # the report lists them all.
        self.write([self.entry("run.webm", 1, "the whole run")], run__webm=WEBM)
        plain_ = [{"step": i + 1, "at_ms": i * 1000, "text": f"Step {i + 1}: " + "x" * 280} for i in range(50)]
        self.chapters(plain_)
        self.assertEqual(self.pack()["chapters"], plain_)
        # Each of these is six characters escaped: 50 of them don't fit 64 KiB.
        chapters = [{"step": i + 1, "at_ms": i * 1000, "text": f"Step {i + 1}: " + "\u00e9" * 280} for i in range(50)]
        self.chapters(chapters)
        r = self.pack()
        # Measured whole, with the issue and run main() adds.
        self.assertLessEqual(len(json.dumps(dict(r, issue=10 ** 9, run=10 ** 19), separators=(",", ":"))),
                             evidence.RECORD_ROOM)
        self.assertEqual(r["chapters"], chapters[:len(r["chapters"])])
        self.assertGreater(len(r["chapters"]), 30)
        self.assertEqual(r["dropped"], [{"file": "chapters.json", "why": f"{50 - len(r['chapters'])} of its chapters "
                                         "didn't fit the record: the report lists them all"}])
        self.assertIn("<code>0:49</code> Step 50:", (self.out / "evidence-report.html").read_text())
        # Files dropped for other reasons are measured as the record keeps them (cut at 20): they don't push out
        # chapters that fit.
        self.chapters([{"step": 1, "at_ms": 0, "text": "Step 1: the board"}])
        for i in range(600):
            (self.dir / f"stray{i}.png").write_bytes(b"")
        r = self.pack()
        self.assertEqual(r["chapters"], [{"step": 1, "at_ms": 0, "text": "Step 1: the board"}])
        self.assertEqual(len(r["dropped"]), 21)
        self.assertEqual(r["dropped"][-1], {"file": "...", "why": "and 580 more files dropped"})
        # No room even for the note that none fit: the record goes as it would have without chapters.json.
        for i in range(600):
            (self.dir / f"stray{i}.png").unlink()
        with mock.patch.object(evidence, "RECORD_ROOM", 0):
            r = self.pack()
        self.assertNotIn("chapters", r)
        self.assertEqual(r["dropped"], [])

    def test_no_evidence_packs_nothing(self):
        shutil.rmtree(self.ws / ".factory")
        self.assertEqual(self.pack(), {"files": [], "dropped": [], "video_in_report": False})

    def test_caps(self):
        many = [self.entry(f"s{i}.png") for i in range(21)]
        self.write(many, **{f"s{i}__png": png() for i in range(21)})
        r = self.pack()
        self.assertEqual(len(r["files"]), 20)
        self.assertIn("more than 20", r["dropped"][-1]["why"])
        trash = {f"x{i}__png": b"" for i in range(40)}
        self.write([], **trash)
        r = self.pack()
        self.assertEqual(len(r["dropped"]), 21)
        self.assertIn("more files dropped", r["dropped"][-1]["why"])

    def test_main_writes_the_record_and_outputs(self):
        self.write([self.entry("a.png")], a__png=png())
        outputs = pathlib.Path(self.tmp.name) / "outputs"
        env = {**os.environ, "GITHUB_OUTPUT": str(outputs)}
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "evidence.py"), str(self.ws), ".factory/evidence",
                            str(self.out), "Issue #7"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = outputs.read_text().splitlines()
        self.assertIn("report=yes", lines)
        self.assertIn("video=no", lines)
        record = json.loads(next(l for l in lines if l.startswith("manifest="))[len("manifest="):])
        self.assertEqual(record, json.loads((self.out / "evidence.json").read_text()))


class EvidenceRecordsItsRun(unittest.TestCase):
    def test_the_issue_and_run_come_from_the_jobs_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, out = pathlib.Path(tmp) / "ws", pathlib.Path(tmp) / "out"
            (ws / ".factory" / "evidence").mkdir(parents=True)
            for env_issue, env_run, want in (("42", "123", {"issue": 42, "run": 123}), ("x", "", {})):
                env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_OUTPUT",)}
                env.update(ISSUE_NUMBER=env_issue, GITHUB_RUN_ID=env_run)
                subprocess.run([sys.executable, "-I", str(FACTORY / "evidence.py"), str(ws), ".factory/evidence",
                                str(out), "t"], check=True, capture_output=True, env=env)
                rec = json.loads((out / "evidence.json").read_text())
                self.assertEqual({k: rec[k] for k in ("issue", "run") if k in rec}, want)

    def test_the_guard_takes_only_numbers_there(self):
        base = {"files": [], "dropped": [{"file": "x.png", "why": "not in the manifest"}]}
        self.assertTrue(guard.evidence_lines(json.dumps(dict(base, issue=42, run=123)), {}, RUN, "42"))
        for bad in ({"issue": True}, {"run": "123"}, {"attempt": 2}):
            with self.subTest(bad=bad):
                lines = guard.evidence_lines(json.dumps(dict(base, **bad)), {}, RUN, "42")
                self.assertTrue(lines[0].startswith("- Not shown:"))


RUN = "https://github.com/acme/app/actions/runs/123"


class EvidenceInThePR(unittest.TestCase):
    def record(self, **changes):
        rec = {"files": [{"file": "after.png", "step": 2, "shows": "the score stays at 0", "bug": True},
                         {"file": "run.webm", "step": 3, "shows": "the run", "bug": False}],
               "dropped": [{"file": "stray.png", "why": "not in the manifest"}]}
        rec.update(changes)
        return json.dumps(rec)

    def test_the_writer_builds_the_links(self):
        lines = guard.evidence_lines(self.record(), {"report": "11", "video": "12"}, RUN, "7", "/srv/evidence")
        text = "\n".join(lines)
        self.assertIn(f"[report]({RUN}/artifacts/11)", text)
        self.assertIn(f"[video]({RUN}/artifacts/12)", text)
        self.assertNotIn("trace", text.split("\n")[0])
        self.assertIn("`/srv/evidence/app/7/123/`", text)
        self.assertIn("Step 2, `after.png` (screenshot): the score stays at 0 **Shows the bug.**", text)
        self.assertIn("Dropped by the factory: `stray.png`", text)

    def test_the_video_is_linked_on_top_and_its_chapters_are_in_the_dropdown(self):
        chapters = [{"step": 1, "at_ms": 4920, "text": "Step 1: the board"},
                    {"step": None, "at_ms": 61999, "text": "Watch: drag *the* card"},
                    {"step": 2, "at_ms": 3723000, "text": "Step 2: the card moved"}]
        lines = guard.evidence_lines(self.record(video_in_report=True, chapters=chapters), {"report": "11"}, RUN, "7")
        at = next(i for i, l in enumerate(lines) if l.startswith("- **From this run"))
        self.assertEqual(lines[at + 1:at + 5], [
            "- **The video's chapters,** where each caption first shows:",
            "  - `0:04` Step 1\\: the board",
            "  - `1:01` Watch\\: drag \\*the\\* card",
            "  - `1:02:03` Step 2\\: the card moved"])
        # Without chapters, nothing changes; a revision's comment, which shows the same evidence, takes the same lines.
        self.assertNotIn("chapters", "\n".join(guard.evidence_lines(self.record(), {"report": "11"}, RUN, "7")))
        from test_implement_guard import Revise
        comment = guard.revise_comment(Revise().ok(), 1, 3, RUN, ["a"], evidence=lines)
        # The links are on top, where CD sees there's a video; its chapters lead the dropdown's list.
        top, _, record = comment.partition(f"<details><summary>{guard.DETAILS}</summary>")
        self.assertEqual(at, 0)
        self.assertIn("\n\n**Browser evidence,** from this run, kept 90 days: [report, with the video](", top)
        self.assertNotIn("chapters", top)
        self.assertIn("### Browser evidence\n\n" + "\n".join(lines[1:4]), record)
        # Why none is shown is on top; with nothing uploaded, what each file shows is only in the dropdown.
        self.assertEqual(guard.evidence_parts(["- Not shown: a bad name. The run's artifacts still hold it."]),
                         (["", "**Browser evidence** isn't shown: a bad name. The run's artifacts still hold it."], []))
        self.assertEqual(guard.evidence_parts(["- Step 1, `a.png`: x"]), ([], ["- Step 1, `a.png`: x"]))
        self.assertEqual(guard.evidence_parts([]), ([], []))

    def test_chapters_that_dont_check_are_refused(self):
        good = {"step": 1, "at_ms": 10, "text": "Step 1: the board"}
        no_video = [{"file": "after.png", "step": 2, "shows": "the score stays at 0", "bug": True}]
        for bad in ({"chapters": [good], "files": no_video}, {"chapters": []}, {"chapters": [good] * 51},
                    {"chapters": [dict(good, at=1)]}, {"chapters": [dict(good, step=0)]},
                    {"chapters": [dict(good, step=False)]}, {"chapters": [good, dict(good, at_ms=9)]},
                    {"chapters": [dict(good, at_ms="10")]}, {"chapters": [dict(good, text="")]},
                    {"chapters": [dict(good, text="x" * 301)]}, {"chapters": "0:10 Step 1"}, {"chapters": None},
                    {"chapters": [dict(good, text="   ")]}, {"chapters": [dict(good, text="a\u202eb")]},
                    {"chapters": [dict(good, text="Step 1: ghp_" + "a" * 36)]}):
            with self.subTest(bad=json.dumps(bad)[:70]):
                lines = guard.evidence_lines(self.record(**bad), {"report": "11", "video": "12"}, RUN, "7")
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("- Not shown:"), lines)

    def test_every_chapter_is_checked_past_what_the_body_shows(self):
        chapters = [{"step": i + 1, "at_ms": i * 1000, "text": "Step %d: " % (i + 1) + "\u00e9!" * 145} for i in range(49)]
        for bad in ({"step": 50, "at_ms": 10, "text": "Step 50: before the last"}, {"step": 0, "at_ms": 99000, "text": "x"},
                    {"step": None, "at_ms": 99000, "text": "ghp_" + "a" * 36}):
            with self.subTest(bad=bad):
                lines = guard.evidence_lines(self.record(chapters=chapters + [bad]), {"report": "11", "video": "12"},
                                             RUN, "7")
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("- Not shown:"), lines)

    def test_chapters_the_record_couldnt_hold_are_left_to_the_report(self):
        chapters = [{"step": 1, "at_ms": 4920, "text": "Step 1: the board"}]
        note = {"file": "chapters.json", "why": "9 of its chapters didn't fit the record: the report lists them all"}
        lines = guard.evidence_lines(self.record(chapters=chapters, dropped=[note]), {"report": "11", "video": "12"}, RUN, "7")
        at = lines.index("  - `0:04` Step 1\\: the board")
        self.assertEqual(lines[at + 1], "  - And more, in the report.")

    def test_many_long_chapters_leave_the_rest_to_the_report(self):
        chapters = [{"step": i + 1, "at_ms": i * 1000, "text": "Step %d: " % (i + 1) + "\u00e9!" * 145} for i in range(50)]
        lines = guard.evidence_lines(self.record(chapters=chapters), {"report": "11", "video": "12"}, RUN, "7")
        shown = [l for l in lines if l.startswith("  - `")]
        self.assertLess(len(shown), 50)
        self.assertIn(f"  - And {50 - len(shown)} more, in the report.", lines)
        at = lines.index("- **The video's chapters,** where each caption first shows:")
        section = lines[at:at + len(shown) + 2]
        self.assertLessEqual(sum(len(l.encode()) + 1 for l in section), guard.MAX_EVIDENCE // 2)
        # Plain ones too: the heading and the pointer count.
        plain_ = [{"step": None, "at_ms": i, "text": "x" * 121} for i in range(50)]
        lines = guard.evidence_lines(self.record(chapters=plain_), {"report": "11", "video": "12"}, RUN, "7")
        at = lines.index("- **The video's chapters,** where each caption first shows:")
        end = next(i for i in range(at + 1, len(lines)) if not lines[i].startswith("  - "))
        self.assertLessEqual(sum(len(l.encode()) + 1 for l in lines[at:end]), guard.MAX_EVIDENCE // 2)

    def test_a_video_inside_the_report_is_linked_as_the_report(self):
        files = json.loads(self.record())["files"] + [{"file": "trace.zip", "step": 3, "shows": "the trace", "bug": False}]
        lines = guard.evidence_lines(self.record(video_in_report=True, files=files), {"report": "11", "trace": "13"},
                                     RUN, "7", "/srv/evidence")
        text = "\n".join(lines)
        self.assertIn(f"[report, with the video]({RUN}/artifacts/11), [Playwright trace]({RUN}/artifacts/13). "
                      "The report has the video, the screenshots and what each shows.", text)
        self.assertNotIn("[video]", text)
        self.assertNotIn("video (its upload failed)", text)
        self.assertIn("the archive keeps the report, at `/srv/evidence/app/7/123/` (the trace isn't kept)", text)
        # A video beside the report is linked, and archived, on its own; an older record has no video_in_report.
        text = "\n".join(guard.evidence_lines(self.record(), {"report": "11", "video": "12"}, RUN, "7", "/srv/evidence"))
        self.assertIn(f"[report]({RUN}/artifacts/11), [video]({RUN}/artifacts/12). The report has the screenshots", text)
        self.assertIn("the archive keeps the report and the video, at", text)
        # A record that says the video is inside the report when it kept no video isn't evidence.py's; nor is one that
        # still says what its files already do.
        for bad in ({"video_in_report": True, "files": json.loads(self.record())["files"][:1]},
                    {"video_in_report": True, "files": []}, {"video_in_report": 1}, {"report": True}):
            with self.subTest(bad=bad):
                self.assertTrue(guard.evidence_lines(self.record(**bad), {}, RUN, "7")[0].startswith("- Not shown:"))

    def test_an_id_that_isnt_a_number_is_no_link(self):
        text = "\n".join(guard.evidence_lines(self.record(), {"report": "11)](https://evil.example/x", "video": ""},
                                               RUN, "7"))
        self.assertNotIn("evil.example", text)
        self.assertIn("report (its upload failed)", text)
        self.assertNotIn("archive", text)

    def test_a_record_that_doesnt_check_turns_the_section_into_a_line(self):
        for rec in ("not json", self.record(files=[{"file": "../x.png", "step": 1, "shows": "x", "bug": False}]),
                    self.record(files=[{"file": "a.png", "step": 1, "shows": "x", "bug": False, "kind": "screenshot"}]),
                    self.record(dropped=[{"file": "x", "why": "ghp_" + "a" * 30}])):
            with self.subTest(rec=rec[:60]):
                lines = guard.evidence_lines(rec, {"report": "1"}, RUN, "7")
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("- Not shown:"))
        self.assertEqual(guard.evidence_lines("", {}, RUN, "7"), [])
        empty = json.dumps({"files": [], "dropped": []})
        self.assertEqual(guard.evidence_lines(empty, {}, RUN, "7"), [])

    def test_the_section_has_a_budget(self):
        files = [{"file": f"s{i}.png", "step": i + 1, "shows": "\U0001F600" * 300, "bug": False}
                 for i in range(30)]
        lines = guard.evidence_lines(self.record(files=files), {"report": "1"}, RUN, "7")
        self.assertLessEqual(len("\n".join(lines).encode()), guard.MAX_EVIDENCE + 200)
        self.assertRegex(lines[-1], r"^- And \d+ more, in the report\.$")

    def test_only_ascii_digits_make_a_link(self):
        text = "\n".join(guard.evidence_lines(self.record(), {"report": "\u0661\u0662", "video": "12\n"}, RUN, "7"))
        self.assertNotIn("/artifacts/", text)

    def test_a_record_of_the_wrong_shape_never_raises(self):
        for rec in ('{"files": [{"file": "a.png", "step": ["1"], "shows": "x", "bug": false}], "dropped": []}',
                    "[" * 5000 + "]" * 5000, "null"):
            with self.subTest(rec=rec[:40]):
                lines = guard.evidence_lines(rec, {"report": "1"}, RUN, "7")
                self.assertTrue(lines[0].startswith("- Not shown:"))

    def test_captions_are_literal(self):
        lines = guard.evidence_lines(self.record(files=[{"file": "a.png", "step": 1, "shows": "# heading [link](x) <b>",
                                                         "bug": False}]), {"report": "1"}, RUN, "7")
        self.assertNotIn("[link](x)", lines[-2])
        self.assertIn("\\#", lines[-2])


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class Policy(unittest.TestCase):
    def test_uploads_from_an_agent_job(self):
        ok = [{"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/implement/implement.bundle"}},
              {"uses": policy.UPLOAD + "x", "with": {"path": "${{ steps.claude.outputs.execution_file }}"}},
              {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/evidence/evidence-video.webm",
                                                     "archive": False}}]
        self.assertEqual(policy.upload_failures("j", ok, True), [])
        for step in ({"uses": policy.UPLOAD + "x", "with": {"path": ".factory/evidence"}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ github.workspace }}/x"}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/../__w/x"}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/a\n.factory"}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/evidence/x.html", "archive": "false"}}):
            with self.subTest(step=step):
                self.assertTrue(policy.upload_failures("j", [step], True))
        # Spellings GitHub reads the same way, and an archive input that's an expression.
        for step in ({"uses": "Actions/Upload-Artifact@x", "with": {"path": ".factory/evidence"}},
                     {"uses": policy.UPLOAD + "x", "with": {"Path": "${{ github.workspace }}/x"}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/x.html", "Archive": False}},
                     {"uses": policy.UPLOAD + "x", "with": {"path": "${{ runner.temp }}/x.html", "archive": "${{ false }}"}}):
            with self.subTest(step=step):
                self.assertTrue(policy.upload_failures("j", [step], True))
        # A job without an agent may upload its own files, but never unzipped.
        self.assertEqual(policy.upload_failures("j", [{"uses": policy.UPLOAD + "x", "with": {"path": "fixtures"}}], False), [])
        self.assertTrue(policy.upload_failures("j", [{"uses": policy.UPLOAD + "x",
                                                      "with": {"path": "report.html", "archive": False}}], False))

    @unittest.skipUnless((FACTORY / "factory.json").exists(), "needs the project's factory.json")
    def test_the_smoke_job_runs_the_probe_in_implements_sandbox(self):
        self.assertEqual(policy.configure(FACTORY), [])
        smoke = yaml.safe_load(render.render_all(FACTORY, FACTORY / "templates")["factory-smoke.yml"])
        job = smoke["jobs"]["browser-host"]
        self.assertEqual(policy.job_failures("browser-host", job, smoke.get("env") or {}, FACTORY,
                                             "factory-smoke.yml", set()), [])
        steps = job["steps"]
        agent = next(s for s in steps if str(s.get("uses", "")).startswith(policy.ACTION))
        self.assertIn("implement-sandbox.settings.json", agent["with"]["settings"])
        # No secret where the project's code runs: the install.
        install = [s for s in steps if 'agent_job.sh" workspace' in str(s.get("run", ""))]
        self.assertEqual(len(install), 1)
        for step in install:
            self.assertNotIn("secrets.", json.dumps(step), step.get("name"))
        self.assertNotIn("secrets.", json.dumps(job.get("env") or {}))


if __name__ == "__main__":
    unittest.main()
