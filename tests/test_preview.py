"""`slitherflow preview`: redraws when the spec changes, reports errors instead of crashing, and serves the page."""
import json
import os
import threading
import urllib.request

from slitherflow.preview import LivePreview, start_server
from conftest import EXAMPLES

SPEC_TEXT = (EXAMPLES / "cutrun" / "cutrun.yaml").read_text(encoding="utf-8")


def save(path, text, tick=[0]):
    """Write the spec and give it a new modified time, as an editor's save would (some filesystems are coarse)."""
    path.write_text(text, encoding="utf-8")
    tick[0] += 1
    os.utime(path, ns=(tick[0] * 10**9, tick[0] * 10**9))


def test_redraws_only_when_the_spec_changes(tmp_path):
    path = tmp_path / "map.yaml"
    save(path, SPEC_TEXT)
    preview = LivePreview(path)
    first = preview.state()
    assert first["version"] == 1 and first["svg"].startswith("<svg") and first["problems"] == []
    assert preview.state()["version"] == 1                       # nothing saved: no redraw
    save(path, SPEC_TEXT.replace('title: "GDSC-CUT&RUN pipeline"', 'title: "Edited"'))
    second = preview.state()
    assert second["version"] == 2 and ">Edited<" in second["svg"]


def test_bad_specs_are_reported_not_raised(tmp_path):
    path = tmp_path / "map.yaml"
    save(path, SPEC_TEXT.replace('from: "Trimming"', 'from: "Nowhere"'))
    assert "is not 'trunk', 'input', a trunk station name" in LivePreview(path).state()["error"]
    save(path, "lines: {a: [unclosed\n")
    assert "isn't valid YAML" in LivePreview(path).state()["error"]
    save(path, "lines:\n  a: {stations: [{tool: no-name}]}\n")      # half-typed: a station without a name
    assert "KeyError" in LivePreview(path).state()["error"]
    assert "not found" in LivePreview(tmp_path / "missing.yaml").state()["error"]


def test_theme_and_palette_apply(tmp_path):
    path = tmp_path / "map.yaml"
    save(path, "lines:\n  a: {stations: [{name: Counts}]}\n")     # no colour of its own, so the palette shows
    state = LivePreview(path, palette="ibm", theme="auto").state()
    assert "prefers-color-scheme" in state["svg"] and "#648FFF" in state["svg"]


def test_server_serves_the_page_and_state(tmp_path):
    path = tmp_path / "map.yaml"
    save(path, SPEC_TEXT)
    server = start_server(LivePreview(path), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read().decode("utf-8")
        assert "map.yaml · slitherFlow preview" in page
        state = json.loads(urllib.request.urlopen(base + "/state?have=0").read())
        assert state["version"] == 1 and "svg" in state and state["trunk_y"] > 0
        again = json.loads(urllib.request.urlopen(base + "/state?have=1").read())
        assert again == {"version": 1}                          # up to date: the map isn't sent again
    finally:
        server.shutdown()
        server.server_close()
