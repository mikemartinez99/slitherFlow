"""Stage 3 of drawing: draw a finished Layout as SVG. Nothing is moved here, except to find places for output icons.

`Drawing(layout).svg()` draws back to front, so that later things sit on top: title, lines, feeds, trunk stations, line
stations, terminus, input, output icons, legend. The canvas it draws on also records what went where, for the overlap
check and the interactive page.

This class draws landscape maps. portrait.PortraitDrawing overrides the parts that differ on a portrait map.
"""
import math

from .canvas import Canvas, trim_path, two_lines, wrap_words
from .layout import TRUNK_PILL
from .style import ICON_H, ICON_W, LABEL_OFFSET, TOOL_OFFSET, text_width


class Drawing:
    min_width = 900

    def __init__(self, layout, auto_dark=False):
        self.layout, self.model, self.style = layout, layout.model, layout.style
        self.canvas = Canvas(self.style, auto_dark)
        self.shapes = self.canvas                    # what lines, stations and icons are drawn through

    def svg(self):
        self.draw_title()
        self.draw_map()
        return self.finish()

    def draw_map(self):
        self.draw_lines()
        self.draw_trunk_stations()
        self.draw_line_stations()
        self.draw_terminus()
        self.draw_input()
        self.draw_outputs()

    def finish(self):
        width = self.model.width or max(self.canvas.xmax + self.style["margin"], self.min_width)
        height = self.draw_legend(width)
        return self.canvas.document(width, height)

    # ==== Lines and stations ========================================================================================

    def draw_title(self):
        margin = self.style["margin"]
        if self.model.title:
            self.canvas.text(margin, 56, self.model.title, 30, True, anchor="start")
        if self.model.subtitle:
            self.canvas.text(margin, 84, self.model.subtitle, 15, fill="muted", anchor="start")

    def draw_lines(self):
        """Side lines and branches, then the trunk lines (bottom one first), then lines that join a station, then the
        feeds. Joining lines and feeds have a casing in the background color, so they read as bridging over what they
        cross. A trunk line has none, as it would eat into the lines beside it; a branch's starts after its first
        bend, so as not to cut into the line it leaves."""
        lines = self.model.lines
        for line in ([ln for ln in lines if ln.start != "trunk" and not ln.joins] + self.model.trunk_lines[::-1]
                     + [ln for ln in lines if ln.joins]):
            self.shapes.polyline(line.path, line.color, line.id, dashed=bool(line.optional),
                                 casing=bool(line.joins) and line.start != "trunk", casing_skip=1 if line.parent else 0)
        for feed in self.layout.feeds:
            self.shapes.polyline(feed.path, feed.colored_like.color, feed.id,
                                 dashed=bool(feed.colored_like.optional), casing=True,
                                 casing_pts=trim_path(feed.path, 18, 18))

    def touching(self, station):
        """The ids of the other lines and feeds that meet a station: the overlap check expects them there."""
        return ([ln.id for ln in self.model.joining(station) if station.line]
                + [ln.id for ln in self.model.leaving(station)]
                + [f.id for f in self.layout.feeds if station in (f.source, f.target)])

    def draw_trunk_stations(self):
        """Trunk stations are pills across all the trunk lines."""
        top, bottom = self.layout.trunk_top, self.layout.trunk_bottom
        for station in self.model.trunk_stations:
            with self.canvas.hotspot(station):
                self.shapes.pill(station.x, top, bottom,
                                 [ln.id for ln in self.model.trunk_lines] + self.touching(station),
                                 w=2 * TRUNK_PILL, desc=f"station '{station.name}'")
                self.draw_label(station, station.x, top if station.label_above else bottom)

    def draw_line_stations(self):
        """Every other station is a circle."""
        for line in self.model.lines:
            for station in line.stations:
                with self.canvas.hotspot(station):
                    self.shapes.station(station.x, station.y, [line.id] + self.touching(station), station.optional,
                                        desc=f"station '{station.name}'")
                    self.draw_label(station, station.x, station.y)

    def draw_terminus(self):
        terminus = self.model.terminus
        if not terminus:
            return
        with self.canvas.hotspot(terminus):
            self.canvas.terminus = f"station '{terminus.name}'"
            self.shapes.pill(terminus.x, terminus.y - terminus.half_height, terminus.y + terminus.half_height,
                             [ln.id for ln in self.model.lines if ln.end == "terminus"], w=terminus.width,
                             desc=self.canvas.terminus)
            self.draw_terminus_label(terminus)

    def draw_input(self):
        """The file icon at the start of the trunk."""
        if self.model.input:
            entry = self.model.input
            self.shapes.file_icon(self.layout.input_x, self.layout.trunk_y, entry.get("file", "IN"),
                                  entry.get("color", "#57606a"), "input icon")
            self.draw_input_label(entry.get("label", "Input"), entry.get("sublabel", ""))

    # ==== Labels ====================================================================================================

    def draw_label(self, station, x, y):
        """A station's name with its gray text under it, above or below (x, y)."""
        name_y = y - LABEL_OFFSET if station.label_above else y + LABEL_OFFSET + 2
        self.two_line_label(x, name_y, station.name, station.subtitle, desc=f"label '{station.name}'")

    def draw_terminus_label(self, terminus):
        x = terminus.x + terminus.width / 2 + 13
        self.two_line_label(x, terminus.y - 4, terminus.name, terminus.sublabel, size=17, leading=19, anchor="start",
                            desc=f"label '{terminus.name}'")

    def draw_input_label(self, label, sublabel):
        """Above the icon, or under it if a side line leaves it upwards."""
        x, y = self.layout.input_x, self.layout.trunk_y
        blocked = any(ln.start == "input" and self.layout.row_y(ln.row) < y for ln in self.model.lines)
        self.two_line_label(x, y + ICON_H / 2 + 22 if blocked else y - 58, label, sublabel, leading=16,
                            desc="input label")

    def two_line_label(self, x, y, name, subtitle, size=15, leading=TOOL_OFFSET, anchor="middle", desc=None):
        """A bold name at (x, y) on the page, and smaller gray text `leading` under it."""
        self.canvas.text(x, y, name, size, True, anchor=anchor, desc=desc)
        self.canvas.text(x, y + leading, subtitle, 12.5, fill="muted", anchor=anchor, desc=desc)

    # ==== Output icons ==============================================================================================
    # Each kind of station has a method giving the default place for its icons, on the side away from its label, as
    # (dx, dy, label side): where the icon goes on the page from the station, and which side of it the label is.

    def draw_outputs(self):
        model = self.model
        middle = model.trunk_lines[len(model.trunk_lines) // 2].color if model.trunk_lines else self.style["ink"]
        for station in model.trunk_stations:
            for output in station.outputs:
                y, place = self.trunk_output_place(station)
                self.draw_output(output, station.x, y, place, middle, clearance=14)
        for line in model.lines:
            for station in line.stations:
                for output in station.outputs:
                    at_end = station is line.stations[-1] and line.end is None
                    place = self.end_output_place() if at_end else self.output_place(station)
                    self.draw_output(output, station.x, station.y, place, line.color,
                                     clearance=self.style["station_radius"] + 2)
        if model.terminus:
            for output in model.terminus.outputs:
                place, clearance = self.terminus_output_place()
                self.draw_output(output, model.terminus.x, model.terminus.y, place, self.terminus_color(), clearance)

    def trunk_output_place(self, station):
        """Also gives the y of the edge of the trunk that the icon is on."""
        y = self.layout.trunk_bottom if self.model.trunk_labels_above else self.layout.trunk_top
        return y, (-75, -(y - self.layout.trunk_top) - 69, "left")

    def end_output_place(self):
        """Past the last station of a line that stops there."""
        return 100, 0, "right"

    def output_place(self, station):
        return self.output_shift(station), 62 if station.label_above else -62, "right"

    def output_shift(self, station):
        """Lines that join a station arrive from the left. If one comes in on the icon's side, move the icon right."""
        below = station.label_above                  # the icon is on the other side from the label
        joining = [self.layout.row_y(ln.row) for ln in self.model.joining(station)]
        return 60 if any(y > station.y if below else y < station.y for y in joining) else 0

    def terminus_output_place(self):
        """Also gives how far from the terminus's center the dotted connector starts."""
        return (74, 84, "right"), self.terminus_reach() + 4

    def terminus_reach(self):
        return self.model.terminus.half_height + self.model.terminus.width / 2

    def terminus_color(self):
        """The color of the line that runs straight into the terminus, or failing that, of any line that ends there."""
        arriving = [ln for ln in self.model.lines if ln.end == "terminus"]
        level = [ln for ln in arriving if ln not in self.model.terminus.tracks]
        return (level or arriving)[0].color if arriving else self.style["ink"]

    def on_page(self, x, y):
        """Layout coordinates as a point on the page."""
        return x, y

    def draw_output(self, output, x, y, place, color, clearance):
        """One file icon, its label, and a dotted connector from the station at (x, y), starting `clearance` from its
        center. `dx`, `dy` and `label_side` in the spec win over the default place."""
        x, y = self.on_page(x, y)
        dx, dy, side = (output.get(key, default) for key, default in zip(("dx", "dy", "label_side"), place))
        icon_x, icon_y = x + dx, y + dy
        dx, dy = icon_x - x, icon_y - y
        length = math.hypot(dx, dy) or 1
        ux, uy = dx / length, dy / length
        # the connector stops at the edge of the icon
        to_edge = min((ICON_W / 2 + 4) / abs(ux) if ux else math.inf, (ICON_H / 2 + 4) / abs(uy) if uy else math.inf)
        if length > clearance + to_edge:
            self.canvas.connector(x + ux * clearance, y + uy * clearance, icon_x - ux * to_edge, icon_y - uy * to_edge)
        self.canvas.file_icon(icon_x, icon_y, output.get("file", "OUT"), output.get("color", color),
                              f"output icon '{output.get('file')}'")
        if side == "left":
            text_x, text_y, anchor = icon_x - ICON_W / 2 - 11, icon_y + 4, "end"
        else:
            text_x, text_y, anchor = icon_x + ICON_W / 2 + 11, icon_y - 4, "start"
        for k, part in enumerate(two_lines(output.get("label", ""))):
            self.canvas.text(text_x, text_y + 16 * k, part, 12.5, fill="muted", anchor=anchor,
                             desc=f"output label '{output.get('label')}'")

    # ==== Legend ====================================================================================================

    def draw_legend(self, width):
        """A rule under the map, an entry for each line (wrapping if needed), the station symbols, and the footnote.
        Returns the map's height."""
        canvas, margin = self.canvas, self.style["margin"]
        x, y = margin, canvas.ymax + 62
        canvas.rule(margin, width - margin, y - 36)
        for draw_symbol, symbol_width, text in self.legend_entries():
            entry_width = symbol_width + text_width(text, 14) + 30
            if x + entry_width > width - margin and x > margin:
                x, y = margin, y + 30
            draw_symbol(x, y)
            canvas.text(x + symbol_width, y + 5, text, 14, anchor="start", track=False)
            x += entry_width
        y += 34
        if self.model.footnote:
            for text in wrap_words(self.model.footnote, int((width - 2 * margin) / (12.5 * 0.53))):
                canvas.text(margin, y, text, 12.5, fill="muted", anchor="start", track=False)
                y += 18
        return self.model.height or y + 12

    def legend_entries(self):
        """(function drawing the symbol at x, y; the symbol's width; the text). Lines that look the same and have the
        same name, such as a branch and its parent, share an entry."""
        canvas, seen = self.canvas, []
        for line in self.model.lines:
            text = line.name if line.legend is None else line.legend
            if line.optional and "optional" not in text.lower():
                text += " (optional)"
            look = (line.color, bool(line.optional), text)
            if look not in seen:
                seen.append(look)
                yield (lambda x, y, look=look: canvas.legend_line(x, y, look[0], look[1])), 58, text
        yield (lambda x, y: canvas.legend_station(x + 10, y)), 27, "Step"
        if any(st.optional for st in self.model.trunk_stations + [s for ln in self.model.lines for s in ln.stations]):
            yield (lambda x, y: canvas.legend_station(x + 10, y, optional=True)), 27, "Optional step"
