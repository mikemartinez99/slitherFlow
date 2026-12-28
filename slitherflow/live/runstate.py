"""Fold a run's log events, and a scheduler's counts if there is one, into a snapshot the live map draws from.

    s = RunState(map_rules)
    s.apply(events, received=time.time())       # events from runlog.LogReader
    s.set_queue({rule: {"queued": n, "running": n}}, None, {"queued": n, "running": n}, jobs, asked)
                                                # or (None, note) when there is no scheduler; jobs and asked:
                                                # see set_queue
    s.group_rules()                             # {group: {rules}} learned so far, for the scheduler
    s.snapshot(now=time.time())                 # -> dict, see snapshot()
"""
import math
import re
from datetime import timedelta
from pathlib import PurePosixPath

from .schedulers import read_job_name


def read_wildcards(field):
    """The values of a rule block's `wildcards: sample=A, chrom=1` field: {"A", "1"}. A comma only ends a value
    where a name= follows, so a value with a comma (or an =) in it stays whole."""
    return {part.partition("=")[2] for part in re.split(r", (?=\w+=)", field) if "=" in part} - {""}


def _risk(j, mem_key="mem_req"):
    """How near a job is to a limit: the larger of elapsed/time limit and peak/requested memory."""
    t = j["elapsed"] / j["limit"] if j.get("limit") and j.get("elapsed") is not None else 0
    m = j["max_rss"] / j[mem_key] if j.get(mem_key) and j.get("max_rss") is not None else 0
    return max(t, m)


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def suggest_mem_mb(peak):
    """A memory request (MB) for a rule: 3 x its peak, rounded up to 256 MB to 1 GB, 1 GB to 16 GB, else 4 GB."""
    if peak is None:
        return None
    mb = 3 * peak / (1 << 20)
    step = 256 if mb <= 1024 else 1024 if mb <= 16384 else 4096
    return max(256, -(-int(math.ceil(mb)) // step) * step)


def suggest_runtime_min(longest):
    """A time limit (minutes) for a rule: 2 x its longest job, rounded up to 5 minutes to an hour, 30 minutes to
    6 hours, else an hour."""
    if longest is None:
        return None
    m = 2 * longest / 60
    step = 5 if m <= 60 else 30 if m <= 360 else 60
    return max(5, -(-int(math.ceil(m)) // step) * step)


def tune(rule, done, jobs, wait=None):
    """A row of the tuning report from a sample of a rule's finished jobs ({elapsed, max_rss, cpu_time, cpus,
    mem_req, limit}): what they asked for, used and took, and what to ask for. `flag`: "over" when the memory asked
    for is more than 5x the peak, "tight" when under 1.5x."""
    asks = [(j.get("cpus"), j.get("mem_req"), j.get("limit")) for j in jobs]
    asks = [a for a in asks if any(a)]
    cpus, mem, limit = max(set(asks), key=asks.count) if asks else (None, None, None)
    times = sorted(j["elapsed"] for j in jobs if j.get("elapsed") is not None)
    peaks = [j["max_rss"] for j in jobs if j.get("max_rss") is not None]
    used = [j for j in jobs if j.get("cpu_time") is not None and j.get("elapsed") and j.get("cpus")]
    peak = max(peaks) if peaks else None
    flag = None
    if peak and mem:
        flag = "over" if mem > 5 * peak else "tight" if mem < 1.5 * peak else None
    return {"rule": rule, "done": done, "sampled": len(jobs), "asked": {"cpus": cpus, "mem": mem, "limit": limit},
            "peak": peak, "longest": times[-1] if times else None, "typical": _median(times),
            "cpu_eff": round(sum(j["cpu_time"] for j in used) / sum(j["elapsed"] * j["cpus"] for j in used), 3)
            if used else None, "wait": wait,
            "mem_mb": suggest_mem_mb(peak), "runtime": suggest_runtime_min(times[-1] if times else None),
            "flag": flag}


class RunState:
    def __init__(self, map_rules):
        self.map_rules = set(map_rules)
        self.totals = {}                # rule -> jobs, from the latest Job stats table
        self.steps_total = 0            # the run's jobs by the latest `N of M steps` line: more after a checkpoint
        self.done = {}                  # rule -> Finished lines seen
        self.done_total = 0             # including those whose rule is unknown
        self.job_rule = {}              # job -> rule, from start and error events
        self.running = set()            # jobs started and not yet done or failed
        self.grouped = set()            # those the log listed in a group job: they share one scheduler job, so the
                                        # log can't say which of them is running, nor for how long
        self.failed = {}                # failure key (job id, or a unique number for a group) -> rule or None
        self.retried = {}               # rule or None -> retries
        self.retried_total = 0
        self.groups = 0
        self.first = self.last = self.last_received = None
        self.ended = None
        self.slurm_run_id = None
        self.queue = None
        self.queue_note = None
        self.queue_totals = None        # {"queued", "running"}: the scheduler's jobs, each once
        self.submitted = {}             # submitted and not known to be over: job id (a group's is a UUID) -> None
        self.unclaimed = False          # a job finished, since the last step line, that no submission is known for
        # Job groups, learned from the run: a group job's SLURM comment or log folder names its group and rules
        # (a long list cut short), and the Finished lines before a step line are one submission's jobs
        self.group_of = {}              # scheduler job id -> group
        self.group_listed = {}          # group -> {rules} named for it
        self.group_partial = set()      # groups whose list of rules has been seen cut short
        self.batches = set()            # frozensets of the rules of submissions that ran several jobs
        self.batch = set()              # the rules finished since the last step line, and how many lines
        self.batch_lines = 0
        self.external = {}              # Snakemake's job id (a group's UUID) -> scheduler job id
        self.in_queue = {}              # scheduler job id -> "queued" | "running", from the latest poll
        self.over = set()               # scheduler job ids of group jobs no longer in the queue
        self.group_failed = set()       # scheduler job ids of group jobs that failed
        # For a station's Details: each job's attempts and log times, what squeue last said of each scheduler job
        self.jobs = {}                  # Snakemake job id -> {rule, attempts: [scheduler ids], submitted, started,
                                        #                      finished} (log times)
        self.slurm_jobs = {}            # scheduler job id -> the latest squeue entry for it (kept once it has gone)
        self.at_once = {}               # rule -> most of its jobs seen running at once
        self.finish_times = []          # log time of each Finished line, for the whole run's estimate
        # To follow one wildcard value (a sample) through the map: the jobs with each value, and retries by job
        self.by_value = {}              # value -> {Snakemake job ids}
        self.retries_of = {}            # Snakemake job id -> retries
        self.named = set()              # jobs with a rule block's wildcards: their log folder's pieces don't count
        self.from_folder = {}           # job -> the values taken from its log folder
        self._values = (None, None)     # (`indexed` when made, the list of values)
        self.indexed = 0                # changes to by_value: the list of values is made again after one
        self.ext_log = {}               # scheduler job id -> the log its submission line named
        self.ext_job = {}               # scheduler job id -> Snakemake's job id
        # Where the time goes (wall-clock seconds, as squeue is asked): waits are measured only for jobs submitted
        # while slitherflow watches, from when their submission line arrived to when squeue first saw them start
        self.watching = None            # when the log was first read: the submissions in that read are history
        self.sub_at, self.start_at, self.done_at = {}, {}, {}    # scheduler job id -> wall time
        self.waits = {}                 # scheduler job id -> seconds queued
        self.late = 60                  # a job that started this long before its submission was read is history
        self.queued_why = []            # [[reason, jobs]] of the jobs queued now, most first
        self.time_by_rule = {}          # rule -> {wait, run, n}: typical wait and run, from the latest poll

    def apply(self, events, received):
        if events and self.watching is None:       # (a LiveRun following a log over ssh decides this itself)
            self.watching = received
        for e in events:
            getattr(self, "_" + e["t"], lambda e, received: None)(e, received)

    def set_queue(self, counts, note, totals=None, jobs=None, asked=(), now=None):
        """The scheduler's counts (see schedulers.py); `jobs`, {job id: {state, group, rules, partial}}, is every
        job in its queue, and `asked` the scheduler job ids known before it was asked: one of those (or a job seen
        in the queue before) that isn't in the queue any more is over. `now`: when it was asked (wall clock), to
        time the jobs' waits."""
        self.queue, self.queue_note, self.queue_totals = counts, note, totals
        self.queued_why = []
        if jobs is None:
            return
        why = {}
        for j in jobs.values():
            if j["state"] == "queued":
                why[j.get("reason") or "no reason given"] = why.get(j.get("reason") or "no reason given", 0) + 1
        self.queued_why = sorted(([r, n] for r, n in why.items()), key=lambda x: -x[1])
        for job, j in jobs.items():
            if j["group"]:
                self._learn(job, j["group"], j["rules"], j["partial"])
        for job, j in jobs.items():
            self.slurm_jobs[job] = dict(j)
        for rule, c in (counts or {}).items():
            self.at_once[rule] = max(self.at_once.get(rule, 0), c.get("running", 0))
        gone = (set(self.in_queue) | set(asked)) - set(jobs)
        self.over |= {job for job in gone if job in self.group_of}
        self.in_queue = {job: j["state"] for job, j in jobs.items()}
        if now is not None:
            self._time_jobs(jobs, now)

    def _time_jobs(self, jobs, now):
        """A job squeue sees running for the first time started `elapsed` ago: its wait is from its submission line
        to then. Not for one whose submission was in the first read of the log, or that started long before its
        line was read (a log still being caught up on)."""
        for job, j in jobs.items():
            if j["state"] != "running" or job in self.start_at:
                continue
            self.start_at[job] = start = now - (j.get("elapsed") or 0)
            sub = self.sub_at.get(job)
            if sub is not None and sub > self.watching and start > sub - self.late:
                self.waits[job] = max(0, start - sub)
        by_rule = {}
        groups = self.group_rules()
        for job, wait in self.waits.items():
            run = self._ran(job, now)
            rules = groups.get(self.group_of[job], ()) if job in self.group_of else \
                [self.jobs.get(self.ext_job.get(job), {}).get("rule")]
            for rule in rules:
                if rule is not None:
                    w, r = by_rule.setdefault(rule, ([], []))
                    w.append(wait)
                    if run is not None:
                        r.append(run)
        self.time_by_rule = {rule: {"wait": _median(w), "run": _median(r), "n": len(w)}
                             for rule, (w, r) in by_rule.items()}

    def _ran(self, job, now):
        """How long a scheduler job ran (or has run so far): from its start to its Finished line, else squeue's
        last word on it."""
        if job in self.done_at and job in self.start_at:
            return max(0, self.done_at[job] - self.start_at[job])
        seen = self.slurm_jobs.get(job) or {}
        return seen.get("elapsed") if seen.get("state") == "running" else None

    def known_jobs(self):
        """The scheduler job ids known so far: pass them to set_queue as `asked` for the poll about to be made."""
        return set(self.external.values()) | set(self.group_of)

    def _learn(self, job, group, rules, partial):
        self.group_of[job] = group
        self.group_listed.setdefault(group, set()).update(rules)
        if partial:
            self.group_partial.add(group)

    def group_rules(self):
        """{group: {rules}}: those named for it, and those that ran in one submission with them."""
        out = {g: set(rules) for g, rules in self.group_listed.items()}
        for batch in self.batches:
            hits = [g for g, rules in self.group_listed.items() if rules & batch]
            if len(hits) == 1:
                out[hits[0]] |= batch
        return out

    def _stats(self, e, received):
        self.totals = dict(e["counts"])

    def _time(self, e, received):
        at = e["at"]
        if self.first is None or at < self.first:
            self.first = at
        if self.last is None or at >= self.last:
            self.last, self.last_received = at, received

    def _record(self, job):
        return self.jobs.setdefault(job, {"rule": None, "attempts": [], "submitted": None, "started": None,
                                          "finished": None, "done": False})

    def _start(self, e, received):
        if e.get("group"):
            self.grouped.add(e["job"])
            if e["job"] in self.failed:             # the whole group is run again: the log names only the group
                self._retry(e, received)
        rule = e["rule"] or self.job_rule.get(e["job"])      # None: a job with a message that fits no one rule
        self.job_rule[e["job"]] = rule
        self.running.add(e["job"])
        r = self._record(e["job"])
        r.update(rule=rule, started=None if e.get("group") else self.last, finished=None, done=False)
        named = read_wildcards(e.get("wildcards") or "")
        if e.get("partial"):                        # some of them, from a message: the folder's pieces may add more
            self._index(e["job"], named)
        elif named:                                 # names, and whole values: better than a folder's pieces
            self.named.add(e["job"])
            self._index(e["job"], self.from_folder.pop(e["job"], ()), drop=True)
            self._index(e["job"], named)
        local = sum(1 for j in self._local_running() if self.job_rule.get(j) == rule)
        self.at_once[rule] = max(self.at_once.get(rule, 0), local)
        self.failed.pop(e["job"], None)         # started again: not failed any more

    def _submitted(self, e, received):
        self.submitted[e["job"]] = None
        self.external[e["job"]] = e["external"]
        r = self._record(e["job"])
        if e["external"] not in r["attempts"]:
            r["attempts"].append(e["external"])
        r["submitted"] = self.last
        self.ext_log[e["external"]] = e.get("log")
        self.sub_at[e["external"]], self.ext_job[e["external"]] = received, e["job"]
        for part in PurePosixPath(e.get("log") or "").parts:     # .../rule_<rule>/[<wildcards>/]<id>.log
            if part.startswith("rule_") and r["rule"] is None:
                r["rule"] = part[len("rule_"):]
        parts = PurePosixPath(e.get("log") or "").parts       # .../rule_<rule>/<values joined by _>/<id>.log
        if len(parts) >= 3 and parts[-3].startswith("rule_") and e["job"] not in self.named:
            values = {parts[-2], *parts[-2].split("_")} - {""}     # no names here: the whole folder and each piece
            self.from_folder.setdefault(e["job"], set()).update(values)
            self._index(e["job"], values)
        folder = PurePosixPath(e.get("log") or "").parent.name
        if folder.startswith("group_"):
            group, rules, partial = read_job_name(folder, set(self.totals))
            if group:
                self._learn(e["external"], group, rules, partial)

    def _files(self, e, received):
        r = self._record(e["job"])
        for key in ("log", "benchmark"):
            if e.get(key):
                r[key] = e[key]

    def log_for(self, job):
        """(known, path or None): the log the run's log named for a scheduler job, or for a Snakemake job its latest
        attempt's, or if it ran here its rule's `log:`. Ids are only looked up, never used in a command."""
        if job in self.ext_log:
            return True, self.ext_log[job]
        r = self.jobs.get(job)
        if r is None:
            return False, None
        return True, self.ext_log.get(r["attempts"][-1]) if r["attempts"] else r.get("log")

    def tuning_ids(self, per_rule, cap):
        """{rule: [scheduler ids]}: the last attempt of each rule's latest finished jobs, at most `per_rule` a rule
        and about `cap` in all. Group jobs are left out: their figures are the whole group's."""
        done = {}
        for job, r in self.jobs.items():
            if r["done"] and r["attempts"] and r["rule"] and r["attempts"][-1] not in self.group_of:
                done.setdefault(r["rule"], []).append((r["finished"] or self.first or 0, r["attempts"][-1]))
        n = min(per_rule, max(1, cap // max(len(done), 1)))
        key = lambda x: (x[0], int(x[1]) if x[1].isdigit() else 0)
        if len(done) > cap:                          # more rules than the cap: those that finished a job last
            done = dict(sorted(done.items(), key=lambda kv: max(kv[1], key=key), reverse=True)[:cap])
        return {rule: [ext for _, ext in sorted(xs, key=key, reverse=True)[:n]] for rule, xs in done.items()}

    def tuning_local(self, per_rule):
        """{rule: [(job, seconds by the log, benchmark file or None)]}: each rule's latest jobs finished here."""
        done = {}
        for job, r in self.jobs.items():
            if r["done"] and not r["attempts"] and r["rule"] and r["started"] and r["finished"]:
                done.setdefault(r["rule"], []).append(
                    (r["finished"], job, (r["finished"] - r["started"]).total_seconds(), r.get("benchmark")))
        return {rule: [x[1:] for x in sorted(xs, key=lambda x: x[0], reverse=True)[:per_rule]]
                for rule, xs in done.items()}

    def bench_for(self, rule, n):
        """([(job, benchmark file)] of `rule`'s jobs finished here, the latest first, at most `n`; how many there are)."""
        mine = [(j, r) for j, r in self.jobs.items() if r["rule"] == rule and r["done"] and r.get("benchmark")
                and not r["attempts"]]
        mine = [(j, r["benchmark"]) for j, r in reversed(mine)]
        mine.sort(key=lambda x: self.jobs[x[0]]["finished"] or self.first or 0, reverse=True)
        return mine[:n], len(mine)

    def _over(self, job):
        """A job is over: its own submission, else (it ran inside a group, whose members the log doesn't name)
        a group's, unless it ran here."""
        if job in self.submitted:
            del self.submitted[job]
            return False
        return job not in self.running or job in self.grouped

    def _drop_a_group(self, rules=()):
        """A submission not of a single job has ended: the oldest of a group that ran any of `rules`, else the
        oldest. Its scheduler job, if a group job, is over (without a scheduler, the only way to know)."""
        groups = self.group_rules() if rules else {}
        mine = lambda job: bool(groups.get(self.group_of.get(self.external.get(job)), set()) & set(rules))
        jobs = [job for job in self.submitted if not job.isdigit()]
        job = next((j for j in jobs if mine(j)), jobs[0] if jobs else None)
        if job is None:
            return
        del self.submitted[job]
        if self.external.get(job) in self.group_of:
            self.over.add(self.external[job])

    def _step(self, e, received):
        """`N of M steps done` comes once per finished submission, after all of a group's Finished lines."""
        self.steps_total = e.get("total") or self.steps_total
        if self.unclaimed:
            self._drop_a_group(self.batch)
        self.unclaimed = False
        if self.batch_lines > 1 and len(self.batch) > 1:
            self.batches.add(frozenset(self.batch))
        self.batch, self.batch_lines = set(), 0

    def _done(self, e, received):
        self.unclaimed |= self._over(e["job"])
        rule = e["rule"] or self.job_rule.get(e["job"])
        self.running.discard(e["job"])
        self.failed.pop(e["job"], None)
        self.done_total += 1
        self.finish_times.append(self.last)
        r = self._record(e["job"])
        r["finished"], r["done"] = self.last, True
        if e["job"] in self.external:
            self.done_at[self.external[e["job"]]] = received
        r["rule"] = r["rule"] or rule
        if rule is not None:
            self.done[rule] = self.done.get(rule, 0) + 1
            self.batch.add(rule)
        self.batch_lines += 1

    def _error(self, e, received):
        job = e["job"]
        if e.get("jobs"):                       # a group whose jobs were listed when it started
            if e["group"] in self.external:
                self.submitted.pop(e["group"], None)
                self.group_failed.add(self.external[e["group"]])
            else:
                self._drop_a_group(e["jobs"].values())
            for job, rule in e["jobs"].items():
                self.job_rule[job] = self.failed[job] = self.job_rule.get(job) or rule
                self._record(job)["rule"] = self.job_rule[job]
                self.running.discard(job)
            return
        if e["rule"] is not None and job is not None:
            self.job_rule[job] = self.job_rule.get(job) or e["rule"]
            if job in self.jobs:
                self.jobs[job]["rule"] = self.job_rule[job]
        if job is None:
            self.submitted.pop(e["group"], None)
            if e["group"] in self.external:
                self.group_failed.add(self.external[e["group"]])
            self.groups += 1
            job = "group:%d" % self.groups
        elif self._over(job):                   # a failed job has no step line
            self._drop_a_group()
        self.running.discard(job)
        self.failed[job] = e["rule"] or self.job_rule.get(job)

    def _retry(self, e, received):
        job = e["job"]
        self.retries_of[job] = self.retries_of.get(job, 0) + (job in self.failed)
        if job in self.failed:
            rule = self.failed.pop(job)
            self.retried[rule] = self.retried.get(rule, 0) + 1
            self.retried_total += 1

    def _slurm(self, e, received):
        self.slurm_run_id = e["run_id"]

    def _end(self, e, received):
        self.ended = "stopped" if e.get("stopped") else "finished" if e["ok"] else "failed"

    def _index(self, job, values, drop=False):
        for v in values:
            jobs = self.by_value.setdefault(v, set())
            if drop:
                jobs.discard(job)
                if not jobs:
                    del self.by_value[v]
                self.indexed += 1
            elif job not in jobs:
                jobs.add(job)
                self.indexed += 1

    def jobs_with(self, value):
        """The Snakemake job ids whose wildcards include `value`: a named wildcard's whole value, or from a
        submission's log folder the whole folder name or one of its `_`-separated pieces."""
        return self.by_value.get(value, set())

    def wildcard_values(self, n=200):
        """[[value, jobs]] for the `n` values with the most jobs, most first; kept until a job adds a value."""
        if self._values[0] != self.indexed:
            top = sorted(self.by_value.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:n]
            self._values = (self.indexed, [[v, len(jobs)] for v, jobs in top])
        return self._values[1]

    def _filtered(self, value):
        """Per-rule counts for the jobs with `value` only, as snapshot's "rules", and the sum of them: the jobs seen
        so far, since the Job stats table has no counts by wildcard. Running and queued are squeue's for a job it
        lists (by its latest attempt), else running is a job the log started."""
        rules, sums = {}, {"value": value, "jobs": 0, "done": 0, "running": 0, "queued": 0, "failed": 0}
        for job in self.jobs_with(value):
            r = self.jobs.get(job, {})
            rule = r.get("rule") or self.job_rule.get(job)
            st = ("failed" if job in self.failed else "done" if r.get("done") else
                  self.in_queue.get(self.external.get(job)) if self.queue is not None and job in self.external else
                  "running" if job in self.running else None)
            c = rules.setdefault(rule, {"total": 0, "done": 0, "running": 0, "queued": 0, "failed": 0, "retried": 0})
            c["total"] += 1
            c["retried"] += self.retries_of.get(job, 0)
            sums["jobs"] += 1
            if st:
                c[st] += 1
                sums[st] += 1
        out = {}
        for rule in self.map_rules:
            out[rule] = rules.get(rule, {"total": 0, "done": 0, "running": 0, "queued": 0, "failed": 0, "retried": 0})
            out[rule]["more"] = self.ended is None and out[rule]["total"] > 0
        return out, sums

    def _total(self):
        """The run's jobs: the Job stats table's, or the latest steps line's once a checkpoint has added some."""
        return max(sum(self.totals.values()), self.steps_total)

    def snapshot(self, now, w=None):
        """{"rules": {rule: {total, done, running, queued, failed, retried, more}} for the rules on the map, then the
        run's total, grown, done, failed, retried, elapsed (seconds, None before any timestamp), ended (None, "finished",
        "failed" or "stopped"), slurm_run_id, queue_note, off_map (jobs of rules not on the map), unnamed (jobs whose rule isn't known), and the whole
        run's queued and running: the scheduler's jobs, each once (from_scheduler true), or else none queued and
        the jobs running here, with submitted the jobs sent to a scheduler and not yet over (a group once).
        A checkpoint adds jobs after the Job stats table, which Snakemake prints once: the run's total is then the
        steps lines' (grown: how many were added), and a rule seen with more jobs than the table gave it has those
        as its total, with `more` true until the run ends, since others may follow. With `w`, a wildcard value,
        "rules" counts only the jobs with that value (see _filtered), and "filter" sums them up."""
        failed_by_rule, running_by_rule = {}, {}
        for rule in self.failed.values():
            failed_by_rule[rule] = failed_by_rule.get(rule, 0) + 1
        for job in (self.running if self.queue is None else self._local_running()):
            rule = self.job_rule.get(job)
            running_by_rule[rule] = running_by_rule.get(rule, 0) + 1
        rules = {}
        for rule in self.map_rules:
            q = (self.queue or {}).get(rule, {})
            c = rules[rule] = {
                "total": self.totals.get(rule, 0),
                "done": self.done.get(rule, 0),
                "running": q.get("running", 0) + running_by_rule.get(rule, 0),    # squeue's, and any run here
                "queued": q.get("queued", 0) if self.queue is not None else 0,
                "failed": failed_by_rule.get(rule, 0),
                "retried": self.retried.get(rule, 0),
            }
            seen = c["done"] + c["running"] + c["queued"] + c["failed"]
            c["more"] = seen > c["total"] and self.ended is None
            c["total"] = max(c["total"], seen)
        if w is not None:
            rules, picked = self._filtered(w)
        elapsed = None
        if self.first is not None:
            elapsed = (self.last - self.first).total_seconds()
            if self.ended is None:
                elapsed += now - self.last_received
        listed = sum(self.totals.values())
        return {"rules": rules, "total": self._total(), "grown": self._total() - listed, "done": self.done_total,
                "failed": len(self.failed), "retried": self.retried_total, "elapsed": elapsed,
                "ended": self.ended, "slurm_run_id": self.slurm_run_id, "queue_note": self.queue_note,
                "off_map": sum(n for r, n in self.totals.items() if r not in self.map_rules),
                "unnamed": sum(1 for j, r in self.jobs.items()
                               if r["rule"] is None and (r["started"] or j in self.grouped)),
                "groups": self._groups(), "eta": self._run_eta(now), **self._overall(),
                "queued_why": self.queued_why if self.queue is not None else [], "time": self.time_by_rule,
                **({"filter": picked} if w is not None else {})}

    def _groups(self):
        """{group: {rules (sorted), partial, submitted, queued, running, finished, failed}}: a group's scheduler
        jobs, each once. `partial`: its list of rules was cut short and nothing else found has filled it in for
        sure. Without a scheduler, a group job is finished once the log shows a submission of its group's rules
        ending."""
        out = {}
        for g, rules in self.group_rules().items():
            jobs = {job for job, grp in self.group_of.items() if grp == g}
            failed = jobs & self.group_failed
            over = jobs - failed if self.ended is not None else (jobs & self.over) - failed
            queued = sum(1 for job in jobs - over - failed if self.in_queue.get(job) == "queued")
            running = sum(1 for job in jobs - over - failed if self.in_queue.get(job) == "running")
            out[g] = {"rules": sorted(rules), "partial": g in self.group_partial and rules == self.group_listed[g],
                      "submitted": len(jobs), "queued": queued, "running": running, "finished": len(over),
                      "failed": len(failed)}
        return out

    def _run_eta(self, now):
        """Seconds until the run is done, about: jobs left ÷ the rate jobs finished over the last 30 minutes of the
        log (or since its start). None until 5 jobs have finished, and once the run has ended."""
        times = [t for t in self.finish_times if t is not None]
        if self.ended is not None or len(times) < 5 or self.first is None:
            return None
        end = self.last + timedelta(seconds=max(now - (self.last_received or now), 0))   # a quiet spell counts
        start = max(self.first, end - timedelta(minutes=30))
        n = sum(1 for t in times if t > start) if start > self.first else len(times)
        if n == 0:                                       # nothing in the last 30 minutes: over the whole run
            start, n = self.first, len(times)
        span = (end - start).total_seconds()
        if n == 0 or span <= 0:
            return None
        left = max(self._total() - self.done_total, 0)
        return round(left * span / n)

    def ids_for(self, rule):
        """[(scheduler id, group or None)] for `rule`: every attempt of its own jobs, and the group jobs whose
        rules include it; newest first."""
        out = {}
        for r in self.jobs.values():
            if r["rule"] == rule:
                for ext in r["attempts"]:
                    out[ext] = None
        groups = self.group_rules()
        for ext, g in self.group_of.items():
            if rule in groups.get(g, ()):
                out[ext] = g
        key = lambda x: (0, int(x)) if x.isdigit() else (1, x)
        return sorted(out.items(), key=lambda kv: key(kv[0]), reverse=True)

    def usage_ids(self, rule, n):
        """The `n` scheduler jobs of `rule` worth asking sacct about: the running ones, those nearest a limit first,
        then the others newest first. Waiting jobs have used nothing, so they are left out."""
        items = [ext for ext, _ in self.ids_for(rule)]
        running = [e for e in items if self.in_queue.get(e) == "running"]
        running.sort(key=lambda e: _risk(self.slurm_jobs.get(e, {}), "mem"), reverse=True)
        return (running + [e for e in items if e not in self.in_queue])[:n]

    def details(self, rule, usage, now, limit=200):
        """A station's Details (see the spec): its scheduler jobs (with `usage`, sacct's {id: {...}}, if fetched),
        and its jobs run here; the most common request; typical and longest durations, peak memory; an estimate."""
        usage = usage or {}
        groups, attempt_of, job_of = self.group_rules(), {}, {}
        for job, r in self.jobs.items():
            for i, ext in enumerate(r["attempts"]):
                attempt_of[ext], job_of[ext] = i + 1, job
        rows = []
        for ext, group in self.ids_for(rule):
            u, q = usage.get(ext) or {}, self.slurm_jobs.get(ext) or {}
            if group:
                logged = "failed" if ext in self.group_failed else "done" if ext in self.over else None
            else:
                r = self.jobs.get(job_of.get(ext), {})
                later = attempt_of.get(ext, 1) < len(r.get("attempts", ()))
                logged = ("failed" if later or job_of.get(ext) in self.failed else
                          "done" if r.get("done") else None)
            st = u.get("slurm_state")
            told = None if not st else ("running" if st in ("RUNNING", "CONFIGURING", "COMPLETING") else
                                        "queued" if st == "PENDING" else "done" if st == "COMPLETED" else "failed")
            if ext in self.in_queue:                     # squeue, while it lists the job, is the latest word
                state, slurm_state = self.in_queue[ext], q.get("slurm_state")
            elif logged and told in (None, "running", "queued"):     # sacct's answer is older than the log's
                state, slurm_state = logged, None
            elif told:
                state, slurm_state = told, st
            else:
                state, slurm_state = logged or "submitted", None
            seen = q.get("elapsed") if q.get("state") == "running" else None     # last seen while running
            rows.append({"id": ext, "state": state, "slurm_state": slurm_state, "attempt": attempt_of.get(ext, 1),
                         "group": group, "rules": sorted(groups.get(group, ())) if group else None,
                         "reason": q.get("reason") if state == "queued" else None,
                         "elapsed": u["elapsed"] if u.get("elapsed") is not None else
                         q.get("elapsed") if ext in self.in_queue else seen,
                         "limit": u.get("limit") or q.get("limit"), "cpus": u.get("cpus") or q.get("cpus"),
                         "mem_req": u.get("mem_req") or q.get("mem"), "max_rss": u.get("max_rss"),
                         "cpu_time": u.get("cpu_time")})
        for job, r in self.jobs.items():                 # run here: times from the log
            if r["rule"] != rule or r["attempts"] or (r["started"] is None and job not in self.grouped):
                continue
            state = ("failed" if job in self.failed else "done" if r["done"] else
                     "running" if job in self.running else "submitted")
            if r["finished"] is not None and r["started"] is not None:
                elapsed = (r["finished"] - r["started"]).total_seconds()
            elif state == "running" and self.last is not None and r["started"] is not None:
                elapsed = (self.last - r["started"]).total_seconds() + max(now - (self.last_received or now), 0)
            else:
                elapsed = None
            u = usage.get(job) or {}                    # from its benchmark file, if read
            rows.append({"id": job, "state": state, "slurm_state": None, "attempt": 1, "group": None,
                         "rules": None, "reason": None,
                         "elapsed": u["elapsed"] if u.get("elapsed") is not None else elapsed, "limit": None,
                         "cpus": None, "mem_req": None, "max_rss": u.get("max_rss"), "cpu_time": u.get("cpu_time")})
        asks = [(r["cpus"], r["mem_req"], r["limit"]) for r in rows if any((r["cpus"], r["mem_req"], r["limit"]))]
        common = max(set(asks), key=asks.count) if asks else (None, None, None)
        done = sorted(r["elapsed"] for r in rows if r["state"] == "done" and r["elapsed"] is not None)
        typical = done[len(done) // 2] if len(done) % 2 else (done[len(done) // 2 - 1] + done[len(done) // 2]) / 2 \
            if done else None
        peaks = [r["max_rss"] for r in rows if r["max_rss"] is not None]
        running = [r for r in rows if r["state"] == "running"]
        eta = None
        if typical is not None:
            left = max(self.totals.get(rule, 0) - self.done.get(rule, 0) - len(running), 0)
            ran = [r["elapsed"] for r in running if r["elapsed"] is not None]
            now_wave = max(0, typical - sum(ran) / len(ran)) if ran else (typical if running else 0)
            eta = round(now_wave + -(-left // max(self.at_once.get(rule, 1), 1)) * typical)
        rank = lambda r: 0 if r["state"] == "failed" else 1 if r["state"] == "running" else 2
        order = sorted(range(len(rows)), key=lambda i: (rank(rows[i]), -_risk(rows[i]) if rank(rows[i]) == 1 else 0, i))
        times = sorted(r["elapsed"] for r in running if r["elapsed"] is not None)
        summary = {"n": len(running), "min": times[0] if times else None, "max": times[-1] if times else None,
                   "median": times[(len(times) - 1) // 2] if times else None,
                   "near": sum(1 for r in running if _risk(r) > 0.9)}
        waiting = {}
        for r in rows:
            if r["state"] == "queued":
                waiting[r["reason"] or "waiting"] = waiting.get(r["reason"] or "waiting", 0) + 1
        total, rows = len(rows), [rows[i] for i in order][:max(limit, 0)]
        waits = sorted(self.waits[ext] for ext, _ in self.ids_for(rule) if ext in self.waits)
        waited = {"typical": _median(waits), "longest": waits[-1], "n": len(waits)} if waits else None
        return {"rule": rule, "asked": dict(zip(("cpus", "mem", "limit"), common)), "jobs": rows, "waited": waited,
                "rows_total": total, "running": summary, "waiting": waiting,
                "typical": typical, "longest": done[-1] if done else None, "peak": max(peaks) if peaks else None,
                "eta": eta, "shared": any(r["group"] for r in rows)}

    def _local_running(self):
        """Jobs running here, not sent to a scheduler (a localrule on a cluster run): squeue never lists them.
        With no queue to ask, a group's jobs count too."""
        if self.ended is not None:
            return set()
        return self.running - set(self.submitted) - (self.grouped if self.queue is not None else set())

    def _overall(self):
        if self.queue is not None and self.queue_totals is not None:
            return {"queued": self.queue_totals["queued"],
                    "running": self.queue_totals["running"] + len(self._local_running()),
                    "submitted": 0, "from_scheduler": True}
        return {"queued": 0, "running": len(self._local_running()),
                "submitted": 0 if self.ended is not None else len(self.submitted), "from_scheduler": False}
