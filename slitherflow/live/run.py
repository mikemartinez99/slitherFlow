"""A run being followed: its log, what the log has said so far, and the scheduler's queue."""
import math
import threading
import time

from .follow import TIMEOUT, LocalLog
from .runlog import LogReader
from .runstate import RunState, tune
from .schedulers import FAILURES, Slurm, _why, make_scheduler, read_benchmarks

QUIET = 3                                     # seconds with nothing new before a held log message is read as it is
MAX_IDS, USAGE_TTL = 200, 60                  # sacct: one call of 200 jobs at most, kept a minute
JOBLOG_LINES, JOBLOG_BYTES = 80, 16384        # the end of a failed job's log, on asking
TUNING_PER_RULE, TUNING_MAX, TUNING_TTL = 30, 2000, 300     # the tuning report: a sample per rule, kept 5 minutes
TUNING_BENCH = 400                            # benchmark files in its one command: one shell word stays well under 128 KB


class LiveRun:
    """A followed run: the log source, the reader and state it feeds, and the scheduler's queue.

    step(now) reads new log bytes (called by each /state request); poll_queue() asks the scheduler for its
    counts (called only by the queue thread, started with start_queue_thread, never from a request, so a slow
    squeue cannot hold up /state). A lock guards the reader, state and scheduler; it is not held during poll."""

    def __init__(self, source, state, scheduler_kind, rules, queue_interval=20, names=None):
        self.source, self.kind, self.rules = source, scheduler_kind, set(rules)
        self.queue_interval = max(queue_interval, 15)
        self.names, self.path = names, getattr(source, "path", None)
        self.lock = threading.Lock()
        self.wake, self.stop = threading.Event(), threading.Event()
        self.thread = None
        self._now = -math.inf                            # the latest step
        self._begin(state)

    def _begin(self, state):
        """Follow the source's log from its start, with nothing known of the run yet."""
        self.state, self.reader = state, LogReader(self.names)
        self._usage, self._fetching = {}, {}             # rule -> (time, usage, note); rule -> Event while fetching
        self._tuning, self._tuning_busy = None, None     # the latest tuning report; an Event while one is made
        # Queue waits are timed only for jobs submitted after the log was caught up on: a file here is read whole at
        # once; one over ssh comes in pieces, so it is caught up at the first read that comes back empty
        self.state.late = max(60, 2 * self.queue_interval)
        self._had_data = False
        self._data_at = None                             # the latest step that read something
        if not isinstance(self.source, LocalLog):
            self.state.watching = math.inf
        self._make_scheduler(None)

    def _make_scheduler(self, run_id):
        self.scheduler = make_scheduler(self.kind, run_id, self.source.run, self.rules)
        self.state.set_queue(None, getattr(self.scheduler, "note", None))
        self.wake.set()                                  # poll soon, not after a whole interval

    def step(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            if 0 <= self._now - now < 1:                 # a coarse clock (Windows: 16 ms) can stand still between two
                now = math.nextafter(self._now, math.inf)    # steps; what a later one reads must count as later
            self._now = now
            data = self.source.read()
            if getattr(self.source, "path", None) != self.path:      # `latest` has moved on to a newer run
                self.path = self.source.path
                self._begin(RunState(self.rules))
            events = self.reader.feed(data) if data else []
            if data:
                self._data_at = now
            elif self._data_at is not None and now - self._data_at >= QUIET and not self.source.status:
                events = self.reader.release()           # no more is coming for now: not in the middle of a message
            had = self.state.slurm_run_id
            self.state.apply(events, now)
            if self.state.watching is None and isinstance(self.source, LocalLog):    # read whole: what comes next is new
                self.state.watching = now
            elif self.state.watching == math.inf and not data and self._had_data:
                self.state.watching = now
            self._had_data |= bool(data)
            if self.state.slurm_run_id != had:
                self._make_scheduler(self.state.slurm_run_id)

    def poll_queue(self):
        self.step()                                      # the latest submissions, even with no page open
        with self.lock:                                  # every rule the run has so far, not only the map's
            scheduler, known = self.scheduler, set(self.state.totals)
            groups, asked = self.state.group_rules(), self.state.known_jobs()
        counts, note, totals, jobs = scheduler.poll(known, groups)     # may be slow: no lock held
        with self.lock:
            if scheduler is self.scheduler:              # not replaced meanwhile
                self.state.set_queue(counts, note, totals, jobs, asked, now=time.time())

    def details(self, rule, usage=False, now=None, rows=200):
        """A station's Details, or None for a rule neither on the map nor in the run. With `usage`, sacct/sstat
        are asked about the rule's scheduler jobs (at most MAX_IDS, newest first), outside the lock, once at a
        time per rule, and kept USAGE_TTL seconds; without it nothing is run."""
        now = time.time() if now is None else now
        with self.lock:
            if rule not in self.rules and rule not in self.state.totals:
                return None
            scheduler = self.scheduler
            ids = self.state.usage_ids(rule, 10 ** 9)    # the jobs that have used something, most telling first
            bench, benched = self.state.bench_for(rule, MAX_IDS)    # without SLURM: the jobs' benchmark files
        slurm = isinstance(scheduler, Slurm)
        fetched, got, note = None, None, None
        if usage and slurm and ids:
            fetched, got, note = self._fetch_usage(rule, scheduler, ids[:MAX_IDS], now)
        elif not slurm and not bench:
            note = "resource use needs SLURM, or a benchmark: file in the rule"
        elif usage and not slurm:
            fetched, got, note = self._fetch_usage(rule, None, bench, now, fetch=self._read_benchmarks)
        elif rule in self._usage and now - self._usage[rule][0] < USAGE_TTL:
            fetched, got, note = self._usage[rule]
        with self.lock:
            d = self.state.details(rule, got, now, limit=rows)
        d.update(note=note, fetched=fetched, more=max((len(ids) if slurm else benched) - MAX_IDS, 0))
        return d

    def _read_benchmarks(self, jobs):
        """{job: usage} from [(job, benchmark file)], read in one go where the run is."""
        got = read_benchmarks(self.source.ends, [path for _, path in jobs])
        return {job: u for (job, _), u in zip(jobs, got) if u}

    def _fetch_usage(self, rule, scheduler, ids, now, fetch=None):
        while True:
            with self.lock:
                kept = self._usage.get(rule)
                if kept and now - kept[0] < USAGE_TTL:
                    return kept
                busy = self._fetching.get(rule)
                if busy is None:
                    busy = self._fetching[rule] = threading.Event()
                    break
            busy.wait(TIMEOUT + 5)                       # another request is asking: use its answer
            now = time.time()
        try:
            try:
                kept = (time.time(), (fetch or scheduler.details)(ids), None)
            except FAILURES as e:
                kept = (None, None, "could not read job details: " +
                        _why(e).replace("squeue", "the benchmark files" if fetch else "sacct"))
            with self.lock:
                if kept[0] is not None:
                    self._usage[rule] = kept
            return kept
        finally:
            with self.lock:
                self._fetching.pop(rule).set()

    def tuning(self):
        """The tuning report (see tune()): made on request, outside the lock, one at a time (a request meanwhile
        waits for it), and kept TUNING_TTL seconds. On SLURM, sacct is asked about the last attempt of each rule's
        latest finished jobs (TUNING_PER_RULE a rule, TUNING_MAX in all, in chunks); without it, the times come
        from the log and memory from the rules' benchmark files, if any."""
        while True:
            with self.lock:
                if self._tuning and time.time() - self._tuning["computed"] < TUNING_TTL:
                    return self._tuning
                busy = self._tuning_busy
                if busy is None:
                    busy = self._tuning_busy = threading.Event()
                    break
            busy.wait(TIMEOUT * (TUNING_MAX // 200 + 1) + 5)
        try:
            t = self._make_tuning()
            with self.lock:
                if t["kept"]:
                    self._tuning = t
            return t
        finally:
            with self.lock:
                self._tuning_busy = None
            busy.set()

    def _make_tuning(self):
        with self.lock:
            scheduler, done = self.scheduler, dict(self.state.done)
            waits = {rule: t["wait"] for rule, t in self.state.time_by_rule.items()}
            slurm = isinstance(scheduler, Slurm)
            sample = self.state.tuning_ids(TUNING_PER_RULE, TUNING_MAX) if slurm else \
                self.state.tuning_local(TUNING_PER_RULE)
            grouped = bool(self.state.group_of)
        out = {"rows": [], "computed": time.time(), "slurm": slurm, "per_rule": TUNING_PER_RULE, "kept": True,
               "note": "Group jobs are left out: their figures are the whole group's" if grouped else None}
        if slurm:
            try:
                got = scheduler.details([ext for ids in sample.values() for ext in ids])
            except FAILURES as e:
                return dict(out, kept=False, note="could not read job details: " + _why(e).replace("squeue", "sacct"))
            jobs = {rule: [got[ext] for ext in ids if ext in got] for rule, ids in sample.items()}
        else:
            files = [(job, path) for xs in sample.values() for job, _, path in xs if path]
            got, out["note"] = {}, "Without SLURM, times are from the log; memory needs SLURM, or benchmark: files"
            if len(files) > TUNING_BENCH:
                out["note"] += f" (read for the first {TUNING_BENCH} of {len(files)} jobs that have one)"
                files = files[:TUNING_BENCH]
            try:
                got = self._read_benchmarks(files) if files else {}
            except FAILURES as e:
                out.update(kept=False, note=out["note"] + "; could not read them: " +
                           _why(e).replace("squeue", "the benchmark files"))
            jobs = {rule: [dict(got.get(job) or {}, elapsed=(got.get(job) or {}).get("elapsed") or secs)
                           for job, secs, _ in xs] for rule, xs in sample.items()}
        out["rows"] = [tune(rule, done.get(rule, 0), js, waits.get(rule)) for rule, js in sorted(jobs.items())]
        return out

    def joblog(self, job):
        """{"path", "text", "note"}: the end of a job's log (JOBLOG_LINES lines, JOBLOG_BYTES at most), read where
        the run is, outside the lock; None for a job the run's log doesn't know. The path is only ever one the
        run's log named for that job."""
        with self.lock:
            known, path = self.state.log_for(job)
        if not known:
            return None
        if not path:
            return {"path": None, "text": "", "note": "the run's log names no log file for this job"}
        note = None
        try:
            text = self.source.tail(path, JOBLOG_LINES, JOBLOG_BYTES)
            if text is None:
                text, note = "", "the log file is not there (yet), or cannot be read"
        except FAILURES as e:
            text, note = "", "could not read the log: " + _why(e).replace("squeue", "tail")
        if note is None and len(text.encode("utf-8")) >= JOBLOG_BYTES:
            note = "only its last 16 KB"
        return {"path": path, "text": text.replace("\r\n", "\n"), "note": note}

    def snapshot(self, now=None, w=None):
        with self.lock:
            snap = self.state.snapshot(time.time() if now is None else now, w)
        snap["connection"] = self.source.status
        return snap

    def wildcards(self):
        """{"values": [[value, jobs]]}: the wildcard values seen so far with the most jobs, for the filter."""
        with self.lock:
            return {"values": self.state.wildcard_values()}

    def start_queue_thread(self):
        def loop():
            while not self.stop.is_set():
                self.wake.wait(self.queue_interval)
                self.wake.clear()
                if self.stop.is_set():
                    break
                try:
                    self.poll_queue()
                except Exception as e:                   # keep polling whatever one poll did
                    with self.lock:
                        self.state.set_queue(None, f"could not read the queue ({e})")
        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def stop_queue_thread(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=5)
