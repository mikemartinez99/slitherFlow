"""`slitherflow preview`: a live view of a map while you edit its spec.

It serves a small page on this computer only (127.0.0.1) and redraws the map every time the spec file is saved.
The page lists any overlaps, or the error that stopped the map from drawing (keeping the last good map on screen),
and shows the x and row under the mouse. Click the map to copy `x: <number>` and paste it into the spec.

The page asks for /state twice a second. The server redraws only when the spec file has changed, and only sends
the map when it is newer than the one the page already has. Only the standard library is used.
"""
import json
import sys
import threading
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .maps import draw


class LivePreview:
    """Redraws the map whenever the spec file changes, and keeps the latest result for the page."""

    def __init__(self, spec_path, palette=None, theme=None, orientation=None):
        self.path = Path(spec_path)
        self.palette, self.theme, self.orientation = palette, theme, orientation
        self.version = 0          # goes up by one each time the map is redrawn
        self.stamp = "not drawn"  # (modified time, size) of the spec when it was last drawn; None if it was missing
        self.result = {}
        self.lock = threading.Lock()

    def state(self):
        """The latest drawing as a dict for the page, redrawn first if the spec was saved since the last one."""
        with self.lock:
            stamp = self._stamp()
            if stamp != self.stamp:
                self.stamp = stamp
                self.version += 1
                self.result = self._draw()
            return dict(self.result, version=self.version)

    def _stamp(self):
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return None
        return st.st_mtime_ns, st.st_size

    def _draw(self):
        try:
            m = draw(self.path, palette=self.palette, theme=self.theme, orientation=self.orientation)
        except SystemExit as e:              # a bad spec stops slitherflow with a message saying what to fix
            return {"error": str(e.code)}
        except FileNotFoundError:
            return {"error": f"{self.path} not found"}
        except yaml.YAMLError as e:
            return {"error": f"The spec isn't valid YAML:\n{e}"}
        except Exception as e:               # a half-typed spec can fail in other ways: show it and keep going
            return {"error": f"{type(e).__name__}: {e}"}
        return {"svg": m.svg, "problems": m.problems,
                "trunk_y": m.canvas.trunk_y, "row_height": m.canvas.s["row_height"],
                "portrait": m.canvas.portrait, "offset": list(m.canvas.offset),
                "row_offsets": [list(r) for r in m.canvas.row_offsets or []]}


def make_handler(preview):
    """The request handler: `/` is the page, `/state?have=<version>` is the latest drawing."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                self._send("text/html; charset=utf-8", PAGE.replace("__SPEC__", escape(preview.path.name)))
            elif url.path == "/state":
                state = preview.state()
                if parse_qs(url.query).get("have") == [str(state["version"])]:
                    state = {"version": state["version"]}       # the page is up to date: don't resend the map
                self._send("application/json", json.dumps(state))
            else:
                self.send_error(404)

        def _send(self, content_type, text):
            body = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):       # keep the terminal quiet
            pass

    return Handler


def start_server(preview, port=8000):
    """A server for the preview on 127.0.0.1, on `port` if it is free and on any free port otherwise."""
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), make_handler(preview))
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), make_handler(preview))


def serve(spec_path, palette=None, theme=None, port=8000, open_browser=True, orientation=None):
    """Serve a live preview of a spec until Ctrl-C."""
    if not Path(spec_path).is_file():
        sys.exit(f"spec not found: {spec_path}")
    server = start_server(LivePreview(spec_path, palette, theme, orientation), port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"previewing {spec_path} at {url}  (Ctrl-C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__SPEC__ · slitherFlow preview</title>
<style>
  :root { color-scheme: light dark; --bg: #f6f8fa; --panel: #ffffff; --ink: #1f2328; --muted: #59636e;
          --line: #d0d7de; --ok: #1a7f37; --warn: #9a6700; --bad: #cf222e; }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #010409; --panel: #0d1117; --ink: #e6edf3; --muted: #9198a1; --line: #3d444d;
            --ok: #3fb950; --warn: #d29922; --bad: #f85149; }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink);
         font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }
  header { position: sticky; top: 0; z-index: 1; display: flex; gap: 16px; align-items: center; padding: 10px 18px;
           background: var(--panel); border-bottom: 1px solid var(--line); }
  header b { font-size: 15px; }
  #status { padding: 2px 10px; border-radius: 999px; font-weight: 600; font-size: 13px; color: #fff; background: var(--muted); }
  #status.ok { background: var(--ok); } #status.warn { background: var(--warn); } #status.bad { background: var(--bad); }
  #updated, #coords { color: var(--muted); font-variant-numeric: tabular-nums; }
  #coords { margin-left: auto; }
  label { color: var(--muted); user-select: none; }
  main { padding: 18px; }
  #map { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; overflow: auto; cursor: crosshair; }
  #map svg { display: block; }
  #map.fit svg { width: 100%; height: auto; }
  #map.stale { opacity: 0.35; }
  #report { margin-top: 14px; }
  #report:empty { display: none; }
  #report h2 { font-size: 14px; margin: 0 0 6px; }
  #report ul { margin: 0; padding-left: 20px; }
  #report pre { margin: 0; white-space: pre-wrap; color: var(--bad); font: 13px/1.5 ui-monospace, Menlo, monospace; }
  #report .hint { color: var(--muted); margin-top: 6px; }
  #toast { position: fixed; bottom: 18px; right: 18px; padding: 8px 14px; border-radius: 6px; background: var(--ink);
           color: var(--panel); font: 13px ui-monospace, Menlo, monospace; opacity: 0; transition: opacity .2s; }
  #toast.show { opacity: 1; }
</style>
</head>
<body>
<header>
  <b>__SPEC__</b>
  <span id="status">Loading…</span>
  <span id="updated"></span>
  <label><input type="checkbox" id="fit" checked> Fit to window</label>
  <span id="coords">Point at the map for x and row · click to copy x</span>
</header>
<main>
  <div id="map" class="fit"></div>
  <section id="report"></section>
</main>
<div id="toast"></div>
<script>
const map = document.getElementById("map"), statusEl = document.getElementById("status"),
      updated = document.getElementById("updated"), coords = document.getElementById("coords"),
      report = document.getElementById("report"), toast = document.getElementById("toast");
let version = 0, geometry = null, failures = 0;

function setStatus(text, kind) { statusEl.textContent = text; statusEl.className = kind; }

function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}

function show(state) {
  report.replaceChildren();
  if (state.error) {                       // keep the last good map on screen, faded
    map.classList.add("stale");
    setStatus("Can't draw the map", "bad");
    report.append(element("pre", state.error));
    return;
  }
  map.innerHTML = state.svg;
  map.classList.remove("stale");
  geometry = {trunkY: state.trunk_y, rowHeight: state.row_height, portrait: state.portrait, offset: state.offset,
              rowOffsets: state.row_offsets};
  const n = state.problems.length;
  setStatus(n ? n + " possible overlap" + (n > 1 ? "s" : "") : "No overlaps", n ? "warn" : "ok");
  if (n) {
    const list = element("ul");
    state.problems.forEach(p => list.append(element("li", p)));
    report.append(element("h2", "Possible overlaps"), list,
      element("div", "Move stations with x: / gap:, change row:, or nudge outputs with dx: / dy:.", "hint"));
  }
}

async function poll() {
  try {
    const state = await (await fetch("/state?have=" + version, {cache: "no-store"})).json();
    failures = 0;
    if (state.version !== version) {
      version = state.version;
      show(state);
      updated.textContent = "updated " + new Date().toLocaleTimeString();
    }
  } catch (e) {
    if (++failures > 2) setStatus("Preview stopped", "bad");
  }
  setTimeout(poll, 500);
}

function pointAt(event) {                  // the mouse position in the spec's coordinates: x along the map, and row
  const svg = map.querySelector("svg");
  if (!svg || !geometry) return null;
  const p = svg.createSVGPoint();
  p.x = event.clientX; p.y = event.clientY;
  const q = p.matrixTransform(svg.getScreenCTM().inverse());
  // a portrait map is drawn with x and y swapped, then moved by `offset` to sit under the title
  const along = geometry.portrait ? q.y - geometry.offset[1] : q.x;
  const across = geometry.portrait ? q.x - geometry.offset[0] : q.y;
  return {x: Math.round(along), row: rowAt(across - geometry.trunkY)};
}

function rowAt(d) {                        // the row at distance d from row 0 (render.interpolate, the other way)
  const r = geometry.rowOffsets, h = geometry.rowHeight;
  if (!r || !r.length) return d / h;
  if (d <= r[0][1]) return r[0][0] + (d - r[0][1]) / h;
  const last = r[r.length - 1];
  if (d >= last[1]) return last[0] + (d - last[1]) / h;
  for (let i = 1; i < r.length; i++)
    if (d <= r[i][1]) return r[i - 1][0] + (r[i][0] - r[i - 1][0]) * (d - r[i - 1][1]) / (r[i][1] - r[i - 1][1]);
}

map.addEventListener("mousemove", e => {
  const p = pointAt(e);
  if (p) coords.textContent = "x " + p.x + " · row " + p.row.toFixed(2) + " · click to copy x";
});

map.addEventListener("click", async e => {
  const p = pointAt(e);
  if (!p) return;
  const text = "x: " + p.x;
  try { await navigator.clipboard.writeText(text); toast.textContent = "copied " + text; }
  catch (err) { toast.textContent = text; }
  toast.classList.add("show");
  setTimeout(() => toast.classList.remove("show"), 1200);
});

document.getElementById("fit").addEventListener("change", e => map.classList.toggle("fit", e.target.checked));
poll();
</script>
</body>
</html>
"""
