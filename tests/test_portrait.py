"""Portrait maps: `orientation: portrait` (or --portrait) draws the same layout running down the page."""
import re

import pytest
import yaml

import slitherflow
from conftest import EXAMPLES
from slitherflow.preview import LivePreview
from slitherflow.render import SubwayMap

PORTRAIT = EXAMPLES / "portrait" / "cutrun_portrait.yaml"


def spec(orientation=None):
    s = yaml.safe_load(PORTRAIT.read_text(encoding="utf-8"))
    s.pop("orientation")
    if orientation:
        s["orientation"] = orientation
    return s


def size(svg):
    w, h = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg).groups()
    return int(w), int(h)


def station_centres(cv):
    return {d: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b, _, d in cv.stations}


def test_portrait_is_taller_than_wide_and_landscape_is_wider():
    w, h = size(slitherflow.render(spec("portrait"))[0])
    assert h > w
    w, h = size(slitherflow.render(spec())[0])
    assert w > h


def test_portrait_swaps_the_layout_axes():
    """Stations along a line go down the page, and the lines' rows go across it: what was above the trunk is now
    to its left."""
    s = spec("portrait")
    _, cv = slitherflow.render(s)
    c = station_centres(cv)
    calling, filtering = c["station 'Peak calling'"], c["station 'Peak filtering'"]
    assert calling[0] == pytest.approx(filtering[0]) and calling[1] < filtering[1]    # same column, downwards
    assert c["station 'Spike-in alignment'"][0] < c["station 'Trimming'"][0] < c["station 'Fingerprints'"][0]


def test_station_layout_matches_the_canvas_after_the_shift():
    """The map is moved under the title after it is drawn; the recorded boxes (used by the overlap check) must move
    with it, so each station's box is centred on its layout position, swapped and offset."""
    s = spec("portrait")
    _, cv = slitherflow.render(s)
    c = station_centres(cv)
    dx, dy = cv.offset
    for st in s["lines"]["qc"]["stations"]:
        assert c[f"station '{st['name']}'"] == pytest.approx((st["_y"] + dx, st["_x"] + dy))
    assert cv.xmin >= cv.s["margin"] - 0.5
    assert f'<g transform="translate({dx:.3f},{dy:.3f})">' in slitherflow.render(spec("portrait"))[0]


def test_title_and_legend_are_not_shifted():
    svg, cv = slitherflow.render(spec("portrait"))
    m = cv.s["margin"]
    title = re.search(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>GDSC-CUT&amp;RUN pipeline<', svg)
    assert (float(title[1]), float(title[2])) == (m, 56)
    assert svg.index(">GDSC-CUT&amp;RUN pipeline<") > svg.index("</g>")       # drawn after the map's group
    top_of_map = min(b[1] for b, d in cv.texts if d == "input label")
    assert top_of_map > 84 + 15                                                 # below the subtitle


def test_portrait_labels_sit_beside_stations():
    svg, _ = slitherflow.render(spec("portrait"))
    assert re.search(r'text-anchor="end"[^>]*>Spike-in alignment<', svg)      # left of a line left of the trunk
    assert re.search(r'text-anchor="start"[^>]*>Fingerprints<', svg)           # right of one right of it


def test_portrait_style_defaults_and_overrides():
    _, cv = slitherflow.render(spec("portrait"))
    assert cv.s["row_height"] == 230 and cv.s["spacing"] == 110
    s = spec("portrait")
    s["style"] = {"row_height": 300}
    _, cv = slitherflow.render(s)
    assert cv.s["row_height"] == 300


def test_output_dx_dy_are_on_the_page():
    """On a portrait map an icon's dx moves it right on the page, as it would on a landscape one."""
    def icon_x(dx):
        s = spec("portrait")
        out = s["trunk"]["stations"][-1]["outputs"][0]
        out["dx"], out["dy"] = dx, 0
        _, cv = slitherflow.render(s)
        return next(b for b, d in cv.icons if "BAM" in d)[0]
    assert icon_x(100) - icon_x(0) == pytest.approx(100)


def test_draw_orientation_overrides_the_spec():
    assert slitherflow.draw(spec(), orientation="portrait").canvas.portrait
    assert not slitherflow.draw(spec("portrait"), orientation="landscape").canvas.portrait


def test_unknown_orientation_is_an_error():
    with pytest.raises(SystemExit, match="orientation 'sideways'"):
        slitherflow.render(spec("sideways"))


def test_readme_spec_renders_cleanly_in_portrait():
    from test_render import readme_spec
    s = readme_spec()
    s["orientation"] = "portrait"
    svg, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []


@pytest.mark.parametrize("name", ["cutrun", "mirnaseq"])
def test_untouched_drafts_have_room_in_portrait(name):
    """`auto --portrait` draws a fresh draft: its columns are spaced by the labels between them, and labels move
    out of the way of branches, so an untouched draft comes out clean."""
    s = yaml.safe_load((EXAMPLES / name / f"{name}_draft.yaml").read_text(encoding="utf-8"))
    s["orientation"] = "portrait"
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []


def small(**extra):
    s = {"orientation": "portrait", "input": {"file": "FQ"},
         "trunk": {"stations": [{"name": "Trim"},
                                {"name": "Align", "outputs": [{"file": "BAM", "label": "Aligned reads"}]}]},
         "lines": {"a": {"row": 0, "to": "terminus", "stations": [{"name": "Count"}]},
                   "side": {"from": "Trim", "row": 1, "stations": [{"name": "QC thing"}]}},
         "terminus": {"name": "Alignment metrics", "file": "HTML"}}
    s.update(extra)
    return s


@pytest.mark.parametrize("trunk", [{}, {"labels": "above"}])
def test_trunk_output_and_terminus_icon_stay_clear(trunk):
    """A trunk output goes beside its own station, away from its label (whichever side that ended up on), and the
    terminus icon goes beside the pill rather than on its label."""
    s = small()
    s["trunk"].update(trunk)
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []


def test_terminus_icon_with_lines_from_both_sides():
    s = small()
    s["lines"]["up"] = {"row": -1, "to": "terminus", "stations": [{"name": "Up"}]}
    s["lines"]["side"]["to"] = "terminus"
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []


def test_subtitle_without_title_gets_room():
    _, cv = slitherflow.render(small(subtitle="just a subtitle here"))
    assert slitherflow.check_overlaps(cv) == []


def test_map_with_only_a_title_is_valid_svg():
    svg, _ = slitherflow.render({"title": "T", "orientation": "portrait"})
    assert "inf" not in svg and "nan" not in svg


def test_auto_theme_styles_reach_into_the_shifted_map():
    svg, _ = slitherflow.render(small(theme="auto"))
    assert svg.index("<style>") < svg.index("<g transform")
    assert 'class="fill-background stroke-ink"' in svg[svg.index("<g transform"):]


def test_optional_step_without_tool_keeps_landscape_layout():
    """In landscape, an optional station's label is as tall with or without the "optional" tool text it gets, as
    far as a sibling branch's clearance goes: the portrait work must not move landscape maps."""
    def first_x(optional):
        s = {"trunk": {"stations": [{"name": "A"}]},
             "lines": {"t": {"stations": [{"name": "P"}, {"name": "Q"}]},
                       "b1": {"from": {"line": "t", "station": "P"}, "row": 1,
                              "stations": [{"name": "Opt first", "optional": optional}]},
                       "b2": {"from": {"line": "t", "station": "P"}, "row": 2, "stations": [{"name": "Far"}]}}}
        slitherflow.render(s)
        return s["lines"]["b1"]["stations"][0]["_x"]
    assert first_x(True) == first_x(False)


def test_cli_portrait_flag(tmp_path):
    path = tmp_path / "map.yaml"
    path.write_text(yaml.safe_dump(spec()), encoding="utf-8")
    slitherflow.main(["render", str(path), "--portrait"])
    w, h = size((tmp_path / "map.svg").read_text(encoding="utf-8"))
    assert h > w


def test_preview_reports_portrait_geometry(tmp_path):
    path = tmp_path / "map.yaml"
    path.write_text(yaml.safe_dump(spec("portrait")), encoding="utf-8")
    state = LivePreview(path).state()
    m = slitherflow.draw(spec("portrait"))
    assert state["portrait"] is True and state["offset"] == list(m.canvas.offset)
    assert state["row_offsets"] == [list(r) for r in m.canvas.row_offsets]
    landscape = LivePreview(path, orientation="landscape").state()
    assert landscape["portrait"] is False and landscape["offset"] == [0, 0]


PORTRAIT_BASE = {"orientation": "portrait", "input": {"file": "FQ"}}


def trunk_output_beside_side_line(row):
    return {**PORTRAIT_BASE,
            "trunk": {"stations": [{"name": "Index"},
                                   {"name": "Trim", "outputs": [{"file": "FQ", "label": "Trimmed reads"}]},
                                   {"name": "Align"}]},
            "lines": {"t": {"stations": [{"name": "Count"}]},
                      "side": {"from": "Trim", "row": row, "stations": [{"name": "Side QC"}]}}}


def branch_across_later_labels():
    return {**PORTRAIT_BASE, "lines": {
        "b": {"row": 1, "stations": [{"name": "Coverage", "tool": "deepTools"},
                                     {"name": "Fingerprint", "tool": "deepTools"}, {"name": "Third", "tool": "x"}]},
        "br": {"from": {"line": "b", "station": "Coverage"}, "row": 2, "stations": [{"name": "Branch step"}]}}}


def trunk_label_switched_by_feed():
    return {**PORTRAIT_BASE,
            "trunk": {"stations": [{"name": "Adapter trimming with cutadapt",
                                    "feeds": [{"line": "q", "station": "QC"}]}]},
            "lines": {"t": {"stations": [{"name": "Count"}]},
                      "q": {"row": 1, "stations": [{"name": "Pre"}, {"name": "QC"}]},
                      "side": {"from": "input", "row": -1, "stations": [{"name": "Side"}]}}}


def feed_lane_past_labels():
    return {**PORTRAIT_BASE, "lines": {
        "b": {"row": 1, "stations": [{"name": "Coverage summary", "tool": "deepTools"},
                                     {"name": "Fingerprint", "tool": "deepTools"}]},
        "c": {"row": 2, "stations": [{"name": "Src", "feeds": [{"line": "b", "station": "Fingerprint"}]}]}}}


def join_past_two_labels():
    return {**PORTRAIT_BASE, "lines": {
        "b": {"row": -1, "stations": [{"name": "A very very wide label here", "tool": "x"}, {"name": "B"},
                                      {"name": "Target"}]},
        "j": {"row": -2, "from": "input", "to": {"line": "b", "station": "Target"}, "stations": [{"name": "J"}]}}}


@pytest.mark.parametrize("make", [lambda: trunk_output_beside_side_line(1), lambda: trunk_output_beside_side_line(-1),
                                  branch_across_later_labels, trunk_label_switched_by_feed, feed_lane_past_labels,
                                  join_past_two_labels],
                         ids=["trunk-icon-side-below", "trunk-icon-side-above", "branch-across-labels",
                              "trunk-label-feed", "feed-lane", "join-past-labels"])
def test_lines_keep_clear_of_wide_portrait_labels(make):
    """On a portrait map labels reach far across their line, so branches, feeds, joins and output icons have to
    keep clear of labels further away than in landscape. Each of these is clean in landscape too."""
    s = make()
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []
    s = make()
    s.pop("orientation")
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []


def test_portrait_lines_turn_at_right_angles():
    """Trunk lines, branches, joins and feeds cross the rows straight across, with 90-degree turns, so a line's
    path never runs diagonally down the page."""
    s = {**PORTRAIT_BASE, "trunk": {"stations": [{"name": "T", "feeds": [{"line": "q", "station": "Q1"}]}]},
         "lines": {"up": {"row": -1, "stations": [{"name": "U1"}, {"name": "U2"}]},
                   "mid": {"row": 0, "stations": [{"name": "M"}]},
                   "q": {"row": 1, "stations": [{"name": "Q1"}, {"name": "Q2"}]},
                   "br": {"from": {"line": "up", "station": "U1"}, "row": -2, "stations": [{"name": "B"}]},
                   "jn": {"from": "input", "row": 2, "to": {"line": "q", "station": "Q2"},
                          "stations": [{"name": "J"}]}}}
    m = SubwayMap(s)
    m.lay_out()
    paths = list(m.paths.values()) + [pts for pts, *_ in m.feeds]
    for pts in paths:
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            assert abs(x1 - x2) < 1e-6 or abs(y1 - y2) < 1e-6, pts
    m.draw()
    assert slitherflow.check_overlaps(m.cv) == []


def test_station_a_crossing_would_run_through_is_pushed_along():
    """A branch leaving straight across passes the rows between; a station on one of them, level with where the
    branch leaves, is pushed further down so the branch doesn't run through it."""
    s = {**PORTRAIT_BASE, "lines": {
        "m": {"row": 1, "stations": [{"name": "A"}, {"name": "B"}]},
        "near": {"from": {"line": "m", "station": "A"}, "row": 2, "stations": [{"name": "Near step"}]},
        "far": {"from": {"line": "m", "station": "B"}, "row": 3, "stations": [{"name": "Far step"}]}}}
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []
    assert s["lines"]["near"]["stations"][0].get("_push", 0) > 0
    near_x = s["lines"]["near"]["stations"][0]["_x"]
    assert near_x > s["lines"]["m"]["stations"][1]["_x"]


def _both_sides(case, tool):
    t = {"tool": "sometool"} if tool else {}

    def st(name, **kw):
        return {"name": name, **t, **kw}
    return {
        "feed and join": {"trunk": {"stations": [{"name": "T", "feeds": [{"line": "q", "station": "Q2"}]}]},
                          "lines": {"m": {"row": 0, "stations": [st("M")]},
                                    "q": {"row": 1, "stations": [st("Q1"), st("Q2")]},
                                    "jn": {"from": "input", "row": 2, "to": {"line": "q", "station": "Q2"},
                                           "stations": [st("J")]}}},
        "two branches": {"lines": {"m": {"row": 1, "stations": [st("A"), st("B")]},
                                   "l": {"from": {"line": "m", "station": "A"}, "row": 0.4, "stations": [st("L")]},
                                   "r": {"from": {"line": "m", "station": "A"}, "row": 2, "stations": [st("R")]}}},
        "branch and join": {"lines": {"m": {"row": 1, "stations": [st("A"), st("B"), st("C")]},
                                      "r": {"from": {"line": "m", "station": "B"}, "row": 2, "stations": [st("R")]},
                                      "j": {"from": "input", "row": -1, "to": {"line": "m", "station": "B"},
                                            "stations": [st("J")]}}},
        "feed and branch": {"lines": {"m": {"row": 1, "stations": [st("A", feeds=[{"line": "z", "station": "Z2"}]),
                                                                    st("B")]},
                                      "z": {"row": 2, "stations": [st("Z1"), st("Z2")]},
                                      "b": {"from": {"line": "m", "station": "A"}, "row": 0.4,
                                            "stations": [st("Bb")]}}},
    }[case]


@pytest.mark.parametrize("case", ["feed and join", "two branches", "branch and join", "feed and branch"])
@pytest.mark.parametrize("tool", [False, True])
def test_station_met_on_both_sides_keeps_its_label_clear(case, tool):
    """When lines meet a station on both sides, its label can't move out of the way, so the line on the label's
    side crosses the rows a little before (or after) the station and comes in with a short 45-degree leg."""
    s = {**PORTRAIT_BASE, **_both_sides(case, tool)}
    m = SubwayMap(s)
    m.lay_out()
    m.draw()
    assert slitherflow.check_overlaps(m.cv) == []
    paths = list(m.paths.values()) + [pts for pts, *_ in m.feeds]
    diagonal = [pts for pts in paths for a, b in zip(pts, pts[1:])
                if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6]
    assert len(diagonal) == 1


def _laid_out(lines, trunk=None, **more):
    s = {**PORTRAIT_BASE, "lines": lines, **more}
    if trunk:
        s["trunk"] = {"stations": trunk}
    m = SubwayMap(s)
    m.lay_out()
    m.draw()
    return m


@pytest.mark.parametrize("lines,trunk", [
    # two stations level with each other, each crossed by a branch from the other
    ({"a": {"row": -1, "stations": [{"name": "A"}]}, "b": {"row": 1, "stations": [{"name": "B"}]},
      "a2": {"from": {"line": "a", "station": "A"}, "row": 2, "stations": [{"name": "A2"}]},
      "b2": {"from": {"line": "b", "station": "B"}, "row": -2, "stations": [{"name": "B2"}]}}, None),
    # joins whose crossings run through each other's stations
    ({"x0": {"row": -1.5, "from": "input", "stations": [{"name": "A"}]},
      "x1": {"row": 4, "from": "T", "to": {"line": "x0", "station": "A"}, "stations": [{"name": "Q1"}]},
      "x3": {"row": 0.5, "from": "input", "to": {"line": "x1", "station": "Q1"},
             "stations": [{"name": "Q2"}, {"name": "Q3"}]}}, [{"name": "T"}]),
    # a branch crossing one way, a join crossing the other
    ({"t1": {"stations": [{"name": "M6"}, {"name": "M7"}]}, "t2": {"stations": [{"name": "M9"}, {"name": "M10"}]},
      "x0": {"row": 1.5, "from": {"line": "t1", "station": "M7"}, "stations": [{"name": "X0"}]},
      "x1": {"row": -1, "from": "T", "to": {"line": "t2", "station": "M10"}, "stations": [{"name": "X1"}]}},
     [{"name": "T"}]),
    # a hooked join (its crossing just before its target) and a branch crossing the other way
    ({"t0": {"stations": [{"name": "A0"}, {"name": "A1"}]}, "t1": {"stations": [{"name": "B0"}, {"name": "B1"}]},
      "x0": {"row": 3, "from": {"line": "t0", "station": "A1"}, "stations": [{"name": "X0"}]},
      "x1": {"row": -3, "from": "T", "to": {"line": "t1", "station": "B1"}, "stations": [{"name": "X1"}]},
      "x2": {"row": 2, "from": "input", "to": {"line": "t1", "station": "B1"}, "stations": [{"name": "X2"}]}},
     [{"name": "T"}]),
])
def test_pushing_crossed_stations_settles(lines, trunk):
    """Pushing stations out of the way of crossings must settle quickly, not push them past each other for ever."""
    m = _laid_out(lines, trunk)
    assert slitherflow.check_overlaps(m.cv) == []
    assert max(st["_x"] for ln in m.lines.values() for st in ln["stations"]) < 1000


def test_trunk_line_turn_keeps_clear_of_a_side_line_station():
    """A trunk line turning off to an outer row crosses the rows between; a station there is pushed past it."""
    m = _laid_out({"t0": {"row": -2, "stations": [{"name": "M"}]},
                   "x0": {"row": -1, "from": "input", "stations": [{"name": "Side step"}]}}, [{"name": "T"}])
    assert slitherflow.check_overlaps(m.cv) == []


@pytest.mark.parametrize("row", [0.5, 1])
def test_feed_lane_runs_clear_of_the_labels_beside_it(row):
    """A feed's lane runs just past the labels of the line it feeds; the rows are spaced to leave room for it."""
    m = _laid_out({"t0": {"row": 0, "stations": [{"name": "M4"}, {"name": "M5 Align reads"}, {"name": "M6"}]},
                   "x0": {"row": row, "from": {"line": "t0", "station": "M4"},
                          "stations": [{"name": "X7", "feeds": [{"line": "t0", "station": "M6"}]}]}})
    assert slitherflow.check_overlaps(m.cv) == []


def test_trunk_feed_lane_keeps_clear_of_a_row_it_passes():
    m = _laid_out({"t0": {"stations": [{"name": "M4"}]}, "t1": {"stations": [{"name": "M5"}]},
                   "x0": {"row": 1, "from": "input", "stations": [{"name": "X6"}, {"name": "X7 Call peaks"}]},
                   "x1": {"row": 2, "from": {"line": "x0", "station": "X6"}, "to": {"line": "t1", "station": "M5"},
                          "stations": [{"name": "X8"}]}},
                  [{"name": "T1"}, {"name": "T2", "feeds": [{"line": "x1", "station": "X8"}]}])
    assert slitherflow.check_overlaps(m.cv) == []


def test_trunk_feed_into_its_own_row_goes_out_to_a_lane_and_back():
    """A trunk station feeding the line that runs straight on from the trunk has no room between them for a lane,
    so the feed goes out to a lane beside the row and comes back in, clear of the trunk stations after it."""
    m = _laid_out({"t0": {"stations": [{"name": "M"}], "to": "terminus"}},
                  [{"name": "T1", "feeds": [{"line": "t0", "station": "M"}]}, {"name": "T3"}],
                  terminus={"name": "Done"})
    assert slitherflow.check_overlaps(m.cv) == []


def test_hook_counts_a_line_on_the_same_row_as_below_like_the_drawing_does():
    """The label side worked out before routing (for the hooks) must match the side the label is drawn on."""
    m = _laid_out({"t3": {"row": 3, "stations": [{"name": "M"}]},
                   "x1": {"row": -0.5, "from": {"line": "t3", "station": "M"}, "stations": [{"name": "X"}]},
                   "x2": {"row": 3, "from": "input", "to": {"line": "t3", "station": "M"},
                          "stations": [{"name": "J"}]}})
    st = m.lines["t3"]["stations"][0]
    assert st["_label_above"]                     # the joining line on row 3 counts as below, so the label moves up
    assert m._hook("t3", st, -0.5) > 0            # and the branch leaving upwards hooks round it
    assert not [p for p in slitherflow.check_overlaps(m.cv) if p.startswith("label 'M'")]


def test_landscape_pill_boxes_are_exact_with_a_fractional_gap():
    """The overlap check and the map's height use the trunk pills' exact boxes, not their rounded SVG text."""
    s = {"trunk": {"labels": "above", "stations": [{"name": "A"}]},
         "lines": {"a": {"row": 0, "stations": [{"name": "P"}]}, "b": {"row": 0, "stations": [{"name": "Q"}]}},
         "style": {"gap": 5.0137}}
    m = slitherflow.render(s)[1]
    box = next(b for b, _, d in m.stations if d == "station 'A'")
    assert box[3] - box[1] == pytest.approx(5.0137 + 26, abs=1e-9)
