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
  body { margin: 0; padding: 16px; background: var(--bg); color: var(--ink);
         font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  #map svg { display: block; max-width: 100%; height: auto; margin: 0 auto; }
  #hint { text-align: center; color: var(--muted); font-size: 13px; margin: 8px 0 0; }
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
</div>
<p id="hint">Point at a station to see its rule. Click to keep it open (Esc to close).</p>
<div id="panel" role="region" aria-label="Rule code" tabindex="-1"></div>
__PANELS__
<script>
(() => {
  const panel = document.getElementById("panel");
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
    g.addEventListener("mouseenter", e => { if (!pinned) show(g, e.clientX, e.clientY); });
    g.addEventListener("mousemove", e => { if (!pinned) place(e.clientX, e.clientY); });
    g.addEventListener("mouseleave", () => { if (!pinned) hide(); });
    g.addEventListener("click", e => {
      e.stopPropagation();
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
})();
</script>
</body>
</html>
"""
