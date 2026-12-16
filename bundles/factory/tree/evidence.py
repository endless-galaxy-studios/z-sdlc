"""Pack a stage's browser evidence for upload (process/factory.md, D6 rule 7).

Usage: python3 -I evidence.py <workspace> <evidence dir, relative> <out-dir> <title>

Runs in the agent job after the agent step and quiesce, from the frozen copy (D2 rule 4). The agent writes only the
evidence directory (.factory/evidence/ in the workspace): its files and a manifest.json. Nothing there is trusted:
- the directory is opened component by component without following a link, and only regular files directly in
  it are read, each opened without following a link;
- manifest.json lists the files to keep, at most 30: [{"file", "step", "shows", "bug"}]. A file it doesn't list,
  or one that fails a check, is dropped and said why;
- each file's type is checked by its first bytes, and its bytes are kept as recorded: Playwright wrote them, and
  the report and the artifacts only show them;
- screenshots (PNG): at most 20, each at most 5 MB;
- one video (WebM), at most 50 MB: inside the report when it's at most 20 MB, so the one link plays it on a phone
  too (Safari plays Playwright's WebM), else beside it;
- one Playwright trace (a zip), at most 50 MB;
- 150 MB in all.
A chapters.json beside them (the filmed pass's film module writes it: each caption on the video, as
[{"step", "at_ms", "text"}]) is kept as the record's chapters when the video is: at most 50, in time order, each text
checked as a manifest's `shows` is, and as many as fit the record's room (the report lists them all). Without it, or
without a video, the record has no chapters.
It writes <out-dir>/evidence-report.html (self-contained: the manifest, the screenshots and the video inline, no
script, and a content policy that loads nothing), evidence-video.webm for a video too big for the report,
evidence-trace.zip when there's a trace, and evidence.json (what was packed, and what was dropped and why), which the
writer job renders into the PR. Its video_in_report says where the video went, and its chapters, when there are
any, where in the video each caption shows; what else was kept (a report, a
video, a trace, each file's kind) follows from the kept files' names, so the record doesn't repeat it. That record
also names the issue and the run, from the job's own ISSUE_NUMBER and GITHUB_RUN_ID, so the archive (host/
evidence_archive.py) files the run's evidence where the PR said it would be. It prints
a summary, and step outputs when GITHUB_OUTPUT is set: report, video and trace say which files to upload. Evidence is optional: no directory, or nothing to keep, packs
nothing and exits 0.
"""

import base64
import html
import json
import os
import pathlib
import re
import stat
import sys

MAX_ENTRIES = 30
MAX_PNG, MAX_PNG_COUNT = 5 << 20, 20
MAX_VIDEO = 50 << 20
# The largest video the report holds: 27 MB as base64, and with 20 screenshots at their cap the report stays under the
# archive's 200 MB a file.
MAX_EMBED = 20 << 20
MAX_TRACE = 50 << 20
MAX_TOTAL = 150 << 20
MAX_SHOWS = 300
MAX_DROPPED = 20
MAX_CHAPTERS, MAX_CHAPTER_MS = 50, 24 * 3600 * 1000
# The record goes to the writer job as a step output and then one environment string, which Linux caps at 128 KiB:
# the chapters take only what's left of this, JSON as main() writes it, and the report lists them all.
RECORD_ROOM = 64 << 10
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(png|webm|zip)")
KINDS = {"png": "screenshot", "webm": "video", "zip": "trace"}
MAX_WHY = 200
# What each kind's file starts with, as Playwright writes it.
MAGIC = {"png": (b"\x89PNG\r\n\x1a\n", "not a PNG"), "webm": (b"\x1a\x45\xdf\xa3", "not a WebM video"),
         "zip": (b"PK\x03\x04", "not a zip")}


class Bad(Exception):
    pass


def open_dir(base, rel):
    """A descriptor for base/rel, each component opened without following a link; None if it doesn't exist."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(base, flags)
    try:
        for part in pathlib.PurePosixPath(rel).parts:
            if part in (".", "..", "/"):
                raise Bad(f"the evidence directory {rel!r} must be a plain relative path")
            nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except FileNotFoundError:
        os.close(fd)
        return None
    except OSError as e:
        os.close(fd)
        raise Bad(f"the evidence directory isn't a plain directory: {e.strerror}")


def read_file(dir_fd, name, cap):
    """A regular file's bytes, opened without following a link, refused past cap."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError as e:
        raise Bad(f"can't open it: {e.strerror}")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Bad("not a regular file")
        if st.st_size > cap:
            raise Bad(f"{st.st_size} bytes, over the cap of {cap}")
        data = b""
        while len(data) <= cap:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
        if len(data) > cap:
            raise Bad(f"over the cap of {cap} bytes")
        return data
    finally:
        os.close(fd)


def checked(kind, data):
    """The file's bytes, as recorded, once its first bytes say it's what its name says."""
    magic, why = MAGIC[kind]
    if not data.startswith(magic) or (kind == "webm" and b"webm" not in data[:64]):
        raise Bad(why)
    return data


def plain(text, cap=80):
    """Text that's safe anywhere: printable ASCII, everything else escaped (a name that isn't UTF-8, which os.listdir
    hands over with surrogates, a control character or a newline that would start a workflow command), capped."""
    return "".join(c if " " <= c <= "~" else c.encode("unicode_escape", "backslashreplace").decode("ascii")
                   for c in text)[:cap]


def manifest_entries(raw):
    try:
        entries = json.loads(raw)
    except ValueError:
        raise Bad("manifest.json isn't JSON")
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise Bad(f"manifest.json must be a list of at most {MAX_ENTRIES} entries")
    out, seen = [], set()
    for e in entries:
        if not isinstance(e, dict) or set(e) != {"file", "step", "shows", "bug"}:
            raise Bad('each manifest entry is exactly {"file", "step", "shows", "bug"}')
        f, step, shows, bug = e["file"], e["step"], e["shows"], e["bug"]
        if not isinstance(f, str) or not NAME.fullmatch(f) or f in seen:
            raise Bad(f"a manifest file name that isn't plain, or is listed twice: {str(f)[:60]!r}")
        if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 999:
            raise Bad(f"{f}: step must be a whole number from 1 to 999")
        if not isinstance(shows, str) or not shows.strip() or len(shows) > MAX_SHOWS or not shows.isprintable():
            raise Bad(f"{f}: shows must be one printable line of at most {MAX_SHOWS} characters")
        if not isinstance(bug, bool):
            raise Bad(f"{f}: bug must be true or false")
        seen.add(f)
        out.append({"file": f, "step": step, "shows": " ".join(shows.split()), "bug": bug})
    return out


def chapter_list(raw):
    """chapters.json, checked: [{"step": 1 to 999 or null, "at_ms": a whole number, "text"}], in time order."""
    try:
        chapters = json.loads(raw)
    except ValueError:
        raise Bad("chapters.json isn't JSON")
    if not isinstance(chapters, list) or not 0 < len(chapters) <= MAX_CHAPTERS:
        raise Bad(f"chapters.json must be a list of 1 to {MAX_CHAPTERS} chapters")
    out, last = [], 0
    for c in chapters:
        if not isinstance(c, dict) or set(c) != {"step", "at_ms", "text"}:
            raise Bad('each chapter is exactly {"step", "at_ms", "text"}')
        step, at, text = c["step"], c["at_ms"], c["text"]
        if step is not None and (not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 999):
            raise Bad("a chapter's step must be null or a whole number from 1 to 999")
        if not isinstance(at, int) or isinstance(at, bool) or not last <= at <= MAX_CHAPTER_MS:
            raise Bad("a chapter's at_ms must be a whole number of ms, in time order")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_SHOWS or not text.isprintable():
            raise Bad(f"a chapter's text must be one printable line of at most {MAX_SHOWS} characters")
        last = at
        out.append({"step": step, "at_ms": at, "text": " ".join(text.split())})
    return out


def clock(ms):
    """A chapter's time in the video, as m:ss (h:mm:ss past an hour), rounded down: a person who goes there sees the
    caption arrive."""
    m, s = divmod(ms // 1000, 60)
    return f"{m // 60}:{m % 60:02}:{s:02}" if m >= 60 else f"{m}:{s:02}"


def report(title, packed, images, dropped, video=None, chapters=()):
    """The report page. video is (its manifest entry, its bytes, or None when it's too big to go inside)."""
    rows = "".join(
        f"<tr><td>{p['step']}</td><td><code>{html.escape(p['file'])}</code></td><td>{html.escape(p['shows'])}</td>"
        f"<td>{'yes' if p['bug'] else 'no'}</td></tr>" for p in sorted(packed, key=lambda p: (p["step"], p["file"])))
    shots = "".join(
        f"<figure><img alt=\"{html.escape(p['file'])}\" src=\"data:image/png;base64,{base64.b64encode(images[p['file']]).decode()}\">"
        f"<figcaption>Step {p['step']}: {html.escape(p['shows'])}{' (shows the bug)' if p['bug'] else ''}</figcaption></figure>"
        for p in sorted(packed, key=lambda p: (p["step"], p["file"])) if p["file"] in images)
    gone = "".join(f"<li><code>{html.escape(d['file'])}</code>: {html.escape(d['why'])}</li>" for d in dropped)
    film = ""
    if video:
        entry, body = video
        caption = f"Step {entry['step']}: {html.escape(entry['shows'])}{' (shows the bug)' if entry['bug'] else ''}"
        # No script, and no blob: URL: Safari on a phone plays a data: source in a video element, as measured. After
        # the table: a page shows nothing past a data: URL until all of it has arrived.
        film = (f'<figure><video controls playsinline preload="metadata" src="data:video/webm;base64,'
                f'{base64.b64encode(body).decode()}"></video><figcaption>{caption}</figcaption></figure>' if body else
                f"<p>The video, <code>{html.escape(entry['file'])}</code>, is over the {MAX_EMBED >> 20} MB this page "
                f"holds: it's the run's separate video artifact.</p>")
        if chapters:
            film += "<p>Chapters, where each caption first shows in the video:</p><ul>" + "".join(
                f"<li><code>{clock(c['at_ms'])}</code> {html.escape(c['text'])}</li>" for c in chapters) + "</ul>"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; media-src data:; style-src 'unsafe-inline'">
<title>{html.escape(title)}: browser evidence</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem}}
.wide{{overflow-x:auto}}table{{border-collapse:collapse}}
td,th{{border:1px solid #ccc;padding:.3rem .6rem;text-align:left;vertical-align:top}}
figure{{margin:1.5rem 0}}img,video{{max-width:100%;border:1px solid #ccc}}video{{width:100%}}</style></head><body>
<h1>{html.escape(title)}: browser evidence</h1>
<p>Written by the factory's frozen code from what the agent left: the screenshots and the video as recorded. The text
is the agent's own description, shown as text.</p>
<div class="wide"><table><tr><th>Step</th><th>File</th><th>What it shows</th><th>Shows the bug</th></tr>{rows}</table></div>
{film}
{shots}
{f'<h2>Dropped</h2><ul>{gone}</ul>' if gone else ''}
</body></html>
"""


def pack(workspace, rel, out, title):
    """Pack the evidence; returns evidence.json's content."""
    result = {"files": [], "dropped": [], "video_in_report": False}
    fd = open_dir(workspace, rel)
    if fd is None:
        return result
    try:
        names = sorted(os.listdir(fd))
        try:
            entries = manifest_entries(read_file(fd, "manifest.json", 1 << 20)) if "manifest.json" in names else []
        except Bad as e:
            result["dropped"].append({"file": "manifest.json", "why": plain(str(e), MAX_WHY)})
            entries = []
        except RecursionError:
            result["dropped"].append({"file": "manifest.json", "why": "nested too deep to read"})
            entries = []
        if "manifest.json" not in names and names:
            result["dropped"].append({"file": "manifest.json", "why": "missing: every file is dropped without it"})
        chapters = []
        if "chapters.json" in names:
            try:
                chapters = chapter_list(read_file(fd, "chapters.json", 256 << 10))
            except Bad as e:
                result["dropped"].append({"file": "chapters.json", "why": plain(str(e), MAX_WHY)})
            except RecursionError:
                result["dropped"].append({"file": "chapters.json", "why": "nested too deep to read"})
            except OSError as e:  # the chapters are optional: a file that can't be read costs only itself
                result["dropped"].append({"file": "chapters.json", "why": f"couldn't be read: {type(e).__name__}"})
        listed = {e["file"] for e in entries}
        result["dropped"] += [{"file": plain(n), "why": "not in the manifest"} for n in names
                              if n not in ("manifest.json", "chapters.json") and n not in listed]
        images, total, pngs, video, trace = {}, 0, 0, None, False
        out.mkdir(parents=True, exist_ok=True)
        for e in entries:
            f = e["file"]
            try:
                kind = f.rsplit(".", 1)[1]
                if kind not in KINDS:
                    raise Bad("not a PNG, WebM or zip")
                if f not in names:
                    raise Bad("listed in the manifest but not there")
                if kind == "png":
                    if pngs >= MAX_PNG_COUNT:
                        raise Bad(f"more than {MAX_PNG_COUNT} screenshots")
                    body = checked(kind, read_file(fd, f, MAX_PNG))
                elif kind == "webm":
                    if video:
                        raise Bad("only one video is kept")
                    body = checked(kind, read_file(fd, f, MAX_VIDEO))
                else:
                    if trace:
                        raise Bad("only one trace is kept")
                    body = checked(kind, read_file(fd, f, MAX_TRACE))
                if total + len(body) > MAX_TOTAL:
                    raise Bad(f"over the {MAX_TOTAL} bytes all the evidence may take")
            except Bad as err:
                result["dropped"].append({"file": f, "why": plain(str(err), MAX_WHY)})
                continue
            except Exception as err:  # noqa: BLE001 - a file that can't be read costs only itself, never the rest
                result["dropped"].append({"file": f, "why": f"couldn't be read: {type(err).__name__}"})
                continue
            total += len(body)
            if kind == "png":
                pngs += 1
                images[f] = body
            elif kind == "webm":
                video = (dict(e), body)
            else:
                (out / "evidence-trace.zip").write_bytes(body)
                trace = True
            result["files"].append(dict(e))
    finally:
        os.close(fd)
    # The chapters are the filmed video's: the first one the manifest lists. Another kept in its place has none.
    first_video = next((e["file"] for e in entries if e["file"].endswith(".webm")), None)
    if chapters and video and video[0]["file"] != first_video:
        result["dropped"].append({"file": "chapters.json", "why": "they belong to the manifest's first video, which "
                                  "wasn't kept"})
        chapters = []
    if chapters and video:
        # The most that fit, the record measured whole as main() writes it, its issue and run included (64 bytes
        # covers both) and its dropped list cut as it will be. A note that some didn't fit goes first in that list,
        # which keeps its first entries.
        for n in range(len(chapters), -1, -1):
            trial = dict(result, chapters=chapters[:n]) if n else dict(result)
            if n < len(chapters):
                trial["dropped"] = [{"file": "chapters.json", "why": f"{len(chapters) - n} of its chapters didn't fit "
                                     "the record: the report lists them all"}] + result["dropped"]
            trial["dropped"] = capped(trial["dropped"])
            if len(json.dumps(trial, separators=(",", ":"))) + 64 <= RECORD_ROOM:
                break
        else:
            # Not even the note fits: the record goes as it would have without chapters.json.
            trial = dict(result, dropped=capped(result["dropped"]))
        result["dropped"] = trial["dropped"]
        if n:
            result["chapters"] = chapters[:n]
    else:
        if chapters:
            result["dropped"].append({"file": "chapters.json", "why": "no video was kept, so its chapters weren't"})
        result["dropped"] = capped(result["dropped"])
    if video and len(video[1]) <= MAX_EMBED:
        result["video_in_report"] = True
    elif video:
        (out / "evidence-video.webm").write_bytes(video[1])
        video = (video[0], None)
    if result["files"]:
        (out / "evidence-report.html").write_text(report(title, result["files"], images, result["dropped"], video,
                                                         chapters if video else ()))
    return result


def capped(dropped):
    """The dropped list as the record keeps it: the first MAX_DROPPED, and a count of the rest."""
    if len(dropped) <= MAX_DROPPED:
        return dropped
    n = len(dropped) - MAX_DROPPED
    return dropped[:MAX_DROPPED] + [{"file": "...", "why": f"and {n} more files dropped"}]


def kept(result):
    """What the record's kept files say was kept: a report (any file), a video, a trace."""
    suffixes = {f["file"].rsplit(".", 1)[-1] for f in result["files"]}
    return {"report": bool(result["files"]), "video": "webm" in suffixes, "trace": "zip" in suffixes}


def uploads(result):
    """Which files the job uploads: the video only when it isn't inside the report."""
    has = kept(result)
    return {**has, "video": has["video"] and not result["video_in_report"]}


def main():
    workspace, rel, out_dir, title = sys.argv[1:5]
    out = pathlib.Path(out_dir)
    try:
        result = pack(workspace, rel, out, " ".join(title.split())[:120])
    except Exception as e:  # noqa: BLE001 - the packer never fails the job: no evidence is a result
        result = {"files": [], "dropped": [{"file": plain(rel), "why": plain(str(e)) or type(e).__name__}],
                  "video_in_report": False}
    out.mkdir(parents=True, exist_ok=True)
    for key, var in (("issue", "ISSUE_NUMBER"), ("run", "GITHUB_RUN_ID")):
        value = os.environ.get(var, "")
        if value.isascii() and value.isdigit():
            result[key] = int(value)
    text = json.dumps(result, separators=(",", ":"))
    (out / "evidence.json").write_text(text + "\n")
    print(f"evidence: {len(result['files'])} kept, {len(result['dropped'])} dropped")
    for d in result["dropped"]:
        print(f"  dropped {plain(d['file'])}: {plain(d['why'], MAX_WHY)}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as o:
            for k, up in uploads(result).items():
                o.write(f"{k}={'yes' if up else 'no'}\n")
            o.write(f"manifest={text}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
