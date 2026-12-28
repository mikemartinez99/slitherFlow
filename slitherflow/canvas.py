"""SVG drawing primitives. The canvas also records what it drew where, for the overlap check."""
import math
from contextlib import contextmanager
from xml.sax.saxutils import escape

from .style import ICON_H, ICON_W, THEME_ROLES, THEMES, text_width


class Canvas:
    """Collects SVG elements and remembers what was drawn where, for extents and overlap checks.

    Colors that change with the theme are named by role ("background", "ink", "muted", "faint", "rule"; see
    style.THEMES) and looked up in the style. With auto_dark, each such color also gets a class
    (`fill-ink`, `stroke-background`, ...), which the dark-mode stylesheet in `document()` recolors."""

    def __init__(self, style, auto_dark=False):
        self.s = style
        self.auto_dark = auto_dark
        self.out = []
        self.texts, self.icons, self.lines, self.stations = [], [], [], []
        self.line_colors = []    # the color of each of `lines`, for the live map
        self.terminus = None      # desc of the terminus pill, if the map has one
        self.hotspots = []        # for the interactive page: (box, key unique to the station, its name, its `rule:`)
        self._hotspot = None      # the last three of those, for the station being drawn
        self.xmin = self.ymin = math.inf
        self.xmax = self.ymax = -math.inf

    def _extend(self, x0, y0, x1, y1):
        self.xmin, self.ymin = min(self.xmin, x0), min(self.ymin, y0)
        self.xmax, self.ymax = max(self.xmax, x1), max(self.ymax, y1)

    def themed(self, fill=None, stroke=None):
        """The class attribute for an element whose fill and/or stroke are theme roles: empty unless auto_dark."""
        if not self.auto_dark:
            return ""
        names = ([f"fill-{fill}"] if fill else []) + ([f"stroke-{stroke}"] if stroke else [])
        return f' class="{" ".join(names)}"'

    def document(self, width, height):
        """The finished SVG: a background, then everything drawn, in order."""
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
                f'width="{width:.0f}" height="{height:.0f}">']
        if self.auto_dark:
            dark = THEMES["dark"]
            rules = " ".join(f".fill-{r} {{ fill: {dark[r]} }} .stroke-{r} {{ stroke: {dark[r]} }}" for r in THEME_ROLES)
            head.append(f"<style>@media (prefers-color-scheme: dark) {{ {rules} }}</style>")
        head.append(f'<rect width="{width:.0f}" height="{height:.0f}" fill="{self.s["background"]}"'
                    f'{self.themed(fill="background")}/>')
        return "\n".join(head + self.out + ["</svg>"])

    def text(self, x, y, s, size=15, bold=False, fill="ink", anchor="middle", desc=None, track=True):
        """fill is a theme role (default "ink") or a fixed color."""
        if s is None or s == "":
            return
        s = str(s)
        w = text_width(s, size, bold)
        x0 = {"middle": x - w / 2, "start": x, "end": x - w}[anchor]
        box = (x0, y - size * 0.78, x0 + w, y + size * 0.22)
        if track:
            self.texts.append((box, desc or s))
            self._extend(*box)
            self._note_hotspot(box)
        role = fill if fill in THEME_ROLES else None
        color = self.s[role] if role else fill
        self.out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{self.s["font"]}" font-size="{size}" '
                        f'font-weight="{"700" if bold else "400"}" fill="{color}" '
                        f'text-anchor="{anchor}"{self.themed(fill=role)}>{escape(s)}</text>')

    def polyline(self, pts, color, desc, dashed=False, casing=False, radius=None, casing_skip=0, casing_pts=None):
        r = self.s["corner"] if radius is None else radius
        d = rounded_path(pts, r)
        lw = self.s["line_width"]
        cpts = casing_pts if casing_pts is not None else pts[casing_skip:]
        if casing and len(cpts) >= 2:  # a halo in the background color, so crossings read as a bridge
            self.out.append(f'<path d="{rounded_path(cpts, r)}" fill="none" stroke="{self.s["background"]}" '
                            f'stroke-width="{lw + 8}" stroke-linecap="round" stroke-linejoin="round"'
                            f'{self.themed(stroke="background")}/>')
        da = f' stroke-dasharray="{self.s["dash"]}"' if dashed else ""
        self.out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{lw}" '
                        f'stroke-linecap="round" stroke-linejoin="round"{da}/>')
        self.lines.append((pts, desc))
        self.line_colors.append(color)
        for x, y in pts:
            self._extend(x - lw, y - lw, x + lw, y + lw)

    def station(self, x, y, members, optional=False, desc=""):
        r = self.s["station_radius"]
        da = ' stroke-dasharray="4 3"' if optional else ""
        self.out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{self.s["background"]}" '
                        f'stroke="{self.s["ink"]}" stroke-width="3.2"{da}{self.themed("background", "ink")}/>')
        self.stations.append(((x - r, y - r, x + r, y + r), set(members), desc))
        self._note_hotspot((x - r, y - r, x + r, y + r))

    def pill(self, x, y1, y2, members, w=26, desc=""):
        """An upright pill, w wide, centered on x and running from y1 to y2 (plus w/2 of rounded end at each end)."""
        self._pill((x - w / 2, y1 - w / 2, x + w / 2, y2 + w / 2), w, True, members, desc)

    def pill_across(self, y, x1, x2, members, w=26, desc=""):
        """A pill lying on its side, for portrait maps: w tall, centered on y and running from x1 to x2."""
        self._pill((x1 - w / 2, y - w / 2, x2 + w / 2, y + w / 2), w, False, members, desc)

    def _pill(self, box, w, upright, members, desc):
        """The pill's box, and w, its thickness. Its thickness is written as given (e.g. "26"), its length to 0.1."""
        x0, y0, x1, y1 = box
        width, height = (f"{w}", f"{y1 - y0:.1f}") if upright else (f"{x1 - x0:.1f}", f"{w}")
        self.out.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{width}" height="{height}" '
                        f'rx="{w / 2}" fill="{self.s["background"]}" stroke="{self.s["ink"]}" stroke-width="3.2"'
                        f'{self.themed("background", "ink")}/>')
        self.stations.append((box, set(members), desc))
        self._extend(*box)
        self._note_hotspot(box)

    @contextmanager
    def hotspot(self, station):
        """Note the box of everything drawn inside this `with` block in `hotspots`, as part of `station`."""
        self._hotspot = (id(station), station.name, station.rule)
        yield
        self._hotspot = None

    def _note_hotspot(self, box):
        if self._hotspot:
            self.hotspots.append((box, *self._hotspot))

    def shift(self, dx, dy):
        """Move everything drawn so far by (dx, dy): wraps it in a translated group, and moves the recorded boxes,
        lines and extents to match, so the overlap check still lines up with the picture."""
        if not (dx or dy):
            return
        self.out = [f'<g transform="translate({dx:.3f},{dy:.3f})">', *self.out, "</g>"]

        def box(b):
            return (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
        self.texts = [(box(b), d) for b, d in self.texts]
        self.icons = [(box(b), d) for b, d in self.icons]
        self.stations = [(box(b), m, d) for b, m, d in self.stations]
        self.hotspots = [(box(b), *rest) for b, *rest in self.hotspots]
        self.lines = [([(x + dx, y + dy) for x, y in pts], d) for pts, d in self.lines]
        self.xmin, self.xmax, self.ymin, self.ymax = self.xmin + dx, self.xmax + dx, self.ymin + dy, self.ymax + dy

    def file_icon(self, cx, cy, tag, color, desc):
        w, h, f = ICON_W, ICON_H, 13
        x, y = cx - w / 2, cy - h / 2
        bg, ink = self.s["background"], self.s["ink"]
        self.out.append(f'<path d="M{x:.1f},{y:.1f} H{x + w - f:.1f} L{x + w:.1f},{y + f:.1f} V{y + h:.1f} H{x:.1f} Z" '
                        f'fill="{bg}" stroke="{ink}" stroke-width="2.2" stroke-linejoin="round"'
                        f'{self.themed("background", "ink")}/>')
        self.out.append(f'<path d="M{x + w - f:.1f},{y:.1f} V{y + f:.1f} H{x + w:.1f}" fill="none" stroke="{ink}" '
                        f'stroke-width="2.2" stroke-linejoin="round"{self.themed(stroke="ink")}/>')
        tag_w = max(w + 10, text_width(tag, 11, True) + 10)
        self.out.append(f'<rect x="{cx - tag_w / 2:.1f}" y="{cy - 2:.1f}" width="{tag_w:.1f}" height="18" rx="3" fill="{color}"/>')
        self.text(cx, cy + 12, tag, 11, True, "#ffffff", track=False)    # white on the colored tag, in any theme
        box = (cx - tag_w / 2, y, cx + tag_w / 2, y + h)
        self.icons.append((box, desc))
        self._extend(*box)

    def connector(self, x1, y1, x2, y2):
        self.out.append(f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" fill="none" stroke="{self.s["faint"]}" '
                        f'stroke-width="2" stroke-dasharray="2 4" stroke-linecap="round"{self.themed(stroke="faint")}/>')

    def rule(self, x1, x2, y):
        """The horizontal line above the legend."""
        self.out.append(f'<line x1="{x1}" y1="{y:.1f}" x2="{x2:.1f}" y2="{y:.1f}" stroke="{self.s["rule"]}" '
                        f'stroke-width="1.5"{self.themed(stroke="rule")}/>')

    def legend_line(self, x, y, color, optional=False):
        """A short piece of line in the legend."""
        da = f' stroke-dasharray="{self.s["dash"]}"' if optional else ""
        self.out.append(f'<line x1="{x}" y1="{y:.1f}" x2="{x + 46}" y2="{y:.1f}" stroke="{color}" '
                        f'stroke-width="{self.s["line_width"]}" stroke-linecap="round"{da}/>')

    def legend_station(self, cx, cy, optional=False):
        """The station symbol in the legend (dashed for "Optional step")."""
        da = ' stroke-dasharray="4 3"' if optional else ""
        self.out.append(f'<circle cx="{cx}" cy="{cy:.1f}" r="9" fill="{self.s["background"]}" stroke="{self.s["ink"]}" '
                        f'stroke-width="3"{da}{self.themed("background", "ink")}/>')


def rounded_path(pts, r):
    """SVG path through pts with every corner rounded (radius r, limited by segment lengths)."""
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[i + 1]
        l1, l2 = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        if l1 == 0 or l2 == 0:
            continue
        rr = min(r, l1 / 2, l2 / 2)
        ax, ay = x1 - (x1 - x0) / l1 * rr, y1 - (y1 - y0) / l1 * rr
        bx, by = x1 + (x2 - x1) / l2 * rr, y1 + (y2 - y1) / l2 * rr
        d += f" L{ax:.1f},{ay:.1f} Q{x1:.1f},{y1:.1f} {bx:.1f},{by:.1f}"
    d += f" L{pts[-1][0]:.1f},{pts[-1][1]:.1f}"
    return d


def trim_path(pts, a, b):
    """pts with length a cut off the start and length b off the end."""
    def cut(p, d):
        p = list(p)
        while len(p) > 1 and d > 0:
            (x0, y0), (x1, y1) = p[0], p[1]
            seg = math.hypot(x1 - x0, y1 - y0)
            if seg <= d:
                p.pop(0)
                d -= seg
            else:
                p[0] = (x0 + (x1 - x0) * d / seg, y0 + (y1 - y0) * d / seg)
                d = 0
        return p
    return cut(cut(pts, a)[::-1], b)[::-1]


def wrap_words(s, max_chars):
    words, lines, cur = str(s).split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def two_lines(label):
    """Split an output label over two lines at the space nearest the middle."""
    label = str(label)
    if "\n" in label:
        return label.split("\n")[:2]
    if len(label) <= 10 or " " not in label:
        return [label]
    mid = len(label) / 2
    cut = min((i for i, c in enumerate(label) if c == " "), key=lambda i: abs(i - mid))
    return [label[:cut], label[cut + 1:]]
