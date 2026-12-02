"""Portrait maps: `orientation: portrait` (or --portrait) draws the same layout running down the page."""
import re

import pytest
import yaml

import slitherflow
from conftest import EXAMPLES
from slitherflow.preview import LivePreview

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
    w, h = size(svg)
    assert h > w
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


def test_station_crossed_from_both_sides_is_pushed_along():
    """A label crossed by branches on both sides can't switch out of the way, so the station moves further on."""
    s = {**PORTRAIT_BASE, "lines": {
        "m": {"row": 1, "stations": [{"name": "A"}, {"name": "B"}, {"name": "A rather long station name crossed twice", "tool": "x"}]},
        "up": {"from": {"line": "m", "station": "A"}, "row": 2, "stations": [{"name": "Up"}]},
        "dn": {"from": {"line": "m", "station": "B"}, "row": 0.3, "stations": [{"name": "Dn"}]}}}
    _, cv = slitherflow.render(s)
    assert slitherflow.check_overlaps(cv) == []
    assert s["lines"]["m"]["stations"][2].get("_push", 0) > 0


def test_landscape_pill_boxes_are_exact_with_a_fractional_gap():
    """The overlap check and the map's height use the trunk pills' exact boxes, not their rounded SVG text."""
    s = {"trunk": {"labels": "above", "stations": [{"name": "A"}]},
         "lines": {"a": {"row": 0, "stations": [{"name": "P"}]}, "b": {"row": 0, "stations": [{"name": "Q"}]}},
         "style": {"gap": 5.0137}}
    m = slitherflow.render(s)[1]
    box = next(b for b, _, d in m.stations if d == "station 'A'")
    assert box[3] - box[1] == pytest.approx(5.0137 + 26, abs=1e-9)
