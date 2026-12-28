"""Read a Snakemake log, a bit at a time, into events: the first piece of the live run map.

    r = LogReader(names)                # a messages.MessageRules, to name the rule of a job that has a `message:`
    events = r.feed(chunk_of_bytes)     # call as the log grows
    events += r.release()               # when nothing has come for a while, but more may
    events += r.finish()                # when it has stopped

Events are dicts with a "t" key: stats, time, start, done, step, error, retry, slurm, submitted, files, end (see the
methods below for their fields; a stopped run's end has "stopped": True). The wording is Snakemake 9's, plus the SLURM executor plugin's two lines, and
where they differ Snakemake 7's and 8's. tests/data/snakemake_logs has a real log from each layout.

A controller's console shows every message twice, once as is and once as `INFO:snakemake.logging:<message>` (the
snakemake logger's own handler, then the root logger's). The prefixed copy is dropped; see LogReader._copy.
"""
import codecs
import re
from collections import deque
from datetime import datetime

PREFIXED = re.compile(r"^(?:DEBUG|INFO|WARNING|ERROR|CRITICAL):snakemake\.logging:")
TIME = re.compile(r"^\[(\w{3} \w{3} +\d+ \d\d:\d\d:\d\d \d{4})\]$")
STATS_ROW = re.compile(r"^(\S+)\s+(\d+)(?:\s+\d+\s+\d+)?$")    # older Snakemakes add min and max threads
RULE_BLOCK = re.compile(r"^(?:local)?(?:rule|checkpoint) (\S+):$")
JOB_MESSAGE = re.compile(r"^Job (\d+): ?(.*)$")          # in place of the rule block, for a rule with a `message:`
MISSING = "Missing output files: "
# A group job, then each of its jobs, indented. Late Snakemake 9s put the time on the same line. With -p, a job's shell
# command may come unindented in between, so only a line that starts something else ends the list
GROUP_START = re.compile(r"^(?:(\[[^]]+\]) )?[Gg]roup job (\S+) \(jobs in lexicogr\. order\):$")
GROUP_OVER = re.compile(r"^(\[|[Gg]roup job |(Submitted|Finished|Select|Error|Trying|Exiting|Complete|Shutting|"
                        r"Terminating|Cancelling)\b)")
GROUP_FAILED = re.compile(r"^(?:    message: )?Error in group ([^\s:]+)$")        # how Snakemake 9 may put it instead
GROUP_MEMBER = re.compile(r"^\s+(?:Error in )?rule (\S+):$")                    # in a failed group's block
MEMBER_ID = re.compile(r"^\s+jobid: (\d+)$")
ERROR_BLOCK = re.compile(r"^Error in (rule|group(?: job)?) (\S+):$")
FINISHED = re.compile(r"^Finished job(?:id:)? (\d+)(?: \(Rule: (.+)\)|\.)")
RETRY = re.compile(r"^Trying to restart job (\S+?)\.")
SLURM_RUN_ID = re.compile(r"^SLURM run ID: (\S+)")
STEPS = re.compile(r"^\d+ of (\d+) steps \(")           # one per job that finished, a group's after all its jobs
SUBMITTED = re.compile(r"^Job (\S+) has been submitted with SLURM jobid (\S+)(?: \(log: (.+?)\)\.?$)?")
FIELD = re.compile(r"^    (\w+): ?(.*)$")                # a block's own fields, not the ones nested deeper
STOPPED = ("Terminating processes on user request",     # Ctrl-C or a kill: the run was stopped
           "Cancelling snakemake on user request")
HELD = 2000                                              # most lines held after a prefixed one
REMEMBERED = 5000                                        # plain lines kept to recognize a prefixed copy by


class LogReader:
    def __init__(self, names=None):
        self.names = names
        self.known = ()                 # the rules in the Job stats table
        self.message = None             # (job id, [lines]) of a job's message being read
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self.rest = ""                  # a last line that has not ended yet
        self.out = []
        self.block = None               # ("start" | "error", rule or group name, {field: value})
        self.group = None               # the group job whose jobs are being listed
        self.grouped = set()            # the jobs listed in one so far
        self.members = []               # [rule, job id or None] in a failed group's block
        self.stats = None               # the counts of a Job stats table being read
        self.errors = 0
        self.ended = False
        self.votes = {"plain": 0, "prefixed": 0}    # how often a message's plain / prefixed copy has come first
        self.recent = deque(maxlen=REMEMBERED)  # plain lines whose prefixed copy has not come yet
        self.replay = None              # [lines still to be skipped as the copy of a plain message]
        self.held = None                # (P, lines): a prefixed message P and the lines after it, not yet understood

    def feed(self, data):
        """Events from more bytes of the log; a partial last line (or UTF-8 character) waits for the next call."""
        *lines, self.rest = (self.rest + self.decode(data)).split("\n")
        return self._take([line.rstrip("\r") for line in lines])

    def finish(self):
        """Events from whatever is left: the unfinished last line and an open block."""
        lines = [self.rest.rstrip("\r")] if self.rest else []
        self.rest = ""
        out = self._take(lines) + self.release()
        self._close_block()
        self._close_message()
        out += self.out
        self.out = []
        return out

    def release(self):
        """Events still held back in case more lines come: call when the log has been quiet for long enough that none
        are coming.
        - A prefixed message waiting for a plain twin (the two copies are written together). In a log with only
          prefixed lines, that is how its last message, the run's end, gets read.
        - An open block. Only the next line shows that a block is over, and after the newest job's block that may not
          come until a job finishes. One without its jobid yet, or in the middle of a line, is still being written."""
        if self.held:
            held, self.held = self.held, None
            self._release(*held)
        if self.block and not self.rest and ("jobid" in self.block[2] or (self.members and self.members[-1][1])):
            self._close_block()
        if self.message and not self.rest:
            self._close_message()
        return self._take([])

    def _take(self, lines):
        for line in lines:
            self._copy(line)
        out, self.out = self.out, []
        return out

    def _copy(self, line):
        """Drop the prefixed copy of each message, pass the rest on, deciding message by message. A prefixed line P
        starts a copy; the plain message is either just before it or just after it, and either may be missing
        (a banner or a Python warning has no prefixed copy; "Workflow has started!" has no plain one).
        - P equals a line in `recent`, the plain lines since the last copy: the plain message came first, and the
          copy is the lines after that one, again.
        - Otherwise the prefixed copy may have come first: hold the lines after it until one equals P (the plain
          message begins; the held lines were the copy's other lines, dropped). If another prefixed line comes
          first (or too many lines pass), P had no plain twin: release the held lines as ordinary lines.
        When P is in `recent` in a log that has so far been prefixed-first, the votes decide, so a repeated first
        line (the same timestamp twice) does not start a bogus replay."""
        if self.replay is not None:
            if self.replay and line == self.replay[0]:
                self.replay.pop(0)
                if not self.replay:
                    self.replay = None
                    self.votes["plain"] += 1
                return
            self.replay = None                          # not a copy after all: carry on with it as a plain line
        if self.held is not None:
            first, lines = self.held
            if line == first:
                self.held = None
                self.votes["prefixed"] += 1
            elif PREFIXED.match(line) or len(lines) >= HELD:
                self.held = None
                self._release(first, lines)
            else:
                lines.append(line)
                return
        if m := PREFIXED.match(line):
            first = line[m.end():]
            lines = list(self.recent)
            self.recent.clear()
            if first in lines and self.votes["plain"] >= self.votes["prefixed"]:
                self.replay = lines[max(i for i, l in enumerate(lines) if l == first) + 1:] or None
                self.votes["plain"] += self.replay is None
            else:
                self.held = (first, [])
            return
        self._plain(line)

    def _release(self, first, lines):
        """A prefixed message turned out to have no plain twin: read it, its own first line too."""
        self._plain(first)
        for line in lines:
            self._plain(line)

    def _plain(self, line):
        self.recent.append(line)
        self._line(line)

    def _line(self, line):
        if self.group is not None:
            if line.startswith("    "):
                line = line[4:]
            elif GROUP_OVER.match(line):
                self._close_block()
                self._close_message()
                self.group = None
        if self.stats is not None:
            if m := STATS_ROW.match(line):
                if m.group(1) != "total":
                    self.stats[m.group(1)] = int(m.group(2))
                else:
                    self.out.append({"t": "stats", "counts": self.stats})
                    self.known = tuple(self.stats)
                    self.stats = None
                return
            if re.match(r"^(job\s+count(\s+min threads\s+max threads)?|[- ]+)$", line):
                return
            self.stats = None
        # Some Snakemakes print each job's shell command there, blank lines and all
        if self.block and self.block[0].startswith("group") and (
                line[:1].isspace() or (not line and self.block[0] == "group job")):
            if m := GROUP_MEMBER.match(line):
                self.members.append([m.group(1), None])
            elif self.members and self.members[-1][1] is None and (m := MEMBER_ID.match(line)):
                self.members[-1][1] = m.group(1)
            return
        if self.block and (line.startswith((" ", "\t"))):
            if (m := FIELD.match(line)) and m.group(1) not in self.block[2]:
                self.block[2][m.group(1)] = m.group(2).strip()
            return
        self._close_block()
        if self.message:
            if line.startswith("Reason: "):
                self._close_message(line)
                return
            if not TIME.match(line) and (line.strip() or not any(self.message[1])):
                self.message[1].append(line.strip())
                return
            self._close_message()
        if line == "Job stats:":
            self.stats = {}
        elif m := TIME.match(line):
            try:
                self.out.append({"t": "time", "at": datetime.strptime(m.group(1), "%a %b %d %H:%M:%S %Y")})
            except ValueError:
                pass
        elif m := RULE_BLOCK.match(line):
            self.block = ("start", m.group(1), {})
        elif m := JOB_MESSAGE.match(line):
            self.message = (m.group(1), [m.group(2).strip()])
        elif m := GROUP_START.match(line):
            if m.group(1):
                self._line(m.group(1))
            self.group = m.group(2)
        elif m := GROUP_FAILED.match(line):
            self.block = ("group job", m.group(1), {})
        elif m := ERROR_BLOCK.match(line):
            self.block = ("error" if m.group(1) == "rule" else m.group(1), m.group(2), {})
        elif m := FINISHED.match(line):
            self.out.append({"t": "done", "job": m.group(1), "rule": m.group(2)})
        elif m := STEPS.match(line):
            self.out.append({"t": "step", "total": int(m.group(1))})     # the total grows after a checkpoint
        elif m := RETRY.match(line):
            self.out.append({"t": "retry", "job": m.group(1)})
        elif m := SLURM_RUN_ID.match(line):
            self.out.append({"t": "slurm", "run_id": m.group(1)})
        elif m := SUBMITTED.match(line):
            self.out.append({"t": "submitted", "job": m.group(1), "external": m.group(2), "log": m.group(3)})
        elif line.startswith(("Complete log", "Nothing to be done")):
            self._end(True)
        elif line.startswith(STOPPED):
            self._end(False, stopped=True)
        elif line.startswith("Exiting because a job execution failed"):
            self._end(False)
        elif line.startswith("Shutting down, this might take some time.") and self.errors:
            self._end(False)

    def _end(self, ok, stopped=False):
        if not self.ended:                 # a failed or stopped run still prints "Complete log(s)" at the very end
            self.ended = True
            self.out.append({"t": "end", "ok": ok, **({"stopped": True} if stopped else {})})

    def _close_message(self, reason=""):
        """A job started, known only by its message and why it was run."""
        if not self.message:
            return
        (job, lines), self.message = self.message, None
        missing = reason.partition(MISSING)[2].split(";")[0].split(", ")
        text, rule, found = " ".join(lines), None, {}
        if self.names:
            rule = self.names.rule_for(text, missing, self.known)
            found = self.names.wildcards(rule, text, missing)
        self.out.append({"t": "start", "job": job, "rule": rule, **found, **self._in_group(job)})

    def _in_group(self, job):
        if self.group is None:
            return {}
        self.grouped.add(job)
        return {"group": self.group}

    def _close_block(self):
        if not self.block:
            return
        kind, name, fields = self.block
        members, self.members, self.block = self.members, [], None
        log = fields.get("log", "").split(" (check log file", 1)[0].split(", ")[0].strip() or None
        if fields.get("jobid") and (log or fields.get("benchmark")):    # where the job writes: for its Details
            self.out.append({"t": "files", "job": fields["jobid"], "log": log, "benchmark": fields.get("benchmark")})
        if kind == "start":
            if "jobid" in fields:
                self.out.append({"t": "start", "job": fields["jobid"], "rule": name,
                                 **({"wildcards": fields["wildcards"]} if "wildcards" in fields else {}),
                                 **self._in_group(fields["jobid"])})
        elif kind != "error" and any(job in self.grouped for _, job in members):
            self.errors += 1                        # its jobs were listed when it started, so each is known to fail
            self.out.append({"t": "error", "job": None, "rule": None, "group": name,
                             "jobs": {job: rule for rule, job in members if job}})
        else:
            self.errors += 1
            self.out.append({"t": "error", "job": fields.get("jobid"),
                             "rule": name if kind == "error" else None, "group": None if kind == "error" else name})
