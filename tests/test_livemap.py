"""The live map's page: where the stations and lines are, and the live layer added to the --html page."""
import json
import threading
import time
import urllib.request
import urllib.error
import re
import shutil
import subprocess

import pytest

import slitherflow
from conftest import DATA
from runlogs import LOCAL_RUN, SLURM_RUN
from slitherflow.follow import LocalLog
from slitherflow.livemap import LiveRun, start_live_server
from slitherflow.runstate import RunState
from slitherflow.interactive import rule_sources
from slitherflow.livemap import geometry, live_page, station_rules

# Three stations on one line, each naming its rule, as stations whose rules come from a module do.
SPEC_WITH_RULE_KEYS = {
    "title": "Toy",
    "trunk": {"stations": [{"name": "Trim", "rule": "trim_reads"}, {"name": "Alignment", "rule": "align"},
                           {"name": "Counting", "rule": "count"}], "lines": ["main"]},
    "lines": {"main": {"name": "Main", "row": 0, "stations": []}},
}

# The SVG of SPEC_WITH_RULE_KEYS, saved from the canvas before it recorded line colours (commit 8817054).
BASELINE_SVG = (DATA / "livemap_baseline.svg").read_text(encoding="utf-8")

SNAKEFILE = '''\
rule trim_reads:
    input: "data/{s}.fq"
    output: "trimmed/{s}.fq"
    shell: "cutadapt {input} > {output}"

rule align:
    input: "trimmed/{s}.fq"
    output: "aligned/{s}.bam"
    shell: "bwa mem {input} > {output}"
'''


@pytest.fixture
def project(tmp_path):
    (tmp_path / "Snakefile").write_text(SNAKEFILE, encoding="utf-8")       # no `count`: it is from a module
    return tmp_path


def test_stations_without_code_still_follow_their_rule(tmp_path):   # rules from a module
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    geo = geometry(m, sources={})
    assert set(geo["stations"]) == {"trim_reads", "align", "count"}


def test_hops_go_to_the_next_station():
    geo = geometry(slitherflow.draw(SPEC_WITH_RULE_KEYS), sources={})
    nxt = [h for h in geo["stations"]["trim_reads"]["hops"]]
    assert nxt and all(a < b for _, a, b, _ in nxt) and {h[3] for h in nxt} == {"align"}


def test_the_live_page_keeps_the_html_page_and_adds_the_layer(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    page = live_page(m, project, rule_sources(project), geometry(m, rule_sources(project)))
    assert 'class="sf-hot"' in page and 'id="sf-run"' in page
    assert "</script>" not in json.dumps(geometry(m, {})).replace("</", "<\\/")


def test_the_static_outputs_are_unchanged():
    assert slitherflow.draw(SPEC_WITH_RULE_KEYS).svg == BASELINE_SVG   # compute BASELINE_SVG on the branch point


# ---- more than the brief's four -----------------------------------------------------------------------------

def test_a_station_follows_its_rule_key_then_its_matched_rule_then_its_name():
    spec = {"trunk": {"stations": [{"name": "Trim reads"}, {"name": "Alignment", "rule": "align"},
                                   {"name": "Odd step"}], "lines": ["main"]},
            "lines": {"main": {"name": "Main", "row": 0, "stations": []}}}
    m = slitherflow.draw(spec)
    rules = station_rules(m, {"trim_reads": {}, "align": {}})
    assert set(rules) == {"trim_reads", "align", "Odd step"}
    assert all(len(boxes) == 1 and len(boxes[0]) == 4 for boxes in rules.values())


def test_a_rule_drawn_at_two_stations_has_both_boxes():
    spec = {"trunk": {"stations": [{"name": "Trim", "rule": "trim_reads"}, {"name": "Align", "rule": "align"},
                                   {"name": "Trim again", "rule": "trim_reads"}], "lines": ["main"]},
            "lines": {"main": {"name": "Main", "row": 0, "stations": []}}}
    m = slitherflow.draw(spec)
    assert len(station_rules(m, {})["trim_reads"]) == 2
    geo = geometry(m, {})
    assert len(geo["stations"]["trim_reads"]["boxes"]) == 2
    assert [h[3] for h in geo["stations"]["trim_reads"]["hops"]][0] == "align"


def test_label_boxes_are_not_station_boxes():
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    markers = {tuple(b) for b, _, _ in m.canvas.stations}
    assert all(tuple(b) in markers for boxes in station_rules(m, {}).values() for b in boxes)


def test_geometry_has_each_line_with_its_colour():
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    geo = geometry(m, {})
    assert len(geo["lines"]) == len(m.canvas.lines) == len(m.canvas.line_colours)
    assert all(re.fullmatch(r"#[0-9a-fA-F]{6}", ln["colour"]) for ln in geo["lines"])
    assert geo["width"] == m.canvas.s["line_width"]
    assert geo["stations"]["count"]["name"] == "Counting"
    json.dumps(geo)                                  # all plain JSON


def test_the_last_station_on_a_line_sends_nothing_nowhere():
    geo = geometry(slitherflow.draw(SPEC_WITH_RULE_KEYS), {})
    assert all(h[3] is not None for h in geo["stations"]["align"]["hops"])
    assert geo["stations"]["align"]["hops"][0][3] == "count"


def test_the_page_polls_state_and_keeps_the_plain_page(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    plain = m.html(project, sources, every_station=True)
    page = live_page(m, project, sources, geometry(m, sources))
    from slitherflow.livemap import LIVE_WORDING
    for was, now in LIVE_WORDING:                     # the live page's own words, back as the plain page has them
        assert page.count(now) == 1
        page = page.replace(now, was)
    from slitherflow.livemap import LIVE_CSS
    assert page.index(LIVE_CSS) < page.index("</head>")
    page = page.replace(LIVE_CSS, "", 1)
    head, _, tail = plain.rpartition("</body>")
    assert page.startswith(head) and page.endswith("</body>" + tail)
    assert 'fetch("state"' in page
    assert "data-rule" in page


def test_every_station_has_a_hover_area_on_the_live_page_only(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)                    # no code for `count`: it is from a module
    plain = m.html(project, sources)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'data-rule="count"' not in plain
    assert re.search(r'data-rule="count"[^>]*aria-label="Counting: show its jobs"', page)
    assert "<span>rule count</span>" in page
    assert 'aria-label="Trim: show its rule"' in page and page.count('class="sf-hot"') == 3


def test_a_station_with_no_code_on_the_plain_page_is_left_as_it_was(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    assert m.html(project, sources) == m.html(project, sources, every_station=False)
    assert m.html(project, sources).count('class="sf-hot"') == 2


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("c, started, want", [
    (None, False, "Waiting for the run…"),
    (None, True, "No jobs in this run"),
    ({"total": 0, "done": 0, "running": 0, "queued": 0, "failed": 0, "retried": 0}, True, "No jobs in this run"),
    ({"total": 80, "done": 52, "running": 6, "queued": 2, "failed": 0, "retried": 0}, True,
     "52 of 80 done · 6 running · 2 queued · 20 to come"),
    ({"total": 4, "done": 0, "running": 0, "queued": 0, "failed": 0, "retried": 0}, True, "0 of 4 done · 4 to come"),
    ({"total": 4, "done": 4, "running": 0, "queued": 0, "failed": 0, "retried": 0}, True, "4 of 4 done"),
    ({"total": 5, "done": 2, "running": 1, "queued": 0, "failed": 1, "retried": 2}, True,
     '2 of 5 done · 1 running · 1 to come · <span class="failed">1 failed</span> · 2 retried'),
    ({"total": 3, "done": 3, "running": 1, "queued": 0, "failed": 0, "retried": 0}, True,   # never below 0
     "3 of 3 done · 1 running"),
])
def test_a_rules_counts_for_its_panel(tmp_path, c, started, want):
    from slitherflow.livemap import COUNTS_JS
    js = COUNTS_JS + f"process.stdout.write(sfCounts({json.dumps(c)}, {json.dumps(started)}));"
    (tmp_path / "counts.js").write_text(js, encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "counts.js")], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert out.stdout == want


def test_a_station_name_cannot_end_the_script(project):
    spec = {"trunk": {"stations": [{"name": "</script><b>x", "rule": "trim_reads"}, {"name": "Alignment"}],
                      "lines": ["main"]}, "lines": {"main": {"name": "Main", "row": 0, "stations": []}}}
    m = slitherflow.draw(spec)
    sources = rule_sources(project)
    plain = m.html(project, sources)
    page = live_page(m, project, sources, geometry(m, sources))
    assert page.count("</script>") == plain.count("</script>") + 1


def test_no_less_than_sign_reaches_the_script_from_a_station_name(project):
    spec = {"trunk": {"stations": [{"name": "<!--<script>", "rule": "trim_reads"}, {"name": "Alignment"}],
                      "lines": ["main"]}, "lines": {"main": {"name": "Main", "row": 0, "stations": []}}}
    m = slitherflow.draw(spec)
    sources = rule_sources(project)
    geo = geometry(m, sources)
    page = live_page(m, project, sources, geo)
    script = page.rpartition("<script>")[2]
    assert "<!--" not in script and "<script" not in script
    data = script.split("const G = ", 1)[1].split(", NS = ", 1)[0]
    assert json.loads(data) == json.loads(json.dumps(geo))                 # still the same JSON


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_live_script_parses(project, tmp_path):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    script = re.findall(r"<script>(.*?)</script>", page, re.S)[-1]
    (tmp_path / "live.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", "--check", str(tmp_path / "live.js")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def _serve(run):
    srv = start_live_server("<html></html>", run, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_state_from_a_log_written_before_the_page_opened(tmp_path):   # Review Focus 3
    log = tmp_path / "run.log"
    log.write_text(LOCAL_RUN)
    run = LiveRun(LocalLog(log), RunState({"download", "make_samples"}), "auto", {"download", "make_samples"})
    srv, url = _serve(run)
    try:
        resp = urllib.request.urlopen(url + "/state")
        assert resp.headers["Cache-Control"] == "no-store"
        snap = json.load(resp)
        assert snap["done"] == 3 and snap["ended"] == "finished" and snap["connection"] is None
        assert urllib.request.urlopen(url + "/").headers["Content-Type"] == "text/html; charset=utf-8"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_slow_squeue_does_not_hold_up_the_page(tmp_path):            # Review Focus 4
    log = tmp_path / "run.log"
    log.write_text(SLURM_RUN)
    source = LocalLog(log)
    started, release = threading.Event(), threading.Event()

    def slow_run(cmd):
        started.set()
        release.wait(10)
        return ""
    source.run = slow_run
    run = LiveRun(source, RunState({"download"}), "slurm", {"download"})
    run.step(time.time())                                # learns the run ID: the Slurm scheduler now exists
    assert run.state.slurm_run_id
    srv, url = _serve(run)
    poller = threading.Thread(target=run.poll_queue, daemon=True)
    try:
        poller.start()
        assert started.wait(5)                           # poll() is inside the slow squeue
        t = time.time()
        json.load(urllib.request.urlopen(url + "/state"))
        assert time.time() - t < 1
    finally:
        release.set()
        poller.join(5)
        run.stop_queue_thread()
        srv.shutdown()
        srv.server_close()


def test_the_queue_interval_has_a_floor():
    assert LiveRun(LocalLog("x"), RunState(set()), "none", set(), queue_interval=2).queue_interval == 15


def test_slurm_kind_without_a_run_id_says_it_is_waiting(tmp_path):
    run = LiveRun(LocalLog(tmp_path / "none.log"), RunState({"a"}), "slurm", {"a"})
    assert run.snapshot(0)["queue_note"] == "waiting for the SLURM run ID"


def test_squeue_is_read_against_every_rule_of_the_run(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(SLURM_RUN.replace("prepare  ", "pre_merge").replace("Rule: prepare", "Rule: pre_merge"))
    source = LocalLog(log)
    source.run = lambda cmd: "1|RUNNING|rule_pre_merge\n2|PENDING|rule_merge\n"
    run = LiveRun(source, RunState({"merge"}), "slurm", {"merge"})
    run.step(time.time())
    run.poll_queue()
    snap = run.snapshot(time.time())
    assert snap["rules"]["merge"]["running"] == 0 and snap["rules"]["merge"]["queued"] == 1
    assert (snap["queued"], snap["running"], snap["from_scheduler"]) == (1, 1, True)


def test_the_help_says_what_to_come_means(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    help_box = page.split('<div id="help"', 1)[1].split("</div>", 1)[0]
    assert "<b>To come</b>" in help_box and "<b>Queued</b>" in help_box
    assert "To come" not in m.html(project, sources)


def test_the_live_page_says_a_panel_shows_jobs_and_code_on_asking(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert "<dt>See a step's jobs</dt>" in page and "<dt>See a step's code</dt>" not in page
    assert "Point at a station to see its jobs" in page
    assert '"panel-code"' in page and "#panel:not(.code) #panel-body" in page


def test_the_live_page_drops_what_only_the_plain_page_needs(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert "Share a step" in m.html(project, sources) and "Share a step" not in page
    assert "#panel-link { display: none; }" in page


def test_with_a_repo_the_link_to_the_code_stays_while_the_code_is_hidden(project):
    m = slitherflow.draw({**SPEC_WITH_RULE_KEYS, "repo": {"url": "https://github.com/me/pipe", "ref": "main"}})
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'href="https://github.com/me/pipe/blob/main/Snakefile#L1"' in page
    assert ".sf-counts + .sf-head:has(a) { display: flex;" in page
