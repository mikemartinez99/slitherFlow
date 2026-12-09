"""Scheduler counts: which rules a SLURM job belongs to, and what squeue says about them."""
import subprocess

import pytest

from slitherflow.schedulers import NoScheduler, Slurm, make_scheduler, rules_in_comment

RULES = {"star_align", "shrink_bam", "index_bam", "regtools_junctions", "summarise"}


def test_rules_in_a_comment():
    assert rules_in_comment("rule_summarise", RULES) == ["summarise"]
    assert rules_in_comment("rule_summarise_wildcards_sample=A", RULES) == ["summarise"]
    assert rules_in_comment("rule_per_sample_index_bam_regtools_junctions_shrink_bam",
                            RULES) == ["index_bam", "regtools_junctions", "shrink_bam"]
    assert rules_in_comment("rule_per_sample_index_bam_regt...", RULES) == ["index_bam"]


def test_the_longer_of_two_rule_names_wins():
    assert rules_in_comment("rule_align_reads", {"align", "align_reads"}) == ["align_reads"]
    assert rules_in_comment("rule_align", {"align", "align_reads"}) == ["align"]


def test_only_whole_pieces_match():
    assert rules_in_comment("rule_sorted_index_bam", {"ind"}) == []
    assert rules_in_comment("rule_sorted_index_bam", {"index"}) == ["index"]
    assert rules_in_comment("rule_summarise_wildcards_summarise", RULES) == ["summarise"]


def test_counts_from_squeue():
    out = "1|PENDING|rule_summarise\n2|RUNNING|rule_summarise\n3|RUNNING|rule_per_sample_index_bam_shrink_bam\n"
    counts, note, totals, _ = Slurm("RUN", lambda cmd: out, RULES).poll()
    assert counts["summarise"] == {"queued": 1, "running": 1}
    assert counts["shrink_bam"] == {"queued": 0, "running": 1}
    assert note is None


def test_only_a_job_on_a_node_counts_as_running():   # held, requeued or suspended jobs are waiting
    out = "".join(f"{i}|{state}|rule_summarise\n" for i, state in enumerate(
        ["RUNNING", "COMPLETING", "CONFIGURING", "SUSPENDED", "REQUEUE_HOLD", "REQUEUED", "PENDING"]))
    counts, _, totals, _ = Slurm("RUN", lambda cmd: out, RULES).poll()
    assert counts["summarise"] == {"queued": 4, "running": 3} and totals == {"queued": 4, "running": 3}

def test_totals_count_each_slurm_job_once():        # a group job is one job, and off-map jobs count too
    out = ("1|PENDING|rule_per_sample_index_bam_shrink_bam\n2|RUNNING|rule_per_sample_index_bam_shrink_bam\n"
           "3|RUNNING|rule_tidy_up\n4|PENDING|rule_tidy_up\n5|PENDING|\n")
    counts, _, totals, _ = Slurm("RUN", lambda cmd: out, RULES).poll({"tidy_up"})
    assert totals == {"queued": 3, "running": 2}
    assert counts["index_bam"] == counts["shrink_bam"] == {"queued": 1, "running": 1}
    assert "tidy_up" not in counts


def test_an_off_map_rule_containing_a_map_rule_name_counts_for_itself():
    out = "1|RUNNING|rule_pre_merge\n2|PENDING|rule_merge_extra\n3|RUNNING|rule_merge\n"
    counts, _, totals, _ = Slurm("RUN", lambda cmd: out, {"merge"}).poll({"merge", "pre_merge", "merge_extra"})
    assert counts == {"merge": {"queued": 0, "running": 1}}
    assert totals == {"queued": 1, "running": 2}


def test_configuring_and_completing_count_as_running():
    out = "1|CONFIGURING|rule_summarise\n2|COMPLETING|rule_summarise\n"
    counts, _, _, _ = Slurm("RUN", lambda cmd: out, RULES).poll()
    assert counts["summarise"] == {"queued": 0, "running": 2}


def test_no_jobs_gives_empty_counts():
    assert Slurm("RUN", lambda cmd: "", RULES).poll() == ({}, None, {"queued": 0, "running": 0}, {})


def test_the_squeue_command():
    seen = []
    Slurm("RUN-ID", lambda cmd: seen.append(cmd) or "", RULES).poll()
    assert seen == ["squeue --name RUN-ID -h -o '%i|%T|%C|%m|%l|%M|%r|%k'"]


def test_the_run_id_is_quoted():
    seen = []
    Slurm("RUN ID;rm", lambda cmd: seen.append(cmd) or "", RULES).poll()
    assert seen == ["squeue --name 'RUN ID;rm' -h -o '%i|%T|%C|%m|%l|%M|%r|%k'"]


@pytest.mark.parametrize("error", [
    OSError("squeue: command not found"),
    subprocess.CalledProcessError(1, "squeue"),
    subprocess.TimeoutExpired("squeue", 10),
])
def test_squeue_failing_falls_back_and_says_why(error):      # Review Focus 4
    def broken(cmd):
        raise error
    counts, note, totals, _ = Slurm("RUN", broken, RULES).poll()
    assert counts is None and totals is None and "squeue" in note


def test_a_failed_squeue_note_is_short():
    def broken(cmd):
        raise subprocess.CalledProcessError(255, ["ssh", "-o", "ControlPath=/tmp/sf-x/%C", "h", cmd],
                                            stderr=b"\nslurm_load_jobs error: Unable to contact slurm controller\nmore\n")
    _, note, _, _ = Slurm("RUN", broken, RULES).poll()
    assert note == ("could not read the SLURM queue "
                    "(squeue failed: slurm_load_jobs error: Unable to contact slurm controller)")


def test_no_scheduler_has_no_counts():
    assert NoScheduler().poll() == (None, None, None, None)


def test_make_scheduler_kinds():
    run = lambda cmd: ""
    assert isinstance(make_scheduler("none", "RUN", run, RULES), NoScheduler)
    assert make_scheduler("none", "RUN", run, RULES).poll() == (None, None, None, None)
    assert isinstance(make_scheduler("auto", "RUN", run, RULES), Slurm)
    assert make_scheduler("auto", None, run, RULES).poll() == (None, None, None, None)
    assert isinstance(make_scheduler("slurm", "RUN", run, RULES), Slurm)


def test_slurm_without_a_run_id_waits_for_it():
    assert make_scheduler("slurm", None, lambda cmd: "", RULES).poll() == (
        None, "waiting for the SLURM run ID", None, None)


def test_unknown_scheduler_kind_is_an_error():
    with pytest.raises(ValueError):
        make_scheduler("pbs", "RUN", lambda cmd: "", RULES)


# ---- job groups ----------------------------------------------------------------------------------------------
from slitherflow.schedulers import cut_off, read_job_name

GROUP_RULES = {"align_reads", "index_bam", "shrink_bam", "count_reads", "sample_qc", "quant"}


def test_a_single_jobs_name_has_no_group():
    assert read_job_name("rule_index_bam_wildcards_s1", GROUP_RULES) == (None, ["index_bam"], False)


def test_a_group_jobs_comment_names_its_group_and_rules():
    assert read_job_name("rule_per_sample_count_reads_index_bam", GROUP_RULES) == (
        "per_sample", ["count_reads", "index_bam"], False)


def test_a_list_cut_short_is_partial():
    assert read_job_name("rule_per_sample_count_reads_index_bam_...", GROUP_RULES) == (
        "per_sample", ["count_reads", "index_bam"], True)


def test_a_log_folder_names_its_group_too():
    assert read_job_name("group_by_sample_quant", GROUP_RULES) == ("by_sample", ["quant"], False)


def test_a_group_name_ending_in_part_of_a_rule_name():     # "sample" begins "sample_qc"
    assert read_job_name("rule_per_sample_quant_sample_qc", GROUP_RULES) == ("per_sample", ["quant", "sample_qc"],
                                                                             False)


def test_the_rules_cut_off_come_after_the_last_listed():
    groups = {"per_sample": {"align_reads", "count_reads", "index_bam", "shrink_bam"}}
    assert cut_off("per_sample", ["count_reads", "index_bam"], True, groups) == {"shrink_bam"}
    assert cut_off("per_sample", ["count_reads", "index_bam"], False, groups) == set()
    assert cut_off("other", ["count_reads"], True, groups) == set()


def test_a_cut_short_group_job_counts_for_the_rules_cut_off():
    out = "7|RUNNING|rule_per_sample_count_reads_index_bam_...\n"
    groups = {"per_sample": {"align_reads", "count_reads", "index_bam", "shrink_bam"}}
    counts, _, totals, jobs = Slurm("RUN", lambda cmd: out, GROUP_RULES).poll(GROUP_RULES, groups)
    assert set(counts) == {"count_reads", "index_bam", "shrink_bam"}     # not align_reads: it sorts first
    assert totals == {"queued": 0, "running": 1}
    assert {k: jobs["7"][k] for k in ("state", "group", "rules", "partial")} == {
        "state": "running", "group": "per_sample", "rules": ["count_reads", "index_bam"], "partial": True}


# ---- requests, times and usage -------------------------------------------------------------------------------
from slitherflow.schedulers import parse_duration, parse_mem  # noqa: E402

G, M = 1024 ** 3, 1024 ** 2


def test_parse_mem():
    assert parse_mem("") is None and parse_mem("0") == 0
    assert parse_mem("4000M") == 4000 * M and parse_mem("4G") == 4 * G
    assert parse_mem("1.5T") == int(1.5 * 1024 * G) and parse_mem("512K") == 512 * 1024
    assert parse_mem("16000Mn") == 16000 * M and parse_mem("2000Mc") == 2000 * M
    assert parse_mem("7500") == 7500 * M          # SLURM's bare numbers are MB


def test_parse_duration():
    assert parse_duration("2-03:04:05") == 183845 and parse_duration("1:12:03") == 4323
    assert parse_duration("05:06.5") == 306.5 and parse_duration("1-00:00:00") == 86400
    assert parse_duration("UNLIMITED") is None and parse_duration("INVALID") is None
    assert parse_duration("") is None and parse_duration("Partition_Limit") is None


def test_squeue_extra_columns():
    out = "7|RUNNING|8|32G|4:00:00|1:12:03|None|rule_summarise|odd\n8|PENDING|2|4000M|1:00:00|0:00|Priority|rule_summarise\n"
    _, _, _, jobs = Slurm("RUN", lambda cmd: out, RULES).poll()
    j = jobs["7"]
    assert (j["cpus"], j["mem"], j["limit"], j["elapsed"], j["slurm_state"]) == (8, 32 * G, 14400, 4323, "RUNNING")
    assert j["reason"] is None and jobs["8"]["reason"] == "Priority" and jobs["8"]["state"] == "queued"


def test_the_squeue_command_asks_for_the_extra_columns():
    seen = []
    Slurm("RUN", lambda cmd: seen.append(cmd) or "", RULES).poll()
    assert "'%i|%T|%C|%m|%l|%M|%r|%k'" in seen[0]


SACCT = """\
100|COMPLETED|00:52:00|04:00:00|8|32G||
100.batch|COMPLETED|00:52:00||8||20G|01:00:00
100.extern|COMPLETED|00:52:00||8||1M|00:00:01
100.0|COMPLETED|00:30:00||8||21G|02:00:00
101|OUT_OF_MEMORY|00:10:00|04:00:00|8|32G||
101.batch|OUT_OF_MEMORY|00:10:00||8||32G|00:20:00
"""


def test_sacct_steps_fold_into_their_job():
    calls = []
    run = lambda cmd: calls.append(cmd) or (SACCT if cmd.startswith("sacct") else "")
    got = Slurm("RUN", run, RULES).details(["100", "101"])
    assert got["100"] == {"slurm_state": "COMPLETED", "elapsed": 3120, "limit": 14400, "cpus": 8, "mem_req": 32 * G,
                          "max_rss": 21 * G, "cpu_time": 3 * 3600}
    assert got["101"]["slurm_state"] == "OUT_OF_MEMORY" and got["101"]["max_rss"] == 32 * G
    assert "-n -P" in calls[0] and "JobID,State,Elapsed,Timelimit,AllocCPUS,ReqMem,MaxRSS,TotalCPU" in calls[0]
    assert not any(c.startswith("sstat") for c in calls)          # nothing running


def test_sacct_is_asked_in_chunks():
    calls = []
    Slurm("RUN", lambda cmd: calls.append(cmd) or "", RULES).details([str(i) for i in range(450)])
    sacct = [c for c in calls if c.startswith("sacct")]
    assert len(sacct) == 3 and all(len(c.split(" -j ")[1].split()[0].split(",")) <= 200 for c in sacct)


def test_sstat_raises_the_peak_of_a_running_job():
    def run(cmd):
        if cmd.startswith("sacct"):
            return "200|RUNNING|01:00:00|04:00:00|4|16G||\n200.batch|RUNNING|01:00:00||4|||\n"
        return "200.batch|9G\n"
    got = Slurm("RUN", run, RULES).details(["200"])
    assert got["200"]["max_rss"] == 9 * G and got["200"]["slurm_state"] == "RUNNING"


def test_a_failed_sstat_is_ignored():
    def run(cmd):
        if cmd.startswith("sstat"):
            raise subprocess.CalledProcessError(1, cmd)
        return "200|RUNNING|01:00:00|04:00:00|4|16G||\n"
    assert Slurm("RUN", run, RULES).details(["200"])["200"]["max_rss"] is None


def test_no_scheduler_has_no_details():
    assert NoScheduler().details(["1"]) == {}


def test_a_per_cpu_request_is_for_every_core():                  # final review, Important 2
    out = "300|COMPLETED|00:10:00|01:00:00|8|2000Mc||\n"
    assert Slurm("RUN", lambda cmd: out, RULES).details(["300"])["300"]["mem_req"] == 8 * 2000 * M


def test_sstat_asks_about_at_most_50_running_jobs_nearest_their_limit():
    calls = []

    def run(cmd):
        calls.append(cmd)
        if cmd.startswith("sacct"):
            ids = cmd.split(" -j ")[1].split()[0].split(",")
            return "".join(f"{i}|RUNNING|00:{int(i) % 60:02d}:00|01:00:00|1|1G||\n" for i in ids)
        return ""
    Slurm("RUN", run, RULES).details([str(i) for i in range(450)])
    asked = [c.split(" -j ")[1].split()[0].split(",") for c in calls if c.startswith("sstat")]
    assert sum(map(len, asked)) == 50 and len(asked) == 1
    assert {int(i) % 60 for a in asked for i in a} == {59, 58, 57, 56, 55, 54, 53, 52}  # furthest into their hour


# ---- Snakemake benchmark files (runs without SLURM) -------------------------------------------------------------
def test_benchmark_files_are_read_in_one_command_and_parsed_by_their_header():
    from slitherflow.schedulers import read_benchmarks
    seen = []
    out = ("#sf\ns\th:m:s\tmax_rss\tmax_vms\tmax_uss\tmax_pss\tio_in\tio_out\tmean_load\tcpu_time\n"
           "12.5\t0:00:12\t2048.5\t3000\t1\t1\t0\t0\t90\t11.0\n"
           "#sf\n"                                                       # a file that isn't there
           "#sf\njobid\trule_name\ts\tcpu_time\tmax_rss\n3\talign\t7\tNA\tNA\n")   # newer columns, in another order
    got = read_benchmarks(lambda cmd: seen.append(cmd) or out, ["'a b.tsv'", "b.tsv", "c.tsv"])
    assert len(seen) == 1 and "'a b.tsv' b.tsv c.tsv" in seen[0] and seen[0].count("#sf") == 1
    assert got == [{"elapsed": 12.5, "max_rss": int(2048.5 * 2 ** 20), "cpu_time": 11.0}, None,
                   {"elapsed": 7.0, "max_rss": None, "cpu_time": None}]
    assert read_benchmarks(lambda cmd: seen.append(cmd), []) == [] and len(seen) == 1     # nothing to read: no command
