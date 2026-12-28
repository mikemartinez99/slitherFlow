"""Folding log events (and scheduler counts) into a run snapshot."""
from datetime import datetime

from live_runlogs import FAILED_RUN, GROUP_ERROR_RUN, LOCAL_RUN, RETRY_RUN, SLURM_RUN, STOPPED_RUN
from slitherflow.live.runlog import LogReader
from slitherflow.live.runstate import RunState

T0 = 2_000_000_000.0


def state(log, map_rules):
    s, r = RunState(map_rules), LogReader()
    s.apply(r.feed(log.encode()) + r.finish(), received=T0)
    return s


def test_counts_from_a_local_run():
    s = state(LOCAL_RUN, map_rules={"download", "make_samples", "stage_reference"})
    snap = s.snapshot(now=T0)
    assert snap["rules"]["download"] == {"total": 1, "done": 1, "running": 0, "queued": 0, "failed": 0, "retried": 0,
                                         "more": False}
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
summarize        1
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
    s, r = RunState({"index_bam", "shrink_bam", "summarize"}), LogReader()
    feed = lambda text: s.apply(r.feed(text.encode()), received=T0)
    feed(GROUPS)
    snap = s.snapshot(now=T0)
    assert (snap["submitted"], snap["queued"], snap["running"], snap["from_scheduler"]) == (2, 0, 0, False)
    feed(GROUP_DONE)                    # a group's jobs finish together, then one step line: one group is over
    assert s.snapshot(now=T0)["submitted"] == 1
    feed(SINGLE)
    assert s.snapshot(now=T0)["submitted"] == 2
    feed("[Fri Dec  4 12:05:00 2026]\nFinished jobid: 0 (Rule: summarize)\n3 of 5 steps (60%) done\n")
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
summarize          1
total              7

"""
SUBMIT = ("Job {uuid} has been submitted with SLURM jobid {ext} "
          "(log: /work/pipe/.snakemake/slurm_logs/group_per_sample_index_bam_...{ext}.log).\n")


def _grouped():
    s, r = RunState({"align_reads", "index_bam", "shrink_bam", "summarize"}), LogReader()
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
    feed("[Fri Dec  4 12:03:50 2026]\nFinished jobid: 6 (Rule: summarize)\n4 of 7 steps (57%) done\n")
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
         .replace("group_per_sample_index_bam_...601.log", "group_wrap_summarize/601.log"))
    feed("[Fri Dec  4 12:03:40 2026]\nFinished jobid: 6 (Rule: summarize)\n1 of 7 steps (14%) done\n")
    groups = s.snapshot(now=T0)["groups"]
    assert groups["wrap"]["finished"] == 1          # the summarize group's job, though older ones were waiting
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


# ---- job records, details and estimates ----------------------------------------------------------------------
from datetime import timedelta  # noqa: E402

D0 = datetime(2026, 12, 4, 9, 0, 0)


def at(minutes):
    return {"t": "time", "at": D0 + timedelta(minutes=minutes)}


def sub(job, ext, rule):
    return {"t": "submitted", "job": job, "external": ext, "log": f".snakemake/slurm_logs/rule_{rule}/{ext}.log"}


def test_a_retry_keeps_both_attempts():
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 1}}, at(0), {"t": "start", "job": "1", "rule": "align"},
             sub("1", "500", "align"), at(5),
             {"t": "error", "job": "1", "rule": "align", "group": None}, {"t": "retry", "job": "1"},
             sub("1", "501", "align")], received=T0)
    assert [i for i, _ in s.ids_for("align")] == ["501", "500"]
    rows = s.details("align", {"500": {"slurm_state": "OUT_OF_MEMORY", "elapsed": 300}}, now=T0)["jobs"]
    old = next(r for r in rows if r["id"] == "500")
    assert (old["attempt"], old["slurm_state"], old["state"]) == (1, "OUT_OF_MEMORY", "failed")
    assert next(r for r in rows if r["id"] == "501")["attempt"] == 2


def test_local_job_duration_from_the_log():
    s = RunState({"plots"})
    s.apply([{"t": "stats", "counts": {"plots": 1}}, at(0), {"t": "start", "job": "3", "rule": "plots"}, at(7),
             {"t": "done", "job": "3", "rule": "plots"}], received=T0)
    d = s.details("plots", None, now=T0)
    assert d["jobs"][0]["id"] == "3" and d["jobs"][0]["elapsed"] == 420 and d["typical"] == 420


def test_slurm_jobs_take_no_duration_from_the_log():   # the rule block comes at submission, not start
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 1}}, at(0), {"t": "start", "job": "1", "rule": "align"},
             sub("1", "500", "align"), at(90), {"t": "done", "job": "1", "rule": "align"}], received=T0)
    d = s.details("align", None, now=T0)
    assert d["jobs"][0]["elapsed"] is None and d["typical"] is None and d["jobs"][0]["state"] == "done"


def test_squeue_elapsed_is_kept_after_the_job_leaves_the_queue():
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 1}}, sub("1", "500", "align")], received=T0)
    job = {"state": "running", "group": None, "rules": ["align"], "partial": False, "slurm_state": "RUNNING",
           "cpus": 4, "mem": 8 << 30, "limit": 3600, "elapsed": 1200, "reason": None}
    s.set_queue({"align": {"queued": 0, "running": 1}}, None, {"queued": 0, "running": 1}, {"500": job}, set())
    s.apply([{"t": "done", "job": "1", "rule": "align"}], received=T0)
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, {"500"})
    row = s.details("align", None, now=T0)["jobs"][0]
    assert (row["elapsed"], row["cpus"], row["mem_req"], row["limit"]) == (1200, 4, 8 << 30, 3600)


def _group_state():
    s = RunState({"star_align", "shrink_bam"})
    s.apply([{"t": "stats", "counts": {"star_align": 2, "shrink_bam": 2}},
             {"t": "submitted", "job": "aaaa1111-0000-4000-8000-000000000001", "external": "700",
              "log": ".snakemake/slurm_logs/group_per_sample_shrink_bam_star_align/700.log"},
             {"t": "submitted", "job": "aaaa1111-0000-4000-8000-000000000002", "external": "701",
              "log": ".snakemake/slurm_logs/group_per_sample_shrink_bam_star_align/701.log"}], received=T0)
    return s


def test_a_group_job_shows_under_each_of_its_rules():
    s = _group_state()
    assert [i for i, _ in s.ids_for("star_align")] == ["701", "700"] == [i for i, _ in s.ids_for("shrink_bam")]
    row = s.details("star_align", None, now=T0)["jobs"][0]
    assert row["group"] == "per_sample" and row["rules"] == ["shrink_bam", "star_align"]


def test_typical_for_a_rule_only_in_groups():
    s = _group_state()
    usage = {"700": {"slurm_state": "COMPLETED", "elapsed": 600, "max_rss": 3 << 30},
             "701": {"slurm_state": "COMPLETED", "elapsed": 1000, "max_rss": 5 << 30}}
    d = s.details("shrink_bam", usage, now=T0)
    assert (d["typical"], d["longest"], d["peak"], d["shared"]) == (800, 1000, 5 << 30, True)


def test_a_quiet_slurm_job_takes_its_rule_from_its_log_folder():
    s = RunState({"align"})
    s.apply([sub("4", "504", "align"), {"t": "submitted", "job": "5", "external": "505",
                                        "log": ".snakemake/slurm_logs/rule_align/sample_A/505.log"}], received=T0)
    assert [i for i, _ in s.ids_for("align")] == ["505", "504"]


def test_station_eta():
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 9}}] + [sub(str(i), str(500 + i), "align") for i in range(9)],
            received=T0)
    usage = {"500": {"slurm_state": "COMPLETED", "elapsed": 600}, "501": {"slurm_state": "COMPLETED", "elapsed": 600},
             "502": {"slurm_state": "RUNNING", "elapsed": 100}, "503": {"slurm_state": "RUNNING", "elapsed": 300}}
    s.apply([{"t": "done", "job": "0", "rule": "align"}, {"t": "done", "job": "1", "rule": "align"}], received=T0)
    s.at_once["align"] = 2
    # 2 running (mean 200 in, so about 400 to go), 5 waiting in waves of 2: 3 × 600
    assert s.details("align", usage, now=T0)["eta"] == 400 + 3 * 600


def test_run_eta_needs_five_finished_and_stops_at_the_end():
    s = RunState({"a"})
    s.apply([{"t": "stats", "counts": {"a": 20}}, at(0)], received=T0)
    for i in range(4):
        s.apply([at(i + 1), {"t": "done", "job": str(i), "rule": "a"}], received=T0)
    assert s.snapshot(now=T0)["eta"] is None
    s.apply([at(5), {"t": "done", "job": "4", "rule": "a"}], received=T0)
    assert s.snapshot(now=T0)["eta"] == 15 * 60          # 5 jobs in 5 min, 15 left
    s.apply([{"t": "end", "ok": True}], received=T0)
    assert s.snapshot(now=T0)["eta"] is None


def test_a_job_in_the_queue_shows_squeues_state():
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 1}}, sub("1", "500", "align")], received=T0)
    job = {"state": "queued", "group": None, "rules": ["align"], "partial": False, "slurm_state": "PENDING",
           "cpus": 4, "mem": None, "limit": None, "elapsed": 0, "reason": "Priority"}
    s.set_queue({"align": {"queued": 1, "running": 0}}, None, {"queued": 1, "running": 0}, {"500": job}, set())
    row = s.details("align", {"500": {"slurm_state": "RUNNING"}}, now=T0)["jobs"][0]     # sacct answered earlier
    assert (row["state"], row["slurm_state"], row["reason"]) == ("queued", "PENDING", "Priority")


def test_a_finished_jobs_last_squeue_sighting_is_not_final():   # final review, Important 1
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 3}}] + [sub(str(i), str(500 + i), "align") for i in range(3)],
            received=T0)
    seen = {"500": ("RUNNING", 1200), "501": ("PENDING", 0), "502": ("RUNNING", 5)}
    jobs = {e: {"state": "running" if st == "RUNNING" else "queued", "group": None, "rules": ["align"],
                "partial": False, "slurm_state": st, "cpus": 4, "mem": None, "limit": 3600, "elapsed": el,
                "reason": None} for e, (st, el) in seen.items()}
    s.set_queue({"align": {"queued": 1, "running": 2}}, None, {"queued": 1, "running": 2}, jobs, set())
    s.apply([{"t": "done", "job": str(i), "rule": "align"} for i in range(3)], received=T0)
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, set(seen))
    rows = {r["id"]: r for r in s.details("align", {"502": {"slurm_state": "RUNNING", "elapsed": 5}}, now=T0)["jobs"]}
    assert all(r["state"] == "done" and r["slurm_state"] in (None, "COMPLETED") for r in rows.values())
    assert rows["501"]["elapsed"] is None and rows["500"]["elapsed"] == 1200


def test_the_run_estimate_grows_through_a_quiet_stretch():      # final review, Important 4
    s = RunState({"a"})
    s.apply([{"t": "stats", "counts": {"a": 20}}, at(0)], received=T0)
    for i in range(5):
        s.apply([at(i + 1), {"t": "done", "job": str(i), "rule": "a"}], received=T0)
    assert s.snapshot(now=T0)["eta"] == 15 * 60
    assert s.snapshot(now=T0 + 3 * 3600)["eta"] > 3 * 3600      # nothing finished for 3 hours: slower than that


def _big(n_running=30, n_queued=10, n_done=420):
    """A rule with many jobs: the first n_done finished, then n_running running (elapsed rising with the id),
    then n_queued waiting."""
    s = RunState({"align"})
    n = n_done + n_running + n_queued
    s.apply([{"t": "stats", "counts": {"align": n}}] + [sub(str(i), str(1000 + i), "align") for i in range(n)],
            received=T0)
    s.apply([{"t": "done", "job": str(i), "rule": "align"} for i in range(n_done)], received=T0)
    jobs = {}
    for k in range(n_running):
        e = str(1000 + n_done + k)
        jobs[e] = {"state": "running", "group": None, "rules": ["align"], "partial": False, "slurm_state": "RUNNING",
                   "cpus": 1, "mem": None, "limit": 3600, "elapsed": 60 * k, "reason": None}
    for k in range(n_queued):
        e = str(1000 + n_done + n_running + k)
        jobs[e] = {"state": "queued", "group": None, "rules": ["align"], "partial": False, "slurm_state": "PENDING",
                   "cpus": 1, "mem": None, "limit": 3600, "elapsed": 0, "reason": "Priority"}
    s.set_queue({"align": {"queued": n_queued, "running": n_running}}, None,
                {"queued": n_queued, "running": n_running}, jobs, set())
    return s


def test_usage_is_asked_for_the_riskiest_running_then_the_latest_finished():
    ids = _big().usage_ids("align", 200)
    assert len(ids) == 200 and ids[0] == "1449" and ids[29] == "1420"      # running, furthest in first
    assert ids[30] == "1419" and ids[-1] == "1250"                          # then finished, newest first
    assert not {str(i) for i in range(1450, 1460)} & set(ids)               # waiting jobs have used nothing


def test_details_sends_at_most_200_rows_but_sums_up_them_all():
    d = _big().details("align", None, now=T0)
    assert len(d["jobs"]) == 200 and d["rows_total"] == 460
    assert d["jobs"][0]["id"] == "1449" and d["jobs"][0]["state"] == "running"      # riskiest first
    r = d["running"]
    assert (r["n"], r["min"], r["max"], r["near"]) == (30, 0, 29 * 60, 0)
    assert d["waiting"] == {"Priority": 10}
    assert len(_big().details("align", None, now=T0, limit=1000)["jobs"]) == 460


# A checkpoint adds jobs after the Job stats table, which is printed once: only the steps lines give the new total
GROWN_RUN = """Job stats:
job        count
-------  -------
all            1
split          1
work           1
total          3

[Fri Dec  4 12:00:00 2026]
localcheckpoint split:
    jobid: 1
DAG of jobs will be updated after completion.

[Fri Dec  4 12:00:05 2026]
Finished jobid: 1 (Rule: split)
1 of 6 steps (17%) done

[Fri Dec  4 12:00:06 2026]
localrule work:
    jobid: 4

[Fri Dec  4 12:00:07 2026]
localrule work:
    jobid: 5

[Fri Dec  4 12:00:09 2026]
Finished jobid: 4 (Rule: work)
2 of 6 steps (33%) done

[Fri Dec  4 12:00:10 2026]
Finished jobid: 5 (Rule: work)
3 of 6 steps (50%) done
"""


def test_jobs_added_by_a_checkpoint_raise_the_totals():
    snap = state(GROWN_RUN, map_rules={"split", "work"}).snapshot(now=T0)
    assert snap["total"] == 6 and snap["grown"] == 3              # the steps lines' total, not the table's
    work = snap["rules"]["work"]
    assert (work["done"], work["total"], work["more"]) == (2, 2, True)     # never "2 of 1"; and it may not be all
    assert snap["rules"]["split"]["more"] is False


def test_a_rule_that_outgrew_the_table_is_complete_once_the_run_ends():
    log = GROWN_RUN + "\n[Fri Dec  4 12:00:20 2026]\n6 of 6 steps (100%) done\nComplete log(s): /x/y.log\n"
    snap = state(log, map_rules={"work"}).snapshot(now=T0)
    assert snap["ended"] == "finished" and snap["rules"]["work"]["more"] is False


def test_a_run_without_checkpoints_has_not_grown():
    snap = state(LOCAL_RUN, map_rules={"download"}).snapshot(now=T0)
    assert snap["grown"] == 0 and snap["rules"]["download"]["more"] is False


# ---- a job's log file, for Why did it fail? -----------------------------------------------------------------
def test_a_jobs_log_is_the_slurm_log_of_its_latest_attempt_or_its_rules_log():
    s = RunState({"align"})
    s.apply([{"t": "files", "job": "5", "log": "logs/align/a.log", "benchmark": None},
             {"t": "start", "job": "5", "rule": "align"},
             sub("5", "4100001", "align"), sub("5", "4100002", "align"),
             {"t": "files", "job": "6", "log": "logs/align/b.log", "benchmark": None},
             {"t": "start", "job": "6", "rule": "align"}], received=T0)
    assert s.log_for("4100001") == (True, ".snakemake/slurm_logs/rule_align/4100001.log")
    assert s.log_for("5") == (True, ".snakemake/slurm_logs/rule_align/4100002.log")   # the latest attempt's
    assert s.log_for("6") == (True, "logs/align/b.log")                               # run here: the rule's log
    assert s.log_for("nope") == (False, None) and s.log_for("") == (False, None)


def test_a_job_without_a_logged_log_is_known_but_has_no_path():
    s = RunState({"align"})
    s.apply([{"t": "start", "job": "7", "rule": "align"}], received=T0)
    assert s.log_for("7") == (True, None)


# ---- benchmark files, for a run without SLURM -------------------------------------------------------------------
def _benched(n):
    ev = [{"t": "stats", "counts": {"plots": n}}]
    for i in range(n):
        ev += [at(i), {"t": "files", "job": str(i), "log": None, "benchmark": f"bench/{i}.tsv"},
               {"t": "start", "job": str(i), "rule": "plots"}, at(i + 1), {"t": "done", "job": str(i), "rule": "plots"}]
    ev += [{"t": "start", "job": "x", "rule": "plots"}, {"t": "files", "job": "x", "log": None, "benchmark": "b/x.tsv"}]
    s = RunState({"plots"})
    s.apply(ev, received=T0)
    return s


def test_benchmark_files_of_finished_jobs_newest_first_and_capped():
    s = _benched(5)
    assert s.bench_for("plots", 3) == ([("4", "bench/4.tsv"), ("3", "bench/3.tsv"), ("2", "bench/2.tsv")], 5)
    assert s.bench_for("other", 3) == ([], 0)


def test_benchmark_usage_shows_in_a_local_jobs_row():
    s = _benched(2)
    d = s.details("plots", {"1": {"elapsed": 58.5, "max_rss": 3 << 30, "cpu_time": 50.0}}, now=T0)
    row = next(r for r in d["jobs"] if r["id"] == "1")
    assert (row["elapsed"], row["max_rss"], row["cpu_time"]) == (58.5, 3 << 30, 50.0)
    assert next(r for r in d["jobs"] if r["id"] == "0")["elapsed"] == 60.0 and d["peak"] == 3 << 30


# ---- where the time goes: waiting in the queue ------------------------------------------------------------------
def q(state, reason=None, elapsed=0, group=None, rules=()):
    return {"state": state, "group": group, "rules": list(rules), "partial": False, "reason": reason,
            "slurm_state": "PENDING" if state == "queued" else "RUNNING", "cpus": 1, "mem": None, "limit": 3600,
            "elapsed": elapsed}


def _queued_state():
    s = RunState({"align", "plots"})
    s.apply([{"t": "stats", "counts": {"align": 3, "plots": 1}}], received=T0)
    s.set_queue({}, None, {"queued": 0, "running": 0}, {}, (), now=T0)                 # watching from T0
    return s


def test_pending_reasons_are_summed_over_the_jobs_in_the_queue_now():
    s = _queued_state()
    jobs = {"1": q("queued", "Priority"), "2": q("queued", "Resources"), "3": q("queued", "Priority"),
            "4": q("running"), "5": q("queued")}
    s.set_queue({}, None, {"queued": 4, "running": 1}, jobs, (), now=T0 + 20)
    snap = s.snapshot(now=T0 + 20)
    assert snap["queued_why"] == [["Priority", 2], ["Resources", 1], ["no reason given", 1]]
    assert sum(n for _, n in snap["queued_why"]) == snap["queued"]
    s.set_queue({}, None, {"queued": 0, "running": 1}, {"4": q("running")}, (), now=T0 + 40)    # gone: not counted
    assert s.snapshot(now=T0 + 40)["queued_why"] == []
    s.set_queue(None, "could not read the SLURM queue")
    assert s.snapshot(now=T0 + 60)["queued_why"] == []


def test_a_jobs_wait_runs_from_its_submission_to_when_squeue_saw_it_start():
    s = _queued_state()
    s.apply([sub("1", "900", "align")], received=T0 + 10)
    s.set_queue({}, None, None, {"900": q("queued", "Priority")}, (), now=T0 + 30)
    s.set_queue({}, None, None, {"900": q("running", elapsed=20)}, (), now=T0 + 60)    # started at T0 + 40
    assert s.waits["900"] == 30
    s.set_queue({}, None, None, {"900": q("running", elapsed=50)}, (), now=T0 + 90)    # the first sighting counts
    assert s.waits["900"] == 30


def test_a_job_never_seen_queued_waited_less_than_an_interval():
    s = _queued_state()
    s.apply([sub("1", "901", "align")], received=T0 + 10)
    s.set_queue({}, None, None, {"901": q("running", elapsed=15)}, (), now=T0 + 30)
    assert s.waits["901"] == 5


def test_jobs_from_before_slitherflow_was_watching_have_no_wait():
    s = RunState({"align"})
    s.apply([{"t": "stats", "counts": {"align": 3}}, sub("1", "902", "align"), sub("2", "903", "align")],
            received=T0)                                 # a log read at startup: submitted who knows when
    s.set_queue({}, None, None, {"902": q("queued"), "903": q("running", elapsed=5)}, (), now=T0 + 1)
    s.set_queue({}, None, None, {"902": q("running", elapsed=5)}, (), now=T0 + 30)
    s.apply([sub("3", "904", "align")], received=T0 + 40)      # caught up late, but it had started an hour ago
    s.set_queue({}, None, None, {"904": q("running", elapsed=3600)}, (), now=T0 + 60)
    assert s.waits == {}
    assert s.snapshot(now=T0 + 60)["time"] == {}


def test_typical_wait_and_run_per_rule_go_in_the_snapshot_and_details():
    s = _queued_state()
    s.apply([sub("1", "910", "align"), sub("2", "911", "align"), sub("3", "912", "align")], received=T0 + 10)
    s.set_queue({}, None, None, {e: q("queued") for e in ("910", "911", "912")}, (), now=T0 + 20)
    s.set_queue({}, None, None, {"910": q("running", elapsed=10), "911": q("running", elapsed=0),
                                 "912": q("queued")}, (), now=T0 + 50)     # waited 30 and 40
    s.apply([{"t": "done", "job": "1", "rule": "align"}], received=T0 + 140)            # ran 100
    s.set_queue({}, None, None, {"911": q("running", elapsed=60), "912": q("running", elapsed=0)}, (), now=T0 + 110)
    assert s.waits == {"910": 30, "911": 40, "912": 100}
    t = s.snapshot(now=T0 + 110)["time"]["align"]
    assert t == {"wait": 40, "run": 60, "n": 3}                      # runs: 100, 60 so far, 0 so far
    d = s.details("align", None, now=T0 + 110)
    assert d["waited"] == {"typical": 40, "longest": 100, "n": 3}
    assert s.details("plots", None, now=T0 + 110)["waited"] is None


def test_a_group_jobs_wait_counts_for_each_of_its_rules():
    s = _queued_state()
    s.apply([{"t": "submitted", "job": "aaaa-1", "external": "920",
              "log": ".snakemake/slurm_logs/group_g_align_plots/920.log"}], received=T0 + 10)
    s.set_queue({}, None, None, {"920": q("queued", group="g", rules=["align", "plots"])}, (), now=T0 + 20)
    s.set_queue({}, None, None, {"920": q("running", elapsed=5, group="g", rules=["align", "plots"])}, (),
                now=T0 + 50)
    t = s.snapshot(now=T0 + 50)["time"]
    assert t["align"]["wait"] == t["plots"]["wait"] == 35


# ---- the tuning report ------------------------------------------------------------------------------------------
from slitherflow.live.runstate import tune, suggest_mem_mb, suggest_runtime_min    # noqa: E402

MiB, GiB = 1 << 20, 1 << 30


def test_suggested_memory_is_three_times_the_peak_rounded_up():
    assert suggest_mem_mb(None) is None
    assert suggest_mem_mb(10 * MiB) == 256                       # never below 256 MB
    assert suggest_mem_mb(200 * MiB) == 768                      # 600 -> the next 256 MB
    assert suggest_mem_mb(int(2.2 * GiB)) == 7168                # 6.6 GB -> the next GB
    assert suggest_mem_mb(10 * GiB) == 32768                     # 30 GB -> the next 4 GB


def test_suggested_runtime_is_twice_the_longest_rounded_up():
    assert suggest_runtime_min(None) is None
    assert suggest_runtime_min(20) == 5 and suggest_runtime_min(700) == 25          # minutes: the next 5
    assert suggest_runtime_min(3 * 3600) == 360 and suggest_runtime_min(2 * 3600 + 60) == 270     # the next 30
    assert suggest_runtime_min(5 * 3600) == 600                                      # over 6 h: the next hour


def test_a_tuning_row_from_finished_jobs():
    jobs = [{"elapsed": 600, "max_rss": 2 * GiB, "cpu_time": 2400, "cpus": 8, "mem_req": 32 * GiB, "limit": 14400},
            {"elapsed": 1200, "max_rss": 3 * GiB, "cpu_time": 4800, "cpus": 8, "mem_req": 32 * GiB, "limit": 14400},
            {"elapsed": 900, "max_rss": None, "cpu_time": None, "cpus": 8, "mem_req": 32 * GiB, "limit": 14400}]
    row = tune("align", 40, jobs, wait=95)
    assert row == {"rule": "align", "done": 40, "sampled": 3, "asked": {"cpus": 8, "mem": 32 * GiB, "limit": 14400},
                   "peak": 3 * GiB, "longest": 1200, "typical": 900, "cpu_eff": 0.5, "wait": 95,
                   "mem_mb": 9216, "runtime": 40, "flag": "over"}     # 32 GB asked, more than 5x the 3 GB peak
    tight = tune("a", 1, [{"elapsed": 60, "max_rss": 3 * GiB, "cpu_time": None, "cpus": 1, "mem_req": 4 * GiB,
                           "limit": None}])
    assert tight["flag"] == "tight" and tight["cpu_eff"] is None and tight["wait"] is None
    assert tune("a", 1, [{"elapsed": 60, "max_rss": 1 * GiB, "cpu_time": None, "cpus": 1, "mem_req": 3 * GiB,
                          "limit": None}])["flag"] is None


def test_the_tuning_sample_is_each_rules_latest_finished_jobs_last_attempt_only():
    s = RunState({"align"})
    ev = [{"t": "stats", "counts": {"align": 40, "plots": 2}}]
    for i in range(40):
        ev += [sub(str(i), str(5000 + i), "align"), at(i), {"t": "done", "job": str(i), "rule": "align"}]
    ev += [sub("p", "6000", "plots"), sub("p", "6001", "plots"), at(50), {"t": "done", "job": "p", "rule": "plots"},
           sub("q", "6002", "plots")]                                        # still running: not a sample
    ev += [{"t": "submitted", "job": "aaaa-1", "external": "7000",
            "log": ".snakemake/slurm_logs/group_g_align_plots/7000.log"}]   # a group job: the whole group's figures
    s.apply(ev, received=T0)
    got = s.tuning_ids(30, 2000)
    assert got["align"] == [str(5000 + i) for i in range(39, 9, -1)] and got["plots"] == ["6001"]
    assert sum(map(len, s.tuning_ids(30, 20).values())) <= 20                  # a cap over all the rules
    assert sum(map(len, s.tuning_ids(30, 1).values())) == 1                    # even with more rules than the cap
