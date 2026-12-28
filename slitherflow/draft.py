"""Turn a rule graph into a starter spec, from the graph's shape alone.

`spec_from_rulegraph` makes a `Draft`, which decides what goes where, and `write_yaml` writes it out with comments.
The Draft works in these steps:

    pick_trunk             the run of steps everything goes through, from the biggest source up to where it splits
    make_lines             every other rule goes on a line: each line follows the longest path it can
    give_terminus_a_line   make sure some line ends at the terminus
    find_ends              where each line goes: the terminus, a station on another line, or nowhere
    find_feeds             connections that no line shows, which become `feeds:`
    place_side_lines       rows for the lines that leave the trunk or the input
    place_branches         rows for the branches, clear of the lines beside them
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from .rulegraph import RuleGraph, find_terminus
from .style import DEFAULT_PALETTE, PALETTES

TRUNK, INPUT, TERMINUS = "trunk", "input", "terminus"
MAIN_ROWS = [-1, 1, 0, -2, 2, -3, 3]      # rows for the lines the trunk splits into, in the order they are made
ROW_STEP = 0.6                            # between a line and the ones placed just outside it


def spec_from_rulegraph(dot_text, title="My pipeline", palette=DEFAULT_PALETTE):
    """A starter spec (YAML text) from a rule graph in `snakemake --rulegraph` (DOT) form.

    Lines and stations are optional only when the graph says so, which only `--scan` does: a plain
    `snakemake --rulegraph` holds just the rules the current config runs."""
    return write_yaml(Draft(RuleGraph(dot_text)), title, palette)


def pretty(rule):
    """A rule's name as a station's: `trim_reads` -> "Trim reads"."""
    first, *rest = rule.replace("-", "_").split("_")
    return " ".join([first.capitalize()] + rest)


@dataclass(eq=False)
class DraftLine:
    id: str
    rules: list                       # its stations, in order
    start: object                     # TRUNK (one of the lines it splits into), INPUT, or the rule it leaves
    parent: Optional["DraftLine"]     # the line that rule is on, for a branch
    row: Optional[float] = None
    end: object = None                # TERMINUS, or a rule on another line, or None
    depths: tuple = field(default=(0, 0))       # the stretch of the pipeline it covers: see Draft.depth


class Draft:
    def __init__(self, graph):
        self.graph = graph
        self.terminus = find_terminus(graph.succ, graph.pred)
        self.into_terminus = set(graph.pred[self.terminus]) if self.terminus else set()
        # everything below leaves the terminus out
        self.rules = [r for r in graph.names if r != self.terminus]
        self.succ = {r: [s for s in graph.succ[r] if s != self.terminus] for r in self.rules}
        self.pred = {r: [p for p in graph.pred[r] if p != self.terminus] for r in self.rules}
        self.sources = [r for r in self.rules if not self.pred[r]]
        if not self.sources:
            raise SystemExit("the rule graph has no source rule")
        self._walk()

        self.lines = []
        self.line_of = {}                            # rule -> its DraftLine, or TRUNK
        self.pick_trunk()
        self.make_lines()
        self.give_terminus_a_line()
        self.find_ends()
        self.find_feeds()
        self.place_side_lines()
        self.place_branches()

    def _walk(self):
        """`order`: the rules, each after those that feed it. `depth`: how many steps each is from a source, a rough
        stand-in for its x on the map. `longest`: the longest path starting at each."""
        self.order, waiting = [], {r: len(self.pred[r]) for r in self.rules}
        ready = list(self.sources)
        while ready:
            rule = ready.pop(0)
            self.order.append(rule)
            for s in self.succ[rule]:
                waiting[s] -= 1
                if not waiting[s]:
                    ready.append(s)
        self.depth, self.longest = {}, {}
        for rule in self.order:
            self.depth[rule] = max((self.depth[p] + 1 for p in self.pred[rule]), default=0)
        for rule in reversed(self.order):
            self.longest[rule] = [rule] + max((self.longest[s] for s in self.succ[rule]), key=len, default=[])

    def _count_downstream(self, rule):
        seen, stack = set(), [rule]
        while stack:
            new = [s for s in self.succ[stack.pop()] if s not in seen]
            seen.update(new)
            stack += new
        return len(seen)

    # ==== Trunk and lines ===========================================================================================

    def pick_trunk(self):
        """Start at the source that leads to the most rules and follow the longest path, for as long as the next rule
        has a single input. Stop at a hub: a rule that feeds three or more."""
        path = self.longest[max(self.sources, key=self._count_downstream)]
        trunk = path[:1]
        for rule in path[1:]:
            if len(self.succ[trunk[-1]]) >= 3 or len(self.pred[rule]) != 1:
                break
            trunk.append(rule)
        # If that reached the end of the pipeline, there would be no lines to draw along the trunk: cut it back to the
        # last rule that splits, or to the first rule.
        if not self.succ[trunk[-1]]:
            splits = [k for k, rule in enumerate(trunk) if len(self.succ[rule]) >= 2]
            trunk = trunk[:splits[-1] + 1] if splits else trunk[:1]
        self.trunk = trunk
        self.line_of.update({rule: TRUNK for rule in trunk})

    def make_lines(self):
        """Lines start from the trunk's last station, then its other stations, then the other sources. Any rule still
        left branches off the latest of the rules that feed it."""
        hub = self.trunk[-1]
        for rule in self.succ[hub]:
            self.add_line("line", rule, TRUNK)
        for station in self.trunk[:-1]:
            for rule in self.succ[station]:
                self.add_line("side", rule, station)
        for rule in self.sources:
            self.add_line("side", rule, INPUT)
        for rule in self.order:
            placed = [p for p in self.pred[rule] if p in self.line_of]
            if placed:
                self.add_line("branch", rule, max(placed, key=self.depth.get))

    def add_line(self, kind, first, start):
        """Add a line from `first` along the longest path of rules not on a line yet, if `first` isn't on one."""
        if first in self.line_of:
            return
        rules, rule = [], first
        while rule:
            rules.append(rule)
            self.line_of[rule] = None                # taken
            rule = max((s for s in self.succ[rule] if s not in self.line_of), key=lambda s: len(self.longest[s]),
                       default=None)
        self._new_line(kind, rules, start)

    def _new_line(self, kind, rules, start):
        parent = self.line_of.get(start)             # none for TRUNK and INPUT, which aren't rules
        line = DraftLine(f"{kind}{len(self.lines) + 1}", rules, start, parent if parent != TRUNK else None)
        if start == TRUNK:
            line.row = MAIN_ROWS[len(self.lines) % len(MAIN_ROWS)]
        self.lines.append(line)
        self.line_of.update({rule: line for rule in rules})

    def give_terminus_a_line(self):
        """Only a line whose last rule feeds the terminus is drawn into it. If there is none, as every rule that does
        sits partway along a line, cut the line with the most of them after its last one. The rest of it becomes a
        branch."""
        if not self.into_terminus or any(line.rules[-1] in self.into_terminus for line in self.lines):
            return
        def feeding(line):
            return [k for k, rule in enumerate(line.rules) if rule in self.into_terminus]
        line = max(self.lines, key=lambda ln: len(feeding(ln)), default=None)
        if line and feeding(line):
            cut = feeding(line)[-1] + 1
            line.rules, rest = line.rules[:cut], line.rules[cut:]
            self._new_line("branch", rest, line.rules[-1])
            for other in self.lines:                 # branches that left the part cut off now leave the new line
                if other.start in rest:
                    other.parent = self.lines[-1]

    def find_ends(self):
        last_depth = max(self.depth.values(), default=0) + 1
        for line in self.lines:
            last = line.rules[-1]
            joined = [s for s in self.succ[last] if self.line_of.get(s) not in (None, TRUNK, line)]
            ends_at = max(self.depth[rule] for rule in line.rules)
            if last in self.into_terminus:
                line.end, ends_at = TERMINUS, last_depth
            elif joined:
                line.end = joined[0]
                ends_at = max([ends_at] + [self.depth[s] for s in joined if self.line_of[s] is self.line_of[line.end]])
            starts_at = {TRUNK: self.depth[self.trunk[-1]], INPUT: -1}.get(line.start, self.depth.get(line.start))
            line.depths = (starts_at, ends_at)

    def find_feeds(self):
        """{rule: the rules on lines that it feeds} for the connections no line shows."""
        drawn = set(zip(self.trunk, self.trunk[1:]))
        for line in self.lines:
            drawn |= set(zip(line.rules, line.rules[1:]))
            drawn.add((self.trunk[-1] if line.start == TRUNK else line.start, line.rules[0]))
            drawn.add((line.rules[-1], line.end))
        self.feeds = {rule: [s for s in self.succ[rule]
                             if (rule, s) not in drawn and self.line_of.get(s) not in (None, TRUNK)]
                      for rule in self.line_of}

    # ==== Rows ======================================================================================================

    def _joined_line(self, line):
        return self.line_of[line.end] if line.end not in (None, TERMINUS) else None

    def place_side_lines(self):
        """Just outside the line it joins, if it joins one. Otherwise outside all the main lines, on the side of the
        lines it feeds, or above and below in turn."""
        main_rows = [line.row for line in self.lines if line.start == TRUNK] or [0]
        used, outside = set(main_rows), max(abs(row) for row in main_rows) + ROW_STEP
        next_side = -1
        for line in self.lines:
            if line.start == TRUNK or line.parent:
                continue
            joined = self._joined_line(line)
            fed = [self.line_of[s].row for rule in line.rules for s in self.feeds[rule]]
            fed = [row for row in fed if row is not None]
            if joined and joined.row is not None:
                side = 1 if joined.row >= 0 else -1
                row = joined.row + ROW_STEP * side
            else:
                if fed:
                    side = 1 if sum(fed) >= 0 else -1
                elif line.start == INPUT:
                    side = 1
                else:
                    side, next_side = next_side, -next_side
                row = outside * side
            while round(row, 1) in used:
                row += 0.5 * side
            line.row = round(row, 1)
            used.add(line.row)

    def place_branches(self):
        """The nearest row to its parent, outwards first, that is clear of the lines covering the same stretch of the
        pipeline. Branches leaving the same station go to the same side as each other, and as any line joining it, so
        that its label keeps one side free."""
        placed = [line for line in self.lines if line.row is not None]
        sides = {}                                   # rule -> the side of its line that things meet it on
        for line in placed:
            joined = self._joined_line(line)
            if joined and joined.row is not None:
                sides.setdefault(line.end, 1 if line.row > joined.row else -1)
        next_side = 1
        waiting = [line for line in self.lines if line.parent]
        while waiting:
            line = next(line for line in waiting if line.parent.row is not None)      # parents first
            waiting.remove(line)
            parent_row = line.parent.row
            near = []
            if line.start in sides:
                side = sides[line.start]
                near = [side, 2 * side, 3 * side]    # try harder to stay on that side
            elif parent_row:
                side = 1 if parent_row > 0 else -1
            else:
                side, next_side = next_side, -next_side
            steps = near + [s for k in range(1, 100) for s in (k * side, -k * side)]
            line.row = next(row for row in (round(parent_row + ROW_STEP * s, 1) for s in steps)
                            if self._is_clear(row, line, placed))
            placed.append(line)
            sides.setdefault(line.start, 1 if line.row > parent_row else -1)

    def _is_clear(self, row, line, placed):
        """Whether `line` could go on `row`: ROW_STEP away from every line that covers some of the same stretch, and
        not on the same row as one that ends just where it starts, unless that one joins the station it leaves."""
        first, last = line.depths
        trunk = (0, (-1, self.depth[self.trunk[-1]]), None)
        for other_row, (other_first, other_last), end in [trunk] + [(ln.row, ln.depths, ln.end) for ln in placed]:
            if first < other_last and other_first < last and abs(row - other_row) < ROW_STEP - 0.01:
                return False
            if (first <= other_last and other_first <= last and abs(row - other_row) < 0.01
                    and (end is None or end != line.start)):
                return False
        return True


# ==== Writing it out ================================================================================================

YAML_WORDS = {"y", "n", "yes", "no", "on", "off", "true", "false", "null", "nan", "inf"}


def quoted(text):
    return '"' + str(text).replace('"', '\\"') + '"'


def write_yaml(draft, title, palette):
    """The spec as YAML text, with comments saying what to edit."""
    graph, trunk_lines = draft.graph, [line for line in draft.lines if line.start == TRUNK]

    def station_name(rule):
        return quoted(pretty(graph.names[rule]))

    def rule_name(rule):
        """Bare, unless YAML would read it as something else (`yes`, `null`, `1e3` ...)."""
        name = graph.names[rule]
        return name if re.fullmatch(r"[A-Za-z_]\w*", name) and name.lower() not in YAML_WORDS else quoted(name)

    def reference(rule):
        return f"{{line: {draft.line_of[rule].id}, station: {station_name(rule)}}}"

    def is_optional(line):
        return all(rule in graph.optional for rule in line.rules)

    def station(rule, on_optional_line=False):
        extra = ""
        if draft.feeds.get(rule):
            extra = f", feeds: [{', '.join(reference(s) for s in draft.feeds[rule])}]"
        elif rule in graph.optional and not on_optional_line:
            extra = ", optional: true"
        return f'{{name: {station_name(rule)}, tool: "", rule: {rule_name(rule)}{extra}}}'

    def line_yaml(line):
        if line.parent:
            yield f"  {line.id}:                    # branch of {line.parent.id} (same color and legend entry)"
            yield f"    from: {reference(line.start)}"
        else:
            yield f"  {line.id}:"
            yield f"    name: {station_name(line.rules[0])}"
            if line.start != TRUNK:
                yield f"    from: {quoted(INPUT) if line.start == INPUT else station_name(line.start)}"
        yield f"    row: {line.row}" + ("            # negative = above the trunk" if line.row < 0 else "")
        # a branch is as optional as its parent unless it says otherwise
        optional, inherited = is_optional(line), bool(line.parent) and is_optional(line.parent)
        if optional and not inherited:
            yield "    optional: true         # dashed: these steps only run for some configs"
        elif inherited and not optional:
            yield "    optional: false        # its parent line is optional, but these steps always run"
        elif not optional and not line.parent and line.start != TRUNK:
            yield "    # optional: true       # uncomment to draw it dashed, if these steps only run for some configs"
        yield f"    to: {quoted(line.end or 'none') if line.end in (None, TERMINUS) else reference(line.end)}"
        yield "    stations:"
        for rule in line.rules:
            yield f"      - {station(rule, optional)}"

    out = ["# Starter slitherFlow spec generated from `snakemake --rulegraph`.",
           "# Rename stations, add tools/outputs, regroup lines and tune rows, then render with:",
           "#   slitherflow this.yaml --png --pdf",
           "",
           f"title: {quoted(title)}",
           'subtitle: "v1.0  ·  Snakemake"',
           f"palette: {palette:<21} # line colors: {', '.join(PALETTES)}, or a list of colors",
           'input: {label: "Input", sublabel: "", file: "IN"}   # file: text on the input icon, e.g. "FASTQ", "CSV", "NC"',
           "",
           "trunk:                      # steps every run goes through",
           "  stations:"]
    out += [f"    - {station(rule)}" for rule in draft.trunk]
    top_to_bottom = ", ".join(line.id for line in sorted(trunk_lines, key=lambda line: line.row))
    out += [f"  lines: [{top_to_bottom}]   # top -> bottom on the trunk", "",
            "lines:" if draft.lines else "lines: {}"]
    for line in draft.lines:
        out += line_yaml(line)
    if draft.terminus:
        row = min((line.row for line in trunk_lines if line.end == TERMINUS), key=abs, default=0)
        out += ["", f"# terminus: rule '{graph.names[draft.terminus]}', the end rule that collects from the most rules "
                    f"({len(draft.into_terminus)} inputs)",
                f'terminus: {{name: {station_name(draft.terminus)}, sublabel: "", rule: {rule_name(draft.terminus)}, '
                f'row: {row}}}   # add file: "<type>" for an output icon']
    out += ["", 'footnote: ""']
    unplaced = [rule for rule in draft.rules if rule not in draft.line_of]
    if unplaced:
        out += ["", "# Rules not placed automatically (add them to a line by hand):"]
        out += [f"#   - {graph.names[rule]}" for rule in unplaced]
    if graph.loops:
        out += ["", "# Connections left out because they loop back (a rule feeding itself or an earlier rule, for another",
                "# wildcard value):"]
        out += [f"#   - {graph.names[a]} -> {graph.names[b]}" for a, b in graph.loops]
    return "\n".join(out) + "\n"
