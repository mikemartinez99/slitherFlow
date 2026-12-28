"""Read Snakemake files into a Workflow: its rules, and the variables and helper functions their paths are built from.

Nothing is run. Values are kept as Python syntax trees (`ast`), for paths.PathFinder to work out."""
import ast
import re
import textwrap
from dataclasses import dataclass, field

from .files import DIRECTIVES, INCLUDE_RE, RULE_RE, block_end, indent_of, read_lines

DEF_RE = re.compile(r"^(\s*)def\s+([A-Za-z_]\w*)\s*\(")
ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*(\+=|=)(?!=)\s*(.*)$")
APPEND_RE = re.compile(r"^\s*([A-Za-z_]\w*)\.(append|extend)\s*\(")
DIRECTIVE_RE = re.compile(r"^(\s+)([A-Za-z_]\w*)\s*:(.*)$")
IF_RE = re.compile(r"^(\s*)(if|elif|else)\b")
MAX_CONTINUED = 40               # lines one value may run over

# Snakemake connects rules through log and benchmark files too, so they count as outputs
INPUTS, OUTPUTS = {"input"}, {"output", "log", "benchmark"}


@dataclass
class Rule:
    inputs: list = field(default_factory=list)          # ast expressions
    outputs: list = field(default_factory=list)
    defined: list = field(default_factory=list)         # (file, If or None) for each place it is defined


@dataclass(frozen=True)
class If:
    """The `if`, `elif` or `else` block something is in. The blocks of one test share a number."""
    test: int
    kind: str
    indent: int


class Workflow:
    def __init__(self, files):
        self.rules = {}          # name -> Rule, in the order they are first defined
        self.variables = {}      # name -> [every expression assigned to it, anywhere]
        self.functions = {}      # name -> [ast.FunctionDef]: a helper may be defined in more than one file
        self.includes = []       # (including file, included file, inside an if block?)
        self._tests = 0
        for path in files:
            self._read(path.resolve(), read_lines(path))

    def _read(self, path, lines):
        ifs = []                 # the If blocks the current line is inside, outermost first
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.strip() and not line.lstrip().startswith("#") and self._track_ifs(line, ifs):
                i += 1
                continue
            m = INCLUDE_RE.match(line)
            if m:
                self.includes.append((path, (path.parent / m.group(2)).resolve(), bool(ifs)))
            rule = RULE_RE.match(line)
            if rule:
                end = block_end(lines, i, len(rule.group(1)))
                self._read_rule(rule.group(3), lines[i:end])
                self.rules[rule.group(3)].defined.append((path, ifs[-1] if ifs else None))
                i = end
                continue
            function = DEF_RE.match(line)
            if function:
                end = block_end(lines, i, len(function.group(1)))
                try:
                    tree = ast.parse(textwrap.dedent("\n".join(lines[i:end]))).body[0]
                    self.functions.setdefault(function.group(2), []).append(tree)
                except (SyntaxError, IndexError):
                    pass
                i = end
                continue
            i = self._read_assignment(lines, i) or i + 1

    def _track_ifs(self, line, ifs):
        """Update `ifs` for a line of code. Returns whether the line itself starts an if / elif / else block."""
        indent, closed = indent_of(line), None
        while ifs and ifs[-1].indent >= indent:
            closed = ifs.pop()
        m = IF_RE.match(line)
        if not m:
            return False
        if m.group(2) != "if" and closed and closed.indent == indent:
            test = closed.test                       # elif / else: same test as the if
        else:
            self._tests += 1
            test = self._tests
        ifs.append(If(test, m.group(2), indent))
        return True

    def _read_assignment(self, lines, i):
        """Note the value if a variable is assigned or added to at lines[i]: `x = ...`, `x += ...`, `x.append(...)` or
        `x.extend(...)`. Returns the index of the line after it, or None if there is no such thing there."""
        m = APPEND_RE.match(lines[i])
        if m:
            call, end = parse_continued(lines[i].strip(), lines, i)
            if isinstance(call, ast.Call):
                self.variables.setdefault(m.group(1), []).extend(call.args)
                return end
        m = ASSIGN_RE.match(lines[i])
        if m:
            value, end = parse_continued(m.group(3).strip() or "None", lines, i)
            if value is not None:
                self.variables.setdefault(m.group(1), []).append(value)
                return end
        return None

    def _read_rule(self, name, lines):
        rule = self.rules.setdefault(name, Rule())
        body_indent, i = None, 1
        while i < len(lines):
            m = DIRECTIVE_RE.match(lines[i])
            if not m or m.group(2) not in DIRECTIVES or body_indent not in (None, len(m.group(1))):
                i += 1
                continue
            body_indent = len(m.group(1))
            end = block_end(lines, i, body_indent)
            if m.group(2) in INPUTS | OUTPUTS:
                values = rule.inputs if m.group(2) in INPUTS else rule.outputs
                values += parse_arguments("\n".join([m.group(3)] + lines[i + 1:end]))
            i = end

    def conditional_rules(self):
        """Rules that only exist for some configs: each definition sits inside an if / elif / else block, or in a
        file that is only included inside one. A rule defined on both the if and the else side of one test (in
        a file that is always read) exists either way, so it is left out."""
        always_read = self._files_always_read()
        conditional = set()
        for name, rule in self.rules.items():
            read = [block for path, block in rule.defined if path in always_read]
            kinds = {}                               # test -> the sides of it the rule is defined on
            for block in read:
                if block:
                    kinds.setdefault(block.test, set()).add(block.kind)
            if None not in read and not any({"if", "else"} <= sides for sides in kinds.values()):
                conditional.add(name)
        return conditional

    def _files_always_read(self):
        """The main Snakefiles, files nothing includes, and what those include outside an if."""
        included = {target for _, target, _ in self.includes}
        files = {path for rule in self.rules.values() for path, _ in rule.defined}
        files |= {source for source, _, _ in self.includes}
        always = files - included
        waiting = list(always)
        while waiting:
            path = waiting.pop()
            for source, target, conditional in self.includes:
                if source == path and not conditional and target not in always:
                    always.add(target)
                    waiting.append(target)
        return always


def parse_continued(text, lines, i):
    """(expression, index of the line after it) for a value that starts with `text` on lines[i] and may run over the
    lines after it; (None, None) if it can't be read as Python."""
    for end in range(i + 1, min(i + MAX_CONTINUED, len(lines)) + 1):
        try:
            return ast.parse(text, mode="eval").body, end
        except SyntaxError:
            if end < len(lines):
                text += "\n" + lines[end]
    return None, None


def parse_arguments(text):
    """The values in a directive such as `"a", b="c"`, as ast expressions; [] if it can't be read as Python."""
    try:
        call = ast.parse(f"_(\n{text}\n)", mode="eval").body
    except SyntaxError:
        return []
    return list(call.args) + [k.value for k in call.keywords]
