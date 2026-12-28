"""Replaying a log: the run as it stood at any time of its log, cheaply, and never asking a scheduler."""
import json
import random
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import pytest

from live_runlogs import LOCAL_RUN
from slitherflow.live.follow import LocalLog
from slitherflow.live.server import start_live_server
from slitherflow.live.replay import ReplayRun, Timeline, read_all
from slitherflow.live.runlog import LogReader
from slitherflow.live.runstate import RunState

RULES = {"download", "make_samples"}


def events_of(text):
    r = LogReader()
    return r.feed(text.encode()) + r.finish()


def fresh(events, rules, at):
    """The state at `at` by the plain route: a new RunState fed every event up to that log time."""
    s, first, top = RunState(rules), None, 0.0
    times = [e["at"] for e in events if e["t"] == "time"]
    first = min(times) if times else None
    for e in events:
        if e["t"] == "time":
            top = max(top, (e["at"] - first).total_seconds())
        if top > at:
            break
        s.apply([e], received=top)
    return s


def big_log(jobs, seed=1, slurm=False):
    """A made-up run of `jobs` jobs over three rules, with failures, retries and timestamps; with `slurm`, a quiet
    SLURM log (no rule blocks, a submission line for each job)."""
    rnd, t = random.Random(seed), datetime(2026, 12, 4, 9, 0, 0)
    rules = ["trim", "align", "count"]
    n = {r: jobs // 3 + (i < jobs % 3) for i, r in enumerate(rules)}
    out = ["SLURM run ID: 00000000-0000-4000-8000-000000000001\n" if slurm else "",
           "Job stats:\njob     count\n-----  -------\n", *(f"{r}  {n[r]}\n" for r in rules), f"total  {jobs}\n\n"]
    stamp = lambda: t.strftime("[%a %b %e %H:%M:%S %Y]\n")
    pending, done, k = [], 0, 0
    for r in rules:
        for _ in range(n[r]):
            k += 1
            t += timedelta(seconds=rnd.randint(0, 3))
            if slurm:
                out.append(f"Job {k} has been submitted with SLURM jobid {4100000 + k} "
                           f"(log: .snakemake/slurm_logs/rule_{r}/S{k % 7}_{k % 3}/{4100000 + k}.log).\n")
            else:
                out.append(f"{stamp()}rule {r}:\n    jobid: {k}\n    wildcards: sample=S{k % 7}, chrom={k % 3}\n\n")
            pending.append((k, r))
            if len(pending) > 20 or rnd.random() < 0.3:
                j, rr = pending.pop(rnd.randrange(len(pending)))
                t += timedelta(seconds=rnd.randint(1, 30))
                if rnd.random() < 0.02:
                    out.append(f"{stamp()}Error in rule {rr}:\n    jobid: {j}\n\nTrying to restart job {j}.\n")
                    pending.append((j, rr))
                    continue
                done += 1
                out.append(f"{stamp()}Finished jobid: {j} (Rule: {rr})\n{done} of {jobs} steps ({100 * done // jobs}%) done\n")
    for j, rr in pending:
        t += timedelta(seconds=5)
        done += 1
        out.append(f"{stamp()}Finished jobid: {j} (Rule: {rr})\n{done} of {jobs} steps (100%) done\n")
    out.append("Complete log(s): .snakemake/log/x.snakemake.log\n")
    return "".join(out)


class NoScheduler(LocalLog):
    """A log file whose `run` fails the test: nothing in a replay may ask the scheduler."""
    def run(self, cmd):
        pytest.fail(f"a replay ran {cmd!r}")


def replay(tmp_path, text, rules=RULES, **kw):
    p = tmp_path / "run.log"
    p.write_text(text)
    return ReplayRun(NoScheduler(p), rules, **kw)


# LOCAL_RUN: download starts at 14:49:59 (0 s) and finishes at 14:50:02 (3 s); a make_samples job runs from 3 s to
# 4 s and the other from 4 s to 5 s, when the run ends.
@pytest.mark.parametrize("at, done, running, ended, elapsed", [
    (-1, 0, 0, None, None),             # before the first timestamp: nothing yet, not even the Job stats
    (0, 0, 1, None, 0),
    (2.5, 0, 1, None, 2.5),             # between two timestamps: the time goes on, nothing new
    (3, 1, 1, None, 3),
    (4.5, 2, 1, None, 4.5),
    (5, 3, 0, "finished", 5),
    (500, 3, 0, "finished", 5),         # after the end: as it ended
])
def test_the_run_as_it_stood_at_a_log_time(tmp_path, at, done, running, ended, elapsed):
    snap = replay(tmp_path, LOCAL_RUN).snapshot(at=at)
    assert snap["done"] == done and snap["running"] == running and snap["ended"] == ended
    assert snap["elapsed"] == elapsed
    assert snap["total"] == (0 if at < 0 else 3)
    assert snap["replay"]["end"] == 5 and snap["replay"]["at"] == max(0, min(at, 5))


def test_the_log_time_is_shown_as_the_log_wrote_it(tmp_path):
    r = replay(tmp_path, LOCAL_RUN)
    assert r.snapshot(at=3)["replay"]["clock"] == "Tue 9 Sep 14:50:02"
    assert r.snapshot()["replay"]["at"] == 0                         # no time asked: the start


def test_an_unfinished_log_stops_at_its_last_time(tmp_path):
    text = LOCAL_RUN.split("[Tue Sep  9 14:50:04 2025]")[0]          # cut off while the second sample runs
    snap = replay(tmp_path, text).snapshot(at=1000)
    assert snap["ended"] is None and snap["elapsed"] == 4 and snap["rules"]["make_samples"]["running"] == 1


def test_an_open_rule_block_at_the_end_of_the_log_is_read(tmp_path):
    text = LOCAL_RUN.split("[Tue Sep  9 14:50:03 2025]\nFinished")[0].rstrip("\n")    # ends inside a block
    assert replay(tmp_path, text).snapshot(at=1000)["rules"]["make_samples"]["running"] == 1


def test_a_snapshot_from_checkpoints_is_the_same_as_a_fresh_fold(tmp_path):
    text = big_log(600)
    events = events_of(text)
    rules = {"trim", "align", "count"}
    tl = Timeline(events, rules, every=37)
    end = tl.end
    times = [0, end, end / 2, 1, end / 3, end / 3 + 1, end / 3 + 2, end * 0.9, 5, end * 0.9 + 0.5, 10 ** 6, -3]
    times += [random.Random(2).uniform(0, end) for _ in range(30)]
    for at in times:
        want = fresh(events, rules, at).snapshot(now=max(0, min(at, end)))
        assert tl.snapshot(at) == want, at


def test_a_quiet_slurm_log_shows_its_jobs_submitted_and_never_asks_squeue(tmp_path):
    r = replay(tmp_path, big_log(60, slurm=True), rules={"trim", "align", "count"})
    snap = r.snapshot(at=r.timeline.end / 2)
    assert snap["submitted"] > 0 and snap["from_scheduler"] is False and snap["queue_note"] is None
    assert snap["slurm_run_id"] and snap["running"] == 0           # no rule blocks: nothing named as started
    end = r.snapshot(at=10 ** 6)
    assert end["ended"] == "finished" and end["submitted"] == 0 and end["done"] == 60
    r.start_queue_thread()
    r.stop_queue_thread()


def test_state_over_http_never_runs_the_scheduler_and_rejects_bad_times(tmp_path):
    r = replay(tmp_path, "SLURM run ID: 00000000-0000-4000-8000-000000000001\n" + LOCAL_RUN)
    srv = start_live_server("<html></html>", r, port=0)
    import threading
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        snap = json.load(urllib.request.urlopen(url + "/state?at=3"))
        assert snap["done"] == 1 and snap["slurm_run_id"] and snap["connection"] is None
        for bad in ("nan", "inf", "-inf", "x"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url + "/state?at=" + bad)
            assert e.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as e:              # Details needs the live scheduler
            urllib.request.urlopen(url + "/details?rule=download")
        assert e.value.code == 404
        for live_only in ("/tuning", "/joblog?id=1", "/snapshot.html"):       # nor these: no scheduler, no run
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url + live_only)
            assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_scrubbing_a_long_log_does_not_read_it_all_again(tmp_path, monkeypatch):
    t0 = time.perf_counter()
    r = replay(tmp_path, big_log(10_000), rules={"trim", "align", "count"})
    built = time.perf_counter() - t0
    applied, apply = [], RunState.apply
    monkeypatch.setattr(RunState, "apply", lambda self, events, **k: applied.append(1) or apply(self, events, **k))
    end = r.timeline.end
    slow, most, rnd = 0.0, 0, random.Random(3)
    for at in [rnd.uniform(0, end) for _ in range(40)] + [end, 0, end * 0.999]:
        applied.clear()
        t = time.perf_counter()
        r.snapshot(at=at)
        slow, most = max(slow, time.perf_counter() - t), max(most, len(applied))
    print(f"\n10,000 jobs: built in {built:.2f} s, slowest snapshot {slow * 1000:.1f} ms, {most} events")
    assert most <= r.timeline.every < len(r.timeline.events) / 20      # from the nearest checkpoint, not the start
    assert slow < built / 5                                            # not a fixed time: some computers are slow


def test_read_all_over_ssh_waits_for_the_whole_file(tmp_path, monkeypatch):
    class Slow:                         # a source like RemoteLog: the bytes come a piece at a time
        host, path = "cluster", "~/run.log"

        def __init__(self):
            self.parts = [b"one\n", b"", b"two\n", b"three\n"]

        def run(self, cmd):
            assert cmd.startswith("wc -c <")
            return "   14\n"

        def read(self):
            return self.parts.pop(0) if self.parts else b""
    assert read_all(Slow()) == b"one\ntwo\nthree\n"


def test_a_replay_over_ssh_reads_the_whole_log_then_stops_following(tmp_path, monkeypatch):
    import os
    from slitherflow.live import follow
    if os.name == "nt":
        pytest.skip("the fake ssh is a bash script")
    monkeypatch.setattr(follow, "SSH", [os.path.join(os.path.dirname(__file__), "data", "fakessh")])
    monkeypatch.setenv("HOME", str(tmp_path))
    log = tmp_path / "run.log"
    log.write_text(LOCAL_RUN * 50)                  # long enough to come in several pieces
    source = follow.RemoteLog(f"ssh://cluster{log}")
    try:
        r = ReplayRun(source, RULES)
    finally:
        source.close()
    assert r.snapshot(at=10 ** 6)["done"] == 150
