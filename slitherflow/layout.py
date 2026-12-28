"""Stage 2 of drawing: decide where everything goes. Nothing is drawn here.

`Layout(model, style)` runs these steps in order, and each uses what the ones before it worked out:

    place_rows           how far down the page the trunk is, and each trunk line's place in it
    place_trunk          the x of the trunk stations, and where the trunk splits into its lines
    place_lines          the x of every other station, and the start of each line's path
    place_terminus       the end station, and how each line comes into it
    finish_paths         the end of each line's path
    route_feeds          the `feeds:` connectors
    choose_label_sides   which side of its line each label goes on

The results are written onto the model: `station.x`, `station.y`, `station.label_above`, `line.path` and so on.
Lengths are SVG pixels. y grows downwards, so "above" means a smaller y, and row -1 is above row 0 (the trunk).

This class lays out landscape maps. portrait.PortraitLayout overrides the parts that differ on a portrait map.
"""
import sys
from dataclasses import dataclass

from .model import Line, Station
from .style import FEED_LANE, ICON_H, LABEL_OFFSET, TOOL_OFFSET, text_width

TRUNK_PILL = 13          # how far a trunk station's pill reaches past the outermost trunk lines
MAX_PASSES = 100         # give up moving stations out of the way after this many goes


@dataclass
class Feed:
    """A `feeds:` connector: an extra line from a station to one on another line."""
    source: Station
    target: Station
    path: list
    source_y: float       # the y it heads for as it leaves the source, and
    target_y: float       # the y it arrives from: they say which side of each station it is on

    @property
    def colored_like(self) -> Line:
        """It takes its source's color, or on the trunk, which has many, its target's."""
        return self.source.line or self.target.line

    @property
    def id(self):
        return f"feed '{self.source.name}' -> '{self.target.name}'"


def label_half_width(name, subtitle):
    return max(text_width(name, 15, True), text_width(subtitle, 12.5)) / 2


def label_side(station, above_by_default, met_from_above):
    """Whether a station's label goes above its line. The spec's `label:` wins. Otherwise it goes on the default side,
    unless a line or feed meets the station there. `met_from_above` has True or False for each one that does."""
    if station.fixed_label is not None:
        return station.fixed_label == "above"
    if above_by_default in met_from_above:
        return not above_by_default
    return above_by_default


def side_by_side(lines, alone):
    """{line: x offset} of the vertical tracks that `lines` take into the terminus: 12 apart, the first rightmost. A
    line on its own uses the offset `alone`."""
    if len(lines) == 1:
        return {lines[0]: alone}
    return {line: ((len(lines) - 1) / 2 - k) * 12 for k, line in enumerate(lines)}


class Layout:
    portrait = False

    def __init__(self, model, style):
        self.model, self.style = model, style
        self.place_rows()
        self.place_trunk()
        self.place_lines()
        self.place_terminus()
        self.finish_paths()
        self.route_feeds()
        self.choose_label_sides()

    # ==== Sizes =====================================================================================================

    def row_y(self, row):
        return self.trunk_y + row * self.style["row_height"]

    def label_along(self, name, subtitle):
        """How far a label reaches along its line, to each side of the station."""
        return label_half_width(name, subtitle)

    def label_across(self, station):
        """How far a label reaches away from its line."""
        return LABEL_OFFSET + 2 + (TOOL_OFFSET if station.tool else 0) + 4

    # ==== Steps =====================================================================================================

    def place_rows(self):
        """Put the trunk low enough for the title and the rows above it, and stack the trunk lines around it."""
        model, gap = self.model, self.style["gap"]
        rows = [ln.row for ln in model.lines] + ([model.terminus.row] if model.terminus else [])
        self.trunk_y = max(250, 160 - min(rows + [0]) * self.style["row_height"])
        if model.title is None:
            self.trunk_y -= 60
        half = (max(len(model.trunk_lines), 1) - 1) / 2
        for k, line in enumerate(model.trunk_lines):
            line.trunk_y = self.trunk_y + (k - half) * gap
        self.trunk_top, self.trunk_bottom = self.trunk_y - half * gap, self.trunk_y + half * gap

    def place_trunk(self):
        """Space out the trunk stations, then work out where the trunk splits and where its lines' stations start."""
        model, style = self.model, self.style
        self.input_x = style["margin"] + 22
        self.trunk_start_x = style["margin"] + (64 if model.input else 0)
        x = self.trunk_start_x + 0.8 * style["spacing"]
        for station in model.trunk_stations:
            x = x + station.gap if station.fixed_x is None else station.fixed_x
            station.x, station.y = x, self.trunk_y
            x += style["spacing"]

        last_x = model.trunk_stations[-1].x if model.trunk_stations else self.trunk_start_x
        self.split_x = last_x + (self.gap_before_split() if model.split_gap is None else model.split_gap)
        # the lines' own stations start after the widest bend, with room for the first labels ("optional" isn't
        # counted in their width)
        first = [ln.stations[0] for ln in model.trunk_lines if ln.stations]
        room = max([60] + [self.label_along(st.name, st.tool) - 20 for st in first])
        self.branch_start = (self.split_x + self.widest_bend()
                             + (room if model.branch_gap is None else model.branch_gap))

    def place_lines(self):
        """Place every other station, and start each line's path.

        A station can turn out too close for a line that joins or feeds it to reach. It is then pushed right, and
        everything is placed again, since a push moves the stations after it and the branches that leave them."""
        for _ in range(MAX_PASSES):
            for line in self.model.trunk_lines:
                self.place_trunk_line(line)
            for line in self.model.side_lines:
                self.place_side_line(line)
            for line in self.model.branches:         # last, each after the line it leaves
                self.place_branch(line)
            if not self.push_stations():
                return
        print(f"warning: stations were still being pushed out of each other's way after {MAX_PASSES} passes; "
              "the layout may be stretched (pin some with x:)", file=sys.stderr)

    def place_terminus(self):
        """Put the end station to the right of everything else. Lines from other rows come into its pill on vertical
        tracks side by side; lines on its own row run straight in."""
        model, terminus = self.model, self.model.terminus
        if not terminus:
            return
        stations = model.trunk_stations + [st for ln in model.lines for st in ln.stations]
        right = max([st.x for st in stations] + [self.split_x]) + 100
        terminus.x = right if terminus.fixed_x is None else terminus.fixed_x
        terminus.y = y = self.row_y(terminus.row)
        arriving = [ln for ln in model.lines if ln.end == "terminus"]
        above = sorted((ln for ln in arriving if self.row_y(ln.row) < y - 0.5), key=lambda ln: ln.row)
        below = sorted((ln for ln in arriving if self.row_y(ln.row) > y + 0.5), key=lambda ln: -ln.row)
        terminus.tracks = {**side_by_side(above, alone=-7), **side_by_side(below, alone=7)}
        level = len(arriving) - len(above) - len(below)
        terminus.width = max(34, 2 * max([abs(dx) for dx in terminus.tracks.values()] + [0]) + 22)
        terminus.half_height = 14 + 6 * max(level - 1, 0)

    def finish_paths(self):
        for line in self.model.lines:
            y = self.row_y(line.row)
            last_x = line.stations[-1].x if line.stations else line.path[-1][0]
            if line.end == "terminus":
                line.path += self.path_into_terminus(line, y)
            elif line.joins:
                line.path += self.path_into_station(line, y, behind=max(last_x, line.path[-1][0]) + 30)
            else:
                line.path.append((last_x, y))

    def route_feeds(self):
        self.feeds = []
        for source in self.model.feeding_stations():
            for target in source.feeds:
                if target.x <= source.x + 1:
                    sys.exit(f"station '{source.name}' feeds '{target.name}', which is not "
                             f"{'below it' if self.portrait else 'to its right'}; move one of them (x:)")
                path = self.feed_path(source, target)
                self.feeds.append(Feed(source, target, path, self.heads_for(path), path[-2][1]))

    def choose_label_sides(self):
        for station in self.model.trunk_stations:
            met = [self.row_y(ln.row) < self.trunk_y for ln in self.model.leaving(station)]
            station.label_above = label_side(station, self.model.trunk_labels_above, met + self.fed_from_above(station))
        for line in self.model.lines:
            for station in line.stations:
                met = [self.row_y(ln.row) < station.y
                       for ln in self.model.joining(station) + self.model.leaving(station)]
                station.label_above = label_side(station, self.labels_go_above(line),
                                                 met + self.fed_from_above(station))

    # ==== Placing one line ==========================================================================================

    def place_trunk_line(self, line):
        """Along the trunk to the split, then onto its own row."""
        y = self.row_y(line.row)
        line.path = [(self.trunk_start_x, line.trunk_y)] + self.path_off_trunk(line, y)
        self.place_stations(line, self.branch_start, y, self.style["branch_spacing"])

    def place_side_line(self, line):
        """Straight up or down from the input icon or a trunk station, then along its own row. Side lines usually
        span a long stretch, so their stations are a little further apart."""
        y, spacing = self.row_y(line.row), self.style["spacing"]
        down = y > self.trunk_y
        if line.start == "input":
            x = self.input_x + 16
            start_y = self.trunk_y + (ICON_H / 2 + 5) * (1 if down else -1)
        else:
            x = line.start.x
            start_y = self.trunk_edge(down)
        line.path = [(x, start_y), (x, y)]
        self.place_stations(line, x + 1.5 * spacing, y, 1.1 * spacing)

    def place_branch(self, line):
        """Off its parent's station at 45 degrees, then along its own row."""
        start, style = line.start, self.style
        y = self.row_y(line.row)
        drop = abs(y - start.y)
        line.path = [(start.x, start.y)] + ([(start.x + drop, y)] if drop > 0.5 else [])
        first_x = start.x + max(drop + 60, style["branch_spacing"])
        # another branch from the same station, going further out on the same side, passes diagonally under this
        # one's labels: start far enough right to clear it
        for other in self.model.branches:
            if other is line or other.start is not start or not line.stations:
                continue
            other_drop = abs(self.row_y(other.row) - start.y)
            if other_drop > drop and (self.row_y(other.row) - start.y) * (y - start.y) > 0:
                first = line.stations[0]
                first_x = max(first_x, start.x + min(other_drop, drop + self.label_across(first))
                              + style["line_width"] / 2 + self.label_along(first.name, first.subtitle) + 16)
        self.place_stations(line, first_x, y, style["branch_spacing"])

    def place_stations(self, line, x, y, spacing):
        """Space a line's stations out from x, `spacing` apart or as far as their labels need."""
        previous = None
        for station in line.stations:
            if previous:
                x = max(x, previous.x + self.label_along(previous.name, previous.subtitle)
                        + self.label_along(station.name, station.subtitle) + 6)
            x = x + station.gap + station.push if station.fixed_x is None else station.fixed_x
            station.x, station.y = x, y
            x += spacing
            previous = station

    # ==== Making room ===============================================================================================

    def push_stations(self):
        """Push right the stations that a joining line or a feed can't reach. Returns whether any moved."""
        needed = []                                  # (station, the x it needs to be at)
        for line in self.model.lines:
            if line.joins and line.joins.line:
                behind = max([line.path[-1][0]] + [st.x for st in line.stations]) + 30
                needed.append((line.joins, behind + self.room_to_join(line)))
        for source in self.model.feeding_stations():
            needed += [(target, source.x + self.room_to_feed(source, target)) for target in source.feeds]
        moved = False
        for station, x in needed:
            if station.fixed_x is None and station.x < x - 0.5:
                station.push += x - station.x
                moved = True
        return moved

    # ==== Shapes that differ on a portrait map ======================================================================

    def gap_before_split(self):
        """Far enough past the last trunk station to clear its label."""
        if not self.model.trunk_stations:
            return 30
        last = self.model.trunk_stations[-1]
        return max(30, self.label_along(last.name, last.tool) - 14)

    def widest_bend(self):
        """How far along the map the trunk lines need to reach their own rows, at 45 degrees."""
        return max([abs(self.row_y(ln.row) - ln.trunk_y) for ln in self.model.trunk_lines] + [0])

    def path_off_trunk(self, line, y):
        drop = abs(y - line.trunk_y)
        return [(self.split_x, line.trunk_y)] + ([(self.split_x + drop, y)] if drop > 0.5 else [])

    def room_to_join(self, line):
        """How far along a line needs to drop into the station it joins, at 45 degrees."""
        return abs(line.joins.y - self.row_y(line.row)) + 8

    def room_to_feed(self, source, target):
        """How far along a feed needs, with a 45-degree leg at each end."""
        return abs(target.y - source.y) + FEED_LANE

    def path_into_station(self, line, y, behind):
        """Drop into the joined station at 45 degrees if there is room after `behind`, else straight down."""
        target = line.joins
        down = 1 if target.y > y else -1
        end = (target.x - 8, target.y - 8 * down)
        drop_x = end[0] - abs(end[1] - y)
        if drop_x >= behind:
            return [(drop_x, y), end]
        return self.path_straight_into_station(line, y, behind, down)

    def feed_path(self, source, target):
        drop = abs(target.y - self.feed_start_y(source, target))
        return self.diagonal_feed(source, target, drop_in=min(self.style["row_height"] / 2, drop / 2))

    def heads_for(self, feed_path):
        return feed_path[1][1]

    # ==== Shared pieces =============================================================================================

    def trunk_edge(self, below):
        """The y of the bottom or top edge of the trunk stations' pills."""
        return self.trunk_bottom + TRUNK_PILL if below else self.trunk_top - TRUNK_PILL

    def labels_go_above(self, line):
        """The side a line's labels go on unless something is in the way: away from the trunk, or for a branch, away
        from its parent."""
        if line.parent:
            return line.row < line.parent.row
        return line.row * self.style["row_height"] < -0.5

    def fed_from_above(self, station):
        """For each feed touching the station, whether it is above it."""
        return ([f.source_y < station.y for f in self.feeds if f.source is station]
                + [f.target_y < station.y for f in self.feeds if f.target is station])

    def path_into_terminus(self, line, y):
        terminus = self.model.terminus
        if line not in terminus.tracks:              # on the terminus's own row: straight in
            return [(terminus.x - terminus.width / 2 + 4, y)]
        x = terminus.x + terminus.tracks[line]
        reach = terminus.half_height + terminus.width / 2 - 5
        return [(x, y), (x, terminus.y - reach if y < terminus.y else terminus.y + reach)]

    def path_straight_into_station(self, line, y, behind, down):
        target = line.joins
        if target.x < behind:
            sys.exit(f"line '{line.id}' joins '{target.name}' (x={target.x:.0f}), which is behind its own stations; "
                     f"move that station {'down' if self.portrait else 'right'} (x:) or give this line's stations "
                     f"smaller x values")
        return [(target.x, y), (target.x, target.y - (self.style["station_radius"] + 2) * down)]

    def feed_start_y(self, source, target):
        """A feed leaves a trunk station from the edge of its pill, and any other station from its center."""
        return source.y if source.line else self.trunk_edge(below=target.y > self.trunk_y)

    def diagonal_feed(self, source, target, drop_in):
        """Leave at 45 degrees, run along a lane `drop_in` from the target, and drop in at 45 degrees. With no room for
        that (because of a fixed x), go straight from one to the other."""
        x, y = source.x, self.feed_start_y(source, target)
        down = 1 if target.y > source.y else -1
        drop_out = abs(target.y - y) - drop_in
        if drop_out + drop_in + 2 * self.style["corner"] > target.x - x:
            return [(x, y), (target.x, target.y)]
        return [(x, y), (x + drop_out, y + down * drop_out), (target.x - drop_in, target.y - down * drop_in),
                (target.x, target.y)]
