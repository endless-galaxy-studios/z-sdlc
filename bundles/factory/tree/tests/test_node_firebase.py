"""The node-firebase stack profile (profiles/node-firebase/): agent_job.sh services' third argument, `record` (the
workspace's packages and the checks each can run), `verify`, `install.sh`, `with-test-services` and
`test-services.sh`'s input and listener checks. The rest of test-services.sh needs root, bubblewrap and the image's
emulators: it is proven in the job image (process/factory.md, Stack Profiles), not here."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
PROFILE = FACTORY / "profiles" / "node-firebase"
NEEDS_JQ = unittest.skipUnless(shutil.which("jq"), "needs jq")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null"]


def write(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def services_function(name):
    """One function of test-services.sh, as written there."""
    m = re.search(rf"^{name}\(\) {{\n.*?^}}\n", (PROFILE / "test-services.sh").read_text(), re.S | re.M)
    assert m, name
    return m.group(0)


def package(root, directory, scripts=(), deps=(), name=None, tsconfig=False, files=()):
    d = pathlib.Path(root) / directory
    manifest = {"name": name or "@acme/" + directory.rsplit("/", 1)[-1], "scripts": {s: "x" for s in scripts}}
    if deps:
        manifest["devDependencies"] = {dep: "workspace:*" for dep in deps}
    write(d / "package.json", json.dumps(manifest))
    if tsconfig:
        write(d / "tsconfig.json", "{}")
    for f in files:
        write(d / f, "")
    return d


class Workspace(unittest.TestCase):
    """A git repository with a pnpm workspace, and the profile's record, as /opt/factory has it."""

    WORKSPACE = "packages:\n  - 'packages/*'\n  - \"tests/rules\"   # the rules suite\nonlyBuiltDependencies:\n  - esbuild\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.opt = self.root / "opt"
        self.opt.mkdir()
        shutil.copy(PROFILE / "record", self.opt)
        write(self.repo / "package.json", json.dumps({"private": True, "scripts": {"build": "all", "test": "all"}}))
        write(self.repo / "pnpm-workspace.yaml", self.WORKSPACE)

    def commit(self):
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run([*GIT, "commit", "-q", "-m", "x"], cwd=self.repo, check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True,
                              check=True).stdout.strip()

    def record(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-I", str(self.opt / "record"), *args], cwd=cwd or self.repo,
                              capture_output=True, text=True)

    def recorded(self, node="."):
        r = self.record("record", node)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def conf(self, lines):
        return write(self.root / "verify.conf", "\n".join(lines) + "\n")


class Record(Workspace):
    def test_finds_the_packages_the_checks_and_the_build_order(self):
        package(self.repo, "packages/lib", ("build", "lint", "test"), tsconfig=True, files=("eslint.config.mjs",))
        package(self.repo, "packages/api", ("build", "test", "lint", "typecheck"), deps=("@acme/lib",), tsconfig=True,
                files=("vitest.config.mts",))
        package(self.repo, "packages/web", ("build", "test"), deps=("@acme/lib",), tsconfig=True,
                files=("vite.config.ts",))
        # A build script and no Vite config: no vite check. A package with no check at all isn't listed.
        package(self.repo, "packages/blog", ("build",))
        package(self.repo, "packages/notes", ())
        package(self.repo, "tests/rules", ("test",), deps=("@acme/lib",))
        # Not a package: no package.json, and a directory the globs don't name.
        (self.repo / "packages" / "empty").mkdir()
        package(self.repo, "other/thing", ("test",))
        base = self.commit()
        lines = self.recorded()
        self.assertEqual(lines[0], f"base={base}")
        # Only lib is depended on, and it builds: web and api consume it. The root's scripts are never a package.
        self.assertEqual(lines[1], "build=packages/lib")
        self.assertEqual([ln for ln in lines if ln.startswith("package=")], [
            "package=packages/api lint typecheck test",
            "package=packages/lib lint test",
            "package=packages/web test vite",
            "package=tests/rules test"])
        self.assertEqual(len(lines), 6)
        self.assertFalse([ln for ln in lines if "blog" in ln or "notes" in ln or "other" in ln or "empty" in ln])

    def test_orders_the_builds_by_dependency(self):
        package(self.repo, "packages/a", ("build",), deps=("@acme/b",), tsconfig=True)
        package(self.repo, "packages/b", ("build",), deps=("@acme/c",), tsconfig=True)
        package(self.repo, "packages/c", ("build",), tsconfig=True)
        package(self.repo, "packages/d", ("test",), deps=("@acme/a",))
        self.commit()
        self.assertIn("build=packages/c packages/b packages/a", self.recorded())

    def test_a_dependency_without_a_tsconfig_or_a_build_script_isnt_built(self):
        package(self.repo, "packages/plugin", ("lint",), tsconfig=True)
        package(self.repo, "packages/types", ("build",))
        package(self.repo, "packages/app", ("test",), deps=("@acme/plugin", "@acme/types"))
        self.commit()
        self.assertIn("build=", self.recorded())

    def test_refuses_a_build_cycle(self):
        package(self.repo, "packages/a", ("build",), deps=("@acme/b",), tsconfig=True)
        package(self.repo, "packages/b", ("build",), deps=("@acme/a",), tsconfig=True)
        self.commit()
        r = self.record("record", ".")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cycle", r.stderr)

    def test_refuses_what_it_cannot_read_safely(self):
        package(self.repo, "packages/a", ("test",))
        self.commit()
        for text, why in (("packages:\n  - 'packages/*'\n  - '!packages/a'\n", "isn't supported"),
                          ("packages:\n  - 'packages/**'\n", "isn't supported"),
                          ("packages:\n  - '../elsewhere'\n", "isn't supported"),
                          ("packages: ['packages/*']\n", "block list"),
                          ("other:\n  - x\n", "no packages:")):
            with self.subTest(text=text):
                write(self.repo / "pnpm-workspace.yaml", text)
                r = self.record("record", ".")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(why, r.stderr)

    def test_refuses_a_directory_name_that_could_carry_a_command(self):
        package(self.repo, "packages/a b", ("test",))
        self.commit()
        r = self.record("record", ".")
        self.assertEqual(r.returncode, 2)
        self.assertIn("outside A-Za-z0-9._-/", r.stderr)

    def test_an_unindented_list_is_read(self):
        package(self.repo, "packages/a", ("test",))
        write(self.repo / "pnpm-workspace.yaml", "packages:\n- 'packages/*'\n# a comment\nonlyBuiltDependencies:\n- esbuild\n")
        self.commit()
        self.assertIn("package=packages/a test", self.recorded())

    def test_an_empty_item_or_a_package_json_that_is_not_an_object_is_refused(self):
        package(self.repo, "packages/a", ("test",))
        self.commit()
        write(self.repo / "pnpm-workspace.yaml", "packages:\n  - \n")
        r = self.record("record", ".")
        self.assertEqual(r.returncode, 2)
        self.assertIn("empty packages: item", r.stderr)
        write(self.repo / "pnpm-workspace.yaml", self.WORKSPACE)
        for text in ("[]", "42", "null", '"x"'):
            with self.subTest(text=text):
                write(self.repo / "packages/a/package.json", text)
                r = self.record("record", ".")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("isn't a JSON object", r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_the_usage_message_is_the_usage_block(self):
        r = self.record("bogus")
        self.assertEqual(r.returncode, 2)
        self.assertIn("python3 -I record record <node dir>", r.stderr)

    def test_refuses_a_checkout_with_no_commit(self):
        package(self.repo, "packages/a", ("test",))
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        r = self.record("record", ".")
        self.assertEqual(r.returncode, 2)
        self.assertIn("base", r.stderr)

    def test_a_node_directory_below_the_root_prefixes_the_package_directories(self):
        sub = self.repo / "js"
        write(sub / "pnpm-workspace.yaml", "packages:\n  - 'packages/*'\n")
        package(sub, "packages/a", ("test",))
        self.commit()
        self.assertIn("package=js/packages/a test", self.recorded("js"))

class VerifyNodeFirebase(Workspace):
    """verify, from a directory that holds it, a verify.conf and a stand-in with-test-services."""

    CONF = ["python=.", "node=.", "database=demo-app", "base=" + "a" * 40, "build=packages/lib",
            "package=packages/lib lint test", "package=packages/api lint typecheck test", "package=packages/web test vite",
            "package=tests/Firestore_Rules test"]

    def setUp(self):
        super().setUp()
        self.dir = self.root / "factory"
        self.dir.mkdir()
        write(self.dir / "verify", (PROFILE / "verify").read_text())
        (self.dir / "verify").chmod(0o755)
        self.set_conf(self.CONF)

    def set_conf(self, lines):
        write(self.dir / "verify.conf", "\n".join(lines) + "\n")

    def verify(self, *args, env=None):
        return subprocess.run(["bash", str(self.dir / "verify"), *args], capture_output=True, text=True, cwd=self.dir,
                              env=env)

    def printed(self, *areas):
        r = self.verify("--print", *areas)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_the_projects_gates_end_the_default_set_when_listed(self):
        self.assertFalse([ln for ln in self.printed() if ln.startswith("gates")])
        shutil.copy(FACTORY / "verify-gates", self.dir)
        self.set_conf(self.CONF + ["gate=true"])
        self.assertEqual(self.printed()[-1], f"gates: {self.dir}/verify-gates")
        self.assertEqual(self.printed("gates")[-1], f"gates: {self.dir}/verify-gates")

    def test_print_shows_the_build_first_and_each_package_s_checks(self):
        lines = self.printed()
        wrap = f"{self.dir}/with-test-services"
        self.assertTrue(lines[0].startswith("note: "))
        self.assertEqual(lines[1], "build packages/lib: cd packages/lib && node_modules/.bin/tsc -p tsconfig.json")
        self.assertEqual(lines[2], "lint packages/lib: cd packages/lib && node_modules/.bin/eslint . --max-warnings 0")
        self.assertEqual(lines[3], "lint packages/api: cd packages/api && node_modules/.bin/eslint . --max-warnings 0")
        self.assertEqual(lines[4], "typecheck packages/api: cd packages/api && node_modules/.bin/tsc --noEmit -p tsconfig.json")
        test = lines[6]
        self.assertTrue(test.startswith(f"test packages/api: {wrap} bash -c '"), test)
        self.assertIn(f"{self.dir}/verify __reset demo-app-api && cd packages/api && GCLOUD_PROJECT=demo-app-api "
                      "node_modules/.bin/vitest run --maxWorkers=", test)
        # The namespace is the package directory's name, lowercased, with anything else as '-'.
        self.assertTrue(any("__reset demo-app-firestore-rules && cd tests/Firestore_Rules" in ln for ln in lines))
        # lint, typecheck and test only: vite is its own area.
        self.assertFalse([ln for ln in lines if ln.startswith("vite ") or ln.startswith("changed ")])

    def test_max_workers_is_between_one_and_two(self):
        for ln in self.printed("test"):
            if ln.startswith("test "):
                n = int(ln.rsplit("--maxWorkers=", 1)[1].split("'")[0].split()[0])
                self.assertIn(n, (1, 2))

    def test_vite_and_changed_are_areas_of_their_own(self):
        vite = self.printed("vite")
        self.assertEqual(len([ln for ln in vite if ln.startswith("vite ")]), 1)
        self.assertIn("cd packages/web && NODE_OPTIONS=--max-old-space-size=4096 node_modules/.bin/vite build",
                      [ln for ln in vite if ln.startswith("vite ")][0])
        changed = [ln for ln in self.printed("changed") if ln.startswith("changed ")]
        self.assertEqual(len(changed), 4)
        for ln in changed:
            self.assertIn(f"--changed {'a' * 40} --passWithNoTests", ln)
            self.assertIn("vitest run", ln)

    def test_changed_needs_the_recorded_base(self):
        self.set_conf([ln for ln in self.CONF if not ln.startswith("base=")])
        self.assertIn("no base= line", "\n".join(self.printed("changed")))

    def test_an_area_no_package_has_is_refused(self):
        self.set_conf([ln for ln in self.CONF if "web" not in ln])
        r = self.verify("--print", "vite")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no package has a vite check", r.stderr)

    def test_a_line_verify_uses_with_the_wrong_shape_is_refused(self):
        for line in ("package=packages/x lint; touch y", "package=../x lint", "package=packages/../x lint",
                     "build=packages/a ../b", "base=zzz", "node=/etc", "python=../up", "database=Demo;x"):
            with self.subTest(line=line):
                self.set_conf([*self.CONF, line])
                r = self.verify("--print")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("can't use safely", r.stderr)
        # The internal subcommands read it too.
        self.set_conf([*self.CONF, "base=zzz"])
        self.assertEqual(self.verify("__reset", "demo-app-api").returncode, 2)

    def test_a_key_verify_does_not_use_is_ignored_and_reaches_no_command(self):
        for line in ("extra=1", "packages/a:other=1", "garbage", "some:thing=x", "future_key=; touch y", "x y=1",
                     "package_extra=1", "extra=2"):
            with self.subTest(line=line):
                self.set_conf([*self.CONF, line])
                r = self.verify("--print")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("touch y", r.stdout)

    def test_a_second_line_for_a_key_read_once_is_refused(self):
        for line in ("python=.", "node=.", "database=demo-other", "base=" + "b" * 40, "build=packages/lib"):
            with self.subTest(line=line):
                self.set_conf([*self.CONF, line])
                r = self.verify("--print")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn(f"has a second {line.split('=')[0]} line", r.stderr)
        # Several package= lines are how record writes the packages; an unused key without a package may repeat.
        self.set_conf([*self.CONF, "extra=1", "extra=2"])
        self.assertEqual(self.verify("--print").returncode, 0)

    def test_a_check_that_reads_stdin_cannot_swallow_the_next_one(self):
        marker = self.dir / "second-ran"
        write(self.dir / "packages/x/node_modules/.bin/tsc", "#!/usr/bin/env bash\ncat > /dev/null\n").chmod(0o755)
        write(self.dir / "packages/y/node_modules/.bin/tsc", f"#!/usr/bin/env bash\ntouch {marker}\n").chmod(0o755)
        write(self.dir / "packages/z/node_modules/.bin/tsc", f"#!/usr/bin/env bash\ntouch {marker}.z\n").chmod(0o755)
        self.set_conf(["python=.", "node=.", "database=demo-app", "build=", "package=packages/x typecheck",
                       "package=packages/y typecheck", "package=packages/z typecheck"])
        r = self.verify("typecheck")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(marker.exists(), "the check after the one that read stdin never ran")
        self.assertTrue(pathlib.Path(str(marker) + ".z").exists())
        self.assertIn("verify: passed: typecheck", r.stdout)

    def probe_env(self, private_status=403, localhost_status=502, node_drains_stdin=False):
        """Stand-ins for what the probe calls. curl answers the emulators (200) and, for a call that names the proxy with
        -x, the CONNECT status of the target (private_status for 127.0.0.2, localhost_status for localhost); it records
        its arguments, one call a line, joined by |. node, java, firebase and git succeed quietly."""
        bin_ = self.root / "pbin"
        bin_.mkdir(exist_ok=True)
        self.curl_log = self.root / "probe-curl.log"
        write(bin_ / "curl", '#!/usr/bin/env bash\n'
                             f'( IFS="|"; echo "$*" ) >> {self.curl_log}\n'
                             'case " $* " in *" -x "*)\n'
                             f'  case " $* " in *127.0.0.2*) printf {private_status};; *) printf {localhost_status};; esac; exit 0;; esac\n'
                             'case " $* " in *" -w "*) printf 200; exit 0;; esac\n'
                             'exit 7\n').chmod(0o755)
        drain = "cat > /dev/null; " if node_drains_stdin else ""
        self.node_log = self.root / "probe-node.log"
        write(bin_ / "node", '#!/usr/bin/env bash\ncase "$1" in --version) echo v22.0.0; exit 0;; esac\n'
                             + (f'{drain}echo "$PWD" >> {self.node_log}; exit 1\n' if node_drains_stdin else "exit 0\n")).chmod(0o755)
        write(bin_ / "java", '#!/usr/bin/env bash\necho \'openjdk version "21.0.1" 2025-01-01\' >&2\n').chmod(0o755)
        write(bin_ / "firebase", "#!/usr/bin/env bash\necho 15.22.4\n").chmod(0o755)
        write(bin_ / "git", "#!/usr/bin/env bash\nexit 0\n").chmod(0o755)
        return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HTTP_PROXY": "http://203.0.113.7:3128",
                # as with-test-services exports it: curl honours it even with -x unless --noproxy '' overrides it
                "NO_PROXY": "127.0.0.1,localhost"}

    def probe(self, **kwargs):
        write(self.dir / "firebase.json", "{}")
        (self.dir / "packages/lib").mkdir(parents=True, exist_ok=True)
        self.set_conf(["python=.", "node=.", "database=demo-app", "build=", "package=packages/lib test"])
        return self.verify("__probe", env=self.probe_env(**kwargs))

    def test_the_probe_decides_on_the_connect_status_and_overrides_no_proxy(self):
        r = self.probe()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for line in ("private: CONNECT localhost:4400 refused (502)", "private: CONNECT localhost:4500 refused (502)",
                     "private: CONNECT localhost:9150 refused (502)", "private: CONNECT 127.0.0.2:4400 denied (403)",
                     "probe-ok"):
            self.assertIn(line, r.stdout)
        # Every call that names the proxy overrides NO_PROXY, which would otherwise send it to the sandbox's own loopback.
        proxied = [c for c in self.curl_log.read_text().splitlines() if "|-x|" in f"|{c}|"]
        self.assertEqual(len(proxied), 4, proxied)
        for call in proxied:
            self.assertIn("--noproxy||", call)
            self.assertIn("%{http_connect}", call)

    def test_the_probe_fails_when_the_proxy_tunnels_to_a_hub_port(self):
        r = self.probe(localhost_status=200)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("CONNECT localhost:4400 is answered through the sandbox proxy", r.stderr)
        self.assertNotIn("probe-ok", r.stdout)

    def test_the_probe_fails_unless_the_proxy_denies_the_private_address_with_403(self):
        for status in (200, 502, "000"):
            with self.subTest(status=status):
                r = self.probe(private_status=status)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("answered CONNECT 127.0.0.2:4400", r.stderr)
                self.assertNotIn("probe-ok", r.stdout)

    def test_the_probe_s_resolve_loop_does_not_read_stdin_either(self):
        # A node that drains stdin must not swallow the lines of the loop that calls it.
        for p in "abc":
            (self.dir / "packages" / p).mkdir(parents=True, exist_ok=True)
        self.set_conf(["python=.", "node=.", "database=demo-app", "build=", "package=packages/a test",
                       "package=packages/b test", "package=packages/c test"])
        write(self.dir / "firebase.json", "{}")
        r = self.verify("__probe", env=self.probe_env(node_drains_stdin=True))
        self.assertEqual(len(self.node_log.read_text().splitlines()), 3, "the resolve loop skipped a package")

    def test_a_reset_puts_the_storage_rules_back(self):
        rules = write(self.root / "storage.rules", 'rules_version = "2";\nservice firebase.storage {}\n')
        env, log = self.stub_curl([200, 200])
        stdin_log = self.root / "curl-stdin"
        # The stub's `--data @-` body is what the PUT sent.
        stub = self.root / "bin" / "curl"
        stub.write_text(stub.read_text().replace('echo "$*" >> ' + str(log), 'echo "$*" >> ' + str(log) +
                                                 '\ncase " $* " in *" @- "*) cat >> ' + str(stdin_log) + ';; esac'))
        r = self.verify("__reset", "demo-app-api", env={**env, "VERIFY_STORAGE_RULES": str(rules)})
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = log.read_text().splitlines()
        self.assertTrue(any("-X PUT" in c and "http://127.0.0.1:9199/internal/setRules" in c for c in calls), calls)
        body = json.loads(stdin_log.read_text())
        self.assertEqual(body, {"rules": {"files": [{"name": "storage.rules", "content": rules.read_text()}]}})
        # With no rules file there is nothing to put back.
        # A missing copy is an error (test-services.sh writes it before the emulators start), and nothing is put back.
        calls_before = len(log.read_text().splitlines())
        r = self.verify("__reset", "demo-app-api", env={**env, "VERIFY_STORAGE_RULES": str(self.root / "none")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("Storage rules copy", r.stderr)
        new_calls = log.read_text().splitlines()[calls_before:]
        self.assertFalse([c for c in new_calls if "setRules" in c], new_calls)

    def test_unknown_area_missing_conf_and_the_other_profiles_areas(self):
        self.assertEqual(self.verify("everything").returncode, 2)
        self.assertEqual(self.verify("python").returncode, 2)
        self.assertEqual(self.verify("node").returncode, 2)
        self.set_conf([])
        self.assertEqual(self.verify("--print").returncode, 2)

    def test_runs_every_area_and_reports_the_failures(self):
        # Stand-ins: a wrapper that runs its command; no package directory exists, so every check fails.
        write(self.dir / "with-test-services", '#!/usr/bin/env bash\nexec "$@"\n').chmod(0o755)
        r = self.verify("lint", "typecheck")
        self.assertEqual(r.returncode, 1)
        for label in ("build packages/lib", "lint packages/api", "lint packages/lib", "typecheck packages/api"):
            self.assertIn(f"== verify {label}:", r.stdout)
        self.assertIn("verify: failed: build packages/lib lint packages/lib lint packages/api typecheck packages/api",
                      " ".join(r.stdout.split()))

    def test_a_run_that_passes_exits_zero_and_says_so(self):
        write(self.dir / "with-test-services", '#!/usr/bin/env bash\nexec "$@"\n').chmod(0o755)
        write(self.dir / "packages/x/node_modules/.bin/tsc", "#!/usr/bin/env bash\nexit 0\n").chmod(0o755)
        self.set_conf(["python=.", "node=.", "database=demo-app", "build=", "package=packages/x typecheck"])
        r = self.verify("typecheck")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("== verify typecheck packages/x:", r.stdout)
        self.assertIn("verify: passed: typecheck", r.stdout)

    def test_max_workers_is_capped_at_two_and_follows_a_smaller_cgroup_limit(self):
        def workers(cpu, memory):
            cg = self.root / "cgroup"
            cg.mkdir(exist_ok=True)
            (cg / "cpu.max").write_text(cpu + "\n")
            (cg / "memory.max").write_text(memory + "\n")
            r = self.verify("--print", "test", env={**os.environ, "VERIFY_CGROUP_DIR": str(cg)})
            line = [ln for ln in r.stdout.splitlines() if ln.startswith("test packages/api")][0]
            return int(line.rsplit("--maxWorkers=", 1)[1].split("'")[0].split()[0])
        gib = 1024 ** 3
        self.assertEqual(workers("max 100000", "max"), 2)               # no limit it can see: the cap
        self.assertEqual(workers("400000 100000", str(10 * gib)), 2)    # a bigger quota: still the cap
        self.assertEqual(workers("800000 100000", str(3 * gib)), 2)     # memory: 3 GiB / 1.5 GiB
        self.assertEqual(workers("100000 100000", "max"), 1)            # one CPU: one worker
        self.assertEqual(workers("50000 100000", "max"), 1)             # half a CPU, rounded up
        self.assertEqual(workers("800000 100000", str(2 * gib)), 1)     # memory: 2 GiB / 1.5 GiB
        self.assertEqual(workers("800000 100000", str(gib)), 1)         # never fewer than one

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_probe_finds_the_firestore_client_through_firebase_admin(self):
        # A package that declares only firebase-admin, whose exports map leaves out ./package.json (the real ones do),
        # with its own nested @google-cloud/firestore beside it, as pnpm lays it out.
        text = (PROFILE / "verify").read_text()
        js = text.split("grpc_js='", 1)[1].split("'\n", 1)[0]
        pkg = self.root / "pkg"
        admin = pkg / "node_modules/firebase-admin"
        write(admin / "package.json", json.dumps({"name": "firebase-admin", "main": "./lib/index.js",
                                                  "exports": {".": {"require": "./lib/index.js"}}}))
        write(admin / "lib/index.js", "module.exports = {};\n")
        write(admin / "node_modules/@google-cloud/firestore/package.json",
              json.dumps({"name": "@google-cloud/firestore", "main": "index.js"}))
        write(admin / "node_modules/@google-cloud/firestore/index.js", "exports.Firestore = class Firestore {};\n")
        r = subprocess.run(["node", "-e", js, "--", "--resolve"], cwd=pkg, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        # And with neither, it doesn't resolve.
        shutil.rmtree(admin)
        r = subprocess.run(["node", "-e", js, "--", "--resolve"], cwd=pkg, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)

    def test_probe_builds_nothing_and_runs_the_internal_probe_under_the_wrapper(self):
        lines = self.printed("probe")
        self.assertEqual(lines[1], f"probe: {self.dir}/with-test-services {self.dir}/verify __probe")
        self.assertFalse([ln for ln in lines if ln.startswith("build ")])

    def test_reset_refuses_a_project_id_that_is_not_plain(self):
        r = self.verify("__reset", "x;touch y")
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.dir / "y").exists())

    def stub_curl(self, codes):
        """A curl that answers each request with the next code from `codes` (status for -w) and logs its arguments."""
        bin_ = self.root / "bin"
        bin_.mkdir(exist_ok=True)
        log = self.root / "curl.log"
        script = (f'#!/usr/bin/env bash\necho "$*" >> {log}\n'
                  f'codes=({" ".join(str(c) for c in codes)})\n'
                  f'n=$(wc -l < {log}); c=${{codes[$((n - 1))]:-200}}\n'
                  'case " $* " in *" -w "*) printf "%s" "$c";; esac\n'
                  '[ "$c" = 000 ] && exit 7\nexit 0\n')
        write(bin_ / "curl", script).chmod(0o755)
        return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}, log

    def test_reset_clears_the_project_and_storage_through_the_emulators_ports(self):
        env, log = self.stub_curl([200, 200])
        rules = write(self.root / "storage.rules", "rules\n")
        r = self.verify("__reset", "demo-app-api", env={**env, "VERIFY_STORAGE_RULES": str(rules)})
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = log.read_text().splitlines()
        self.assertTrue(all("--noproxy *" in c for c in calls), calls)
        self.assertTrue(any("-X DELETE http://127.0.0.1:8180/emulator/v1/projects/demo-app-api/databases/(default)/documents" in c
                            for c in calls), calls)
        self.assertTrue(any("-X POST http://127.0.0.1:9199/internal/reset" in c for c in calls), calls)

    def test_a_stopped_emulator_is_said_plainly(self):
        env, _ = self.stub_curl(["000"])
        r = self.verify("__reset", "demo-app-api", env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("the emulators stopped (agent code may have called /shutdown or crashed one)", r.stderr)


class WithTestServices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        shutil.copy(PROFILE / "with-test-services", self.dir)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if k.upper() not in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "GCLOUD_PROJECT")}

    def run_wrapper(self, conf, env=None):
        if conf is not None:
            (self.dir / "verify.conf").write_text(conf)
        cmd = 'echo "$FIRESTORE_EMULATOR_HOST|$FIREBASE_STORAGE_EMULATOR_HOST|$STORAGE_EMULATOR_HOST|$GCLOUD_PROJECT|$NO_PROXY|$no_proxy"'
        return subprocess.run(["bash", str(self.dir / "with-test-services"), "bash", "-c", cmd], capture_output=True,
                              text=True, env=env or self.env)

    def test_exports_the_emulators_settings_for_a_demo_project(self):
        r = self.run_wrapper("database=demo-app\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "127.0.0.1:8180|127.0.0.1:9199|http://127.0.0.1:9199|demo-app|127.0.0.1,localhost|127.0.0.1,localhost")

    def test_a_package_s_own_project_id_wins(self):
        r = self.run_wrapper("database=demo-app\n", env={**self.env, "GCLOUD_PROJECT": "demo-app-api"})
        self.assertEqual(r.stdout.strip().split("|")[3], "demo-app-api")

    def test_exports_nothing_for_a_project_that_is_not_a_demo_one(self):
        for conf in ("database=app\n", "database=acme-prod\n", "", None):
            with self.subTest(conf=conf):
                r = self.run_wrapper(conf)
                self.assertEqual(r.stdout.strip().split("|")[:4], ["", "", "", ""])

    def test_appends_to_the_proxy_exclusions_the_sandbox_set(self):
        r = self.run_wrapper("database=demo-app\n", env={**self.env, "NO_PROXY": "10.0.0.0/8", "no_proxy": "internal"})
        fields = r.stdout.strip().split("|")
        self.assertEqual(fields[4:], ["127.0.0.1,localhost,10.0.0.0/8", "127.0.0.1,localhost,internal"])

    def test_forwards_each_port_through_the_sandbox_proxy_only_when_there_is_one(self):
        log = self.dir / "socat.log"
        for tool, body in (("socat", f'echo "$*" >> {log}\n'), ("sleep", "")):
            (self.bin / tool).write_text("#!/usr/bin/env bash\n" + body)
            (self.bin / tool).chmod(0o755)
        env = {**self.env, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        self.run_wrapper("database=demo-app\n", env=env)
        self.assertFalse(log.exists())
        r = self.run_wrapper(None, env={**env, "HTTP_PROXY": "http://sess:tok@203.0.113.7:3128"})
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = sorted(log.read_text().splitlines())
        self.assertEqual(calls, [
            f"TCP-LISTEN:{p},bind=127.0.0.1,fork,reuseaddr,nodelay PROXY:203.0.113.7:localhost:{p},proxyport=3128,proxyauth=sess:tok,nodelay"
            for p in (6432, 8180, 9199)])
        # Never the hub, logging or websocket ports.
        for port in ("4400", "4500", "9150"):
            self.assertNotIn(port, " ".join(calls))


class InstallNodeFirebase(unittest.TestCase):
    """install.sh: pnpm in the workspace root with its store and caches in .factory/, with a stand-in for pnpm."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.ws, self.bin, self.calls = root / "ws", root / "bin", root / "calls"
        self.ws.mkdir()
        self.bin.mkdir()
        write(self.bin / "pnpm", f'#!/usr/bin/env bash\necho "pnpm $(basename "$PWD") $*" >> {self.calls}\n').chmod(0o755)
        write(self.ws / ".gitignore", ".factory/\n")
        subprocess.run(["git", "init", "-q"], cwd=self.ws, check=True)
        write(self.ws / "firebase.json", "{}")
        write(self.ws / "js/pnpm-lock.yaml", "")
        write(self.ws / "js/pnpm-workspace.yaml", "packages:\n  - 'p/*'\n")
        self.env_file = write(root / "github_env", "")

    def install(self, firebase_dir=".", node_dir="js"):
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(self.ws),
               "GITHUB_ENV": str(self.env_file)}
        return subprocess.run(["bash", str(PROFILE / "install.sh"), firebase_dir, node_dir], cwd=self.ws, env=env,
                              capture_output=True, text=True)

    def test_installs_the_workspace_with_the_store_in_the_checkout(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), [
            f"pnpm js install --frozen-lockfile --store-dir {self.ws}/.factory/pnpm-store --reporter=append-only"])
        settings = self.env_file.read_text().splitlines()
        self.assertIn(f"XDG_CACHE_HOME={self.ws}/.factory/cache", settings)
        self.assertIn(f"XDG_CONFIG_HOME={self.ws}/.factory/config", settings)
        self.assertTrue((self.ws / ".factory/cache").is_dir())

    def test_refuses_a_project_that_does_not_ignore_the_factory_directory(self):
        (self.ws / ".gitignore").write_text("node_modules/\n")
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn(".factory/ isn't gitignored", r.stderr)
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.ws / ".factory").exists())

    def test_refuses_what_it_cannot_install(self):
        for firebase_dir, node_dir, why in ((".", "nope", "pnpm-lock.yaml"), ("js", "js", "firebase.json")):
            with self.subTest(why=why):
                r = self.install(firebase_dir, node_dir)
                self.assertEqual(r.returncode, 1)
                self.assertIn(why, r.stderr)
        (self.ws / "js/pnpm-workspace.yaml").unlink()
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("pnpm-workspace.yaml", r.stderr)
        self.assertFalse(self.calls.exists())


@NEEDS_JQ
class TestServicesInputs(unittest.TestCase):
    """test-services.sh refuses a bad input before it starts anything (the rest needs root, bubblewrap and the image's
    emulators)."""

    RULES = {"firestore": {"rules": "firestore.rules"}, "storage": {"rules": "storage.rules"},
             "emulators": {"firestore": {"port": 8180}, "storage": {"port": 9199}}}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = pathlib.Path(self.tmp.name)
        self.jars = self.ws / "jars"
        for jar in ("cloud-firestore-emulator-v1.21.0.jar", "cloud-storage-rules-runtime-v1.1.3.jar"):
            write(self.jars / jar, "")
        write(self.ws / "firestore.rules", "")
        write(self.ws / "storage.rules", "")
        self.set_firebase(self.RULES)

    def set_firebase(self, config, directory="."):
        write(self.ws / directory / "firebase.json", json.dumps(config))

    def run_script(self, db="demo-app", directory=".", jars=None):
        env = {**os.environ, "GITHUB_WORKSPACE": str(self.ws), "FIREBASE_EMULATORS_PATH": str(jars or self.jars)}
        return subprocess.run(["bash", str(PROFILE / "test-services.sh"), str(self.ws / ".factory/db"), db, directory],
                              capture_output=True, text=True, env=env)

    def refused(self, why, **kwargs):
        r = self.run_script(**kwargs)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(why, r.stderr)

    def test_the_project_id_must_be_a_demo_one(self):
        for db in ("app", "demo-", "demo-UPPER", "demo-" + "a" * 21, "demo-a;b", "acme-prod"):
            with self.subTest(db=db):
                self.refused("bad project id", db=db)

    def test_the_firebase_directory_must_be_plain_and_below_the_workspace(self):
        for directory in ("/etc", "../x", "a/../../x", "a b", "a;b"):
            with self.subTest(directory=directory):
                self.refused("plain relative path", directory=directory)
        self.refused("no firebase.json", directory="missing")

    def test_the_rules_must_be_single_plain_files_in_the_workspace(self):
        for key, value, why in (
                ("firestore", [{"rules": "firestore.rules"}], "firestore.rules isn't a single string"),
                ("firestore", {"rules": ["firestore.rules"]}, "firestore.rules isn't a single string"),
                ("firestore", {"rules": "/etc/passwd"}, "firestore.rules must be a plain relative path"),
                ("firestore", {"rules": "missing.rules"}, "firestore.rules names missing.rules, which isn't a file"),
                ("storage", [{"rules": "storage.rules"}], "storage.rules isn't a single string"),
                ("storage", {"rules": "/etc/passwd"}, "storage.rules must be a plain relative path"),
                ("storage", {"rules": "../storage.rules"}, "storage.rules must be a plain relative path"),
                ("storage", {"rules": "missing.rules"}, "storage.rules names missing.rules, which isn't a file")):
            with self.subTest(key=key, value=value):
                self.set_firebase({**self.RULES, key: value})
                self.refused(why)

    def test_the_ports_must_be_the_profiles(self):
        for emulators in ({"firestore": {"port": 8080}, "storage": {"port": 9199}},
                          {"firestore": {"port": 8180}, "storage": {"port": 9299}},
                          {"firestore": {"port": "8180"}, "storage": {"port": 9199}},
                          {"firestore": {"port": 8180}, "storage": {"port": [9199]}},
                          {"firestore": {"port": 8180}}, {}):
            with self.subTest(emulators=emulators):
                self.set_firebase({**self.RULES, "emulators": emulators})
                self.refused("emulators.firestore.port to 8180")

    def test_the_image_must_hold_both_emulator_jars(self):
        empty = self.ws / "nojars"
        empty.mkdir()
        self.refused("rebuild it", jars=empty)

    def test_a_symlinked_rules_file_cannot_leave_the_workspace(self):
        outside = pathlib.Path(self.tmp.name + "-outside")
        write(outside, "")
        self.addCleanup(outside.unlink)
        (self.ws / "storage.rules").unlink()
        (self.ws / "storage.rules").symlink_to(outside)
        self.refused("resolves outside the workspace")


class TestServicesListeners(unittest.TestCase):
    """test-services.sh's two listener checks, fed ss rows in both notations a listener on 127.0.0.2 can have: plain
    IPv4, and IPv4-mapped IPv6 as a JVM's dual-stack sockets show where the container has IPv6."""

    PRELUDE = ('set -euo pipefail\nfail() { echo "test-services: $1" >&2; exit 1; }\n'
               'uid=1500 private=127.0.0.2 fs_port=8180 st_port=9199\n')
    BRIDGES = ('LISTEN 0 5 127.0.0.1:8180 0.0.0.0:* users:(("socat",pid=10,fd=5)) uid:1500 ino:1 sk:1 <->\n'
               'LISTEN 0 5 127.0.0.1:9199 0.0.0.0:* users:(("socat",pid=11,fd=5)) uid:1500 ino:2 sk:2 <->\n')

    def check(self, call, rows):
        functions = "".join(map(services_function, ("listen_addr", "check_emulator_listeners", "check_port_private")))
        return subprocess.run(["bash", "-c", self.PRELUDE + functions + call + "\necho checked\n"], input=rows,
                              capture_output=True, text=True)

    def passes(self, call, rows):
        r = self.check(call, rows)
        self.assertEqual((r.returncode, r.stdout), (0, "checked\n"), r.stderr)

    def refused(self, call, rows, why):
        r = self.check(call, rows)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(why, r.stderr)

    @staticmethod
    def java(local, uid=1500):
        return f'LISTEN 0 50 {local} [::]:* users:(("java",pid=20,fd=30)) uid:{uid} ino:3 sk:3 <->\n'

    def test_the_private_address_passes_in_either_notation(self):
        self.passes("check_emulator_listeners", self.BRIDGES + self.java("127.0.0.2:9150") +
                    self.java("[::ffff:127.0.0.2]:4400") + self.java("[::ffff:127.0.0.2]:39203"))

    def test_any_listener_on_127_0_0_1_but_the_bridges_is_refused_in_either_notation(self):
        for port in (4400, 8180, 9199):  # the bridged ports too, when it isn't socat that holds them
            for local in (f"127.0.0.1:{port}", f"[::ffff:127.0.0.1]:{port}"):
                with self.subTest(local=local):
                    self.refused("check_emulator_listeners", self.BRIDGES + self.java(local),
                                 f"listens on 127.0.0.1:{port}, reachable from the sandbox")

    def test_a_listener_anywhere_else_is_refused(self):
        for local in ("0.0.0.0:4400", "*:4400", "[::]:4400", "[::1]:4400", "[::ffff:203.0.113.5]:4400", "203.0.113.5:4400",
                      "127.0.0.1%lo:4400", "[::ffff:127.0.0.2]%lo:4400"):
            with self.subTest(local=local):
                self.refused("check_emulator_listeners", self.BRIDGES + self.java(local), "not on loopback only")

    def test_other_users_rows_are_not_the_emulators(self):
        self.passes("check_emulator_listeners", self.BRIDGES + self.java("0.0.0.0:22", uid=0))
        self.refused("check_emulator_listeners", self.java("0.0.0.0:22", uid=0), "ss listed no listener of uid 1500")

    def test_both_bridges_must_be_seen(self):
        self.refused("check_emulator_listeners", self.BRIDGES.splitlines(keepends=True)[0] + self.java("127.0.0.2:9150"),
                     "were not both seen listening")

    def test_a_hub_or_websocket_port_anywhere_but_the_private_address_is_refused(self):
        for local in ("127.0.0.1:4400", "[::ffff:127.0.0.1]:4400", "0.0.0.0:4400", "*:4400", "[::]:4400", "[::1]:4400",
                      "127.0.0.1%lo:4400", "[::ffff:127.0.0.1]%lo:4400", "203.0.113.5:4400"):
            with self.subTest(local=local):
                self.refused("check_port_private 4400", f"LISTEN 0 50 {local} [::]:*\n",
                             f"port 4400 listens on {local}, not on 127.0.0.2 only")

    def test_a_hub_or_websocket_port_on_the_private_address_or_nowhere_passes(self):
        for rows in ("", "LISTEN 0 50 127.0.0.2:4400 0.0.0.0:*\n", "LISTEN 0 50 [::ffff:127.0.0.2]:4400 [::]:*\n"):
            with self.subTest(rows=rows):
                self.passes("check_port_private 4400", rows)

    def test_the_script_runs_both_checks_on_ss_s_rows(self):
        script = (PROFILE / "test-services.sh").read_text()
        self.assertIn('check_emulator_listeners <<< "$rows"', script)
        self.assertIn('check_port_private "$port" <<< "$out"', script)


class Profile(unittest.TestCase):
    def test_the_files_the_factory_reads(self):
        for name in ("Dockerfile", "install.sh", "services", "test-services.sh", "verify", "with-test-services", "record"):
            self.assertTrue((PROFILE / name).is_file(), name)
        for name in ("install.sh", "test-services.sh", "verify", "with-test-services", "record"):
            self.assertTrue(os.access(PROFILE / name, os.X_OK), name)

    def test_the_image_carries_a_pinned_typesense(self):
        # The fixtures job that fetched it is retired (z-sdlc 5.0.0), and the stages' sandbox reaches only the package
        # registries: the image carries the server a project's browser harness starts, from TYPESENSE_BIN.
        text = (PROFILE / "Dockerfile").read_text()
        self.assertIn("ENV TYPESENSE_BIN=/opt/typesense/typesense-server", text)
        self.assertRegex(text, r"ARG TYPESENSE_VERSION=\d+\.\d+\n")
        self.assertRegex(text, r"ARG TYPESENSE_LINUX_AMD64_SHA256=[0-9a-f]{64}\n")
        install = text[text.index("ENV TYPESENSE_BIN"):text.index("# The emulators' own user")]
        # Checked before it's unpacked, and root-owned and read-only after.
        self.assertLess(install.index("sha256sum -c -"), install.index("tar -xzf"))
        self.assertIn('chown root:root "$TYPESENSE_BIN" && chmod 755 "$TYPESENSE_BIN"', install)
        self.assertIn('test -x "$TYPESENSE_BIN"', text)

    def test_the_profile_names_no_project(self):
        # The bundle is public: nothing here names the project that first used it.
        for path in [*PROFILE.iterdir(), pathlib.Path(__file__)]:
            text = path.read_text().lower()
            for word in ("sleev" + "ed", "digi" + "mon", "chrono" + "core"):
                self.assertNotIn(word, text, f"{path.name} names {word}")


if __name__ == "__main__":
    unittest.main()
