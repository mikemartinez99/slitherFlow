"""The live page: the `--html` page with a layer on top that shows a Snakemake run as it goes.

    geo = geometry(m, sources)                       # where the stations and lines are, as plain JSON
    html = live_page(m, project, sources, geo)

The page asks the server for a run-state snapshot (see runstate.RunState.snapshot) at `state` twice a second and
draws from it: a ring round each station filling with the share of its rule's jobs done, the line from it to the
next station lighting up likewise, a token running along that line for each job that finishes, and a status box.

Its styles, script and help are the files in web/:

    live.css, box.html, help.html      the styles, the run's box, and what is added to the `?` help
    live.js                            the main script. The files below are put into it, where it names them
    counts.js                          a rule's counts, for the top of its panel
    details.js, tools.js               a station's Details; where the time goes, and the tuning report
    labels.js                          enlarging labels too small to read
    replay.js, filter.js               the replay's timeline; following one wildcard value
"""
import json
from pathlib import Path

from ..style import THEME_ROLES, THEMES


def _web(name):
    return (Path(__file__).parent / "web" / name).read_text(encoding="utf-8")


# The parts kept apart from live.js are ones the tests run on their own
LIVE_CSS = f"\n<style>\n{_web('live.css')}</style>\n"
LIVE_JS = f"\n<script>\n{_web('live.js')}</script>\n"
LIVE_BOX = "\n" + _web("box.html")
LIVE_HELP = _web("help.html")
COUNTS_JS = "\n" + _web("counts.js")
DETAILS_JS = "\n" + _web("details.js") + "\n" + _web("tools.js")
LABELS_JS = "\n" + _web("labels.js")
REPLAY_JS = "\n" + _web("replay.js")
FILTER_JS = "\n" + _web("filter.js")

THEME_HELP = """  <dt>Light or dark</dt><dd>The half-moon button switches the page between them, for this tab</dd>
"""
THEME_BUTTON = """  <button type="button" id="sf-theme" title="Light or dark" aria-label="Switch between light and dark">&#9680;</button>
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


def start_theme(spec, theme):
    """The theme the live page opens in: `--theme`, else the spec's `theme:`, else the viewer's own setting."""
    return theme or spec.get("theme") or "auto"


def live_page(m, project, sources, geo, theme=None):
    """The `--html` page for map `m`, with a hover area for every station, the live styles in <head> and the live
    layer before </body>. A map drawn with `theme: auto` gets a button to switch between light and dark, and opens
    in `theme` ("light", "dark", or the viewer's own setting)."""
    html = m.html(project, sources, every_station=True)     # a station with no code still shows its jobs
    data = json.dumps(geo).replace("<", "\\u003c")    # no "</script>" or "<!--" for the HTML parser to see
    script = LIVE_JS
    for name, part in (("COUNTS", COUNTS_JS.strip()), ("DETAILS", DETAILS_JS.strip()), ("LABELS", LABELS_JS.strip()),
                       ("GEO", data), ("REPLAY", REPLAY_JS.strip("\n")), ("FILTER", FILTER_JS.strip("\n"))):
        script = script.replace(f"__{name}__", part)
    for was, now in LIVE_WORDING:
        if html.count(was) != 1:
            raise RuntimeError(f"the --html page has changed: update LIVE_WORDING's {was[:40]!r}")
        html = html.replace(was, now)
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
    return head + LIVE_BOX + script + "</body>" + tail


def frozen_page(page, snap, taken):
    """The live page with snapshot `snap`, taken at `taken` (seconds since the epoch), built in: it draws that once
    and asks no server for anything, so it can be kept as a file."""
    data = json.dumps({"snap": snap, "taken": taken}).replace("<", "\\u003c")    # as for __GEO__
    top, sep, rest = page.partition("</head>")
    return f"{top}<script>window.sfFrozen = {data};</script>\n{sep}{rest}"
