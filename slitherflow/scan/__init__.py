"""Build a rule graph by reading a project's Snakefile and .smk files, without running Snakemake.

`snakemake --rulegraph` only shows the rules the current config switches on: a rule in a file that is included
conditionally, or one that only some settings ask for, is missing from it. Reading the files instead finds every
rule, whatever the config. The price is that file paths have to be worked out without running any code:

- every `rule` / `checkpoint` block in every Snakefile and .smk file under the project is read, including ones
  inside `if` blocks;
- `input:` and `output:` are parsed as Python, and each value is reduced to the path patterns it could produce.
  Variables (all of their assignments, on every branch, and `+=`), `expand()`, f-strings, `temp()`-style
  wrappers, `multiext()`, `os.path.join()`, simple helper functions (`def f(): return f"..."`) and
  `rules.<name>.output` / `rules.<name>.input` references are followed. Anything that depends on the config or
  the sample sheet becomes "could be anything", like a wildcard;
- an input is joined to every rule whose output (or log / benchmark file) pattern could name the same file.
  Like most Snakemake workflows, wildcards are assumed not to span folders ({sample} never contains a /).

It is a best effort: input functions that build paths from data, Snakemake modules (`use rule ... from`) and
paths assembled in other ways can't be followed, so a connection may be missing (or, rarely, extra).

files.py finds the files, workflow.py reads them, paths.py works out paths, and `rulegraph_from_files` here joins the
rules up.

Rules that only exist for some configs are marked `optional = true` in the graph (and drawn dashed): a rule
defined inside an `if` / `elif` / `else` block, or in a file that is only included inside one. A rule defined on
both the `if` and the `else` side of the same test exists either way, so it is not marked. Rules that always
exist but that `rule all` only asks for under some settings are not marked either.
"""
import re
import sys

from .files import snakemake_files
from .paths import PathFinder, can_match_same_file, literal_length, strings, tokens
from .workflow import Workflow

MIN_LITERAL = 3                  # a pattern with fewer characters we know than this could be almost any file


def rulegraph_from_files(project):
    """Read every Snakefile / .smk under `project` and return a rule graph in `snakemake --rulegraph` (DOT) form.
    Only rules that lead to `rule all` are kept when the project has one (so helper rules for building
    references or test data don't clutter the map)."""
    files = snakemake_files(project)
    if not files:
        sys.exit(f"no Snakefile or .smk files found under {project}")
    workflow = Workflow(files)
    if not workflow.rules:
        sys.exit(f"no rules found in the Snakefile / .smk files under {project}")
    edges = connections(workflow)
    keep = set(workflow.rules)
    if "all" in keep:
        keep = leading_to("all", edges)
        warn_if_little_left(found=len(workflow.rules) - 1, kept=len(keep) - 1)
    conditional = workflow.conditional_rules() - {"all"}
    ids = {rule: k for k, rule in enumerate(rule for rule in workflow.rules if rule in keep)}
    return "\n".join(
        ["digraph snakemake_dag {"]
        + [f'\t{k}[label = "{rule}"{", optional = true" if rule in conditional else ""}];' for rule, k in ids.items()]
        + [f"\t{a} -> {b}" for b, a in sorted((ids[b], ids[a]) for a, b in edges if a in ids and b in ids)]
        + ["}"]) + "\n"


def connections(workflow):
    """The (rule, rule it feeds) pairs: one names the other's output, or a file that the other's output could be."""
    finder = PathFinder(workflow)

    def known_enough(patterns):
        return [t for t in map(tokens, patterns) if literal_length(t) >= MIN_LITERAL]

    outputs = {name: known_enough({path for expr in rule.outputs for path in strings(finder.values(expr))})
               for name, rule in workflow.rules.items()}
    edges = set()
    for name, rule in workflow.rules.items():
        for expr in rule.inputs:
            values = finder.values(expr)
            edges |= {(ref[1], name) for ref in values - strings(values) if ref[1] in workflow.rules}
            for wanted in known_enough(strings(values)):
                edges |= {(source, name) for source, made in outputs.items()
                          if source != name and any(can_match_same_file(wanted, path) for path in made)}
    return {(a, b) for a, b in edges if a != b}


def leading_to(target, edges):
    keep, waiting = {target}, [target]
    while waiting:
        rule = waiting.pop()
        new = {a for a, b in edges if b == rule} - keep
        keep |= new
        waiting += new
    return keep


def warn_if_little_left(found, kept):
    """Warn when the map would leave most of a big pipeline out, or (any size) when nothing is left to draw."""
    if found and kept == 0:
        problem = (f"warning: none of the {found} rules found lead to `rule all`, so there is nothing to draw. "
                   "`rule all` probably builds its inputs in a way --scan can't follow (e.g. a function "
                   "imported from another module); ")
    elif found >= 8 and kept < found / 4:
        problem = (f"warning: only {kept} of the {found} rules found lead to `rule all`, so the map leaves most "
                   "of the pipeline out. If that's wrong, `rule all` may build its inputs in a way --scan can't "
                   "follow; ")
    else:
        return
    print(problem + "compare with `snakemake --rulegraph`.", file=sys.stderr)


def mark_not_run(scan_dot, run_dot):
    """`--scan --compare`: mark every rule in the scanned graph that `snakemake --rulegraph` (run_dot, for the
    current config) leaves out as `optional = true`. Returns (new DOT text, names of the rules newly marked).

    This catches rules that are always defined but only asked for under some settings, which reading the files
    can't see: `expand(...) if <setting> else []` in `rule all`, or an input function that adds a file only for
    some settings."""
    run = set(re.findall(r'\[\s*label\s*=\s*"([^"]+)"', run_dot))
    marked, out = [], []
    for line in scan_dot.splitlines():
        m = re.match(r'(\s*\d+\s*\[\s*label\s*=\s*"([^"]+)")(.*)$', line)
        if m and m.group(2) != "all" and m.group(2) not in run and "optional" not in m.group(3):
            line = m.group(1) + ", optional = true" + m.group(3)
            marked.append(m.group(2))
        out.append(line)
    return "\n".join(out) + "\n", marked
