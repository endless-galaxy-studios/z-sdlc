// The factory's evidence helper (process/factory.md D6 rule 7, and § Reproducing in a browser, rules 4 and 5): what a
// project's Playwright specs use to leave browser evidence a factory run can ship. It is the bundle's own, installed in
// every project at .github/factory/evidence_helper.mjs and updated by migration; a project switches it on with a few
// lines (process/factory.md § Reproducing in a browser, "The evidence helper") and keeps no copy of its own.
//
// What it writes. The agent writes only .factory/evidence/, at the repository's top folder: screenshots (PNG, at most
// 20), at most one video (WebM) and one Playwright trace, and a manifest.json listing each file as
// {"file", "step", "shows", "bug"}. The packer (evidence.py, beside this file) drops every file the manifest doesn't
// list, and every file at all when one manifest entry is bad, so this helper checks each entry against the packer's
// rules and caps before it copies the file in, and keeps its claim, lock and scratch files in .factory/evidence-work/,
// never in the evidence folder. The film module's chapters.json (evidence_film.mjs) is the one other file there.
//
// Outside the factory it writes nothing. The factory is recognised by the remote browser's endpoint, which
// with-browser exports (FACTORY_BROWSER_WS_ENDPOINT, and PW_TEST_CONNECT_WS_ENDPOINT for Playwright Test); CI and a
// local run don't have it. A local run that sets it rehearses a factory run, and writes the same files. A call with
// bad arguments (a step, a shows or a label the packer would refuse) throws everywhere, so it fails in CI first; every
// other problem in the factory (a cap, a lock, a failed shot, a video that wouldn't save) is logged as
// "[evidence] ..." and never thrown, so an evidence problem can't fail a spec and be read as a reproduction.
//
// One Playwright invocation, one recording. The project's global setup empties both folders when the invocation
// starts (this module's default export is that global setup), so the latest invocation's evidence is what ships, which
// with-browser --film and --ship-proof rely on. Within an invocation the recording is claimed with an exclusive file
// create, so the first claim, from any worker, wins. The recorded context gets a trace and, when the run records video
// (FACTORY_EVIDENCE_VIDEO=1, which with-browser sets for the stages and not for factory-smoke), a video at a fixed size.
// Plain recordVideo, never Playwright's annotated video (showActions waits before every input). With video the trace
// takes no screenshots: its frames would be the video's size, past the packer's 50 MB trace cap on a long run, and the
// video is the filmstrip. Both are written when that context closes; the evidence fixture's teardown closes it, which
// runs after a timeout too, while the browser is still connected.
//
// Evidence comes from a test's first attempt only (repeatEachIndex 0, retry 0): a proof run with --repeat-each, and a
// retry, prove stability, and their copies would only repeat the first's pictures.
//
// The film module (evidence_film.mjs, named by FACTORY_EVIDENCE_FILM) is loaded in every run that records video: in
// the proof it draws only the pointer and press rings; in the filmed pass (with-browser --film, FACTORY_EVIDENCE_PACE=1)
// it also captions each step and paces what a spec wraps in gesture(). A fault in the module only turns filming off:
// the evidence is kept. Its header says what a gesture may contain; this file only wires it in.
//
// Rule 4: in a factory run the helper lists every request a watched context's pages made that failed (Playwright's
// requestfailed, and responses of 400 or more) at the end of each test, as "[evidence] failed request: ...", with the
// scheme, host and path only (a query can hold a token).
//
// Plain ES module JavaScript, with no top-level await and no import but Node's own: it lives outside the project's
// test folder and its TypeScript configuration, so Playwright, Node's test runner and a CommonJS spec (require() of an
// ES module, on by default from Node 22.12) all load it as it is, and it never resolves @playwright/test itself (in a
// workspace that package may not be reachable from .github/factory/): the project's fixture hands its own `test` to
// withEvidence(). Its types are in evidence_helper.d.mts, beside it.

import { closeSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, readdirSync, renameSync,
  rmSync, statSync, unlinkSync, writeFileSync, writeSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export const EVIDENCE_REL_DIR = ".factory/evidence";
/** Claim, lock and scratch files: beside the evidence folder, on the same filesystem, never inside it. */
export const WORK_REL_DIR = ".factory/evidence-work";
/** The video's size: Playwright's desktop viewport, so nothing is scaled when the project keeps that viewport. */
export const VIDEO_SIZE = Object.freeze({ width: 1280, height: 720 });
/** evidence.py's caps. */
export const LIMITS = Object.freeze({
  entries: 30,
  screenshots: 20,
  screenshotBytes: 5 << 20,
  videoBytes: 50 << 20,
  traceBytes: 50 << 20,
  totalBytes: 150 << 20,
  shows: 300,
});
/** The failed requests one test lists: past this many, the rest are counted. */
export const MAX_FAILED_REQUESTS = 50;
/** How long saving the video may take; the evidence fixture's 60 s teardown also covers the trace and the close. */
export const VIDEO_SAVE_TIMEOUT_MS = 30_000;
/** The repository's top folder: this file is at <top>/.github/factory/. */
const REPO_ROOT = fileURLToPath(new URL("../../", import.meta.url));

/** evidence.py's NAME. */
const NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(png|webm|zip)$/;
/** Python's str.isprintable() as the packer applies it: no control, format, surrogate, private-use or unassigned
 * character, and no separator but the ASCII space. Node's Unicode tables may differ from the runner's Python for
 * characters assigned recently. */
const PRINTABLE = /^(?:[^\p{C}\p{Z}]| )*$/u;
/** What each kind of file starts with, as the packer checks it. */
const MAGIC = {
  png: [Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), "not a PNG"],
  webm: [Buffer.from([0x1a, 0x45, 0xdf, 0xa3]), "not a WebM video"],
  zip: [Buffer.from("PK\x03\x04", "latin1"), "not a zip"],
};
/** The film module's functions this helper calls. A module that lacks one isn't used: the pass just isn't filmed. */
const FILM_EXPORTS = ["filmContext", "caption", "gesture", "paceClaim"];
const STALE_LOCK_MS = 10_000;
const LOCK_WAIT_MS = 15_000;

const log = (line) => {
  process.stderr.write(`[evidence] ${line}\n`);
};

/** The first line of an error's message; any thrown value, even one that isn't an Error. */
export function firstLine(error) {
  return String(error?.message ?? error).split("\n")[0] ?? "";
}

/** True when the remote browser's endpoint is set: with-browser sets it in the factory. The one definition. */
export function isFactoryRun(env = process.env) {
  return ["FACTORY_BROWSER_WS_ENDPOINT", "PW_TEST_CONNECT_WS_ENDPOINT"].some((name) => (env[name] ?? "").trim() !== "");
}

/** The run records video: a factory run with FACTORY_EVIDENCE_VIDEO=1. */
export function wantsVideo(env = process.env) {
  return isFactoryRun(env) && env.FACTORY_EVIDENCE_VIDEO === "1";
}

/** The film module is loaded: a run that records video, with FACTORY_EVIDENCE_FILM naming the module. Whether the run
 * is also paced (the filmed pass) is the module's own call, from FACTORY_EVIDENCE_PACE. */
export function wantsFilm(env = process.env) {
  return wantsVideo(env) && (env.FACTORY_EVIDENCE_FILM ?? "").trim() !== "";
}

/** Evidence comes from a test's first attempt only: not a later --repeat-each repeat, and not a retry. */
export function firstAttempt(info) {
  return info.repeatEachIndex === 0 && (info.retry ?? 0) === 0;
}

/** A bad call: always thrown, in CI and locally too, so it fails there first. It is not a reproduction. */
export class EvidenceCallError extends Error {
  constructor(message) {
    super(`[evidence] bad call (not a reproduction): ${message}`);
    this.name = "EvidenceCallError";
  }
}

/** Text the packer takes as a manifest's shows (or the film module as a label): one printable line, 1 to 300 characters. */
function plainLine(text) {
  return typeof text === "string" && text.trim() !== "" && [...text].length <= LIMITS.shows && PRINTABLE.test(text);
}

/** Why evidence.py's manifest check would refuse `entry`, or null when it passes. */
export function manifestEntryProblem(entry) {
  const { file, step, shows, bug } = entry;
  if (typeof file !== "string" || !NAME.test(file)) return `${JSON.stringify(file)} isn't a plain name ending .png, .webm or .zip`;
  if (!Number.isInteger(step) || step < 1 || step > 999) return `${file}: step must be a whole number from 1 to 999`;
  if (!plainLine(shows)) return `${file}: shows must be one printable line of at most ${LIMITS.shows} characters`;
  if (typeof bug !== "boolean") return `${file}: bug must be true or false`;
  return null;
}

/** Cuts text to `max` characters (code points), with an ellipsis. */
function clip(text, max) {
  const chars = [...text];
  return chars.length <= max ? text : `${chars.slice(0, Math.max(0, max - 1)).join("")}…`;
}

/** `shows` with `suffix` on the end, the base cut (with an ellipsis) so the whole is at most LIMITS.shows characters. */
export function fitShows(shows, suffix) {
  return `${clip(shows, LIMITS.shows - [...suffix].length)}${suffix}`;
}

/** Why the packer would drop these bytes as `kind`, from their first bytes, or null. */
export function fileProblem(kind, data) {
  const [magic, why] = MAGIC[kind] ?? [null, "not a PNG, WebM or zip"];
  if (magic === null || !data.subarray(0, magic.length).equals(magic)) return why;
  if (kind === "webm" && !data.subarray(0, 64).includes("webm")) return why;
  return null;
}

/** The evidence and work folders, or null outside the factory. */
export function evidencePaths(env = process.env, root = REPO_ROOT) {
  return isFactoryRun(env) ? { evidence: join(root, EVIDENCE_REL_DIR), work: join(root, WORK_REL_DIR) } : null;
}

/** Empties both folders: once per Playwright invocation, before any worker, so the latest run's evidence ships. A
 * no-op outside the factory. */
export function resetEvidenceFolders(env = process.env, root = REPO_ROOT) {
  const paths = evidencePaths(env, root);
  if (paths === null) return;
  rmSync(paths.evidence, { recursive: true, force: true });
  rmSync(paths.work, { recursive: true, force: true });
}

/** Playwright's global setup, when the project names this file in its config's globalSetup (a list, Playwright 1.49 on). */
export default async function globalSetup() {
  resetEvidenceFolders();
}

/** A URL as a failed-request line shows it: scheme, host and path, never the query or fragment. */
function plainUrl(url) {
  try {
    const u = new URL(url);
    return `${u.protocol}//${u.host}${u.pathname}`;
  } catch {
    return "(a URL that can't be read)";
  }
}

const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "");
const sleepSync = (ms) => {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
};

/** Removes a scratch folder; a failure is logged, never thrown: this runs in fixture teardown and promise callbacks. */
function removeScratch(dir, when) {
  try {
    rmSync(dir, { recursive: true, force: true });
  } catch (error) {
    log(`could not remove the scratch folder${when}: ${firstLine(error)}`);
  }
}

export class EvidenceSession {
  /**
   * @param {{env?: () => Record<string, string | undefined>, root?: string, videoSaveTimeoutMs?: number}} [options]
   */
  constructor(options = {}) {
    this.env = options.env ?? (() => process.env);
    this.root = options.root ?? REPO_ROOT;
    this.videoSaveTimeoutMs = options.videoSaveTimeoutMs ?? VIDEO_SAVE_TIMEOUT_MS;
    this.claimed = false;
    this.claimedPaths = null;
    this.recording = null;
    this.pending = null;
    this.runShows = { video: "Video of the run", trace: "Playwright trace of the same context", bug: false };
    this.film = null;
    this.filmed = false;
    this.paceClaimDropped = false;
    this.first = true;
    this.captionAt = "bottom";
    /** The contexts whose failed requests the running test lists, and what each has seen. */
    this.watched = new Map();
  }

  /** The folders: the claim's own once a context has claimed the recording, else this process's env. */
  paths(env = this.env()) {
    return this.claimedPaths ?? evidencePaths(env, this.root);
  }

  /** Before each test (the evidence fixture): whether it is the first attempt, and the film module or null. */
  beginTest(first, film) {
    this.first = first;
    this.film = film;
  }

  /** The film module, when this run films. */
  filmModule() {
    return this.film;
  }

  /** Where the film module puts its caption strip: "bottom" (its default) or "top". */
  setCaptionAt(where) {
    this.captionAt = where === "top" ? "top" : "bottom";
  }

  /**
   * What the manifest says about the video and trace. Call it before the assertion that can fail: on a timeout the
   * fixture's teardown writes the files while the body still waits, so a finally in the body runs too late. The last
   * call before the files are written wins.
   */
  describeRun({ shows, bug }) {
    const problem = manifestEntryProblem({ file: "run-video.webm", step: 1, shows, bug });
    if (problem !== null) throw new EvidenceCallError(problem);
    this.runShows = { video: shows, trace: shows, bug };
  }

  /**
   * A lock on the manifest, taken with an exclusive create that writes an owner token. A lock older than STALE_LOCK_MS
   * is taken over only if its token is unchanged when read again, and only its owner removes it.
   */
  withLock(work, fn) {
    mkdirSync(work, { recursive: true });
    const lock = join(work, "manifest.lock");
    const token = `${process.pid}.${randomUUID()}`;
    const deadline = Date.now() + LOCK_WAIT_MS;
    for (;;) {
      try {
        writeFileSync(lock, token, { flag: "wx" });
        break;
      } catch (error) {
        if (error?.code !== "EEXIST") throw error;
        try {
          const seen = readFileSync(lock, "utf8");
          if (Date.now() - statSync(lock).mtimeMs > STALE_LOCK_MS && readFileSync(lock, "utf8") === seen) unlinkSync(lock);
        } catch {
          // released meanwhile
        }
        if (Date.now() > deadline) throw new Error("timed out waiting for the manifest lock");
        sleepSync(25);
      }
    }
    try {
      return fn();
    } finally {
      try {
        if (readFileSync(lock, "utf8") === token) unlinkSync(lock);
      } catch {
        // already gone
      }
    }
  }

  readManifest(evidence) {
    const path = join(evidence, "manifest.json");
    if (!existsSync(path)) return [];
    const parsed = JSON.parse(readFileSync(path, "utf8"));
    if (!Array.isArray(parsed)) throw new Error("manifest.json is not a list");
    return parsed;
  }

  /**
   * Puts a finished file (already in the work folder) into the evidence folder and lists it, under the lock: the
   * entry is checked against the packer's rules and caps first, so a refused entry leaves nothing behind. Returns why
   * it was refused, or null once it is in.
   */
  commit(paths, from, entryFor) {
    return this.withLock(paths.work, () => {
      const entries = this.readManifest(paths.evidence);
      const taken = new Set(entries.map((e) => e.file).concat(existsSync(paths.evidence) ? readdirSync(paths.evidence) : []));
      const entry = entryFor(taken);
      const problem = manifestEntryProblem(entry);
      if (problem !== null) return problem;
      const kind = entry.file.slice(entry.file.lastIndexOf(".") + 1);
      if (taken.has(entry.file)) return `${entry.file} is already there`;
      if (entries.length >= LIMITS.entries) return `the manifest is full (${LIMITS.entries} entries)`;
      if (kind === "png" && entries.filter((e) => e.file.endsWith(".png")).length >= LIMITS.screenshots) return `more than ${LIMITS.screenshots} screenshots: the packer keeps ${LIMITS.screenshots}`;
      if (kind === "webm" && entries.some((e) => e.file.endsWith(".webm"))) return "only one video is kept";
      if (kind === "zip" && entries.some((e) => e.file.endsWith(".zip"))) return "only one trace is kept";
      const used = entries.reduce((sum, e) => sum + (existsSync(join(paths.evidence, e.file)) ? statSync(join(paths.evidence, e.file)).size : 0), 0);
      if (used + statSync(from).size > LIMITS.totalBytes) return `it would pass the ${LIMITS.totalBytes} bytes all the evidence may take`;
      mkdirSync(paths.evidence, { recursive: true });
      const manifestTmp = join(paths.work, `manifest.${process.pid}.tmp`);
      writeFileSync(manifestTmp, `${JSON.stringify([...entries, entry], null, 2)}\n`);
      renameSync(from, join(paths.evidence, entry.file));
      renameSync(manifestTmp, join(paths.evidence, "manifest.json"));
      return null;
    });
  }

  /**
   * A screenshot into the evidence folder, listed in the manifest; returns its file name, or null when nothing was
   * written (outside the factory, a later attempt, or a logged problem). A bad step, shows or bug throws everywhere.
   * bug is true only when the picture itself shows the bug. In the filmed pass the step's words go on the page first,
   * so the video and the screenshot both carry them.
   */
  async screenshot(page, { step, shows, bug }) {
    const callProblem = manifestEntryProblem({ file: "screenshot.png", step, shows, bug });
    if (callProblem !== null) throw new EvidenceCallError(callProblem);
    const paths = this.paths();
    if (paths === null || !this.first) return null;
    const stem = `step${String(step).padStart(3, "0")}-${slug(shows) || "screenshot"}`;
    const scratch = join(paths.work, `shot.${randomUUID()}.png`);
    try {
      mkdirSync(paths.work, { recursive: true });
      if (this.film !== null) {
        try {
          await this.film.caption(page, `Step ${step}: ${shows}`);
        } catch (error) {
          log(`the step's caption was not drawn: ${firstLine(error)}`);
        }
      }
      await page.screenshot({ path: scratch });
      const data = readFileSync(scratch);
      const problem = data.length > LIMITS.screenshotBytes ? `${data.length} bytes, over the cap of ${LIMITS.screenshotBytes}` : fileProblem("png", data);
      if (problem !== null) {
        log(`${stem}.png not kept: ${problem}`);
        return null;
      }
      let kept = null;
      const refused = this.commit(paths, scratch, (taken) => {
        let file = `${stem}.png`;
        for (let n = 2; taken.has(file); n++) file = `${stem}-${n}.png`;
        kept = file;
        return { file, step, shows, bug };
      });
      if (refused !== null) {
        log(`screenshot not kept: ${refused}`);
        return null;
      }
      return kept;
    } catch (error) {
      log(`screenshot failed: ${firstLine(error)}`);
      return null;
    } finally {
      rmSync(scratch, { force: true });
    }
  }

  /**
   * Claims the run's one recording for a context about to be opened, or returns null: outside the factory, a later
   * attempt, or already claimed by this or another process of the invocation. Open the context with
   * `contextOptions`, then call `attach(context)`, or `abandon()` if it couldn't be opened. For a project that opens
   * its contexts itself (two users, its own routing); withEvidence's context fixture does this for the rest.
   */
  claimRecording(env = this.env()) {
    const paths = evidencePaths(env, this.root);
    if (paths === null || this.claimed || !this.first) return null;
    try {
      mkdirSync(paths.work, { recursive: true });
      closeSync(openSync(join(paths.work, "claim"), "wx"));
    } catch (error) {
      if (error?.code !== "EEXIST") log(`could not claim the recording: ${firstLine(error)}`);
      return null;
    }
    // From here the claim is spent, even if the rest fails: no other context records instead.
    this.claimed = true;
    this.claimedPaths = paths;
    let tmpDir;
    try {
      tmpDir = mkdtempSync(join(tmpdir(), "factory-evidence-"));
    } catch (error) {
      log(`could not make the scratch folder, so this run has no video or trace: ${firstLine(error)}`);
      return null;
    }
    const video = wantsVideo(env);
    const claim = {
      contextOptions: video ? { recordVideo: { dir: tmpDir, size: { ...VIDEO_SIZE } } } : {},
      attach: (context) => this.attach(context, tmpDir, paths, video),
      abandon: () => {
        if (this.pending === claim) this.pending = null;
        log("the recorded context could not be opened, so this run has no video or trace");
        removeScratch(tmpDir, "");
      },
    };
    this.pending = claim;
    return claim;
  }

  async attach(context, tmpDir, paths, video) {
    this.pending = null;
    const recording = { context, tmpDir, paths, firstPage: null, saving: null, saved: false, traceOn: false };
    this.recording = recording;
    this.paceClaimDropped = false;
    this.watchFailedRequests(context);
    process.once("exit", () => {
      removeScratch(tmpDir, " at exit");
      if (!recording.saved) writeSync(2, "[evidence] the recorded context was not saved: its video and trace are missing\n");
    });
    context.on("page", (page) => {
      recording.firstPage ??= page;
    });
    for (const page of context.pages?.() ?? []) recording.firstPage ??= page;
    try {
      await context.tracing.start({ screenshots: !video, snapshots: true, sources: true });
      recording.traceOn = true;
    } catch (error) {
      log(`could not start the trace (turn Playwright Test's own trace off in a factory run: the config's ` +
        `trace: isFactoryRun(process.env) ? "off" : ...): ${firstLine(error)}`);
    }
    const originalClose = context.close.bind(context);
    context.close = async (closeOptions) => {
      // The first close starts the save; every later close, and finish(), waits for that same save.
      if (recording.saving === null) {
        recording.saving = this.finishRecording(recording, () => originalClose(closeOptions));
        return recording.saving;
      }
      await recording.saving;
      return originalClose(closeOptions);
    };
    // After the close wrapper, so a fault here only turns filming off: the video and trace are still saved.
    if (this.film !== null && video) {
      try {
        this.filmed = (await this.film.filmContext(context, { captionAt: this.captionAt })) === true;
      } catch (error) {
        this.filmed = false;
        log(`could not film: ${firstLine(error)}`);
      }
    }
  }

  /** A gesture on `page` ran uncounted (the module's gesture failed before it started): if that is the recorded page,
   * the video makes no pacing claim. */
  dropPaceClaim(page) {
    if (this.recording !== null && page === this.recording.firstPage) this.paceClaimDropped = true;
  }

  /** The video's shows: in a filmed run, ending with the module's paceClaim for the recorded page, read at save time. */
  videoShows(recording) {
    const film = this.film;
    if (!this.filmed || film === null || recording.firstPage === null || this.paceClaimDropped) return this.runShows.video;
    let claim;
    try {
      claim = film.paceClaim(recording.firstPage);
    } catch (error) {
      log(`could not read the pace claim, so the video makes no pacing claim: ${firstLine(error)}`);
      return this.runShows.video;
    }
    if (typeof claim !== "string" || claim === "") return this.runShows.video;
    const shows = fitShows(this.runShows.video, claim);
    if (!plainLine(shows)) {
      log("the film module's pace claim doesn't fit a manifest's shows, so the video makes no pacing claim");
      return this.runShows.video;
    }
    return shows;
  }

  /** Closes the recorded context now, which writes its trace and video, and returns when they are written. A pending
   * claim whose context never opened is given up. A no-op when nothing records. */
  async finish() {
    if (this.pending !== null) this.pending.abandon();
    const recording = this.recording;
    if (recording === null) return;
    try {
      if (recording.saving !== null) await recording.saving;
      else await recording.context.close();
    } catch (error) {
      log(`could not close the recorded context: ${firstLine(error)}`);
    }
  }

  async finishRecording(recording, close) {
    const { paths } = recording;
    const tracePath = join(recording.tmpDir, "trace.zip");
    const videoPath = join(recording.tmpDir, "video.webm");
    let traceSaved = false;
    let closeError = null;
    try {
      if (recording.traceOn) {
        try {
          await recording.context.tracing.stop({ path: tracePath });
          traceSaved = true;
        } catch (error) {
          log(`could not save the trace: ${firstLine(error)}`);
        }
      }
      try {
        await close();
      } catch (error) {
        // The trace is already saved: keep it, and still try the video.
        closeError = error;
      }
      // The trace is on disk: keep it now, so a video that hangs or fails can't lose it.
      if (traceSaved) this.keepFile(paths, tracePath, "run-trace.zip", "zip", LIMITS.traceBytes, this.runShows.trace);
      const video = recording.firstPage?.video?.() ?? null;
      if (video !== null) {
        let timer;
        let gaveUp = false;
        try {
          const timedOut = new Promise((resolve) => {
            timer = setTimeout(() => {
              gaveUp = true;
              resolve("timeout");
            }, this.videoSaveTimeoutMs);
          });
          // saveAs works when connected remotely, where video.path() throws; it waits for the page's video to finish.
          const saving = video.saveAs(videoPath).then(() => "saved");
          // A save that settles after the limit makes its folder again after the finally below removed it: remove it.
          const removeLate = () => {
            if (gaveUp) removeScratch(recording.tmpDir, " after the late video save");
          };
          saving.then(removeLate, removeLate);
          const outcome = await Promise.race([saving, timedOut]);
          if (outcome === "saved") this.keepFile(paths, videoPath, "run-video.webm", "webm", LIMITS.videoBytes, this.videoShows(recording));
          else log(`the video was not saved within ${Math.round(this.videoSaveTimeoutMs / 1000)} s: not kept`);
        } catch (error) {
          log(`could not save the video: ${firstLine(error)}`);
        } finally {
          clearTimeout(timer);
        }
      }
    } finally {
      removeScratch(recording.tmpDir, "");
      recording.saved = true;
    }
    if (closeError !== null) throw closeError;
  }

  /** Checks a finished file against the packer, then commits it; says why on stderr when it can't be kept. */
  keepFile(paths, from, name, kind, cap, shows) {
    try {
      const size = statSync(from).size;
      if (size > cap) return log(`${name} is ${size} bytes, over the cap of ${cap}: not kept`);
      const problem = fileProblem(kind, readFileSync(from));
      if (problem !== null) return log(`${name} not kept: ${problem}`);
      mkdirSync(paths.work, { recursive: true });
      const staged = join(paths.work, `${process.pid}.${name}`);
      copyFileSync(from, staged);
      try {
        const refused = this.commit(paths, staged, () => ({ file: name, step: 1, shows, bug: this.runShows.bug }));
        if (refused !== null) log(`${name} not kept: ${refused}`);
      } finally {
        rmSync(staged, { force: true });
      }
    } catch (error) {
      log(`could not keep ${name}: ${firstLine(error)}`);
    }
  }

  /** Rule 4: the context's failed requests and error responses are listed at the end of the test. A no-op outside the
   * factory, and for a context already watched. */
  watchFailedRequests(context) {
    if (!isFactoryRun(this.env()) || this.watched.has(context)) return;
    const seen = { lines: [], more: 0 };
    this.watched.set(context, seen);
    const add = (line) => {
      if (seen.lines.length < MAX_FAILED_REQUESTS) seen.lines.push(line);
      else seen.more += 1;
    };
    context.on("requestfailed", (request) => {
      add(`${request.method()} ${plainUrl(request.url())}: ${request.failure()?.errorText ?? "failed"}`);
    });
    context.on("response", (response) => {
      if (response.status() >= 400) add(`${response.request().method()} ${plainUrl(response.url())}: HTTP ${response.status()}`);
    });
  }

  /** The failed requests every watched context saw in this test, as lines. */
  failedRequests() {
    const lines = [];
    let more = 0;
    for (const seen of this.watched.values()) {
      lines.push(...seen.lines);
      more += seen.more;
    }
    if (more > 0) lines.push(`and ${more} more`);
    return lines;
  }

  /** Logs the test's failed requests (rule 4) and stops watching its contexts. The evidence fixture calls it last. */
  reportFailedRequests() {
    if (this.watched.size === 0) return;
    const lines = this.failedRequests();
    if (lines.length === 0) log("failed requests: none");
    for (const line of lines) log(`failed request: ${line}`);
    this.watched.clear();
  }
}

/** The process's session: what the fixture and the spec-facing functions below use. */
export const runEvidence = new EvidenceSession();

export const recordEvidenceScreenshot = (page, options) => runEvidence.screenshot(page, options);
export const describeRunEvidence = (options) => runEvidence.describeRun(options);
export const claimRecording = () => runEvidence.claimRecording();
export const watchFailedRequests = (context) => runEvidence.watchFailedRequests(context);
export const finishEvidence = () => runEvidence.finish();

const filmLoads = new Map();

/**
 * The film module, loaded once per path and process, or null: the run records no video, the module didn't load, or it
 * lacks a function this helper calls (each said on stderr: the pass just isn't filmed).
 */
export function loadFilm(env = process.env, importer = (url) => import(url)) {
  if (!wantsFilm(env)) return Promise.resolve(null);
  const path = env.FACTORY_EVIDENCE_FILM.trim();
  let load = filmLoads.get(path);
  if (load === undefined) {
    const skip = (why) => {
      log(`${why}, so this run isn't filmed`);
      return null;
    };
    load = new Promise((resolve) => resolve(importer(pathToFileURL(path).href)))
      .then((loaded) => {
        const module = loaded ?? {};
        const missing = FILM_EXPORTS.filter((name) => typeof module[name] !== "function");
        return missing.length === 0 ? module : skip(`the film module lacks ${missing.join(", ")}`);
      })
      .catch((error) => skip(`the film module didn't load: ${firstLine(error)}`));
    filmLoads.set(path, load);
  }
  return load;
}

/**
 * Wraps the moves and presses that show the bug. In the filmed pass the film module runs them at a person's pace on
 * the filmed page, with "Watch: <label>" in the caption strip; in every other run this just runs fn. Inside it use
 * only page.mouse and page.keyboard, place the pointer with page.mouse before it starts, move in steps of at most
 * 40 px, type at most 37 characters a call, and end it before an input that loads a page; the header of
 * evidence_film.mjs is the rule. A bad label throws everywhere; a fault in the module before fn starts is logged, fn
 * runs unpaced, and the video makes no pacing claim; a throw from fn is rethrown.
 */
export async function gesture(page, label, fn) {
  if (!plainLine(label)) {
    throw new EvidenceCallError(`a gesture's label must be one printable line of at most ${LIMITS.shows} characters`);
  }
  const film = runEvidence.filmModule();
  if (film === null) return fn();
  let started = false;
  try {
    return await film.gesture(page, label, () => {
      started = true;
      return fn();
    });
  } catch (error) {
    if (started) throw error;
    log(`the film module's gesture failed before it started, so it ran unpaced: ${firstLine(error)}`);
    runEvidence.dropPaceClaim(page);
    return fn();
  }
}

/**
 * The project's Playwright `test` with the evidence fixtures: `export const test = withEvidence(base)` in the file its
 * specs import `test` from. It adds an automatic fixture that, around each test, notes the first attempt, loads the
 * film module and, at teardown (after a timeout too), saves the recording and lists the failed requests. In a factory
 * run it also replaces the `context` fixture with one that claims the recording: the context Playwright would open
 * (the config's use options still apply), with the recording's options, watched for failed requests. Outside the
 * factory the `context` fixture is Playwright's own, so CI runs exactly as before.
 *
 * Options: `context: false` leaves the context fixture alone, for a project that opens its contexts itself and calls
 * claimRecording() for the one to record; `captionAt: "top"` moves the filmed pass's caption strip to the top edge;
 * `env` is for tests.
 *
 * @template T
 * @param {T} base
 * @param {{context?: boolean, captionAt?: "bottom" | "top", env?: Record<string, string | undefined>}} [options]
 * @returns {T}
 */
export function withEvidence(base, options = {}) {
  const env = options.env ?? process.env;
  runEvidence.setCaptionAt(options.captionAt);
  const fixtures = {
    evidenceRun: [
      // Playwright reads a fixture's first parameter as an object pattern; this one uses no fixture.
      // eslint-disable-next-line no-empty-pattern
      async ({}, use, testInfo) => {
        runEvidence.beginTest(firstAttempt(testInfo), await loadFilm(env));
        await use();
        await finishEvidence();
        runEvidence.reportFailedRequests();
      },
      { auto: true, timeout: 60_000 },
    ],
  };
  if (options.context !== false && isFactoryRun(env)) {
    // After evidenceRun (it depends on it), which says whether this is the first attempt; torn down before it, so the
    // context's close saves the recording before evidenceRun's teardown lists the failed requests.
    // eslint-disable-next-line no-unused-vars
    fixtures.context = async ({ browser, evidenceRun }, use) => {
      const claim = runEvidence.claimRecording(env);
      let context;
      try {
        context = await browser.newContext(claim === null ? {} : claim.contextOptions);
      } catch (error) {
        claim?.abandon();
        throw error;
      }
      if (claim !== null) await claim.attach(context);
      else runEvidence.watchFailedRequests(context);
      await use(context);
      await context.close();
    };
  }
  return base.extend(fixtures);
}
