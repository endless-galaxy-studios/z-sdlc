// evidence_helper.mjs, the factory's evidence helper (process/factory.md D6 rule 7), against stand-in Playwright
// objects: what a factory run leaves in .factory/evidence/, checked against the packer itself (evidence.py, beside the
// helper), and nothing written outside the factory. Run: node --test tests/evidence_helper_check.mjs (the name keeps
// it out of a project's Vitest and Playwright globs; tests/test_evidence_helper.py runs it in the factory's suite).
// The real recording, over a remote browser, is proved by factory-smoke's browser probe and a project's first run.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateSync, crc32 } from "node:zlib";

import {
  EvidenceCallError,
  EvidenceSession,
  LIMITS,
  VIDEO_SIZE,
  firstAttempt,
  fitShows,
  gesture,
  isFactoryRun,
  loadFilm,
  manifestEntryProblem,
  resetEvidenceFolders,
  runEvidence,
  wantsFilm,
  wantsVideo,
  withEvidence,
} from "../evidence_helper.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const PACKER = join(HERE, "..", "evidence.py");
const FACTORY = { FACTORY_BROWSER_WS_ENDPOINT: "ws://127.0.0.1:3161/" };
const VIDEO = { ...FACTORY, FACTORY_EVIDENCE_VIDEO: "1" };

function chunk(kind, body) {
  const head = Buffer.alloc(4);
  head.writeUInt32BE(body.length);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([Buffer.from(kind), body])));
  return Buffer.concat([head, Buffer.from(kind), body, crc]);
}
const IHDR = Buffer.alloc(13);
IHDR.writeUInt32BE(1, 0);
IHDR.writeUInt32BE(1, 4);
IHDR.set([8, 2, 0, 0, 0], 8);
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk("IHDR", IHDR),
  chunk("IDAT", deflateSync(Buffer.from([0, 255, 0, 0]))), chunk("IEND", Buffer.alloc(0))]);
const WEBM = Buffer.concat([Buffer.from([0x1a, 0x45, 0xdf, 0xa3]), Buffer.from("\x9fB\x86\x81\x01B\x82\x84webm", "latin1"), Buffer.alloc(64)]);
const TRACE = Buffer.concat([Buffer.from("PK\x03\x04", "latin1"), Buffer.alloc(64)]);

/** A temporary repository top with a session on it. */
function setup(env) {
  const root = mkdtempSync(join(tmpdir(), "evidence-helper-"));
  const session = new EvidenceSession({ env: () => env, root, videoSaveTimeoutMs: 2000 });
  return { root, session, evidence: join(root, ".factory", "evidence") };
}
const manifest = (evidence) => JSON.parse(readFileSync(join(evidence, "manifest.json"), "utf8"));

/** Collects what the helper logs while fn runs. */
async function logs(fn) {
  const lines = [];
  const write = process.stderr.write;
  process.stderr.write = (chunk) => {
    lines.push(String(chunk));
    return true;
  };
  try {
    await fn();
  } finally {
    process.stderr.write = write;
  }
  return lines.join("");
}

function fakePage({ png = PNG } = {}) {
  return {
    shots: 0,
    async screenshot({ path }) {
      this.shots += 1;
      writeFileSync(path, png);
    },
    video: () => ({ saveAs: async (path) => writeFileSync(path, WEBM) }),
  };
}
function fakeContext() {
  const handlers = {};
  const pages = [];
  const context = {
    traceOptions: null,
    closed: 0,
    on(event, fn) {
      (handlers[event] ??= []).push(fn);
    },
    emit(event, arg) {
      for (const fn of handlers[event] ?? []) fn(arg);
    },
    pages: () => pages,
    tracing: {
      start: async (options) => {
        context.traceOptions = options;
      },
      stop: async ({ path }) => writeFileSync(path, TRACE),
    },
    close: async () => {
      context.closed += 1;
    },
    newPage() {
      const page = fakePage();
      pages.push(page);
      context.emit("page", page);
      return page;
    },
  };
  return context;
}
/** A film module on disk, recording what the helper asked of it. */
function filmFile(dir, { missing = [], claim = '; filmed at a person\'s pace where captioned "Watch"' } = {}) {
  const path = join(dir, `film-${Math.random().toString(36).slice(2)}.mjs`);
  const fns = {
    filmContext: "export const calls = []; export async function filmContext(context, options) { calls.push(['filmContext', options]); return true; }",
    caption: "export async function caption(page, text) { calls.push(['caption', text]); }",
    gesture: "export async function gesture(page, label, fn) { calls.push(['gesture', label]); return fn(); }",
    paceClaim: `export function paceClaim(page) { return ${JSON.stringify(claim)}; }`,
  };
  const body = Object.entries(fns).filter(([name]) => !missing.includes(name)).map(([, src]) => src);
  if (missing.includes("filmContext")) body.unshift("export const calls = [];");
  writeFileSync(path, body.join("\n"));
  return path;
}
function pack(root) {
  const out = join(root, "out");
  // Its own GITHUB_OUTPUT, never the job's that runs these tests: the packer appends its outputs there, which on a
  // hosted runner wrote into the job's step and in a job container, as a user other than root, was refused.
  const env = { ...process.env, GITHUB_OUTPUT: join(root, "github_output") };
  const run = spawnSync("python3", ["-I", PACKER, root, ".factory/evidence", out, "evidence"], { encoding: "utf8", env });
  assert.equal(run.status, 0, run.stderr);
  return JSON.parse(readFileSync(join(out, "evidence.json"), "utf8"));
}
const hasPython = spawnSync("python3", ["-c", "pass"]).status === 0;

test("a manifest entry follows the packer's rules", () => {
  const ok = { file: "step001-a.png", step: 1, shows: "x".repeat(LIMITS.shows), bug: false };
  assert.equal(manifestEntryProblem(ok), null);
  assert.match(manifestEntryProblem({ ...ok, shows: "x".repeat(LIMITS.shows + 1) }), /at most 300/);
  assert.match(manifestEntryProblem({ ...ok, shows: "two\nlines" }), /printable/);
  assert.match(manifestEntryProblem({ ...ok, shows: "a\ttab" }), /printable/);
  assert.match(manifestEntryProblem({ ...ok, shows: "   " }), /printable/);
  assert.equal(manifestEntryProblem({ ...ok, shows: "🎴".repeat(LIMITS.shows) }), null, "code points, not UTF-16 units");
  assert.match(manifestEntryProblem({ ...ok, file: "../x.png" }), /plain name/);
  assert.match(manifestEntryProblem({ ...ok, file: "x.gif" }), /plain name/);
  assert.match(manifestEntryProblem({ ...ok, step: 0 }), /step/);
  assert.match(manifestEntryProblem({ ...ok, step: 1.5 }), /step/);
  assert.match(manifestEntryProblem({ ...ok, bug: "yes" }), /bug/);
  const fitted = fitShows("y".repeat(400), "; tail");
  assert.equal([...fitted].length, LIMITS.shows);
  assert.ok(fitted.endsWith("…; tail"));
});

test("the run is recognised by the browser endpoint, video and film by their switches", () => {
  assert.equal(isFactoryRun({}), false);
  assert.equal(isFactoryRun({ PW_TEST_CONNECT_WS_ENDPOINT: "ws://x/" }), true);
  assert.equal(wantsVideo({ FACTORY_EVIDENCE_VIDEO: "1" }), false, "no video outside the factory");
  assert.equal(wantsVideo({ ...FACTORY, FACTORY_EVIDENCE_VIDEO: "0" }), false);
  assert.equal(wantsVideo(VIDEO), true);
  // The film module loads in every run that records video (the proof draws the pointer), pace or not.
  assert.equal(wantsFilm({ ...VIDEO, FACTORY_EVIDENCE_FILM: "/opt/factory/evidence_film.mjs" }), true);
  assert.equal(wantsFilm({ ...FACTORY, FACTORY_EVIDENCE_VIDEO: "0", FACTORY_EVIDENCE_FILM: "/x.mjs" }), false);
  assert.equal(wantsFilm(VIDEO), false);
  assert.equal(firstAttempt({ repeatEachIndex: 0, retry: 0 }), true);
  assert.equal(firstAttempt({ repeatEachIndex: 1, retry: 0 }), false);
  assert.equal(firstAttempt({ repeatEachIndex: 0, retry: 1 }), false);
});

test("outside the factory nothing is written, and a bad call still throws", async () => {
  const { root, session } = setup({});
  mkdirSync(join(root, ".factory", "evidence"), { recursive: true });
  writeFileSync(join(root, ".factory", "evidence", "keep.txt"), "x");
  resetEvidenceFolders({}, root);
  assert.ok(existsSync(join(root, ".factory", "evidence", "keep.txt")), "reset is a no-op outside the factory");
  const page = fakePage();
  assert.equal(await session.screenshot(page, { step: 1, shows: "the board", bug: false }), null);
  assert.equal(page.shots, 0);
  assert.equal(session.claimRecording({}), null);
  assert.deepEqual(readdirSync(join(root, ".factory")), ["evidence"]);
  await assert.rejects(session.screenshot(page, { step: 0, shows: "x", bug: false }), EvidenceCallError);
  assert.throws(() => session.describeRun({ shows: "", bug: false }), EvidenceCallError);
  await assert.rejects(gesture(page, "two\nlines", async () => 1), EvidenceCallError);
  // CI: only the evidence fixture, and Playwright's own context.
  const base = { extend: (fixtures) => fixtures };
  assert.deepEqual(Object.keys(withEvidence(base, { env: {} })), ["evidenceRun"]);
  rmSync(root, { recursive: true, force: true });
});

test("the reset empties the evidence and work folders and keeps the proof's", () => {
  const root = mkdtempSync(join(tmpdir(), "evidence-helper-"));
  for (const dir of ["evidence", "evidence-work", "proof-evidence"]) {
    mkdirSync(join(root, ".factory", dir), { recursive: true });
    writeFileSync(join(root, ".factory", dir, "f"), "x");
  }
  resetEvidenceFolders(FACTORY, root);
  assert.deepEqual(readdirSync(join(root, ".factory")), ["proof-evidence"]);
  rmSync(root, { recursive: true, force: true });
});

test("screenshots go in with their manifest entries, from the first attempt only", async () => {
  const { root, session, evidence } = setup(FACTORY);
  const page = fakePage();
  assert.equal(await session.screenshot(page, { step: 2, shows: "Popup open over the card", bug: true }), "step002-popup-open-over-the-card.png");
  assert.equal(await session.screenshot(page, { step: 2, shows: "Popup open over the card", bug: false }), "step002-popup-open-over-the-card-2.png");
  assert.deepEqual(manifest(evidence).map((e) => [e.file, e.step, e.bug]), [
    ["step002-popup-open-over-the-card.png", 2, true],
    ["step002-popup-open-over-the-card-2.png", 2, false],
  ]);
  assert.deepEqual(readdirSync(join(root, ".factory", "evidence-work")).filter((f) => f.endsWith(".png")), [], "no scratch left");
  session.beginTest(false, null);
  assert.equal(await session.screenshot(page, { step: 3, shows: "a repeat", bug: false }), null);
  assert.equal(page.shots, 2, "a later attempt takes no shot");
  session.beginTest(true, null);
  // The packer's cap: the 21st screenshot is refused here, never by the packer.
  for (let i = 3; i <= 25; i++) await logs(() => session.screenshot(page, { step: i, shows: `step ${i}`, bug: false }));
  assert.equal(manifest(evidence).filter((e) => e.file.endsWith(".png")).length, LIMITS.screenshots);
  const said = await logs(() => session.screenshot(fakePage({ png: Buffer.from("not a png") }), { step: 1, shows: "x", bug: false }));
  assert.match(said, /not kept/);
  rmSync(root, { recursive: true, force: true });
});

test("the recording: video only when asked, its trace plain beside it, one claim an invocation", async () => {
  const { root, session, evidence } = setup(VIDEO);
  const claim = session.claimRecording(VIDEO);
  assert.deepEqual(claim.contextOptions.recordVideo.size, { ...VIDEO_SIZE });
  const other = new EvidenceSession({ env: () => VIDEO, root });
  assert.equal(other.claimRecording(VIDEO), null, "another worker's claim loses");
  assert.equal(session.claimRecording(VIDEO), null, "one recording a process");
  const context = fakeContext();
  await claim.attach(context);
  assert.equal(context.traceOptions.screenshots, false, "with video the trace takes no screenshots");
  context.newPage();
  session.describeRun({ shows: "The undo button stays hidden after the second play", bug: true });
  await context.close();
  await context.close();
  assert.equal(context.closed, 2);
  const entries = manifest(evidence);
  assert.deepEqual(entries.map((e) => [e.file, e.bug]), [["run-trace.zip", true], ["run-video.webm", true]]);
  assert.equal(entries[1].shows, "The undo button stays hidden after the second play");

  // Without video: no recordVideo, and the trace keeps its screenshots.
  const plain = setup(FACTORY);
  const plainClaim = plain.session.claimRecording(FACTORY);
  assert.deepEqual(plainClaim.contextOptions, {});
  const plainContext = fakeContext();
  await plainClaim.attach(plainContext);
  assert.equal(plainContext.traceOptions.screenshots, true);
  await plain.session.finish();
  assert.deepEqual(manifest(plain.evidence).map((e) => e.file), ["run-trace.zip"]);
  rmSync(root, { recursive: true, force: true });
  rmSync(plain.root, { recursive: true, force: true });
});

test("a later attempt claims nothing, and a claim whose context never opened is given up", async () => {
  const { root, session } = setup(VIDEO);
  session.beginTest(false, null);
  assert.equal(session.claimRecording(VIDEO), null);
  session.beginTest(true, null);
  const claim = session.claimRecording(VIDEO);
  const dir = claim.contextOptions.recordVideo.dir;
  assert.ok(existsSync(dir));
  await logs(() => session.finish());
  assert.ok(!existsSync(dir), "the scratch folder goes with the abandoned claim");
  rmSync(root, { recursive: true, force: true });
});

test("the film module loads with video, and drives captions, gestures and the pace claim", async () => {
  const dir = mkdtempSync(join(tmpdir(), "evidence-film-"));
  assert.equal(await loadFilm(VIDEO), null, "no module named");
  const off = { ...FACTORY, FACTORY_EVIDENCE_VIDEO: "0", FACTORY_EVIDENCE_FILM: filmFile(dir) };
  assert.equal(await loadFilm(off), null, "no video, no film");
  const said = await logs(async () => {
    assert.equal(await loadFilm({ ...VIDEO, FACTORY_EVIDENCE_FILM: filmFile(dir, { missing: ["paceClaim"] }) }), null);
    assert.equal(await loadFilm({ ...VIDEO, FACTORY_EVIDENCE_FILM: join(dir, "absent.mjs") }), null);
  });
  assert.match(said, /lacks paceClaim/);
  assert.match(said, /didn't load/);

  const env = { ...VIDEO, FACTORY_EVIDENCE_FILM: filmFile(dir) };
  const film = await loadFilm(env);
  assert.equal(typeof film.gesture, "function");
  assert.equal(await loadFilm(env), film, "loaded once a path");
  const { root, session, evidence } = setup(env);
  session.setCaptionAt("top");
  session.beginTest(true, film);
  const claim = session.claimRecording(env);
  const context = fakeContext();
  await claim.attach(context);
  const page = context.newPage();
  await session.screenshot(page, { step: 1, shows: "Card in hand", bug: false });
  await session.finish();
  assert.deepEqual(film.calls, [["filmContext", { captionAt: "top" }], ["caption", "Step 1: Card in hand"]]);
  const video = manifest(evidence).find((e) => e.file === "run-video.webm");
  assert.ok(video.shows.endsWith('; filmed at a person\'s pace where captioned "Watch"'));

  // gesture: straight through without a film, through the module with one.
  runEvidence.beginTest(true, null);
  assert.equal(await gesture(page, "Drag the card", async () => 7), 7);
  runEvidence.beginTest(true, film);
  assert.equal(await gesture(page, "Drag the card", async () => 8), 8);
  assert.deepEqual(film.calls.at(-1), ["gesture", "Drag the card"]);
  runEvidence.beginTest(true, null);
  rmSync(root, { recursive: true, force: true });
  rmSync(dir, { recursive: true, force: true });
});

test("failed requests are listed at the end of the test, without their queries", async () => {
  const { root, session } = setup(FACTORY);
  const context = fakeContext();
  session.watchFailedRequests(context);
  session.watchFailedRequests(context);
  const request = (url) => ({ method: () => "GET", url: () => url, failure: () => ({ errorText: "net::ERR_FAILED" }) });
  context.emit("requestfailed", request("https://outside.example/a/b?token=secret"));
  context.emit("response", { status: () => 404, url: () => "http://127.0.0.1:5173/api/x?q=1", request: () => request("") });
  context.emit("response", { status: () => 200, url: () => "http://127.0.0.1:5173/ok", request: () => request("") });
  assert.deepEqual(session.failedRequests(), [
    "GET https://outside.example/a/b: net::ERR_FAILED",
    "GET http://127.0.0.1:5173/api/x: HTTP 404",
  ]);
  const said = await logs(() => session.reportFailedRequests());
  assert.doesNotMatch(said, /secret/);
  assert.match(said, /\[evidence\] failed request: GET https:\/\/outside\.example\/a\/b/);
  assert.deepEqual(session.failedRequests(), [], "the next test starts clean");
  // Outside the factory nothing is watched.
  const ci = setup({});
  ci.session.watchFailedRequests(fakeContext());
  assert.deepEqual(ci.session.failedRequests(), []);
  rmSync(root, { recursive: true, force: true });
  rmSync(ci.root, { recursive: true, force: true });
});

test("in a factory run the fixtures claim the recording for the test's context", async () => {
  const env = { ...VIDEO };
  const base = { extend: (fixtures) => fixtures };
  const fixtures = withEvidence(base, { env });
  assert.deepEqual(Object.keys(fixtures).sort(), ["context", "evidenceRun"]);
  assert.equal(fixtures.evidenceRun[1].auto, true);
  assert.deepEqual(Object.keys(withEvidence(base, { env, context: false })), ["evidenceRun"]);
  // The context fixture: Playwright's own options still apply (it fills in what newContext isn't given), plus the
  // recording's. The session here is the module's; it records to the repository top, so it runs on a fresh process
  // only in its own temporary root: check the options it passes, not the files.
  let asked = null;
  const browser = {
    async newContext(options) {
      asked = options;
      return fakeContext();
    },
  };
  const opened = [];
  const saved = runEvidence.claimRecording;
  runEvidence.claimRecording = () => null;
  try {
    await fixtures.context({ browser, evidenceRun: undefined }, async (context) => opened.push(context));
  } finally {
    runEvidence.claimRecording = saved;
  }
  assert.deepEqual(asked, {});
  assert.equal(opened.length, 1);
  assert.equal(opened[0].closed, 1, "closed after the test");
});

test("what the helper writes, the packer keeps whole", { skip: !hasPython && "needs python3" }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "evidence-film-"));
  const env = { ...VIDEO, FACTORY_EVIDENCE_FILM: filmFile(dir) };
  const { root, session } = setup(env);
  session.beginTest(true, await loadFilm(env));
  const claim = session.claimRecording(env);
  const context = fakeContext();
  await claim.attach(context);
  const page = context.newPage();
  await session.screenshot(page, { step: 1, shows: "Board before the play; checked: two cards in hand", bug: false });
  await session.screenshot(page, { step: 2, shows: "é".repeat(LIMITS.shows), bug: true });
  session.describeRun({ shows: "x".repeat(LIMITS.shows), bug: true });
  await session.finish();
  const record = pack(root);
  assert.deepEqual(record.dropped, []);
  assert.deepEqual(record.files.map((f) => f.file).sort(), ["run-trace.zip", "run-video.webm", "step001-board-before-the-play-checked-two-cards.png", "step002-screenshot.png"]);
  assert.ok([...record.files.find((f) => f.file === "run-video.webm").shows].length <= LIMITS.shows);
  rmSync(root, { recursive: true, force: true });
  rmSync(dir, { recursive: true, force: true });
});
