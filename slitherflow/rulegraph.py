"""The rule graph: which Snakemake rules a pipeline has, and which feed which.

It is passed around as DOT text, the format `snakemake --rulegraph` prints, whether Snakemake made it
(`rulegraph_from_project`) or `--scan` did (scan.rulegraph_from_files). `RuleGraph` reads that text.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

NODE_RE = re.compile(r'\s*(\d+)\s*\[\s*label\s*=\s*"([^"]+)"(.*)')
EDGE_RE = re.compile(r"\s*(\d+)\s*->\s*(\d+)")
OPTIONAL_RE = re.compile(r'\boptional\s*=\s*"?true\b')      # added by --scan; Snakemake itself never writes it


def rulegraph_from_project(project, snakemake="snakemake", extra=()):
    """Run `snakemake --rulegraph` in a project directory and return the DOT text."""
    exe = shutil.which(snakemake) or (snakemake if Path(snakemake).is_file() else None)
    if not exe:
        sys.exit(f"cannot find '{snakemake}': activate the environment that has Snakemake, or pass --snakemake PATH")
    project = Path(project)
    if not project.is_dir():
        sys.exit(f"project directory not found: {project}")
    cmd = [exe, "--rulegraph", "--nolock", *extra]
    print(f"running: {' '.join(cmd)}  (in {project})", file=sys.stderr)
    res = subprocess.run(cmd, cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or "digraph" not in res.stdout:
        tail = "\n".join((res.stderr or res.stdout).strip().splitlines()[-15:])
        sys.exit(f"`snakemake --rulegraph` failed in {project} (exit {res.returncode}):\n{tail}\n\n"
                 "If the workflow needs a config or profile to resolve, pass it after `--`, "
                 "e.g. `-- --configfile config/test.yaml`.")
    return res.stdout[res.stdout.index("digraph"):]


class RuleGraph:
    """The rules of a pipeline, without `rule all`, and without loops so that it can be laid out left to right. Rules
    are referred to by their id in the DOT text.

        names      {rule: its name}
        optional   the rules marked optional
        succ, pred {rule: the rules it feeds}, {rule: the rules that feed it}
        loops      [(rule, rule)] connections left out because they close a loop
    """

    def __init__(self, dot_text):
        self.names, self.optional, edges = {}, set(), []
        for line in dot_text.splitlines():
            node, edge = NODE_RE.match(line), EDGE_RE.match(line)
            if node:
                self.names[node.group(1)] = node.group(2)
                if OPTIONAL_RE.search(node.group(3)):
                    self.optional.add(node.group(1))
            elif edge:
                edges.append(edge.groups())
        if not self.names:
            sys.exit("no rules found: is this the output of `snakemake --rulegraph`?")
        self.names = {rule: name for rule, name in self.names.items() if name != "all"}
        self.succ = {rule: [] for rule in self.names}
        self.pred = {rule: [] for rule in self.names}
        self.loops = []
        for a, b in edges:
            if a not in self.names or b not in self.names:
                continue
            if a == b:                               # a rule feeding itself, for another wildcard value
                if (a, b) not in self.loops:
                    self.loops.append((a, b))
            elif b not in self.succ[a]:
                self.succ[a].append(b)
                self.pred[b].append(a)
        self.loops += drop_loops(self.succ, self.pred)


def drop_loops(succ, pred):
    """Remove the connections that close a loop, and return them as (from, to) pairs.

    A rule graph can loop even though Snakemake's job graph can't: a rule whose job for one wildcard value reads the
    output of the same rule for another value (warm starts, parent and child scenarios) shows up as `run -> run`, or
    as `run -> scenario -> run`. Walking forward from the source rules, a connection back to a rule that is still on
    the path being walked closes a loop. Loops that no source leads to are then walked from their first rule."""
    dropped, on_path, done = [], set(), set()
    for start in [rule for rule in succ if not pred[rule]] + list(succ):
        if start in done:
            continue
        on_path.add(start)
        stack = [(start, iter(list(succ[start])))]
        while stack:
            rule, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                on_path.remove(rule)
                done.add(rule)
            elif child in on_path:
                dropped.append((rule, child))
            elif child not in done:
                on_path.add(child)
                stack.append((child, iter(list(succ[child]))))
    for a, b in dropped:
        succ[a].remove(b)
        pred[b].remove(a)
    return dropped


def find_terminus(succ, pred):
    """The rule where the pipeline converges, from the graph's shape alone (names are ignored): a rule that nothing
    follows and that collects from two or more others. The one with the most direct inputs wins, then the one with
    the most rules upstream, then the first in the graph. None if there isn't one."""
    def count_upstream(rule):
        seen, stack = set(), list(pred[rule])
        while stack:
            r = stack.pop()
            if r not in seen:
                seen.add(r)
                stack.extend(pred[r])
        return len(seen)

    ends = [rule for rule in succ if not succ[rule] and len(pred[rule]) >= 2]
    return max(ends, key=lambda rule: (len(pred[rule]), count_upstream(rule)), default=None)
