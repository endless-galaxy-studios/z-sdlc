"""evidence_film.mjs, the filmed pass's overlay and pacing (process/factory.md D6 rule 7), against a stand-in page.

What it must never do is change the proof's inputs: in the proof, which it draws on but never captions, it asks the
page nothing and sends each input as given; outside a gesture in the filmed pass it waits for nothing; and a paced
move sends the points Playwright's own interpolation would. factory-smoke's browser probe checks the overlay in
a real browser on the browser host (browser_probe.mjs, film-*)."""

import json
import pathlib
import shutil
import subprocess
import unittest

FACTORY = pathlib.Path(__file__).resolve().parent.parent
MODULE = FACTORY / "evidence_film.mjs"

# Runs in Node: a stand-in context and page that record each call with its time, then every case, as JSON.
HARNESS = r"""
const [modulePath] = process.argv.slice(1);
const now = () => Number(process.hrtime.bigint() / 1000000n);
const errors = [];
process.stderr.write = ((write) => (chunk, ...rest) => { errors.push(String(chunk)); return true; })(process.stderr.write.bind(process.stderr));

function stand(seen, moveMs = 0) {
  // seen stands for the page's overlay: where it last saw the pointer (value), the trusted presses and keys it has
  // received, which document it is, and whether the pointer is over a frame. The page sees what Playwright's mouse and
  // keyboard send; a test changes seen itself to stand for a locator action, or a load.
  // framed: the pointer is over a frame; pathFramed: the points asked about are (a click's target); focusFramed: the
  // focus is in a frame. A click whose target is over a frame, a down where the pointer is over one, and a key into one
  // never reach this page's counts.
  // closed: [left, right], a frame in a closed shadow root across the page, which no lookup finds. The page sees it as
  // Chromium shows it: entering, the body's pointerout and the host's pointerover, both at the first point inside;
  // inside, nothing; leaving, the host's pointerout, then the body's pointerover and pointermove, all at the first
  // point outside. A press inside it goes to the frame. A move call lands at its end point (an unpaced move's own steps
  // aren't played out).
  Object.assign(seen, { downs: 0, keys: 0, doc: "first", framed: false, pathFramed: false, focusFramed: false, closed: null, ...seen });
  const calls = [];
  const rec = (name) => async (...args) => { calls.push([name, ...args.map((a) => (typeof a === "function" ? "fn" : a)), now()]); };
  const inClosed = (p) => !!(p && seen.closed && p.x >= seen.closed[0] && p.x <= seen.closed[1]);
  // A paced move's watch, as the overlay keeps it: the longest jump between the positions the page saw.
  let watching = null;
  const sees = (x, y) => {
    if (inClosed({ x, y }) && inClosed(seen.value)) return;
    if (watching) {
      watching.gap = Math.max(watching.gap, Math.hypot(x - watching.at.x, y - watching.at.y));
      watching.at = { x, y };
    }
    seen.value = { x, y };
  };
  const lands = (name, downs = () => 0) => async (x, y, ...rest) => {
    await rec(name)(x, y, ...rest);
    sees(x, y);
    if (!seen.pathFramed && !inClosed({ x, y })) seen.downs += downs(rest[0]);
  };
  const slowMove = async (...args) => { if (moveMs) await new Promise((ok) => setTimeout(ok, moveMs)); return lands("move")(...args); };
  const keyed = (name, keys) => async (...args) => { await rec(name)(...args); if (!seen.focusFramed) seen.keys += keys(args[0]); };
  // The keydowns Playwright really sends: a chord's keys as it splits them, and one per typed character on its US
  // layout (printable ASCII, \n, \r); any other character is inserted with no key.
  const chord = (k) => k.split(/(?<=[^+])\+/).length;
  const onLayout = (t) => [...t].filter((ch) => (ch >= " " && ch <= "~") || ch === "\n" || ch === "\r").length;
  return {
    calls, seen,
    // Playwright's client dblclick is this mouse's click with clickCount 2.
    mouse: { move: slowMove, click: lands("click", (o) => o?.clickCount ?? 1),
      dblclick(x, y, o) { return this.click(x, y, { ...o, clickCount: 2 }); },
      down: async (...a) => { await rec("down")(...a); if (!seen.framed && !inClosed(seen.value)) seen.downs += 1; },
      up: rec("up"), wheel: rec("wheel") },
    keyboard: { press: keyed("press", chord), type: keyed("type", onLayout),
      down: keyed("kdown", () => 1), up: rec("kup"), insertText: rec("insertText") },
    async evaluate(fn, arg) {
      // A paced move's watch: the longest jump this page saw (or seen.gap, which a test sets to stand for one), where
      // it last saw the pointer, and which document it is.
      if (typeof fn === "function" && String(fn).includes("unwatch(")) {
        const [, ex, ey] = arg;
        const gap = watching ? Math.max(watching.gap, Math.hypot(ex - watching.at.x, ey - watching.at.y)) : 0;
        watching = null;
        return { gap: this.seen.gap ?? gap, last: this.seen.value, doc: this.seen.doc };
      }
      if (typeof fn === "function" && String(fn).includes("watch(")) {
        watching = { at: { x: arg[1], y: arg[2] }, gap: 0 };
        return undefined;
      }
      if (typeof fn === "function" && String(fn).includes("check(")) {
        if (this.seen.fail) throw new Error("Execution context was destroyed");
        const { value, downs, keys, doc, framed, pathFramed, focusFramed } = this.seen;
        return { last: value, downs, keys, doc, framed, pathFramed: arg[3].length > 0 && pathFramed, focusFramed };
      }
      calls.push(["evaluate", typeof fn === "string" ? "script" : arg, now()]);
      // A caption: when the page showed it, on the page's clock (seen.shownAt, null for a page that didn't say).
      if (typeof fn === "function" && String(fn).includes(".caption(")) {
        const at = "shownAt" in this.seen ? this.seen.shownAt : now();
        return at === null ? null : { at, real: this.seen.real ?? true, doc: this.seen.doc };
      }
    },
    async setContent() { calls.push(["setContent", now()]); },
  };
}
function context() {
  return { scripts: [], handler: null, bindings: {}, pages: () => [], on(event, fn) { this.handler = fn; },
    async addInitScript(s) { this.scripts.push(s); }, async exposeBinding(name, fn) { this.bindings[name] = fn; } };
}
const env = (pace, video) => { process.env.FACTORY_EVIDENCE_PACE = pace; process.env.FACTORY_EVIDENCE_VIDEO = video; };
const out = {};

env("0", "0");
let film = await import(modulePath);
const passes = [["1", "1"], ["1", "0"], ["0", "1"], ["", ""]];
out.filming = passes.map(([p, v]) => film.filming({ FACTORY_EVIDENCE_PACE: p, FACTORY_EVIDENCE_VIDEO: v }));
out.drawing = passes.map(([p, v]) => film.drawing({ FACTORY_EVIDENCE_PACE: p, FACTORY_EVIDENCE_VIDEO: v }));
{
  const c = context();
  out.unfilmedContext = { filmed: await film.filmContext(c), scripts: c.scripts.length, listening: c.handler !== null };
  const page = stand({ value: null });
  const t0 = now();
  out.untrackedGesture = await film.gesture(page, "a gesture on a page nobody filmed", async () => { await page.mouse.move(10, 10, { steps: 12 }); return "ran"; });
  out.untrackedCalls = page.calls.map((c) => c.slice(0, 4));
  out.untrackedMs = now() - t0;
}

// The proof (video, no --film): the drawing script goes in, and nothing else. No page is tracked, so a caption or a
// gesture asks the page nothing and waits for nothing: the inputs go as the spec sends them. A page already open gets
// the script once, when the context is filmed.
env("0", "1");
{
  const c = context();
  const open = stand({ value: null });
  c.pages = () => [open];
  out.proofContext = { filmed: await film.filmContext(c), scripts: c.scripts.length, listening: c.handler !== null,
    openPage: open.calls.map((x) => x.slice(0, -1)) };
  open.calls.length = 0;
  const t0 = now();
  await film.caption(open, "Step 1: the board");
  out.proofGesture = await film.gesture(open, "cross the button to the card", async () => {
    await open.mouse.move(400, 290, { steps: 12 });
    await open.mouse.click(400, 290);
    await open.keyboard.press("Escape");
    return "ran";
  });
  await film.caption(open, "Step 2: the popup open");
  out.proofMs = now() - t0;
  out.proofCalls = open.calls.map((x) => x.slice(0, -1));
  out.proofCounts = { ...film.paceCounts(open) };
  out.proofClaim = film.paceClaim(open);
}

env("1", "1");
const c = context();
out.filmedContext = await film.filmContext(c);
const script = c.scripts[0] && c.scripts[0].content;
try { new Function(script); out.scriptParses = true; } catch (e) { out.scriptParses = String(e); }
const page = stand({ value: null });
c.handler(page);

// Outside a gesture: one call, as given, no wait and no page round trip.
let t0 = now();
await page.mouse.move(100, 50, { steps: 12 });
await page.keyboard.press("Enter");
out.outside = { calls: page.calls.map((x) => x.slice(0, -1)), ms: now() - t0 };
page.calls.length = 0;

// Inside: one call a step, Playwright's interpolation from where page.mouse last went, each held STEP_MS.
page.seen.value = { x: 100, y: 50 };
t0 = now();
const result = await film.gesture(page, "cross the button to the card", async () => { await page.mouse.move(400, 290, { steps: 12 }); return 7; });
out.inside = { result, ms: now() - t0, moves: page.calls.filter((x) => x[0] === "move"), captions: page.calls.filter((x) => x[0] === "evaluate").map((x) => x[1]) };
page.calls.length = 0;

// A press inside a gesture waits PRESS_MS first; a key too.
page.seen.value = { x: 400, y: 290 };
t0 = now();
await film.gesture(page, "press and type", async () => { await page.mouse.down(); await page.mouse.up(); await page.keyboard.press("Escape"); });
out.presses = page.calls.filter((x) => x[0] !== "evaluate").map((x) => [x[0], x[x.length - 1] - t0]);
page.calls.length = 0;

// The start isn't known (the page saw the pointer elsewhere): the move runs as given, unpaced, and says so.
page.seen.value = { x: 5, y: 5 };
errors.length = 0;
await film.gesture(page, "after a locator moved the pointer", async () => { await page.mouse.move(10, 10, { steps: 6 }); });
out.unknownStart = { moves: page.calls.filter((x) => x[0] === "move").map((x) => x.slice(0, 4)), said: errors.join("") };
page.calls.length = 0;

// A long move is capped at MOVE_CAP_MS.
page.seen.value = { x: 10, y: 10 };
t0 = now();
await film.gesture(page, "a long move", async () => { await page.mouse.move(300, 10, { steps: 60 }); });
out.capped = { ms: now() - t0, moves: page.calls.filter((x) => x[0] === "move").length };
page.calls.length = 0;

// A step whose own round trip is slower than STEP_MS gets no hold on top.
const slow = stand({ value: null }, 120);
c.handler(slow);
await slow.mouse.move(0, 0);
slow.seen.value = { x: 0, y: 0 };
slow.calls.length = 0;
await film.gesture(slow, "a slow browser", async () => { await slow.mouse.move(60, 0, { steps: 4 }); });
const slowMoves = slow.calls.filter((x) => x[0] === "move");
out.slowGaps = slowMoves.slice(1).map((m, i) => m[m.length - 1] - slowMoves[i][slowMoves[i].length - 1]);

// A gesture that throws stops pacing.
page.seen.value = { x: 300, y: 10 };
try { await film.gesture(page, "throws", async () => { throw new Error("boom"); }); } catch (e) { out.thrown = e.message; }
t0 = now();
await page.mouse.move(20, 20, { steps: 5 });
out.afterThrow = { calls: page.calls.filter((x) => x[0] === "move").length, ms: now() - t0 };

// Bad text is a bad call everywhere, filmed or not.
out.bad = [];
for (const [what, call] of [["label", () => film.gesture(stand({ value: null }), "two\nlines", async () => {})],
                            ["caption", () => film.caption(page, "two\nlines")],
                            ["number", () => film.caption(page, 5)]]) {
  try { await call(); out.bad.push([what, "accepted"]); } catch (e) { out.bad.push([what, e.constructor.name]); }
}
// setContent erases the page's listeners: the module asks the overlay to listen again.
page.calls.length = 0;
await page.setContent("<p>x</p>");
out.setContent = page.calls.map((x) => x[0]);
// Text is measured in characters (code points), as evidence.py measures `shows`, and printable as Python means it.
const face = "\u{1F600}";
out.astral = [];
for (const [what, call] of [["300 faces", () => film.gesture(stand({ value: null }), face.repeat(300), async () => {})],
                            ["301 faces", () => film.gesture(stand({ value: null }), face.repeat(301), async () => {})],
                            ["a no-break space", () => film.gesture(stand({ value: null }), "a\u00a0b", async () => {})],
                            ["a lone surrogate", () => film.gesture(stand({ value: null }), "a\ud83d", async () => {})],
                            ["plain spaces", () => film.gesture(stand({ value: null }), "a b  c", async () => {})]]) {
  try { await call(); out.astral.push([what, "accepted"]); } catch (e) { out.astral.push([what, e.constructor.name]); }
}
page.calls.length = 0;
await film.caption(page, face.repeat(301));
const cut = page.calls.find((x) => x[0] === "evaluate")[1][1];
out.astralCaption = [[...cut].length, cut.endsWith("\u2026"), /\p{Cs}/u.test(cut), [...cut].slice(0, -1).every((ch) => ch === face)];

// paceCounts: what the gestures on a page paced, and which moves ran unpaced.
const counted = stand({ value: null });
c.handler(counted);
const counts = () => ({ ...film.paceCounts(counted) });
out.counts = { untracked: { ...film.paceCounts(stand({ value: null })) } };
await counted.mouse.move(30, 30, { steps: 3 });
await counted.keyboard.press("a");
out.counts.outside = counts();
counted.seen.value = { x: 30, y: 30 };
await film.gesture(counted, "a paced move", async () => { await counted.mouse.move(40, 40, { steps: 2 }); });
out.counts.paced = counts();
counted.seen.value = { x: 40, y: 40 };
await film.gesture(counted, "a press and a key", async () => { await counted.mouse.down(); await counted.mouse.up(); await counted.keyboard.press("b"); });
out.counts.presses = counts();
counted.seen.value = { x: 1, y: 1 };
await film.gesture(counted, "a move from where a locator left the pointer", async () => { await counted.mouse.move(50, 50, { steps: 2 }); });
out.counts.unknownStart = counts();
counted.seen.value = { x: 50, y: 50 };
errors.length = 0;
await film.gesture(counted, "a move with a fractional steps option", async () => { await counted.mouse.move(60, 60, { steps: 2.5 }); });
out.counts.fractional = counts();
out.counts.fractionalSaid = errors.join("");

// What can't be called paced, and what paceClaim says. Each case on a page of its own, the pointer placed at (0, 0)
// with page.mouse first unless the case says not.
async function claimed(steps, { place = true } = {}) {
  const pg = stand({ value: null });
  c.handler(pg);
  if (place) await pg.mouse.move(0, 0);
  errors.length = 0;
  await film.gesture(pg, "a case", () => steps(pg));
  return { counts: { ...film.paceCounts(pg) }, claim: film.paceClaim(pg), said: errors.join("") };
}
const locator = (pg, at, { downs = 0, keys = 0 } = {}) => {
  if (at) pg.seen.value = at;
  pg.seen.downs += downs;
  pg.seen.keys += keys;
};
const load = (pg) => Object.assign(pg.seen, { value: null, doc: "second", downs: 0, keys: 0 });
out.claims = {
  stepped: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); }),
  steppedThenClickThere: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.click(50, 50); }),
  clickNear: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.click(70, 70); }),
  oneStepShort: await claimed(async (pg) => { await pg.mouse.move(30, 0); }),
  keysOnly: await claimed(async (pg) => { await pg.keyboard.press("a"); }),
  chordAndTyping: await claimed(async (pg) => { await pg.keyboard.press("Shift+A"); await pg.keyboard.type("bc"); }),
  hoverThenClick: await claimed(async (pg) => { locator(pg, { x: 5, y: 5 }); await pg.mouse.click(100, 100); }),
  hoverThenDown: await claimed(async (pg) => { locator(pg, { x: 5, y: 5 }); await pg.mouse.down(); await pg.mouse.up(); }),
  steppedThenLocatorHover: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); locator(pg, { x: 300, y: 300 }); }),
  steppedThenLocatorClickThere: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); locator(pg, null, { downs: 1 }); }),
  locatorKey: await claimed(async (pg) => { await pg.keyboard.press("a"); locator(pg, null, { keys: 1 }); }),
  oneStepAcross: await claimed(async (pg) => { await pg.mouse.move(400, 300); }),
  twoStepsAcross: await claimed(async (pg) => { await pg.mouse.move(780, 580, { steps: 2 }); }),
  clickAway: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.click(200, 200); }),
  unplaced: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); }, { place: false }),
  clickThatLoads: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.click(50, 50); load(pg); }),
  clickWhileLoading: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.click(50, 50); pg.seen.fail = true; }),
  moveAfterLoad: await claimed(async (pg) => { load(pg); await pg.mouse.move(80, 80, { steps: 4 }); }),
  overAFrame: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); Object.assign(pg.seen, { framed: true, pathFramed: true }); await pg.mouse.click(50, 50); }),
  nothing: await claimed(async () => {}),
  // Counted as Playwright sends them, so no slack hides a locator key.
  plusKeyThenLocatorKey: await claimed(async (pg) => { await pg.keyboard.press("+"); locator(pg, null, { keys: 1 }); }),
  typedOffLayoutThenLocatorKeys: await claimed(async (pg) => { await pg.keyboard.type("a\u00e9\t"); locator(pg, null, { keys: 2 }); }),
  controlPlus: await claimed(async (pg) => { await pg.keyboard.press("Control++"); }),
  // A double-click goes through Playwright's click once, counted once.
  dblclick: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.dblclick(50, 50); }),
  dblclickThenLocatorClicks: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); await pg.mouse.dblclick(50, 50); locator(pg, null, { downs: 2 }); }),
  // Frames: a path across one runs unpaced; a press or key into one is left out of the counts, and not checked.
  pathCrossesAFrame: await claimed(async (pg) => { pg.seen.pathFramed = true; await pg.mouse.move(50, 50, { steps: 4 }); }),
  clickIntoAFrame: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); pg.seen.pathFramed = true; await pg.mouse.click(70, 70); }),
  typedIntoAFrame: await claimed(async (pg) => { pg.seen.focusFramed = true; await pg.keyboard.type("ab"); }),
  typedIntoAFrameThenLocatorKeys: await claimed(async (pg) => { pg.seen.focusFramed = true; await pg.keyboard.type("ab"); locator(pg, null, { keys: 2 }); }),
  // A click is judged by its target: out of a frame it reaches the page and counts as sent; far into one it jumped.
  clickOutOfAFrame: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); pg.seen.framed = true; await pg.mouse.click(60, 60); }),
  farClickIntoAFrame: await claimed(async (pg) => { await pg.mouse.move(50, 50, { steps: 4 }); pg.seen.pathFramed = true; await pg.mouse.click(450, 50); }),
  // The page saw the pointer jump within a paced move (a frame no lookup finds): unpaced.
  pageSawAJump: await claimed(async (pg) => { pg.seen.gap = 204; await pg.mouse.move(50, 50, { steps: 4 }); }),
  pageSawStepsOnly: await claimed(async (pg) => { pg.seen.gap = 18; await pg.mouse.move(50, 50, { steps: 4 }); }),
  // A native drag's whole pixels can make a 40 px step read up to SEEN_SLACK_PX longer: within it, still paced.
  pageSawADragsRounding: await claimed(async (pg) => { pg.seen.gap = 41.2; await pg.mouse.move(50, 50, { steps: 4 }); }),
  pageSawPastTheSlack: await claimed(async (pg) => { pg.seen.gap = 41.5; await pg.mouse.move(50, 50, { steps: 4 }); }),
  // A frame in a closed shadow root at x 150 to 400, which no lookup finds. A move that ends inside it: unpaced, by
  // the jump the page saw, and the page's view is left at the first point inside, which isn't a locator action.
  closedInto: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(300, 0, { steps: 12 }); }),
  // One step into it: the page saw every step but the last, so the move is paced, but where it ended isn't checked.
  closedOneStepIn: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); }),
  // The page then sees where the move ended (its last event came late): checked again.
  closedThenSeen: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); pg.seen.value = { x: 175, y: 0 }; }),
  // In and back out: the move out can't start from a point the page saw, so it runs unpaced, as one from a frame does.
  closedInAndOut: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(300, 0, { steps: 12 }); await pg.mouse.move(100, 0, { steps: 8 }); }),
  // A locator that moves the pointer where the page sees it still reads as one.
  closedThenLocatorHover: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); locator(pg, { x: 30, y: 30 }); }),
  // A bare down there goes to the frame: left out of the sent count, so a locator click then reads as foreign.
  closedDown: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.down(); await pg.mouse.up(); }),
  closedDownThenLocatorClick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.down(); await pg.mouse.up(); locator(pg, null, { downs: 1 }); }),
  // A click at the point where the page lost the pointer goes to the frame too, a double-click as well; one back out
  // of it reaches the page and counts as sent.
  closedClick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.click(175, 0); }),
  closedClickThenLocatorClick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.click(175, 0); locator(pg, { x: 30, y: 30 }, { downs: 1 }); }),
  closedDblclick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.dblclick(175, 0); }),
  closedClickOut: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); await pg.mouse.click(100, 0); }),
  // A load after it: what the new document sees counts, even at the old point, so a press there is checked again.
  closedThenLoadThenDown: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(175, 0, { steps: 7 }); load(pg); Object.assign(pg.seen, { closed: null, value: { x: 150, y: 0 } }); await pg.mouse.down(); await pg.mouse.up(); }),
  // KNOWN LIMIT (the header's): a click at a point inside it that the page saw the pointer reach counts as sent, so
  // after a paced move back out a locator click hides in that slack: from just outside, or where a move's last step
  // entered it.
  knownLimitClosedClickThenLocatorClick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(140, 0, { steps: 4 }); await pg.mouse.click(160, 0); await pg.mouse.move(125, 0); locator(pg, null, { downs: 1 }); }),
  knownLimitClosedMoveInClickThenLocatorClick: await claimed(async (pg) => { pg.seen.closed = [150, 400]; await pg.mouse.move(150, 0, { steps: 6 }); await pg.mouse.click(150, 0); await pg.mouse.move(125, 0); locator(pg, null, { downs: 1 }); }),
};
{
  // Typing inside a gesture goes a character at a time: Playwright's own delay, STEP_MS; outside, as given.
  const pg = stand({ value: null });
  c.handler(pg);
  await pg.mouse.move(0, 0);
  await pg.keyboard.type("ab");
  errors.length = 0;
  await film.gesture(pg, "typing", async () => {
    await pg.keyboard.type("cd");
    await pg.keyboard.type("ef", { delay: 200 });
    await pg.keyboard.type("x".repeat(37));
  });
  out.typed = { calls: pg.calls.filter((x) => x[0] === "type").map((x) => x.slice(1, -1)), counts: { ...film.paceCounts(pg) }, said: errors.join("") };
}
{
  // Past MAX_TYPED characters in one call, a key would go under a video frame: it runs at the cap and counts as
  // unpaced. A spec's own delay of a frame or more keeps it paced.
  const pg = stand({ value: null });
  c.handler(pg);
  await pg.mouse.move(0, 0);
  errors.length = 0;
  await film.gesture(pg, "long typing", async () => {
    await pg.keyboard.type("x".repeat(38));
    await pg.keyboard.type("y".repeat(60), { delay: 40 });
  });
  out.longTyped = { calls: pg.calls.filter((x) => x[0] === "type").map((x) => x.slice(1, -1)), counts: { ...film.paceCounts(pg) }, said: errors.join("") };
}
{
  // The double-click's wait comes once: PRESS_MS, not twice.
  const pg = stand({ value: null });
  c.handler(pg);
  await pg.mouse.move(0, 0);
  const t0 = now();
  await film.gesture(pg, "a double-click", () => pg.mouse.dblclick(0, 0));
  out.dblclickMs = now() - t0;
  out.dblclickCalls = pg.calls.filter((x) => x[0] === "click").map((x) => x[3]);
}

// The gesture's "Watch" caption: cleared when it ends, kept when a step inside it replaced it, and an enclosing
// gesture's given back.
async function captionsOf(steps) {
  const pg = stand({ value: null });
  c.handler(pg);
  await pg.mouse.move(0, 0);
  pg.calls.length = 0;
  await steps(pg);
  return pg.calls.filter((x) => x[0] === "evaluate" && Array.isArray(x[1])).map((x) => x[1][1]);
}
out.captions = {
  cleared: await captionsOf((pg) => film.gesture(pg, "a gesture", async () => {})),
  stepInside: await captionsOf((pg) => film.gesture(pg, "a gesture", () => film.caption(pg, "Step 3: the popup open"))),
  nested: await captionsOf((pg) => film.gesture(pg, "outer", () => film.gesture(pg, "inner", async () => {}))),
};
out.claims.untracked = film.paceClaim(stand({ value: null }));

// The video's chapters, each case in a module of its own (which page gets chapters is the module's state): what the
// helper's filmed page captions, timed from its first document's start, in FACTORY_EVIDENCE_CHAPTERS.
{
  const fs = await import("node:fs"), os = await import("node:os"), path = await import("node:path");
  const { pathToFileURL } = await import("node:url");
  const fresh = (name) => import(`${pathToFileURL(modulePath).href}?${name}`);
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "film-chapters-")), "chapters.json");
  process.env.FACTORY_EVIDENCE_CHAPTERS = file;
  const read = () => (fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : null);
  const said = () => errors.filter((e) => e.includes("chapter")).join("");
  const ch = {};
  // The proof: no binding, the page's script asks for no start, and nothing is written.
  env("0", "1");
  let m = await fresh("proof");
  {
    const cx = context();
    await m.filmContext(cx);
    const pg = stand({ value: null });
    await m.caption(pg, "Step 1: the board");
    ch.proof = { bindings: Object.keys(cx.bindings), script: cx.scripts[0].content.endsWith(", null);"), file: read() };
  }
  env("1", "1");
  m = await fresh("filmed");
  const cx = context();
  await m.filmContext(cx);
  ch.bindings = Object.keys(cx.bindings);
  ch.script = cx.scripts[0].content.endsWith(', "__factoryFilmStarted");');
  ch.filmedScript = cx.scripts[0].content;
  const pg = stand({ value: null }), other = stand({ value: null });
  cx.handler(pg);
  cx.handler(other);
  const started = cx.bindings.__factoryFilmStarted;
  errors.length = 0;
  // A caption timed before the page's start reached the module (but after it): kept, written once the start is known.
  pg.seen.shownAt = 1100;
  await m.caption(pg, "Step 1: before the start was known");
  ch.beforeStart = read();
  await started({ page: pg }, { at: 1000, doc: "first" });
  ch.afterStart = read();
  // A later document doesn't move the start; another page's, or a start that isn't a time, is ignored.
  await started({ page: pg }, { at: 5000, doc: "first" });
  await started({ page: other }, { at: 10, doc: "first" });
  await started({ page: pg }, { at: "10", doc: "first" });
  pg.seen.shownAt = 1250;
  await m.caption(pg, "Step 2: the board");
  pg.seen.shownAt = 2000;
  await m.gesture(pg, "drag the card", async () => {});
  pg.seen.shownAt = 1500;
  await m.caption(pg, "Step 12: shown earlier than the last");
  pg.seen.shownAt = 3000.6;
  await m.caption(pg, "No step named here");
  pg.seen.shownAt = null;
  await m.caption(pg, "Step 13: the page didn't say when");
  await m.caption(pg, "Step 14: nor here");
  other.seen.shownAt = 4000;
  await m.caption(other, "Step 1: a second page of the context");
  ch.file = read();
  ch.said = said();
  errors.length = 0;
  pg.seen.shownAt = 5000;
  for (let i = 0; i < 60; i++) await m.caption(pg, `Step ${i + 20}: again`);
  ch.capped = read().length;
  ch.cappedSaid = said();
  // A second filmed context, and one filmed with a page already open, get none.
  const later = context();
  await m.filmContext(later);
  // Two contexts filmed before either opens a page: the first filmed keeps the chapters, whichever opens a page first.
  {
    const where7 = path.join(path.dirname(file), "two-contexts", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where7;
    const mod7 = await fresh("twoContexts");
    const first = context(), second = context();
    await mod7.filmContext(first);
    await mod7.filmContext(second);
    const pgB = stand({ value: null, shownAt: 1200 }), pgA = stand({ value: null, shownAt: 1300 });
    second.handler(pgB);
    first.handler(pgA);
    await first.bindings.__factoryFilmStarted({ page: pgA }, { at: 1000, doc: "first" });
    await mod7.caption(pgB, "Step 1: the second context's page");
    await mod7.caption(pgA, "Step 1: the first context's page");
    ch.twoContexts = { secondBinding: Object.keys(second.bindings), file: JSON.parse(fs.readFileSync(where7, "utf8")) };
    process.env.FACTORY_EVIDENCE_CHAPTERS = file;
  }
  const opened = context();
  opened.pages = () => [stand({ value: null })];
  await (await fresh("open")).filmContext(opened);
  ch.noneFor = { later: Object.keys(later.bindings), opened: Object.keys(opened.bindings) };
  // A folder the helper hasn't made yet (it empties it when the run starts) is made; nowhere to write (its parent is a
  // file): nothing written, nothing thrown.
  const once = async (name, where) => {
    process.env.FACTORY_EVIDENCE_CHAPTERS = where;
    const mod = await fresh(name);
    const cx2 = context();
    await mod.filmContext(cx2);
    const pg2 = stand({ value: null, shownAt: 1100 });
    cx2.handler(pg2);
    await cx2.bindings.__factoryFilmStarted({ page: pg2 }, { at: 1000, doc: "first" });
    errors.length = 0;
    await mod.caption(pg2, "Step 1: the board");
    return fs.existsSync(where) ? JSON.parse(fs.readFileSync(where, "utf8")) : said();
  };
  ch.unmade = await once("unmade", path.join(path.dirname(file), "evidence", "chapters.json"));
  ch.nowhere = await once("nowhere", path.join(file, "chapters.json"));
  // A caption on the new page's blank document (page.setContent there, or no navigation yet): the video started before
  // any start the page can tell, so no chapters at all. One on the first real document before its first frame shows
  // in that frame: at 0.
  {
    const where = path.join(path.dirname(file), "set-content", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where;
    const mod = await fresh("setContent");
    const cx3 = context();
    await mod.filmContext(cx3);
    const pg3 = stand({ value: null, shownAt: 900, real: false });
    cx3.handler(pg3);
    errors.length = 0;
    await mod.caption(pg3, "Step 1: on the blank document");
    await cx3.bindings.__factoryFilmStarted({ page: pg3 }, { at: 1000, doc: "first" });
    Object.assign(pg3.seen, { shownAt: 1500, real: true });
    await mod.caption(pg3, "Step 2: after the navigation");
    ch.setContent = { file: fs.existsSync(where), said: said() };
    const where2 = path.join(path.dirname(file), "before-frame", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where2;
    const mod2 = await fresh("beforeFrame");
    const cx4 = context();
    await mod2.filmContext(cx4);
    const pg4 = stand({ value: null, shownAt: 950 });
    cx4.handler(pg4);
    await mod2.caption(pg4, "Step 1: before the first frame");
    await cx4.bindings.__factoryFilmStarted({ page: pg4 }, { at: 1000, doc: "first" });
    pg4.seen.shownAt = 1400;
    await mod2.caption(pg4, "Step 2: after it");
    ch.beforeFrame = JSON.parse(fs.readFileSync(where2, "utf8"));
    // Of the captions set before the first frame, only the last on the document that rendered shows: one on a document
    // replaced before it rendered, or one the next caption replaced, never did.
    const where3 = path.join(path.dirname(file), "never-shown", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where3;
    const mod3 = await fresh("neverShown");
    const cx5 = context();
    await mod3.filmContext(cx5);
    const pg5 = stand({ value: null, shownAt: 900, doc: "gone" });
    cx5.handler(pg5);
    // The new page's own blank document rendering first is never the start.
    await cx5.bindings.__factoryFilmStarted({ page: pg5 }, { at: 100, doc: "blank", blank: true });
    await mod3.caption(pg5, "Step 1: on a document replaced before it rendered");
    Object.assign(pg5.seen, { shownAt: 950, doc: "first" });
    await mod3.caption(pg5, "Step 2: replaced by the next caption");
    pg5.seen.shownAt = 970;
    await mod3.caption(pg5, "Step 3: shows in the first frame");
    await cx5.bindings.__factoryFilmStarted({ page: pg5 }, { at: 1000, doc: "first" });
    pg5.seen.shownAt = 1300;
    await mod3.caption(pg5, "Step 4: after it");
    ch.neverShown = JSON.parse(fs.readFileSync(where3, "utf8"));
    // Only the last before the frame, and on another document than the one that rendered: none before it.
    const where4 = path.join(path.dirname(file), "other-doc", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where4;
    const mod4 = await fresh("otherDoc");
    const cx6 = context();
    await mod4.filmContext(cx6);
    const pg6 = stand({ value: null, shownAt: 900, doc: "gone" });
    cx6.handler(pg6);
    await mod4.caption(pg6, "Step 1: on a document replaced before it rendered");
    await cx6.bindings.__factoryFilmStarted({ page: pg6 }, { at: 1000, doc: "first" });
    ch.otherDocBefore = fs.existsSync(where4);
    Object.assign(pg6.seen, { shownAt: 1200, doc: "first" });
    await mod4.caption(pg6, "Step 2: after the frame");
    ch.otherDoc = JSON.parse(fs.readFileSync(where4, "utf8"));
    // Later documents the same way, each from its own first frame; a clear before a document's first frame, or a blank
    // caption, leaves nothing to show, and is no chapter itself.
    const where5 = path.join(path.dirname(file), "later-docs", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where5;
    const mod5 = await fresh("laterDocs");
    const cx7 = context();
    await mod5.filmContext(cx7);
    const pg7 = stand({ value: null, shownAt: 950, doc: "first" });
    cx7.handler(pg7);
    const say = async (at, doc, text) => { Object.assign(pg7.seen, { shownAt: at, doc }); await mod5.caption(pg7, text); };
    await say(950, "first", "Watch: a gesture before the first frame");
    await say(960, "first", "");
    await cx7.bindings.__factoryFilmStarted({ page: pg7 }, { at: 1000, doc: "first" });
    await say(1200, "first", "Step 1: the board");
    await say(1300, "first", "   ");
    await say(2900, "second", "Step 2: replaced before the second page rendered");
    await say(2950, "second", "Step 3: shows in the second page's first frame");
    await say(3100, "gone", "Step 4: on a page replaced before it rendered");
    await cx7.bindings.__factoryFilmStarted({ page: pg7 }, { at: 3000, doc: "second" });
    await cx7.bindings.__factoryFilmStarted({ page: pg7 }, { at: 3500, doc: "third" });
    await say(3600, "third", "Step 5: on the third page");
    // A blank document the page goes to later renders like any other; the new page's own blank one never counts.
    await cx7.bindings.__factoryFilmStarted({ page: pg7 }, { at: 3900, doc: "blank-later", blank: true });
    await say(4000, "blank-later", "Step 6: on a blank page set later");
    ch.laterDocs = JSON.parse(fs.readFileSync(where5, "utf8"));
  }
  // Content set before the first navigation, with no caption on it: the same.
  {
    const where = path.join(path.dirname(file), "set-content-quiet", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where;
    const mod = await fresh("setContentQuiet");
    const cx4 = context();
    await mod.filmContext(cx4);
    const pg4 = stand({ value: null, shownAt: 1500 });
    cx4.handler(pg4);
    errors.length = 0;
    await pg4.setContent("<p>a page</p>");
    await cx4.bindings.__factoryFilmStarted({ page: pg4 }, { at: 1000, doc: "first" });
    await mod.caption(pg4, "Step 1: after the navigation");
    // The main frame's own setContent: the same.
    const where3 = path.join(path.dirname(file), "frame-set-content", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where3;
    const mod3 = await fresh("frameSetContent");
    const cx6 = context();
    await mod3.filmContext(cx6);
    const pg6 = stand({ value: null, shownAt: 1500 });
    const main = { async setContent() { pg6.calls.push(["frameSetContent"]); } };
    pg6.mainFrame = () => main;
    cx6.handler(pg6);
    await pg6.mainFrame().setContent("<p>a page</p>");
    await cx6.bindings.__factoryFilmStarted({ page: pg6 }, { at: 1000, doc: "first" });
    await mod3.caption(pg6, "Step 1: after the navigation");
    ch.frameSetContent = { file: fs.existsSync(where3), reached: pg6.calls.some((c) => c[0] === "frameSetContent") };
    // After a navigation, set content is the same footage: chapters go on.
    const where2 = path.join(path.dirname(file), "set-content-after", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where2;
    const mod2 = await fresh("setContentAfter");
    const cx5 = context();
    await mod2.filmContext(cx5);
    const pg5 = stand({ value: null, shownAt: 1500 });
    cx5.handler(pg5);
    await cx5.bindings.__factoryFilmStarted({ page: pg5 }, { at: 1000, doc: "first" });
    await pg5.setContent("<p>a page</p>");
    await mod2.caption(pg5, "Step 1: after set content");
    ch.setContentQuiet = { file: fs.existsSync(where), said: said(), after: JSON.parse(fs.readFileSync(where2, "utf8")) };
    // Set content right after a navigation, before the page's first rendering reached the module: a real document, so
    // chapters go on.
    const where6 = path.join(path.dirname(file), "set-content-early", "chapters.json");
    process.env.FACTORY_EVIDENCE_CHAPTERS = where6;
    const mod6 = await fresh("setContentEarly");
    const cx8 = context();
    await mod6.filmContext(cx8);
    const pg8 = stand({ value: null, shownAt: 1500 });
    pg8.url = () => "http://127.0.0.1:5173/";
    cx8.handler(pg8);
    await pg8.setContent("<p>a page</p>");
    await cx8.bindings.__factoryFilmStarted({ page: pg8 }, { at: 1000, doc: "first" });
    await mod6.caption(pg8, "Step 1: after set content");
    ch.setContentEarly = JSON.parse(fs.readFileSync(where6, "utf8"));
  }
  delete process.env.FACTORY_EVIDENCE_CHAPTERS;
  ch.max = m.MAX_CHAPTERS;
  out.chapters = ch;
}
out.constants = { STEP_MS: film.STEP_MS, MOVE_CAP_MS: film.MOVE_CAP_MS, PRESS_MS: film.PRESS_MS };
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class Film(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", HARNESS, str(MODULE)], capture_output=True, text=True,
                           timeout=60)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout)
        cls.step, cls.cap, cls.press = (cls.r["constants"][k] for k in ("STEP_MS", "MOVE_CAP_MS", "PRESS_MS"))

    def test_a_run_with_video_is_drawn_and_only_the_filmed_pass_is_paced(self):
        self.assertEqual(self.r["filming"], [True, False, False, False])
        self.assertEqual(self.r["drawing"], [True, False, True, False])
        self.assertEqual(self.r["unfilmedContext"], {"filmed": False, "scripts": 0, "listening": False})
        self.assertEqual(self.r["proofContext"], {"filmed": True, "scripts": 1, "listening": False,
                                                  "openPage": [["evaluate", "script"]]})
        self.assertTrue(self.r["filmedContext"])

    def test_the_proof_is_drawn_but_never_captioned_or_paced(self):
        # No caption and no round trip to the page: only the spec's own inputs, as it sends them.
        self.assertEqual(self.r["proofGesture"], "ran")
        self.assertEqual(self.r["proofCalls"], [["move", 400, 290, {"steps": 12}], ["click", 400, 290],
                                                ["press", "Escape"]])
        self.assertLess(self.r["proofMs"], self.press - 100)  # a paced press alone waits PRESS_MS
        self.assertEqual(self.r["proofCounts"], {"gestures": 0, "paced": 0, "unpaced": 0, "unchecked": 0})
        self.assertEqual(self.r["proofClaim"], "")

    def test_a_gesture_on_a_page_nobody_filmed_just_runs(self):
        self.assertEqual(self.r["untrackedGesture"], "ran")
        self.assertEqual(self.r["untrackedCalls"], [["move", 10, 10, {"steps": 12}]])
        self.assertLess(self.r["untrackedMs"], 12 * self.step - 100)  # a paced 12-step move

    def test_the_page_reports_its_first_rendering_only_in_the_filmed_pass(self):
        # The page's script reports when a document first renders, from the browser's own requestAnimationFrame, kept
        # before the page's scripts run; the proof's script asks for nothing.
        self.assertIn("window.requestAnimationFrame(() => after.port2.postMessage(0))", self.r["chapters"]["filmedScript"])
        self.assertTrue(self.r["chapters"]["filmedScript"].endswith(', "__factoryFilmStarted");'))

    def test_the_page_script_parses(self):
        self.assertIs(self.r["scriptParses"], True)

    def test_outside_a_gesture_nothing_waits(self):
        self.assertEqual(self.r["outside"]["calls"], [["move", 100, 50, {"steps": 12}], ["press", "Enter"]])
        self.assertLess(self.r["outside"]["ms"], self.press - 100)  # a paced press

    def test_a_paced_move_sends_playwrights_own_points_one_at_a_time(self):
        inside = self.r["inside"]
        self.assertEqual(inside["result"], 7)
        moves = inside["moves"]
        self.assertEqual(len(moves), 12)
        for i, m in enumerate(moves, start=1):
            # Playwright's server Mouse.move: from + (to - from) * (i / steps); the last lands exactly on the target.
            want = (400, 290) if i == 12 else (100 + (400 - 100) * (i / 12), 50 + (290 - 50) * (i / 12))
            self.assertEqual((m[1], m[2]), want)
            self.assertEqual(len(m), 4, "one step a call, with no steps option")
        gaps = [b[-1] - a[-1] for a, b in zip(moves, moves[1:])]
        self.assertGreaterEqual(min(gaps), self.step - 5)
        # The gesture's caption, then the strip cleared when it ends.
        self.assertEqual(inside["captions"], [["factory-film", "Watch: cross the button to the card"], ["factory-film", ""]])

    def test_a_press_waits_first(self):
        down, up, key = self.r["presses"]
        self.assertEqual([down[0], up[0], key[0]], ["down", "up", "press"])
        self.assertGreaterEqual(down[1], self.press - 5)
        self.assertGreaterEqual(key[1] - up[1], self.press - 5)

    def test_an_unknown_start_runs_unpaced_and_says_so(self):
        self.assertEqual(self.r["unknownStart"]["moves"], [["move", 10, 10, {"steps": 6}]])
        self.assertIn("ran unpaced", self.r["unknownStart"]["said"])

    def test_a_long_move_is_capped(self):
        self.assertEqual(self.r["capped"]["moves"], 60)
        self.assertLess(self.r["capped"]["ms"], 60 * self.step - 1000)  # uncapped
        self.assertGreaterEqual(self.r["capped"]["ms"], self.cap - 100)

    def test_a_gesture_that_throws_stops_pacing(self):
        self.assertEqual(self.r["thrown"], "boom")
        self.assertEqual(self.r["afterThrow"]["calls"], 1)
        self.assertLess(self.r["afterThrow"]["ms"], 5 * self.step - 100)  # a paced 5-step move

    def test_bad_text_is_refused_everywhere(self):
        self.assertEqual(self.r["bad"], [["label", "TypeError"], ["caption", "TypeError"], ["number", "TypeError"]])

    def test_each_step_is_held_after_the_browser_takes_it(self):
        # A step's own round trip (120 ms here) doesn't shorten the hold: part of that delay can come after the page
        # already has the event, so only a hold after it keeps the page's steps STEP_MS apart.
        gaps = self.r["slowGaps"]
        self.assertEqual(len(gaps), 3)
        self.assertGreaterEqual(min(gaps), 120 + self.step - 10)

    def test_set_content_listens_again(self):
        self.assertEqual(self.r["setContent"], ["setContent", "evaluate"])


    def test_text_is_measured_in_characters_and_printable_as_the_manifest_means_it(self):
        self.assertEqual(self.r["astral"], [["300 faces", "accepted"], ["301 faces", "TypeError"],
                                            ["a no-break space", "TypeError"], ["a lone surrogate", "TypeError"],
                                            ["plain spaces", "accepted"]])
        # 299 whole faces and the ellipsis: the cut never splits a surrogate pair.
        self.assertEqual(self.r["astralCaption"], [300, True, False, True])

    def test_pace_counts_say_what_the_gestures_paced(self):
        counts = self.r["counts"]
        zero = {"gestures": 0, "paced": 0, "unpaced": 0, "unchecked": 0}
        self.assertEqual(counts["untracked"], zero)
        self.assertEqual(counts["outside"], zero, "nothing outside a gesture counts")
        self.assertEqual(counts["paced"], {"gestures": 1, "paced": 1, "unpaced": 0, "unchecked": 0})
        self.assertEqual(counts["presses"], {"gestures": 2, "paced": 3, "unpaced": 0, "unchecked": 0})
        self.assertEqual(counts["unknownStart"], {"gestures": 3, "paced": 3, "unpaced": 1, "unchecked": 0})
        self.assertEqual(counts["fractional"], {"gestures": 4, "paced": 3, "unpaced": 2, "unchecked": 0})
        self.assertIn("isn't a whole number", counts["fractionalSaid"])


    def test_pace_claim_says_paced_only_when_every_pointer_input_travelled_at_a_persons_pace(self):
        claims = self.r["claims"]
        paced = "; filmed at a person's pace where captioned \"Watch\""
        unpaced = "; filmed, but a move captioned \"Watch\" ran at full speed"
        def n(paced=0, unpaced=0, unchecked=0):
            return {"gestures": 1, "paced": paced, "unpaced": unpaced, "unchecked": unchecked}
        want = {
            "stepped": (n(1), paced, None),
            "steppedThenClickThere": (n(2), paced, None),
            "clickNear": (n(2), paced, None),  # 28 px away: within a step
            "oneStepShort": (n(1), paced, None),  # 30 px: within a step
            "keysOnly": (n(1), paced, None),
            "chordAndTyping": (n(2), paced, None),  # Shift+A is two keydowns, "bc" two more: none extra
            # Something other than page.mouse moved the pointer: checked before a press, and when the gesture ends.
            "hoverThenClick": (n(0, 1), unpaced, "moved outside page.mouse"),
            "hoverThenDown": (n(0, 2), unpaced, "moved outside page.mouse"),
            "steppedThenLocatorHover": (n(1, 1), unpaced, "during the gesture"),
            # A press or key the module didn't send, even where the pointer already was.
            "steppedThenLocatorClickThere": (n(1, 1), unpaced, "didn't send"),
            "locatorKey": (n(1, 1), unpaced, "didn't send"),
            # Jumps: a step longer than MAX_STEP_PX.
            "oneStepAcross": (n(0, 1), unpaced, "jumped"),
            "twoStepsAcross": (n(0, 1), unpaced, "jumped"),
            "clickAway": (n(1, 1), unpaced, "jumped"),
            # A start the page hasn't seen runs unpaced, so the film sends the proof's points.
            "unplaced": (n(0, 1), unpaced, "place it with page.mouse"),
            "moveAfterLoad": (n(0, 1, 1), unpaced, "place it with page.mouse"),
            # What can't be checked makes no claim either way.
            "clickThatLoads": (n(2, 0, 1), "", "not checked"),
            "clickWhileLoading": (n(2, 0, 1), "", "not checked"),
            "overAFrame": (n(1, 0, 2), "", "not checked"),
            "nothing": (n(), "", None),
            "plusKeyThenLocatorKey": (n(1, 1), unpaced, "didn't send"),
            "typedOffLayoutThenLocatorKeys": (n(1, 1), unpaced, "didn't send"),
            "controlPlus": (n(1), paced, None),
            "dblclick": (n(2), paced, None),
            "dblclickThenLocatorClicks": (n(2, 1), unpaced, "didn't send"),
            "pathCrossesAFrame": (n(0, 1), unpaced, "lands on a frame"),
            "clickIntoAFrame": (n(1, 0, 1), "", "not checked"),
            "typedIntoAFrame": (n(1, 0, 1), "", "not checked"),
            "typedIntoAFrameThenLocatorKeys": (n(1, 1, 1), unpaced, "didn't send"),
            "clickOutOfAFrame": (n(1, 0, 2), "", "not checked"),
            "farClickIntoAFrame": (n(1, 1), unpaced, "jumped"),
            "pageSawAJump": (n(0, 1), unpaced, "saw the pointer jump 204 px"),
            "pageSawStepsOnly": (n(1), paced, None),
            "pageSawADragsRounding": (n(1), paced, None),
            "pageSawPastTheSlack": (n(0, 1), unpaced, "saw the pointer jump 42 px"),
            # A frame in a closed shadow root: the page's view left behind where a move ended unseen is "not checked".
            "closedInto": (n(0, 1, 1), unpaced, "saw the pointer jump 150 px"),
            "closedOneStepIn": (n(1, 0, 1), "", "not checked"),
            "closedThenSeen": (n(1), paced, None),
            "closedInAndOut": (n(0, 2), unpaced, "can't be checked"),
            "closedThenLocatorHover": (n(1, 1), unpaced, "during the gesture"),
            "closedDown": (n(1, 0, 2), "", "not checked"),
            "closedDownThenLocatorClick": (n(1, 1, 1), unpaced, "didn't send"),
            "closedClick": (n(1, 0, 2), "", "not checked"),
            "closedClickThenLocatorClick": (n(1, 1, 1), unpaced, "didn't send"),
            "closedDblclick": (n(1, 0, 2), "", "not checked"),
            "closedClickOut": (n(1, 0, 1), "", "not checked"),
            "closedThenLoadThenDown": (n(1, 1, 1), unpaced, "so its start isn't known"),
            "knownLimitClosedClickThenLocatorClick": (n(3), paced, None),
            "knownLimitClosedMoveInClickThenLocatorClick": (n(3), paced, None),
        }
        # A click back out of a frame reaches the page and is counted as sent: no press reads as foreign.
        self.assertNotIn("didn't send", claims["clickOutOfAFrame"]["said"])
        # Where the page lost the pointer in a frame, the module's own move doesn't read as a locator's.
        for case in ("closedInto", "closedOneStepIn", "closedInAndOut", "closedDown", "closedClick", "closedDblclick",
                     "closedClickOut"):
            with self.subTest(case=case):
                self.assertNotIn("moved outside page.mouse", claims[case]["said"])
        # A click or double-click where the pointer was lost, and one back out, leave no press reading as foreign.
        for case in ("closedClick", "closedDblclick", "closedClickOut"):
            with self.subTest(case=case):
                self.assertNotIn("didn't send", claims[case]["said"])
        self.assertEqual(sorted(want), sorted(k for k in claims if k != "untracked"))
        for case, (counts, claim, said) in want.items():
            with self.subTest(case=case):
                self.assertEqual(claims[case]["counts"], counts)
                self.assertEqual(claims[case]["claim"], claim)
                if said:
                    self.assertIn(said, claims[case]["said"])
                else:
                    self.assertEqual(claims[case]["said"], "")
        self.assertEqual(claims["untracked"], "")


    def test_the_gestures_caption_ends_with_it(self):
        captions = self.r["captions"]
        self.assertEqual(captions["cleared"], ["Watch: a gesture", ""])
        self.assertEqual(captions["stepInside"], ["Watch: a gesture", "Step 3: the popup open"])
        self.assertEqual(captions["nested"], ["Watch: outer", "Watch: inner", "Watch: outer", ""])


    def test_the_proof_has_no_chapters(self):
        self.assertEqual(self.r["chapters"]["proof"], {"bindings": [], "script": True, "file": None})

    def test_the_filmed_page_gets_a_chapter_for_each_caption(self):
        ch = self.r["chapters"]
        self.assertEqual(ch["bindings"], ["__factoryFilmStarted"])
        self.assertTrue(ch["script"])
        self.assertIsNone(ch["beforeStart"])
        self.assertEqual(ch["afterStart"], [{"step": 1, "at_ms": 100, "text": "Step 1: before the start was known"}])
        # Timed from the first document's start, never going back; the gesture's "Watch" is one, its clearing isn't;
        # step is the n a "Step n: " caption names; a caption the page didn't time, or another page's, is none.
        self.assertEqual(ch["file"], [
            {"step": 1, "at_ms": 100, "text": "Step 1: before the start was known"},
            {"step": 2, "at_ms": 250, "text": "Step 2: the board"},
            {"step": None, "at_ms": 1000, "text": "Watch: drag the card"},
            {"step": 12, "at_ms": 1000, "text": "Step 12: shown earlier than the last"},
            {"step": None, "at_ms": 2001, "text": "No step named here"}])
        self.assertEqual(ch["said"].count("a caption has no chapter"), 1)

    def test_chapters_stop_at_the_cap(self):
        ch = self.r["chapters"]
        self.assertEqual(ch["max"], 50)
        self.assertEqual(ch["capped"], 50)
        self.assertEqual(ch["cappedSaid"].count("chapters stop at 50"), 1)

    def test_only_the_first_context_filmed_before_its_page_opens_gets_chapters(self):
        self.assertEqual(self.r["chapters"]["noneFor"], {"later": [], "opened": []})
        self.assertEqual(self.r["chapters"]["twoContexts"], {
            "secondBinding": [], "file": [{"step": 1, "at_ms": 300, "text": "Step 1: the first context's page"}]})

    def test_a_caption_on_the_blank_document_turns_chapters_off(self):
        self.assertEqual(self.r["chapters"]["setContent"]["file"], False)
        self.assertEqual(self.r["chapters"]["setContent"]["said"].count("the video gets no chapters"), 1)

    def test_captions_that_never_showed_are_no_chapters(self):
        self.assertEqual(self.r["chapters"]["neverShown"], [
            {"step": 3, "at_ms": 0, "text": "Step 3: shows in the first frame"},
            {"step": 4, "at_ms": 300, "text": "Step 4: after it"}])
        self.assertFalse(self.r["chapters"]["otherDocBefore"])
        self.assertEqual(self.r["chapters"]["otherDoc"], [{"step": 2, "at_ms": 200, "text": "Step 2: after the frame"}])

    def test_each_document_shows_only_what_was_there_at_its_first_frame(self):
        self.assertEqual(self.r["chapters"]["laterDocs"], [
            {"step": 1, "at_ms": 200, "text": "Step 1: the board"},
            {"step": 3, "at_ms": 2000, "text": "Step 3: shows in the second page's first frame"},
            {"step": 5, "at_ms": 2600, "text": "Step 5: on the third page"},
            {"step": 6, "at_ms": 3000, "text": "Step 6: on a blank page set later"}])

    def test_a_caption_before_the_first_frame_is_at_0(self):
        self.assertEqual(self.r["chapters"]["beforeFrame"], [{"step": 1, "at_ms": 0, "text": "Step 1: before the first frame"},
                                                             {"step": 2, "at_ms": 400, "text": "Step 2: after it"}])

    def test_content_set_before_the_first_navigation_turns_chapters_off(self):
        quiet = self.r["chapters"]["setContentQuiet"]
        self.assertEqual(quiet["file"], False)
        self.assertIn("the video gets no chapters: page.setContent before the page's first navigation", quiet["said"])
        self.assertEqual(quiet["after"], [{"step": 1, "at_ms": 500, "text": "Step 1: after set content"}])
        self.assertEqual(self.r["chapters"]["frameSetContent"], {"file": False, "reached": True})
        # After a navigation, before its first rendering reached the module: chapters go on.
        self.assertEqual(self.r["chapters"]["setContentEarly"], [{"step": 1, "at_ms": 500, "text": "Step 1: after set content"}])

    def test_chapters_that_cant_be_written_cost_only_themselves(self):
        self.assertEqual(self.r["chapters"]["unmade"], [{"step": 1, "at_ms": 100, "text": "Step 1: the board"}])
        self.assertIn("the video's chapters weren't written", self.r["chapters"]["nowhere"])

    def test_a_double_click_goes_through_playwrights_click_once(self):
        self.assertEqual(self.r["dblclickCalls"], [{"clickCount": 2}])
        self.assertLess(self.r["dblclickMs"], 2 * self.press, "waited once, not twice")


    def test_typing_inside_a_gesture_goes_a_character_at_a_time(self):
        # Capped like a move: 37 characters share MOVE_CAP_MS, each still held a video frame (STEP_MS / 2); a longer
        # delay from the spec is kept.
        typed = self.r["typed"]
        self.assertEqual(typed["calls"], [["ab"], ["cd", {"delay": self.step}], ["ef", {"delay": 200}],
                                          ["x" * 37, {"delay": self.cap / 37}]])
        self.assertGreaterEqual(self.cap / 37, self.step / 2)
        self.assertEqual(typed["counts"], {"gestures": 1, "paced": 3, "unpaced": 0, "unchecked": 0})
        self.assertEqual(typed["said"], "")

    def test_typing_too_long_for_the_cap_counts_as_unpaced(self):
        # 38 characters would go under a frame a key: run at the cap, unpaced. The spec's own 40 ms keeps 60 paced.
        long = self.r["longTyped"]
        self.assertEqual(long["calls"], [["x" * 38, {"delay": self.cap / 38}], ["y" * 60, {"delay": 40}]])
        self.assertEqual(long["counts"], {"gestures": 1, "paced": 1, "unpaced": 1, "unchecked": 0})
        self.assertIn("more than 37 characters", long["said"])


if __name__ == "__main__":
    unittest.main()
