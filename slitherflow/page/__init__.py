"""The interactive page (`--html`): the map, where pointing at a station shows the Snakemake rule behind it.

The page is one self-contained file (no scripts or fonts fetched from anywhere), so it can be emailed, attached to
a paper or put on a lab website. The rule code is copied in when the page is written: rebuild it after changing
the pipeline, and remember that whoever gets the file can read that code.

    sources.py     finds each rule's code in the project
    repo.py        links to the code on GitHub or GitLab
    highlight.py   colors the code
    page.html      the page itself: its styles and script, with __TITLE__, __SVG__, __PANELS__ and __THEME__ to fill in

`html_page` here puts them together.
"""
import re
from html import escape
from pathlib import Path

from ..draft import pretty
from .highlight import highlight, wrapped
from .repo import source_link                                            # noqa: F401
from .sources import MAX_SCRIPT_LINES, files_outside, rule_sources      # noqa: F401

HOTSPOT_PAD = 4                 # how far around a station and its label the hover area reaches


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
    template = Path(__file__).with_name("page.html").read_text(encoding="utf-8")
    return re.sub(r"__(TITLE|SVG|PANELS|THEME)__", lambda k: fill[k.group(1)], template)      # one pass: nothing
                                                                                          # filled in is read again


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
