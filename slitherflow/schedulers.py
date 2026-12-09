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

    def details(self, ids):
        return {}


class Slurm:
    def __init__(self, run_id, run, rules):
        self.run_id, self.run, self.rules = run_id, run, set(rules)

    def poll(self, known=(), groups=None):
        cmd = "squeue --name %s -h -o '%%i|%%T|%%C|%%m|%%l|%%M|%%r|%%k'" % shlex.quote(self.run_id)
        try:
            out = self.run(cmd)
        except FAILURES as e:
            return None, "could not read the SLURM queue (%s)" % _why(e), None, None
        names = self.rules | set(known)     # an off-map rule's name may hold a map rule's: match the longest
        counts, totals, jobs = {}, {"queued": 0, "running": 0}, {}
        for line in out.splitlines():
            parts = line.split("|", 7)
            if len(parts) == 8:
                job, state, cpus, mem, limit, elapsed, reason, comment = (x.strip() for x in parts)
            else:                                        # id|state|comment only
                parts = line.split("|", 2)
                if len(parts) < 3:
                    continue
                job, state, comment = (x.strip() for x in parts)
                cpus = mem = limit = elapsed = reason = ""
            key = "running" if state in RUNNING else "queued"
            totals[key] += 1
            group, listed, partial = read_job_name(comment, names)
            jobs[job] = {"state": key, "group": group, "rules": listed, "partial": partial, "slurm_state": state,
                         "cpus": int(cpus) if cpus.isdigit() else None, "mem": parse_mem(mem),
                         "limit": parse_duration(limit), "elapsed": parse_duration(elapsed),
                         "reason": None if reason in ("", "None") else reason}
            for rule in set(listed) | cut_off(group, listed, partial, groups):
                if rule in self.rules:
                    counts.setdefault(rule, {"queued": 0, "running": 0})[key] += 1
        return counts, None, totals, jobs

    def details(self, ids):
        """{id: {slurm_state, elapsed, limit, cpus, mem_req, max_rss, cpu_time}} from sacct (in chunks of
        CHUNK ids), with a running job's peak memory so far from sstat. A failed sacct raises; a failed sstat
        is ignored."""
        out = {}
        for i in range(0, len(ids), CHUNK):
            chunk = ",".join(shlex.quote(str(x)) for x in ids[i:i + CHUNK])
            text = self.run(f"sacct -n -P -j {chunk} -o JobID,State,Elapsed,Timelimit,AllocCPUS,ReqMem,MaxRSS,TotalCPU")
            _fold_sacct(text, out)
        near = lambda j: (out[j]["elapsed"] or 0) / out[j]["limit"] if out[j]["limit"] else 0
        running = sorted((j for j, d in out.items() if d["slurm_state"] in RUNNING), key=near, reverse=True)
        running = running[:STAT_MAX]                     # sstat is the heavier call: the jobs nearest their limit
        for i in range(0, len(running), CHUNK):
            chunk = ",".join(shlex.quote(j) for j in running[i:i + CHUNK])
            try:
                text = self.run(f"sstat -n -P -a -j {chunk} -o JobID,MaxRSS")
            except FAILURES:
                text = ""
            for line in text.splitlines():
                parts = line.split("|")
                if len(parts) >= 2 and (d := out.get(parts[0].split(".")[0])) is not None:
                    rss = parse_mem(parts[1].strip())
                    if rss is not None and (d["max_rss"] is None or rss > d["max_rss"]):
                        d["max_rss"] = rss
        return out


CHUNK = 200
STAT_MAX = 50                   # sstat asks each job's node: only the running jobs nearest their limit


def read_benchmarks(run, files):
    """[{elapsed, max_rss (bytes), cpu_time} or None] for Snakemake benchmark files (`files`: already quoted for the
    shell), read in one command: each file's header and last row (a repeated benchmark's last run). Columns are
    found by name, since newer Snakemake adds some; NA, or a file that isn't there, gives None."""
    if not files:
        return []
    text = run('for f in %s; do echo "#sf"; head -n 1 "$f" 2>/dev/null; tail -n 1 "$f" 2>/dev/null; done; true'
               % " ".join(files))
    blocks = text.split("#sf\n")[1:]
    out = []
    for i in range(len(files)):
        lines = blocks[i].splitlines() if i < len(blocks) else []
        row = dict(zip(lines[0].split("\t"), lines[1].split("\t"))) if len(lines) >= 2 else {}

        def num(key):
            try:
                return float(row[key])
            except (KeyError, ValueError):               # NA, a missing column, or the header twice
                return None
        rss = num("max_rss")
        u = {"elapsed": num("s"), "max_rss": int(rss * _UNITS["M"]) if rss is not None else None,
             "cpu_time": num("cpu_time")}
        out.append(u if row else None)
    return out


def _fold_sacct(text, out):
    """Fold sacct's job and step rows into {job id: {...}}: the job row's state, times and request; the largest
    MaxRSS of any step; TotalCPU summed over steps other than .extern (else the job row's)."""
    steps_cpu = {}
    for line in text.splitlines():
        parts = [x.strip() for x in line.split("|")]
        if len(parts) < 8:
            continue
        jid, state, elapsed, limit, cpus, req, rss, cpu = parts[:8]
        job, _, step = jid.partition(".")
        d = out.setdefault(job, {"slurm_state": None, "elapsed": None, "limit": None, "cpus": None,
                                 "mem_req": None, "max_rss": None, "cpu_time": None})
        r = parse_mem(rss)
        if r is not None and (d["max_rss"] is None or r > d["max_rss"]):
            d["max_rss"] = r
        if not step:
            n = int(cpus) if cpus.isdigit() else None
            mem = parse_mem(req)
            if mem is not None and req.endswith("c") and n:              # per CPU: the job asked for n times it
                mem *= n
            d.update(slurm_state=state.split()[0] if state else None, elapsed=parse_duration(elapsed),
                     limit=parse_duration(limit), cpus=n, mem_req=mem)
            if d["cpu_time"] is None:
                d["cpu_time"] = parse_duration(cpu)
        elif step != "extern" and (c := parse_duration(cpu)) is not None:
            steps_cpu[job] = steps_cpu.get(job, 0) + c
    for job, c in steps_cpu.items():
        out[job]["cpu_time"] = c


_UNITS = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4, "P": 1024 ** 5}


def parse_mem(s):
    """Bytes from SLURM's memory text (`4000M`, `32G`, `1.5T`, `16000Mn`, a bare number of MB); None if blank."""
    s = (s or "").strip()
    if s.endswith(("n", "c")):
        s = s[:-1]
    if not s:
        return None
    unit = _UNITS.get(s[-1].upper())
    try:
        return int(float(s[:-1]) * unit) if unit else int(float(s) * _UNITS["M"])
    except ValueError:
        return None


def parse_duration(s):
    """Seconds from SLURM's `[D-]HH:MM:SS`, `MM:SS[.mmm]`; None for UNLIMITED, INVALID, blank or other text."""
    s = (s or "").strip()
    days, _, rest = s.rpartition("-") if "-" in s else ("", "", s)
    try:
        bits = [float(x) for x in rest.split(":")]
        d = int(days) if days else 0
    except ValueError:
        return None
    if not 1 <= len(bits) <= 3 or (len(bits) == 1 and not days):
        return None
    while len(bits) < 3:
        bits.insert(0, 0.0)
    total = d * 86400 + bits[0] * 3600 + bits[1] * 60 + bits[2]
    return int(total) if total == int(total) else total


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
