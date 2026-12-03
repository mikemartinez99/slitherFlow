"""The interactive HTML page: the map, where hovering over a station shows the Snakemake rule behind it.

The page is one self-contained file (no scripts or fonts fetched from anywhere), so it can be emailed, attached to
a paper or put on a lab website. The rule code is copied in when the page is written: rebuild it after changing
the pipeline, and remember that whoever gets the file can read that code.
"""
import io
import re
import tokenize
from html import escape
from pathlib import Path

from .draft import pretty
from .scan import DIRECTIVES, RULE_RE, block, snakemake_files

MAX_SCRIPT_LINES = 400          # longer `script:` files are cut short on the page
MAX_SCRIPT_BYTES = 200_000      # and bigger ones are left out
HOTSPOT_PAD = 4                 # how far around a station and its label the hover area reaches
SCRIPT_RE = re.compile(r"""^\s+script\s*:\s*(?:\n\s*)?(['"])([^'"\n]+)\1""", re.M)
# `use rule a as b with:` (or `use rule a from module as b`): a rule b made from a, changed by any `with:` block
USE_RE = re.compile(r"^(\s*)use\s+rule\s+([A-Za-z_]\w*)\s+(from\s+[A-Za-z_]\w*\s+)?as\s+([A-Za-z_]\w*)")


def rule_sources(project):
    """Every rule in the project's Snakefiles and .smk files: {name: {"file", "line", "code", "script"}}.

    "file" is relative to the project, "line" counts from 1, and "code" is the rule's block as written. "script" is
    (path, text, cut_short) for a rule whose `script:` names a file that exists, else None. A rule made with
    `use rule a as b` also has "base": a, if a is a rule in the project. A rule defined more than once (say on both
    sides of an `if`) keeps its first definition. Rules that only exist in a module (`use rule * from m`) aren't
    found."""
    project = Path(project).resolve()
    rules, bases = {}, {}
    for path in snakemake_files(project):
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [line.rstrip("\r") for line in text.split("\n")]    # as tokenize counts lines (not at form feeds)
        ends = BlockEnds(text, lines)
        i = 0
        while i < len(lines):
            m, use = RULE_RE.match(lines[i]), USE_RE.match(lines[i])
            if not (m or use):
                i += 1
                continue
            indent, name = (len(m.group(1)), m.group(3)) if m else (len(use.group(1)), use.group(4))
            end = ends.after(i, indent)
            code = "\n".join(lines[i:end])
            if name not in rules:
                rules[name] = {"file": _relative(path, project), "line": i + 1, "code": _dedent(lines[i:end], indent),
                               "script": _script(code, path.parent, project)}
                if use and not use.group(3):
                    bases[name] = use.group(2)
            i = end
    for name, base in bases.items():
        if base in rules and base != name:
            rules[name]["base"] = base
    for name in bases:                              # a script comes from the nearest rule up the chain that has one
        seen, r = {name}, name
        while not rules[name]["script"] and rules[r].get("base") and rules[r]["base"] not in seen:
            r = rules[r]["base"]
            seen.add(r)
            rules[name]["script"] = rules[r]["script"]
    return rules


class BlockEnds:
    """Where a rule's block ends. A rule runs until the next line of code indented no deeper than the `rule` line,
    as Python reads it: comments, the text of a multi-line string (a heredoc in `shell:`) and the rest of a bracket
    don't end it, wherever they start. Comment lines just before the next code at the rule's indent belong to what
    follows, not to the rule."""

    def __init__(self, text, lines):
        self.lines = lines
        self.code = []          # (row, col) of the first token of each statement, rows from 0
        self.complete = True
        starting = True         # the next code token starts a statement (not a continued line or a bracket's rest)
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.NEWLINE:
                    starting = True
                elif tok.type not in SKIP_TOKENS:
                    if starting:
                        self.code.append(tok.start)
                    starting = False
        except (tokenize.TokenError, IndentationError, SyntaxError):
            self.complete = False
        self.code = [(r - 1, c) for r, c in self.code]

    def after(self, i, indent):
        """The index just past the block starting at lines[i], whose first line is indented by `indent`."""
        end = next((r for r, c in self.code if r > i and c <= indent), None)
        if end is None:
            end = len(self.lines) if self.complete else block(self.lines, i, indent)
        while end > i + 1 and (not self.lines[end - 1].strip() or (
                self.lines[end - 1].lstrip().startswith("#")
                and len(self.lines[end - 1]) - len(self.lines[end - 1].lstrip()) <= indent)):
            end -= 1
        return end


SKIP_TOKENS = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
               tokenize.ENDMARKER}


def _relative(path, project):
    try:
        return str(path.relative_to(project))
    except ValueError:
        return str(path)


def _dedent(lines, indent):
    """A rule nested under an `if` keeps its own indentation relative to the `rule` line."""
    return "\n".join(line[indent:] if line[:indent].strip() == "" else line for line in lines)


def _script(code, folder, project):
    """The file a rule's `script:` names (relative to the Snakefile the rule is in, as Snakemake reads it)."""
    m = SCRIPT_RE.search(code)
    if not m or "{" in m.group(2):                 # a path built from wildcards or params can't be followed
        return None
    path = (folder / m.group(2)).resolve()
    if not path.is_file() or path.stat().st_size > MAX_SCRIPT_BYTES:
        return None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        shown = str(path.relative_to(project))
    except ValueError:                             # outside the project: as written, not the full path on this computer
        shown = m.group(2)
    return shown, "\n".join(lines[:MAX_SCRIPT_LINES]), len(lines) > MAX_SCRIPT_LINES


def match_rules(hotspots, sources):
    """For each station drawn, the rule it shows: its `rule:` if it has one, else the rule whose name it is,
    written as is or as the drafter writes it ("trim_reads" or "Trim reads"). Returns ({station key: (name, rule or
    None)}, [(station name, rule asked for)] for `rule:` keys that name no rule)."""
    by_name = dict(zip(sources, sources))
    for r in sources:                              # a rule's own name wins over another rule's pretty name
        by_name.setdefault(pretty(r), r)
    found, missing = {}, []
    for _, key, name, rule in hotspots:
        if key in found:
            continue
        name = str(name)
        if rule is not None:
            rule = str(rule)
            found[key] = (name, rule if rule in sources else None)
            if rule not in sources:
                missing.append((name, rule))
        else:
            found[key] = (name, by_name.get(name))
    return found, missing


def html_page(m, sources, title="slitherFlow map", theme=None):
    """The interactive page for a drawn map (a slitherflow.Map) and the rule code from `rule_sources`. With theme
    "light" or "dark" the page matches the map; otherwise it follows the viewer's setting, as an `auto` map does."""
    found, _ = match_rules(m.canvas.hotspots, sources)
    panels, ids = [], {}
    for name, rule in found.values():
        if rule and rule not in ids:
            ids[rule] = f"sf-rule-{len(ids)}"
            panels.append(f'<div hidden id="{ids[rule]}">{_panel(rule, sources)}</div>')
    groups = {}
    for (x0, y0, x1, y1), key, name, _ in m.canvas.hotspots:
        rule = found[key][1]
        if rule:
            groups.setdefault(key, (name, ids[rule], []))[2].append(
                f'<rect x="{x0 - HOTSPOT_PAD:.1f}" y="{y0 - HOTSPOT_PAD:.1f}" width="{x1 - x0 + 2 * HOTSPOT_PAD:.1f}" '
                f'height="{y1 - y0 + 2 * HOTSPOT_PAD:.1f}" rx="4"/>')
    hot = ['<g id="sf-hotspots">'] + [
        f'<g class="sf-hot" data-panel="{pid}" tabindex="0" role="button" aria-label="{escape(name)}: show its rule">'
        f'{"".join(rects)}</g>' for name, pid, rects in groups.values()] + ["</g>"]
    head, _, _ = m.svg.rpartition("</svg>")
    fill = {"TITLE": escape(str(title)), "SVG": head + "\n".join(hot) + "\n</svg>", "PANELS": "\n".join(panels),
            "THEME": f' class="{theme}"' if theme in ("light", "dark") else ""}
    return re.sub(r"__(TITLE|SVG|PANELS|THEME)__", lambda k: fill[k.group(1)], PAGE)    # one pass: nothing filled
                                                                                      # in is read again


def _panel(rule, sources):
    src = sources[rule]
    parts = [f'<div class="sf-head"><b>rule {escape(rule)}</b><span>{escape(src["file"])}:{src["line"]}</span></div>',
             f'<pre><code>{highlight(src["code"])}</code></pre>']
    seen = {rule}
    while src.get("base") and src["base"] not in seen:      # `use rule a as b`, perhaps a made from another
        seen.add(src["base"])
        base_name, src = src["base"], sources[src["base"]]
        parts += [f'<div class="sf-head"><b>made from rule {escape(base_name)}</b>'
                  f'<span>{escape(src["file"])}:{src["line"]}</span></div>',
                  f'<pre><code>{highlight(src["code"])}</code></pre>']
    src = sources[rule]
    if src.get("script"):
        path, text, cut = src["script"]
        parts += [f'<div class="sf-head"><b>script</b><span>{escape(path)}</span></div>',
                  f'<pre><code>{escape(text, quote=False)}</code></pre>']
        if cut:
            parts.append(f'<div class="sf-note">First {MAX_SCRIPT_LINES} lines only</div>')
    return "".join(parts)


TOKEN_RE = re.compile(
    r'(?P<comment>#[^\n]*)'
    r'|(?P<string>[rRfFbBuU]{0,2}(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'))'
    r'|^(?P<rule>\s*(?:rule|checkpoint|use\s+rule))\b'
    r'|^(?P<dindent>\s+)(?P<directive>[A-Za-z_]\w*)(?=\s*:)', re.M)


def highlight(code):
    """Snakemake code as HTML, with comments, strings, `rule` and directive names (`input:`, `shell:` ...) marked
    for colouring."""
    out, pos = [], 0
    for m in TOKEN_RE.finditer(code):
        out.append(escape(code[pos:m.start()], quote=False))
        if m.group("comment"):
            out.append(f'<span class="c">{escape(m.group(), quote=False)}</span>')
        elif m.group("string"):
            out.append(f'<span class="s">{escape(m.group(), quote=False)}</span>')
        elif m.group("rule"):
            out.append(f'<span class="k">{escape(m.group(), quote=False)}</span>')
        elif m.group("directive") in DIRECTIVES:
            out.append(escape(m.group("dindent")) + f'<span class="k">{m.group("directive")}</span>')
        else:
            out.append(escape(m.group(), quote=False))
        pos = m.end()
    out.append(escape(code[pos:], quote=False))
    return "".join(out)


PAGE = """<!doctype html>
<html lang="en"__THEME__>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root, :root.light { --bg: #ffffff; --ink: #1f2328; --muted: #59636e; --panel: #f6f8fa; --edge: #d1d9e0;
          --k: #8250df; --s: #0a3069; --c: #6e7781; --hover: rgba(9, 105, 218, 0.14); }
  @media (prefers-color-scheme: dark) {
    :root:not(.light) { --bg: #0d1117; --ink: #e6edf3; --muted: #9198a1; --panel: #151b23; --edge: #3d444d;
            --k: #d2a8ff; --s: #a5d6ff; --c: #9198a1; --hover: rgba(56, 139, 253, 0.28); }
  }
  :root.dark { --bg: #0d1117; --ink: #e6edf3; --muted: #9198a1; --panel: #151b23; --edge: #3d444d;
               --k: #d2a8ff; --s: #a5d6ff; --c: #9198a1; --hover: rgba(56, 139, 253, 0.28); }
  html, body { height: 100%; }
  body { margin: 0; display: flex; flex-direction: column; background: var(--bg); color: var(--ink);
         font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  #map { position: relative; flex: 1; min-height: 240px; overflow: hidden; touch-action: none; cursor: grab;
         user-select: none; -webkit-user-select: none; }
  #map.dragging { cursor: grabbing; }
  #map svg { display: block; width: 100%; height: 100%; }
  #zoom { position: absolute; top: 12px; right: 12px; display: flex; gap: 4px; }
  #zoom button { min-width: 32px; height: 32px; padding: 0 8px; border: 1px solid var(--edge); border-radius: 6px;
                 background: var(--panel); color: var(--ink); font: 600 15px system-ui, sans-serif; cursor: pointer; }
  #zoom button:hover { border-color: var(--k); }
  #zoom button:focus-visible { outline: 2px solid var(--k); }
  #hint { text-align: center; color: var(--muted); font-size: 13px; margin: 0; padding: 6px 12px 8px; }
  .sf-hot { cursor: pointer; outline: none; }
  .sf-hot rect { fill: transparent; }
  .sf-hot:hover rect, .sf-hot:focus rect, .sf-hot.on rect { fill: var(--hover); }
  .sf-hot:focus-visible rect { stroke: var(--k); stroke-width: 2; }
  #panel { position: fixed; z-index: 10; display: none; max-width: min(680px, calc(100vw - 24px));
           max-height: 70vh; overflow: auto; background: var(--panel); color: var(--ink);
           border: 1px solid var(--edge); border-radius: 8px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18);
           pointer-events: none; }
  #panel.pinned { border-color: var(--k); pointer-events: auto; }
  #panel:focus-visible { outline: 2px solid var(--k); }
  .sf-head { display: flex; justify-content: space-between; gap: 24px; padding: 8px 12px 0;
             font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; }
  .sf-head span { color: var(--muted); }
  .sf-note { padding: 0 12px 8px; color: var(--muted); font-size: 12px; }
  #panel pre { margin: 0; padding: 8px 12px 12px; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas,
               monospace; white-space: pre; }
  .k { color: var(--k); font-weight: 600; } .s { color: var(--s); } .c { color: var(--c); font-style: italic; }
</style>
</head>
<body>
<div id="map">
__SVG__
<div id="zoom">
  <button type="button" id="zoom-in" title="Zoom in (+)" aria-label="Zoom in">+</button>
  <button type="button" id="zoom-out" title="Zoom out (-)" aria-label="Zoom out">&minus;</button>
  <button type="button" id="zoom-fit" title="Show the whole map (0)" aria-label="Show the whole map">Fit</button>
</div>
</div>
<p id="hint">Point at a station to see its rule; click to keep it open (Esc to close). Zoom with the buttons, a pinch,
Ctrl or &#8984; + scroll, or a double-click; drag or scroll to move around.</p>
<div id="panel" role="region" aria-label="Rule code" tabindex="-1"></div>
__PANELS__
<script>
(() => {
  const panel = document.getElementById("panel");
  const pointers = new Map();                          // pointers down on the map (see the zoom code below)
  let pinned = null, shown = null;
  function show(g, x, y) {
    if (shown !== g) {
      panel.innerHTML = document.getElementById(g.dataset.panel).innerHTML;
      panel.scrollTop = 0;
      if (shown) shown.classList.remove("on");
      g.classList.add("on");
      shown = g;
    }
    panel.style.display = "block";
    place(x, y);
  }
  function place(x, y) {
    const w = panel.offsetWidth, h = panel.offsetHeight, pad = 12;
    let left = x + 16, top = y + 16;
    if (left + w + pad > innerWidth) left = Math.max(pad, x - w - 16);
    if (top + h + pad > innerHeight) top = y - h - 16 >= pad ? y - h - 16 : Math.max(pad, innerHeight - h - pad);
    panel.style.left = left + "px";
    panel.style.top = top + "px";
  }
  function hide() {
    panel.style.display = "none";
    panel.classList.remove("pinned");
    if (shown) shown.classList.remove("on");
    shown = pinned = null;
  }
  document.querySelectorAll(".sf-hot").forEach(g => {
    g.addEventListener("mouseenter", e => { if (!pinned && !pointers.size) show(g, e.clientX, e.clientY); });
    g.addEventListener("mousemove", e => { if (!pinned && !pointers.size) show(g, e.clientX, e.clientY); });
    g.addEventListener("mouseleave", () => { if (!pinned) hide(); });
    g.addEventListener("click", e => {
      e.stopPropagation();
      if (e.detail > 1) return;                        // the second click of a double-click
      if (pinned === g) { hide(); return; }
      pin(g, e.clientX, e.clientY);
    });
    g.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (pinned === g) { hide(); return; }
        const r = g.getBoundingClientRect();
        pin(g, r.right, r.top);
        panel.focus({preventScroll: true});    // so the arrow keys scroll a long rule
      }
    });
  });
  function pin(g, x, y) {
    pinned = null;
    show(g, x, y);
    pinned = g;
    panel.classList.add("pinned");
  }
  panel.addEventListener("click", e => e.stopPropagation());
  panel.addEventListener("keydown", e => {     // Tab from the panel carries on from its station
    if (e.key !== "Tab" || !pinned) return;
    const all = [...document.querySelectorAll(".sf-hot")], next = all[all.indexOf(pinned) + (e.shiftKey ? -1 : 1)];
    e.preventDefault();
    hide();
    if (next) next.focus();
  });
  document.addEventListener("click", () => {
    if (pinned && !String(getSelection())) hide();       // not when a drag to select code ended outside the panel
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && shown) {
      const back = pinned;
      hide();
      if (back) back.focus({preventScroll: true});
    }
  });

  // Zoom and pan, by changing the SVG's viewBox: the hover areas are in the map's own units, so they keep working
  const map = document.getElementById("map"), svg = map.querySelector("svg");
  const full = svg.viewBox.baseVal, whole = {x: full.x, y: full.y, w: full.width, h: full.height};
  const MAX_ZOOM = 8;
  let fit, vb;
  svg.removeAttribute("width");
  svg.removeAttribute("height");
  const back = svg.querySelector("rect");                // the map's background, to fill the space around it
  const paint = () => { if (back) map.style.background = getComputedStyle(back).fill; };
  paint();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);   // a `theme: auto` map
  function fitBox() {                                    // the whole map, widened to the window's shape
    const r = map.getBoundingClientRect(), aspect = Math.max(1, r.width) / Math.max(1, r.height);
    let w = whole.w, h = whole.h;
    if (w / h < aspect) w = h * aspect; else h = w / aspect;
    return {x: whole.x - (w - whole.w) / 2, y: whole.y - (h - whole.h) / 2, w, h};
  }
  function apply() {
    const z = fit.w / vb.w;
    vb.x = Math.min(Math.max(vb.x, fit.x), fit.x + fit.w - vb.w);    // keep some of the map in view
    vb.y = Math.min(Math.max(vb.y, fit.y), fit.y + fit.h - vb.h);
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    document.getElementById("zoom-out").disabled = z <= 1.001;
    document.getElementById("zoom-in").disabled = z >= MAX_ZOOM - 0.001;
  }
  function toMap(cx, cy) {
    const r = map.getBoundingClientRect();
    return {x: vb.x + (cx - r.left) / r.width * vb.w, y: vb.y + (cy - r.top) / r.height * vb.h};
  }
  function zoomAt(cx, cy, factor) {
    const p = toMap(cx, cy), w = Math.min(fit.w, Math.max(fit.w / MAX_ZOOM, vb.w / factor)), s = w / vb.w;
    vb = {x: p.x - (p.x - vb.x) * s, y: p.y - (p.y - vb.y) * s, w, h: vb.h * s};
    if (!pinned) hide();
    apply();
  }
  function zoomCentre(factor) {
    const r = map.getBoundingClientRect();
    zoomAt(r.left + r.width / 2, r.top + r.height / 2, factor);
  }
  function panBy(dx, dy) {                               // in screen pixels
    const r = map.getBoundingClientRect();
    vb.x -= dx * vb.w / r.width;
    vb.y -= dy * vb.h / r.height;
    apply();
  }
  function reset() { fit = fitBox(); vb = {...fit}; apply(); }
  reset();
  new ResizeObserver(() => {                             // keep the zoom and the centre
    const z = fit.w / vb.w, cx = vb.x + vb.w / 2, cy = vb.y + vb.h / 2;
    fit = fitBox();
    vb = {w: fit.w / z, h: fit.h / z};
    vb.x = cx - vb.w / 2;
    vb.y = cy - vb.h / 2;
    apply();
  }).observe(map);
  let gesture = 1;                                       // Safari sends a trackpad pinch as gesture events
  map.addEventListener("gesturestart", e => { e.preventDefault(); gesture = 1; });
  map.addEventListener("gesturechange", e => {
    e.preventDefault();
    zoomAt(e.clientX, e.clientY, e.scale / gesture);
    gesture = e.scale;
  });
  document.getElementById("zoom-in").addEventListener("click", e => { e.stopPropagation(); zoomCentre(1.5); });
  document.getElementById("zoom-out").addEventListener("click", e => { e.stopPropagation(); zoomCentre(1 / 1.5); });
  document.getElementById("zoom-fit").addEventListener("click", e => { e.stopPropagation(); reset(); });
  map.addEventListener("wheel", e => {
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? map.clientHeight : 1;
    if (e.ctrlKey || e.metaKey) {                        // a trackpad pinch arrives as ctrl + wheel
      const step = Math.max(-0.5, Math.min(0.5, -e.deltaY * unit * 0.01));   // a mouse notch: at most x1.65
      zoomAt(e.clientX, e.clientY, Math.exp(step));
    }
    else {
      if (!pinned) hide();
      panBy(-(e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * unit, -(e.shiftKey ? 0 : e.deltaY) * unit);
    }
  }, {passive: false});
  map.addEventListener("dblclick", e => {
    if (e.target.closest("#zoom")) return;
    e.preventDefault();
    zoomAt(e.clientX, e.clientY, e.shiftKey ? 1 / 2 : 2);
  });
  // Dragging with a mouse, a pen or one finger pans; two fingers pinch to zoom
  let dragged = false, pinch = null;
  map.addEventListener("pointerdown", e => {
    dragged = false;                                   // a touch drag isn't followed by a click to clear it
    if (e.target.closest("#zoom") || (e.pointerType === "mouse" && e.button !== 0)) return;
    pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    dragged = false;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = Math.hypot(a.x - b.x, a.y - b.y);
    }
  });
  map.addEventListener("pointermove", e => {
    const last = pointers.get(e.pointerId);
    if (!last) return;
    if (e.pointerType === "mouse" && !e.buttons) { lift(e); return; }   // released outside the map
    const now = {x: e.clientX, y: e.clientY};
    if (pointers.size === 1) {
      if (!dragged && Math.hypot(now.x - last.x, now.y - last.y) < 4) return;   // a click, so far
      if (!dragged) {
        dragged = true;
        map.classList.add("dragging");
        map.setPointerCapture(e.pointerId);
        if (!pinned) hide();
      }
      panBy(now.x - last.x, now.y - last.y);
    }
    pointers.set(e.pointerId, now);
    if (pointers.size === 2 && pinch) {
      const [a, b] = [...pointers.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
      dragged = true;
      zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, d / pinch);
      pinch = d;
    }
  });
  function lift(e) {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    if (!pointers.size) map.classList.remove("dragging");
    if (dragged) setTimeout(() => { dragged = false; }, 0);   // after the click that ends the drag, if any
  }
  map.addEventListener("pointerup", lift);
  map.addEventListener("pointercancel", lift);
  map.addEventListener("click", e => {                   // the click that ends a drag doesn't pin or close a panel
    if (dragged) { e.stopPropagation(); dragged = false; }
  }, true);
  document.addEventListener("keydown", e => {
    if (e.target.closest && e.target.closest("#panel") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "+" || e.key === "=") zoomCentre(1.5);
    else if (e.key === "-" || e.key === "_") zoomCentre(1 / 1.5);
    else if (e.key === "0") reset();
  });
  map.addEventListener("focusin", e => {                 // bring a station reached with Tab into view
    const g = e.target.closest && e.target.closest(".sf-hot");
    if (!g || !g.matches(":focus-visible")) return;      // not the focus a mouse press gives
    const b = g.getBBox();
    if (b.x < vb.x || b.y < vb.y || b.x + b.width > vb.x + vb.w || b.y + b.height > vb.y + vb.h) {
      vb.x = b.x + b.width / 2 - vb.w / 2;
      vb.y = b.y + b.height / 2 - vb.h / 2;
      apply();
    }
  });
})();
</script>
</body>
</html>
"""
