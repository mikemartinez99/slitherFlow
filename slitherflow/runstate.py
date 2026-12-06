"""Fold a run's log events, and a scheduler's counts if there is one, into a snapshot the live map draws from.

    s = RunState(map_rules)
    s.apply(events, received=time.time())       # events from runlog.LogReader
    s.set_queue({rule: {"queued": n, "running": n}}, None, {"queued": n, "running": n}, jobs, asked)
                                                # or (None, note) when there is no scheduler; jobs and asked:
                                                # see set_queue
    s.group_rules()                             # {group: {rules}} learned so far, for the scheduler
    s.snapshot(now=time.time())                 # -> dict, see snapshot()
"""
from pathlib import PurePosixPath

from .schedulers import read_job_name


class RunState:
    def __init__(self, map_rules):
        self.map_rules = set(map_rules)
        self.totals = {}                # rule -> jobs, from the latest Job stats table
        self.done = {}                  # rule -> Finished lines seen
        self.done_total = 0             # including those whose rule is unknown
        self.job_rule = {}              # job -> rule, from start and error events
        self.running = set()            # jobs started and not yet done or failed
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

    def apply(self, events, received):
        for e in events:
            getattr(self, "_" + e["t"], lambda e, received: None)(e, received)

    def set_queue(self, counts, note, totals=None, jobs=None, asked=()):
        """The scheduler's counts (see schedulers.py); `jobs`, {job id: {state, group, rules, partial}}, is every
        job in its queue, and `asked` the scheduler job ids known before it was asked: one of those (or a job seen
        in the queue before) that isn't in the queue any more is over."""
        self.queue, self.queue_note, self.queue_totals = counts, note, totals
        if jobs is None:
            return
        for job, j in jobs.items():
            if j["group"]:
                self._learn(job, j["group"], j["rules"], j["partial"])
        gone = (set(self.in_queue) | set(asked)) - set(jobs)
        self.over |= {job for job in gone if job in self.group_of}
        self.in_queue = {job: j["state"] for job, j in jobs.items()}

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

    def _start(self, e, received):
        self.job_rule[e["job"]] = e["rule"]
        self.running.add(e["job"])
        self.failed.pop(e["job"], None)         # started again: not failed any more

    def _submitted(self, e, received):
        self.submitted[e["job"]] = None
        self.external[e["job"]] = e["external"]
        folder = PurePosixPath(e.get("log") or "").parent.name
        if folder.startswith("group_"):
            group, rules, partial = read_job_name(folder, set(self.totals))
            if group:
                self._learn(e["external"], group, rules, partial)

    def _over(self, job):
        """A job is over: its own submission, else (it ran inside a group, whose members the log doesn't name)
        a group's, unless it ran here."""
        if job in self.submitted:
            del self.submitted[job]
            return False
        return job not in self.running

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
        if rule is not None:
            self.done[rule] = self.done.get(rule, 0) + 1
            self.batch.add(rule)
        self.batch_lines += 1

    def _error(self, e, received):
        job = e["job"]
        if e["rule"] is not None and job is not None:
            self.job_rule.setdefault(job, e["rule"])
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
        if job in self.failed:
            rule = self.failed.pop(job)
            self.retried[rule] = self.retried.get(rule, 0) + 1
            self.retried_total += 1

    def _slurm(self, e, received):
        self.slurm_run_id = e["run_id"]

    def _end(self, e, received):
        self.ended = "stopped" if e.get("stopped") else "finished" if e["ok"] else "failed"

    def snapshot(self, now):
        """{"rules": {rule: {total, done, running, queued, failed, retried}} for the rules on the map, then the
        run's total, done, failed, retried, elapsed (seconds, None before any timestamp), ended (None, "finished",
        "failed" or "stopped"), slurm_run_id, queue_note, off_map (jobs of rules not on the map), and the whole
        run's queued and running: the scheduler's jobs, each once (from_scheduler true), or else none queued and
        the jobs running here, with submitted the jobs sent to a scheduler and not yet over (a group once)."""
        failed_by_rule, running_by_rule = {}, {}
        for rule in self.failed.values():
            failed_by_rule[rule] = failed_by_rule.get(rule, 0) + 1
        for job in (self.running if self.queue is None else self._local_running()):
            rule = self.job_rule.get(job)
            running_by_rule[rule] = running_by_rule.get(rule, 0) + 1
        rules = {}
        for rule in self.map_rules:
            q = (self.queue or {}).get(rule, {})
            rules[rule] = {
                "total": self.totals.get(rule, 0),
                "done": self.done.get(rule, 0),
                "running": q.get("running", 0) + running_by_rule.get(rule, 0),    # squeue's, and any run here
                "queued": q.get("queued", 0) if self.queue is not None else 0,
                "failed": failed_by_rule.get(rule, 0),
                "retried": self.retried.get(rule, 0),
            }
        elapsed = None
        if self.first is not None:
            elapsed = (self.last - self.first).total_seconds()
            if self.ended is None:
                elapsed += now - self.last_received
        return {"rules": rules, "total": sum(self.totals.values()), "done": self.done_total,
                "failed": len(self.failed), "retried": self.retried_total, "elapsed": elapsed,
                "ended": self.ended, "slurm_run_id": self.slurm_run_id, "queue_note": self.queue_note,
                "off_map": sum(n for r, n in self.totals.items() if r not in self.map_rules),
                "groups": self._groups(), **self._overall()}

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

    def _local_running(self):
        """Jobs running here, not sent to a scheduler (a localrule on a cluster run): squeue never lists them."""
        return set() if self.ended is not None else self.running - set(self.submitted)

    def _overall(self):
        if self.queue is not None and self.queue_totals is not None:
            return {"queued": self.queue_totals["queued"],
                    "running": self.queue_totals["running"] + len(self._local_running()),
                    "submitted": 0, "from_scheduler": True}
        return {"queued": 0, "running": len(self._local_running()),
                "submitted": 0 if self.ended is not None else len(self.submitted), "from_scheduler": False}
