"""Serve the live page on this computer, and answer its questions about the run."""
import json
import math
import signal
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..maps import draw, load_spec
from ..page import rule_sources
from .follow import open_log
from .geometry import geometry, station_rules
from .messages import MessageRules
from .page import frozen_page, live_page, start_theme
from .replay import ReplayRun
from .run import LiveRun
from .runstate import RunState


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
    names = MessageRules(sources)
    source = open_log(log, project)
    try:
        if replay:                                   # read the log once, then stop following it
            print(f"reading {source}…", flush=True)
            run = ReplayRun(source, set(rules), names=names)
            source.close()
        else:
            run = LiveRun(source, RunState(set(rules)), scheduler, set(rules), queue_interval, names)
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
