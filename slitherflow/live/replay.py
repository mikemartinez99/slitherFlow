"""Replay a run's log: the live page's snapshot as it stood at any time of the log, for a timeline to scrub.

    run = ReplayRun(source, map_rules)      # reads the whole log once, through a follow.py source
    run.snapshot(at=seconds)                # seconds from the log's first timestamp; see Timeline.snapshot

Every event is kept with its log time (that of the latest timestamp at or before it). A request folds the events up to
its time onto the nearest saved state before it: the one left by the last request, or a checkpoint (the state every
`every` events, pickled), so it costs at most `every` events however far it jumps. No scheduler is asked: there is
no squeue history, so jobs are running from a rule block to their end, and a quiet SLURM log's jobs show as
submitted, as live shows them without squeue.
"""
import bisect
import math
import pickle
import threading
import time
from datetime import timedelta

from .follow import _remote
from .runlog import LogReader
from .runstate import RunState

CHECKPOINTS = 40                        # about this many, so a long log's checkpoints don't fill the memory


def read_all(source, wait=600):
    """Everything the log holds now. A file is read to its end. Over ssh the tail sends it in pieces, so wait
    until as many bytes have come as the file had when asked (`wc -c`), or `wait` seconds."""
    if not hasattr(source, "host"):
        return source.read()
    size = int(source.run(f"wc -c < {_remote(source.path)}").split()[0])
    chunks, got, until = [], 0, time.time() + wait
    while got < size and time.time() < until:
        data = source.read()
        chunks.append(data)
        got += len(data)
        if not data:
            time.sleep(0.05)
    return b"".join(chunks)


class Timeline:
    """A log's events with their log times, and the run's state at any of them."""

    def __init__(self, events, map_rules, every=None):
        self.map_rules = set(map_rules)
        stamps = [e["at"] for e in events if e["t"] == "time"]
        self.first = min(stamps) if stamps else None
        self.events, self.times, top = events, [], 0.0
        for e in events:                # a clock set back doesn't take the timeline back: the latest so far
            if e["t"] == "time":
                top = max(top, (e["at"] - self.first).total_seconds())
            self.times.append(top)
        self.end = top
        self.every = every or max(500, -(-len(events) // CHECKPOINTS))
        self.checkpoints = []           # the pickled state before events[k * every]
        s = RunState(self.map_rules)
        for i in range(len(events)):
            if i % self.every == 0:
                self.checkpoints.append(pickle.dumps(s, pickle.HIGHEST_PROTOCOL))
            s.apply([events[i]], received=self.times[i])
        self.values = s.wildcard_values()                 # the filter's suggestions: from the whole log
        self.cursor = (RunState(self.map_rules), 0)       # a state and how many events it has had
        self.lock = threading.Lock()                      # requests come on several threads; one cursor

    def state(self, at):
        """The state after every event up to log time `at` (none if `at` is before the first timestamp)."""
        k = bisect.bisect_right(self.times, at) if at >= 0 else 0
        s, n = self.cursor
        c = min(k // self.every, len(self.checkpoints) - 1) if self.checkpoints else -1
        if not (n <= k and n >= c * self.every):          # behind the cursor, or a checkpoint is nearer
            s, n = pickle.loads(self.checkpoints[c]) if c >= 0 else RunState(self.map_rules), max(c, 0) * self.every
        for i in range(n, k):
            s.apply([self.events[i]], received=self.times[i])
        self.cursor = (s, k)
        return s

    def snapshot(self, at, w=None):
        """runstate's snapshot at log time `at` (for wildcard value `w` only, if given); elapsed and the estimate
        run on the log's time, not the clock's, up to the log's last timestamp."""
        with self.lock:
            return self.state(at).snapshot(max(0, min(at, self.end)), w)

    def clock(self, at):
        """The log's own time at `at`, as "Fri 4 Dec 12:03:40" (as written: no time zone to shift it by)."""
        if self.first is None:
            return None
        t = self.first + timedelta(seconds=max(0, min(at, self.end)))
        return f"{t:%a} {t.day} {t:%b %H:%M:%S}"


class ReplayRun:
    """A finished (or unfinished) log, read once, for the live page's handler: step does nothing, details is None
    (it needs the live scheduler), snapshot takes `at`."""
    replay = True

    def __init__(self, source, rules, every=None, names=None):
        self.source, self.rules = source, set(rules)
        reader = LogReader(names)
        events = reader.feed(read_all(source))
        events += reader.finish()
        self.timeline = Timeline(events, self.rules, every)

    def step(self, now=None):
        pass

    def details(self, rule, usage=False, now=None, rows=200):
        return None

    def tuning(self):                    # these need the live run's scheduler and its job logs
        return None

    def joblog(self, ident):
        return None

    def wildcards(self):
        return {"values": self.timeline.values}

    def snapshot(self, now=None, at=None, w=None):
        at = 0.0 if at is None else at
        if not math.isfinite(at):
            raise ValueError("a time to replay must be a number")
        snap = self.timeline.snapshot(at, w)
        snap["connection"] = None
        snap["replay"] = {"at": max(0, min(at, self.timeline.end)), "end": self.timeline.end,
                          "clock": self.timeline.clock(at)}
        return snap

    def start_queue_thread(self):
        pass

    def stop_queue_thread(self):
        pass
