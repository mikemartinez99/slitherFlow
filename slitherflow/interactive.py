"""The interactive HTML page: the map, where hovering over a station shows the Snakemake rule behind it.

The page is one self-contained file (no scripts or fonts fetched from anywhere), so it can be emailed, attached to
a paper or put on a lab website. The rule code is copied in when the page is written: rebuild it after changing
the pipeline, and remember that whoever gets the file can read that code.
"""
import io
import os
import re
import subprocess
import tokenize
from html import escape
from pathlib import Path, PurePosixPath
from urllib.parse import quote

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
    (path, text, cut_short) for a rule whose `script:` names a file that exists in the project, else None; a rule
    whose `script:` is a file outside the project has "script_outside": the path as written. A rule made with
    `use rule a as b` also has "base": a, if a is a rule in the project. A rule defined more than once (say on both
    sides of an `if`) keeps its first definition. Rules that only exist in a module (`use rule * from m`) aren't
    found, nor are rules in a file that links to one outside the project (see `files_outside`)."""
    project = Path(project).resolve()
    rules, bases = {}, {}
    linked = set(files_outside(project))
    for path in snakemake_files(project):
        if path in linked:
            continue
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
                script, outside = _script(code, path.parent, project)
                rules[name] = {"file": _relative(path, project), "line": i + 1, "code": _dedent(lines[i:end], indent),
                               "script": script}
                if outside:
                    rules[name]["script_outside"] = outside
                if use and not use.group(3):
                    bases[name] = use.group(2)
            i = end
    for name, base in bases.items():
        if base in rules and base != name:
            rules[name]["base"] = base
    for name in bases:                              # a script comes from the nearest rule up the chain that has one
        seen, r = {name}, name
        while not (rules[name]["script"] or rules[name].get("script_outside")) and rules[r].get("base") \
                and rules[r]["base"] not in seen:
            r = rules[r]["base"]
            seen.add(r)
            rules[name]["script"] = rules[r]["script"]
            if rules[r].get("script_outside"):
                rules[name]["script_outside"] = rules[r]["script_outside"]
    return rules


def files_outside(project):
    """The project's Snakefiles and .smk files that are links to files outside it (as the files they link to).
    `rule_sources` leaves their rules out, so a page sent to others holds only the pipeline's own files."""
    project = Path(project).resolve()
    return [path for path in snakemake_files(project) if not path.is_relative_to(project)]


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
        return path.relative_to(project).as_posix()
    except ValueError:
        return str(path)


def _dedent(lines, indent):
    """A rule nested under an `if` keeps its own indentation relative to the `rule` line."""
    return "\n".join(line[indent:] if line[:indent].strip() == "" else line for line in lines)


def _script(code, folder, project):
    """The file a rule's `script:` names (relative to the Snakefile the rule is in, as Snakemake reads it), as
    (script, outside): script is (path, text, cut_short) or None. A script outside the project is left out, so a
    page sent to others holds only the pipeline's own files; outside is then its path as written, else None."""
    m = SCRIPT_RE.search(code)
    if not m or "{" in m.group(2):                 # a path built from wildcards or params can't be followed
        return None, None
    path = (folder / m.group(2)).resolve()
    if not path.is_file():
        return None, None
    if not path.is_relative_to(project):
        return None, m.group(2)
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        return None, None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return (path.relative_to(project).as_posix(), "\n".join(lines[:MAX_SCRIPT_LINES]),
            len(lines) > MAX_SCRIPT_LINES), None


REPO_URL_RE = re.compile(r"^https?://[^\s\"'<>`@?#/]+(/[^\s\"'<>`@?#]*)?$")   # no user:password@, ?query or #part


def source_link(repo, project):
    """For a spec's `repo:` (the project's GitHub or GitLab address, or {url: ..., ref: ...}), a function giving the
    web address of a file and line shown on the page (None for a file outside the project); None without `repo:`.

    Without a `ref:` the links go to the commit the project is at, if that commit is on a branch you have pushed
    (so the lines match the code on the page), else to the repository's default branch. Raises ValueError for a
    `repo:` that isn't a web address, or a `ref:` that isn't a non-empty string."""
    if repo is None:
        return None
    url, ref = (repo.get("url"), repo.get("ref")) if isinstance(repo, dict) else (repo, None)
    if not isinstance(url, str) or not REPO_URL_RE.match(url.strip()) or re.search(r"/(tree|blob)/", url):
        raise ValueError(f"repo must be the web address of the pipeline's repository, such as "
                         f"https://github.com/me/pipeline (no user name or password, and not a page within it), "
                         f"not {url!r}")
    if ref is not None and (not isinstance(ref, str) or not ref.strip()):
        raise ValueError(f"repo's ref must be a branch, tag or commit, not {ref!r}")
    url = url.strip().rstrip("/")
    url = url[:-4] if url.endswith(".git") else url
    within = PurePosixPath(_git(project, "rev-parse", "--show-prefix") or "")   # the project may be a folder in it
    if ref is None:
        head = _git(project, "rev-parse", "HEAD")
        ref = head if head and _git(project, "branch", "-r", "--contains", head) else "HEAD"
    ref = ref.strip()
    blob = f"{url}/-/blob/" if "gitlab" in url.split("/")[2].lower() else f"{url}/blob/"

    def link(file, line=None):
        if Path(file).is_absolute() or file.startswith(".."):
            return None
        return blob + quote(f"{ref}/{within / file}") + (f"#L{line}" if line else "")
    return link


def _git(folder, *args):
    """A git command's output in `folder`, or None if it isn't a repository (or git isn't installed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}   # as set in a git hook
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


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


def html_page(m, sources, title="slitherFlow map", theme=None, link=None, every_station=False):
    """The interactive page for a drawn map (a slitherflow.Map) and the rule code from `rule_sources`. With theme
    "light" or "dark" the page matches the map; otherwise it follows the viewer's setting, as an `auto` map does.
    `link` (from `source_link`) turns each file:line into a link to the repository. With `every_station` (for the
    live map), a station with no code also gets a hover area, for its `rule:` or else its name, and a panel holding
    only the rule's name."""
    found, _ = match_rules(m.canvas.hotspots, sources)
    panels, ids = [], {}

    def rule_of(key, wanted, name):
        rule = found[key][1]
        if rule or not every_station:
            return rule
        return str(wanted) if wanted is not None else str(name)

    for box, key, name, wanted in m.canvas.hotspots:
        rule = rule_of(key, wanted, name)
        if rule and rule not in ids:
            ids[rule] = f"sf-rule-{len(ids)}"
            inner = _panel(rule, sources, link) if rule in sources else \
                f'<div class="sf-head"><span>rule {escape(rule)}</span></div>'
            panels.append(f'<div hidden id="{ids[rule]}">{inner}</div>')
    groups = {}
    for box, key, name, wanted in m.canvas.hotspots:
        rule = rule_of(key, wanted, name)
        if rule:
            groups.setdefault(key, (name, ids[rule], rule, []))[3].append(
                tuple(v + d for v, d in zip(box, (-HOTSPOT_PAD, -HOTSPOT_PAD, HOTSPOT_PAD, HOTSPOT_PAD))))
    hot = ['<g id="sf-hotspots">'] + [
        f'<g class="sf-hot" data-panel="{pid}" data-rule="{escape(rule)}" tabindex="0" role="button" '
        f'aria-label="{escape(str(name))}: show its {"rule" if rule in sources else "jobs"}">'
        f'{_glow(boxes)}{"".join(_rect(b) for b in boxes)}</g>'
        for name, pid, rule, boxes in groups.values()] + ["</g>"]
    head, _, _ = m.svg.rpartition("</svg>")
    fill = {"TITLE": escape(str(title)), "SVG": head + "\n".join(hot) + "\n</svg>", "PANELS": "\n".join(panels),
            "THEME": f' class="{theme}"' if theme in ("light", "dark") else ""}
    return re.sub(r"__(TITLE|SVG|PANELS|THEME)__", lambda k: fill[k.group(1)], PAGE)    # one pass: nothing filled
                                                                                      # in is read again


def _rect(box, attrs=' rx="4"'):
    x0, y0, x1, y1 = box
    return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}"{attrs}/>'


def _glow(boxes):
    """The highlight for a hover area: one rounded box around the station and its label. The boxes that catch the
    pointer overlap, so tinting them instead would darken where they do."""
    return _rect((min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                  max(b[3] for b in boxes)), ' rx="6" class="sf-glow"')


def _where(file, line, link):
    """A rule's file:line (or a script's file), as a link to the repository if there is one."""
    shown = escape(file) + (f":{line}" if line else "")
    url = link(file, line) if link else None
    if not url:
        return f"<span>{shown}</span>"
    return f'<a href="{escape(url)}" target="_blank" rel="noopener" title="Open in the repository">{shown}</a>'


def _panel(rule, sources, link=None):
    src = sources[rule]
    parts = [f'<div class="sf-head">{_where(src["file"], src["line"], link)}</div>',      # the code names the rule
             f'<pre><code>{wrapped(highlight(src["code"]))}</code></pre>']
    seen = {rule}
    while src.get("base") and src["base"] not in seen:      # `use rule a as b`, perhaps a made from another
        seen.add(src["base"])
        base_name, src = src["base"], sources[src["base"]]
        parts += [f'<div class="sf-head"><b>made from rule {escape(base_name)}</b>'
                  f'{_where(src["file"], src["line"], link)}</div>',
                  f'<pre><code>{wrapped(highlight(src["code"]))}</code></pre>']
    src = sources[rule]
    if src.get("script"):
        path, text, cut = src["script"]
        parts += [f'<div class="sf-head"><b>script</b>{_where(path, None, link)}</div>',
                  f'<pre><code>{wrapped(escape(text, quote=False))}</code></pre>']
        if cut:
            parts.append(f'<div class="sf-note">First {MAX_SCRIPT_LINES} lines only</div>')
    return "".join(parts)


TOKEN_RE = re.compile(
    r'(?P<comment>#[^\n]*)'
    r'|(?P<string>[rRfFbBuU]{0,2}(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'))'
    r'|^(?P<rule>\s*(?:rule|checkpoint|use\s+rule))\b'
    r'|^(?P<dindent>\s+)(?P<directive>[A-Za-z_]\w*)(?=\s*:)', re.M)


SPAN_RE = re.compile(r'<span class="(\w+)">|</span>')


def wrapped(code_html):
    """Code (as HTML from `highlight`) laid out to wrap: each line is a block whose wrapped part is indented past
    the line's own indent. The leading spaces and the line breaks are kept, hidden, so copying the code gives it
    back exactly as written. A highlight that runs over several lines (a multi-line string) is closed at the end
    of each line and opened again on the next."""
    out, open_cls = [], None
    lines = code_html.split("\n")
    for k, line in enumerate(lines):
        reopen = f'<span class="{open_cls}">' if open_cls else ""
        indent = len(line) - len(line.lstrip(" "))     # in a multi-line string too: the spaces are text either way
        for m in SPAN_RE.finditer(line):
            open_cls = m.group(1)                   # None after a </span>; highlight's spans don't nest
        body = (f'<span class="sf-ind">{" " * indent}</span>' if indent else "") + reopen + line[indent:] + \
            ("</span>" if open_cls else "") + ('<span class="sf-ind">\n</span>' if k < len(lines) - 1 else "")
        out.append(f'<span class="sf-ln" style="--i:{indent}ch">{body}</span>')
    return "".join(out)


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
  kbd { font: 600 11.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; padding: 1px 5px;
        border: 1px solid var(--edge); border-radius: 4px; background: var(--panel); }
  #help { position: absolute; top: 52px; right: 12px; z-index: 5; display: none; max-width: min(380px, calc(100% - 24px));
          padding: 10px 14px; background: var(--panel); color: var(--ink); border: 1px solid var(--edge);
          border-radius: 8px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18); font-size: 13px; cursor: auto;
          user-select: text; -webkit-user-select: text; }
  #help.open { display: block; }
  #help dl { display: grid; grid-template-columns: auto 1fr; gap: 5px 14px; margin: 0; }
  #help dt { font-weight: 600; }
  #help dd { margin: 0; color: var(--muted); }
  @media print {
    html, body { height: auto; }
    #zoom, #hint, #help, #panel { display: none !important; }
    #map { flex: none; overflow: visible; }
    #map svg { height: auto; max-height: 100vh; }      /* a tall map shrinks to fit one page */
    .sf-glow { display: none; }
  }
  .sf-hot { cursor: pointer; outline: none; }
  .sf-hot rect { fill: transparent; }
  .sf-hot .sf-glow { pointer-events: none; }
  .sf-hot:hover .sf-glow, .sf-hot:focus .sf-glow, .sf-hot.on .sf-glow { fill: var(--hover); }
  .sf-hot:focus-visible .sf-glow { stroke: var(--k); stroke-width: 2; }
  #panel { position: fixed; z-index: 10; display: none; width: max-content; max-width: min(680px, calc(100vw - 24px));
           max-height: 70vh; overflow: auto; background: var(--panel); color: var(--ink);
           border: 1px solid var(--edge); border-radius: 8px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18);
           pointer-events: none; }
  #panel.pinned { border-color: var(--k); pointer-events: auto; }
  #panel:focus-visible { outline: 2px solid var(--k); }
  .sf-head { display: flex; justify-content: space-between; gap: 24px; padding: 8px 12px 0;
             font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; }
  .sf-head span, .sf-head a { color: var(--muted); }
  .sf-head a:hover { color: var(--k); }
  #panel-tools { display: none; position: sticky; top: 0; left: 0; z-index: 1; justify-content: flex-end; gap: 6px;
                 padding: 6px 8px; background: var(--panel); border-bottom: 1px solid var(--edge); }
  #panel.pinned #panel-tools { display: flex; }
  #panel-tools button { height: 26px; padding: 0 10px; border: 1px solid var(--edge); border-radius: 6px;
                        background: var(--bg); color: var(--ink); font: 500 12.5px system-ui, sans-serif;
                        cursor: pointer; }
  #panel-tools button:hover { border-color: var(--k); }
  #panel-tools button:focus-visible { outline: 2px solid var(--k); }
  #panel-close { font-size: 16px !important; line-height: 1; }
  .sf-note { padding: 0 12px 8px; color: var(--muted); font-size: 12px; }
  #panel pre { margin: 0; padding: 8px 12px 12px; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas,
               monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
  #panel pre .sf-ln { display: block; min-height: 1.5em; padding-left: calc(var(--i) + 4ch); text-indent: -4ch; }
  #panel pre .sf-ind { display: none; }     /* the indent is drawn by the padding, so a long word can start there */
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
  <button type="button" id="help-button" title="Controls (?)" aria-label="Controls" aria-expanded="false"
          aria-controls="help">?</button>
</div>
<div id="help" role="dialog" aria-label="Controls">
<dl>
  <dt>See a step's code</dt><dd>Point at or tap its station. Click to keep it open; <kbd>Esc</kbd> or &times; closes it</dd>
  <dt>Zoom</dt><dd><kbd>+</kbd> <kbd>&minus;</kbd>, a pinch, Ctrl or &#8984; + scroll, or a double-click
                   (Shift + double-click zooms out)</dd>
  <dt>Move around</dt><dd>Drag, scroll, or the arrow keys</dd>
  <dt>Whole map</dt><dd>Fit, or <kbd>0</kbd></dd>
  <dt>Keyboard</dt><dd><kbd>Tab</kbd> goes from station to station; <kbd>Enter</kbd> opens one</dd>
  <dt>Share a step</dt><dd>Copy link, in a step's open code</dd>
</dl>
</div>
</div>
<p id="hint">Point at a station to see its code; click it to keep the code open. More controls: <kbd>?</kbd></p>
<div id="panel" role="region" aria-label="Rule code" tabindex="-1">
<div id="panel-tools">
  <button type="button" id="panel-copy" title="Copy the rule's code">Copy code</button>
  <button type="button" id="panel-link" title="Copy a link that opens the map at this step">Copy link</button>
  <button type="button" id="panel-close" title="Close (Esc)" aria-label="Close">&times;</button>
</div>
<div id="panel-body"></div>
</div>
__PANELS__
<script>
(() => {
  const panel = document.getElementById("panel"), body = document.getElementById("panel-body");
  const pointers = new Map();                          // pointers down on the map (see the zoom code below)
  let pinned = null, shown = null;
  function show(g, x, y) {
    if (shown !== g) {
      body.innerHTML = document.getElementById(g.dataset.panel).innerHTML;
      panel.scrollTop = 0;
      if (shown) shown.classList.remove("on");
      g.classList.add("on");
      shown = g;
    }
    panel.style.display = "block";
    place(x, y, g.getBoundingClientRect());
  }
  function place(x, y, box) {                          // beside (x, y), or else beside the station's box
    const w = panel.offsetWidth, h = panel.offsetHeight, pad = 12;
    let left = x + 16, top = y + 16;
    if (left + w + pad > innerWidth) left = box.left - w - 16;
    if (left < pad) {                                  // no room on either side (a phone): below or above the station
      left = Math.max(pad, Math.min(box.left, innerWidth - w - pad));
      top = box.bottom + 8 + h + pad <= innerHeight ? box.bottom + 8
          : box.top - 8 - h >= pad ? box.top - 8 - h : Math.max(pad, innerHeight - h - pad);
    }
    else if (top + h + pad > innerHeight) top = y - h - 16 >= pad ? y - h - 16 : Math.max(pad, innerHeight - h - pad);
    panel.style.left = left + "px";
    panel.style.top = top + "px";
  }
  function hide() {
    panel.style.display = "none";
    panel.classList.remove("pinned");
    if (shown) shown.classList.remove("on");
    if (pinned && location.hash.startsWith("#rule=")) address("");
    shown = pinned = null;
  }
  function address(hash) {                             // the page's address names the open step, to share
    try { history.replaceState(null, "", hash || location.pathname + location.search); } catch (e) {}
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
      if (e.key === "Tab" && !e.shiftKey && pinned === g) {     // on into its panel's buttons, however it was pinned
        e.preventDefault();
        panel.querySelector("button").focus();
      }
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
    toggleHelp(false);
    pinned = null;
    panel.classList.add("pinned");                     // first, so the panel is placed at its pinned size
    show(g, x, y);
    pinned = g;
    address("#rule=" + encodeURIComponent(g.dataset.rule));
  }
  panel.addEventListener("click", e => e.stopPropagation());
  panel.addEventListener("copy", e => {        // copying selected code keeps its hidden indents and line breaks
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const range = sel.getRangeAt(0).cloneRange();
    if (!body.contains(range.commonAncestorContainer)) return;
    const node = range.startContainer, first = (node.nodeType === 1 ? node : node.parentElement).closest(".sf-ln");
    if (first) {                               // from the start of a line's text: take its indent as well
      const before = document.createRange();
      before.setStart(first, 0);
      before.setEnd(node, range.startOffset);
      if (!before.toString().trim()) range.setStart(first, 0);
    }
    const box = document.createElement("div"); // laid out unwrapped, with the indents and line breaks showing
    box.style.cssText = "position: fixed; left: -9999px; top: 0; white-space: pre-wrap";
    box.appendChild(range.cloneContents());
    box.querySelectorAll(".sf-ln, .sf-ind").forEach(s => { s.style.display = "inline"; });
    document.body.appendChild(box);
    const text = box.innerText;
    box.remove();
    e.clipboardData.setData("text/plain", text);
    e.preventDefault();
  });
  panel.addEventListener("keydown", e => {     // Tab goes through the panel's buttons and links, then on from its station
    if (e.key !== "Tab" || !pinned) return;
    const items = [...panel.querySelectorAll("button, a[href]")], i = items.indexOf(document.activeElement);
    if (i >= 0 && items[i + (e.shiftKey ? -1 : 1)]) return;
    e.preventDefault();
    if (e.shiftKey) { pinned.focus({preventScroll: true}); return; }   // back to its station, still open
    if (i < 0 && items.length) { items[0].focus(); return; }
    const all = [...document.querySelectorAll(".sf-hot")], next = all[all.indexOf(pinned) + (e.shiftKey ? -1 : 1)];
    e.preventDefault();
    hide();
    if (next) next.focus();
  });
  function closePanel() {
    const back = pinned;
    hide();
    if (back) back.focus({preventScroll: true});
  }
  document.getElementById("panel-close").addEventListener("click", closePanel);
  function copy(text, button) {
    const label = button.dataset.label || (button.dataset.label = button.textContent);
    const done = ok => {
      button.textContent = ok ? "Copied" : "Copy failed";
      clearTimeout(button.timer);
      button.timer = setTimeout(() => { button.textContent = label; }, 1500);
    };
    const fallback = () => {                           // pages opened from a file may not get the clipboard API
      const t = document.createElement("textarea");
      t.value = text;
      t.setAttribute("readonly", "");
      t.style.cssText = "position: fixed; top: 0; left: 0; opacity: 0";
      document.body.appendChild(t);
      t.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) {}
      t.remove();
      button.focus({preventScroll: true});
      return ok;
    };
    if (navigator.clipboard && window.isSecureContext)
      navigator.clipboard.writeText(text).then(() => done(true), () => done(fallback()));
    else done(fallback());
  }
  document.getElementById("panel-copy").addEventListener("click", e => {
    const code = body.querySelector("pre");
    if (code) copy(code.textContent, e.currentTarget);
  });
  document.getElementById("panel-link").addEventListener("click", e => {
    if (pinned) copy(location.href.split("#")[0] + "#rule=" + encodeURIComponent(pinned.dataset.rule), e.currentTarget);
  });
  document.addEventListener("click", () => {
    if (pinned && !String(getSelection())) hide();       // not when a drag to select code ended outside the panel
  });
  const help = document.getElementById("help"), helpButton = document.getElementById("help-button");
  let helpFrom = null;                         // where the keyboard was when the help was opened
  function toggleHelp(open = !help.classList.contains("open")) {
    if (open && !help.classList.contains("open")) helpFrom = document.activeElement;
    help.classList.toggle("open", open);
    helpButton.setAttribute("aria-expanded", open);
  }
  helpButton.addEventListener("click", e => { e.stopPropagation(); toggleHelp(); });
  help.addEventListener("click", e => e.stopPropagation());
  help.addEventListener("pointerdown", e => e.stopPropagation());     // selecting its text doesn't pan the map
  document.addEventListener("click", () => toggleHelp(false));
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && help.classList.contains("open")) {
      toggleHelp(false);
      (helpFrom && helpFrom !== document.body ? helpFrom : helpButton).focus({preventScroll: true});
    }
    else if (e.key === "Escape" && shown) closePanel();
  });

  // Zoom and pan, by changing the SVG's viewBox: the hover areas are in the map's own units, so they keep working
  const map = document.getElementById("map"), svg = map.querySelector("svg");
  const full = svg.viewBox.baseVal, whole = {x: full.x, y: full.y, w: full.width, h: full.height};
  const MAX_ZOOM = 8, MAX_SCALE = 3;      // zoom in up to 8x the whole map, or more if needed for 3 px per map unit
  const READABLE = 0.4, START_SCALE = 0.8;   // a first view below 0.4 px per unit is too small to read (see start)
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
    document.getElementById("zoom-in").disabled = vb.w <= narrowest() * 1.001;
  }
  function toMap(cx, cy) {
    const r = map.getBoundingClientRect();
    return {x: vb.x + (cx - r.left) / r.width * vb.w, y: vb.y + (cy - r.top) / r.height * vb.h};
  }
  function zoomAt(cx, cy, factor) {
    const least = Math.min(narrowest(), vb.w);            // (after a resize vb.w may already be under the cap)
    const p = toMap(cx, cy), w = Math.min(fit.w, Math.max(least, vb.w / factor)), s = w / vb.w;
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
  // Momentum: a drag or a pinch still moving when it ends glides on, slowing down, unless the viewer asks for
  // less motion. Anything else the viewer does stops it.
  // speed falls to 1/e in 250 ms for a pan, 125 ms for a zoom (drifting scale is the more unsettling)
  const calm = matchMedia("(prefers-reduced-motion: reduce)"), FRICTION = 0.004, ZOOM_FRICTION = 0.008;
  let glide = null;
  function stopGlide() { if (glide) cancelAnimationFrame(glide); glide = null; }
  function startGlide(pan, vx, vy, cx, cy) {             // pan: px/ms; zoom: log of the scale per ms, at (cx, cy)
    stopGlide();
    if (calm.matches) return;
    let last = performance.now();
    const step = now => {
      const dt = Math.min(now - last, 50), before = `${vb.x} ${vb.y} ${vb.w}`;
      last = now;
      if (pan) panBy(vx * dt, vy * dt); else zoomAt(cx, cy, Math.exp(vx * dt));
      const k = Math.exp(-(pan ? FRICTION : ZOOM_FRICTION) * dt);
      vx *= k; vy *= k;
      const moving = pan ? Math.hypot(vx, vy) > 0.02 : Math.abs(vx) > 0.00005;
      glide = moving && `${vb.x} ${vb.y} ${vb.w}` !== before ? requestAnimationFrame(step) : null;  // or at an edge
    };
    glide = requestAnimationFrame(step);
  }
  function rate(track, now) {                            // the change per ms over the last 100 ms, if still moving
    const recent = track.filter(p => now - p.t < 100);
    if (recent.length < 2 || now - recent[recent.length - 1].t > 50) return null;
    const a = recent[0], b = recent[recent.length - 1], dt = Math.max(b.t - a.t, 1);
    return {x: (b.x - a.x) / dt, y: (b.y - a.y) / dt};
  }
  function narrowest() {                                 // the viewBox width at the closest zoom
    return Math.min(fit.w / MAX_ZOOM, map.clientWidth / MAX_SCALE);
  }
  function reset() { fit = fitBox(); vb = {...fit}; apply(); }
  function view(scale, x, y) {                           // show the map at `scale` px per unit, from (x, y)
    vb = {w: map.clientWidth / scale, h: map.clientHeight / scale, x, y};
    apply();
  }
  function start() {
    // On a small screen the whole of a wide map is too small to read: start at the left end instead, as tall as
    // the screen allows (and no bigger than START_SCALE), and leave Fit to show the whole map
    reset();
    const scale = map.clientWidth / fit.w;
    if (scale >= READABLE || map.clientWidth >= 700) return;   // a desktop window starts with the whole map
    const to = Math.min(START_SCALE, Math.max(map.clientWidth / whole.w, map.clientHeight / whole.h));
    if (to <= scale * 1.2) return;
    const w = map.clientWidth / to, h = map.clientHeight / to;
    view(to, w < whole.w ? whole.x : whole.x + (whole.w - w) / 2, h < whole.h ? whole.y : whole.y + (whole.h - h) / 2);
  }
  function openLinked() {                                // a page address ending #rule=<rule> opens at that step
    const m = location.hash.match(/^#rule=(.+)$/);
    let want = null;
    try { want = m && decodeURIComponent(m[1]); } catch (e) { return false; }
    const g = want && [...document.querySelectorAll(".sf-hot")].find(h => h.dataset.rule === want);
    if (!g || !map.clientWidth) return false;
    const b = g.getBBox(), scale = Math.max(map.clientWidth / fit.w, Math.min(1, map.clientWidth / 600));
    const w = map.clientWidth / scale, h = map.clientHeight / scale;
    const narrow = map.clientWidth < 700;                // the panel opens to the right, or on a phone below
    view(scale, b.x + b.width / 2 - w * (narrow ? 0.5 : 0.25), b.y + b.height / 2 - h * (narrow ? 0.15 : 0.4));
    const r = g.getBoundingClientRect();
    pin(g, r.right, r.top);
    return true;
  }
  reset();
  if (!openLinked()) start();
  addEventListener("hashchange", () => { if (!openLinked() && pinned && location.hash.startsWith("#rule=")) hide(); });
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
  document.getElementById("zoom-in").addEventListener("click", e => { e.stopPropagation(); stopGlide(); zoomCentre(1.5); });
  document.getElementById("zoom-out").addEventListener("click", e => { e.stopPropagation(); stopGlide(); zoomCentre(1 / 1.5); });
  document.getElementById("zoom-fit").addEventListener("click", e => { e.stopPropagation(); stopGlide(); reset(); });
  let wheelZoom = [], wheelEnd = null;
  map.addEventListener("wheel", e => {
    if (e.target.closest("#help")) return;
    e.preventDefault();
    stopGlide();
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? map.clientHeight : 1;
    if (e.ctrlKey || e.metaKey) {                        // a trackpad pinch arrives as ctrl + wheel
      const step = Math.max(-0.5, Math.min(0.5, -e.deltaY * unit * 0.01));   // a mouse notch: at most x1.65
      zoomAt(e.clientX, e.clientY, Math.exp(step));
      const now = performance.now();                     // a pinch that stops while still moving glides on
      wheelZoom = wheelZoom.filter(p => now - p.t < 100);
      wheelZoom.push({t: now, x: (wheelZoom.length ? wheelZoom[wheelZoom.length - 1].x : 0) + step, y: 0});
      clearTimeout(wheelEnd);
      const cx = e.clientX, cy = e.clientY;
      if (e.deltaMode === 0 && wheelZoom.length > 2)      // a trackpad, not a mouse's notches
        wheelEnd = setTimeout(() => {
          const v = rate(wheelZoom, performance.now() - 40);
          wheelZoom = [];
          if (v) startGlide(false, v.x * 0.3, 0, cx, cy);
        }, 40);
    }
    else {
      if (!pinned) hide();
      panBy(-(e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * unit, -(e.shiftKey ? 0 : e.deltaY) * unit);
    }
  }, {passive: false});
  map.addEventListener("dblclick", e => {
    if (e.target.closest("#zoom, #help")) return;
    e.preventDefault();
    stopGlide();
    zoomAt(e.clientX, e.clientY, e.shiftKey ? 1 / 2 : 2);
  });
  // Dragging with a mouse, a pen or one finger pans; two fingers pinch to zoom
  let dragged = false, pinch = null, track = [], pinchTrack = [];
  map.addEventListener("pointerdown", e => {
    stopGlide();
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
      const t = performance.now();
      track = track.filter(p => t - p.t < 100);
      track.push({t, x: now.x, y: now.y});
    }
    pointers.set(e.pointerId, now);
    if (pointers.size === 2 && pinch) {
      const [a, b] = [...pointers.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
      dragged = true;
      zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, d / pinch);
      const t = performance.now();
      pinchTrack = pinchTrack.filter(p => t - p.t < 100);
      pinchTrack.push({t, x: Math.log(d), y: 0, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2});
      pinch = d;
    }
  });
  function lift(e) {
    const now = performance.now();
    if (pointers.has(e.pointerId) && e.type === "pointerup") {
      if (pointers.size === 1 && dragged && track.length) {
        const v = rate(track, now);
        if (v && Math.hypot(v.x, v.y) > 0.3) startGlide(true, v.x, v.y);
      } else if (pointers.size === 2 && pinchTrack.length) {
        const v = rate(pinchTrack, now), p = pinchTrack[pinchTrack.length - 1];
        if (v && Math.abs(v.x) > 0.0003) startGlide(false, v.x * 0.5, 0, p.cx, p.cy);
      }
    }
    if (pointers.size <= 2) pinchTrack = [];
    if (pointers.size <= 1) track = [];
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
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    stopGlide();
    if (e.key === "?") { toggleHelp(); return; }
    if (e.target.closest && e.target.closest("#panel, #help")) return;
    if (e.key === "+" || e.key === "=") zoomCentre(1.5);
    else if (e.key === "-" || e.key === "_") zoomCentre(1 / 1.5);
    else if (e.key === "0") reset();
    else if (e.key.startsWith("Arrow")) {
      const step = e.shiftKey ? 320 : 80, [dx, dy] = {ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1],
                                                       ArrowDown: [0, -1]}[e.key] || [0, 0];
      e.preventDefault();
      if (!pinned) hide();
      panBy(dx * step, dy * step);
    }
  });
  // Printing shows the whole map on the page, then the view comes back
  let beforePrint = null;
  addEventListener("beforeprint", () => {
    beforePrint = {...vb};
    svg.setAttribute("viewBox", `${whole.x} ${whole.y} ${whole.w} ${whole.h}`);
  });
  addEventListener("afterprint", () => { if (beforePrint) { vb = beforePrint; apply(); } });
  if (whole.w > whole.h) {                               // a wide map prints across the page
    const page = document.createElement("style");
    page.textContent = "@page { size: landscape; }";
    document.head.appendChild(page);
  }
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
