"""Following one wildcard value (a sample, say) through the map: each job's wildcards, and counts for its jobs only."""
import json
import threading
import urllib.parse
import urllib.request

import pytest

from live_runlogs import LOCAL_RUN
from slitherflow.live.follow import LocalLog
from slitherflow.live.run import LiveRun
from slitherflow.live.server import start_live_server
from slitherflow.live.runlog import LogReader
from slitherflow.live.runstate import RunState, read_wildcards

T0 = 2_000_000_000.0


def fold(text, rules):
    s, r = RunState(rules), LogReader()
    s.apply(r.feed(text.encode()) + r.finish(), received=T0)
    return s


def block(rule, job, wildcards):
    return f"[Fri Dec  4 12:00:00 2026]\nrule {rule}:\n    jobid: {job}\n    wildcards: {wildcards}\n    resources: tmpdir=/tmp\n\n"


def submitted(rule, job, ext, folder):
    return f"Job {job} has been submitted with SLURM jobid {ext} (log: .snakemake/slurm_logs/rule_{rule}/{folder}{ext}.log).\n"


STATS = "Job stats:\njob    count\n-----  -------\ntrim   4\nalign  4\ncount  1\ntotal  9\n\n"


def test_the_start_event_keeps_the_wildcards_field():
    ev = LogReader().feed(block("align", 5, "sample=A, chrom=1").encode() + b"x\n")
    assert {"t": "start", "job": "5", "rule": "align", "wildcards": "sample=A, chrom=1"} in ev
    assert {"t": "start", "job": "2", "rule": "download"} in LogReader().feed(LOCAL_RUN.encode())   # none: no key


@pytest.mark.parametrize("field, want", [
    ("sample=A, chrom=1", {"A", "1"}),
    ("sample=A", {"A"}),
    ("sample=A, B & C, chrom=x=1", {"A, B & C", "x=1"}),     # a comma or = inside a value stays in it
    ("name=<b>\"hi\" 50%+1", {"<b>\"hi\" 50%+1"}),
    ("", set()),
])
def test_named_wildcards_are_read_by_value(field, want):
    assert read_wildcards(field) == want


def test_a_rule_blocks_wildcards_match_a_whole_value():
    s = fold(STATS + block("trim", 1, "sample=A, chrom=1") + block("trim", 2, "sample=A_1, chrom=2")
             + block("align", 3, "sample=B, chrom=1"), {"trim", "align", "count"})
    assert s.jobs_with("A") == {"1"} and s.jobs_with("A_1") == {"2"} and s.jobs_with("1") == {"1", "3"}
    assert s.jobs_with("a") == set() and s.jobs_with("_") == set()


def test_a_quiet_slurm_logs_wildcards_come_from_the_submissions_log_folder():
    s = fold(STATS + submitted("trim", 1, 4100001, "A_1/") + submitted("trim", 2, 4100002, "B_2/")
             + submitted("align", 3, 4100003, "") + submitted("count", 4, 4100004, "x/y/"), {"trim", "align"})
    assert s.jobs_with("A_1") == {"1"} and s.jobs_with("A") == {"1"} and s.jobs_with("1") == {"1"}
    assert s.jobs_with("B") == {"2"} and s.jobs_with("A_") == set()
    assert s.jobs_with("4100003") == set()                   # no folder: the file's name is not a wildcard
    assert s.jobs_with("x") == set() and s.jobs_with("y") == set()     # not one folder: not the wildcards


def test_counts_for_one_value_are_its_jobs_seen_so_far():
    log = (STATS + block("trim", 1, "sample=A, chrom=1") + block("trim", 2, "sample=A, chrom=2")
           + block("trim", 3, "sample=B, chrom=1") + block("align", 4, "sample=A, chrom=1")
           + "[Fri Dec  4 12:01:00 2026]\nFinished jobid: 1 (Rule: trim)\n1 of 9 steps (11%) done\n"
           + "[Fri Dec  4 12:02:00 2026]\nError in rule align:\n    jobid: 4\n\n"
           + "Trying to restart job 4.\n" + block("align", 4, "sample=A, chrom=1"))
    s = fold(log, {"trim", "align", "count"})
    snap = s.snapshot(now=T0, w="A")
    assert snap["rules"]["trim"] == {"total": 2, "done": 1, "running": 1, "queued": 0, "failed": 0, "retried": 0,
                                     "more": True}
    assert snap["rules"]["align"] == {"total": 1, "done": 0, "running": 1, "queued": 0, "failed": 0, "retried": 1,
                                      "more": True}
    assert snap["rules"]["count"]["total"] == 0                        # no such jobs: drawn faded
    assert snap["filter"] == {"value": "A", "jobs": 3, "done": 1, "running": 2, "queued": 0, "failed": 0}
    assert snap["total"] == 9 and snap["done"] == 1                   # the whole run's, as before
    whole = s.snapshot(now=T0)
    assert "filter" not in whole and whole["rules"]["trim"]["total"] == 4


def test_once_the_run_has_ended_the_counts_are_no_longer_at_least():
    log = STATS + block("trim", 1, "sample=A") + "Finished jobid: 1 (Rule: trim)\nComplete log(s): x\n"
    assert fold(log, {"trim"}).snapshot(now=T0, w="A")["rules"]["trim"]["more"] is False


def test_running_and_queued_come_from_squeue_where_it_lists_the_job():
    log = ("SLURM run ID: 00000000-0000-4000-8000-000000000001\n" + STATS + submitted("trim", 1, 4100001, "A_1/")
           + submitted("trim", 2, 4100002, "A_2/") + submitted("trim", 3, 4100003, "A_3/")
           + submitted("trim", 5, 4100005, "B_1/"))
    s = fold(log, {"trim"})
    job = lambda st: {"state": st, "group": None, "rules": ["trim"], "partial": False}
    s.set_queue({"trim": {"queued": 1, "running": 2}}, None, {"queued": 1, "running": 2},
                {"4100001": job("running"), "4100002": job("queued"), "4100005": job("running")}, set())
    c = s.snapshot(now=T0, w="A")["rules"]["trim"]
    assert (c["running"], c["queued"], c["total"]) == (1, 1, 3)       # job 3: not in the queue yet, to come


def test_values_and_their_counts_most_common_first_at_most_200():
    log = STATS + "".join(block("trim", k, f"sample=S{k % 300}, chrom={k % 2}") for k in range(900))
    s = fold(log, {"trim"})
    top = s.wildcard_values()
    assert top[:2] == [["0", 450], ["1", 450]] and len(top) == 200
    assert top[2][1] == 3


def test_the_server_filters_and_suggests_values_with_odd_characters(tmp_path):
    odd = 'A & B+1 50% "<x>"'
    p = tmp_path / "run.log"
    p.write_text(STATS + block("trim", 1, f"sample={odd}, chrom=1") + block("align", 2, "sample=C, chrom=1"))
    run = LiveRun(LocalLog(p), RunState({"trim", "align"}), "none", {"trim", "align"})
    srv = start_live_server("<html></html>", run, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        get = lambda path: json.load(urllib.request.urlopen(url + path))
        snap = get("/state?w=" + urllib.parse.quote(odd, safe=""))     # as the page's encodeURIComponent sends it
        assert snap["filter"]["value"] == odd and snap["rules"]["trim"]["running"] == 1
        assert snap["rules"]["align"]["total"] == 0
        assert get("/state")["rules"]["align"]["total"] == 4
        assert [odd, 1] in get("/wildcards")["values"] and ["1", 2] in get("/wildcards")["values"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_list_of_values_is_kept_until_a_job_adds_one(tmp_path):
    s = fold(STATS + block("trim", 1, "sample=A"), {"trim"})
    first = s.wildcard_values()
    assert s.wildcard_values() is first
    s.apply(LogReader().feed(block("trim", 2, "sample=B").encode() + b"x\n"), received=T0)
    assert ["B", 1] in s.wildcard_values()


def test_a_filter_composes_with_a_replay(tmp_path):
    from slitherflow.live.replay import ReplayRun
    log = (STATS + block("trim", 1, "sample=A") + block("trim", 2, "sample=B")
           + "[Fri Dec  4 12:00:30 2026]\nFinished jobid: 1 (Rule: trim)\n"
           + "[Fri Dec  4 12:01:00 2026]\n" + block("align", 3, "sample=A").split("\n", 1)[1])
    p = tmp_path / "run.log"
    p.write_text(log)
    r = ReplayRun(LocalLog(p), {"trim", "align"})
    early, late = r.snapshot(at=0, w="A"), r.snapshot(at=60, w="A")
    assert early["rules"]["trim"]["running"] == 1 and early["rules"]["align"]["total"] == 0
    assert late["rules"]["trim"]["done"] == 1 and late["rules"]["align"]["running"] == 1
    assert ["A", 2] in r.wildcards()["values"]                       # suggestions: from the whole log


def test_a_job_with_named_wildcards_is_not_matched_by_its_log_folders_pieces():
    # an ordinary SLURM log has both: the rule block's names win, in either order
    named_first = STATS + block("trim", 1, "sample=A_1") + submitted("trim", 1, 4100001, "A_1/")
    folder_first = STATS + submitted("trim", 1, 4100001, "A_1/") + block("trim", 1, "sample=A_1")
    for log in (named_first, folder_first):
        s = fold(log, {"trim"})
        assert s.jobs_with("A_1") == {"1"} and s.jobs_with("A") == set() and s.jobs_with("1") == set()
        assert s.wildcard_values() == [["A_1", 1]]


def test_an_empty_value_is_not_a_value():
    assert read_wildcards("sample=, chrom=1") == {"1"}
