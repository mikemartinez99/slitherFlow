"""Folding log events (and scheduler counts) into a run snapshot."""
from datetime import datetime

from runlogs import FAILED_RUN, GROUP_ERROR_RUN, LOCAL_RUN, RETRY_RUN, SLURM_RUN, STOPPED_RUN
from slitherflow.runlog import LogReader
from slitherflow.runstate import RunState

T0 = 2_000_000_000.0


def state(log, map_rules):
    s, r = RunState(map_rules), LogReader()
    s.apply(r.feed(log.encode()) + r.finish(), received=T0)
    return s


def test_counts_from_a_local_run():
    s = state(LOCAL_RUN, map_rules={"download", "make_samples", "stage_reference"})
    snap = s.snapshot(now=T0)
    assert snap["rules"]["download"] == {"total": 1, "done": 1, "running": 0, "queued": 0, "failed": 0, "retried": 0}
    assert snap["rules"]["stage_reference"]["total"] == 0          # Review Focus 5: nothing to do
    assert snap["ended"] == "finished"


def test_rules_not_on_the_map_count_in_the_totals():   # Review Focus 5
    snap = state(LOCAL_RUN, map_rules={"download"}).snapshot(now=T0)
    assert snap["total"] == 3 and snap["off_map"] == 2


def test_a_retried_job_is_not_a_failure():
    snap = state(RETRY_RUN, map_rules={"align"}).snapshot(now=T0)
    assert snap["rules"]["align"]["failed"] == 0 and snap["retried"] == 1
    assert snap["rules"]["align"]["retried"] == 1 and snap["failed"] == 0


def test_scheduler_counts_replace_started_jobs():
    s = state(SLURM_RUN, map_rules={"star_align"})
    s.set_queue({"star_align": {"queued": 3, "running": 2}}, None)
    snap = s.snapshot(now=T0)["rules"]["star_align"]
    assert snap["queued"] == 3 and snap["running"] == 2
    s.set_queue(None, "no squeue here")
    snap = s.snapshot(now=T0)
    assert snap["rules"]["star_align"]["queued"] == 0 and snap["queue_note"] == "no squeue here"


def test_elapsed_time_does_not_depend_on_the_clock():  # Review Focus 3
    s = RunState({"a"})
    s.apply([{"t": "time", "at": datetime(2026, 12, 4, 11, 0)}], received=1000.0)
    s.apply([{"t": "time", "at": datetime(2026, 12, 4, 11, 10)}], received=1001.0)
    assert s.snapshot(now=1031.0)["elapsed"] == 630.0


def test_elapsed_stops_when_the_run_has_ended():
    s = RunState({"a"})
    s.apply([{"t": "time", "at": datetime(2026, 12, 4, 11, 0)},
             {"t": "time", "at": datetime(2026, 12, 4, 11, 10)}, {"t": "end", "ok": True}], received=1000.0)
    assert s.snapshot(now=5000.0)["elapsed"] == 600.0
    assert RunState({"a"}).snapshot(now=1.0)["elapsed"] is None


def test_running_is_started_and_not_done():
    s = RunState({"a", "b"})
    s.apply([{"t": "stats", "counts": {"a": 2, "b": 1}},
             {"t": "start", "job": "1", "rule": "a"}, {"t": "start", "job": "2", "rule": "a"},
             {"t": "start", "job": "3", "rule": "b"}, {"t": "done", "job": "1", "rule": "a"}], received=T0)
    snap = s.snapshot(now=T0)
    assert snap["rules"]["a"]["running"] == 1 and snap["rules"]["a"]["done"] == 1
    assert snap["rules"]["b"]["running"] == 1 and snap["done"] == 1 and snap["total"] == 3


def test_a_done_without_a_rule_uses_the_started_job():
    s = RunState({"a"})
    s.apply([{"t": "start", "job": "1", "rule": "a"}, {"t": "done", "job": "1", "rule": None},
             {"t": "done", "job": "9", "rule": None}], received=T0)
    snap = s.snapshot(now=T0)
    assert snap["rules"]["a"]["done"] == 1 and snap["done"] == 2


def test_a_later_stats_table_replaces_the_totals():
    s = RunState({"a"})
    s.apply([{"t": "stats", "counts": {"a": 1}}, {"t": "stats", "counts": {"a": 4, "z": 2}}], received=T0)
    snap = s.snapshot(now=T0)
    assert snap["rules"]["a"]["total"] == 4 and snap["total"] == 6 and snap["off_map"] == 2


def test_a_failed_run():
    snap = state(FAILED_RUN, {"align"}).snapshot(now=T0)
    assert snap["ended"] == "failed" and snap["failed"] == 1 and snap["rules"]["align"]["failed"] == 1
    assert snap["rules"]["align"]["running"] == 0


def test_a_stopped_run_is_not_finished():
    snap = state(STOPPED_RUN, {"align"}).snapshot(now=T0)
    assert snap["ended"] == "stopped" and snap["running"] == 0


def test_a_group_error_counts_overall_only():
    snap = state(GROUP_ERROR_RUN, {"star_align"}).snapshot(now=T0)
    assert snap["failed"] == 1 and snap["rules"]["star_align"]["failed"] == 0


def test_run_id_and_empty_state():
    snap = state(SLURM_RUN, {"x"}).snapshot(now=T0)
    assert snap["slurm_run_id"] and snap["queue_note"] is None
    empty = RunState({"x"}).snapshot(now=T0)
    assert empty["ended"] is None and empty["total"] == 0 and empty["rules"]["x"]["total"] == 0


GROUPS = """\
Job stats:
job          count
---------  -------
index_bam        2
shrink_bam       2
summarise        1
total            5

SLURM run ID: 1b2c3d4e-5f60-4a71-8b92-c3d4e5f60718
Select jobs to execute...
Job 7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d has been submitted with SLURM jobid 4100001 (log: logs/4100001.log).
Job 3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f has been submitted with SLURM jobid 4100002 (log: logs/4100002.log).
"""
GROUP_DONE = """\
[Fri Dec  4 12:03:40 2026]
Finished jobid: 3 (Rule: index_bam)
Finished jobid: 4 (Rule: shrink_bam)
2 of 5 steps (40%) done
"""
SINGLE = """\
Job 0 has been submitted with SLURM jobid 4100003 (log: logs/4100003.log).
"""


def test_submitted_jobs_show_without_a_scheduler():
    s, r = RunState({"index_bam", "shrink_bam", "summarise"}), LogReader()
    feed = lambda text: s.apply(r.feed(text.encode()), received=T0)
    feed(GROUPS)
    snap = s.snapshot(now=T0)
    assert (snap["submitted"], snap["queued"], snap["running"], snap["from_scheduler"]) == (2, 0, 0, False)
    feed(GROUP_DONE)                    # a group's jobs finish together, then one step line: one group is over
    assert s.snapshot(now=T0)["submitted"] == 1
    feed(SINGLE)
    assert s.snapshot(now=T0)["submitted"] == 2
    feed("[Fri Dec  4 12:05:00 2026]\nFinished jobid: 0 (Rule: summarise)\n3 of 5 steps (60%) done\n")
    assert s.snapshot(now=T0)["submitted"] == 1     # its own submission, not a group's
    feed("Complete log(s): .snakemake/log/x.snakemake.log\n")
    assert s.snapshot(now=T0)["submitted"] == 0


def test_a_failed_group_is_no_longer_submitted():
    s = RunState({"star_align"})
    s.apply([{"t": "submitted", "job": "7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d", "external": "4100001"},
             {"t": "submitted", "job": "5", "external": "4100002"},
             {"t": "error", "job": None, "rule": None, "group": "7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d"},
             {"t": "error", "job": "5", "rule": "star_align", "group": None}], received=T0)
    assert s.snapshot(now=T0)["submitted"] == 0


def test_local_jobs_count_as_running_overall():
    snap = RunState({"a"})
    snap.apply([{"t": "start", "job": "1", "rule": "a"}, {"t": "start", "job": "2", "rule": "z"}], received=T0)
    out = snap.snapshot(now=T0)
    assert (out["running"], out["submitted"], out["rules"]["a"]["running"]) == (2, 0, 1)


def test_overall_counts_come_from_the_scheduler_when_it_answers():
    s = RunState({"star_align"})
    s.apply([{"t": "submitted", "job": "7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d", "external": "4100001"}],
            received=T0)
    s.set_queue({"star_align": {"queued": 4, "running": 1}}, None, {"queued": 2, "running": 1})
    snap = s.snapshot(now=T0)
    assert (snap["queued"], snap["running"], snap["from_scheduler"]) == (2, 1, True)
    assert snap["rules"]["star_align"]["queued"] == 4         # a station still counts its rule's jobs
    s.set_queue(None, "squeue failed")
    snap = s.snapshot(now=T0)
    assert (snap["submitted"], snap["from_scheduler"]) == (1, False)


def test_a_local_job_runs_alongside_the_scheduler_counts():
    """A localrule runs on the head node, so squeue never lists it: it still counts as running."""
    s = RunState({"star_align", "plots"})
    s.apply([{"t": "start", "job": "1", "rule": "star_align"},
             {"t": "submitted", "job": "1", "external": "4100001"},
             {"t": "start", "job": "2", "rule": "plots"}], received=T0)
    s.set_queue({"star_align": {"queued": 0, "running": 1}}, None, {"queued": 0, "running": 1})
    snap = s.snapshot(now=T0)
    assert snap["rules"]["plots"]["running"] == 1 and snap["rules"]["star_align"]["running"] == 1
    assert (snap["running"], snap["from_scheduler"]) == (2, True)

# ---- job groups ----------------------------------------------------------------------------------------------
GROUP_STATS = """\
Job stats:
job            count
-----------  -------
align_reads        2
index_bam          2
shrink_bam         2
summarise          1
total              7

"""
SUBMIT = ("Job {uuid} has been submitted with SLURM jobid {ext} "
          "(log: /work/pipe/.snakemake/slurm_logs/group_per_sample_index_bam_...{ext}.log).\n")


def _grouped():
    s, r = RunState({"align_reads", "index_bam", "shrink_bam", "summarise"}), LogReader()
    feed = lambda text: s.apply(r.feed(text.encode()), received=T0)
    feed(GROUP_STATS)
    feed(SUBMIT.format(uuid="aaaa1111-0000-4000-8000-000000000001", ext="501").replace("...501.log", ".../501.log"))
    feed(SUBMIT.format(uuid="aaaa1111-0000-4000-8000-000000000002", ext="502").replace("...502.log", ".../502.log"))
    return s, feed


def test_a_group_is_learned_from_its_log_folder():
    s, _ = _grouped()
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert g["rules"] == ["index_bam"] and g["partial"] and g["submitted"] == 2


def test_the_finished_lines_of_one_submission_fill_in_its_group():
    s, feed = _grouped()
    feed("[Fri Dec  4 12:03:40 2026]\nFinished jobid: 3 (Rule: align_reads)\nFinished jobid: 4 (Rule: index_bam)\n"
         "Finished jobid: 5 (Rule: shrink_bam)\n3 of 7 steps (43%) done\n")
    feed("[Fri Dec  4 12:03:50 2026]\nFinished jobid: 6 (Rule: summarise)\n4 of 7 steps (57%) done\n")
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert g["rules"] == ["align_reads", "index_bam", "shrink_bam"] and not g["partial"]
    assert s.group_rules() == {"per_sample": {"align_reads", "index_bam", "shrink_bam"}}


def test_group_jobs_are_counted_from_the_queue():
    s, _ = _grouped()
    asked = s.known_jobs()
    jobs = {"502": {"state": "running", "group": "per_sample", "rules": ["index_bam"], "partial": True}}
    s.set_queue({}, None, {"queued": 0, "running": 1}, jobs, asked)      # 501 has gone: over
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert (g["running"], g["queued"], g["finished"], g["failed"]) == (1, 0, 1, 0)
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, s.known_jobs())
    assert s.snapshot(now=T0)["groups"]["per_sample"]["finished"] == 2


def test_a_job_submitted_after_the_poll_was_asked_is_not_over():
    s, feed = _grouped()
    asked = s.known_jobs()
    feed(SUBMIT.format(uuid="aaaa1111-0000-4000-8000-000000000003", ext="503").replace("...503.log", ".../503.log"))
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, asked)
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert (g["submitted"], g["finished"]) == (3, 2)


def test_a_failed_group_job_is_not_finished():
    s, feed = _grouped()
    feed("[Fri Dec  4 12:02:00 2026]\nError in group aaaa1111-0000-4000-8000-000000000001:\n"
         "    message: SLURM-job '501' failed, SLURM status is: 'FAILED'\n\n")
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, s.known_jobs())
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert (g["failed"], g["finished"]) == (1, 1)


def test_single_jobs_make_no_group():
    s = state(SLURM_RUN, {"merge", "star_align", "prepare"})
    assert s.snapshot(now=T0)["groups"] == {}


def test_group_jobs_finish_from_the_log_without_a_scheduler():
    s, feed = _grouped()
    feed(SUBMIT.format(uuid="bbbb2222-0000-4000-8000-000000000001", ext="601")
         .replace("group_per_sample_index_bam_...601.log", "group_wrap_summarise/601.log"))
    feed("[Fri Dec  4 12:03:40 2026]\nFinished jobid: 6 (Rule: summarise)\n1 of 7 steps (14%) done\n")
    groups = s.snapshot(now=T0)["groups"]
    assert groups["wrap"]["finished"] == 1          # the summarise group's job, though older ones were waiting
    assert groups["per_sample"]["finished"] == 0
    feed("[Fri Dec  4 12:04:40 2026]\nFinished jobid: 3 (Rule: align_reads)\nFinished jobid: 4 (Rule: index_bam)\n"
         "2 of 7 steps (29%) done\n")
    assert s.snapshot(now=T0)["groups"]["per_sample"]["finished"] == 1


def test_a_group_job_finished_in_the_log_is_not_still_running():
    s, feed = _grouped()
    jobs = {j: {"state": "running", "group": "per_sample", "rules": ["index_bam"], "partial": True}
            for j in ("501", "502")}
    s.set_queue({}, None, {"queued": 0, "running": 2}, jobs, s.known_jobs())
    feed("[Fri Dec  4 12:04:40 2026]\nFinished jobid: 3 (Rule: align_reads)\nFinished jobid: 4 (Rule: index_bam)\n"
         "2 of 7 steps (29%) done\n")
    g = s.snapshot(now=T0)["groups"]["per_sample"]
    assert (g["running"], g["finished"]) == (1, 1)
