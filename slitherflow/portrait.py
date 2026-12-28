"""Portrait maps (`orientation: portrait`): the same map running down the page. Everything portrait-only is in here.

The layout still works with x along the pipeline and y across it, as on a landscape map; the two are swapped when
shapes are drawn. So in this file a row is a column on the page, "above" a line is to its left, and "right" is further
down. Two things make portrait maps harder to lay out:

- Labels sit beside the stations, across the line, where they are often wider than a row. So the rows are spaced by
  the labels between them (`space_rows`).
- Lines cross the rows at 90 degrees rather than 45, which takes them straight past whatever is on the rows between. A
  station in the way is pushed along (`push_crossed_station`), and a crossing that would run through the label of the
  station it is going to or from does so a little to one side instead (`hook`).
"""
import math
from .canvas import two_lines
from .drawing import Drawing
from .layout import TRUNK_PILL, Layout, label_half_width, label_side
from .style import ICON_H, ICON_W, text_width

PORTRAIT_STYLE = {"spacing": 110, "branch_spacing": 100, "row_height": 230}      # over style.STYLE
LABEL_GAP = 24                # from a station's center to the near edge of the label beside it
LABEL_HALF_HEIGHT = 20        # half the height of a name with gray text under it, with a little room
NAME_HALF_HEIGHT = 12         # and of a name alone
ROW_GAP = 24                  # least space between what faces each other across two rows
MAX_CROSSED_PUSHES = 3        # per station, so that two crossings chasing each other can't stretch the map for ever


class PortraitLayout(Layout):
    portrait = True

    def __init__(self, model, style):
        self.crossed_pushes = {}                     # station -> how often it was pushed clear of a crossing
        super().__init__(model, style)

    # ==== Sizes =====================================================================================================

    def label_along(self, name, subtitle):
        return LABEL_HALF_HEIGHT if subtitle else NAME_HALF_HEIGHT

    def label_across(self, station):
        return LABEL_GAP + label_half_width(station.name, station.subtitle) * 2 + 4

    def row_y(self, row):
        """Straight-line between the rows `space_rows` placed, and `row_height` a row beyond them."""
        offsets, height = self.row_offsets, self.style["row_height"]
        first, last = offsets[0], offsets[-1]
        if row <= first[0]:
            return self.trunk_y + (first[1] + (row - first[0]) * height)
        if row >= last[0]:
            return self.trunk_y + (last[1] + (row - last[0]) * height)
        for (row0, offset0), (row1, offset1) in zip(offsets, offsets[1:]):
            if row0 <= row <= row1:
                return self.trunk_y + (offset0 + (offset1 - offset0) * (row - row0) / (row1 - row0))

    # ==== Spacing the rows ==========================================================================================

    def place_rows(self):
        super().place_rows()
        self.met_by = self.rows_meeting_stations()
        self.row_offsets = self.space_rows()

    def rows_meeting_stations(self):
        """{station: the rows of the lines and feeds that meet it}, for working out label sides before anything is
        routed."""
        met = {}
        for line in self.model.lines:
            for station in (line.start, line.end):
                if not isinstance(station, str) and station:
                    met.setdefault(station, []).append(line.row)
        for source in self.model.feeding_stations():
            for target in source.feeds:
                met.setdefault(target, []).append(source.row)
                met.setdefault(source, []).append(target.row)
        return met

    def expected_label_above(self, station):
        """The side `choose_label_sides` will put a label on, worked out from rows alone. A line on the station's own
        row counts as below, except on the trunk, which a feed to row 0 leaves upwards."""
        met = self.met_by.get(station, [])
        if station.line is None:
            return label_side(station, self.model.trunk_labels_above, [row <= 0 for row in met])
        return label_side(station, self.labels_go_above(station.line), [row < station.row for row in met])

    def space_rows(self):
        """[(row, offset from row 0)] in order. Each row is `row_height` per row from the one before it, or as far as
        what faces each other across the gap needs: labels, output icons and the lanes that feeds run along."""
        model = self.model
        rows = sorted({ln.row for ln in model.lines} | {0} | ({model.terminus.row} if model.terminus else set()))
        reach = {(row, above): 0 for row in rows for above in (True, False)}

        def extend(row, above, distance):
            reach[row, above] = max(reach[row, above], distance)

        pill = (self.trunk_bottom - self.trunk_top) / 2
        for station in model.trunk_stations:
            above = self.expected_label_above(station)
            extend(0, above, pill + self.label_across(station))
            if station.outputs:
                extend(0, not above, pill + TRUNK_PILL + self.outputs_across(station))
        for line in model.lines:
            for station in line.stations:
                above = self.expected_label_above(station)
                extend(line.row, above, self.label_across(station))
                if station.outputs and not (station is line.stations[-1] and line.end is None):
                    extend(line.row, not above, self.outputs_across(station))
        for source in model.feeding_stations():
            for target in source.feeds:
                from_above = source.row < target.row if source.line else target.row >= 0
                extend(target.row, from_above, self.feed_lane(target) + 12)

        def spaced(rows, outwards_is_above):
            """The offsets of rows going outwards from row 0, all positive."""
            offset = 0.0
            for near, far in zip(rows, rows[1:]):
                facing = reach[near, outwards_is_above] + reach[far, not outwards_is_above]
                offset += max(abs(far - near) * self.style["row_height"], facing + ROW_GAP)
                yield far, offset
        above = [(row, -offset) for row, offset in spaced([r for r in rows if r <= 0][::-1], True)]
        return above[::-1] + [(0, 0.0)] + list(spaced([r for r in rows if r >= 0], False))

    @staticmethod
    def outputs_across(station):
        """How far a station's output icons and their labels reach across the line."""
        widths = [text_width(part, 12.5) for out in station.outputs for part in two_lines(out.get("label", ""))]
        return 62 + ICON_W / 2 + 11 + max(widths)

    def feed_lane(self, target):
        """How far from its target a feed's lane runs: just past the widest label on that line."""
        return max(self.label_across(station) for station in target.line.stations) + 12

    # ==== Crossing the rows at 90 degrees ===========================================================================

    def hook(self, station, other_row):
        """How far along its line from a station a crossing to `other_row` should be, so as not to run through the
        station's label. Usually 0, as labels go on the side nothing meets; but something may meet it on both sides.
        A short 45-degree leg then makes up the distance."""
        if station.line is None or other_row == station.row:
            return 0
        if (other_row < station.row) != self.expected_label_above(station):
            return 0
        return self.label_along(station.name, station.subtitle) + self.style["line_width"] + 10

    @staticmethod
    def hook_out(x, y, hook, down):
        """The points of a hook leaving a station at (x, y): a little way along the line first, so that the 45-degree
        leg passes after the label rather than through the end of it."""
        lead = min(12, hook / 3)
        return [(x, y), (x + lead, y), (x + hook, y + down * (hook - lead))]

    def gap_before_split(self):
        """Also far enough for the lines to turn off clear of the last pill, not right under it."""
        gap = super().gap_before_split()
        return max(gap, TRUNK_PILL + self.style["corner"] + 12) if self.model.trunk_stations else gap

    def widest_bend(self):
        """Lines turning off the trunk the same way are nested, the outermost first, so that their turns never cross."""
        self.turn_x = {}                             # trunk line -> where it turns off
        for sign in (-1, 1):
            turning = [ln for ln in self.model.trunk_lines if (self.row_y(ln.row) - ln.trunk_y) * sign > 0.5]
            for k, line in enumerate(sorted(turning, key=lambda ln: ln.trunk_y * sign, reverse=True)):
                self.turn_x[line] = self.split_x + k * self.style["gap"]
        return max([x - self.split_x for x in self.turn_x.values()] + [0]) + self.style["corner"]

    def path_off_trunk(self, line, y):
        if line not in self.turn_x:
            return [(self.split_x, line.trunk_y)]
        return [(self.turn_x[line], line.trunk_y), (self.turn_x[line], y)]

    def place_branch(self, line):
        """Straight across from its parent's station, then a turn onto its own row."""
        start, style = line.start, self.style
        y = self.row_y(line.row)
        drop, down = abs(y - start.y), 1 if y > start.y else -1
        hook = self.hook(start, line.row)
        if hook >= drop:                             # no room for the hook's leg on a row that close
            hook = 0
        line.path = self.hook_out(start.x, start.y, hook, down) if hook else [(start.x, start.y)]
        if drop > 0.5:
            line.path.append((start.x + hook, y))
        self.place_stations(line, start.x + hook + max(style["corner"] + 60, style["branch_spacing"]), y,
                            style["branch_spacing"])

    def room_to_join(self, line):
        return self.style["corner"] + self.hook(line.joins, line.row)

    def path_into_station(self, line, y, behind):
        target = line.joins
        down = 1 if target.y > y else -1
        hook = self.hook(target, line.row)
        if hook and target.x - hook >= behind:
            x = target.x - hook
            return [(x, y), (x, target.y - hook * down), (target.x - 8, target.y - 8 * down)]
        return self.path_straight_into_station(line, y, behind, down)

    def room_to_feed(self, source, target):
        """Two 90-degree turns at each end."""
        return 4 * self.style["corner"] + 8 + self.hook(source, target.row) + self.hook(target, source.row)

    def feed_crossings(self, source, target):
        """(x where it leaves the source's row, x where it reaches the target's), or None if they are too close for that
        (because of a fixed x)."""
        hook_out, hook_in = self.hook(source, target.row), self.hook(target, source.row)
        if target.x - source.x < 4 * self.style["corner"] + hook_out + hook_in:
            return None
        return source.x + hook_out, target.x - hook_in

    def feed_path(self, source, target):
        """Straight across to a lane, along it, and straight across into the target. If the source is nearer the
        target than the lane is, the feed goes out to the lane and back."""
        crossings = self.feed_crossings(source, target)
        if not crossings:
            return self.diagonal_feed(source, target, drop_in=self.feed_lane(target))
        out_x, in_x = crossings
        y = self.feed_start_y(source, target)
        down = 1 if target.y > source.y else -1
        lane = target.y - down * self.feed_lane(target)
        hook_out, hook_in = out_x - source.x, target.x - in_x
        path = self.hook_out(source.x, y, hook_out, 1 if lane > y else -1) if hook_out else [(source.x, y)]
        path += [(out_x, lane), (in_x, lane)]
        if hook_in:
            path.append((in_x, target.y - down * hook_in))
        return path + [(target.x, target.y)]

    def heads_for(self, feed_path):
        """A hook starts along its own line, so take where the feed first leaves it."""
        start_y = feed_path[0][1]
        return next((y for _, y in feed_path[1:] if abs(y - start_y) > 1e-6), feed_path[1][1])

    # ==== Pushing stations clear of crossings =======================================================================

    def push_stations(self):
        """Crossed stations are pushed one at a time, once the other pushes have settled: pushing them all at once can
        push two past each other's crossings for ever."""
        return super().push_stations() or self.push_crossed_station()

    def crossings(self):
        """Where lines run straight across the rows: (x, y from, y to, line)."""
        found = [(x0, y0, y1, line) for line in self.model.lines
                 for (x0, y0), (x1, y1) in zip(line.path, line.path[1:]) if abs(x0 - x1) < 1e-6]
        for line in self.model.lines:                # paths don't reach the stations they join yet
            if line.joins:
                target, y = line.joins, self.row_y(line.row)
                found.append((target.x, y, target.y, line))
                found.append((target.x - self.hook(target, line.row), y, target.y, line))
        for source in self.model.feeding_stations():
            for target in source.feeds:
                crossings = self.feed_crossings(source, target)
                if crossings:
                    found.append((crossings[0], source.y, target.y, source.line))
        return found

    def push_crossed_station(self):
        """Push the first station found that another line's crossing runs through along until it is clear. Returns
        whether there was one."""
        crossings = self.crossings()
        for line in self.model.lines:
            for station in line.stations:
                if station.fixed_x is not None or self.crossed_pushes.get(station, 0) >= MAX_CROSSED_PUSHES:
                    continue
                room = self.label_along(station.name, station.subtitle) + self.style["line_width"] + 20
                for x, y0, y1, other in crossings:
                    if (other is not line and min(y0, y1) + 1 < station.y < max(y0, y1) - 1
                            and abs(station.x - x) < room - 0.5):
                        station.push += x + room - station.x
                        self.crossed_pushes[station] = self.crossed_pushes.get(station, 0) + 1
                        return True
        return False


class SidewaysShapes:
    """Draws shapes onto a Canvas with x and y swapped. Text doesn't go through here: it stays upright."""

    def __init__(self, canvas):
        self.canvas = canvas

    def polyline(self, pts, color, desc, casing_pts=None, **options):
        if casing_pts is not None:
            casing_pts = [(y, x) for x, y in casing_pts]
        self.canvas.polyline([(y, x) for x, y in pts], color, desc, casing_pts=casing_pts, **options)

    def station(self, x, y, members, optional=False, desc=""):
        self.canvas.station(y, x, members, optional, desc)

    def pill(self, x, y1, y2, members, w, desc=""):
        self.canvas.pill_across(x, y1, y2, members, w, desc)

    def file_icon(self, cx, cy, tag, color, desc):
        self.canvas.file_icon(cy, cx, tag, color, desc)


class PortraitDrawing(Drawing):
    min_width = 480

    def __init__(self, layout, auto_dark=False):
        super().__init__(layout, auto_dark)
        self.shapes = SidewaysShapes(self.canvas)

    def on_page(self, x, y):
        return y, x

    def svg(self):
        """Draw the map first, then move it in from the left margin and under the title."""
        self.draw_map()
        margin = self.style["margin"]
        title_room = 110 if self.model.subtitle else 90 if self.model.title else 0
        if math.isfinite(self.canvas.xmin):          # there is something on it
            self.canvas.shift(margin - self.canvas.xmin, margin + title_room - self.canvas.ymin)
        self.draw_title()
        return self.finish()

    # ==== Labels ====================================================================================================

    def draw_label(self, station, x, y):
        """Beside the station, its two lines of text centered on it."""
        page_x = y - LABEL_GAP if station.label_above else y + LABEL_GAP
        self.two_line_label(page_x, x - 2 if station.subtitle else x + 5, station.name, station.subtitle,
                            anchor="end" if station.label_above else "start", desc=f"label '{station.name}'")

    def draw_terminus_label(self, terminus):
        """Under the pill, which ends the map."""
        self.two_line_label(terminus.y, terminus.x + terminus.width / 2 + 30, terminus.name, terminus.sublabel, size=17,
                            leading=19, desc=f"label '{terminus.name}'")

    def draw_input_label(self, label, sublabel):
        """Above the icon, which starts the map."""
        self.two_line_label(self.layout.trunk_y, self.layout.input_x - ICON_H / 2 - 28, label, sublabel, leading=16,
                            desc="input label")

    # ==== Output icons ==============================================================================================

    def trunk_output_place(self, station):
        """Beside the station, on the side away from its label; a little before it if a line or feed leaves on that
        side too."""
        layout, below = self.layout, station.label_above
        leaving = ([layout.row_y(ln.row) > layout.trunk_y for ln in self.model.leaving(station)]
                   + [not above for above in layout.fed_from_above(station)])
        if station is self.model.trunk_stations[-1]:
            leaving += [layout.row_y(ln.row) > ln.trunk_y for ln in layout.turn_x]
        along = -60 if below in leaving else 0
        if below:
            return layout.trunk_bottom, (69, along, "right")
        return layout.trunk_top, (-69, along, "left")

    def end_output_place(self):
        return 0, 100, "right"

    def output_place(self, station):
        along = self.output_shift(station)
        return (62, along, "right") if station.label_above else (-62, along, "left")

    def terminus_output_place(self):
        """The label is under the terminus, so the icon goes beside it, on a side no line comes in from. If lines come
        in from both sides, it goes under the label."""
        terminus, reach = self.model.terminus, self.terminus_reach()
        from_right = any(self.layout.row_y(ln.row) > terminus.y for ln in terminus.tracks)
        from_left = any(self.layout.row_y(ln.row) < terminus.y for ln in terminus.tracks)
        if from_left and from_right:
            below = terminus.width / 2 + 58
            return (0, below + 12 + ICON_H / 2, "right"), below
        across = reach + 30 + ICON_W / 2
        return ((-across, 0, "left") if from_right else (across, 0, "right")), reach + 4
