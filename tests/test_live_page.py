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
from live_runlogs import LOCAL_RUN, SLURM_MESSAGES, SLURM_RUN
from slitherflow.live.follow import LocalLog, open_log
from slitherflow.live.run import LiveRun
from slitherflow.live.server import start_live_server
from slitherflow.live.runstate import RunState
from slitherflow.page import rule_sources
from slitherflow.live.geometry import geometry, station_rules
from slitherflow.live.page import LIVE_CSS, frozen_page, live_page

# Three stations on one line, each naming its rule, as stations whose rules come from a module do.
SPEC_WITH_RULE_KEYS = {
    "title": "Toy",
    "trunk": {"stations": [{"name": "Trim", "rule": "trim_reads"}, {"name": "Alignment", "rule": "align"},
                           {"name": "Counting", "rule": "count"}], "lines": ["main"]},
    "lines": {"main": {"name": "Main", "row": 0, "stations": []}},
}

# The SVG of SPEC_WITH_RULE_KEYS, saved from the canvas before it recorded line colors (commit 8817054).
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


def test_white_labels_on_file_icons_get_no_halo():      # in light mode it is white too, and hid "FASTQ"
    m = slitherflow.draw({**SPEC_WITH_RULE_KEYS, "input": {"label": "Input", "file": "FASTQ"}}, theme="auto")
    assert re.search(r'<text[^>]*fill="#ffffff"[^>]*>FASTQ<', m.svg)
    assert '#map svg > text:not([fill="#ffffff"]) { paint-order: stroke' in LIVE_CSS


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


def test_geometry_has_each_line_with_its_color():
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    geo = geometry(m, {})
    assert len(geo["lines"]) == len(m.canvas.lines) == len(m.canvas.line_colors)
    assert all(re.fullmatch(r"#[0-9a-fA-F]{6}", ln["color"]) for ln in geo["lines"])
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
    from slitherflow.live.page import LIVE_WORDING
    for was, now in LIVE_WORDING:                     # the live page's own words, back as the plain page has them
        assert page.count(now) == 1
        page = page.replace(now, was)
    from slitherflow.live.page import LIVE_CSS
    assert page.index(LIVE_CSS) < page.index("</head>")
    page = page.replace(LIVE_CSS, "", 1)
    head, _, tail = plain.rpartition("</body>")
    assert page.startswith(head) and page.endswith("</body>" + tail)
    assert 'fetch(stateUrl()' in page and 'return q ? "state?" + q : "state"' in page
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
    from slitherflow.live.page import COUNTS_JS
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


def test_only_requests_to_this_computer_by_name_are_answered(tmp_path):      # not a site's own name: DNS rebinding
    run = LiveRun(LocalLog(tmp_path / "run.log"), RunState(set()), "none", set())
    srv, url = _serve(run)
    port = srv.server_address[1]

    def ask(host, path):
        return urllib.request.urlopen(urllib.request.Request(url + path, headers={"Host": host})).status
    try:
        for host in (f"127.0.0.1:{port}", f"localhost:{port}", f"LOCALHOST:{port}", "localhost"):
            assert ask(host, "/state") == 200
        for host in (f"evil.example:{port}", "evil.example", "localhost.evil.example", f"127.0.0.1.evil.example:{port}", ""):
            for path in ("/", "/state", "/joblog?id=1", "/snapshot.html"):
                with pytest.raises(urllib.error.HTTPError) as e:
                    ask(host, path)
                assert e.value.code == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_log_with_only_prefixed_lines_ends_once_it_is_quiet(tmp_path):
    p = tmp_path / "run.log"
    only = "".join(f"INFO:snakemake.logging:{m}\n" for m in SLURM_MESSAGES)
    p.write_text(only)
    source = LocalLog(p)
    run = LiveRun(source, RunState({"merge"}), "none", {"merge"})
    run.step(1000)
    run.step(1002)
    assert run.snapshot(1002)["ended"] is None               # its last message may yet have a plain twin
    source.status = "lost the connection"
    run.step(1010)
    assert run.snapshot(1010)["ended"] is None               # nor is a lost connection the log being quiet
    source.status = None
    run.step(1011)
    assert run.snapshot(1011)["ended"] == "finished"


def test_every_running_job_is_counted_once_the_log_is_quiet(tmp_path):
    p = tmp_path / "run.log"
    stats = "Job stats:\njob      count\n-----  -------\nalign        2\ntotal        2\n\n"
    p.write_text(stats + "".join(f"[Mon Dec 28 10:09:30 2026]\nlocalrule align:\n    output: {s}.txt\n    jobid: {n}\n"
                                 f"    wildcards: s={s}\n" for n, s in [(1, "a"), (2, "b")]))
    run = LiveRun(LocalLog(p), RunState({"align"}), "none", {"align"})

    def running(now):
        run.step(now)
        return run.snapshot(now)["rules"]["align"]["running"]

    assert running(1000) == 1                                # the second block may still be being written
    assert running(1003) == 2
    with p.open("a") as f:
        f.write("[Mon Dec 28 10:09:40 2026]\nFinished jobid: 1 (Rule: align)\n1 of 2 steps (50%) done\n")
    assert running(1010) == 1                                # one job on its own is counted too
    assert running(1020) == 1


def test_a_plain_twin_that_comes_a_little_later_is_not_counted_twice(tmp_path):
    p = tmp_path / "run.log"
    source = LocalLog(p)
    run, seen = LiveRun(source, RunState({"x"}), "none", {"x"}), []
    apply = run.state.apply
    run.state.apply = lambda events, received: seen.extend(events) or apply(events, received)
    p.write_text("INFO:snakemake.logging:Finished jobid: 3 (Rule: x)\n")
    run.step(1000)
    run.step(1001)
    with open(p, "a") as f:
        f.write("Finished jobid: 3 (Rule: x)\n")
    run.step(1002)
    run.step(1010)
    assert [e["t"] for e in seen] == ["done"]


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


# ---- /details ------------------------------------------------------------------------------------------------
DETAILS_LOG = """\
SLURM run ID: 0b1c2d3e-0000-4000-8000-00000000abcd
Job stats:
job      count
-----  -------
align        2
total        2

Job 1 has been submitted with SLURM jobid 600 (log: .snakemake/slurm_logs/rule_align/600.log).
Job 2 has been submitted with SLURM jobid 601 (log: .snakemake/slurm_logs/rule_align/601.log).
"""
SACCT_OUT = "600|COMPLETED|00:10:00|01:00:00|4|8G||\n600.batch|COMPLETED|00:10:00||4||5G|00:20:00\n"


def _details_run(tmp_path, kind="slurm", run_cmd=None, log=DETAILS_LOG):
    p = tmp_path / "run.log"
    p.write_text(log)
    source = LocalLog(p)
    calls = []

    def fake(cmd):
        calls.append(cmd)
        return run_cmd(cmd) if run_cmd else (SACCT_OUT if cmd.startswith("sacct") else "")
    source.run = fake
    ends, tail = source.ends, source.tail                # reading the files the log names counts too
    source.ends = lambda paths: calls.append(paths) or ends(paths)
    source.tail = lambda *args: calls.append(args) or tail(*args)
    run = LiveRun(source, RunState({"align"}), kind, {"align"})
    run.step(time.time())
    return run, calls


def test_details_for_an_unknown_rule_is_none_and_404(tmp_path):
    run, _ = _details_run(tmp_path)
    assert run.details("nope", usage=False) is None
    srv, url = _serve(run)
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(url + "/details?rule=nope")
        assert e.value.code == 404
        d = json.load(urllib.request.urlopen(url + "/details?rule=align&usage=1"))
        assert d["fetched"] and next(j for j in d["jobs"] if j["id"] == "600")["max_rss"] == 5 << 30
    finally:
        srv.shutdown()
        srv.server_close()


def test_details_without_usage_runs_nothing(tmp_path):
    run, calls = _details_run(tmp_path)
    d = run.details("align", usage=False)
    assert [j["id"] for j in d["jobs"]] == ["601", "600"] and d["fetched"] is None and calls == []


def test_details_on_a_local_run_says_slurm_is_needed(tmp_path):
    run, calls = _details_run(tmp_path, kind="none", log=LOCAL_RUN)
    d = run.details("download", usage=True)
    assert "needs SLURM" in d["note"] and not any(c.startswith(("sacct", "sstat")) for c in calls)


def test_a_failed_sacct_is_a_note(tmp_path):
    def boom(cmd):
        raise subprocess.CalledProcessError(1, cmd, stderr=b"sacct: error: slurmdbd down")
    run, _ = _details_run(tmp_path, run_cmd=boom)
    d = run.details("align", usage=True)
    assert d["note"].startswith("could not read job details") and len(d["jobs"]) == 2


def test_details_usage_is_fetched_once_for_two_requests_and_cached(tmp_path):
    gate = threading.Event()

    def slow(cmd):
        if cmd.startswith("sacct"):
            gate.wait(5)
            return SACCT_OUT
        return ""
    run, calls = _details_run(tmp_path, run_cmd=slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(run.details("align", usage=True))) for _ in range(2)]
    for t in ts:
        t.start()
    time.sleep(0.2)
    gate.set()
    for t in ts:
        t.join(5)
    run.details("align", usage=True)                     # within 60 s: from the cache
    assert sum(c.startswith("sacct") for c in calls) == 1 and len(out) == 2 and all(d["fetched"] for d in out)


def test_a_hanging_sacct_does_not_hold_up_state(tmp_path):
    started, release = threading.Event(), threading.Event()

    def hang(cmd):
        if cmd.startswith("sacct"):
            started.set()
            release.wait(10)
        return ""
    run, _ = _details_run(tmp_path, run_cmd=hang)
    srv, url = _serve(run)
    t = threading.Thread(target=lambda: run.details("align", usage=True), daemon=True)
    try:
        t.start()
        assert started.wait(5)
        t0 = time.time()
        json.load(urllib.request.urlopen(url + "/state"))
        json.load(urllib.request.urlopen(url + "/details?rule=align"))
        assert time.time() - t0 < 1
    finally:
        release.set()
        t.join(5)
        srv.shutdown()
        srv.server_close()


def test_state_and_the_queue_never_run_sacct(tmp_path):
    run, calls = _details_run(tmp_path)
    srv, url = _serve(run)
    try:
        for _ in range(3):
            json.load(urllib.request.urlopen(url + "/state"))
            run.poll_queue()
            json.load(urllib.request.urlopen(url + "/details?rule=align"))
    finally:
        srv.shutdown()
        srv.server_close()
    assert calls and all(c.startswith("squeue") for c in calls)


# ---- the Details section -------------------------------------------------------------------------------------
GiB = 1 << 30
CANNED = {"rule": "star_align", "asked": {"cpus": 8, "mem": 32 * GiB, "limit": 14400},
          "jobs": [{"id": "7000123", "state": "running", "slurm_state": "RUNNING", "attempt": 1,
                    "group": "per_sample_bam", "rules": ["index_bam", "shrink_bam", "star_align"], "reason": None,
                    "elapsed": 13500, "limit": 14400, "cpus": 8, "mem_req": 32 * GiB, "max_rss": 21 * GiB,
                    "cpu_time": None},
                   {"id": "7000130", "state": "queued", "slurm_state": "PENDING", "attempt": 1, "group": None,
                    "rules": None, "reason": "Priority", "elapsed": 0, "limit": 14400, "cpus": 8,
                    "mem_req": 32 * GiB, "max_rss": None, "cpu_time": None},
                   {"id": "7000100", "state": "failed", "slurm_state": "OUT_OF_MEMORY", "attempt": 1, "group": None,
                    "rules": None, "reason": None, "elapsed": 600, "limit": 14400, "cpus": 8, "mem_req": 32 * GiB,
                    "max_rss": 32 * GiB, "cpu_time": 1200}],
          "typical": 3120, "longest": 5410, "peak": 32 * GiB, "eta": 3000, "shared": True,
          "note": None, "fetched": 1, "more": 0}


def _node(tmp_path, js):
    from slitherflow.live.page import DETAILS_JS, LABELS_JS
    (tmp_path / "d.js").write_text("const esc = t => String(t);\n" + DETAILS_JS + LABELS_JS + js, encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "d.js")], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_details_render(tmp_path):
    html = _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false));")
    assert "Asked for" in html and "8 cores · 32 GB · 4:00:00" in html
    assert "for the group" in html and "group per_sample_bam (3 rules)" in html
    assert "Priority" in html and "out of memory" in html
    assert html.count('class="amber"') >= 2            # 3:45 of 4:00, and 32 GB of 32 GB
    assert "done in about 50 min" in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_about_rounds(tmp_path):
    out = _node(tmp_path, "process.stdout.write([60, 1000, 3000, 11700, 7200].map(sfAbout).join('|'));")
    assert out == "5 min|15 min|50 min|3 h 15 min|2 h"


def test_details_button_on_the_live_page_only(project):
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    sources = rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert "panel-details" in page and "details?rule=" in page and "<dt>Details</dt>" in page


def test_details_reads_the_log_first(tmp_path):
    p = tmp_path / "run.log"
    p.write_text("")
    run = LiveRun(LocalLog(p), RunState({"align"}), "slurm", {"align"})
    p.write_text(DETAILS_LOG)
    srv, url = _serve(run)
    try:
        d = json.load(urllib.request.urlopen(url + "/details?rule=align"))
    finally:
        srv.shutdown()
        srv.server_close()
    assert [j["id"] for j in d["jobs"]] == ["601", "600"] and d["note"] is None


def _job(i, state="running", elapsed=600, rss=None, slurm_state=None):
    return {"id": str(7000000 + i), "state": state, "slurm_state": slurm_state, "attempt": 1, "group": None,
            "rules": None, "reason": None, "elapsed": elapsed, "limit": 3600, "cpus": 1, "mem_req": 4 * GiB,
            "max_rss": rss, "cpu_time": None}


MANY = {"rule": "a", "asked": {"cpus": 1, "mem": 4 * GiB, "limit": 3600}, "typical": None, "longest": None,
        "peak": None, "eta": None, "shared": False, "note": None, "fetched": 1, "more": 0,
        "jobs": [_job(i, elapsed=60 * (i % 50)) for i in range(150)]                 # ids rise, times don't
                + [_job(150, rss=int(3.9 * GiB)), _job(151, "failed", 100, slurm_state="TIMEOUT"),
                   _job(152, "done", 500)]}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_many_running_jobs_are_summed_up_and_the_riskiest_shown(tmp_path):
    html = _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(MANY)}, false));")
    assert "151 · 0:00:00 to 0:49:00 in (median" in html and "1 near a limit" in html
    run_line = html.split("<th>Running</th>")[1].split("</tr>")[0]
    assert run_line.index("7000150") < run_line.index("7000049")       # near its memory, then the longest in


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_job_table_puts_failed_then_riskiest_running_first(tmp_path):
    html = _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(MANY)}, false));")
    rows = re.findall(r'<tr class="(\w+)"><td>(\d+)', html)
    assert rows[0] == ("failed", "7000151") and rows[1] == ("running", "7000150")
    assert rows[2][1] in ("7000049", "7000099", "7000149") and len(rows) == 20


def test_details_asks_sacct_about_at_most_200_jobs_and_sends_200_rows(tmp_path):
    lines = "".join(f"Job {i} has been submitted with SLURM jobid {5000 + i} "
                    f"(log: .snakemake/slurm_logs/rule_align/{5000 + i}.log).\n" for i in range(450))
    log = DETAILS_LOG.split("Job 1 has")[0].replace("align        2\ntotal        2", "align      450\ntotal      450")
    run, calls = _details_run(tmp_path, log=log + lines)
    d = run.details("align", usage=True)
    asked = [i for c in calls if c.startswith("sacct") for i in c.split(" -j ")[1].split()[0].split(",")]
    assert len(asked) == 200 and asked[0] == "5449" and d["more"] == 250
    assert len(d["jobs"]) == 200 and d["rows_total"] == 450
    assert len(run.details("align", usage=False, rows=400)["jobs"]) == 400


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_details_use_the_servers_sums_and_offer_more(tmp_path):
    d = dict(MANY, jobs=MANY["jobs"][:200], rows_total=900, more=700,
             running={"n": 640, "min": 0, "max": 3500, "median": 1800, "near": 12}, waiting={"Resources": 30})
    html = _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(d)}, true));")
    assert "640 · 0:00:00 to 0:58:20 in (median 0:30:00)" in html and "12 near a limit" in html
    assert "30 · Resources" in html and "Show more (153 of 900)" in html
    assert "Usage for the 200 jobs most worth checking; 700 more without it" in html


def test_geometry_gives_each_station_its_labels():
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS)
    geo = geometry(m, {})
    for st in geo["stations"].values():
        assert st["labels"] and all(len(b) == 4 for b in st["labels"])
    assert sorted(b for st in geo["stations"].values() for b in st["labels"]) == sorted(geo["labels"])


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_small_labels_grow_to_a_readable_size(tmp_path):
    # a 15-unit name at 1, 0.7, 0.5 and 0.1 px per unit: left alone from 10 px up, else 12 px, at most 4 times
    out = _node(tmp_path, "process.stdout.write([1, 0.7, 0.5, 0.1].map(k => sfGrow(15, k)).join('|'));")
    assert [round(float(v), 2) for v in out.split("|")] == [1, 1, 1.6, 4]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_more_urgent_label_grows_where_two_would_collide(tmp_path):
    labels = [{"id": "queued", "box": [0, 10, 100, 25], "at": [50, 10], "rank": 1},
              {"id": "failed", "box": [106, 10, 206, 25], "at": [156, 10], "rank": 3},
              {"id": "far", "box": [600, 10, 700, 25], "at": [650, 10], "rank": 2},
              {"id": "idle", "box": [900, 10, 1000, 25], "at": [950, 10], "rank": 0}]
    out = json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfPick({json.dumps(labels)}, 2)));"))
    assert sorted(out) == ["failed", "far"]           # the queued one would run into the failed one; idle: no need
    assert out["failed"] == [56, 10, 256, 40]         # grown away from its station, about the point facing it
    assert json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfPick({json.dumps(labels)}, 1)));")) == {}


def test_running_stations_glow_on_the_live_page_only(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert ".glow.running" in page and "sfPick" in page
    assert re.search(r"prefers-reduced-motion: reduce\)\s*{[^}]*\.glow\.running[^}]*animation: none", page)
    assert ".glow.running" not in m.html(project, sources) and "sfPick" not in m.html(project, sources)


def test_live_follows_the_viewers_setting_unless_told_a_theme():
    from slitherflow.live.page import start_theme
    assert start_theme({}, None) == "auto"
    assert start_theme({"theme": "dark"}, None) == "dark"
    assert start_theme({"theme": "dark"}, "light") == "light"


def test_the_live_page_can_switch_between_light_and_dark(project):
    sources = rule_sources(project)
    m = slitherflow.draw(SPEC_WITH_RULE_KEYS, theme="auto")
    page = live_page(m, project, sources, geometry(m, sources), theme="dark")
    assert 'id="sf-theme"' in page and "Light or dark" in page
    assert ':root.dark .fill-ink { fill: #e6edf3 }' in page and ':root.light .fill-ink { fill: #1f2328 }' in page
    assert 'sessionStorage.getItem("sf-theme") || "dark"' in page
    assert page.index('sessionStorage.getItem("sf-theme")') < page.index("</head>")    # before anything is painted
    fixed = slitherflow.draw(SPEC_WITH_RULE_KEYS)       # a map in fixed colors can't switch: no button
    assert 'id="sf-theme"' not in live_page(fixed, project, sources, geometry(fixed, sources))
    assert "sf-theme" not in m.html(project, sources)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_station_whose_total_may_grow_says_at_least(tmp_path):
    from slitherflow.live.page import COUNTS_JS
    (tmp_path / "c.js").write_text(COUNTS_JS + 'process.stdout.write(sfCounts({total: 31, done: 31, running: 0, '
                                   'queued: 0, failed: 0, retried: 0, more: true}, true));', encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "c.js")], capture_output=True, text=True, encoding="utf-8")
    assert out.stdout == "31 of at least 31 done"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_wide_map_opens_filling_the_height_where_the_jobs_are(tmp_path):
    whole = {"x": 0, "y": 0, "w": 3000, "h": 1000}
    def at(w, h, xs):
        return json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfStart({json.dumps(whole)}, {w}, {h}, {xs})));"))
    assert at(1400, 800, [1500, 1700]) == {"scale": 0.8, "x": 725, "y": 0}      # 1750 units across, about 1600
    assert at(1400, 800, []) == {"scale": 0.8, "x": 0, "y": 0}                  # nothing running: the start
    assert at(1400, 800, [2950]) == {"scale": 0.8, "x": 1250, "y": 0}           # never past the end
    assert at(1400, 480, [100]) is None                 # the whole map nearly fills this window: leave it
    small = {"x": 0, "y": 0, "w": 900, "h": 200}        # a small wide map isn't blown up past 1.5 px a unit
    out = json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfStart({json.dumps(small)}, 800, 600, [])));"))
    assert out == {"scale": 1.5, "x": 0, "y": -100}


def test_the_live_page_can_move_the_view_and_the_plain_page_is_untouched(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert page.count("window.sfView = {") == 1 and page.count("window.sfView.slack(") == 1
    assert "sfView" not in m.html(project, sources)


# ---- Notify --------------------------------------------------------------------------------------------------
def _snap(done, failed=0, ended=None, total=40, rules=None):
    return {"total": total, "done": done, "failed": failed, "ended": ended, "rules": rules or {}}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_tab_title_shows_progress_and_a_mark_for_failed_or_finished(tmp_path):
    snaps = [None, _snap(0, total=0), _snap(15), _snap(15, failed=1), _snap(40, ended="finished"),
             _snap(40, failed=1, ended="finished"), _snap(15, ended="failed"), _snap(15, ended="stopped")]
    out = json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify({json.dumps(snaps)}.map(s => sfTitle(s, 'Toy'))));"))
    assert out == ["Toy", "Toy", "38% · Toy", "✗ 38% · Toy", "✓ 100% · Toy", "✗ 100% · Toy", "✗ 38% · Toy", "✗ 38% · Toy"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_news_is_more_failed_jobs_and_the_end_of_the_run_and_never_the_first_snapshot(tmp_path):
    names = {"trim_reads": "Trim", "align": "Alignment"}
    def rules(trim=0, align=0, other=0):
        return {"align": {"failed": align}, "trim_reads": {"failed": trim}, "not_drawn": {"failed": other}}
    def news(prev, snap):
        return json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfNews({json.dumps(prev)}, "
                                          f"{json.dumps(snap)}, {json.dumps(names)})));"))
    assert news(None, _snap(40, failed=2, ended="failed", rules=rules(align=2))) == []     # there when the page opened
    assert news(_snap(10, rules=rules()), _snap(12, rules=rules())) == []
    assert news(_snap(10, rules=rules()), _snap(12, failed=1, rules=rules(align=1))) == [
        {"title": "1 job failed at Alignment", "body": "1 failed so far · 12 of 40 jobs done"}]
    assert news(_snap(12, failed=1, rules=rules(align=1)), _snap(12, failed=4, rules=rules(trim=1, align=3)))[0]["title"] \
        == "3 jobs failed at Trim, Alignment"                                              # in the map's order
    assert news(_snap(12, failed=1, rules=rules(align=1)), _snap(13, failed=1, rules=rules(align=1))) == []
    # a rule that isn't on the map has no station to name
    assert news(_snap(12, rules={}), _snap(12, failed=1, rules={}))[0]["title"] == "1 job failed"
    assert news(_snap(39, rules=rules()), _snap(40, ended="finished", rules=rules())) == [
        {"title": "The run finished", "body": "40 of 40 jobs done"}]
    assert news(_snap(40, ended="finished", rules=rules()), _snap(40, ended="finished", rules=rules())) == []   # once
    both = news(_snap(12, rules=rules()), _snap(12, failed=1, ended="failed", rules=rules(trim=1)))
    assert [n["title"] for n in both] == ["1 job failed at Trim", "The run failed"]
    assert both[1]["body"] == "12 of 40 jobs done · 1 failed"
    assert news(_snap(12, rules=rules()), _snap(12, ended="stopped", rules=rules()))[0]["title"] == "The run was stopped"
    # a filter: the rules' counts are one sample's, the failures the whole run's, so no station can be named
    filtered = {**_snap(12, failed=1, rules=rules(align=1)), "filter": {"value": "A"}}
    assert news({**_snap(12, rules=rules()), "filter": {"value": "A"}}, filtered)[0]["title"] == "1 job failed"
    # a replay is history: nothing to tell anyone
    assert news({**_snap(10, rules=rules()), "replay": {}}, {**_snap(12, failed=1, ended="failed", rules=rules(align=1)),
                                                              "replay": {}}) == []


def test_notify_is_on_the_live_page_only(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'tool("sf-notify", "Notify"' in page and "<dt>Notify</dt>" in page
    assert "sf-notify" not in m.html(project, sources)


# ---- Follow --------------------------------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_follow_moves_the_view_only_when_the_running_stations_leave_its_middle(tmp_path):
    view = {"x": 0, "y": 0, "w": 1000, "h": 500}
    def to(*boxes):
        return json.loads(_node(tmp_path, f"process.stdout.write(JSON.stringify(sfFollow({json.dumps(view)}, {json.dumps(boxes)})));"))
    assert to() is None                                           # nothing running or queued: stay
    assert to([480, 240, 520, 260]) is None
    assert to([190, 240, 230, 260], [770, 90, 810, 130]) is None  # center (500, 175): the middle 60% is 200-800, 100-400
    assert to([880, 240, 920, 260]) == {"x": 400, "y": 0}         # too far right: centered on it, same size
    assert to([480, 40, 520, 60]) == {"x": 0, "y": -200}          # too far up
    assert to([1480, 240, 1520, 260], [1680, 440, 1720, 460]) == {"x": 1100, "y": 100}    # out of sight: their middle


def test_follow_is_on_the_live_page_only(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'tool("sf-follow", "Follow"' in page and "<dt>Follow</dt>" in page
    assert "sf-follow" not in m.html(project, sources)


# ---- Snapshot ------------------------------------------------------------------------------------------------
def test_a_frozen_page_carries_its_snapshot_before_the_live_script():
    page = "<html><head><title>T</title></head><body><script>live</script></body></html>"
    out = frozen_page(page, {"queue_note": "</script><!--"}, 1796825100)
    assert out.count("window.sfFrozen = ") == 1 and out.index("sfFrozen") < out.index("live")
    assert "</script><!--" not in out and "\\u003c/script>\\u003c!--" in out
    data = re.search(r"window.sfFrozen = (.*?);</script>", out).group(1)
    assert json.loads(data) == {"snap": {"queue_note": "</script><!--"}, "taken": 1796825100}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_snapshot_says_when_it_was_taken(tmp_path):
    out = _node(tmp_path, "process.stdout.write([1796825100, 1788422820].map(t => sfTaken(t, 'UTC')).join('|'));")
    assert out == "9 Dec 2026, 14:05|3 Sep 2026, 08:07"


def test_snapshot_html_is_the_live_page_with_the_run_so_far_as_a_download(tmp_path, project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    log = tmp_path / "run.log"
    log.write_text(LOCAL_RUN)
    run = LiveRun(LocalLog(log), RunState({"download", "make_samples"}), "auto", {"download", "make_samples"})
    srv = start_live_server(page, run, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        resp = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/snapshot.html")
        assert resp.headers["Content-Type"] == "text/html; charset=utf-8"
        assert re.fullmatch(r'attachment; filename="slitherflow-snapshot-\d{4}-\d\d-\d\d-\d{4}\.html"',
                            resp.headers["Content-Disposition"])
        html = resp.read().decode("utf-8")
        frozen = json.loads(re.search(r"window.sfFrozen = (.*?);</script>", html).group(1))
        assert frozen["snap"]["done"] == 3 and frozen["snap"]["ended"] == "finished"   # the log, read first
        assert abs(frozen["taken"] - time.time()) < 60
        assert html.replace(re.search(r"<script>window.sfFrozen = .*?</script>\n", html).group(0), "") == page
    finally:
        srv.shutdown()
        srv.server_close()


def test_save_is_on_the_live_page_only(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'tool("sf-save", "Save"' in page and "<dt>Save</dt>" in page and "sfFrozen" in page
    assert "sf-save" not in m.html(project, sources) and "sfFrozen" not in m.html(project, sources)


# ---- Why did it fail? a job's log ------------------------------------------------------------------------------
ODD = "logs/it's $(touch pwned); x.log"
JOBLOG_LOG = DETAILS_LOG.replace("(log: .snakemake/slurm_logs/rule_align/600.log)", f"(log: {ODD})")


def _joblog_run(tmp_path, tail=None):
    """A run with a job whose log is ODD, and the paths of the job logs read so far."""
    run, _ = _details_run(tmp_path, log=JOBLOG_LOG, run_cmd=lambda cmd: "")
    real, read = tail or run.source.tail, []
    run.source.tail = lambda path, lines, size: read.append(path) or real(path, lines, size)
    return run, read


def test_the_end_of_a_jobs_log_is_read_from_the_path_the_log_named(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / ODD).write_text("".join(f"line {i}\n" for i in range(200)))
    run, read = _joblog_run(tmp_path)
    got = run.joblog("600")
    assert got["path"] == ODD and got["note"] is None
    assert got["text"].splitlines() == [f"line {i}" for i in range(120, 200)]          # the last 80 lines
    assert read == [ODD]
    assert run.joblog("1") == got                        # by Snakemake's job id too


def test_a_jobs_log_is_cut_to_16_kb(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / ODD).write_text("".join("x" * 1000 + "\n" for _ in range(80)))
    got = _joblog_run(tmp_path)[0].joblog("600")
    assert len(got["text"].encode()) <= 16384 and "16 KB" in got["note"]


def test_a_jobs_log_with_windows_line_endings(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / ODD).write_bytes(b"one\r\ntwo\r\n")
    assert _joblog_run(tmp_path)[0].joblog("600") == {"path": ODD, "text": "one\ntwo\n", "note": None}
    (tmp_path / ODD).write_bytes((b"x" * 1000 + b"\r\n") * 80)
    assert "16 KB" in _joblog_run(tmp_path)[0].joblog("600")["note"]


def test_a_missing_job_log_is_a_note(tmp_path):
    got = _joblog_run(tmp_path)[0].joblog("600")
    assert got["text"] == "" and "not there" in got["note"]


def test_an_unknown_job_is_404_and_runs_nothing(tmp_path):
    run, read = _joblog_run(tmp_path)
    assert run.joblog("999") is None and run.joblog("600; rm -rf /") is None
    srv, url = _serve(run)
    try:
        for q in ("id=999", "id=", "", "id=%2Fetc%2Fpasswd"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url + "/joblog?" + q)
            assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()
    assert read == []


def test_a_hanging_tail_does_not_hold_up_state(tmp_path):
    started, release = threading.Event(), threading.Event()

    def hang(path, lines, size):
        started.set()
        release.wait(10)
        return ""
    run, _ = _joblog_run(tmp_path, tail=hang)
    srv, url = _serve(run)
    t = threading.Thread(target=lambda: urllib.request.urlopen(url + "/joblog?id=600").read(), daemon=True)
    try:
        t.start()
        assert started.wait(5)
        t0 = time.time()
        json.load(urllib.request.urlopen(url + "/state"))
        json.load(urllib.request.urlopen(url + "/details?rule=align"))
        assert time.time() - t0 < 1
    finally:
        release.set()
        t.join(5)
        srv.shutdown()
        srv.server_close()


def test_joblog_over_http(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / ODD).write_text("Traceback <module>\nMemoryError\n")
    run, read = _joblog_run(tmp_path)
    srv, url = _serve(run)
    try:
        for _ in range(2):                               # /state and the queue never read a job's log
            json.load(urllib.request.urlopen(url + "/state"))
            run.poll_queue()
        assert read == []
        got = json.load(urllib.request.urlopen(url + "/joblog?id=600"))
    finally:
        srv.shutdown()
        srv.server_close()
    assert got == {"path": ODD, "text": "Traceback <module>\nMemoryError\n", "note": None}


REAL_ESC = """const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));\n"""


def _node_esc(tmp_path, js):
    """As _node, with the page's own esc(), to check what reaches the page is escaped."""
    from slitherflow.live.page import DETAILS_JS
    (tmp_path / "e.js").write_text(REAL_ESC + DETAILS_JS + js, encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "e.js")], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_failed_row_has_a_log_button_and_the_log_shows_under_the_table(tmp_path):
    html = _node_esc(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false));")
    assert html.count('class="log"') == 1 and 'data-id="7000100">Log</button>' in html and "<pre>" not in html
    log = {"id": "7000100", "path": "logs/<a>.log", "text": "File \"<module>\"\nMemoryError\n", "note": None}
    html = _node_esc(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false, {json.dumps(log)}));")
    assert 'data-id="7000100">Hide log</button>' in html
    tail = html.split("</table>")[-1]
    assert "<pre>File &quot;&lt;module&gt;&quot;\nMemoryError\n</pre>" in tail and "logs/&lt;a&gt;.log" in tail
    reading = {"id": "7000100"}
    html = _node_esc(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false, {json.dumps(reading)}));")
    assert "Reading" in html and "<pre>" not in html
    gone = {"id": "7000100", "path": "x.log", "text": "", "note": "the log file is not there (yet)"}
    html = _node_esc(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false, {json.dumps(gone)}));")
    assert "not there (yet)" in html and "<pre>" not in html


def test_the_log_in_details_does_not_count_as_the_rules_code(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert "#panel:not(:has(pre))" not in page and "#panel:not(:has(#panel-body pre))" in page
    assert "joblog?id=" in page


# ---- benchmark files on a run without SLURM -------------------------------------------------------------------
BENCH_HEAD = "s\th:m:s\tmax_rss\tmax_vms\tmax_uss\tmax_pss\tio_in\tio_out\tmean_load\tcpu_time\n"


def _bench_log(n, name=lambda i: f"benchmarks/it's {i}.tsv"):
    out = "Job stats:\njob      count\n-----  -------\nplots  %d\ntotal  %d\n\n" % (n, n)
    for i in range(n):
        out += (f"[Fri Dec  4 12:{i // 60:02d}:{i % 60:02d} 2026]\nrule plots:\n    output: p{i}.pdf\n    jobid: {i}\n"
                f"    benchmark: {name(i)}\n\n[Fri Dec  4 12:{i // 60:02d}:{i % 60:02d} 2026]\n"
                f"Finished jobid: {i} (Rule: plots)\n")
    return out


def _bench_run(tmp_path, n, real=True, files=True):
    (tmp_path / "benchmarks").mkdir(exist_ok=True)
    for i in range(n if files else 0):
        (tmp_path / f"benchmarks/it's {i}.tsv").write_text(BENCH_HEAD + f"{10 + i}\t0:00:10\t{100 * (i + 1)}\t1\t1\t1\t0\t0\t50\t{5 + i}\n")
    p = tmp_path / "run.log"
    p.write_text(_bench_log(n))
    source, calls = LocalLog(p), []
    ends = source.ends
    source.ends = lambda paths: calls.append(paths) or (ends(paths) if real else [[]] * len(paths))
    run = LiveRun(source, RunState({"plots"}), "none", {"plots"})
    run.step(time.time())
    return run, calls


def test_a_local_run_reads_benchmark_files_on_asking(tmp_path):
    run, calls = _bench_run(tmp_path, 3)
    assert run.details("plots", usage=False)["fetched"] is None and calls == []
    d = run.details("plots", usage=True)
    assert len(calls) == 1 and d["note"] is None and d["fetched"]
    row = next(j for j in d["jobs"] if j["id"] == "2")
    assert (row["elapsed"], row["max_rss"], row["cpu_time"]) == (12.0, 300 << 20, 7.0) and d["peak"] == 300 << 20
    run.details("plots", usage=True)                     # kept a minute
    assert len(calls) == 1


def test_a_missing_benchmark_file_leaves_its_row_alone(tmp_path):
    run, calls = _bench_run(tmp_path, 2, files=False)
    d = run.details("plots", usage=True)
    assert len(calls) == 1 and all(j["max_rss"] is None for j in d["jobs"]) and d["note"] is None


def test_at_most_200_benchmark_files_at_once(tmp_path):
    run, calls = _bench_run(tmp_path, 230, real=False, files=False)
    d = run.details("plots", usage=True)
    assert len(calls) == 1 and len(calls[0]) == 200 and d["more"] == 30
    assert "benchmarks/it's 229.tsv" in calls[0] and "benchmarks/it's 29.tsv" not in calls[0]   # the latest 200


def test_a_rule_without_benchmarks_says_what_would_give_its_use(tmp_path):
    run, calls = _details_run(tmp_path, kind="none", log=LOCAL_RUN)
    d = run.details("download", usage=True)
    assert "needs SLURM" in d["note"] and "benchmark" in d["note"] and calls == []


def test_state_and_the_queue_never_read_benchmarks(tmp_path):
    run, calls = _bench_run(tmp_path, 3)
    srv, url = _serve(run)
    try:
        for _ in range(2):
            json.load(urllib.request.urlopen(url + "/state"))
            run.poll_queue()
            json.load(urllib.request.urlopen(url + "/details?rule=plots"))
    finally:
        srv.shutdown()
        srv.server_close()
    assert calls == []


# ---- where the time goes ---------------------------------------------------------------------------------------
@pytest.fixture(params=["clock", "stopped clock"])
def clock(request, monkeypatch):
    """The waits don't depend on the clock moving between two reads: Windows' can stand still for 16 ms."""
    if request.param == "stopped clock":
        now = time.time()
        monkeypatch.setattr(time, "time", lambda: now)


def test_the_queue_thread_reads_the_log_and_times_the_waits(tmp_path, clock):
    answers = iter(["", "600|PENDING|1|4G|1:00:00|0:00|Priority|rule_align\n",
                    "600|RUNNING|1|4G|1:00:00|0:00|None|rule_align\n"])
    p = tmp_path / "run.log"
    p.write_text(DETAILS_LOG.split("Job 1 has")[0])
    source, calls = LocalLog(p), []
    source.run = lambda cmd: calls.append(cmd) or next(answers, "")
    run = LiveRun(source, RunState({"align"}), "slurm", {"align"})
    run.step(time.time())
    run.poll_queue()                                     # watching from here
    with open(p, "a") as f:
        f.write(DETAILS_LOG.split("\n\n", 1)[1].split("\n")[0] + "\n")      # job 1 (600) is submitted
    run.poll_queue()                                     # no /state asked meanwhile: the poll reads the log itself
    assert run.snapshot()["queued_why"] == [["Priority", 1]]
    run.poll_queue()
    assert "600" in run.state.waits and run.state.waits["600"] < 5
    assert all(c.startswith("squeue") for c in calls)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_boxs_line_sums_the_queues_reasons(tmp_path):
    js = ("process.stdout.write([sfWhy(42, [['Priority', 30], ['Resources', 12]]), sfWhy(0, []), "
          "sfWhy(9, [['a', 4], ['b', 2], ['c', 1], ['d', 1], ['e', 1]])].join('|'));")
    assert _node(tmp_path, js) == "42 queued: 30 Priority, 12 Resources||9 queued: 4 a, 2 b, 1 c, 2 other"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_details_say_how_long_the_jobs_waited(tmp_path):
    d = dict(CANNED, waited={"typical": 20, "longest": 5400, "n": 12})
    html = _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(d)}, false));")
    assert "<th>Waited</th><td>typical under 1 min · longest 1:30:00 <small>(12 jobs timed)</small>" in html
    assert "Waited" not in _node(tmp_path, f"process.stdout.write(sfDetails({json.dumps(CANNED)}, false));")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_time_scale_runs_from_calm_to_hot(tmp_path):
    out = json.loads(_node(tmp_path, "process.stdout.write(JSON.stringify([sfShare({wait: 0, run: 100}), "
                                     "sfShare({wait: 300, run: 100}), sfShare({wait: 5, run: null}), sfShare(undefined), "
                                     "[0, 0.19, 0.5, 0.99, 1, 2].map(x => sfHeat(x, false)), sfHeat(0, true), sfHeat(1, true)]));"))
    assert out[:4] == [0, 0.75, None, None]
    assert out[4] == ["#86b6ef", "#86b6ef", "#2a78d6", "#104281", "#104281", "#104281"]     # light: deeper is hotter
    assert out[5:] == ["#184f95", "#9ec5f4"]                                                 # dark: brighter is hotter


def test_a_local_log_empty_at_first_has_its_waits_timed_from_the_start(tmp_path):
    p = tmp_path / "run.log"
    p.write_text("")
    run = LiveRun(LocalLog(p), RunState({"align"}), "slurm", {"align"})
    run.step(1000.0)
    p.write_text(DETAILS_LOG)
    run.step(1010.0)
    assert run.state.watching == 1000.0 and run.state.sub_at["600"] == 1010.0


# ---- the tuning report -------------------------------------------------------------------------------------------
def _many_rules_log(rules=10, each=40):
    out = "SLURM run ID: 0b1c2d3e-0000-4000-8000-00000000abcd\nJob stats:\njob      count\n-----  -------\n"
    out += "".join(f"r{k}  {each}\n" for k in range(rules)) + f"total  {rules * each}\n\n"
    n = 0
    for k in range(rules):
        for i in range(each):
            n += 1
            out += (f"Job {n} has been submitted with SLURM jobid {8000 + n} (log: .snakemake/slurm_logs/rule_r{k}/"
                    f"{8000 + n}.log).\n[Fri Dec  4 12:00:{n % 60:02d} 2026]\nFinished jobid: {n} (Rule: r{k})\n")
    return out


def _fake_sacct(cmd):
    if not cmd.startswith("sacct"):
        return ""
    ids = cmd.split(" -j ")[1].split()[0].split(",")
    return "".join(f"{i}|COMPLETED|00:10:00|01:00:00|4|16G||\n{i}.batch|COMPLETED|00:10:00||4||2G|00:20:00\n"
                   for i in ids)


def test_tuning_samples_30_jobs_a_rule_through_sacct_in_chunks_and_keeps_it(tmp_path):
    run, calls = _details_run(tmp_path, log=_many_rules_log(), run_cmd=_fake_sacct)
    t = run.tuning()
    sacct = [c for c in calls if c.startswith("sacct")]
    assert [len(c.split(" -j ")[1].split()[0].split(",")) for c in sacct] == [200, 100]
    assert len(t["rows"]) == 10 and all(r["sampled"] == 30 and r["done"] == 40 for r in t["rows"])
    r0 = t["rows"][0]
    assert (r0["peak"], r0["mem_mb"], r0["runtime"], r0["flag"], r0["cpu_eff"]) == (2 << 30, 6144, 20, "over", 0.5)
    assert run.tuning() is t and len(calls) == 2                        # kept 5 minutes


def test_two_tuning_requests_share_one_computation(tmp_path):
    gate = threading.Event()

    def slow(cmd):
        gate.wait(5)
        return _fake_sacct(cmd)
    run, calls = _details_run(tmp_path, log=_many_rules_log(2, 5), run_cmd=slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(run.tuning())) for _ in range(3)]
    for t in ts:
        t.start()
    time.sleep(0.2)
    gate.set()
    for t in ts:
        t.join(5)
    assert len(out) == 3 and sum(c.startswith("sacct") for c in calls) == 1


def test_a_hanging_tuning_does_not_hold_up_state_and_state_never_starts_it(tmp_path):
    started, release = threading.Event(), threading.Event()

    def hang(cmd):
        if cmd.startswith("sacct"):
            started.set()
            release.wait(10)
        return _fake_sacct(cmd)
    run, calls = _details_run(tmp_path, log=_many_rules_log(2, 5), run_cmd=hang)
    srv, url = _serve(run)
    for _ in range(2):
        json.load(urllib.request.urlopen(url + "/state"))
        run.poll_queue()
    assert all(c.startswith("squeue") for c in calls)
    t = threading.Thread(target=lambda: urllib.request.urlopen(url + "/tuning").read(), daemon=True)
    try:
        t.start()
        assert started.wait(5)
        t0 = time.time()
        json.load(urllib.request.urlopen(url + "/state"))
        assert time.time() - t0 < 1
    finally:
        release.set()
        t.join(5)
    try:
        got = json.load(urllib.request.urlopen(url + "/tuning"))
    finally:
        srv.shutdown()
        srv.server_close()
    assert got["slurm"] and got["per_rule"] == 30 and [r["rule"] for r in got["rows"]] == ["r0", "r1"]


def test_a_failed_sacct_gives_a_tuning_note_and_is_not_kept(tmp_path):
    def boom(cmd):
        if cmd.startswith("sacct"):
            raise subprocess.CalledProcessError(1, cmd, stderr=b"sacct: error: slurmdbd down")
        return ""
    run, calls = _details_run(tmp_path, log=_many_rules_log(1, 3), run_cmd=boom)
    assert run.tuning()["note"].startswith("could not read job details") and run.tuning()["rows"] == []
    assert sum(c.startswith("sacct") for c in calls) == 2


def test_tuning_on_a_local_run_uses_the_log_and_benchmark_files(tmp_path):
    run, calls = _bench_run(tmp_path, 3)
    t = run.tuning()
    assert len(calls) == 1 and not t["slurm"] and "SLURM" in t["note"]
    row = t["rows"][0]
    assert row["rule"] == "plots" and row["peak"] == 300 << 20 and row["longest"] == 12.0 and row["mem_mb"] == 1024


def test_tuning_on_a_local_run_without_benchmarks_runs_nothing(tmp_path):
    run, calls = _details_run(tmp_path, kind="none", log=LOCAL_RUN)
    t = run.tuning()
    assert calls == [] and {r["rule"] for r in t["rows"]} == {"download", "make_samples"}
    assert all(r["peak"] is None and r["longest"] is not None for r in t["rows"])


def test_tuning_reads_at_most_400_benchmark_files_at_once(tmp_path):
    p = tmp_path / "run.log"
    rules = 20
    log = "Job stats:\njob  count\n---  -----\n" + "".join(f"b{k}  30\n" for k in range(rules)) + "total  600\n\n"
    for n in range(600):
        log += (f"[Fri Dec  4 12:00:00 2026]\nrule b{n // 30}:\n    jobid: {n}\n    benchmark: bench/{n}.tsv\n\n"
                f"[Fri Dec  4 12:00:05 2026]\nFinished jobid: {n} (Rule: b{n // 30})\n")
    p.write_text(log)
    source, calls = LocalLog(p), []
    source.ends = lambda paths: calls.append(paths) or [[]] * len(paths)
    run = LiveRun(source, RunState(set()), "none", set())
    run.step(time.time())
    t = run.tuning()
    assert len(calls) == 1 and len(calls[0]) == 400
    assert "first 400 of 600" in t["note"]
    assert len(t["rows"]) == 20 and all(r["longest"] is not None for r in t["rows"])


TUNING = {"slurm": True, "per_rule": 30, "computed": 1, "note": None, "rows": [
    {"rule": "align", "done": 400, "sampled": 30, "asked": {"cpus": 8, "mem": 32 * GiB, "limit": 14400},
     "peak": 3 * GiB, "longest": 5400, "typical": 3000, "cpu_eff": 0.42, "wait": 610, "mem_mb": 10240, "runtime": 180,
     "flag": "over"},
    {"rule": "sort_<bam>", "done": 2, "sampled": 2, "asked": {"cpus": 1, "mem": 4 * GiB, "limit": 3600},
     "peak": int(3.5 * GiB), "longest": 100, "typical": 90, "cpu_eff": None, "wait": None, "mem_mb": 11264,
     "runtime": 5, "flag": "tight"},
    {"rule": "plots", "done": 1, "sampled": 0, "asked": {"cpus": None, "mem": None, "limit": None}, "peak": None,
     "longest": None, "typical": None, "cpu_eff": None, "wait": None, "mem_mb": None, "runtime": None, "flag": None}]}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_tuning_yaml_is_a_profiles_set_resources_block(tmp_path):
    out = _node(tmp_path, f"process.stdout.write(sfYaml({json.dumps(TUNING['rows'])}));")
    assert out == ("set-resources:\n  align:\n    mem_mb: 10240\n    runtime: 180\n"
                   "  sort_<bam>:\n    mem_mb: 11264\n    runtime: 5\n")
    assert _node(tmp_path, "process.stdout.write(sfYaml([]));") == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_tuning_table(tmp_path):
    html = _node_esc(tmp_path, f"process.stdout.write(sfTuning({json.dumps(TUNING)}));")
    rows = html.split("<tr")[2:]
    assert "align" in rows[0] and "400 <small>(30 sampled)</small>" in rows[0] and "8 cores · 32 GB · 4:00:00" in rows[0]
    assert ">3 GB" in rows[0] and 'class="over"' in rows[0] and "asks 11×" in rows[0]
    assert "50 min" in rows[0] and "1:30:00" in rows[0] and "42%" in rows[0] and "10 min" in rows[0]
    assert "10 GB" in rows[0] and "3:00:00" in rows[0]
    assert "sort_&lt;bam&gt;" in rows[1] and 'class="tight"' in rows[1] and "asks 1.1×" in rows[1]
    assert "plots" in rows[2] and "(0 sampled)" in rows[2] and "1 core ·" in rows[1] and "typical 2 min" in rows[1]
    assert "the 30 latest finished jobs" in html and "3× the peak" in html and "2× the longest" in html
    empty = _node_esc(tmp_path, "process.stdout.write(sfTuning({rows: [], note: 'Without SLURM <x>', per_rule: 30}));")
    assert "No finished jobs yet" in empty and "Without SLURM &lt;x&gt;" in empty


class _Chunks:
    """A log source like the ssh one: a long log arrives over several reads."""
    status = None

    def __init__(self, chunks, run):
        self.path, self.chunks, self.run = "/runs/p/.snakemake/log/x.snakemake.log", list(chunks), run

    def read(self):
        return self.chunks.pop(0).encode() if self.chunks else b""


def test_a_log_caught_up_over_several_reads_is_history_until_a_read_comes_back_empty(clock):
    head, _, subs = DETAILS_LOG.partition("Job 1 has")
    one, two = ("Job 1 has" + subs).splitlines(keepends=True)
    answers = iter(["600|PENDING|1|4G|1:00:00|0:00|Priority|rule_align\n",
                    "600|RUNNING|1|4G|1:00:00|0:01|None|rule_align\n601|PENDING|1|4G|1:00:00|0:00|None|rule_align\n",
                    "600|RUNNING|1|4G|1:00:00|0:20|None|rule_align\n601|RUNNING|1|4G|1:00:00|0:01|None|rule_align\n"])
    src = _Chunks([head, one, "", two], lambda cmd: next(answers, ""))
    run = LiveRun(src, RunState({"align"}), "slurm", {"align"}, queue_interval=15)
    run.step()                                           # the start of the history...
    run.poll_queue()                                     # ...more of it (job 600, already queued)
    run.poll_queue()                                     # an empty read: caught up; then job 601 is new
    run.poll_queue()
    assert "600" not in run.state.waits and "601" in run.state.waits


def test_the_guard_against_old_jobs_grows_with_the_queue_interval(tmp_path):
    run = LiveRun(LocalLog(tmp_path / "x.log"), RunState(set()), "none", set(), queue_interval=120)
    assert run.state.late == 240
    assert LiveRun(LocalLog(tmp_path / "x.log"), RunState(set()), "none", set()).state.late == 60


def test_a_hanging_benchmark_read_does_not_hold_up_state(tmp_path):
    started, release = threading.Event(), threading.Event()
    run, _ = _bench_run(tmp_path, 3, real=False)

    def hang(paths):
        started.set()
        release.wait(10)
        return [[]] * len(paths)
    run.source.ends = hang
    srv, url = _serve(run)
    ts = [threading.Thread(target=lambda: run.details("plots", usage=True), daemon=True),
          threading.Thread(target=run.tuning, daemon=True)]
    try:
        for t in ts:
            t.start()
        assert started.wait(5)
        t0 = time.time()
        json.load(urllib.request.urlopen(url + "/state"))
        json.load(urllib.request.urlopen(url + "/details?rule=plots"))
        assert time.time() - t0 < 1
    finally:
        release.set()
        for t in ts:
            t.join(5)
        srv.shutdown()
        srv.server_close()


def test_a_replay_hides_the_tools_that_need_the_live_run(project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    rule = re.search(r"\n\s*(\.sf-replay #sf-[a-z]+(?:,\s*\.sf-replay #sf-[a-z]+)*)\s*{ display: none; }", page)
    assert rule and sorted(re.findall(r"#(sf-[a-z]+)", rule.group(1))) == ["sf-notify", "sf-save", "sf-time", "sf-tune"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_live_script_declares_what_draw_reads_before_a_saved_page_stops(project):
    # a saved page draws once and stops before the rest of the script runs: what draw() reads must exist by then
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    stop = page.index("if (F) {")
    for name in ("timeOn",):
        declared = re.search(r"\blet [^;]*\b" + name + r"\b", page)
        assert declared and declared.start() < stop


def test_a_saved_page_keeps_the_filter_and_says_so(tmp_path, project):
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert 'location.href = "snapshot.html" + (Q.w ? "?w=" + encodeURIComponent(Q.w) : "")' in page
    log = tmp_path / "run.log"
    log.write_text(LOCAL_RUN)
    run = LiveRun(LocalLog(log), RunState({"download", "make_samples"}), "auto", {"download", "make_samples"})
    srv = start_live_server(page, run, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        html = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/snapshot.html?w=nothing").read()
        frozen = json.loads(re.search(r"window.sfFrozen = (.*?);</script>", html.decode()).group(1))
        assert frozen["snap"]["filter"]["value"] == "nothing"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_details_row_count_in_other_digits_is_not_a_crash(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(LOCAL_RUN)
    run = LiveRun(LocalLog(log), RunState({"download"}), "auto", {"download"})
    srv = start_live_server("<html></html>", run, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        d = json.load(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/details?rule=download&rows=%C2%B2"))
        assert d["rule"] == "download"
    finally:
        srv.shutdown()
        srv.server_close()


def test_running_stations_pulse_in_step(project):
    # each station's animation starts when it starts running, so they'd drift apart: all are set to the page's clock
    m, sources = slitherflow.draw(SPEC_WITH_RULE_KEYS), rule_sources(project)
    page = live_page(m, project, sources, geometry(m, sources))
    assert "a.startTime = 0" in page


def test_the_page_starts_again_when_latest_moves_to_a_newer_run(tmp_path, monkeypatch):
    monkeypatch.setattr("slitherflow.live.follow.NEWER", 0)
    logs = tmp_path / ".snakemake" / "log"
    logs.mkdir(parents=True)
    stats = "Job stats:\njob    count\n-----  -----\ntrim   {0}\ntotal  {0}\n\n"
    done = "rule trim:\n    jobid: 1\n\nFinished job 1.\n1 of 1 steps (100%) done\nComplete log: x\n"
    (logs / "1.snakemake.log").write_text(stats.format(1) + done)
    run = LiveRun(open_log("latest", tmp_path), RunState({"trim"}), "none", {"trim"})
    run.step()
    assert (run.snapshot()["done"], run.snapshot()["ended"]) == (1, "finished")
    (logs / "2.snakemake.log").write_text(stats.format(3) + "rule trim:\n    jobid: 1\n\n")
    run.step()
    snap = run.snapshot()
    assert (snap["done"], snap["total"], snap["running"], snap["ended"]) == (0, 3, 1, None)
