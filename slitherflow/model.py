"""Stage 1 of drawing: read a spec (the YAML, as a dict) into Station, Line and Terminus objects.

This is the only file that knows the spec's layout keys and their defaults, and the only one that reports mistakes in
it. Once a `Model` is made, every reference has been looked up: a branch's `start` *is* the Station it leaves, and nothing
later has to search by name. The spec itself is never changed.

    trunk     the steps every run goes through, drawn as pills spanning all the trunk lines
    line      a colored line with its own stations. Where it starts decides what kind it is:
                  "trunk"            a trunk line: runs along the trunk, then splits off to its own row
                  "input"            a side line leaving the input icon
                  a trunk Station    a side line leaving that station
                  a line's Station   a branch of that line
    terminus  the end station, where lines with `to: terminus` finish
"""
import sys

from .style import palette_colors


class Station:
    """A stop on the map. `line` is the Line it is on, or None for a trunk station."""

    def __init__(self, entry, line=None):
        self.name = _name(entry, "station")
        self.line = line
        self.tool = entry.get("tool") or ""
        self.optional = bool(entry.get("optional"))
        self.rule = entry.get("rule")
        self.outputs = entry.get("outputs") or []
        self.fixed_x = entry.get("x")               # pinned by the user: never moved
        self.gap = entry.get("gap") or 0
        self.fixed_label = entry.get("label")       # "above", "below" or None
        self.feeds = []                             # Stations on other lines this one also feeds
        # worked out by the layout
        self.x = self.y = None
        self.push = 0                               # extra room before it, so that lines can reach it
        self.label_above = None

    @property
    def subtitle(self):
        """The gray text under the name: the tool, plus "optional" for an optional step."""
        return " · ".join(t for t in (self.tool, "optional" if self.optional else "") if t)

    @property
    def row(self):
        return self.line.row if self.line else 0

    def __repr__(self):
        return f"Station({self.name!r})"


class Line:
    """A colored line. `start` and `end` say where it comes from and goes to (see the module docstring)."""

    def __init__(self, line_id, entry):
        self.id = line_id
        self.name = entry.get("name")
        self.color = entry.get("color")
        self.legend = entry.get("legend")
        self.optional = entry.get("optional")       # None = not said, so a branch takes its parent's
        self.row = entry.get("row")
        self.stations = [Station(st, self) for st in entry.get("stations") or []]
        self.start = None                           # "trunk", "input" or a Station
        self.end = None                             # "terminus", a Station, or None: stops at its last station
        # worked out by the layout
        self.trunk_y = None                         # trunk lines only: its y while on the trunk
        self.path = []                              # the points it runs through

    @property
    def parent(self):
        """The line a branch leaves; None for any other line."""
        return self.start.line if isinstance(self.start, Station) else None

    @property
    def joins(self):
        """The station on another line that this one ends in, or None."""
        return self.end if isinstance(self.end, Station) else None

    def __repr__(self):
        return f"Line({self.id!r})"


class Terminus:
    """The end station."""

    def __init__(self, entry):
        self.name = _name(entry, "terminus")
        self.sublabel = entry.get("sublabel", "")
        self.rule = entry.get("rule")
        self.row = entry.get("row") or 0
        self.fixed_x = entry.get("x")
        self.outputs = entry.get("outputs") or ([{"file": entry["file"]}] if entry.get("file") else [])
        # worked out by the layout
        self.x = self.y = self.width = self.half_height = None
        self.tracks = {}                            # Line -> x offset of the vertical track it takes into the pill


class Model:
    """Everything on one map. Exits with a message saying what to fix if the spec has a mistake in it."""

    def __init__(self, spec):
        self.title, self.subtitle = spec.get("title"), spec.get("subtitle")
        self.footnote = spec.get("footnote")
        self.width, self.height = spec.get("width"), spec.get("height")
        self.input = spec.get("input")
        self.terminus = Terminus(spec["terminus"]) if spec.get("terminus") else None

        trunk = spec.get("trunk") or {}
        self.trunk_stations = [Station(st) for st in trunk.get("stations") or []]
        self.trunk_labels_above = trunk.get("labels", "below") == "above"
        self.split_gap, self.branch_gap = trunk.get("split_gap"), trunk.get("branch_gap")

        entries = {line_id: entry or {} for line_id, entry in (spec.get("lines") or {}).items()}
        self.lines = [Line(line_id, entry) for line_id, entry in entries.items()]
        self._line_by_id = {line.id: line for line in self.lines}
        self._connect(entries, trunk.get("lines"))
        for station, entry in zip(self.trunk_stations, trunk.get("stations") or []):
            self._add_feeds(station, entry)
        self._color(palette_colors(spec.get("palette")))
        self._inherit()
        self._set_rows()

    @property
    def side_lines(self):
        """Lines leaving the input or a trunk station."""
        return [ln for ln in self.lines if ln.start != "trunk" and not ln.parent]

    def joining(self, station):
        return [ln for ln in self.lines if ln.end is station]

    def leaving(self, station):
        return [ln for ln in self.lines if ln.start is station]

    def feeding_stations(self):
        """Every station with `feeds:`, the trunk's first."""
        return [st for st in self.trunk_stations + [st for ln in self.lines for st in ln.stations] if st.feeds]

    # ---- looking up references -------------------------------------------------------------------------------------

    def _find(self, ref):
        """The station that {line: <id>, station: <name>} names, or None."""
        if not isinstance(ref, dict):
            return None
        if ref.get("line") in self._line_by_id:
            stations = self._line_by_id[ref["line"]].stations
        else:
            stations = self.trunk_stations if ref.get("line") == "trunk" else []
        return next((st for st in stations if st.name == str(ref.get("station"))), None)

    def _connect(self, entries, trunk_ids):
        for line_id in trunk_ids or []:
            if line_id not in entries:
                sys.exit(f"trunk.lines names '{line_id}', which is not under lines:")
        for line in self.lines:
            entry = entries[line.id]
            line.start = "trunk" if line.id in (trunk_ids or []) else self._start(line, entry.get("from", "trunk"))
            if line.start == "trunk" and trunk_ids and line.id not in trunk_ids:
                sys.exit(f"line '{line.id}' starts on the trunk but is not in trunk.lines: add it there, or give it a "
                         f"from:")
            line.end = self._end(line, entry.get("to"))
            for station, st_entry in zip(line.stations, entry.get("stations") or []):
                self._add_feeds(station, st_entry)
        if trunk_ids:
            self.trunk_lines = [self._line_by_id[line_id] for line_id in trunk_ids]
        else:
            self.trunk_lines = [ln for ln in self.lines if ln.start == "trunk"]

    def _start(self, line, start):
        if start in ("trunk", "input"):
            return start
        if isinstance(start, dict):
            if start.get("line") not in self._line_by_id or "station" not in start:
                sys.exit(f"line '{line.id}': from {start} must be {{line: <id>, station: <name>}} naming another line")
            station = self._find(start)
            if station is None:
                sys.exit(f"line '{line.id}': from {start} does not name a station on line '{start['line']}'")
            return station
        station = next((st for st in self.trunk_stations if st.name == str(start)), None)
        if station is None:
            sys.exit(f"line '{line.id}': from '{start}' is not 'trunk', 'input', a trunk station name "
                     f"or {{line: <id>, station: <name>}}")
        return station

    def _end(self, line, end):
        if end == "terminus":
            if not self.terminus:
                sys.exit(f"line '{line.id}' goes to the terminus, but the spec has no terminus:")
            return "terminus"
        if isinstance(end, dict):
            station = self._find(end)
            if station is None:
                sys.exit(f"line '{line.id}': to {end} does not name a station on another line")
            return station
        return None

    def _add_feeds(self, station, entry):
        for ref in entry.get("feeds") or []:
            target = self._find(ref)
            if target is None or target.line is None:
                sys.exit(f"station '{station.name}': feeds {ref} does not name a station on another line "
                         f"(use {{line: <id>, station: <name>}})")
            station.feeds.append(target)

    # ---- filling in what the spec leaves out -----------------------------------------------------------------------

    def _color(self, palette):
        """Lines take the palette's colors in turn. Branches are skipped: they share their parent's."""
        for k, line in enumerate(ln for ln in self.lines if not ln.parent):
            line.name = line.id if line.name is None else line.name
            line.color = line.color or palette[k % len(palette)]

    def _inherit(self):
        """Give each branch its parent's name, color and dashing, parents first, as a branch can leave another
        branch. `self.branches` keeps that order."""
        self.branches, waiting = [], [ln for ln in self.lines if ln.parent]
        while waiting:
            ready = [ln for ln in waiting if ln.parent not in waiting]
            if not ready:
                sys.exit(f"lines {', '.join(str(ln.id) for ln in waiting)} branch from each other in a loop")
            for line in ready:
                line.name = line.parent.name if line.name is None else line.name
                line.color = line.color or line.parent.color
                line.optional = line.parent.optional if line.optional is None else line.optional
            self.branches += ready
            waiting = [ln for ln in waiting if ln not in ready]

    def _set_rows(self):
        """Trunk lines without a row are spread evenly around row 0; other lines go on it. The trunk lines are then
        stacked by row, top first, so that they never cross where they split."""
        for k, line in enumerate(self.trunk_lines):
            if line.row is None:
                line.row = k - (len(self.trunk_lines) - 1) / 2
        self.trunk_lines = sorted(self.trunk_lines, key=lambda ln: ln.row)
        for line in self.lines:
            line.row = line.row or 0


def _name(entry, kind):
    if not isinstance(entry, dict) or entry.get("name") is None:
        sys.exit(f"every {kind} needs a name: {entry!r} has none")
    return str(entry["name"])
