"""Where the stations and lines of a drawn map are, as plain JSON for the live page to draw a run on."""
import math

from ..page import match_rules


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
    {"lines": [{"pts": [[x, y], ...], "color"}], "width": line width, "corner": the radius of its bends,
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
    lines = [{"pts": [[round(x, 1), round(y, 1)] for x, y in pts], "color": color}
             for (pts, _), color in zip(cv.lines, cv.line_colors)]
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
    goes through the box, its point closest to the box's center)."""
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
