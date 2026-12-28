"""Naming the rule of a job that has a `message:`. Snakemake then logs the message in place of the rule's block; the
log below is what Snakemake 7.32 wrote for rules like these, submitted with a profile's `cluster: sbatch ...`."""
from pathlib import Path

from slitherflow.live.messages import MessageRules
from slitherflow.live.runlog import LogReader
from slitherflow.live.runstate import RunState
from slitherflow.page import rule_sources

SNAKEFILE = '''
rule all:
    input: "report.txt"
rule trim:
    output: "trim_{s}.txt"
    message: "Trimming {wildcards.s} reads with cutadapt."
    shell: "touch {output}"
rule hairpin_stats:
    input: "trim_{s}.txt"
    output:
        flag = "hairpin/{s}.flagstat",
        idx = temp("hairpin/{s}.idx")
    message: "Collating {wildcards.s} stats"
    shell: "touch {output}"
rule mature_stats:
    input: "trim_{s}.txt"
    output: "mature/{s}.flagstat"
    message: "Collating {wildcards.s} stats"
    shell: "touch {output}"
rule report:
    output: "report.txt"
    message:
        """
        Writing the report,
        {threads} threads
        """
    shell: "touch {output}"
use rule trim as trim_again with:
    output: "again_{s}.txt"
'''
LOG = """Job stats:
job              count
-------------  -------
all                  1
hairpin_stats        1
mature_stats         1
report               1
trim                 1
total                5

Select jobs to execute...

[Mon Dec 28 11:26:54 2026]
Job 2: Trimming a reads with cutadapt.
Reason: Missing output files: trim_a.txt

Submitted job 2 with external jobid 'Submitted batch job 4100001'.
[Mon Dec 28 11:27:04 2026]
Finished job 2.
1 of 5 steps (20%) done

[Mon Dec 28 11:27:04 2026]
Job 3: Collating a stats
Reason: Missing output files: hairpin/a.idx, hairpin/a.flagstat; Input files updated by another job: trim_a.txt

Submitted job 3 with external jobid 'Submitted batch job 4100002'.

[Mon Dec 28 11:27:04 2026]
Job 4: Collating a stats
Reason: Missing output files: mature/a.flagstat; Input files updated by another job: trim_a.txt

Submitted job 4 with external jobid 'Submitted batch job 4100003'.
"""


def names(tmp_path):
    (tmp_path / "Snakefile").write_text(SNAKEFILE)
    return MessageRules(rule_sources(tmp_path))


def state(reader, *chunks):
    s = RunState({"trim", "hairpin_stats", "mature_stats", "report"})
    for c in chunks:
        s.apply(reader.feed(c.encode()), received=0)
    s.apply(reader.release(), received=0)
    return s


def test_jobs_with_a_message_are_counted_on_their_station(tmp_path):
    snap = state(LogReader(names(tmp_path)), LOG).snapshot(now=0)
    assert (snap["rules"]["trim"]["done"], snap["rules"]["trim"]["running"]) == (1, 0)
    assert snap["rules"]["hairpin_stats"]["running"] == snap["rules"]["mature_stats"]["running"] == 1
    assert snap["unnamed"] == 0


def test_the_log_may_come_in_any_pieces(tmp_path):
    n = names(tmp_path)
    whole = LogReader(n).feed(LOG.encode())
    r = LogReader(n)
    assert [e for i in range(len(LOG)) for e in r.feed(LOG[i:i + 1].encode())] == whole


def test_without_the_pipelines_code_the_jobs_are_counted_as_unnamed():
    snap = state(LogReader(), LOG).snapshot(now=0)
    assert snap["unnamed"] == 3
    assert snap["done"] == 1


def test_the_same_message_twice_needs_the_missing_files(tmp_path):
    n = names(tmp_path)
    assert n.rule_for("Collating a stats", ["mature/a.flagstat"]) == "mature_stats"
    assert n.rule_for("Collating a stats") is None                      # either: say nothing, not a guess
    assert n.rule_for("Collating a stats", known=["mature_stats"]) == "mature_stats"
    assert n.rule_for("Writing the report, 4 threads") == "report"    # run for another reason than a missing file


def test_a_message_over_several_lines(tmp_path):
    r = LogReader(names(tmp_path))
    ev = r.feed(b"Job 1: \n        Writing the report,\n        4 threads\n        \nReason: Forced execution\n\n")
    assert ev == [{"t": "start", "job": "1", "rule": "report"}]


def test_a_message_with_no_reason_ends_when_the_log_goes_quiet(tmp_path):
    r = LogReader(names(tmp_path))
    assert r.feed(b"Job 2: Writing the report, 4 threads\n") == []
    assert r.release() == [{"t": "start", "job": "2", "rule": "report"}]


def test_a_rule_made_from_another_shares_its_message(tmp_path):
    assert names(tmp_path).rule_for("Trimming a reads with cutadapt.", ["again_a.txt"]) == "trim_again"


def test_an_error_names_a_job_the_message_did_not():
    s = state(LogReader(), LOG, "[Mon Dec 28 11:28:04 2026]\nError in rule mature_stats:\n    jobid: 4\n\n")
    assert s.snapshot(now=0)["rules"]["mature_stats"]["failed"] == 1
    assert s.snapshot(now=0)["unnamed"] == 2


# ==== Group jobs: several jobs in one submission, listed indented under the group's name ============================

GROUPED = '''
rule manifest:
    output: "manifest.txt"
    message: "Writing manifest"
rule strip:
    output: "strip_{s}.txt"
    message: "Removing barcode: {wildcards.s}"
rule umis:
    output: "umi_{s}.txt"
rule report:
    output: "report.txt"
    message: "Reporting"
'''


def grouped(tmp_path, log, until=None):
    """The state after a real run's log (Snakemake 7.8: a group fails, then works; 7.32: a group fails for good)."""
    (tmp_path / "Snakefile").write_text(GROUPED)
    text = (Path(__file__).parent / "data" / log).read_text()
    reader = LogReader(MessageRules(rule_sources(tmp_path)))
    s = RunState({"manifest", "strip", "umis", "report"})
    s.apply(reader.feed(text[:text.index(until) if until else None].encode()), received=0)
    return s


def counts(s, key):
    return {r: c[key] for r, c in s.snapshot(now=0)["rules"].items() if c[key]}


def test_a_groups_jobs_are_running_once_it_is_submitted(tmp_path):
    s = grouped(tmp_path, "groups_snakemake_78.log", until="Submitted job 6")
    assert counts(s, "running") == {"strip": 1, "umis": 1, "manifest": 1}
    assert counts(s, "total") == {"strip": 2, "umis": 2, "manifest": 1, "report": 1}
    assert s.snapshot(now=0)["unnamed"] == 0


def test_a_failed_group_fails_its_jobs_until_it_is_run_again(tmp_path):
    s = grouped(tmp_path, "groups_snakemake_78.log", until="Trying to restart")
    assert counts(s, "failed") == {"strip": 1, "umis": 1}
    assert counts(s, "running") == {"strip": 1, "umis": 1, "manifest": 1}
    s = grouped(tmp_path, "groups_snakemake_78.log")
    assert counts(s, "failed") == {} and counts(s, "retried") == {"strip": 1, "umis": 1}
    assert counts(s, "done") == {"strip": 2, "umis": 2, "manifest": 1, "report": 1}
    assert s.snapshot(now=0)["ended"] == "finished"


def test_a_group_that_fails_for_good(tmp_path):
    s = grouped(tmp_path, "groups_snakemake_732.log")
    assert counts(s, "failed") == {"strip": 1, "umis": 1}
    assert counts(s, "done") == {"strip": 1, "umis": 1, "manifest": 1}
    assert s.snapshot(now=0)["ended"] == "failed"


def test_a_groups_jobs_have_no_times_of_their_own(tmp_path):
    s = grouped(tmp_path, "groups_snakemake_78.log")
    d = s.details("strip", None, now=0)
    assert [(j["state"], j["elapsed"]) for j in d["jobs"]] == [("done", None)] * 2
    assert d["typical"] is None


def test_with_slurms_queue_to_ask_a_groups_jobs_are_not_counted_twice(tmp_path):
    s = grouped(tmp_path, "groups_snakemake_78.log", until="Submitted job 6")
    s.set_queue({"strip": {"queued": 0, "running": 1}}, None, {"queued": 0, "running": 1}, {})
    assert counts(s, "running") == {"strip": 1, "manifest": 1}
