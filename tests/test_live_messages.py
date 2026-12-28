"""Naming the rule of a job that has a `message:`. Snakemake then logs the message in place of the rule's block; the
log below is what Snakemake 7.32 wrote for rules like these, submitted with a profile's `cluster: sbatch ...`."""
from pathlib import Path

import pytest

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
#
# Real logs from Snakemake 7.0 to 9.27, which lay this out in several ways: one pipeline (the Snakefile beside them), two
# samples whose jobs are a group each. In the "retried" ones sample b's group fails once; in "failed", for good. Two
# rules share a message.

LOGS = Path(__file__).parent / "data" / "snakemake_logs"
RULES = {"manifest": 1, "strip": 2, "umis": 2, "align": 2, "report": 1}
PER_SAMPLE = {"strip": 1, "umis": 1, "align": 1}


def follow(log, until=None):
    """The run's state after each line of a log, up to the first line that starts with `until`."""
    reader, s = LogReader(MessageRules(rule_sources(LOGS))), RunState(set(RULES))
    for line in (LOGS / f"{log}.log").read_text().splitlines(True):
        if until and line.startswith(until):
            break
        s.apply(reader.feed(line.encode()), received=0)
        yield s
    s.apply(reader.release(), received=0)
    yield s


def after(log, until=None):
    *_, s = follow(log, until)
    return s


def counts(s, key):
    return {r: c[key] for r, c in s.snapshot(now=0)["rules"].items() if c[key]}


@pytest.mark.parametrize("log", sorted(p.stem for p in LOGS.glob("*-retried.log")))
def test_groups_and_messages_on_each_snakemake(log):
    ran, failed = set(), set()
    for s in follow(log):
        ran |= set(counts(s, "running"))
        failed |= set(counts(s, "failed"))
        assert s.snapshot(now=0)["unnamed"] == 0
        if s.totals:
            assert counts(s, "total") == RULES                      # nothing is ever counted twice
    assert ran == set(RULES) and failed == set(PER_SAMPLE)
    assert counts(s, "done") == RULES and counts(s, "failed") == {}
    assert counts(s, "retried") == PER_SAMPLE
    assert s.snapshot(now=0)["ended"] == "finished"


@pytest.mark.parametrize("log", sorted(p.stem for p in LOGS.glob("*-failed.log")))
def test_a_group_that_fails_for_good(log):
    s = after(log)
    assert counts(s, "failed") == PER_SAMPLE
    assert counts(s, "done") == {**PER_SAMPLE, "manifest": 1}
    assert s.snapshot(now=0)["ended"] == "failed"


def test_a_groups_jobs_have_no_times_of_their_own():
    d = after("7.8-retried").details("strip", None, now=0)
    assert [(j["state"], j["elapsed"]) for j in d["jobs"]] == [("done", None)] * 2
    assert d["typical"] is None


def test_with_slurms_queue_to_ask_a_groups_jobs_are_not_counted_twice():
    s = after("9.27-retried", until="Submitted group job")
    assert counts(s, "running") == {**PER_SAMPLE, "manifest": 1}
    s.set_queue({"strip": {"queued": 0, "running": 1}}, None, {"queued": 0, "running": 1}, {})
    assert counts(s, "running") == {"strip": 1, "manifest": 1}


# ==== The wildcards, for the filter ==================================================================================

def found(output, missing, message="Working", text="Working", constraints=None):
    code = f'rule a:\n    output: {output}\n    message: "{message}"\n'
    code += f"    wildcard_constraints: {constraints}\n" if constraints else ""
    return MessageRules({"a": {"code": code}}).wildcards("a", text, missing)


@pytest.mark.parametrize("output, missing, wildcards", [
    ('"b/{s}.bam", idx=temp("b/{s}.bai")', ["b/x.bai"], "s=x"),
    ('"b/{s}_{unit}.bam"', ["b/KO_1_2.bam"], "s=KO_1, unit=2"),         # as Snakemake splits it
    ('"b/{s,[^_]+}_{unit}.bam"', ["b/KO_1_2.bam"], "s=KO, unit=1_2"),
    ('OUT + "/align/{s}.bam"', ["results/align/x.bam"], "s=x"),
])
def test_wildcards_from_the_missing_files(output, missing, wildcards):
    assert found(output, missing) == {"wildcards": wildcards}


def test_a_rules_wildcard_constraints_count():
    assert found('"{s}_{u}.bam"', ["KO_1_2.bam"], constraints='s="[^_]+"') == {"wildcards": "s=KO, u=1_2"}


@pytest.mark.parametrize("output, missing", [
    ('expand("m/{s}.txt", s=SAMPLES)', ["m/a.txt"]),                    # {s} is no wildcard here
    ('f"{OUT}/{{s}}.bam"', ["results/align/x.bam"]),                    # x, or align/x?
    ('"report.txt"', ["report.txt"]),
])
def test_wildcards_are_not_guessed(output, missing):
    assert found(output, missing) == {}


def test_wildcards_from_the_message_when_the_files_do_not_say():
    assert found('"{s}.txt"', [""], "On {wildcards.s} with {threads}", "On x with 4") == {
        "wildcards": "s=x", "partial": True}
    assert found('"{s}.txt"', [""], "{wildcards.s} {wildcards.g}", "a b c") == {}


@pytest.mark.parametrize("log", sorted(p.stem for p in LOGS.glob("*-retried.log")))
def test_the_filter_finds_a_samples_jobs_by_their_messages(log):
    s = after(log)
    assert dict(s.wildcard_values()) == {"a": 3, "b": 3}
    f = s.snapshot(now=0, w="b")
    assert {r for r, c in f["rules"].items() if c["done"]} == set(PER_SAMPLE)
    assert (f["filter"]["done"], f["filter"]["jobs"]) == (3, 3)


def test_wildcards_from_a_message_do_not_hide_the_log_folders():
    s = RunState({"a"})
    s.apply([{"t": "start", "job": "1", "rule": "a", "wildcards": "s=x", "partial": True},
             {"t": "submitted", "job": "1", "external": "9", "log": "logs/rule_a/x_chr1/9.log"}], received=0)
    assert s.jobs_with("x") == s.jobs_with("chr1") == {"1"}
