"""Where a run's jobs are queued or running: nothing, or SLURM's queue via squeue.

    sched = make_scheduler(kind, run_id, run, rules)
    counts, note, totals, jobs = sched.poll(known, groups)
        # counts: {rule: {"queued": n, "running": n}} for the map's `rules`, or None; note: text or None;
        # totals: {"queued": n, "running": n}, each scheduler job once whatever its rules, or None;
        # jobs: {scheduler job id: {"state": "queued" | "running", "group": name or None, "rules": [...],
        #        "partial": the comment's list of rules was cut short}} for every job in the queue, or None.
        # `known`: every rule name the run has (from its Job stats), so a comment is read against all of them;
        # `groups`: {group: {rules}} learned so far, so a job whose comment was cut short counts for the rules
        # cut off too

`run(cmd)` runs a shell command where the log is and returns its stdout.
"""
import shlex
import subprocess

RUNNING = {"RUNNING", "CONFIGURING", "COMPLETING"}      # given its nodes; PENDING, SUSPENDED and the REQUEUE
                                                        # states are still waiting to run
FAILURES = (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired)


class NoScheduler:
    def __init__(self, note=None):
        self.note = note

    def poll(self, known=(), groups=None):
        return None, self.note, None, None


class Slurm:
    def __init__(self, run_id, run, rules):
        self.run_id, self.run, self.rules = run_id, run, set(rules)

    def poll(self, known=(), groups=None):
        cmd = "squeue --name %s -h -o '%%i|%%T|%%k'" % shlex.quote(self.run_id)
        try:
            out = self.run(cmd)
        except FAILURES as e:
            return None, "could not read the SLURM queue (%s)" % _why(e), None, None
        names = self.rules | set(known)     # an off-map rule's name may hold a map rule's: match the longest
        counts, totals, jobs = {}, {"queued": 0, "running": 0}, {}
        for line in out.splitlines():
            parts = line.split("|", 2)
            if len(parts) < 3:
                continue
            job, state, comment = (x.strip() for x in parts)
            key = "running" if state in RUNNING else "queued"
            totals[key] += 1
            group, listed, partial = read_job_name(comment, names)
            jobs[job] = {"state": key, "group": group, "rules": listed, "partial": partial}
            for rule in set(listed) | cut_off(group, listed, partial, groups):
                if rule in self.rules:
                    counts.setdefault(rule, {"queued": 0, "running": 0})[key] += 1
        return counts, None, totals, jobs


def _why(e):
    """A short reason for a failed squeue: not the whole (ssh) command line."""
    if isinstance(e, subprocess.TimeoutExpired):
        return "squeue took too long to answer"
    if isinstance(e, subprocess.CalledProcessError):
        err = e.stderr or b""
        err = err.decode("utf-8", errors="replace") if isinstance(err, bytes) else str(err)
        first = next((line.strip() for line in err.splitlines() if line.strip()), "")
        return "squeue failed" + (f": {first}" if first else "")
    return f"squeue could not be run: {e.strerror or e}" if isinstance(e, OSError) else f"squeue failed: {e}"


def rules_in_comment(comment, rules):
    """Known rule names in a job comment, in order; a group's comment lists several."""
    return read_job_name(comment, rules)[1]


def read_job_name(text, rules):
    """(group or None, [known rules, in order], whether the list was cut short) from a SLURM job's comment
    (`rule_<rule>_wildcards_...`, or for a group job `rule_<group>_<rule>_<rule>...`) or the folder of its log
    (`group_<group>_<rule>...`). A long list of a group's rules is cut short, ending `_...`; the rules are listed
    in alphabetical order, so the ones cut off come after the last listed. The group's name is whatever comes
    before the first known rule."""
    text = text.split("_wildcards_", 1)[0]
    for prefix in ("rule_", "group_"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    partial = text.endswith("...")
    if partial:
        text = text[:-3].rstrip("_")
    found = _rules_at(text, rules)
    group = text[:found[0][0] - 1] if found and found[0][0] > 1 else None
    return group, [r for _, r in found], partial


def cut_off(group, listed, partial, groups):
    """The rules of `group` (from `groups`, {group: {rules}}) that a list cut short would have named after its
    last rule: a best guess, as a job need not hold every rule of its group."""
    if not (group and partial and groups and group in groups):
        return set()
    last = max(listed) if listed else ""
    return {r for r in groups[group] if r > last and r not in listed}


def _rules_at(text, rules):
    """[(where, rule)] for the known rules in `text`, each a whole `_`-separated piece run, the longest first."""
    found, i = [], 0
    while i < len(text):
        at_piece_start = i == 0 or text[i - 1] == "_"
        best = None
        if at_piece_start:
            for rule in rules:
                end = i + len(rule)
                if text.startswith(rule, i) and (end == len(text) or text[end] == "_"):
                    if best is None or len(rule) > len(best):
                        best = rule
        if best is not None:
            found.append((i, best))
            i += len(best) + 1
        else:
            nxt = text.find("_", i)
            if nxt < 0:
                break
            i = nxt + 1
    return found


def make_scheduler(kind, run_id, run, rules):
    if kind == "none":
        return NoScheduler()
    if kind == "auto":
        return Slurm(run_id, run, rules) if run_id else NoScheduler()
    if kind == "slurm":
        return Slurm(run_id, run, rules) if run_id else NoScheduler("waiting for the SLURM run ID")
    raise ValueError("unknown scheduler: %r" % kind)
