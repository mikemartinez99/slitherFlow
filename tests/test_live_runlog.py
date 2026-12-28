"""Reading a Snakemake log into events. The samples below are hand-written in the wording of Snakemake 9 (and the
SLURM executor plugin); the paths, IDs and names are made up."""
from datetime import datetime

from slitherflow.live.runlog import LogReader
from live_runlogs import (CONSOLE_RUN, FAILED_RUN, GROUP_ERROR_RUN, LOCAL_RUN, ORPHAN_CONSOLE, RETRY_RUN, SLURM_MESSAGES,
                     SLURM_RUN, STOPPED_RUN, console)


def events(*chunks):
    r = LogReader()
    out = [e for c in chunks for e in r.feed(c.encode())]
    return out + r.finish()


def test_a_local_run():                     # rule blocks, finishes, steps, end
    ev = events(LOCAL_RUN)
    assert ev[0] == {"t": "stats", "counts": {"download": 1, "make_samples": 2}}
    assert {"t": "start", "job": "2", "rule": "download"} in ev
    assert {"t": "done", "job": "2", "rule": "download"} in ev
    assert ev[-1] == {"t": "end", "ok": True}
    assert [e["job"] for e in ev if e["t"] == "start"] == ["2", "1", "0"]
    assert [e["job"] for e in ev if e["t"] == "done"] == ["2", "1", "0"]


def test_a_slurm_run_with_groups():         # run ID, UUID submits, per-rule finishes, no rule blocks
    ev = events(SLURM_RUN)
    assert {"t": "slurm", "run_id": "1b2c3d4e-5f60-4a71-8b92-c3d4e5f60718"} in ev
    assert {"t": "submitted", "job": "7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d", "external": "4100001",
            "log": "logs/slurm/4100001.log"} in ev
    assert [e for e in ev if e["t"] == "start"] == []
    assert [e["rule"] for e in ev if e["t"] == "done"] == ["prepare", "star_align", "star_align", "merge"]
    assert ev[0] == {"t": "stats", "counts": {"merge": 1, "star_align": 2, "prepare": 1}}
    assert ev[-1] == {"t": "end", "ok": True}


def test_console_copies_are_dropped():      # Review Focus 2
    assert events(CONSOLE_RUN) == events(SLURM_RUN)    # same run, each message also with INFO:snakemake.logging:


def test_console_copies_are_dropped_whichever_comes_first():
    assert events(console(SLURM_MESSAGES, copy_first=True)) == events(SLURM_RUN)


def test_messages_without_a_twin_are_not_a_problem():
    assert events(ORPHAN_CONSOLE) == events(SLURM_RUN)
    r = LogReader()
    data = ORPHAN_CONSOLE.encode()
    assert [e for i in range(len(data)) for e in r.feed(data[i:i + 1])] + r.finish() == events(SLURM_RUN)


def test_a_prefixed_message_with_no_twin_swallows_nothing_else():
    text = "INFO:snakemake.logging:Workflow has started!\n" + LOCAL_RUN
    assert events(text) == events(LOCAL_RUN)


def test_console_copies_of_blocks_and_errors_are_dropped():
    messages = [m.rstrip("\n") for m in RETRY_RUN.split("\n\n")]
    messages[0] += "\n"                                  # the Job stats table ends with a newline of its own
    for first in (False, True):
        assert events(console(messages, first)) == events(RETRY_RUN)


def test_a_line_split_across_reads():       # Review Focus 1, incl. a multi-byte character cut in two
    whole = SLURM_RUN.encode()
    k = whole.index(b"Finished jobid") + 5
    r = LogReader()
    split = r.feed(whole[:k]) + r.feed(whole[k:]) + r.finish()
    assert split == events(SLURM_RUN)


def test_a_multibyte_character_cut_in_two():
    text = LOCAL_RUN.replace("resources/panel.txt\n    jobid: 2", "resources/pané.txt\n    jobid: 2", 1)
    data = text.encode()
    k = data.index("é".encode()) + 1
    r = LogReader()
    assert r.feed(data[:k]) + r.feed(data[k:]) + r.finish() == events(text)


def test_one_byte_at_a_time():
    for text in (LOCAL_RUN, CONSOLE_RUN, console(SLURM_MESSAGES, copy_first=True), RETRY_RUN):
        r = LogReader()
        out = [e for b in text.encode() for e in r.feed(bytes([b]))] + r.finish()
        assert out == events(text)


def test_errors_and_retries():
    ev = events(RETRY_RUN)
    assert {"t": "error", "job": "5", "rule": "align", "group": None} in ev
    assert {"t": "retry", "job": "5"} in ev
    assert {"t": "start", "job": "5", "rule": "align"} in ev
    assert {"t": "done", "job": "5", "rule": "align"} in ev


def test_a_group_error():
    ev = events(GROUP_ERROR_RUN)
    assert {"t": "error", "job": None, "rule": None,
            "group": "7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d"} in ev
    assert [e for e in ev if e["t"] in ("start", "error")] == [e for e in ev if e["t"] == "error"]


def test_snakemake_8_finish():
    assert {"t": "done", "job": "3", "rule": None} in events("Finished job 3.\n")


def test_a_failed_run_ends_not_ok():
    ev = events(FAILED_RUN)
    assert ev[-1] == {"t": "end", "ok": False}      # the closing "Complete log(s)" does not turn it into a success
    assert [e for e in ev if e["t"] == "end"] == [ev[-1]]


def test_a_stopped_run_ends_not_ok_and_says_so():
    ev = events(STOPPED_RUN)
    assert [e for e in ev if e["t"] == "end"] == [{"t": "end", "ok": False, "stopped": True}]
    assert [e for e in events("Cancelling snakemake on user request.\n") if e["t"] == "end"] == [
        {"t": "end", "ok": False, "stopped": True}]


def test_a_prefixed_message_with_no_twin_is_read_itself():
    run_id = "INFO:snakemake.logging:SLURM run ID: 1b2c3d4e-5f60-4a71-8b92-c3d4e5f60718\n"
    want = {"t": "slurm", "run_id": "1b2c3d4e-5f60-4a71-8b92-c3d4e5f60718"}
    assert want in events(run_id + console(SLURM_MESSAGES[4:]))          # mid-log: the next copy releases it
    assert want in events(console(SLURM_MESSAGES[:3]) + run_id)          # the very last message
    stats = "INFO:snakemake.logging:Job stats:\njob      count\n-----  -------\nalign        2\ntotal        2\n\n"
    assert events(stats + console(SLURM_MESSAGES[4:5]))[0] == {"t": "stats", "counts": {"align": 2}}
    assert events("WARNING:snakemake.logging:Exiting because a job execution failed. Look below for error messages\n"
                  + console(["Complete log(s): x.log"]))[-1] == {"t": "end", "ok": False}


def test_nothing_to_be_done_ends_ok():
    text = "Nothing to be done (all requested files are present and up to date).\nComplete log(s): x.log\n"
    assert [e for e in events(text) if e["t"] == "end"] == [{"t": "end", "ok": True}]


def test_a_later_stats_table_replaces_the_counts():
    table = "Job stats:\njob  count\n---  -----\n{}\ntotal  {}\n\n"
    ev = [e for e in events(table.format("a  1", 1) + table.format("b  2", 2)) if e["t"] == "stats"]
    assert [e["counts"] for e in ev] == [{"a": 1}, {"b": 2}]


def test_timestamps():
    assert {"t": "time", "at": datetime(2026, 12, 4, 12, 1, 22)} in events("[Fri Dec  4 12:01:22 2026]\n")


def test_a_quiet_log_gives_up_its_newest_job():
    """Nothing is written after the newest job's block until a job finishes, so it has to be read before that."""
    r = LogReader()
    first = "rule align:\n    jobid: 4\n    wildcards: s=b\n"
    second = "rule align:\n    jobid: 2\n    wildcards: s=a\n"
    assert [e["job"] for e in r.feed((first + second).encode())] == ["4"]
    assert r.release() == [{"t": "start", "job": "2", "rule": "align", "wildcards": "s=a"}]
    assert r.release() == []                             # once only
    assert r.feed(b"    resources: mem_mb=10\nFinished jobid: 2 (Rule: align)\n") == [
        {"t": "done", "job": "2", "rule": "align"}]


def test_a_block_still_being_written_is_not_given_up():
    r = LogReader()
    r.feed(b"rule align:\n    output: a.txt\n")
    assert r.release() == []                             # no jobid yet
    r.feed(b"    jobid: 2\n    wildc")
    assert r.release() == []                             # in the middle of a line
    r.feed(b"ards: s=a\n")
    assert r.release() == [{"t": "start", "job": "2", "rule": "align", "wildcards": "s=a"}]


def test_an_open_block_is_flushed_at_the_end():
    text = "rule align:\n    jobid: 5\n"
    r = LogReader()
    assert r.feed(text.encode()) == []
    assert r.finish() == [{"t": "start", "job": "5", "rule": "align"}]


def test_windows_line_endings():
    assert {"t": "done", "job": "3", "rule": "x"} in events("Finished jobid: 3 (Rule: x)\r\n")


def test_a_submission_keeps_its_log_path():
    ev = LogReader().feed(b"Job 3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f has been submitted with SLURM jobid 4100002 "
                          b"(log: /work/pipe/.snakemake/slurm_logs/group_per_sample_index_bam_shrink_.../4100002.log).\n"
                          b"Job 0 has been submitted with SLURM jobid 4100003\n")
    assert ev[0]["log"] == "/work/pipe/.snakemake/slurm_logs/group_per_sample_index_bam_shrink_.../4100002.log"
    assert ev[1] == {"t": "submitted", "job": "0", "external": "4100003", "log": None}


# ---- the files a job writes: its log and benchmark --------------------------------------------------------------
FILES_RUN = """\
[Fri Dec  4 12:01:22 2026]
rule align:
    input: data/a.fastq
    output: results/a.bam
    log: logs/align/a.log, logs/align/a.err
    jobid: 5
    benchmark: benchmarks/align/a.tsv
    resources: tmpdir=/tmp

[Fri Dec  4 12:02:00 2026]
Error in rule align:
    message: SLURM-job '4100001' failed, SLURM status is: 'FAILED'
    jobid: 5
    log: logs/align/a.log, logs/align/a.err (check log file(s) for error details)
"""


def test_a_jobs_log_and_benchmark_come_as_their_own_event():
    ev = events(FILES_RUN)
    files = [e for e in ev if e["t"] == "files"]
    assert files == [{"t": "files", "job": "5", "log": "logs/align/a.log", "benchmark": "benchmarks/align/a.tsv"},
                     {"t": "files", "job": "5", "log": "logs/align/a.log", "benchmark": None}]
    assert {"t": "start", "job": "5", "rule": "align"} in ev                  # the other events are as they were


def test_a_block_without_files_gives_no_files_event():
    assert not [e for e in events(LOCAL_RUN) if e["t"] == "files"]


def test_an_older_snakemakes_job_table():       # as Snakemake 6.15 and 7.8 write it
    ev = events("""Job stats:
job       count    min threads    max threads
------  -------  -------------  -------------
all           1              1              1
strip         2              4              8
total         3              1              8

Select jobs to execute...
""")
    assert ev == [{"t": "stats", "counts": {"all": 1, "strip": 2}}]
