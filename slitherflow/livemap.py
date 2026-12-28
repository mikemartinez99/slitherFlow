"""The live map's page: the `--html` page with a layer on top that shows a Snakemake run as it goes.

    geo = geometry(m, sources)                       # where the stations and lines are, as plain JSON
    html = live_page(m, project, sources, geo)

The page asks the server for a run-state snapshot (see runstate.RunState.snapshot) at `state` twice a second and
draws from it: a ring round each station filling with the share of its rule's jobs done, the line from it to the
next station lighting up likewise, a token running along that line for each job that finishes, and a status box.
"""
import json
import math
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .follow import TIMEOUT, LocalLog, open_log
from .interactive import match_rules, rule_sources
from .maps import draw, load_spec
from .style import THEME_ROLES, THEMES
from .runlog import LogReader
from .replay import ReplayRun
from .runstate import RunState, tune
from .schedulers import FAILURES, Slurm, _why, make_scheduler, read_benchmarks


def station_rules(m, sources):
    """{rule: [box of each station marker showing it]} for a drawn map. A station's rule is its `rule:`, else the
    rule from `sources` it is matched to by name, else its name as written: unlike the `--html` page, the live map
    needs no code for a station (its rule may come from a module), only a name to find in the log."""
    cv = m.canvas
    found, _ = match_rules(cv.hotspots, sources)
    markers = {tuple(b) for b, _, _ in cv.stations}  # the hotspots also hold the labels' boxes
    rules = {}
    for box, key, name, wanted in cv.hotspots:
        if tuple(box) not in markers:
            continue
        rule = found[key][1] or (str(wanted) if wanted is not None else str(name))
        if tuple(box) not in rules.setdefault(rule, []):
            rules[rule].append(tuple(box))
    return rules


def geometry(m, sources):
    """What the page needs to draw a run on the map, as plain JSON:
    {"lines": [{"pts": [[x, y], ...], "colour"}], "width": line width, "corner": the radius of its bends,
     "stations": {rule: {"boxes": [[x0, y0, x1, y1], ...], "name", "hops": [[line, from, to, next rule or None]],
                         "labels": [[x0, y0, x1, y1], ...] (a box for each line of its labels)}},
     "labels": [[x0, y0, x1, y1], ...] (the stations' labels, for a group's badge to keep clear of)}.
    A hop is the stretch of a line from one of the rule's stations (`from`, a length along the line) to the next
    station on it (`to`), or to the line's end; it lights up as the rule's jobs finish, and tokens run along it."""
    cv = m.canvas
    found, _ = match_rules(cv.hotspots, sources)
    names, own = {}, {}                              # rule -> its station's name; its labels' boxes
    markers = {tuple(b) for b, _, _ in cv.stations}
    for box, key, name, wanted in cv.hotspots:
        rule = found[key][1] or (str(wanted) if wanted is not None else str(name))
        names.setdefault(rule, str(name))
        if tuple(box) not in markers:
            own.setdefault(rule, []).append([round(v, 1) for v in box])
    boxes = station_rules(m, sources)
    lines = [{"pts": [[round(x, 1), round(y, 1)] for x, y in pts], "colour": colour}
             for (pts, _), colour in zip(cv.lines, cv.line_colours)]
    stations = {rule: {"boxes": [[round(v, 1) for v in b] for b in bs], "name": names[rule], "hops": [],
                       "labels": own.get(rule, [])} for rule, bs in boxes.items()}
    for i, ln in enumerate(lines):
        stops = []                                   # (length along the line, rule) of each station it passes
        for rule, bs in boxes.items():
            for b in bs:
                d, at = _nearest(ln["pts"], b)
                if d <= 3:
                    stops.append((at, rule))
        stops.sort()
        end = _length(ln["pts"])
        for k, (at, rule) in enumerate(stops):
            nxt = stops[k + 1] if k + 1 < len(stops) else None
            to = nxt[0] if nxt else end
            if to - at > 12:                         # a line ending at the station: no token to send nowhere
                stations[rule]["hops"].append([i, round(at, 1), round(to, 1), nxt[1] if nxt else None])
    labels = [[round(v, 1) for v in box] for box, _, _, _ in cv.hotspots if tuple(box) not in markers]
    return {"lines": lines, "stations": stations, "width": cv.s["line_width"], "corner": cv.s["corner"],
            "labels": labels}


def _length(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _nearest(pts, box):
    """(distance from the box to the polyline, length along the polyline of its closest point; where the line
    goes through the box, its point closest to the box's centre)."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    hw, hh = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
    best, at, run = (math.inf, math.inf), 0, 0
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if (min(a[0], b[0]) > box[2] + 3 or max(a[0], b[0]) < box[0] - 3 or
                min(a[1], b[1]) > box[3] + 3 or max(a[1], b[1]) < box[1] - 3):
            run += seg                               # nowhere near: skip the sampling
            continue
        k = max(1, int(seg))                         # every pixel or so
        for i in range(k + 1):
            x, y = a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k
            key = (math.hypot(max(abs(x - cx) - hw, 0), max(abs(y - cy) - hh, 0)), math.hypot(x - cx, y - cy))
            if key < best:
                best, at = key, run + seg * i / k
        run += seg
    return best[0], at


QUIET = 3                                     # seconds with nothing new before a held log message is read as it is
MAX_IDS, USAGE_TTL = 200, 60                  # sacct: one call of 200 jobs at most, kept a minute
JOBLOG_LINES, JOBLOG_BYTES = 80, 16384        # the end of a failed job's log, on asking
TUNING_PER_RULE, TUNING_MAX, TUNING_TTL = 30, 2000, 300     # the tuning report: a sample per rule, kept 5 minutes
TUNING_BENCH = 400                            # benchmark files in its one command: one shell word stays well under 128 KB


class LiveRun:
    """A followed run: the log source, the reader and state it feeds, and the scheduler's queue.

    step(now) reads new log bytes (called by each /state request); poll_queue() asks the scheduler for its
    counts (called only by the queue thread, started with start_queue_thread, never from a request, so a slow
    squeue cannot hold up /state). A lock guards the reader, state and scheduler; it is not held during poll."""

    def __init__(self, source, state, scheduler_kind, rules, queue_interval=20):
        self.source, self.state, self.kind, self.rules = source, state, scheduler_kind, set(rules)
        self.queue_interval = max(queue_interval, 15)
        self.reader = LogReader()
        self.lock = threading.Lock()
        self.wake, self.stop = threading.Event(), threading.Event()
        self.thread = None
        self._usage, self._fetching = {}, {}             # rule -> (time, usage, note); rule -> Event while fetching
        self._tuning, self._tuning_busy = None, None     # the latest tuning report; an Event while one is made
        # Queue waits are timed only for jobs submitted after the log was caught up on: a file here is read whole at
        # once; one over ssh comes in pieces, so it is caught up at the first read that comes back empty
        self.state.late = max(60, 2 * self.queue_interval)
        self._had_data = False
        self._now, self._data_at = -math.inf, None       # the latest step, and the latest that read something
        if not isinstance(source, LocalLog):
            self.state.watching = math.inf
        self._make_scheduler(None)

    def _make_scheduler(self, run_id):
        self.scheduler = make_scheduler(self.kind, run_id, self.source.run, self.rules)
        self.state.set_queue(None, getattr(self.scheduler, "note", None))
        self.wake.set()                                  # poll soon, not after a whole interval

    def step(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            if 0 <= self._now - now < 1:                 # a coarse clock (Windows: 16 ms) can stand still between two
                now = math.nextafter(self._now, math.inf)    # steps; what a later one reads must count as later
            self._now = now
            data = self.source.read()
            events = self.reader.feed(data) if data else []
            if data:
                self._data_at = now
            elif self._data_at is not None and now - self._data_at >= QUIET and not self.source.status:
                events = self.reader.release()           # no more is coming for now: not in the middle of a message
            had = self.state.slurm_run_id
            self.state.apply(events, now)
            if self.state.watching is None and isinstance(self.source, LocalLog):    # read whole: what comes next is new
                self.state.watching = now
            elif self.state.watching == math.inf and not data and self._had_data:
                self.state.watching = now
            self._had_data |= bool(data)
            if self.state.slurm_run_id != had:
                self._make_scheduler(self.state.slurm_run_id)

    def poll_queue(self):
        self.step()                                      # the latest submissions, even with no page open
        with self.lock:                                  # every rule the run has so far, not only the map's
            scheduler, known = self.scheduler, set(self.state.totals)
            groups, asked = self.state.group_rules(), self.state.known_jobs()
        counts, note, totals, jobs = scheduler.poll(known, groups)     # may be slow: no lock held
        with self.lock:
            if scheduler is self.scheduler:              # not replaced meanwhile
                self.state.set_queue(counts, note, totals, jobs, asked, now=time.time())

    def details(self, rule, usage=False, now=None, rows=200):
        """A station's Details, or None for a rule neither on the map nor in the run. With `usage`, sacct/sstat
        are asked about the rule's scheduler jobs (at most MAX_IDS, newest first), outside the lock, once at a
        time per rule, and kept USAGE_TTL seconds; without it nothing is run."""
        now = time.time() if now is None else now
        with self.lock:
            if rule not in self.rules and rule not in self.state.totals:
                return None
            scheduler = self.scheduler
            ids = self.state.usage_ids(rule, 10 ** 9)    # the jobs that have used something, most telling first
            bench, benched = self.state.bench_for(rule, MAX_IDS)    # without SLURM: the jobs' benchmark files
        slurm = isinstance(scheduler, Slurm)
        fetched, got, note = None, None, None
        if usage and slurm and ids:
            fetched, got, note = self._fetch_usage(rule, scheduler, ids[:MAX_IDS], now)
        elif not slurm and not bench:
            note = "resource use needs SLURM, or a benchmark: file in the rule"
        elif usage and not slurm:
            fetched, got, note = self._fetch_usage(rule, None, bench, now, fetch=self._read_benchmarks)
        elif rule in self._usage and now - self._usage[rule][0] < USAGE_TTL:
            fetched, got, note = self._usage[rule]
        with self.lock:
            d = self.state.details(rule, got, now, limit=rows)
        d.update(note=note, fetched=fetched, more=max((len(ids) if slurm else benched) - MAX_IDS, 0))
        return d

    def _read_benchmarks(self, jobs):
        """{job: usage} from [(job, benchmark file)], read in one go where the run is."""
        got = read_benchmarks(self.source.ends, [path for _, path in jobs])
        return {job: u for (job, _), u in zip(jobs, got) if u}

    def _fetch_usage(self, rule, scheduler, ids, now, fetch=None):
        while True:
            with self.lock:
                kept = self._usage.get(rule)
                if kept and now - kept[0] < USAGE_TTL:
                    return kept
                busy = self._fetching.get(rule)
                if busy is None:
                    busy = self._fetching[rule] = threading.Event()
                    break
            busy.wait(TIMEOUT + 5)                       # another request is asking: use its answer
            now = time.time()
        try:
            try:
                kept = (time.time(), (fetch or scheduler.details)(ids), None)
            except FAILURES as e:
                kept = (None, None, "could not read job details: " +
                        _why(e).replace("squeue", "the benchmark files" if fetch else "sacct"))
            with self.lock:
                if kept[0] is not None:
                    self._usage[rule] = kept
            return kept
        finally:
            with self.lock:
                self._fetching.pop(rule).set()

    def tuning(self):
        """The tuning report (see tune()): made on request, outside the lock, one at a time (a request meanwhile
        waits for it), and kept TUNING_TTL seconds. On SLURM, sacct is asked about the last attempt of each rule's
        latest finished jobs (TUNING_PER_RULE a rule, TUNING_MAX in all, in chunks); without it, the times come
        from the log and memory from the rules' benchmark files, if any."""
        while True:
            with self.lock:
                if self._tuning and time.time() - self._tuning["computed"] < TUNING_TTL:
                    return self._tuning
                busy = self._tuning_busy
                if busy is None:
                    busy = self._tuning_busy = threading.Event()
                    break
            busy.wait(TIMEOUT * (TUNING_MAX // 200 + 1) + 5)
        try:
            t = self._make_tuning()
            with self.lock:
                if t["kept"]:
                    self._tuning = t
            return t
        finally:
            with self.lock:
                self._tuning_busy = None
            busy.set()

    def _make_tuning(self):
        with self.lock:
            scheduler, done = self.scheduler, dict(self.state.done)
            waits = {rule: t["wait"] for rule, t in self.state.time_by_rule.items()}
            slurm = isinstance(scheduler, Slurm)
            sample = self.state.tuning_ids(TUNING_PER_RULE, TUNING_MAX) if slurm else \
                self.state.tuning_local(TUNING_PER_RULE)
            grouped = bool(self.state.group_of)
        out = {"rows": [], "computed": time.time(), "slurm": slurm, "per_rule": TUNING_PER_RULE, "kept": True,
               "note": "Group jobs are left out: their figures are the whole group's" if grouped else None}
        if slurm:
            try:
                got = scheduler.details([ext for ids in sample.values() for ext in ids])
            except FAILURES as e:
                return dict(out, kept=False, note="could not read job details: " + _why(e).replace("squeue", "sacct"))
            jobs = {rule: [got[ext] for ext in ids if ext in got] for rule, ids in sample.items()}
        else:
            files = [(job, path) for xs in sample.values() for job, _, path in xs if path]
            got, out["note"] = {}, "Without SLURM, times are from the log; memory needs SLURM, or benchmark: files"
            if len(files) > TUNING_BENCH:
                out["note"] += f" (read for the first {TUNING_BENCH} of {len(files)} jobs that have one)"
                files = files[:TUNING_BENCH]
            try:
                got = self._read_benchmarks(files) if files else {}
            except FAILURES as e:
                out.update(kept=False, note=out["note"] + "; could not read them: " +
                           _why(e).replace("squeue", "the benchmark files"))
            jobs = {rule: [dict(got.get(job) or {}, elapsed=(got.get(job) or {}).get("elapsed") or secs)
                           for job, secs, _ in xs] for rule, xs in sample.items()}
        out["rows"] = [tune(rule, done.get(rule, 0), js, waits.get(rule)) for rule, js in sorted(jobs.items())]
        return out

    def joblog(self, job):
        """{"path", "text", "note"}: the end of a job's log (JOBLOG_LINES lines, JOBLOG_BYTES at most), read where
        the run is, outside the lock; None for a job the run's log doesn't know. The path is only ever one the
        run's log named for that job."""
        with self.lock:
            known, path = self.state.log_for(job)
        if not known:
            return None
        if not path:
            return {"path": None, "text": "", "note": "the run's log names no log file for this job"}
        note = None
        try:
            text = self.source.tail(path, JOBLOG_LINES, JOBLOG_BYTES)
            if text is None:
                text, note = "", "the log file is not there (yet), or cannot be read"
        except FAILURES as e:
            text, note = "", "could not read the log: " + _why(e).replace("squeue", "tail")
        if note is None and len(text.encode("utf-8")) >= JOBLOG_BYTES:
            note = "only its last 16 KB"
        return {"path": path, "text": text.replace("\r\n", "\n"), "note": note}

    def snapshot(self, now=None, w=None):
        with self.lock:
            snap = self.state.snapshot(time.time() if now is None else now, w)
        snap["connection"] = self.source.status
        return snap

    def wildcards(self):
        """{"values": [[value, jobs]]}: the wildcard values seen so far with the most jobs, for the filter."""
        with self.lock:
            return {"values": self.state.wildcard_values()}

    def start_queue_thread(self):
        def loop():
            while not self.stop.is_set():
                self.wake.wait(self.queue_interval)
                self.wake.clear()
                if self.stop.is_set():
                    break
                try:
                    self.poll_queue()
                except Exception as e:                   # keep polling whatever one poll did
                    with self.lock:
                        self.state.set_queue(None, f"could not read the queue ({e})")
        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def stop_queue_thread(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=5)


def make_live_handler(page, run):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
            if host not in ("127.0.0.1", "localhost"):   # another site's name pointed at this computer (DNS rebinding)
                return self.send_error(403)
            url = urlparse(self.path)
            if url.path == "/":
                self._send("text/html; charset=utf-8", page)
            elif url.path == "/details":
                q = parse_qs(url.query)
                run.step(time.time())
                n = q.get("rows", ["200"])[0]
                d = run.details(q.get("rule", [""])[0], usage=q.get("usage", ["0"])[0] == "1",
                                rows=min(int(n), 100_000) if n.isascii() and n.isdigit() else 200)
                if d is None:
                    self.send_error(404)
                else:
                    self._send("application/json", json.dumps(d))
            elif url.path == "/tuning":
                run.step(time.time())
                got = run.tuning()
                if got is None:                         # a replay: there is no scheduler to ask
                    self.send_error(404)
                else:
                    self._send("application/json", json.dumps(got))
            elif url.path == "/joblog":
                run.step(time.time())
                got = run.joblog(parse_qs(url.query).get("id", [""])[0])
                if got is None:
                    self.send_error(404)
                else:
                    self._send("application/json", json.dumps(got))
            elif url.path == "/state":
                q, opts = parse_qs(url.query), {}
                if getattr(run, "replay", False) and "at" in q:     # a replay's time: a number, or a bad request
                    try:
                        opts["at"] = float(q["at"][0])
                    except ValueError:
                        return self.send_error(400)
                    if not math.isfinite(opts["at"]):
                        return self.send_error(400)
                if q.get("w"):                          # follow one wildcard value
                    opts["w"] = q["w"][0]
                run.step(time.time())
                self._send("application/json", json.dumps(run.snapshot(time.time(), **opts)))
            elif url.path == "/snapshot.html" and getattr(run, "replay", False):
                self.send_error(404)                    # a replay has its own log to send instead
            elif url.path == "/snapshot.html":
                run.step(time.time())
                now = time.time()
                name = time.strftime("slitherflow-snapshot-%Y-%m-%d-%H%M.html", time.localtime(now))
                w = parse_qs(url.query).get("w", [""])[0] or None      # a filter on: the page as it showed it
                self._send("text/html; charset=utf-8", frozen_page(page, run.snapshot(now, w=w), now),
                           {"Content-Disposition": f'attachment; filename="{name}"'})
            elif url.path == "/wildcards":
                run.step(time.time())
                self._send("application/json", json.dumps(run.wildcards()))
            else:
                self.send_error(404)

        def _send(self, content_type, text, headers=None):
            body = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def frozen_page(page, snap, taken):
    """The live page with snapshot `snap`, taken at `taken` (seconds since the epoch), built in: it draws that once
    and asks no server for anything, so it can be kept as a file."""
    data = json.dumps({"snap": snap, "taken": taken}).replace("<", "\\u003c")    # as for __GEO__
    top, sep, rest = page.partition("</head>")
    return f"{top}<script>window.sfFrozen = {data};</script>\n{sep}{rest}"


def start_live_server(page, run, port):
    """A server for the live page on 127.0.0.1, on `port` if it is free and on any free port otherwise."""
    handler = make_live_handler(page, run)
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), handler)


def serve_live(spec, project, log, scheduler, queue_interval, palette, theme, orientation,
               port, open_browser, replay=False):
    """Draw the map, follow the run and serve the live page until Ctrl-C (or a SIGTERM, which tidies up the
    same way: the ssh connection, the remote tail and the private folder go too)."""
    on_main = threading.current_thread() is threading.main_thread()
    if on_main:                                      # a signal handler can only be set from the main thread
        def stop(signum, frame):
            raise KeyboardInterrupt
        before = signal.signal(signal.SIGTERM, stop)
    try:
        _serve_live(spec, project, log, scheduler, queue_interval, palette, theme, orientation,
                    port, open_browser, replay)
    except KeyboardInterrupt:                        # while starting up; once serving, _serve_live says it
        print("\nstopped", flush=True)
    finally:
        if on_main:
            signal.signal(signal.SIGTERM, before)


def _serve_live(spec, project, log, scheduler, queue_interval, palette, theme, orientation,
                port, open_browser, replay=False):
    from pathlib import Path
    if not Path(spec).is_file():
        sys.exit(f"spec not found: {spec}")
    project = Path(project) if project else Path(spec).resolve().parent
    if not project.is_dir():
        sys.exit(f"project directory not found: {project}")
    spec = load_spec(spec)
    spec.pop("footnote", None)          # written for the static map; the live page's own hint says what to do
    first = start_theme(spec, theme)
    m = draw(spec, palette=palette, theme="auto", orientation=orientation)     # in both themes: the page can switch
    sources = rule_sources(project)
    rules = station_rules(m, sources)
    geo = geometry(m, sources)
    page = live_page(m, project, sources, geo, first)
    source = open_log(log, project)
    try:
        if replay:                                   # read the log once, then stop following it
            print(f"reading {source}…", flush=True)
            run = ReplayRun(source, set(rules))
            source.close()
        else:
            run = LiveRun(source, RunState(set(rules)), scheduler, set(rules), queue_interval)
        server = start_live_server(page, run, port)
        run.start_queue_thread()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"{'replaying' if replay else 'following'} {source} at {url}  (Ctrl-C to stop)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped", flush=True)
        finally:
            server.server_close()
            run.stop_queue_thread()
    finally:
        source.close()


def start_theme(spec, theme):
    """The theme the live page opens in: `--theme`, else the spec's `theme:`, else the viewer's own setting."""
    return theme or spec.get("theme") or "auto"


def live_page(m, project, sources, geo, theme=None):
    """The `--html` page for map `m`, with a hover area for every station, the live styles in <head> and the live
    layer before </body>. A map drawn with `theme: auto` gets a button to switch between light and dark, and opens
    in `theme` ("light", "dark", or the viewer's own setting)."""
    html = m.html(project, sources, every_station=True)     # a station with no code still shows its jobs
    data = json.dumps(geo).replace("<", "\\u003c")    # no "</script>" or "<!--" for the HTML parser to see
    extra = LIVE_BOX + LIVE_JS.replace("__COUNTS__", COUNTS_JS.strip()).replace("__DETAILS__", DETAILS_JS.strip()).replace("__LABELS__", LABELS_JS.strip()).replace("__GEO__", data)
    for was, now in LIVE_WORDING:
        if html.count(was) != 1:
            raise RuntimeError(f"the --html page has changed: update LIVE_WORDING's {was[:40]!r}")
        html = html.replace(was, now)
    extra = extra.replace("__REPLAY__", REPLAY_JS.strip("\n")).replace("__FILTER__", FILTER_JS.strip("\n"))
    top, _, rest = html.partition("</head>")         # styled before the page's own script places a linked panel
    switch = ""
    if m.canvas.auto_dark:
        # the map's own stylesheet follows the system; these follow the page's choice, and outrank it
        rules = " ".join(f":root.{t} .fill-{r} {{ fill: {THEMES[t][r]} }} :root.{t} .stroke-{r} {{ stroke: {THEMES[t][r]} }}"
                         for t in ("light", "dark") for r in THEME_ROLES)
        first = theme if theme in ("light", "dark") else ""
        switch = (f"<style>{rules}</style>\n<script>try {{ document.documentElement.className = "
                  f'sessionStorage.getItem("sf-theme") || "{first}"; }} catch (e) {{}}</script>\n')
        for was, now in ((LIVE_HELP + "</dl>", LIVE_HELP + THEME_HELP + "</dl>"),
                         ('aria-controls="help">?</button>\n', 'aria-controls="help">?</button>\n' + THEME_BUTTON)):
            if rest.count(was) != 1:
                raise RuntimeError(f"the --html page has changed: update live_page's {was[-40:]!r}")
            rest = rest.replace(was, now)
    html = top + LIVE_CSS + switch + "</head>" + rest
    head, _, tail = html.rpartition("</body>")
    return head + extra + "</body>" + tail


THEME_HELP = """  <dt>Light or dark</dt><dd>The half-moon button switches the page between them, for this tab</dd>
"""
THEME_BUTTON = """  <button type="button" id="sf-theme" title="Light or dark" aria-label="Switch between light and dark">&#9680;</button>
"""

# What a station's counts mean, added to the `?` help
LIVE_HELP = """  <dt>A station's jobs</dt><dd>Point at it to see them. <b>Queued</b>: waiting in the cluster's queue.
                   <b>To come</b>: not yet submitted, mostly because earlier steps aren't finished; a job just
                   submitted counts here until the queue is next checked. Without a scheduler, nothing shows as
                   queued</dd>
  <dt>A faded station</dt><dd>Its rule has no jobs in this run: its outputs are up to date, or the map names a
                   rule the run doesn't have</dd>
  <dt>Details</dt><dd>In a station's open panel: what its jobs asked for, how long they take and when the
                   station should be done. On SLURM, opening it also asks the cluster (sacct) what the jobs used,
                   at most once a minute; amber marks a job near its memory or time limit. A group job's figures
                   are the whole group's</dd>
  <dt>Why did it fail?</dt><dd>In Details, a failed job has a Log button: it shows the last 80 lines of the
                   log the run named for that job (its SLURM log, or for a job run here its rule's log), read
                   with one <code>tail</code> on each click</dd>
  <dt>Benchmark files</dt><dd>Without SLURM, a rule with a <code>benchmark:</code> file shows its jobs' peak
                   memory and CPU time in Details, read from those files (the latest 200) when Details opens</dd>
  <dt>Where the time goes</dt><dd>On SLURM the box sums up why jobs are queued (squeue's reasons), and Details
                   says how long a rule's jobs waited before starting. <b>Time</b> colours each station by the
                   share of a typical job's time spent queued, in five steps of blue from near the map's
                   background (mostly running) to far from it (mostly waiting); plain: not timed yet. Waits are timed only for jobs submitted while slitherflow
                   watches, to within one queue check</dd>
  <dt>Tuning</dt><dd>The Tuning button lists, for each rule with finished jobs, what they asked for and used,
                   and suggests a memory request (3&times; the peak) and time limit (2&times; the longest). It
                   asks the cluster (sacct) about up to 30 of each rule's latest finished jobs, at most every 5
                   minutes; Copy as YAML gives a profile's <code>set-resources:</code></dd>
  <dt>Replay</dt><dd>With <code>--replay</code>, the bar under the map plays the log back: play or pause, drag
                   to any time, pick a speed. Nothing shows as queued and there is no Details: the queue's past
                   isn't kept</dd>
  <dt>Filter</dt><dd>The Filter button in the box follows one sample (or any wildcard value) through the map:
                   each station counts only the jobs with it, as seen so far, since the run doesn't say how many
                   there will be; a station with none is faded</dd>
  <dt>Job groups</dt><dd>Stations with the same lettered badge run together in group jobs; pointing at one lights
                   up the others. The box counts each group's cluster jobs</dd>
  <dt>Notify</dt><dd>The tab's title shows how far the run is, with &#10007; once a job has failed and &#10003; when
                   the run has finished cleanly. With <b>Notify</b> on, the browser also tells you when a job fails
                   and when the run ends; it asks your permission first</dd>
  <dt>Follow</dt><dd>With <b>Follow</b> on, the view moves to keep the stations with jobs running in sight, at the
                   zoom you chose. Dragging, scrolling or a key that moves the map turns it off</dd>
  <dt>Save</dt><dd>Downloads the page as it is now, to open later or send to someone, with no slitherflow
                   needed. It shows the run as it was; it doesn't follow it</dd>
"""

# The --html page's words that the live page changes: a station's panel shows its jobs, and its code only on asking
LIVE_WORDING = [
    ("<dt>See a step's code</dt><dd>Point at or tap its station. Click to keep it open; <kbd>Esc</kbd> or &times; "
     "closes it</dd>",
     "<dt>See a step's jobs</dt><dd>Point at or tap its station. Click to keep it open, then Show code for its "
     "rule; <kbd>Esc</kbd> or &times; closes it</dd>"),
    ("  <dt>Share a step</dt><dd>Copy link, in a step's open code</dd>\n</dl>",   # a link to a page on this
     LIVE_HELP + "</dl>"),                                                         # computer: no one to share with
    ('<p id="hint">Point at a station to see its code; click it to keep the code open.',
     '<p id="hint">Point at a station to see its jobs; click it to keep them open and show its code.'),
    # the live script places the first view (see sfStart) and lets the view go past the map's right-hand end, to
    # bring what the run's box covers out from under it
    ("  reset();\n  if (!openLinked()) start();",
     "  reset();\n  window.sfView = {view, whole, slack: () => 0, linked: openLinked()};\n"
     "  if (!window.sfView.linked) start();"),
    ("    vb.x = Math.min(Math.max(vb.x, fit.x), fit.x + fit.w - vb.w);",
     "    vb.x = Math.min(Math.max(vb.x, fit.x), fit.x + fit.w - vb.w + (window.sfView ? window.sfView.slack(vb, fit) : 0));"),
]


LIVE_CSS = """
<style>
  #sf-live .fill { fill: none; }
  #sf-live .fill.done { fill: #16a34a; opacity: 0.8; }
  #sf-live .fill.running { fill: #f59e0b; opacity: 0.3; }
  #sf-live .fill.failed { fill: #dc2626; opacity: 0.85; }
  #sf-live .veil { fill: none; }
  #sf-live .veil.none { fill: var(--sf-halo, var(--bg)); fill-opacity: 0.75; }
  #sf-live-lines .track { fill: none; stroke-width: 4; stroke: var(--edge); opacity: 0; }
  #sf-live-lines .track.running, #sf-live-lines .track.failed, #sf-live-lines .track.partial { opacity: 1; }
  #sf-live-lines .track.queued { opacity: 1; stroke: #9ca3af; stroke-dasharray: 3 3; }
  #sf-live-lines .ring { fill: none; stroke-width: 4; stroke-linecap: round; transition: stroke-dasharray 0.4s; }
  /* --sf-u is map units per screen pixel: on a big map zoomed right out, the rings and the glow keep a least
     size on screen */
  #sf-live-lines .track, #sf-live-lines .ring { stroke-width: max(4px, calc(var(--sf-u, 1) * 3px)); }
  #sf-live-lines .ring.running { stroke: #f59e0b; animation: sf-pulse 1.2s ease-in-out infinite; }
  /* a running station breathes: a glow round it swells and fades; a failed one has a still, red glow */
  #sf-live-lines .glow { fill: none; stroke: none; }
  #sf-live-lines .glow.running { stroke: #f59e0b; stroke-opacity: 0.3;
                                 stroke-width: max(14px, calc(var(--sf-u, 1) * 16px));
                                 animation: sf-breathe 2.4s ease-in-out infinite; }
  #sf-live-lines .glow.failed { stroke: #dc2626; stroke-opacity: 0.3;
                                stroke-width: max(10px, calc(var(--sf-u, 1) * 14px)); }
  @keyframes sf-breathe {
    0%, 100% { stroke-width: max(6px, calc(var(--sf-u, 1) * 8px)); stroke-opacity: 0.55; }
    50% { stroke-width: max(22px, calc(var(--sf-u, 1) * 26px)); stroke-opacity: 0.2; }
  }
  @media (prefers-reduced-motion: reduce) {
    #sf-live-lines .glow.running, #sf-live-lines .ring.running { animation: none; }
  }
  /* labels too small to read: those of the stations with something going on are enlarged, the rest step back */
  #map svg > text { transition: opacity 0.3s; }
  #map svg > text.sf-dim { opacity: 0.35; }
  #sf-live-lines .ring.done { stroke: #16a34a; }
  #sf-live-lines .ring.partial { stroke: #f59e0b; }
  #sf-live-lines .ring.failed { stroke: #dc2626; }
  #sf-live-lines .shade { fill: none; stroke: var(--bg); stroke-opacity: 0.72; stroke-linecap: butt;
                    transition: stroke-dasharray 0.5s; }
  #map svg > text { paint-order: stroke; stroke: var(--sf-halo, var(--bg)); stroke-width: 5px;
                    stroke-linejoin: round; }      /* a halo: a line behind a label is masked round its letters */
  #sf-live-lines .token { stroke: var(--bg); stroke-width: 2.5; }
  @keyframes sf-pulse { 50% { stroke-opacity: 0.25; } }
  /* the run's box in the page's top right-hand corner, clear of the title, and the zoom buttons just below it */
  #sf-side { position: fixed; top: 12px; right: 12px; z-index: 5; display: flex; flex-direction: column;
             align-items: flex-end; gap: 8px; }
  #zoom { position: static; }
  :root.light #map, :root.dark #map { background: var(--bg) !important; }   /* the page's choice, not the system's */
  #sf-run { font: 13px system-ui, sans-serif;
            background: var(--panel); color: var(--ink); border: 1px solid var(--edge); border-radius: 8px;
            padding: 8px 12px; min-width: 260px; max-width: 420px; }
  #sf-run .bar { height: 6px; border-radius: 3px; background: var(--edge); margin-top: 6px; overflow: hidden; }
  #sf-run .bar i { display: block; height: 100%; width: 0; background: #16a34a; transition: width 0.4s; }
  #sf-run.failed .bar i { background: #dc2626; }
  #sf-run .muted { color: var(--muted); }
  #sf-run ul { list-style: none; margin: 6px 0 0; padding: 0; font-size: 12px; }
  #sf-run li { display: flex; justify-content: space-between; gap: 16px; }
  #sf-run li.failed { color: #dc2626; }
  #sf-run .tools { display: flex; flex-wrap: wrap; gap: 6px; }
  #sf-run .tools:not(:empty) { margin-top: 8px; }
  #sf-run .tools button { font: 12px system-ui, sans-serif; padding: 2px 8px; border-radius: 6px; cursor: pointer;
                          border: 1px solid var(--edge); background: var(--bg); color: var(--ink); }
  #sf-run .tools button.on { border-color: #f59e0b; }
  #sf-run .notes p { margin: 6px 0 0; font-size: 12px; color: var(--muted); }
  #sf-run .legend:not(:empty) { margin-top: 8px; font-size: 12px; }
  #sf-tuning { position: fixed; top: 48px; left: 50%; transform: translateX(-50%); z-index: 20; box-sizing: border-box;
               width: max-content; max-width: 94vw; max-height: calc(100vh - 96px); overflow: auto; padding: 10px 14px;
               font: 12.5px system-ui, sans-serif; background: var(--panel); color: var(--ink);
               border: 1px solid var(--edge); border-radius: 8px; box-shadow: 0 8px 30px rgba(0, 0, 0, 0.25); }
  #sf-tuning[hidden] { display: none; }
  #sf-tuning .head { display: flex; justify-content: space-between; align-items: center; gap: 24px; margin-bottom: 6px; }
  #sf-tuning .head b { font-size: 14px; }
  #sf-tuning button { font: 12px system-ui, sans-serif; padding: 2px 8px; margin-left: 6px; border-radius: 6px;
                      cursor: pointer; border: 1px solid var(--edge); background: var(--bg); color: var(--ink); }
  #sf-tuning table { border-collapse: collapse; }
  #sf-tuning th, #sf-tuning td { text-align: left; padding: 3px 12px 3px 0; white-space: nowrap; vertical-align: top; }
  #sf-tuning th { color: var(--muted); font-weight: 500; border-bottom: 1px solid var(--edge); }
  #sf-tuning td { font-variant-numeric: tabular-nums; }
  #sf-tuning small, #sf-tuning .muted { color: var(--muted); }
  #sf-tuning p { max-width: 760px; margin: 8px 0 0; }
  #sf-tuning small.over { color: #b45309; font-weight: 600; }
  #sf-tuning small.tight { color: #dc2626; font-weight: 600; }
  :root.dark #sf-tuning small.over { color: #f59e0b; }
  @media (prefers-color-scheme: dark) { :root:not(.light) #sf-tuning small.over { color: #f59e0b; } }
  #sf-tuning pre { margin: 4px 0 0; padding: 6px 8px; border: 1px solid var(--edge); border-radius: 6px; font-size: 12px; }
  #sf-run .legend .scale { display: flex; align-items: center; gap: 6px; margin: 3px 0; }
  #sf-run .legend .scale i { flex: 1; height: 10px; border-radius: 2px; }
  #sf-run .notes p.warn { color: #b45309; }
  #sf-run .notes p.end { color: #16a34a; font-weight: 600; }
  #sf-run.failed .notes p.end { color: #dc2626; }
  .sf-counts { padding: 6px 12px; font: 13px system-ui, sans-serif; border-bottom: 1px solid var(--edge); }
  .sf-counts .failed { color: #dc2626; }
  #panel:not(:has(#panel-body pre)) #panel-copy, #panel:not(:has(#panel-body pre)) #panel-code { display: none; }  /* no code here */
  /* the code waits for Show code: until then a panel shows the counts and where the rule is */
  #panel:not(.code) #panel-body > :not(.sf-counts), #panel:not(.code) #panel-copy { display: none; }
  #panel-link { display: none; }        /* a link to this computer's page: of no use to anyone else */
  #panel:not(.code) .sf-counts { border-bottom: 0; }
  /* ...but with `repo:` in the spec, the link to the rule's code in the repository stays */
  #panel:not(.code) #panel-body > .sf-counts + .sf-head:has(a) { display: flex; padding-bottom: 8px; }
  #panel:not(.code) .sf-counts:has(+ .sf-head a) { padding-bottom: 0; }
  #sf-details { display: none; padding: 6px 12px 10px; font: 12px system-ui, sans-serif; border-top: 1px solid var(--edge); }
  #panel.details #sf-details { display: block; }
  #sf-details table { border-collapse: collapse; margin: 4px 0; }
  #sf-details th, #sf-details td { text-align: left; vertical-align: top; padding: 2px 10px 2px 0; }
  #sf-details .sum th { color: var(--muted); font-weight: 500; white-space: nowrap; }
  #sf-details .jobs th { color: var(--muted); font-weight: 500; border-bottom: 1px solid var(--edge); }
  #sf-details .jobs td { font-variant-numeric: tabular-nums; white-space: nowrap; }
  #sf-details .jobs tr.failed td:nth-child(2) { color: #dc2626; }
  #sf-details .amber { color: #b45309; font-weight: 600; }
  #sf-details small, #sf-details .muted { color: var(--muted); }
  #sf-details button.all { margin-top: 4px; }
  #sf-details button.log { font-size: 11px; padding: 0 5px; margin-left: 4px; }
  #sf-details .joblog { margin-top: 6px; }
  #sf-details .joblog pre { max-height: 240px; max-width: 640px; overflow: auto; margin: 4px 0 0; padding: 6px 8px;
                            font-size: 11.5px; border: 1px solid var(--edge); border-radius: 6px; }
  .sf-counts .grp { margin-top: 4px; color: var(--muted); max-width: 360px; }
  .sf-counts .grp b { color: var(--ink); font-weight: 600; }
  .sf-tag { display: inline-block; min-width: 9px; padding: 0 4px; border-radius: 4px; color: #fff;
            font: 700 11px/16px system-ui, sans-serif; text-align: center; }
  #sf-live .badge rect { stroke: var(--bg); stroke-width: 2; }
  #sf-live .badge text { font: 700 11px system-ui, sans-serif; fill: #fff; text-anchor: middle;
                         dominant-baseline: central; }
  .sf-hot.sf-mate .sf-glow { fill: var(--hover); }
  #sf-run .groups { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--edge); font-size: 12px; }
  #sf-run .groups:empty { display: none; }
  #sf-run .groups div { display: flex; justify-content: space-between; gap: 16px; }
  #sf-run .groups .failed { color: #dc2626; }
  .sf-counts .name { font: 12.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: var(--muted);
                     margin-bottom: 2px; }
</style>
"""

LIVE_BOX = """
<div id="sf-side"><div id="sf-run"><b>Waiting for the run…</b> <span class="muted"></span><div class="bar"><i></i></div>
<ul></ul><div class="groups"></div><div class="notes"></div><div class="tools"></div></div></div>
"""

# A rule's counts for the top of its panel, as HTML: `c` is its entry in a snapshot's "rules" (or undefined),
# `started` once the run's Job stats are known. Kept apart from LIVE_JS so the tests can run it.
COUNTS_JS = """
const sfCounts = (c, started) => {
  if (!started) return "Waiting for the run…";
  if (!c || !c.total) return "No jobs in this run";
  const rest = Math.max(0, c.total - c.done - c.running - c.queued - c.failed);
  const bits = [`${c.done} of ${c.more ? "at least " : ""}${c.total} done`];     // more: a checkpoint is adding jobs
  if (c.running) bits.push(`${c.running} running`);
  if (c.queued) bits.push(`${c.queued} queued`);
  if (rest) bits.push(`${rest} to come`);
  if (c.failed) bits.push(`<span class="failed">${c.failed} failed</span>`);
  if (c.retried) bits.push(`${c.retried} retried`);
  return bits.join(" · ");
};
"""

# A station's Details (the /details answer) as HTML, and "about" times. Kept apart from LIVE_JS for the tests;
# uses LIVE_JS's esc().
DETAILS_JS = """
const sfAbout = secs => {
  if (secs < 3600) return `${Math.max(5, Math.round(secs / 300) * 5)} min`;
  const q = Math.round(secs / 900), h = Math.floor(q / 4), m = (q % 4) * 15;
  return m ? `${h} h ${m} min` : `${h} h`;
};
const sfMem = b => b == null ? "—" : b >= 1024 ** 3 ? `${+(b / 1024 ** 3).toFixed(b < 10 * 1024 ** 3 ? 1 : 0)} GB`
  : `${Math.round(b / 1024 ** 2)} MB`;
const sfDur = s => { if (s == null) return "—"; s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, ss = String(s % 60).padStart(2, "0");
  return `${h}:${String(m).padStart(2, "0")}:${ss}`; };
const sfMins = s => s == null ? "—" : s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : sfDur(s);
const sfNear = (a, b) => a != null && b ? a > 0.9 * b : false;
const sfRisk = j => Math.max(j.limit && j.elapsed != null ? j.elapsed / j.limit : 0,
                             j.mem_req && j.max_rss != null ? j.max_rss / j.mem_req : 0);
const sfAtRisk = j => sfNear(j.elapsed, j.limit) || sfNear(j.max_rss, j.mem_req);
// failed first, then running jobs nearest a limit, then the rest as they came
const sfOrder = jobs => jobs.map((j, i) => [j, i]).sort(([a, i], [b, k]) => {
  const rank = j => j.state === "failed" ? 0 : j.state === "running" ? 1 : 2;
  return rank(a) - rank(b) || (rank(a) === 1 ? sfRisk(b) - sfRisk(a) : 0) || i - k;
}).map(([j]) => j);
// `log`: a failed job's log, open under the table: {id} while it is read, then {id, path, text, note}
const sfDetails = (d, all, log) => {
  const out = [], line = (k, v) => out.push(`<tr><th>${k}</th><td>${v}</td></tr>`);
  const a = d.asked || {}, grp = d.shared ? ", for the group" : "";
  if (a.cpus || a.mem || a.limit)
    line("Asked for", [a.cpus ? `${a.cpus} cores` : null, a.mem ? sfMem(a.mem) : null,
                       a.limit ? sfDur(a.limit) : null].filter(Boolean).join(" · ") + grp);
  const jobs = sfOrder(d.jobs);
  const run = jobs.filter(j => j.state === "running"), wait = jobs.filter(j => j.state === "queued");
  // the server sums up all the rule's jobs; the rows it sends are only the first of them
  const times = run.map(j => j.elapsed).filter(t => t != null).sort((a, b) => a - b);
  const sum = d.running || {n: run.length, min: times[0], max: times[times.length - 1],
                            median: times[Math.floor((times.length - 1) / 2)], near: run.filter(sfAtRisk).length};
  if (sum.n) {
    let head = `${sum.n}`;
    if (sum.n > 1 && sum.min != null) head += ` · ${sfDur(sum.min)} to ${sfDur(sum.max)} in (median ${sfDur(sum.median)})`;
    if (sum.near) head += ` · <span class="amber">${sum.near} near a limit</span>`;
    line("Running", head + "<br>" + run.slice(0, 3).map(j => `<span class="${sfAtRisk(j) ? "amber" : ""}">${
      esc(j.id)} ${sfDur(j.elapsed)}${j.limit ? ` of ${sfDur(j.limit)}` : ""}${
      j.max_rss != null ? `, ${sfMem(j.max_rss)} so far` : ""}</span>`).join("<br>"));
  }
  let why = d.waiting;
  if (!why) { why = {}; for (const j of wait) why[j.reason || "waiting"] = (why[j.reason || "waiting"] || 0) + 1; }
  if (Object.keys(why).length) {
    line("Waiting", Object.entries(why).map(([r, n]) => `${n} · ${esc(r)}`).join(", "));
  }
  const wt = d.waited;                             // in the queue, before starting: for jobs timed while watching
  if (wt) line("Waited", `typical ${sfWait(wt.typical)} · longest ${sfDur(wt.longest)} <small>(${wt.n} job${
    wt.n === 1 ? "" : "s"} timed)</small>`);
  if (d.typical != null || d.peak != null)
    line("Finished", [d.typical != null ? `typical ${sfMins(d.typical)}` : null,
                      d.longest != null ? `longest ${sfDur(d.longest)}` : null,
                      d.peak != null ? `peak ${sfMem(d.peak)}${a.mem ? ` of ${sfMem(a.mem)}` : ""}` : null]
      .filter(Boolean).join(" · ") + (d.peak != null || a.mem ? grp : ""));
  if (d.eta != null) line("This station", d.eta ? `done in about ${sfAbout(d.eta)}` : "about done");
  let html = out.length ? `<table class="sum">${out.join("")}</table>` : "";
  const rows = all ? jobs : jobs.slice(0, 20);
  if (rows.length) {
    html += '<table class="jobs"><tr><th>Job</th><th>State</th><th>Time</th><th>Peak</th><th>CPU</th></tr>' +
      rows.map(j => {
        const name = j.group ? `${esc(j.id)}<br><small>group ${esc(j.group)} (${j.rules.length} rules)</small>`
          : esc(j.id) + (j.attempt > 1 ? ` <small>try ${j.attempt}</small>` : "");
        const st = j.slurm_state && j.slurm_state !== "COMPLETED" ? j.slurm_state.toLowerCase().replace(/_/g, " ")
          : j.state;
        const tc = sfNear(j.elapsed, j.limit) ? ' class="amber"' : "", mc = sfNear(j.max_rss, j.mem_req) ? ' class="amber"' : "";
        const btn = j.state === "failed" ? ` <button type="button" class="log" data-id="${esc(j.id)}">${
          log && log.id === j.id ? "Hide log" : "Log"}</button>` : "";
        return `<tr class="${esc(j.state)}"><td>${name}</td><td>${esc(st)}${btn}${j.reason ? `<br><small>${esc(j.reason)}</small>` : ""}</td>` +
          `<td${tc}>${sfDur(j.elapsed)}${j.limit ? ` / ${sfDur(j.limit)}` : ""}</td><td${mc}>${sfMem(j.max_rss)}${
          j.mem_req ? ` / ${sfMem(j.mem_req)}` : ""}</td><td>${sfDur(j.cpu_time)}</td></tr>`;
      }).join("") + "</table>";
    const total = d.rows_total || jobs.length;
    if (rows.length < total) html += `<button type="button" class="all">Show more (${rows.length} of ${total})</button>`;
  } else html += '<p class="muted">No jobs yet</p>';
  if (log) html += `<div class="joblog"><small>Log of job ${esc(log.id)}${log.path ? `: ${esc(log.path)}` : ""}${
    log.text ? " (its end)" : ""}</small>${!("text" in log) ? '<p class="muted">Reading…</p>' : log.text ?
    `<pre>${esc(log.text)}</pre>` : ""}${log.note ? `<p class="muted">${esc(log.note)}</p>` : ""}</div>`;
  if (d.more) html += `<p class="muted">Usage for the 200 jobs most worth checking; ${d.more} more without it</p>`;
  return html;
};
"""

# Labels too small to read on a big map zoomed right out. Kept apart from LIVE_JS so the tests can run it.
LABELS_JS = """
// how much to enlarge a label of `size` map units at `k` screen px per unit: under 10 px it goes to 12 px (at most 4x)
const sfGrow = (size, k) => size * k >= 10 ? 1 : Math.min(4, 12 / (size * k));
// The first view of a map much wider than the window (W by H px): as tall as the window, so its labels can be read,
// across the stations at `xs` (those with jobs running), or from the start. Fit still shows the whole map. null:
// the whole map is nearly as big, so start with that
const sfStart = (whole, W, H, xs) => {
  const all = Math.min(W / whole.w, H / whole.h), scale = Math.min(1.5, H / whole.h);
  if (scale < all * 1.2) return null;
  const w = W / scale, mid = xs.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : whole.x + w / 2;
  return {scale, x: Math.max(whole.x, Math.min(mid - w / 2, whole.x + whole.w - w)), y: whole.y + (whole.h - H / scale) / 2};
};
// which labels to enlarge by `f`, each about its point `at` (the side facing its station): the most urgent first
// (`rank`: 0 is no need), and none that would run into one already enlarged. Gives {id: its enlarged box}
const sfPick = (labels, f) => {
  const out = {}, placed = [];
  if (f <= 1) return out;
  for (const l of labels.filter(l => l.rank > 0).sort((a, b) => b.rank - a.rank)) {
    const [ax, ay] = l.at, b = l.box.map((v, i) => i % 2 ? ay + (v - ay) * f : ax + (v - ax) * f);
    if (placed.some(p => b[0] < p[2] && p[0] < b[2] && b[1] < p[3] && p[1] < b[3])) continue;
    placed.push(b);
    out[l.id] = b;
  }
  return out;
};
// the tab's title: how far the run is, with a cross once a job has failed (or the run failed or was stopped) and a
// tick once it has finished cleanly
const sfTitle = (snap, base) => {
  if (!snap || !snap.total) return base;
  const bad = snap.failed || snap.ended === "failed" || snap.ended === "stopped";
  return `${bad ? "✗ " : snap.ended === "finished" ? "✓ " : ""}${Math.round(100 * snap.done / snap.total)}% · ${base}`;
};
// what has happened between two snapshots that is worth a notification, as [{title, body}]: more jobs failed (at
// the stations in `names`, rule -> station name, in map order) and the run ended. Nothing for the first snapshot:
// what it shows was there before the page opened
const sfNews = (prev, snap, names) => {
  if (!prev || snap.replay) return [];            // a replay is history
  const out = [], rose = snap.failed - prev.failed, jobs = `${snap.done} of ${snap.total} jobs done`;
  if (rose > 0) {
    // (a filter's counts are one sample's and the failures the whole run's: no station can be named then)
    const at = snap.filter ? [] : Object.keys(names).filter(r => snap.rules[r] && snap.rules[r].failed > ((prev.rules[r] || {}).failed || 0))
      .map(r => names[r]);
    out.push({title: `${rose} job${rose === 1 ? "" : "s"} failed${at.length ? " at " + at.join(", ") : ""}`,
              body: `${snap.failed} failed so far · ${jobs}`});
  }
  if (snap.ended && !prev.ended)
    out.push({title: {finished: "The run finished", failed: "The run failed", stopped: "The run was stopped"}[snap.ended]
                     || "The run ended", body: jobs + (snap.failed ? ` · ${snap.failed} failed` : "")});
  return out;
};
// Follow: where the view {x, y, w, h} (map units) should go to keep the stations in `boxes` in sight, as its new
// top-left corner {x, y}: centred on them, once their centre has left the middle 60% of the view across or down.
// null: stay
const sfFollow = (view, boxes) => {
  if (!boxes.length) return null;
  const cx = (Math.min(...boxes.map(b => b[0])) + Math.max(...boxes.map(b => b[2]))) / 2;
  const cy = (Math.min(...boxes.map(b => b[1])) + Math.max(...boxes.map(b => b[3]))) / 2;
  const mid = (c, from, size) => c >= from + 0.2 * size && c <= from + 0.8 * size;
  return mid(cx, view.x, view.w) && mid(cy, view.y, view.h) ? null : {x: cx - view.w / 2, y: cy - view.h / 2};
};
// when a snapshot was taken (seconds since the epoch), as "9 Dec 2026, 14:05", in `timeZone` (the viewer's if none)
const sfTaken = (secs, timeZone) => {
  const p = {};
  for (const {type, value} of new Intl.DateTimeFormat("en-GB", {year: "numeric", month: "numeric", day: "numeric",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone}).formatToParts(new Date(secs * 1000)))
    p[type] = value;
  const month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[p.month - 1];
  return `${+p.day} ${month} ${p.year}, ${p.hour}:${p.minute}`;
};
"""

# Where the time goes, and the tuning report: helpers kept apart from LIVE_JS for the tests, carried in with
# DETAILS_JS (so the page and the tests that run DETAILS_JS have them) without another placeholder.
TOOLS_JS = """
// the box's line on the queue: "42 queued: 30 Priority, 12 Resources", the four commonest reasons
const sfWhy = (n, why) => !n || !why || !why.length ? "" : `${n} queued: ` + why.slice(0, 3 + (why.length === 4))
  .map(([r, k]) => `${k} ${r}`).concat(why.length > 4 ? [`${why.slice(3).reduce((a, [, k]) => a + k, 0)} other`] : [])
  .join(", ");
const sfWait = s => s < 60 ? "under 1 min" : sfMins(s);
// the share of a typical job's life spent waiting, from a rule's {wait, run}: null without both
const sfShare = t => t && t.wait != null && t.run != null && t.wait + t.run > 0 ? t.wait / (t.wait + t.run) : null;
// an ordered scale in five steps of one hue (blue, clear of the green, amber and red that mean done, running and
// failed): from mostly running, near the map's background, to mostly waiting, far from it. Each theme has its own
// steps, checked for even lightness steps and contrast against its background
const SF_HEAT = {light: ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"],
                 dark: ["#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4"]};
const sfHeat = (share, dark) => SF_HEAT[dark ? "dark" : "light"][Math.min(4, Math.floor(Math.max(0, share) * 5))];
// The tuning report (the /tuning answer) as a table, and as a Snakemake profile's set-resources block
const sfTuning = t => {
  const rows = t.rows || [], cell = v => `<td>${v}</td>`;
  let html = "";
  if (rows.length) html = '<table class="tune"><tr><th>Rule</th><th>Finished</th><th>Asked for</th><th>Peak memory</th>' +
    '<th>Run time</th><th>CPU use</th><th>Waited</th><th>Suggested</th></tr>' + rows.map(r => {
    const a = r.asked || {};
    const ask = [a.cpus ? `${a.cpus} core${a.cpus === 1 ? "" : "s"}` : null, a.mem ? sfMem(a.mem) : null, a.limit ? sfDur(a.limit) : null]
      .filter(Boolean).join(" · ") || "—";
    const x = a.mem && r.peak ? a.mem / r.peak : null;
    const flag = r.flag && x ? ` <small class="${r.flag}">asks ${x < 10 ? x.toFixed(1) : Math.round(x)}×${
      r.flag === "tight" ? ": tight" : ""}</small>` : "";
    const run = r.typical != null ? `typical ${sfWait(r.typical)}, longest ${sfDur(r.longest)}` : "—";
    const tip = [r.mem_mb ? sfMem(r.mem_mb * 1024 ** 2) : null, r.runtime ? sfDur(r.runtime * 60) : null]
      .filter(Boolean).join(" · ") || "—";
    return `<tr class="${r.flag || ""}">` + cell(esc(r.rule)) + cell(`${r.done} <small>(${r.sampled} sampled)</small>`) +
      cell(ask) + cell(sfMem(r.peak) + flag) + cell(run) + cell(r.cpu_eff != null ? `${Math.round(100 * r.cpu_eff)}%` : "—") +
      cell(r.wait != null ? sfWait(r.wait) : "—") + cell(tip) + "</tr>";
  }).join("") + "</table>";
  else html = '<p class="muted">No finished jobs yet</p>';
  html += `<p class="muted">From the ${t.per_rule || 30} latest finished jobs of each rule (their last try). Suggested: ` +
    "memory 3× the peak and time 2× the longest, rounded up. Asks over 5× the peak, or under 1.5×, are marked. " +
    "CPU use: CPU time ÷ (run time × cores).</p>";
  if (t.note) html += `<p class="muted">${esc(t.note)}</p>`;
  return html;
};
const sfYaml = rows => {
  const out = (rows || []).filter(r => r.mem_mb || r.runtime).map(r => `  ${r.rule}:\\n` +
    (r.mem_mb ? `    mem_mb: ${r.mem_mb}\\n` : "") + (r.runtime ? `    runtime: ${r.runtime}\\n` : ""));
  return out.length ? "set-resources:\\n" + out.join("") : "";
};
"""
DETAILS_JS += TOOLS_JS

LIVE_JS = """
<script>
(() => {
__COUNTS__
__DETAILS__
__LABELS__
  const G = __GEO__, NS = "http://www.w3.org/2000/svg";
  const svg = document.querySelector("#map svg"), layer = document.createElementNS(NS, "g");
  layer.id = "sf-live";
  const back = svg.querySelector("rect"), halo = () => {    // the labels' halo is the map's own background
    if (back) svg.style.setProperty("--sf-halo", getComputedStyle(back).fill);
  };
  halo();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", halo);
  const themeButton = document.getElementById("sf-theme");      // there when the map is drawn in both themes
  if (themeButton) themeButton.addEventListener("click", () => {
    const root = document.documentElement, dark = root.className ? root.className === "dark"
      : matchMedia("(prefers-color-scheme: dark)").matches;
    root.className = dark ? "light" : "dark";
    try { sessionStorage.setItem("sf-theme", root.className); } catch (e) {}
    halo();
  });
  // a label close enough to its station that its halo would cut into the ring moves away, with the rest of its
  // label (the name and tool lines), just far enough to clear it
  const CLEAR = 9;                                 // ring: 6 outside the station; halo: 2.5 round the letters
  const texts = [...svg.querySelectorAll(":scope > text")].map(t => ({t, b: t.getBBox()}));
  const near = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  // whose label each text is: `rule#n`, for the nth station of the rule (before any label moves)
  const dist = (b, x, y) => Math.hypot(Math.max(b[0] - x, 0, x - b[2]), Math.max(b[1] - y, 0, y - b[3]));
  for (const [rule, st] of Object.entries(G.stations)) for (const [x0, y0, x1, y1] of st.labels || []) {
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    let n = 0;
    st.boxes.forEach((b, i) => { if (dist(b, cx, cy) < dist(st.boxes[n], cx, cy)) n = i; });
    for (const o of texts) {
      const tx = o.b.x + o.b.width / 2, ty = o.b.y + o.b.height / 2;
      if (!o.of && tx > x0 - 2 && tx < x1 + 2 && ty > y0 - 2 && ty < y1 + 2) o.of = rule + "#" + n;
    }
  }
  for (const st of Object.values(G.stations)) for (const [x0, y0, x1, y1] of st.boxes) {
    const ring = {x: x0 - CLEAR, y: y0 - CLEAR, width: x1 - x0 + 2 * CLEAR, height: y1 - y0 + 2 * CLEAR};
    for (const hit of texts.filter(o => near(o.b, ring))) {
      const cy = hit.b.y + hit.b.height / 2, cx = hit.b.x + hit.b.width / 2;
      const vertical = cy < y0 || cy > y1;          // above or below (a portrait map's labels are to the side)
      const sign = vertical ? (cy < y0 ? -1 : 1) : (cx < x0 ? -1 : 1);
      const group = [hit];                         // the label's other lines: stacked next to it, same side
      for (let grew = true; grew; ) {
        grew = false;
        for (const o of texts) if (!group.includes(o) && group.some(g => near(o.b, {x: g.b.x - 4, y: g.b.y - 4,
            width: g.b.width + 8, height: g.b.height + 8})) && (vertical ? Math.sign(o.b.y + o.b.height / 2 - (y0 + y1) / 2)
            : Math.sign(o.b.x + o.b.width / 2 - (x0 + x1) / 2)) === sign) { group.push(o); grew = true; }
      }
      const b = hit.b, need = vertical ? (sign < 0 ? b.y + b.height - ring.y : ring.y + ring.height - b.y)
                                       : (sign < 0 ? b.x + b.width - ring.x : ring.x + ring.width - b.x);
      if (need <= 0) continue;
      for (const g of group) {
        const k = vertical ? "y" : "x";
        g.t.setAttribute(k, +g.t.getAttribute(k) + sign * need);
        g.b = g.t.getBBox();
      }
    }
  }
  svg.insertBefore(layer, document.getElementById("sf-hotspots"));
  // the shades and tokens go just above the map's lines (drawn first, as one run of paths), under its stations
  // and labels; the rings, on the layer above, go over the stations
  const under = document.createElementNS(NS, "g"), kids = [...svg.children];
  under.id = "sf-live-lines";
  let k = kids.findIndex(e => e.tagName === "path");
  while (k >= 0 && k + 1 < kids.length && kids[k + 1].tagName === "path") k++;
  svg.insertBefore(under, k >= 0 ? kids[k].nextSibling : layer);
  const el = (tag, attrs, parent = layer) => { const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]); parent.appendChild(e); return e; };
  // the part of a line between two lengths along it, as points
  const slice = (pts, a, b) => {
    const out = []; let run = 0;
    for (let i = 1; i < pts.length; i++) {
      const [ax, ay] = pts[i - 1], [bx, by] = pts[i], d = Math.hypot(bx - ax, by - ay);
      const at = t => [ax + (bx - ax) * t, ay + (by - ay) * t];
      if (d > 0 && run + d >= a && run <= b) {
        if (!out.length) out.push(at(Math.max(0, (a - run) / d)));
        if (run + d <= b) out.push([bx, by]); else { out.push(at((b - run) / d)); break; }
      }
      run += d;
    }
    return out;
  };
  // a stretch of line as an SVG path, its corners rounded as the map rounds them (radius from the whole line's
  // segments), so the shade covers the line exactly at a bend
  const rounded = (part, pts) => {
    const len = (p, q) => Math.hypot(q[0] - p[0], q[1] - p[1]), same = (p, q) => len(p, q) < 0.01;
    let d = "M" + part[0].join(",");
    for (let k = 1; k < part.length - 1; k++) {
      const i = pts.findIndex(p => same(p, part[k]));
      if (i <= 0 || i >= pts.length - 1) { d += "L" + part[k].join(","); continue; }
      const [p0, p1, p2] = [pts[i - 1], pts[i], pts[i + 1]], l1 = len(p0, p1), l2 = len(p1, p2);
      if (!l1 || !l2) continue;
      const r = Math.min(G.corner, l1 / 2, l2 / 2);
      const a = [p1[0] - (p1[0] - p0[0]) / l1 * r, p1[1] - (p1[1] - p0[1]) / l1 * r];
      const b = [p1[0] + (p2[0] - p1[0]) / l2 * r, p1[1] + (p2[1] - p1[1]) / l2 * r];
      d += "L" + a.join(",") + "Q" + p1.join(",") + " " + b.join(",");
    }
    return d + "L" + part[part.length - 1].join(",");
  };
  const S = {};                                    // rule -> its drawn pieces
  const shades = el("g", {}, under);
  for (const [rule, st] of Object.entries(G.stations)) {
    const marks = st.boxes.map(([x0, y0, x1, y1]) => {
      const w = x1 - x0, h = y1 - y0, r = Math.min(w, h) / 2;
      const fill = el("rect", {x: x0 + 3, y: y0 + 3, width: w - 6, height: h - 6, rx: r - 3, class: "fill"});
      const ring = {x: x0 - 4, y: y0 - 4, width: w + 8, height: h + 8, rx: r + 4, pathLength: 100};
      // the ring sits just outside the station, so it can go under the labels with the lines; a veil over the
      // station fades it when its rule has no jobs
      const glow = el("rect", {...ring, class: "glow"}, under);
      const track = el("rect", {...ring, class: "track"}, under);
      const arc = el("rect", {...ring, class: "ring", "data-rule": rule}, under);
      const veil = el("rect", {x: x0 - 1, y: y0 - 1, width: w + 2, height: h + 2, rx: r + 1, class: "veil"});
      return {fill, track, arc, veil, glow};
    });
    // each stretch of line to the next station starts dimmed, and lights up as this rule's jobs finish
    const shade = st.hops.map(([line, a, b]) => el("path", {d: rounded(slice(G.lines[line].pts, a, b), G.lines[line].pts),
      pathLength: 100, class: "shade", "stroke-width": G.width + 2, "stroke-dasharray": "0 0 100 0"}, shades));
    S[rule] = {marks, shade, name: st.name, hops: st.hops, rank: 0};
  }
  // Labels too small to read (a big map, zoomed right out): the labels of stations with jobs running, queued or
  // failed, and of the one pointed at, are enlarged to a readable size, growing away from their station; the
  // rest fade. Where two would collide, the more urgent is enlarged.
  const labels = {};                               // `rule#n` -> its texts, their box, the point facing the station
  for (const o of texts) if (o.of) (labels[o.of] = labels[o.of] || {rule: o.of.split("#")[0], texts: []}).texts.push(o);
  for (const [id, l] of Object.entries(labels)) {
    const bs = l.texts.map(o => o.b), [x0, y0, x1, y1] = G.stations[l.rule].boxes[+id.split("#")[1]];
    l.id = id;
    l.box = [Math.min(...bs.map(b => b.x)), Math.min(...bs.map(b => b.y)),
             Math.max(...bs.map(b => b.x + b.width)), Math.max(...bs.map(b => b.y + b.height))];
    const cx = (l.box[0] + l.box[2]) / 2, cy = (l.box[1] + l.box[3]) / 2;
    l.at = cy > y1 ? [cx, l.box[1]] : cy < y0 ? [cx, l.box[3]] : cx < x0 ? [l.box[2], cy] : [l.box[0], cy];
    l.size = Math.max(...l.texts.map(o => parseFloat(o.t.getAttribute("font-size")) || 0));
  }
  const nameSize = Math.max(0, ...Object.values(labels).map(l => l.size));
  let scale = 0, pointed = null, shown = "";
  const relabel = () => {
    const f = scale && nameSize ? sfGrow(nameSize, scale) : 1;
    const list = Object.values(labels).map(l => ({...l, rank: l.rule === pointed ? 4 : S[l.rule].rank}));
    const big = sfPick(list, f), any = Object.keys(big).length > 0;
    const key = f.toFixed(3) + Object.keys(big).join() + list.map(l => l.rank).join("");
    if (key === shown) return;
    shown = key;
    for (const l of list) for (const o of l.texts) {
      o.t.style.transformOrigin = big[l.id] ? `${l.at[0]}px ${l.at[1]}px` : "";
      o.t.style.transform = big[l.id] ? `scale(${f})` : "";
      o.t.classList.toggle("sf-dim", any && !l.rank);        // one too close to a bigger one keeps its ink
    }
  };
  let due = 0;
  const measure = () => {                          // screen pixels per map unit, as the view changes
    due = 0;
    const m = svg.getScreenCTM(), k = m ? m.a : 0;
    if (!k || Math.abs(k - scale) < scale * 0.001) return;
    scale = k;
    svg.style.setProperty("--sf-u", (1 / k).toFixed(4));
    relabel();
  };
  const soon = () => { if (!due) due = requestAnimationFrame(measure); };
  new MutationObserver(soon).observe(svg, {attributes: true, attributeFilter: ["viewBox"]});
  new ResizeObserver(soon).observe(document.getElementById("map"));
  soon();
  for (const g of document.querySelectorAll(".sf-hot")) {
    g.addEventListener("pointerenter", () => { pointed = g.dataset.rule; relabel(); });
    g.addEventListener("pointerleave", () => { if (pointed === g.dataset.rule) pointed = null; relabel(); });
  }
  // a station's look, from its rule's counts in a snapshot; `started` once the run's Job stats are known
  const paint = (rule, c, started) => {
    const s = S[rule];
    const none = started && !c.total && !c.done && !c.running && !c.queued && !c.failed;
    const state = none ? "none" :                 // nothing to do: up to date, or its rule isn't in this run
      c.failed ? "failed" : c.running ? "running" : started && c.total && c.done >= c.total && !c.more ? "done" :
      c.done ? "partial" : "";                    // part done, waiting for more of what it needs
    const queued = c.queued && !c.running && state !== "failed" && state !== "done";
    const share = c.total ? Math.min(100, 100 * c.done / c.total) : 0;
    const part = state === "failed" || state === "done" ? 100 : share;     // a failed station's ring is all red
    for (const m of s.marks) {
      m.fill.setAttribute("class", "fill " + state);
      m.veil.setAttribute("class", "veil " + state);
      m.track.setAttribute("class", "track " + (queued ? "queued" : state));
      m.arc.setAttribute("class", "ring " + state);
      m.glow.setAttribute("class", "glow " + state);
      m.arc.setAttribute("stroke-dasharray", state === "running" && part === 0 ? "0.01 100" : `${part} 100`);
    }
    s.rank = state === "failed" ? 3 : state === "running" ? 2 : queued ? 1 : 0;
    const lit = state === "done" || state === "none" ? 100 : share;     // its line, only as far as its jobs are done
    for (const p of s.shade) p.setAttribute("stroke-dasharray", `0 ${lit} 100 0`);
  };
  // a token runs along a line, from one length to another
  const pointAt = (pts, len) => {
    for (let i = 1; i < pts.length; i++) {
      const [ax, ay] = pts[i - 1], [bx, by] = pts[i], d = Math.hypot(bx - ax, by - ay);
      if (len <= d) return [ax + (bx - ax) * len / d, ay + (by - ay) * len / d];
      len -= d;
    }
    return pts[pts.length - 1];
  };
  let live = 0;
  const token = (line, a, b, delay) => {
    if (live >= 120) return;                       // a burst of finishes: don't drown the map
    live++;
    setTimeout(() => {
      const L = G.lines[line], dot = el("circle", {r: 7.5, fill: L.colour, class: "token"}, under);
      const dur = Math.max(350, (b - a) / 0.22), t0 = performance.now();
      const step = now => {
        const t = Math.max(0, Math.min(1, (now - t0) / dur)), e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
        const [x, y] = pointAt(L.pts, a + (b - a) * e);
        dot.setAttribute("cx", x); dot.setAttribute("cy", y);
        if (t < 1) requestAnimationFrame(step); else { dot.remove(); live--; }
      };
      requestAnimationFrame(step);
    }, delay);
  };
  const box = document.getElementById("sf-run");
  // a button in the row at the foot of the run's box: tool("sf-x", "Label", "what it does", button => ...)
  const tool = (id, label, title, click) => {
    const b = document.createElement("button");
    b.type = "button"; b.id = id; b.textContent = label; b.title = title;
    b.addEventListener("click", () => click(b));
    box.querySelector(".tools").append(b);
    return b;
  };
  document.getElementById("sf-side").append(document.getElementById("zoom"));    // the buttons, under the box
  const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const clock = secs => { secs = Math.round(secs); const h = Math.floor(secs / 3600), m = Math.floor(secs / 60) % 60;
    const ss = String(secs % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`; };
  const F = window.sfFrozen;                       // a saved snapshot: no server to ask
  const status = (snap, lost) => {
    const notes = F ? [["", `Snapshot of ${sfTaken(F.taken)}`]] : [];
    if (snap) {
      const pct = snap.total ? Math.round(100 * snap.done / snap.total) : 0;
      box.className = snap.failed || snap.ended === "failed" || snap.ended === "stopped" ? "failed" : "";
      box.querySelector("b").textContent = snap.total ? `${snap.done} of ${snap.total} jobs (${pct}%)` : "Waiting for the run…";
      const bits = [];
      if (snap.total) {
        // the whole run's jobs, each once: from the scheduler, or else what the log says was submitted
        if (snap.from_scheduler) bits.push(`${snap.queued} queued`, `${snap.running} running`);
        else {
          if (snap.submitted) bits.push(`${snap.submitted} submitted`);
          if (snap.running || !snap.submitted) bits.push(`${snap.running} running`);
        }
        if (snap.retried) bits.push(`${snap.retried} retried`);
        if (snap.failed) bits.push(`${snap.failed} failed`);
      }
      if (snap.elapsed != null) bits.push(clock(snap.elapsed));
      if (snap.eta != null) bits.push(`about ${sfAbout(snap.eta)} left`);
      box.querySelector(".muted").textContent = bits.length ? " · " + bits.join(" · ") : "";
      box.querySelector("i").style.width = pct + "%";
      const busy = Object.entries(snap.rules).filter(([r, c]) => S[r] && (c.running || c.failed));   // queued only: its ring says so
      box.querySelector("ul").innerHTML = busy.map(([r, c]) => `<li class="${c.failed ? "failed" : ""}"><span>${
        esc(S[r].name)}</span><span>${c.done}/${c.total || "?"}${c.more ? "+" : ""}${c.running ? ` · ${c.running} running` : ""}${
        c.queued ? ` · ${c.queued} queued` : ""}${c.failed ? ` · ${c.failed} failed` : ""}</span></li>`).join("");
      if (snap.off_map) notes.push(["", `${snap.off_map} job${snap.off_map === 1 ? "" : "s"} from rules not on the map`]);
      if (snap.grown && !snap.ended) notes.push(["", `${snap.grown} job${snap.grown === 1 ? "" : "s"} added since the run began (checkpoints): a station's total may still grow`]);
      if (snap.queue_note) notes.push(["", snap.queue_note]);
      if (snap.from_scheduler && sfWhy(snap.queued, snap.queued_why)) notes.push(["", sfWhy(snap.queued, snap.queued_why)]);
      if (snap.connection) notes.push(["warn", "⚠ " + snap.connection]);
      const ends = {finished: "The run finished", failed: "The run failed", stopped: "The run was stopped"};
      if (snap.ended) notes.push(["end", ends[snap.ended] || "The run ended"]);
      if (snap.replay) notes.push(["", "A replay of the log: there is no queue to ask, so nothing shows as queued"]);
    }
    const rows = groupRows(snap);
    box.querySelector(".groups").innerHTML = rows.length ? '<div class="muted">Group jobs</div>' + rows.join("") : "";
    if (lost) notes.push(["warn", "⚠ " + lost]);
    box.querySelector(".notes").innerHTML = notes.map(([k, t]) => `<p class="${k}">${esc(t)}</p>`).join("");
  };
  // the first view, once the first snapshot says where the jobs are: unless the viewer has already moved it
  const side = document.getElementById("sf-side"), mapBox = document.getElementById("map"), V = window.sfView;
  const opened = svg.getAttribute("viewBox");
  let placed = !V || V.linked;                      // a link to one step has its own view
  if (V) V.slack = (vb, fit) => vb.w < fit.w * 0.999 ? (side.offsetWidth + 24) * vb.w / mapBox.clientWidth : 0;
  const place = () => {
    if (placed) return;
    placed = true;
    if (svg.getAttribute("viewBox") !== opened) return;
    const centres = min => Object.entries(S).filter(([, s]) => s.rank >= min)
      .flatMap(([rule]) => G.stations[rule].boxes.map(b => (b[0] + b[2]) / 2));
    const xs = centres(2).length ? centres(2) : centres(1);
    const to = sfStart(V.whole, mapBox.clientWidth, mapBox.clientHeight, xs);
    if (to) V.view(to.scale, to.x, to.y);
  };
  // Notify: the tab's title always says how far the run is; with Notify on, the browser also says when more jobs
  // have failed and when the run ends, for a viewer who is looking at something else
  const pageTitle = document.title, stationNames = {};
  for (const rule in S) stationNames[rule] = S[rule].name;
  const NOTIFY = "Tell me with a browser notification when a job fails and when the run ends";
  let notify = false;
  const setNotify = (on, why) => {
    notify = on;
    notifyButton.classList.toggle("on", on);
    notifyButton.setAttribute("aria-pressed", on);
    notifyButton.title = why || NOTIFY;
    try { localStorage.setItem("sf-notify", on ? "1" : ""); } catch (e) {}
  };
  const notifyButton = tool("sf-notify", "Notify", NOTIFY, () => {
    if (notify) return setNotify(false);
    if (!("Notification" in window)) return setNotify(false, "This browser can't show notifications");
    // the browser asks the viewer, once; after a no it doesn't ask again, and only its own settings can change that
    Promise.resolve(Notification.requestPermission()).then(p => p === "granted" ? setNotify(true)
      : setNotify(false, "Off: the browser doesn't allow notifications from this page. Allow them in its site settings, then try again"));
  });
  try {                                            // on again after a reload, if the browser still allows it
    if (localStorage.getItem("sf-notify") === "1" && Notification.permission === "granted") setNotify(true);
  } catch (e) {}
  const tell = (before, snap) => {
    document.title = sfTitle(snap, pageTitle);
    if (!notify) return;
    for (const n of sfNews(before, snap, stationNames)) try {
      new Notification(n.title, {body: n.body}).onclick = () => focus();
    } catch (e) {}
  };
  // Follow: after each snapshot the view glides to where jobs are running (else queued), at the zoom it has. The
  // viewer moving the map turns it off
  let follow = false, gliding = 0, stuck = "";
  const followButton = tool("sf-follow", "Follow", "Keep the stations with jobs running in view", () => setFollow(!follow));
  const setFollow = on => {
    follow = on;
    followButton.classList.toggle("on", on);
    followButton.setAttribute("aria-pressed", on);
    cancelAnimationFrame(gliding);
    stuck = "";
    track();
  };
  const track = () => {
    if (!follow || !V) return;
    // running stations, else queued: not failed ones, which Notify and their red glow already call out, and which
    // would pull the view away from the work still going on
    const ranked = rank => Object.keys(S).filter(r => S[r].rank === rank).flatMap(r => G.stations[r].boxes);
    const [x, y, w, h] = svg.getAttribute("viewBox").split(/[ ,]+/).map(Number);
    const to = sfFollow({x, y, w, h}, ranked(2).length ? ranked(2) : ranked(1));
    // at the map's edge the view can't reach its place: having tried once, don't glide on the spot at every snapshot
    if (!to || stuck === [to.x, to.y, svg.getAttribute("viewBox")].join()) return;
    cancelAnimationFrame(gliding);
    const scale = mapBox.clientWidth / w, t0 = performance.now();
    const step = now => {
      const t = matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : Math.min(1, (now - t0) / 400);
      const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      V.view(scale, x + (to.x - x) * e, y + (to.y - y) * e);
      if (t < 1) gliding = requestAnimationFrame(step);
      else stuck = [to.x, to.y, svg.getAttribute("viewBox")].join();
    };
    step(t0);                                      // (no motion wanted: this one step is the whole move)
  };
  const letGo = () => { if (follow) setFollow(false); };
  mapBox.addEventListener("pointerdown", letGo);
  mapBox.addEventListener("wheel", letGo, {passive: true});
  document.addEventListener("keydown", e => {      // the keys that move the map (see the page's own handler)
    if (e.ctrlKey || e.metaKey || e.altKey ||
        (e.target.closest && e.target.closest("#panel, #help, input, select, textarea"))) return;
    if (e.key.startsWith("Arrow") || "+=-_0".includes(e.key)) letGo();
  });
  let prev = null, last = null, timeOn = false;   // (timeOn: the Time tool's; draw reads it, even on a saved page)
  const draw = snap => {
    const started = snap.total > 0;                // before the Job stats table, every station is waiting
    // none on the first snapshot, nor for a big jump (catching up on a log already written): that's not news
    const rise = prev ? snap.done - prev.done : 0, news = rise > 0 && rise <= 40;
    for (const [rule, c] of Object.entries(snap.rules)) {
      if (!S[rule]) continue;
      paint(rule, c, started);
      const before = prev && prev.rules[rule], more = news && before ? c.done - before.done : 0;
      for (let k = 0; k < more; k++)
        for (const [line, a, b] of S[rule].hops) token(line, a, b, k * 400 / more);
    }
    // in step: a station's pulse starts when it starts running, so the stations' would drift apart; every one is
    // set to start at the page's time zero instead
    for (const e of svg.querySelectorAll("#sf-live-lines .running"))
      for (const a of e.getAnimations()) if (a.startTime !== 0) a.startTime = 0;
    tell(prev, snap);
    prev = snap;
    if (timeOn) heat(snap);
    place();
    track();
    relabel();
    drawGroups(snap);
    counts(snap);
  };
  // each panel starts with its rule's counts: kept up to date in the hidden panels, which hovering copies, and
  // in the one showing
  const panelRule = {};
  for (const g of document.querySelectorAll(".sf-hot")) panelRule[g.dataset.panel] = g.dataset.rule;
  const strip = parent => {
    let s = parent.querySelector(":scope > .sf-counts");
    if (!s) { s = document.createElement("div"); s.className = "sf-counts"; parent.prepend(s); }
    return s;
  };
  const counts = snap => {
    const started = !!(snap && snap.total), on = document.querySelector(".sf-hot.on");
    for (const [pid, rule] of Object.entries(panelRule)) {
      const f = snap && snap.filter, c = snap && snap.rules[rule];      // a filter: only the jobs with its value
      const html = `<div class="name">${esc(rule)}</div>` + (f ? `<div class="grp">Jobs for <b>${esc(f.value)}</b>, ${
        c && c.total ? "seen so far" : "none seen so far"}</div>` : "") + (f && !(c && c.total) ? "" :
        sfCounts(c, started)) + groupLine(rule, snap);
      const hidden = document.getElementById(pid);
      if (hidden) { const s = strip(hidden); if (s.innerHTML !== html) s.innerHTML = html; }
      if (on && on.dataset.panel === pid) {
        const s = strip(document.getElementById("panel-body"));
        if (s.innerHTML !== html) s.innerHTML = html;
      }
    }
  };
  // Job groups, as the run reveals them: a badge on each station of a group, a line in its panel, its group mates
  // lit while it is open, and the group's jobs in the status box
  const GROUP_COLOURS = ["#7c3aed", "#0f766e", "#be185d", "#4338ca", "#92400e", "#475569"];
  let groupKey = "", groupInfo = {};               // group -> {tag, colour}
  const ruleGroup = {}, badges = el("g", {});      // rule -> group; the badges, over the rings
  const tags = names => {                          // a letter each: from the end of its name, if not taken
    const used = new Set(), out = {};
    for (const n of names) {
      const letters = n.split("_").reverse().map(p => p[0] || "").concat([...n])
        .map(c => c.toUpperCase()).filter(c => /[A-Z0-9]/.test(c));
      let t = letters.find(c => !used.has(c)), k = 1;
      while (!t) { if (!used.has(String(k))) t = String(k); k++; }
      used.add(t); out[n] = t;
    }
    return out;
  };
  const overlaps = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const blockers = G.labels.concat(...Object.values(G.stations).map(st => st.boxes));
  const badgeAt = box => {                         // a corner of the station clear of labels and other stations
    const [x0, y0, x1, y1] = box, w = 18, h = 16;
    const spots = [[x1 - 6, y0 - 14], [x0 - 12, y0 - 14], [x1 - 6, y1 - 2], [x0 - 12, y1 - 2]];
    return spots.find(([x, y]) => !blockers.some(o => o !== box && overlaps([x, y, x + w, y + h], o))) || spots[0];
  };
  const drawGroups = snap => {
    const groups = (snap && snap.groups) || {}, names = Object.keys(groups).sort();
    const key = JSON.stringify(names.map(n => [n, groups[n].rules]));
    if (key === groupKey) return;
    groupKey = key;
    badges.replaceChildren();
    for (const r in ruleGroup) delete ruleGroup[r];
    const t = tags(names);
    groupInfo = {};
    names.forEach((n, i) => {
      const info = groupInfo[n] = {tag: t[n], colour: GROUP_COLOURS[i % GROUP_COLOURS.length]};
      for (const r of groups[n].rules) {
        ruleGroup[r] = n;
        for (const box of (G.stations[r] || {boxes: []}).boxes) {
          const [x, y] = badgeAt(box), b = el("g", {class: "badge"}, badges);
          el("rect", {x, y, width: 18, height: 16, rx: 4, fill: info.colour}, b);
          el("text", {x: x + 9, y: y + 8}, b).textContent = info.tag;
        }
      }
    });
    lightMates();
  };
  const tag = n => { const info = groupInfo[n] || {tag: "?", colour: GROUP_COLOURS[5]};
    return `<span class="sf-tag" style="background:${info.colour}">${esc(info.tag)}</span>`; };
  const groupLine = (rule, snap) => {
    const n = ruleGroup[rule], g = n && snap && snap.groups[n];
    if (!g) return "";
    const mates = g.rules.filter(r => r !== rule).map(r => `<b>${esc(S[r] ? S[r].name : r)}</b>`);
    const others = g.partial ? (mates.length ? ", and maybe others" : " other rules") : "";
    const text = mates.length || others ? `Runs in group jobs with ${mates.join(", ")}${others}` : "Runs in group jobs";
    return `<div class="grp">${tag(n)} ${text} (group ${esc(n)})</div>`;
  };
  const lightMates = () => {                       // the open station's group mates, lit
    const on = document.querySelector(".sf-hot.on"), n = on && ruleGroup[on.dataset.rule];
    for (const h of document.querySelectorAll(".sf-hot")) {
      const want = !!n && h !== on && ruleGroup[h.dataset.rule] === n;
      if (h.classList.contains("sf-mate") !== want) h.classList.toggle("sf-mate", want);
    }
  };
  new MutationObserver(lightMates).observe(document.getElementById("sf-hotspots"),
                                           {subtree: true, attributes: true, attributeFilter: ["class"]});
  const groupRows = snap => Object.keys((snap && snap.groups) || {}).sort().map(n => {
    const g = snap.groups[n], bits = [];
    if (g.finished) bits.push(`${g.finished} finished`);
    if (g.running) bits.push(`${g.running} running`);
    if (g.queued) bits.push(`${g.queued} queued`);
    if (g.failed) bits.push(`<span class="failed">${g.failed} failed</span>`);
    if (!bits.length) bits.push(`${g.submitted} submitted`);
    return `<div><span>${tag(n)} ${esc(n)}</span><span>${bits.join(" · ")}</span></div>`;
  });
  counts(null);
  // Show code, in a pinned panel's buttons; each station opens with its code hidden
  const panel = document.getElementById("panel"), code = document.createElement("button");
  code.type = "button"; code.id = "panel-code"; code.textContent = "Show code";
  code.title = "Show the rule's code";
  document.getElementById("panel-tools").prepend(code);
  const showCode = on => {
    panel.classList.toggle("code", on);
    code.textContent = on ? "Hide code" : "Show code";
    if (!on || panel.style.display !== "block") return;
    const r = panel.getBoundingClientRect(), pad = 12;      // grown with its code: keep it on the screen
    if (r.right > innerWidth - pad) panel.style.left = Math.max(pad, innerWidth - pad - r.width) + "px";
    if (r.bottom > innerHeight - pad) panel.style.top = Math.max(pad, innerHeight - pad - r.height) + "px";
  };
  code.addEventListener("click", e => {             // the code or the details, not both
    e.stopPropagation();
    const on = !panel.classList.contains("code");
    if (on && panel.classList.contains("details")) showDetails(false);
    showCode(on);
  });
  // Details, beside Show code: the rule's jobs, requests, times and (from sacct, on asking) what they used
  const more = document.createElement("button"), sec = document.createElement("div");
  more.type = "button"; more.id = "panel-details"; more.textContent = "Details";
  more.title = "The rule's jobs: what they asked for, how long they take, what they used";
  code.after(more);
  sec.id = "sf-details";
  document.getElementById("panel-body").after(sec);
  let dRule = null, dData = null, dAll = false, dTimer = null, dPending = false, dRows = 200;
  let dLog = null;                                 // the failed job's log shown under the table, kept across redraws
  const dRender = () => {
    if (!dData) { sec.innerHTML = '<p class="muted">Loading…</p>'; return; }
    const note = dData.note ? `<p class="muted">${esc(dData.note)}</p>` : dPending ? '<p class="muted">Fetching usage…</p>' : "";
    sec.innerHTML = sfDetails(dData, dAll, dLog) + note;
    const pre = sec.querySelector(".joblog pre");
    if (pre) pre.scrollTop = pre.scrollHeight;     // the end of a log is where it says what went wrong
    const r = panel.getBoundingClientRect(), pad = 12;      // grown with its details: keep it on the screen
    if (r.right > innerWidth - pad) panel.style.left = Math.max(pad, innerWidth - pad - r.width) + "px";
    if (r.bottom > innerHeight - pad) panel.style.top = Math.max(pad, innerHeight - pad - r.height) + "px";
    const all = sec.querySelector("button.all");
    if (all) all.addEventListener("click", e => {    // the rows already here, then 200 more at a time
      e.stopPropagation();
      if (!dAll && dData.jobs.length > 20) { dAll = true; dRender(); } else { dAll = true; dRows += 200; dFetch(false); }
    });
    for (const b of sec.querySelectorAll("button.log")) b.addEventListener("click", async e => {
      e.stopPropagation();                         // a failed job's log, read only on this click; again hides it
      const id = b.dataset.id, rule = dRule;
      if (dLog && dLog.id === id) { dLog = null; dRender(); return; }
      dLog = {id}; dRender();
      let got;
      try {
        const r = await fetch(`joblog?id=${encodeURIComponent(id)}`, {cache: "no-store"});
        got = r.ok ? await r.json() : {text: "", note: r.status === 404 ? "no such job in this run" : r.statusText};
      } catch (err) { got = {text: "", note: "could not reach the slitherflow server"}; }
      if (rule === dRule && dLog && dLog.id === id) { dLog = {id, ...got}; dRender(); }
    });
  };
  const dFetch = async usage => {
    const rule = dRule;
    try {
      const r = await fetch(`details?rule=${encodeURIComponent(rule)}&rows=${dRows}${usage ? "&usage=1" : ""}`,
                            {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      const d = await r.json();
      if (rule !== dRule) return;
      if (usage || !dData || !dData.fetched || d.fetched) dData = d;
      if (usage) dPending = false;
    } catch (e) { if (rule === dRule) { dData = dData || {jobs: []}; dData.note = "could not reach the slitherflow server"; dPending = false; } }
    if (rule === dRule) dRender();
  };
  const showDetails = on => {
    clearInterval(dTimer); dTimer = null;
    panel.classList.toggle("details", on);
    more.textContent = on ? "Hide details" : "Details";
    dLog = null;
    if (!on) { dRule = null; dData = null; sec.innerHTML = ""; return; }
    const hot = document.querySelector(".sf-hot.on");
    dRule = hot && hot.dataset.rule; dAll = false; dData = null; dPending = true; dRows = 200;
    if (!dRule) return;
    dRender();
    dFetch(false).then(() => dFetch(true));
    dTimer = setInterval(() => dFetch(true), 60000);
  };
  more.addEventListener("click", e => {
    e.stopPropagation();
    const on = !panel.classList.contains("details");
    if (on) showCode(false);
    showDetails(on);
  });
  new MutationObserver(() => {                     // the panel closed (×, Esc): stop asking sacct
    if (panel.style.display !== "block" && panel.classList.contains("details")) showDetails(false);
  }).observe(panel, {attributes: true, attributeFilter: ["style"]});
  new MutationObserver(() => { showCode(false); if (panel.classList.contains("details")) showDetails(false); })
    .observe(document.getElementById("panel-body"), {childList: true});
  tool("sf-save", "Save", "Download this view of the run as a page that opens without slitherflow",
       () => { location.href = "snapshot.html" + (Q.w ? "?w=" + encodeURIComponent(Q.w) : ""); });
  if (F) {                                         // the tools and Details need the server
    box.querySelector(".tools").style.display = "none";
    more.style.display = "none";
    last = F.snap;
    draw(last);
    status(last, null);
    const f = last.filter;                         // saved while following one sample: the stations count only it
    if (f) box.querySelector(".notes").insertAdjacentHTML("beforeend",
      `<p>Stations show only the jobs with <b>${esc(f.value)}</b>: ${f.done} of ${f.jobs} seen so far done</p>`);
    return;
  }
  // what /state is asked: Q.at (a replay's log time) and Q.w (a wildcard value to follow), set by their tools;
  // `ticks` run before each poll, `drawn` get each snapshot drawn
  const Q = {}, ticks = [], drawn = [];
  const stateUrl = () => { const q = Object.keys(Q).filter(k => Q[k] != null)
    .map(k => `${k}=${encodeURIComponent(Q[k])}`).join("&"); return q ? "state?" + q : "state"; };
  let asked = 0, answered = 0;
  // the next snapshot is not news (no tokens for what changed), nor is an answer already on its way
  const forget = () => { prev = null; answered = asked + 1; };
  let asking = false, again = false;
  const ask = async () => {                        // a poll, or at once (a scrub): a later answer wins
    // one question at a time: a slider dragged across a big replay would otherwise queue up a slow answer for
    // every place it passed; the latest is asked once this one is in
    if (asking) { again = true; return; }
    asking = true;
    try { await askNow(); } finally { asking = false; }
    if (again) { again = false; ask(); }
  };
  const askNow = async () => {
    const n = ++asked;
    let lost = null;
    try {
      const r = await fetch(stateUrl(), {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      const snap = await r.json();
      if (n < answered) return;
      answered = n; last = snap;
      draw(last);
      for (const f of drawn) f(last);
    } catch (e) { if (n < answered) return; lost = "lost the connection to the slitherflow server"; }
    status(last, lost);
  };
  // Time: each station's fill shows the share of a typical job's life spent waiting in the queue, from the
  // snapshot's per-rule typical wait and run (no extra request); stations without them are left plain
  const legend = document.createElement("div");
  legend.className = "legend";
  box.querySelector(".tools").before(legend);
  const heat = snap => {
    const rgb = (back ? getComputedStyle(back).fill : "").match(/[0-9]+/g), dark = !!rgb && rgb[0] * 0.3 + rgb[1] * 0.59 + rgb[2] * 0.11 < 128;
    let timed = 0;
    for (const [rule, s] of Object.entries(S)) {
      const share = timeOn ? sfShare(snap && snap.time && snap.time[rule]) : null;
      if (share != null) timed++;
      for (const m of s.marks) {
        m.fill.style.fill = !timeOn ? "" : share == null ? "none" : sfHeat(share, dark);
        m.fill.style.opacity = timeOn && share != null ? "0.95" : "";
      }
    }
    legend.innerHTML = !timeOn ? "" : `<div>Share of a typical job's time spent queued</div><div class="scale">` +
      `<span>running</span>${[0, 0.2, 0.4, 0.6, 0.8].map(x => `<i style="background: ${sfHeat(x, dark)}" title="${
      100 * x}–${100 * x + 20}%"></i>`).join("")}<span>waiting</span></div><div class="muted">${timed ? "Plain stations: no waits timed" :
      "No waits timed yet: SLURM only, for jobs submitted while this page's server is watching"}</div>`;
  };
  tool("sf-time", "Time", "Colour the stations by how much of a typical job's time is spent waiting in the queue",
       b => { timeOn = !timeOn; b.classList.toggle("on", timeOn); heat(last); });
  // Tuning: a report on each rule's finished jobs, made by the server only when this is opened
  const tuneBox = document.createElement("div");
  tuneBox.id = "sf-tuning"; tuneBox.hidden = true;
  tuneBox.setAttribute("role", "dialog"); tuneBox.setAttribute("aria-label", "Tuning report");
  document.body.append(tuneBox);
  let tuneData = null;
  const tuneShow = () => {
    const yaml = tuneData ? sfYaml(tuneData.rows) : "";
    tuneBox.innerHTML = `<div class="head"><b>Tuning</b><span><button type="button" class="copy"${yaml ? "" : " disabled"}>` +
      'Copy as YAML</button><button type="button" class="close" aria-label="Close" title="Close (Esc)">&times;</button></span></div>' +
      (tuneData ? sfTuning(tuneData) + (yaml ? `<details><summary>The YAML, for a Snakemake profile</summary><pre>${
        esc(yaml)}</pre></details>` : "") : '<p class="muted">Looking up the finished jobs…</p>');
    tuneBox.querySelector(".close").addEventListener("click", () => tuneOpen(false));
    const copy = tuneBox.querySelector(".copy");
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(yaml); copy.textContent = "Copied"; }
      catch (e) {                                  // no clipboard: open the YAML, selected, to copy by hand
        const d = tuneBox.querySelector("details"); d.open = true;
        getSelection().selectAllChildren(d.querySelector("pre")); copy.textContent = "Selected: press Ctrl-C or ⌘C";
      }
    });
  };
  const tuneOpen = async on => {
    tuneBox.hidden = !on;
    tuneButton.classList.toggle("on", on);
    if (!on) return;
    tuneData = null; tuneShow();
    try {
      const r = await fetch("tuning", {cache: "no-store"});
      if (!r.ok) throw new Error(r.statusText);
      tuneData = await r.json();
    } catch (e) { tuneData = {rows: [], note: "could not reach the slitherflow server"}; }
    if (!tuneBox.hidden) tuneShow();
  };
  const tuneButton = tool("sf-tune", "Tuning", "What each rule's finished jobs asked for and used, and what to ask for",
                          () => tuneOpen(tuneBox.hidden));
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !tuneBox.hidden) tuneOpen(false); });
  const poll = async () => { for (const f of ticks) f(); await ask(); setTimeout(poll, 500); };
__REPLAY__
__FILTER__
  poll();
})();
</script>
"""

# A replay (--replay): a bar under the map to play the log back, at a speed, or scrub through it. Built once the first
# snapshot says it is a replay; part of LIVE_JS (uses its Q, ticks, drawn, ask, forget, clock, esc).
REPLAY_JS = """
  const REPLAY_CSS = `
    #sf-timeline { display: flex; align-items: center; gap: 10px; padding: 6px 12px; font: 13px system-ui, sans-serif;
                   background: var(--panel); color: var(--ink); border-top: 1px solid var(--edge); }
    #sf-timeline input { flex: 1; min-width: 120px; accent-color: #16a34a; }
    #sf-timeline .when { font-variant-numeric: tabular-nums; white-space: nowrap; min-width: 15em; }
    #sf-timeline button, #sf-timeline select { font: 13px system-ui, sans-serif; border: 1px solid var(--edge);
      border-radius: 6px; background: var(--bg); color: var(--ink); padding: 2px 8px; cursor: pointer; }
    #sf-timeline button { min-width: 34px; }
    .sf-replay #panel-details { display: none; }
    .sf-replay #sf-notify, .sf-replay #sf-save, .sf-replay #sf-time, .sf-replay #sf-tune { display: none; }
    @media print { #sf-timeline { display: none; } }`;
  const replayBar = end => {
    document.head.append(Object.assign(document.createElement("style"), {textContent: REPLAY_CSS}));
    document.body.classList.add("sf-replay");       // not <html>: the theme button sets its class
    // the speeds offered, and one that plays the whole run in about a minute (the first choice)
    const nice = x => { const p = 10 ** Math.floor(Math.log10(x)); return Math.round(x / p * 2) / 2 * p; };
    const fit = end > 0 ? Math.max(1, nice(end / 60)) : 60, speeds = [...new Set([10, 60, 600, 3600, 36000, fit])]
      .sort((a, b) => a - b), step = Math.max(1, Math.round(end / 500)), top = Math.ceil(end / step) * step;
    const bar = document.createElement("div");
    bar.id = "sf-timeline";
    bar.innerHTML = `<button type="button" class="play"></button><input type="range" min="0" max="${top}"
      step="${step}" value="0" aria-label="Time in the log"><span class="when"></span><select aria-label="Speed"
      title="How fast the log plays: 60× is a minute of the run each second">${speeds.map(s => `<option value="${s}"${
      s === fit ? " selected" : ""}>${s.toLocaleString("en")}×${s === fit ? " (all in a minute)" : ""}</option>`)
      .join("")}</select>`;
    document.getElementById("map").after(bar);
    bar.addEventListener("keydown", e => e.stopPropagation());     // the arrow keys move the slider, not the map
    const [button, slider, when, speed] = bar.children;
    let playing = false, held = false, then = 0;
    const play = on => {
      playing = on && end > 0;
      if (playing && Q.at >= end) { Q.at = 0; forget(); }        // at the end: from the start again
      then = performance.now();
      button.textContent = playing ? "❚❚" : "▶";
      button.title = button.ariaLabel = playing ? "Pause" : "Play";
    };
    button.addEventListener("click", () => play(!playing));
    ticks.push(() => {                             // playing: on by the time since the last poll, at the speed
      const now = performance.now();
      if (playing && !held) Q.at = Math.min(end, Q.at + (now - then) / 1000 * +speed.value);
      then = now;
      if (Q.at >= end && playing) play(false);
    });
    // a scrub forward by a small step is news, as playing is (tokens run); a jump, or back, is not
    slider.addEventListener("input", () => {
      const to = +slider.value, by = to - Q.at;
      if (!(by > 0 && by <= Math.max(+speed.value, 2 * step))) forget();
      Q.at = to;
      ask();
    });
    slider.addEventListener("pointerdown", () => { held = true; });
    addEventListener("pointerup", () => { held = false; });
    const show = r => {
      when.textContent = `${r.clock ? r.clock + " · " : ""}${clock(r.at)} in`;
      if (!held && document.activeElement !== slider || playing) slider.value = r.at;
    };
    Q.at = 0;
    play(true);
    return show;
  };
  let replayShow = null;
  drawn.push(snap => {
    if (!snap.replay) return;
    if (!replayShow) replayShow = replayBar(snap.replay.end);
    replayShow(snap.replay);
  });
"""

# Follow one wildcard value (a sample) through the map: a Filter tool in the run's box, a value with suggestions,
# and /state asked with `w`. Part of LIVE_JS (uses its tool, box, Q, drawn, ask, forget, esc).
FILTER_JS = """
  const FILTER_CSS = `
    #sf-run .filter { margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--edge); font-size: 12px; }
    #sf-run .filter[hidden] { display: none; }
    #sf-run .filter .pick { display: flex; gap: 6px; }
    #sf-run .filter input { flex: 1; min-width: 0; font: 12px system-ui, sans-serif; padding: 2px 6px;
      border: 1px solid var(--edge); border-radius: 6px; background: var(--bg); color: var(--ink); }
    #sf-run .filter button { font: 12px system-ui, sans-serif; padding: 2px 8px; border-radius: 6px; cursor: pointer;
      border: 1px solid var(--edge); background: var(--bg); color: var(--ink); }
    #sf-run .filter p { margin: 4px 0 0; color: var(--muted); }
    #sf-run .filter b { color: var(--ink); }`;
  document.head.append(Object.assign(document.createElement("style"), {textContent: FILTER_CSS}));
  const fRow = document.createElement("div");
  fRow.className = "filter"; fRow.hidden = true;
  fRow.innerHTML = `<div class="pick"><input list="sf-wild" placeholder="A sample, or another wildcard's value"
    aria-label="Follow the jobs with this wildcard value" spellcheck="false"><button type="button">Clear</button></div>
    <datalist id="sf-wild"></datalist><p></p>`;
  box.querySelector(".tools").before(fRow);
  fRow.addEventListener("keydown", e => e.stopPropagation());      // typing a value doesn't zoom or pan the map
  const fInput = fRow.querySelector("input"), fList = fRow.querySelector("datalist"), fNote = fRow.querySelector("p");
  const suggest = async () => {                     // the most common values, with how many jobs have each
    try {
      const r = await fetch("wildcards", {cache: "no-store"});
      if (r.ok) fList.innerHTML = (await r.json()).values.map(([v, n]) =>
        `<option value="${esc(v)}">${n} job${n === 1 ? "" : "s"}</option>`).join("");
    } catch (e) {}
  };
  const filterTo = value => {
    Q.w = value || null;
    fButton.classList.toggle("on", !!Q.w);
    fNote.textContent = Q.w ? "Looking…" : "";
    forget();                                       // the counts change all at once: no tokens for that
    ask();
  };
  const fButton = tool("sf-filter", "Filter", "Follow one sample (or other wildcard value) through the map", () => {
    fRow.hidden = !fRow.hidden;
    if (!fRow.hidden) { suggest(); fInput.focus(); }
  });
  fInput.addEventListener("focus", suggest);
  fInput.addEventListener("change", () => filterTo(fInput.value.trim()));
  fInput.addEventListener("keydown", e => { if (e.key === "Escape") { fInput.value = ""; filterTo(""); } });
  fRow.querySelector("button").addEventListener("click", () => { fInput.value = ""; filterTo(""); });
  drawn.push(snap => {
    const f = snap.filter;
    if (!f || f.value !== Q.w) return;              // an answer to an earlier question
    const bits = [`${f.done} of ${f.jobs} job${f.jobs === 1 ? "" : "s"} seen so far done`];
    if (f.running) bits.push(`${f.running} running`);
    if (f.queued) bits.push(`${f.queued} queued`);
    if (f.failed) bits.push(`${f.failed} failed`);
    fNote.innerHTML = f.jobs ? `Following <b>${esc(f.value)}</b>: ${bits.join(" · ")}` :
      `No jobs with <b>${esc(f.value)}</b> seen so far`;
  });
"""
