"""Themes (light, dark, auto), the --theme flag, and drawing maps from Python with `slitherflow.draw`."""
import copy
import re

import pytest
import yaml

import slitherflow
from conftest import EXAMPLES

SPEC_PATH = EXAMPLES / "cutrun" / "cutrun.yaml"
LIGHT, DARK = slitherflow.THEMES["light"], slitherflow.THEMES["dark"]


def spec():
    return yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))


def test_light_is_the_default_and_matches_the_committed_map():
    committed = SPEC_PATH.with_suffix(".svg").read_text(encoding="utf-8")
    assert slitherflow.draw(SPEC_PATH).svg == committed
    assert slitherflow.draw(SPEC_PATH, theme="light").svg == committed


def test_dark_uses_only_dark_colours():
    svg = slitherflow.draw(SPEC_PATH, theme="dark").svg
    assert f'fill="{DARK["background"]}"' in svg and f'stroke="{DARK["ink"]}"' in svg
    svg = re.sub(r'<text[^>]*fill="#ffffff"[^>]*>[^<]*</text>', "", svg)   # file-type tags stay white in any theme
    for role in ("background", "ink", "muted", "faint", "rule"):
        assert LIGHT[role] not in svg, f"light {role} colour left in a dark map"
    assert "<style>" not in svg                       # dark is drawn directly, so PNG and PDF are dark too


def test_auto_draws_light_with_a_dark_mode_stylesheet():
    svg = slitherflow.draw(SPEC_PATH, theme="auto").svg
    assert "@media (prefers-color-scheme: dark)" in svg
    assert f".fill-background {{ fill: {DARK['background']} }}" in svg
    assert f'fill="{LIGHT["background"]}" class="fill-background"' in svg      # light until the viewer is dark
    assert 'class="fill-background stroke-ink"' in svg                       # stations: both colours switch


def test_theme_from_the_spec_and_flag_wins():
    s = spec()
    s["theme"] = "dark"
    assert DARK["background"] in slitherflow.draw(s).svg
    assert DARK["background"] not in slitherflow.draw(s, theme="light").svg


def test_theme_does_not_move_anything():
    light, dark = slitherflow.draw(SPEC_PATH), slitherflow.draw(SPEC_PATH, theme="dark")
    assert light.canvas.texts == dark.canvas.texts and light.canvas.lines == dark.canvas.lines
    assert dark.problems == []


def test_unknown_theme_is_rejected():
    s = spec()
    s["theme"] = "neon"
    with pytest.raises(SystemExit, match="theme 'neon' is not one of"):
        slitherflow.draw(s)


def test_style_overrides_still_win_over_the_theme():
    s = spec()
    s["theme"], s["style"] = "dark", {"ink": "#ff00ff"}
    assert 'stroke="#ff00ff"' in slitherflow.draw(s).svg


def test_draw_leaves_a_dict_spec_unchanged():
    s = spec()
    before = copy.deepcopy(s)
    first = slitherflow.draw(s)
    assert s == before                                # render's working keys (_x, _push, ...) stay out of it
    assert slitherflow.draw(s).svg == first.svg       # so drawing it again gives the same map


def test_map_displays_itself_in_jupyter():
    m = slitherflow.draw(SPEC_PATH)
    assert m._repr_svg_() == m.svg and m.svg.startswith("<svg")


def test_map_save_svg_and_rejects_unknown_formats(tmp_path):
    m = slitherflow.draw(SPEC_PATH)
    assert m.save(tmp_path / "map.svg").read_text(encoding="utf-8") == m.svg
    with pytest.raises(ValueError, match="use .svg, .png, .pdf or .html"):
        m.save(tmp_path / "map.jpg")


def test_load_spec_rejects_a_file_that_is_not_a_spec(tmp_path):
    path = tmp_path / "empty.yaml"
    path.write_text("just a string\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="is not a map spec"):
        slitherflow.load_spec(path)


def test_theme_flag(tmp_path):
    out = tmp_path / "map.svg"
    slitherflow.main(["render", str(SPEC_PATH), "-o", str(out), "--theme", "dark"])
    assert DARK["background"] in out.read_text(encoding="utf-8")
    slitherflow.main(["render", str(SPEC_PATH), "-o", str(out), "--theme", "auto"])
    assert "prefers-color-scheme" in out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        slitherflow.main(["render", str(SPEC_PATH), "-o", str(out), "--theme", "neon"])
